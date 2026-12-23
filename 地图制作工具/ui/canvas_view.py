"""像素级精确地图画布组件：7200×3200 零模糊最近邻显示、缩放平移、选省高亮与测距。"""

from __future__ import annotations

import math
from typing import Optional, Tuple

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsLineItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsView,
)


def _make_checkerboard_brush(tile_size: int = 16) -> QBrush:
    """生成类似 Krita/Photoshop 的棋盘格背景画刷，用于清晰观察透明底图。"""
    pm = QPixmap(tile_size * 2, tile_size * 2)
    pm.fill(QColor(46, 48, 54))
    painter = QPainter(pm)
    painter.fillRect(0, 0, tile_size, tile_size, QColor(62, 65, 72))
    painter.fillRect(tile_size, tile_size, tile_size, tile_size, QColor(62, 65, 72))
    painter.end()
    return QBrush(pm)


class PixelMapView(QGraphicsView):
    """像素级锐利地图视口，支持高分辨率零压缩直显与上图交互。"""

    pixel_hovered = Signal(int, int)
    pixel_left = Signal()
    pixel_clicked = Signal(int, int)
    copy_coordinates = Signal(int, int)
    zoom_changed = Signal(float)
    measure_updated = Signal(float, float, int, int, int, int)  # px_dist, km_dist, x1, y1, x2, y2

    def __init__(self, width: int, height: int, km_per_pixel: float = 4.0, parent=None) -> None:
        super().__init__(parent)
        self._map_w = width
        self._map_h = height
        self._km_per_pixel = km_per_pixel

        self._scene = QGraphicsScene(0, 0, width, height, self)
        self.setScene(self._scene)

        # 棋盘格透明背景（仅在画布范围内绘制）
        self._checker_bg = self._scene.addRect(
            QRectF(0, 0, width, height),
            QPen(QColor(90, 95, 105), 1),
            _make_checkerboard_brush(16),
        )
        self._checker_bg.setZValue(0)

        # 主地图图元：严格关闭平滑插值，确保放大后完全不模糊
        self._base_item = QGraphicsPixmapItem()
        self._base_item.setTransformationMode(Qt.TransformationMode.FastTransformation)
        self._base_item.setZValue(1)
        self._scene.addItem(self._base_item)

        # 选中省份局部高亮覆盖层（仅占目标省份 bbox，毫秒级更新）
        self._highlight_item = QGraphicsPixmapItem()
        self._highlight_item.setTransformationMode(Qt.TransformationMode.FastTransformation)
        self._highlight_item.setZValue(2)
        self._scene.addItem(self._highlight_item)

        # 测距辅助线
        self._measure_line = QGraphicsLineItem()
        pen = QPen(QColor(255, 215, 64), 2)
        pen.setCosmetic(True)
        self._measure_line.setPen(pen)
        self._measure_line.setZValue(4)
        self._measure_line.setVisible(False)
        self._scene.addItem(self._measure_line)

        # 标注锚点十字标记
        self._anchor_dot = QGraphicsEllipseItem(-5, -5, 10, 10)
        anchor_pen = QPen(QColor(255, 80, 80), 2)
        anchor_pen.setCosmetic(True)
        self._anchor_dot.setPen(anchor_pen)
        self._anchor_dot.setBrush(QBrush(QColor(255, 255, 255, 180)))
        self._anchor_dot.setZValue(5)
        self._anchor_dot.setVisible(False)
        self._scene.addItem(self._anchor_dot)

        # 保留当前 RGBA 缓冲区引用，避免 QImage 悬垂指针
        self._rgba_ref: Optional[np.ndarray] = None
        self._highlight_ref: Optional[np.ndarray] = None

        # 交互状态
        self._tool_mode: str = "select"  # select | place_nation_label | place_province_label | measure
        self._zoom: float = 1.0
        self._panning: bool = False
        self._space_down: bool = False
        self._pan_start: QPoint = QPoint()
        self._right_click: Optional[QPoint] = None
        self._measure_start: Optional[Tuple[int, int]] = None

        # 视图配置：关闭全局 SmoothPixmapTransform 确保像素级锐利
        self.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QBrush(QColor(28, 30, 35)))
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)

    # ------------------------------------------------------------------
    # 图像更新接口
    # ------------------------------------------------------------------
    def set_rgba_image(self, rgba: np.ndarray) -> None:
        """零 PNG 编解码开销：直接将连续 RGBA uint8 NumPy 数组送入画布显示。"""
        buf = np.ascontiguousarray(rgba, dtype=np.uint8)
        h, w, _ = buf.shape
        self._rgba_ref = buf
        qimg = QImage(buf.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
        self._base_item.setPixmap(QPixmap.fromImage(qimg))
        self._base_item.setTransformationMode(Qt.TransformationMode.FastTransformation)

        if w != self._map_w or h != self._map_h:
            self._map_w, self._map_h = w, h
            self._scene.setSceneRect(0, 0, w, h)
            self._checker_bg.setRect(0, 0, w, h)

    def set_province_highlight(
        self,
        local_mask: Optional[np.ndarray],
        offset_x: int = 0,
        offset_y: int = 0,
    ) -> None:
        """高亮指定省份的局部掩码（半透明填充 + 1px 锐利金边）。"""
        if local_mask is None or not np.any(local_mask):
            self._highlight_item.setPixmap(QPixmap())
            self._highlight_ref = None
            return

        h, w = local_mask.shape
        overlay = np.zeros((h, w, 4), dtype=np.uint8)
        overlay[local_mask] = (255, 224, 90, 75)

        # 提取 1px 清晰高亮轮廓
        border = local_mask.copy()
        if h > 2 and w > 2:
            interior = (
                local_mask[1:-1, 1:-1]
                & local_mask[:-2, 1:-1]
                & local_mask[2:, 1:-1]
                & local_mask[1:-1, :-2]
                & local_mask[1:-1, 2:]
            )
            border[1:-1, 1:-1] &= ~interior
        overlay[border] = (255, 240, 120, 245)

        buf = np.ascontiguousarray(overlay, dtype=np.uint8)
        self._highlight_ref = buf
        qimg = QImage(buf.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
        self._highlight_item.setPixmap(QPixmap.fromImage(qimg))
        self._highlight_item.setOffset(offset_x, offset_y)
        self._highlight_item.setTransformationMode(Qt.TransformationMode.FastTransformation)

    def set_anchor_marker(self, pos: Optional[Tuple[int, int]]) -> None:
        if pos is None:
            self._anchor_dot.setVisible(False)
        else:
            self._anchor_dot.setPos(float(pos[0]), float(pos[1]))
            self._anchor_dot.setVisible(True)

    # ------------------------------------------------------------------
    # 工具模式与视口控制
    # ------------------------------------------------------------------
    def set_tool_mode(self, mode: str) -> None:
        self._tool_mode = mode
        if mode != "measure":
            self._measure_start = None
            self._measure_line.setVisible(False)
        if mode in ("place_nation_label", "place_province_label", "measure"):
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def fit_to_view(self) -> None:
        self.fitInView(self._scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self._zoom = self.transform().m11()
        self.zoom_changed.emit(self._zoom)

    def reset_zoom_100(self) -> None:
        self.resetTransform()
        self._zoom = 1.0
        self.zoom_changed.emit(self._zoom)

    def focus_on_rect(self, x_min: int, y_min: int, x_max: int, y_max: int, margin: int = 80) -> None:
        rect = QRectF(
            max(0, x_min - margin),
            max(0, y_min - margin),
            max(64, (x_max - x_min) + margin * 2),
            max(64, (y_max - y_min) + margin * 2),
        )
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self._zoom = self.transform().m11()
        self.zoom_changed.emit(self._zoom)

    # ------------------------------------------------------------------
    # 鼠标与键盘事件
    # ------------------------------------------------------------------
    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.25 if delta > 0 else 0.8
        new_zoom = self._zoom * factor
        if new_zoom < 0.05 or new_zoom > 40.0:
            return
        self.scale(factor, factor)
        self._zoom = self.transform().m11()
        self.zoom_changed.emit(self._zoom)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._tool_mode == "measure":
            self._measure_start = None
            self._measure_line.setVisible(False)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_down = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        if event.key() == Qt.Key.Key_F:
            self.fit_to_view()
            event.accept()
            return
        if event.key() == Qt.Key.Key_1:
            self.reset_zoom_100()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_down = False
            if not self._panning:
                self.set_tool_mode(self._tool_mode)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _event_to_pixel(self, pos: QPointF | QPoint) -> Tuple[int, int]:
        pt = pos.toPoint() if isinstance(pos, QPointF) else pos
        scene_pt = self.mapToScene(pt)
        return int(math.floor(scene_pt.x())), int(math.floor(scene_pt.y()))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        btn = event.button()
        self._right_click = event.position().toPoint() if btn == Qt.MouseButton.RightButton else None
        # 中键、右键或按住空格+左键均可流畅拖动画布
        if (
            btn in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton)
            or (btn == Qt.MouseButton.LeftButton and self._space_down)
        ):
            self._panning = True
            self._pan_start = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return

        if btn == Qt.MouseButton.LeftButton:
            px, py = self._event_to_pixel(event.position())
            if 0 <= px < self._map_w and 0 <= py < self._map_h:
                if self._tool_mode == "measure":
                    if self._measure_start is None:
                        self._measure_start = (px, py)
                        self._measure_line.setLine(px, py, px, py)
                        self._measure_line.setVisible(True)
                    else:
                        x1, y1 = self._measure_start
                        self._measure_line.setLine(x1, y1, px, py)
                        dist_px = math.hypot(px - x1, py - y1)
                        self.measure_updated.emit(dist_px, dist_px * self._km_per_pixel, x1, y1, px, py)
                        self._measure_start = None
                else:
                    self.pixel_clicked.emit(px, py)
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            cur = event.position().toPoint()
            delta = cur - self._pan_start
            if not delta.isNull():
                self._right_click = None
            self._pan_start = cur
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return

        px, py = self._event_to_pixel(event.position())
        if 0 <= px < self._map_w and 0 <= py < self._map_h:
            self.pixel_hovered.emit(px, py)
            if self._tool_mode == "measure" and self._measure_start is not None:
                x1, y1 = self._measure_start
                self._measure_line.setLine(x1, y1, px, py)
                dist_px = math.hypot(px - x1, py - y1)
                self.measure_updated.emit(dist_px, dist_px * self._km_per_pixel, x1, y1, px, py)
        else:
            self.pixel_left.emit()

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning and event.button() in (
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.RightButton,
            Qt.MouseButton.LeftButton,
        ):
            self._panning = False
            if event.button() == Qt.MouseButton.RightButton and self._right_click == event.position().toPoint():
                x, y = self._event_to_pixel(event.position())
                if 0 <= x < self._map_w and 0 <= y < self._map_h:
                    self.copy_coordinates.emit(x, y)
            self._right_click = None
            if self._space_down:
                self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            else:
                self.set_tool_mode(self._tool_mode)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        self.pixel_left.emit()
        super().leaveEvent(event)
