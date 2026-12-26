"""可视化版面摆件拖拽编辑页：支持在画布上直接拖动图例、比例尺、名录、阵营徽记与暗夜悬浮面板。

临时选框只在工作台视口显示，导出 PNG 始终走正式渲染管线，绝不残留辅助框。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import math
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPen
from PySide6.QtWidgets import (
    QFormLayout,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsSimpleTextItem,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from engine.step import StepRegistry


@dataclass
class LayoutItem:
    """单个可在地图画布上拖拽摆放的版面元素。"""

    uid: str
    title: str
    source: str  # "theme" | "factions" | "briefing"
    anchor: str  # "tl" | "center"
    x: int
    y: int
    w: int
    h: int
    color: str
    apply_fn: Callable[[int, int], None]

    def rect(self, override_xy: Optional[Tuple[int, int]] = None) -> QRectF:
        px, py = override_xy if override_xy is not None else (self.x, self.y)
        if self.anchor == "center":
            return QRectF(px - self.w / 2.0, py - self.h / 2.0, float(self.w), float(self.h))
        return QRectF(float(px), float(py), float(self.w), float(self.h))


class LayoutEditor(QWidget):
    """右侧「版面」页：鼠标拖拽画布虚线框或用数值微调，按 Ctrl+S 统一写回配置。"""

    changed = Signal()
    saved_message = Signal(str)

    def __init__(self, ctx, pipeline, view, save_theme_cb: Callable[[], Path], parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.pipeline = pipeline
        self.view = view
        self._save_theme_cb = save_theme_cb

        self._items: List[LayoutItem] = []
        self._selected_uid: Optional[str] = None
        self._dirty_sources: set[str] = set()
        self._dirty_briefing_paths: Dict[str, Path] = {}
        self._history: List[Tuple[str, int, int, Callable[[int, int], None], str]] = []

        # 拖拽状态
        self._drag_uid: Optional[str] = None
        self._drag_start_item_xy: Tuple[int, int] = (0, 0)
        self._drag_start_scene: QPointF = QPointF()
        self._drag_current_xy: Optional[Tuple[int, int]] = None
        self._updating_spin: bool = False

        # 画布选框图元
        self._overlay_rects: Dict[str, QGraphicsRectItem] = {}
        self._overlay_labels: Dict[str, QGraphicsSimpleTextItem] = {}
        self._overlay_tag_bgs: Dict[str, QGraphicsRectItem] = {}

        view.viewport().installEventFilter(self)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        hdr = QLabel("<b>版面摆件（直接在左侧地图上拖拽虚线框）</b>")
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        self._list = QListWidget()
        self._list.currentRowChanged.connect(self._on_list_selected)
        layout.addWidget(self._list, 1)

        form_box = QWidget()
        form = QFormLayout(form_box)
        form.setContentsMargins(0, 4, 0, 4)

        self._spin_x = QSpinBox()
        self._spin_x.setRange(0, self.ctx.width)
        self._spin_x.setSingleStep(5)
        self._spin_x.editingFinished.connect(self._on_spin_committed)

        self._spin_y = QSpinBox()
        self._spin_y.setRange(0, self.ctx.height)
        self._spin_y.setSingleStep(5)
        self._spin_y.editingFinished.connect(self._on_spin_committed)

        form.addRow("坐标 X (px)", self._spin_x)
        form.addRow("坐标 Y (px)", self._spin_y)

        self._source_lbl = QLabel("-")
        self._source_lbl.setStyleSheet("color: #9aa0a6; font-size: 12px;")
        form.addRow("归属配置", self._source_lbl)

        self._btn_focus = QPushButton("镜头聚焦到当前摆件")
        self._btn_focus.clicked.connect(self._focus_selected)
        form.addRow(self._btn_focus)

        layout.addWidget(form_box)

        tip = QLabel(
            "左键拖动地图上的彩色虚线框即可自由摆放；"
            "右键或空格+左键仍可平移画布。松手立即预览，按 Ctrl+S 写回对应主题与 JSON 文件。"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #a8b0bc; font-size: 12px;")
        layout.addWidget(tip)

        btn_row = QHBoxLayout()
        self._btn_undo = QPushButton("撤销上一步")
        self._btn_undo.clicked.connect(self.undo_last)
        self._btn_save = QPushButton("保存版面 (Ctrl+S)")
        self._btn_save.clicked.connect(self.save_changes)
        btn_row.addWidget(self._btn_undo)
        btn_row.addWidget(self._btn_save)
        layout.addLayout(btn_row)

        self._update_buttons()

    @property
    def dirty(self) -> bool:
        return bool(self._dirty_sources)

    def clear_state(self) -> None:
        self._dirty_sources.clear()
        self._dirty_briefing_paths.clear()
        self._history.clear()
        self._drag_uid = None
        self._drag_current_xy = None
        self._update_buttons()
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event) -> None:
        self._drag_uid = None
        self._drag_current_xy = None
        self._clear_overlays()
        super().hideEvent(event)

    # ------------------------------------------------------------------
    # 收集当前管线与数据中的可移动摆件
    # ------------------------------------------------------------------
    def _ensure_briefing_dict(self, rel_path: str) -> Tuple[Optional[Path], Dict[str, Any]]:
        return self.ctx.get_or_load_draft_json(rel_path)

    def _collect_items(self) -> List[LayoutItem]:
        items: List[LayoutItem] = []

        for cfg in self.pipeline.steps:
            if not cfg.enabled:
                continue
            impl = StepRegistry.create(cfg.step_type)
            p = impl.resolve_params(cfg.params)

            if cfg.step_type == "map_legend":
                box_w = int(p["box_width"])
                if p.get("show_legend", True):
                    cols = max(1, min(3, int(p.get("columns", 2))))
                    # 估算图例框高度（通常 7-9 项）
                    est_rows = math.ceil(8 / cols)
                    est_h = 80 + 16 + est_rows * 48 + 20

                    def _apply_leg(nx: int, ny: int, c=cfg) -> None:
                        c.params["legend_x"] = nx
                        c.params["legend_y"] = ny

                    items.append(LayoutItem(
                        uid=f"step:{cfg.id}:legend",
                        title="基础图例",
                        source="theme",
                        anchor="tl",
                        x=int(p["legend_x"]),
                        y=int(p["legend_y"]),
                        w=box_w,
                        h=est_h,
                        color="#F2C14E",
                        apply_fn=_apply_leg,
                    ))

                if p.get("show_scale", True):
                    if p.get("scale_style") == "single":
                        scale_h = 176
                        scale_w = max(box_w, round(int(p["scale_max_km"]) / self.ctx.km_per_pixel + 152))
                    else:
                        max_bar_px = int(p["scale_max_km"]) / (self.ctx.km_per_pixel * math.cos(math.radians(60.0)))
                        scale_w = max(box_w, math.ceil(104 + max_bar_px + 92))
                        scale_h = 314

                    def _apply_scale(nx: int, ny: int, c=cfg) -> None:
                        c.params["scale_x"] = nx
                        c.params["scale_y"] = ny

                    items.append(LayoutItem(
                        uid=f"step:{cfg.id}:scale",
                        title="多纬度比例尺" if p.get("scale_style") != "single" else "比例尺",
                        source="theme",
                        anchor="tl",
                        x=int(p["scale_x"]),
                        y=int(p["scale_y"]),
                        w=scale_w,
                        h=scale_h,
                        color="#64D2FF",
                        apply_fn=_apply_scale,
                    ))

            elif cfg.step_type == "faction_overlay":
                if p.get("show_legend", True):
                    def _apply_fleg(nx: int, ny: int, c=cfg) -> None:
                        c.params["legend_x"] = nx
                        c.params["legend_y"] = ny

                    items.append(LayoutItem(
                        uid=f"step:{cfg.id}:legend",
                        title="阵营与政权名录",
                        source="theme",
                        anchor="tl",
                        x=int(p["legend_x"]),
                        y=int(p["legend_y"]),
                        w=1320,
                        h=1080,
                        color="#5AC8FA",
                        apply_fn=_apply_fleg,
                    ))

                if p.get("show_emblems", True):
                    scale = float(p.get("emblem_scale", 1.0))
                    for fid, faction in self.ctx.factions.items():
                        spec = faction.get("emblem")
                        if not spec or "center" not in spec:
                            continue
                        ew = max(40, round(spec.get("width", 260) * scale))
                        eh = round(ew * 0.9)
                        cx, cy = int(spec["center"][0]), int(spec["center"][1])

                        def _apply_emb(nx: int, ny: int, sp=spec) -> None:
                            sp["center"] = [nx, ny]
                            self.ctx.mark_data_modified()

                        items.append(LayoutItem(
                            uid=f"faction_emblem:{fid}",
                            title=f"阵营徽记 · {faction.get('name', fid)}",
                            source="factions",
                            anchor="center",
                            x=cx,
                            y=cy,
                            w=ew,
                            h=eh,
                            color="#4CD964",
                            apply_fn=_apply_emb,
                        ))

                if p.get("show_names", True):
                    fsize = int(p.get("font_size", 65))
                    for fid, faction in self.ctx.factions.items():
                        positions = faction.get("label_positions", [])
                        fname = faction.get("name", fid)
                        lw = max(180, round(len(fname) * fsize * 1.15))
                        lh = round(fsize * 1.35)
                        for idx_p, pt in enumerate(positions):
                            suffix = f" #{idx_p + 1}" if len(positions) > 1 else ""

                            def _apply_flbl(nx: int, ny: int, pts=positions, i=idx_p) -> None:
                                pts[i] = [nx, ny]
                                self.ctx.mark_data_modified()

                            items.append(LayoutItem(
                                uid=f"faction_label:{fid}:{idx_p}",
                                title=f"阵营大字 · {fname}{suffix}",
                                source="factions",
                                anchor="center",
                                x=int(pt[0]),
                                y=int(pt[1]),
                                w=lw,
                                h=lh,
                                color="#A8E6A3",
                                apply_fn=_apply_flbl,
                            ))

            elif cfg.step_type == "routes":
                if p.get("show_legend", True):
                    enabled_routes = [
                        r for r in self.ctx.route_data.get("routes", {}).values()
                        if r.get("enabled", True) and p.get("show_" + r.get("kind", "sea"), True)
                    ]
                    if enabled_routes:
                        nets = len(dict.fromkeys(r.get("network", "private") for r in enabled_routes))
                        rh = 185 + len(enabled_routes) * 60 + nets * 85

                        def _apply_rleg(nx: int, ny: int, c=cfg) -> None:
                            c.params["legend_x"] = nx
                            c.params["legend_y"] = ny

                        items.append(LayoutItem(
                            uid=f"step:{cfg.id}:legend",
                            title="航道与贸易通路名录",
                            source="theme",
                            anchor="tl",
                            x=int(p["legend_x"]),
                            y=int(p["legend_y"]),
                            w=1210,
                            h=rh,
                            color="#FF9F43",
                            apply_fn=_apply_rleg,
                        ))

            elif cfg.step_type == "briefing_hud":
                bpath, bdata = self._ensure_briefing_dict(
                    str(p.get("briefing_json", "../素材/专题/507_暗夜态势/briefing_507.json"))
                )
                if bpath is None or not bdata:
                    continue

                if p.get("show_ums", True) and bdata.get("ums_overlay", {}).get("enabled", True):
                    spec = bdata["ums_overlay"]
                    uw = int(spec.get("width", 1560))

                    def _apply_ums(nx: int, ny: int, sp=spec, bp=bpath) -> None:
                        sp["x"] = nx
                        sp["y"] = ny
                        self._dirty_briefing_paths[str(bp)] = bp
                        self.ctx.mark_briefing_modified()

                    items.append(LayoutItem(
                        uid="briefing:ums_overlay",
                        title="暗夜悬浮组 · 现代国家联盟",
                        source="briefing",
                        anchor="tl",
                        x=int(spec.get("x", 5460)),
                        y=int(spec.get("y", 1320)),
                        w=uw,
                        h=1180,
                        color="#64B2E8",
                        apply_fn=_apply_ums,
                    ))

                if p.get("show_cns", True) and bdata.get("cns_overlay", {}).get("enabled", True):
                    spec = bdata["cns_overlay"]
                    cw = int(spec.get("width", 1300))

                    def _apply_cns(nx: int, ny: int, sp=spec, bp=bpath) -> None:
                        sp["x"] = nx
                        sp["y"] = ny
                        self._dirty_briefing_paths[str(bp)] = bp
                        self.ctx.mark_briefing_modified()

                    items.append(LayoutItem(
                        uid="briefing:cns_overlay",
                        title="暗夜悬浮组 · 意识国家联合体",
                        source="briefing",
                        anchor="tl",
                        x=int(spec.get("x", 2920)),
                        y=int(spec.get("y", 100)),
                        w=cw,
                        h=860,
                        color="#4AD692",
                        apply_fn=_apply_cns,
                    ))

                if p.get("show_history", True) and bdata.get("history_sidebar", {}).get("enabled", True):
                    spec = bdata["history_sidebar"]

                    def _apply_hist(nx: int, ny: int, sp=spec, bp=bpath) -> None:
                        sp["text_x"] = nx
                        sp["text_y"] = ny
                        self._dirty_briefing_paths[str(bp)] = bp
                        self.ctx.mark_briefing_modified()

                    items.append(LayoutItem(
                        uid="briefing:history_sidebar",
                        title="暗夜左侧梗概文字",
                        source="briefing",
                        anchor="tl",
                        x=int(spec.get("text_x", 115)),
                        y=int(spec.get("text_y", 310)),
                        w=int(spec.get("text_width", 985)),
                        h=2600,
                        color="#D9B978",
                        apply_fn=_apply_hist,
                    ))

        return items

    # ------------------------------------------------------------------
    # 界面与画布叠加层刷新
    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self._items = self._collect_items()
        prev_uid = self._selected_uid
        self._list.blockSignals(True)
        self._list.clear()
        sel_row = -1
        for i, item in enumerate(self._items):
            self._list.addItem(QListWidgetItem(f"{item.title}   ({item.x}, {item.y})"))
            if item.uid == prev_uid:
                sel_row = i
        if sel_row < 0 and self._items:
            sel_row = 0
        if sel_row >= 0:
            self._list.setCurrentRow(sel_row)
            self._selected_uid = self._items[sel_row].uid
        else:
            self._selected_uid = None
        self._list.blockSignals(False)

        self._sync_spinboxes()
        if self.isVisible():
            self._redraw_overlays()
        else:
            self._clear_overlays()
        self._update_buttons()

    def _current_item(self) -> Optional[LayoutItem]:
        for it in self._items:
            if it.uid == self._selected_uid:
                return it
        return None

    def _sync_spinboxes(self) -> None:
        item = self._current_item()
        self._updating_spin = True
        enabled = item is not None
        self._spin_x.setEnabled(enabled)
        self._spin_y.setEnabled(enabled)
        self._btn_focus.setEnabled(enabled)
        if item is not None:
            xy = self._drag_current_xy if (self._drag_uid == item.uid and self._drag_current_xy) else (item.x, item.y)
            self._spin_x.setValue(xy[0])
            self._spin_y.setValue(xy[1])
            src_map = {"theme": "当前主题 theme.json", "factions": "data/factions.json", "briefing": "专题素材 JSON"}
            self._source_lbl.setText(src_map.get(item.source, item.source))
        else:
            self._source_lbl.setText("-")
        self._updating_spin = False

    def _clear_overlays(self) -> None:
        scene = self.view.scene()
        for mapping in (self._overlay_rects, self._overlay_tag_bgs, self._overlay_labels):
            for gfx in mapping.values():
                scene.removeItem(gfx)
            mapping.clear()

    def _redraw_overlays(self) -> None:
        self._clear_overlays()
        if not self.isVisible():
            return
        scene = self.view.scene()
        label_font = QFont()
        label_font.setPointSize(10)
        label_font.setBold(True)

        for item in self._items:
            is_sel = item.uid == self._selected_uid
            override = self._drag_current_xy if item.uid == self._drag_uid else None
            rect = item.rect(override)

            col = QColor("#FFAA19" if is_sel else item.color)
            pen = QPen(col, 2.5 if is_sel else 1.6, Qt.PenStyle.SolidLine if is_sel else Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            fill = QColor(col.red(), col.green(), col.blue(), 36 if is_sel else 16)

            box = scene.addRect(rect, pen, QBrush(fill))
            box.setZValue(9 if is_sel else 8)
            self._overlay_rects[item.uid] = box

            # 左上角清晰标签（忽略画布缩放，始终保持清晰可读）
            lbl = QGraphicsSimpleTextItem(item.title)
            lbl.setFont(label_font)
            lbl.setBrush(QBrush(QColor("#11161D" if is_sel else "#F4F7FA")))
            lbl.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            lbl.setPos(rect.left(), max(0.0, rect.top()))
            lbl.setZValue(11 if is_sel else 10)

            br = lbl.boundingRect()
            bg = QGraphicsRectItem(br.adjusted(-5, -2, 5, 2))
            bg.setBrush(QBrush(QColor("#FFAA19" if is_sel else "#1B2430")))
            bg.setPen(QPen(col, 1))
            bg.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
            bg.setPos(rect.left(), max(0.0, rect.top()))
            bg.setZValue(10.5 if is_sel else 9.5)

            scene.addItem(bg)
            scene.addItem(lbl)
            self._overlay_tag_bgs[item.uid] = bg
            self._overlay_labels[item.uid] = lbl

    def _update_buttons(self) -> None:
        self._btn_undo.setEnabled(bool(self._history))
        self._btn_save.setEnabled(self.dirty)

    # ------------------------------------------------------------------
    # 列表与输入框交互
    # ------------------------------------------------------------------
    def _on_list_selected(self, row: int) -> None:
        if 0 <= row < len(self._items):
            self._selected_uid = self._items[row].uid
        else:
            self._selected_uid = None
        self._sync_spinboxes()
        self._redraw_overlays()

    def _on_spin_committed(self) -> None:
        if self._updating_spin:
            return
        item = self._current_item()
        if item is None:
            return
        nx, ny = int(self._spin_x.value()), int(self._spin_y.value())
        if (nx, ny) == (item.x, item.y):
            return
        self._commit_move(item, nx, ny)

    def _focus_selected(self) -> None:
        item = self._current_item()
        if item is None:
            return
        r = item.rect()
        self.view.focus_on_rect(int(r.left()), int(r.top()), int(r.right()), int(r.bottom()), margin=140)

    def _commit_move(self, item: LayoutItem, nx: int, ny: int) -> None:
        nx = max(0, min(self.ctx.width, nx))
        ny = max(0, min(self.ctx.height, ny))
        self._history.append((item.uid, item.x, item.y, item.apply_fn, item.source))
        self._history = self._history[-50:]
        item.apply_fn(nx, ny)
        self._dirty_sources.add(item.source)
        self.refresh()
        self.changed.emit()

    def undo_last(self) -> None:
        if not self._history:
            return
        uid, ox, oy, apply_fn, source = self._history.pop()
        apply_fn(ox, oy)
        self._selected_uid = uid
        self._dirty_sources.add(source)
        self.refresh()
        self.changed.emit()

    def save_changes(self) -> None:
        if not self._dirty_sources:
            self._update_buttons()
            return
        saved_targets: List[str] = []
        try:
            if "theme" in self._dirty_sources:
                p = self._save_theme_cb()
                saved_targets.append(p.name)
            if "factions" in self._dirty_sources:
                self.ctx.save_factions_data()
                saved_targets.append(self.ctx.factions_path.name)
            if "briefing" in self._dirty_sources:
                for bpath in list(self._dirty_briefing_paths.values()):
                    if self.ctx.save_draft_json(bpath):
                        saved_targets.append(bpath.name)
        except Exception as exc:
            QMessageBox.critical(self, "保存版面失败", str(exc))
            return

        self._dirty_sources.clear()
        self._dirty_briefing_paths.clear()
        self._update_buttons()
        self.saved_message.emit(f"版面位置已保存到：{', '.join(saved_targets)}")

    # ------------------------------------------------------------------
    # 画布左键拖拽拦截（滚轮、右键、空格平移仍归画布）
    # ------------------------------------------------------------------
    def _hit_test(self, pt: QPointF) -> Optional[LayoutItem]:
        hits = [it for it in self._items if it.rect().contains(pt)]
        if not hits:
            return None
        # 若多个选框重叠，优先命中面积更小的摆件（方便选中嵌套元素）
        hits.sort(key=lambda it: (it.w * it.h, it.uid != self._selected_uid))
        return hits[0]

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            return False
        if not self.isVisible() or not self._items:
            return False
        if kind == QEvent.Type.MouseMove and self._drag_uid is None:
            return False
        if kind != QEvent.Type.MouseMove and event.button() != Qt.MouseButton.LeftButton:
            return False
        if kind == QEvent.Type.MouseButtonPress and self.view._space_down:
            return False

        scene_pt = self.view.mapToScene(event.position().toPoint())

        if kind == QEvent.Type.MouseButtonPress:
            hit = self._hit_test(scene_pt)
            if hit is None:
                # 在版面页空白处左击不切走标签页，避免拖拽微偏时误选省份
                return True
            self._selected_uid = hit.uid
            self._drag_uid = hit.uid
            self._drag_start_item_xy = (hit.x, hit.y)
            self._drag_start_scene = scene_pt
            self._drag_current_xy = (hit.x, hit.y)
            for idx, it in enumerate(self._items):
                if it.uid == hit.uid:
                    self._list.blockSignals(True)
                    self._list.setCurrentRow(idx)
                    self._list.blockSignals(False)
                    break
            self._sync_spinboxes()
            self._redraw_overlays()
            return True

        if kind == QEvent.Type.MouseMove and self._drag_uid is not None:
            dx = round(scene_pt.x() - self._drag_start_scene.x())
            dy = round(scene_pt.y() - self._drag_start_scene.y())
            nx = max(0, min(self.ctx.width, self._drag_start_item_xy[0] + dx))
            ny = max(0, min(self.ctx.height, self._drag_start_item_xy[1] + dy))
            self._drag_current_xy = (nx, ny)
            self._sync_spinboxes()
            self._redraw_overlays()
            return True

        if kind == QEvent.Type.MouseButtonRelease and self._drag_uid is not None:
            item = self._current_item()
            final_xy = self._drag_current_xy
            self._drag_uid = None
            self._drag_current_xy = None
            if item is not None and final_xy is not None and final_xy != (item.x, item.y):
                self._commit_move(item, final_xy[0], final_xy[1])
            else:
                self._redraw_overlays()
            return True

        return False
