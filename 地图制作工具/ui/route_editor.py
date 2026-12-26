"""轻量线路编辑页。临时控制柄只在视口显示，导出始终走正式管线。"""

from copy import deepcopy

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QGraphicsItem, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from engine.routes import KINDS, control_points, route_path, save_routes, validate_routes, visible_segments


class RouteEditor(QWidget):
    changed = Signal()

    def __init__(self, ctx, view):
        super().__init__()
        self.ctx, self.view = ctx, view
        self.history = []
        self.drag = None
        self.selected = None
        self.handles = []
        pen = QPen(QColor("#FFAA19"), 2)
        pen.setCosmetic(True)
        self.preview = view.scene().addPath(QPainterPath(), pen)
        self.preview.setZValue(7)
        view.viewport().installEventFilter(self)

        layout = QVBoxLayout(self)
        self.chooser = QComboBox()
        self.chooser.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.chooser.currentIndexChanged.connect(self.select)
        layout.addWidget(self.chooser)
        self.form = QWidget()
        form = QFormLayout(self.form)
        self.name = QLineEdit()
        self.name.editingFinished.connect(self.rename)
        self.name.textEdited.connect(lambda: self.save.setEnabled(True))
        form.addRow("线路名称", self.name)
        self.kind = QComboBox()
        for key, title in KINDS.items():
            self.kind.addItem(title, key)
        self.kind.activated.connect(lambda: self.set_value("kind", self.kind.currentData()))
        form.addRow("通路类型", self.kind)
        self.options = {}
        for key, title in (("enabled", "参与出图"), ("smooth", "转角平滑"), ("arrow", "终点箭头")):
            box = QCheckBox(title)
            box.clicked.connect(lambda checked, k=key: self.set_value(k, checked))
            self.options[key] = box
            form.addRow(box)
        self.position = QSpinBox()
        self.position.setRange(0, 100)
        self.position.setSuffix(" %")
        self.position.editingFinished.connect(self.change_position)
        self.position.valueChanged.connect(lambda: self.save.setEnabled(True))
        form.addRow("编号沿线位置", self.position)
        self.info = QLabel()
        self.info.setWordWrap(True)
        form.addRow(self.info)
        self.check = QLabel()
        self.check.setWordWrap(True)
        form.addRow(self.check)
        focus = QPushButton("聚焦整条线路")
        focus.clicked.connect(self.focus_route)
        form.addRow(focus)
        self.point_info = QLabel()
        self.point_info.setWordWrap(True)
        form.addRow(self.point_info)
        self.remove = QPushButton("移除选中节点")
        self.remove.clicked.connect(self.remove_point)
        form.addRow(self.remove)
        layout.addWidget(self.form)
        tip = QLabel("拖动节点调整位置；Shift + 左键在附近线段插入拐点。"
                     "蓝点为命名节点，所有引用它的线路一起移动；白点只改变当前线。")
        tip.setWordWrap(True)
        layout.addWidget(tip)
        layout.addStretch()
        buttons = QHBoxLayout()
        self.undo = QPushButton("撤销上一步")
        self.undo.clicked.connect(self.revert)
        self.save = QPushButton("保存线路 (Ctrl+S)")
        self.save.clicked.connect(self.save_changes)
        buttons.addWidget(self.undo)
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self.reload()

    @property
    def current(self):
        return self.ctx.route_data["routes"].get(self.chooser.currentData())

    @property
    def dirty(self):
        return self.ctx.route_data != self.saved

    def reload(self):
        self.saved = deepcopy(self.ctx.route_data)
        self.history.clear()
        self.populate(self.chooser.currentData())

    def populate(self, key):
        self.chooser.blockSignals(True)
        self.chooser.clear()
        for i, (rid, route) in enumerate(self.ctx.route_data["routes"].items(), 1):
            self.chooser.addItem(f"{i:02}  {route['name']}", rid)
        self.chooser.setCurrentIndex(max(0, self.chooser.findData(key)))
        self.chooser.blockSignals(False)
        self.select()

    def select(self):
        self.selected = self.drag = None
        self.undo.setEnabled(bool(self.history))
        self.form.setEnabled(bool(self.current))
        route = self.current
        if route:
            self.name.setText(route["name"])
            self.kind.setCurrentIndex(self.kind.findData(route["kind"]))
            for key, box in self.options.items():
                box.setChecked(route.get(key, key != "arrow"))
            self.position.setValue(round(100 * route.get("badge_at", 0.5)))
            self.chooser.setItemText(self.chooser.currentIndex(), f"{self.chooser.currentIndex()+1:02}  {route['name']}")
            self.info.setText(f"{route.get('note', '')}\n依据：{route.get('source', '未填写')}")
        self.save.setEnabled(self.dirty)
        self.redraw()

    def showEvent(self, event):
        super().showEvent(event)
        self.redraw()

    def hideEvent(self, event):
        self.drag = None
        self.preview.hide()
        for handle in self.handles:
            handle.hide()
        super().hideEvent(event)

    def redraw(self):
        route = self.current
        self.preview.hide()
        for handle in self.handles:
            handle.hide()
        if not route or not self.isVisible():
            return
        points = control_points(self.ctx, route)
        if self.drag:
            points[self.selected] = self.drag
        path = route_path(self.ctx, route, points)
        self.check_path(path, route["kind"])
        shape = QPainterPath()
        for section in visible_segments(path, self.ctx.width):
            shape.moveTo(*section[0])
            for x, y in section[1::3]:
                shape.lineTo(x, y)
            shape.lineTo(*section[-1])
        self.preview.setPath(shape)
        self.preview.show()
        for i, (x, y) in enumerate(points):
            if i >= len(self.handles):
                handle = self.view.scene().addEllipse(-6, -6, 12, 12, QPen(QColor("#142741"), 2))
                handle.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                handle.setZValue(8)
                self.handles.append(handle)
            handle = self.handles[i]
            handle.setPos(x, y)
            color = "#49C7FF" if isinstance(route["points"][i], str) else "#FFFFFF"
            handle.setBrush(QColor("#FFAA19" if i == self.selected else color))
            handle.show()
        self.remove.setEnabled(self.selected is not None and len(points) > 2)
        if self.selected is not None:
            raw = route["points"][self.selected]
            title = raw if isinstance(raw, str) else f"拐点 {self.selected + 1}"
            self.point_info.setText(f"{title} · {self.ctx.format_lonlat(*points[self.selected])}")
        else:
            self.point_info.setText(f"共 {len(points)} 个节点")

    def check_path(self, path, kind):
        """沿曲线读掩码。允许海运两端落在岸上，不自动吸附或修改用户的路线。"""
        xs, ys = np.rint(path).astype(int).T
        xs %= self.ctx.width
        if (ys < 0).any() or (ys >= self.ctx.height).any():
            self.check.setText("部分线路超出地图纬度范围")
            return
        mismatch = self.ctx.land_mask[ys, xs] == (kind == "sea")
        if kind == "sea":
            mismatch[[0, -1]] = False
        if mismatch.any():
            i = int(mismatch.argmax())
            reason = "海运穿陆" if kind == "sea" else "陆路经过海面"
            self.check.setText(f"{reason}：{self.ctx.format_lonlat(xs[i], ys[i])}")
        else:
            self.check.setText("线路中心与海陆底图相符")

    def focus_route(self):
        x, y = zip(*control_points(self.ctx, self.current))
        self.view.focus_on_rect(min(x), min(y), max(x), max(y))

    def remember(self):
        self.history.append((self.chooser.currentData(), deepcopy(self.ctx.route_data)))
        self.history = self.history[-50:]

    def commit(self):
        self.ctx.route_version += 1
        self.select()
        self.changed.emit()

    def revert(self):
        if self.history:
            key, self.ctx.route_data = self.history.pop()
            self.populate(key)
            self.commit()

    def save_changes(self):
        if not self.dirty:
            self.save.setEnabled(False)
            return
        try:
            validate_routes(self.ctx.route_data, self.ctx.factions)
            save_routes(self.ctx.routes_path, self.ctx.route_data)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "保存线路失败", str(exc))
            return
        self.saved = deepcopy(self.ctx.route_data)
        self.save.setEnabled(False)

    def rename(self):
        if self.current:
            self.set_value("name", self.name.text().strip() or self.current["name"])

    def change_position(self):
        if self.current and self.position.value() != round(self.current.get("badge_at", .5)*100):
            self.set_value("badge_at", self.position.value() / 100)

    def set_value(self, key, value):
        if self.current and self.current.get(key) != value:
            self.remember()
            self.current[key] = value
            self.commit()

    def remove_point(self):
        if self.selected is not None and len(self.current["points"]) > 2:
            self.remember()
            self.current["points"].pop(self.selected)
            self.commit()

    def eventFilter(self, obj, event):
        # 只接管本页的左键；滚轮、右键复制、空格拖动继续交给地图画布。
        kind = event.type()
        if kind not in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease):
            return False
        if not self.isVisible() or not self.current:
            return False
        if kind == QEvent.MouseMove and not self.drag:
            return False
        if kind != QEvent.MouseMove and event.button() != Qt.LeftButton:
            return False
        pos = event.position().toPoint()
        point = self.view.mapToScene(pos)
        xy = (max(0, min(self.ctx.width-1, int(point.x()))), max(0, min(self.ctx.height-1, int(point.y()))))
        coords = [round(v, 6) for v in self.ctx.pixel_to_lonlat(*xy)]
        raw = self.current["points"]
        if kind == QEvent.MouseButtonPress:
            if self.view._space_down:
                return False
            points = np.array(control_points(self.ctx, self.current))
            if event.modifiers() & Qt.ShiftModifier:
                vectors = np.diff(points, axis=0)
                rel = xy - points[:-1]
                t = np.sum(rel*vectors, axis=1) / np.maximum(1, np.sum(vectors**2, axis=1))
                distances = np.linalg.norm(rel - vectors*np.clip(t, 0, 1)[:, None], axis=1)
                self.remember()
                raw.insert(int(distances.argmin())+1, coords)
                self.commit()
                return True
            distances = [(self.view.mapFromScene(QPointF(*p)) - pos).manhattanLength() for p in points]
            self.selected = int(np.argmin(distances)) if min(distances) <= 14 else None
            self.drag = tuple(points[self.selected]) if self.selected is not None else None
            self.pressed = pos
            self.redraw()
        elif self.drag:
            if kind == QEvent.MouseMove:
                self.drag = xy
                self.redraw()
            else:
                self.drag = None
                if pos != self.pressed:
                    self.remember()
                    key = raw[self.selected]
                    if isinstance(key, str):
                        self.ctx.route_data["nodes"][key] = coords
                    else:
                        raw[self.selected] = coords
                    self.commit()
                else:
                    self.redraw()
        else:
            return False
        return True
