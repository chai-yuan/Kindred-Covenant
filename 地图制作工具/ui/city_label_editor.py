"""城市与文字标注可视化编辑页：支持自由增删/拖拽城市、拖拽与调整国名标注及自定义地图文字。

临时选框与点位控制柄仅在视口显示，导出 PNG 始终走正式渲染管线。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple
import uuid

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsSimpleTextItem,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from engine.step import StepRegistry
from engine.steps.cities import CITY_TIERS, LABEL_ANCHORS, default_offset_for_anchor
from ui.inspector_panel import ColorPickerWidget

_TIER_BADGE = {"capital": "首都", "major": "重要", "town": "城镇"}


class CityLabelEditor(QWidget):
    """右侧「城市与标注」页：统一管理城市、国名标注与自定义文字的增删改与画布拖拽。"""

    changed = Signal()
    saved_message = Signal(str)

    def __init__(self, ctx, pipeline, view, get_theme_id_cb, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.pipeline = pipeline
        self.view = view
        self._get_theme_id = get_theme_id_cb

        self._mode: str = "cities"  # "cities" | "nations" | "custom"
        self._adding: bool = False
        self._selected_id: Optional[str] = None
        self._updating_ui: bool = False
        self._dirty_cities: bool = False
        self._dirty_nations: bool = False
        self._history: List[Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Dict[str, Any]]]] = []

        # 画布拖拽状态
        self._drag_id: Optional[str] = None
        self._drag_start_xy: Tuple[int, int] = (0, 0)
        self._drag_start_scene: QPointF = QPointF()
        self._drag_cur_xy: Optional[Tuple[int, int]] = None
        self._overlays: List[QGraphicsItem] = []

        # 缓存当前可见国家列表
        self._nation_ids: List[str] = []

        view.installEventFilter(self)
        view.viewport().installEventFilter(self)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # 模式切换行
        mode_row = QHBoxLayout()
        self._mode_combo = QComboBox()
        self._mode_combo.addItem("城市与地标（增删 / 拖拽）", "cities")
        self._mode_combo.addItem("国名文字标注（拖拽 / 字号 / 引线）", "nations")
        self._mode_combo.addItem("自定义地图文字（大洋 / 区域注记）", "custom")
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_row.addWidget(self._mode_combo, 1)
        layout.addLayout(mode_row)

        # 操作按钮行
        act_row = QHBoxLayout()
        self._btn_add = QPushButton("+ 点击地图新增")
        self._btn_add.setCheckable(True)
        self._btn_add.toggled.connect(self._on_add_toggled)
        self._btn_del = QPushButton("删除选中")
        self._btn_del.clicked.connect(self._delete_selected)
        self._btn_focus = QPushButton("聚焦")
        self._btn_focus.clicked.connect(self._focus_selected)
        act_row.addWidget(self._btn_add, 2)
        act_row.addWidget(self._btn_del, 1)
        act_row.addWidget(self._btn_focus, 1)
        layout.addLayout(act_row)

        self._list = QListWidget()
        self._list.setMaximumHeight(210)
        self._list.currentRowChanged.connect(self._on_list_selected)
        layout.addWidget(self._list)

        # 三套属性表单
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_city_form())
        self._stack.addWidget(self._build_nation_form())
        self._stack.addWidget(self._build_custom_form())
        layout.addWidget(self._stack, 1)

        self._tip = QLabel()
        self._tip.setWordWrap(True)
        self._tip.setStyleSheet("color: #a8b0bc; font-size: 12px;")
        layout.addWidget(self._tip)

        btn_row = QHBoxLayout()
        self._btn_undo = QPushButton("撤销上一步")
        self._btn_undo.clicked.connect(self.undo_last)
        self._btn_save = QPushButton("保存城市与标注 (Ctrl+S)")
        self._btn_save.clicked.connect(self.save_changes)
        btn_row.addWidget(self._btn_undo)
        btn_row.addWidget(self._btn_save)
        layout.addLayout(btn_row)

        self._update_tip()
        self._update_buttons()

    def _build_city_form(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 4, 0, 4)

        self._c_name = QLineEdit()
        self._c_name.editingFinished.connect(self._apply_city_form)
        self._c_tier = QComboBox()
        for val, lbl in CITY_TIERS:
            self._c_tier.addItem(lbl, val)
        self._c_tier.activated.connect(self._apply_city_form)

        chk_row = QWidget()
        ch = QHBoxLayout(chk_row)
        ch.setContentsMargins(0, 0, 0, 0)
        self._c_enabled = QCheckBox("显示点位")
        self._c_enabled.clicked.connect(self._apply_city_form)
        self._c_show_lbl = QCheckBox("显示名称")
        self._c_show_lbl.clicked.connect(self._apply_city_form)
        ch.addWidget(self._c_enabled)
        ch.addWidget(self._c_show_lbl)

        self._c_anchor = QComboBox()
        for val, lbl in LABEL_ANCHORS:
            self._c_anchor.addItem(lbl, val)
        self._c_anchor.activated.connect(self._on_city_anchor_changed)

        off_row = QWidget()
        oh = QHBoxLayout(off_row)
        oh.setContentsMargins(0, 0, 0, 0)
        self._c_off_x = QSpinBox()
        self._c_off_x.setRange(-300, 300)
        self._c_off_x.editingFinished.connect(self._apply_city_form)
        self._c_off_y = QSpinBox()
        self._c_off_y.setRange(-300, 300)
        self._c_off_y.editingFinished.connect(self._apply_city_form)
        oh.addWidget(QLabel("X"))
        oh.addWidget(self._c_off_x, 1)
        oh.addWidget(QLabel("Y"))
        oh.addWidget(self._c_off_y, 1)

        xy_row = QWidget()
        xh = QHBoxLayout(xy_row)
        xh.setContentsMargins(0, 0, 0, 0)
        self._c_x = QSpinBox()
        self._c_x.setRange(0, self.ctx.width)
        self._c_x.editingFinished.connect(self._apply_city_form)
        self._c_y = QSpinBox()
        self._c_y.setRange(0, self.ctx.height)
        self._c_y.editingFinished.connect(self._apply_city_form)
        xh.addWidget(QLabel("X"))
        xh.addWidget(self._c_x, 1)
        xh.addWidget(QLabel("Y"))
        xh.addWidget(self._c_y, 1)

        self._c_light = QDoubleSpinBox()
        self._c_light.setRange(0.3, 3.0)
        self._c_light.setSingleStep(0.1)
        self._c_light.editingFinished.connect(self._apply_city_form)

        self._c_note = QLineEdit()
        self._c_note.editingFinished.connect(self._apply_city_form)

        f.addRow("城市名称", self._c_name)
        f.addRow("城市级别", self._c_tier)
        f.addRow("显示开关", chk_row)
        f.addRow("文字方位", self._c_anchor)
        f.addRow("文字偏移", off_row)
        f.addRow("像素坐标", xy_row)
        f.addRow("暗夜灯光", self._c_light)
        f.addRow("备注", self._c_note)
        return w

    def _build_nation_form(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 4, 0, 4)

        self._n_name = QLineEdit()
        self._n_name.editingFinished.connect(self._apply_nation_form)
        self._n_short = QLineEdit()
        self._n_short.editingFinished.connect(self._apply_nation_form)

        chk_row = QWidget()
        ch = QHBoxLayout(chk_row)
        ch.setContentsMargins(0, 0, 0, 0)
        self._n_show = QCheckBox("显示国名")
        self._n_show.clicked.connect(self._apply_nation_form)
        self._n_leader = QCheckBox("指向质心引线")
        self._n_leader.clicked.connect(self._apply_nation_form)
        ch.addWidget(self._n_show)
        ch.addWidget(self._n_leader)

        self._n_scale = QDoubleSpinBox()
        self._n_scale.setRange(0.30, 2.00)
        self._n_scale.setSingleStep(0.05)
        self._n_scale.setDecimals(2)
        self._n_scale.editingFinished.connect(self._apply_nation_form)

        xy_row = QWidget()
        xh = QHBoxLayout(xy_row)
        xh.setContentsMargins(0, 0, 0, 0)
        self._n_x = QSpinBox()
        self._n_x.setRange(0, self.ctx.width)
        self._n_x.editingFinished.connect(self._apply_nation_form)
        self._n_y = QSpinBox()
        self._n_y.setRange(0, self.ctx.height)
        self._n_y.editingFinished.connect(self._apply_nation_form)
        xh.addWidget(QLabel("X"))
        xh.addWidget(self._n_x, 1)
        xh.addWidget(QLabel("Y"))
        xh.addWidget(self._n_y, 1)

        self._n_reset_btn = QPushButton("重置为自动质心位置")
        self._n_reset_btn.clicked.connect(self._reset_nation_pos)

        self._n_scope_lbl = QLabel()
        self._n_scope_lbl.setWordWrap(True)
        self._n_scope_lbl.setStyleSheet("color: #9ec5ff; font-size: 12px;")

        f.addRow("国家全称", self._n_name)
        f.addRow("国家简称", self._n_short)
        f.addRow("显示选项", chk_row)
        f.addRow("字号倍率", self._n_scale)
        f.addRow("标注坐标", xy_row)
        f.addRow("", self._n_reset_btn)
        f.addRow("当前定位", self._n_scope_lbl)
        return w

    def _build_custom_form(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 4, 0, 4)

        self._t_text = QLineEdit()
        self._t_text.editingFinished.connect(self._apply_custom_form)

        self._t_enabled = QCheckBox("参与出图")
        self._t_enabled.clicked.connect(self._apply_custom_form)

        self._t_size = QSpinBox()
        self._t_size.setRange(12, 160)
        self._t_size.setSingleStep(2)
        self._t_size.editingFinished.connect(self._apply_custom_form)

        self._t_use_custom_col = QCheckBox("自定义文字颜色")
        self._t_use_custom_col.clicked.connect(self._apply_custom_form)
        self._t_color = ColorPickerWidget("#2E5D7A")
        self._t_color.color_changed.connect(lambda _c: self._apply_custom_form())

        xy_row = QWidget()
        xh = QHBoxLayout(xy_row)
        xh.setContentsMargins(0, 0, 0, 0)
        self._t_x = QSpinBox()
        self._t_x.setRange(0, self.ctx.width)
        self._t_x.editingFinished.connect(self._apply_custom_form)
        self._t_y = QSpinBox()
        self._t_y.setRange(0, self.ctx.height)
        self._t_y.editingFinished.connect(self._apply_custom_form)
        xh.addWidget(QLabel("X"))
        xh.addWidget(self._t_x, 1)
        xh.addWidget(QLabel("Y"))
        xh.addWidget(self._t_y, 1)

        f.addRow("文字内容", self._t_text)
        f.addRow("显示开关", self._t_enabled)
        f.addRow("字号 (px)", self._t_size)
        f.addRow("", self._t_use_custom_col)
        f.addRow("文字颜色", self._t_color)
        f.addRow("像素坐标", xy_row)
        return w

    @property
    def dirty(self) -> bool:
        return self._dirty_cities or self._dirty_nations

    def _active_label_step_cls(self):
        for cfg in reversed(self.pipeline.steps):
            if not cfg.enabled:
                continue
            try:
                cls = StepRegistry.get(cfg.step_type)
            except KeyError:
                continue
            if cls.label_pos_field:
                return cls
        return None

    def _label_pos_field(self) -> str:
        cls = self._active_label_step_cls()
        return cls.label_pos_field if cls and cls.label_pos_field else "label_pos"

    def _uses_custom_label_field(self) -> bool:
        return self._label_pos_field() != "label_pos"

    def clear_state(self) -> None:
        self._dirty_cities = False
        self._dirty_nations = False
        self._history.clear()
        self._drag_id = None
        self._drag_cur_xy = None
        self._btn_add.setChecked(False)
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def hideEvent(self, event) -> None:
        self._btn_add.setChecked(False)
        self._drag_id = None
        self._drag_cur_xy = None
        self._clear_overlays()
        self.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        super().hideEvent(event)

    # ------------------------------------------------------------------
    # 数据访问辅助
    # ------------------------------------------------------------------
    def _visible_nation_ids(self) -> List[str]:
        pixels: Dict[str, int] = {}
        for pkey, st in self.ctx.province_stats.items():
            nid = self.ctx.provinces.get(pkey, {}).get("nation_id", st.raw_nation_hex)
            if nid and nid != "#000000":
                pixels[nid] = pixels.get(nid, 0) + st.pixel_count
        ids = [nid for nid in self.ctx.nations if pixels.get(nid, 0) >= 1500]
        ids.sort(key=lambda nid: self.ctx.nations[nid].get("name", nid))
        return ids

    def _nation_display_pos(self, nid: str) -> Tuple[int, int]:
        cls = self._active_label_step_cls()
        if cls is not None:
            pos = cls.resolve_nation_label_pos(self.ctx, nid)
            if pos is not None:
                return int(pos[0]), int(pos[1])
        base = self.ctx.get_nation_centroid(nid) or (0, 0)
        return int(base[0]), int(base[1])

    def _find_city(self, cid: Optional[str]) -> Optional[Dict[str, Any]]:
        for c in self.ctx.cities:
            if c.get("id") == cid:
                return c
        return None

    def _find_custom(self, lid: Optional[str]) -> Optional[Dict[str, Any]]:
        for cl in self.ctx.custom_labels:
            if cl.get("id") == lid:
                return cl
        return None

    def _remember(self) -> None:
        self._history.append((
            self._mode,
            deepcopy(self.ctx.cities),
            deepcopy(self.ctx.custom_labels),
            deepcopy(self.ctx.nations),
        ))
        self._history = self._history[-40:]

    # ------------------------------------------------------------------
    # 界面刷新与画布叠加层
    # ------------------------------------------------------------------
    def _on_mode_changed(self, _idx: int) -> None:
        self._mode = str(self._mode_combo.currentData() or "cities")
        self._btn_add.setChecked(False)
        self._selected_id = None
        self._stack.setCurrentIndex({"cities": 0, "nations": 1, "custom": 2}[self._mode])
        self._update_tip()
        self.refresh()

    def _on_add_toggled(self, checked: bool) -> None:
        self._adding = checked
        if self.isVisible():
            self.view.viewport().setCursor(
                Qt.CursorShape.CrossCursor if checked else Qt.CursorShape.ArrowCursor
            )
        self._update_tip()

    def _update_tip(self) -> None:
        if self._adding:
            target = "城市" if self._mode == "cities" else "文字标注"
            self._tip.setText(f"放置模式已开启：请在左侧地图上左键点击放置新{target}（再点按钮或按 Esc 退出）。")
        elif self._mode == "cities":
            self._tip.setText("拖动地图上的城市圆环可自由移动；点上方「+ 点击地图新增」可左击放置新城市，Ctrl+S 保存到 cities.json。")
        elif self._mode == "nations":
            scope = "当前主题独立坐标（不破坏常规图）" if self._uses_custom_label_field() else "通用国名坐标"
            self._tip.setText(f"拖动地图上的国名虚线框即可微调位置（当前编辑：{scope}），支持改名、调字号倍率与引线，Ctrl+S 保存到 nations.json。")
        else:
            self._tip.setText("点上方「+ 点击地图新增」在海面或山脉上放置自由文字注记，拖动虚线框调整位置，Ctrl+S 保存。")

    def refresh(self) -> None:
        self._updating_ui = True
        can_add = self._mode in ("cities", "custom")
        self._btn_add.setVisible(can_add)
        self._btn_del.setVisible(can_add)
        if not can_add and self._btn_add.isChecked():
            self._btn_add.setChecked(False)

        self._list.blockSignals(True)
        self._list.clear()
        sel_row = -1

        if self._mode == "cities":
            for i, c in enumerate(self.ctx.cities):
                cid = c.setdefault("id", f"city_{i}")
                badge = _TIER_BADGE.get(str(c.get("tier", "major")), "城市")
                off_tag = "" if c.get("enabled", True) else " [隐]"
                pos = c.get("pos", [0, 0])
                self._list.addItem(QListWidgetItem(f"[{badge}] {c.get('name', '未命名')}{off_tag}  ({int(pos[0])}, {int(pos[1])})"))
                if cid == self._selected_id:
                    sel_row = i
            if sel_row < 0 and self.ctx.cities:
                sel_row = 0
                self._selected_id = self.ctx.cities[0]["id"]
        elif self._mode == "nations":
            self._nation_ids = self._visible_nation_ids()
            for i, nid in enumerate(self._nation_ids):
                nd = self.ctx.nations[nid]
                pos = self._nation_display_pos(nid)
                off_tag = "" if nd.get("show_label", True) else " [隐]"
                self._list.addItem(QListWidgetItem(f"{nd.get('name', nid)}{off_tag}  ({pos[0]}, {pos[1]})"))
                if nid == self._selected_id:
                    sel_row = i
            if sel_row < 0 and self._nation_ids:
                sel_row = 0
                self._selected_id = self._nation_ids[0]
        else:
            for i, cl in enumerate(self.ctx.custom_labels):
                lid = cl.setdefault("id", f"label_{i}")
                pos = cl.get("pos", [0, 0])
                off_tag = "" if cl.get("enabled", True) else " [隐]"
                self._list.addItem(QListWidgetItem(f"{cl.get('text', '未命名')}{off_tag}  ({int(pos[0])}, {int(pos[1])})"))
                if lid == self._selected_id:
                    sel_row = i
            if sel_row < 0 and self.ctx.custom_labels:
                sel_row = 0
                self._selected_id = self.ctx.custom_labels[0]["id"]

        if sel_row >= 0:
            self._list.setCurrentRow(sel_row)
        else:
            self._selected_id = None
        self._list.blockSignals(False)

        self._populate_form()
        self._updating_ui = False
        if self.isVisible():
            self._redraw_overlays()
        else:
            self._clear_overlays()
        self._update_buttons()

    def _populate_form(self) -> None:
        if self._mode == "cities":
            c = self._find_city(self._selected_id)
            self._stack.widget(0).setEnabled(c is not None)
            self._btn_del.setEnabled(c is not None)
            self._btn_focus.setEnabled(c is not None)
            if c is None:
                return
            xy = self._drag_cur_xy if (self._drag_id == c["id"] and self._drag_cur_xy) else (int(c["pos"][0]), int(c["pos"][1]))
            self._c_name.setText(str(c.get("name", "")))
            t_idx = self._c_tier.findData(str(c.get("tier", "major")))
            self._c_tier.setCurrentIndex(max(0, t_idx))
            self._c_enabled.setChecked(bool(c.get("enabled", True)))
            self._c_show_lbl.setChecked(bool(c.get("show_label", True)))
            a_idx = self._c_anchor.findData(str(c.get("label_anchor", "lm")))
            self._c_anchor.setCurrentIndex(max(0, a_idx))
            off = c.get("label_offset") or list(default_offset_for_anchor(str(c.get("label_anchor", "lm")), str(c.get("tier", "major"))))
            self._c_off_x.setValue(int(off[0]))
            self._c_off_y.setValue(int(off[1]))
            self._c_x.setValue(xy[0])
            self._c_y.setValue(xy[1])
            self._c_light.setValue(float(c.get("light_scale", 1.35)))
            self._c_note.setText(str(c.get("note", "")))

        elif self._mode == "nations":
            nid = self._selected_id if self._selected_id in self.ctx.nations else None
            self._stack.widget(1).setEnabled(nid is not None)
            self._btn_focus.setEnabled(nid is not None)
            if nid is None:
                return
            nd = self.ctx.nations[nid]
            xy = self._drag_cur_xy if (self._drag_id == nid and self._drag_cur_xy) else self._nation_display_pos(nid)
            self._n_name.setText(str(nd.get("name", "")))
            self._n_short.setText(str(nd.get("short_name", "")))
            self._n_show.setChecked(bool(nd.get("show_label", True)))
            self._n_leader.setChecked(bool(nd.get("leader", False)))
            self._n_scale.setValue(float(nd.get("label_scale", 1.0)))
            self._n_x.setValue(xy[0])
            self._n_y.setValue(xy[1])
            field = self._label_pos_field()
            if field != "label_pos":
                tag = "已自定义主题坐标" if nd.get(field) else "跟随常规坐标/自动避让"
            else:
                tag = "已自定义坐标" if nd.get("label_pos") else "自动质心"
            self._n_scope_lbl.setText(tag)

        else:
            cl = self._find_custom(self._selected_id)
            self._stack.widget(2).setEnabled(cl is not None)
            self._btn_del.setEnabled(cl is not None)
            self._btn_focus.setEnabled(cl is not None)
            if cl is None:
                return
            xy = self._drag_cur_xy if (self._drag_id == cl["id"] and self._drag_cur_xy) else (int(cl["pos"][0]), int(cl["pos"][1]))
            self._t_text.setText(str(cl.get("text", "")))
            self._t_enabled.setChecked(bool(cl.get("enabled", True)))
            self._t_size.setValue(int(cl.get("font_size", 36)))
            has_col = bool(cl.get("color"))
            self._t_use_custom_col.setChecked(has_col)
            self._t_color.setEnabled(has_col)
            if has_col:
                self._t_color.set_value(str(cl["color"]))
            self._t_x.setValue(xy[0])
            self._t_y.setValue(xy[1])

    def _clear_overlays(self) -> None:
        scene = self.view.scene()
        for item in self._overlays:
            scene.removeItem(item)
        self._overlays.clear()

    def _item_rect(self, item_id: str) -> Optional[QRectF]:
        override = self._drag_cur_xy if self._drag_id == item_id else None
        if self._mode == "cities":
            c = self._find_city(item_id)
            if c is None:
                return None
            px, py = override if override is not None else (int(c["pos"][0]), int(c["pos"][1]))
            r = 26.0 if c.get("tier") == "capital" else 20.0
            return QRectF(px - r, py - r, r * 2, r * 2)
        if self._mode == "nations":
            nd = self.ctx.nations.get(item_id)
            if nd is None:
                return None
            px, py = override if override is not None else self._nation_display_pos(item_id)
            text = str(nd.get("name") or nd.get("short_name") or item_id)
            scale = float(nd.get("label_scale", 1.0))
            w = max(120.0, len(text) * 52.0 * scale + 28.0)
            h = max(48.0, 62.0 * scale + 16.0)
            return QRectF(px - w / 2.0, py - h / 2.0, w, h)
        cl = self._find_custom(item_id)
        if cl is None:
            return None
        px, py = override if override is not None else (int(cl["pos"][0]), int(cl["pos"][1]))
        sz = float(cl.get("font_size", 36))
        text = str(cl.get("text") or "文字")
        w = max(100.0, len(text) * sz * 1.1 + 26.0)
        h = max(40.0, sz * 1.35 + 14.0)
        return QRectF(px - w / 2.0, py - h / 2.0, w, h)

    def _redraw_overlays(self) -> None:
        self._clear_overlays()
        if not self.isVisible():
            return
        scene = self.view.scene()
        lbl_font = QFont()
        lbl_font.setPointSize(9)
        lbl_font.setBold(True)

        if self._mode == "cities":
            for c in self.ctx.cities:
                cid = c["id"]
                is_sel = cid == self._selected_id
                px, py = self._drag_cur_xy if (self._drag_id == cid and self._drag_cur_xy) else (int(c["pos"][0]), int(c["pos"][1]))
                col = QColor("#FFAA19" if is_sel else ("#FF5C5C" if c.get("tier") == "capital" else "#49C7FF"))
                pen = QPen(col, 2.5 if is_sel else 1.8)
                pen.setCosmetic(True)
                dot = scene.addEllipse(-9, -9, 18, 18, pen, QBrush(QColor(col.red(), col.green(), col.blue(), 80 if is_sel else 40)))
                dot.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                dot.setPos(px, py)
                dot.setZValue(10 if is_sel else 8)
                self._overlays.append(dot)

                if is_sel:
                    lbl_text = f"{c.get('name', '')} ({px}, {py})"
                    probe = QGraphicsSimpleTextItem(lbl_text)
                    probe.setFont(lbl_font)
                    br = probe.boundingRect().translated(12, -26)
                    bg = QGraphicsRectItem(br.adjusted(-5, -2, 5, 2))
                    bg.setBrush(QBrush(QColor("#FFAA19")))
                    bg.setPen(QPen(col, 1))
                    bg.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
                    bg.setPos(px, py)
                    bg.setZValue(11)
                    lbl = QGraphicsSimpleTextItem(lbl_text, bg)
                    lbl.setFont(lbl_font)
                    lbl.setBrush(QBrush(QColor("#11161D")))
                    lbl.setPos(12, -26)
                    scene.addItem(bg)
                    self._overlays.append(bg)

        else:
            ids = self._nation_ids if self._mode == "nations" else [cl["id"] for cl in self.ctx.custom_labels]
            for iid in ids:
                rect = self._item_rect(iid)
                if rect is None:
                    continue
                is_sel = iid == self._selected_id
                col = QColor("#FFAA19" if is_sel else ("#64D2FF" if self._mode == "nations" else "#4CD964"))
                pen = QPen(col, 2.4 if is_sel else 1.5, Qt.PenStyle.SolidLine if is_sel else Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                fill = QColor(col.red(), col.green(), col.blue(), 38 if is_sel else 14)
                box = scene.addRect(rect, pen, QBrush(fill))
                box.setZValue(10 if is_sel else 8)
                self._overlays.append(box)

    def _update_buttons(self) -> None:
        self._btn_undo.setEnabled(bool(self._history))
        self._btn_save.setEnabled(self.dirty)

    # ------------------------------------------------------------------
    # 编辑提交逻辑
    # ------------------------------------------------------------------
    def _on_list_selected(self, row: int) -> None:
        if row < 0:
            self._selected_id = None
        elif self._mode == "cities" and row < len(self.ctx.cities):
            self._selected_id = self.ctx.cities[row]["id"]
        elif self._mode == "nations" and row < len(self._nation_ids):
            self._selected_id = self._nation_ids[row]
        elif self._mode == "custom" and row < len(self.ctx.custom_labels):
            self._selected_id = self.ctx.custom_labels[row]["id"]
        self._updating_ui = True
        self._populate_form()
        self._updating_ui = False
        self._redraw_overlays()

    def _on_city_anchor_changed(self, _idx: int) -> None:
        if self._updating_ui:
            return
        anchor = str(self._c_anchor.currentData() or "lm")
        tier = str(self._c_tier.currentData() or "major")
        dx, dy = default_offset_for_anchor(anchor, tier)
        self._updating_ui = True
        self._c_off_x.setValue(dx)
        self._c_off_y.setValue(dy)
        self._updating_ui = False
        self._apply_city_form()

    def _apply_city_form(self) -> None:
        if self._updating_ui:
            return
        c = self._find_city(self._selected_id)
        if c is None:
            return
        self._remember()
        nx, ny = int(self._c_x.value()), int(self._c_y.value())
        c["name"] = self._c_name.text().strip() or "未命名城市"
        c["tier"] = str(self._c_tier.currentData() or "major")
        c["enabled"] = bool(self._c_enabled.isChecked())
        c["show_label"] = bool(self._c_show_lbl.isChecked())
        c["label_anchor"] = str(self._c_anchor.currentData() or "lm")
        c["label_offset"] = [int(self._c_off_x.value()), int(self._c_off_y.value())]
        c["pos"] = [nx, ny]
        c["nation_id"] = self.ctx.nation_id_at(nx, ny) or c.get("nation_id", "")
        c["light_scale"] = round(float(self._c_light.value()), 2)
        c["note"] = self._c_note.text().strip()
        self._dirty_cities = True
        self.ctx.mark_cities_modified()
        self.refresh()
        self.changed.emit()

    def _apply_nation_form(self) -> None:
        if self._updating_ui:
            return
        nid = self._selected_id
        if not nid or nid not in self.ctx.nations:
            return
        self._remember()
        nd = self.ctx.nations[nid]
        nd["name"] = self._n_name.text().strip()
        nd["short_name"] = self._n_short.text().strip()
        nd["show_label"] = bool(self._n_show.isChecked())
        nd["leader"] = bool(self._n_leader.isChecked())
        nd["label_scale"] = round(float(self._n_scale.value()), 2)
        nx, ny = int(self._n_x.value()), int(self._n_y.value())
        cur_x, cur_y = self._nation_display_pos(nid)
        if (nx, ny) != (cur_x, cur_y):
            nd[self._label_pos_field()] = [nx, ny]
        self._dirty_nations = True
        self.ctx.mark_labels_modified()
        self.refresh()
        self.changed.emit()

    def _reset_nation_pos(self) -> None:
        nid = self._selected_id
        if not nid or nid not in self.ctx.nations:
            return
        self._remember()
        nd = self.ctx.nations[nid]
        field = self._label_pos_field()
        if field != "label_pos":
            nd.pop(field, None)
        else:
            nd["label_pos"] = None
        self._dirty_nations = True
        self.ctx.mark_labels_modified()
        self.refresh()
        self.changed.emit()

    def _apply_custom_form(self) -> None:
        if self._updating_ui:
            return
        cl = self._find_custom(self._selected_id)
        if cl is None:
            return
        self._remember()
        cl["text"] = self._t_text.text().strip() or "自定义文字"
        cl["enabled"] = bool(self._t_enabled.isChecked())
        cl["font_size"] = int(self._t_size.value())
        use_col = bool(self._t_use_custom_col.isChecked())
        self._t_color.setEnabled(use_col)
        cl["color"] = self._t_color.value() if use_col else ""
        cl["pos"] = [int(self._t_x.value()), int(self._t_y.value())]
        self._dirty_cities = True
        self.ctx.mark_labels_modified()
        self.refresh()
        self.changed.emit()

    def _delete_selected(self) -> None:
        if self._mode == "cities":
            c = self._find_city(self._selected_id)
            if c is None:
                return
            self._remember()
            self.ctx.cities = [it for it in self.ctx.cities if it.get("id") != c["id"]]
            self._selected_id = None
            self._dirty_cities = True
            self.ctx.mark_cities_modified()
            self.refresh()
            self.changed.emit()
        elif self._mode == "custom":
            cl = self._find_custom(self._selected_id)
            if cl is None:
                return
            self._remember()
            self.ctx.custom_labels = [it for it in self.ctx.custom_labels if it.get("id") != cl["id"]]
            self._selected_id = None
            self._dirty_cities = True
            self.ctx.mark_labels_modified()
            self.refresh()
            self.changed.emit()

    def _focus_selected(self) -> None:
        if not self._selected_id:
            return
        rect = self._item_rect(self._selected_id)
        if rect is not None:
            self.view.focus_on_rect(int(rect.left()), int(rect.top()), int(rect.right()), int(rect.bottom()), margin=240)

    def _add_at(self, x: int, y: int) -> None:
        self._remember()
        if self._mode == "cities":
            cid = f"city_{uuid.uuid4().hex[:6]}"
            nid = self.ctx.nation_id_at(x, y) or ""
            self.ctx.cities.append({
                "id": cid,
                "name": f"新城市 {len(self.ctx.cities) + 1}",
                "pos": [x, y],
                "nation_id": nid,
                "tier": "major",
                "enabled": True,
                "show_label": True,
                "label_offset": [14, 0],
                "label_anchor": "lm",
                "light_scale": 1.25,
                "note": "",
            })
            self._selected_id = cid
            self._dirty_cities = True
        elif self._mode == "custom":
            lid = f"lbl_{uuid.uuid4().hex[:6]}"
            self.ctx.custom_labels.append({
                "id": lid,
                "text": "新标注文字",
                "pos": [x, y],
                "font_size": 38,
                "color": "",
                "enabled": True,
            })
            self._selected_id = lid
            self._dirty_cities = True
        self._btn_add.setChecked(False)
        if self._mode == "cities":
            self.ctx.mark_cities_modified()
        else:
            self.ctx.mark_labels_modified()
        self.refresh()
        self.changed.emit()
        if self._mode == "cities":
            self._c_name.setFocus()
            self._c_name.selectAll()
        elif self._mode == "custom":
            self._t_text.setFocus()
            self._t_text.selectAll()

    def _commit_drag(self, item_id: str, nx: int, ny: int) -> None:
        self._remember()
        if self._mode == "cities":
            c = self._find_city(item_id)
            if c is None:
                return
            c["pos"] = [nx, ny]
            nid = self.ctx.nation_id_at(nx, ny)
            if nid:
                c["nation_id"] = nid
            self._dirty_cities = True
            self.ctx.mark_cities_modified()
        elif self._mode == "nations":
            nd = self.ctx.nations.get(item_id)
            if nd is None:
                return
            nd[self._label_pos_field()] = [nx, ny]
            self._dirty_nations = True
            self.ctx.mark_labels_modified()
        else:
            cl = self._find_custom(item_id)
            if cl is None:
                return
            cl["pos"] = [nx, ny]
            self._dirty_cities = True
            self.ctx.mark_labels_modified()
        self.refresh()
        self.changed.emit()

    def undo_last(self) -> None:
        if not self._history:
            return
        mode, cities, custom_labels, nations = self._history.pop()
        self.ctx.cities = cities
        self.ctx.custom_labels = custom_labels
        self.ctx.nations = nations
        self._dirty_cities = True
        self._dirty_nations = True
        self.ctx.mark_data_modified()
        idx = self._mode_combo.findData(mode)
        if idx >= 0:
            self._mode_combo.setCurrentIndex(idx)
        self.refresh()
        self.changed.emit()

    def save_changes(self) -> None:
        if not self.dirty:
            self._update_buttons()
            return
        saved: List[str] = []
        try:
            if self._dirty_cities:
                self.ctx.save_cities_data()
                saved.append(self.ctx.cities_path.name)
            if self._dirty_nations:
                self.ctx.save_json_data()
                saved.append(self.ctx.nations_path.name)
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))
            return
        self._dirty_cities = False
        self._dirty_nations = False
        self._update_buttons()
        self.saved_message.emit(f"城市与标注已保存到：{', '.join(saved)}")

    # ------------------------------------------------------------------
    # 画布交互拦截
    # ------------------------------------------------------------------
    def _hit_test(self, screen_pos, scene_pt: QPointF) -> Optional[Tuple[str, Tuple[int, int]]]:
        if self._mode == "cities":
            best_id, best_xy, best_dist = None, (0, 0), 18
            for c in self.ctx.cities:
                px, py = int(c["pos"][0]), int(c["pos"][1])
                d = (self.view.mapFromScene(QPointF(px, py)) - screen_pos).manhattanLength()
                if d <= best_dist:
                    best_dist, best_id, best_xy = d, c["id"], (px, py)
            return (best_id, best_xy) if best_id else None

        ids = self._nation_ids if self._mode == "nations" else [cl["id"] for cl in self.ctx.custom_labels]
        hits: List[Tuple[float, bool, str, Tuple[int, int]]] = []
        for iid in ids:
            rect = self._item_rect(iid)
            if rect and rect.contains(scene_pt):
                xy = self._nation_display_pos(iid) if self._mode == "nations" else tuple(map(int, self._find_custom(iid)["pos"]))
                hits.append((rect.width() * rect.height(), iid != self._selected_id, iid, xy))
        if not hits:
            return None
        hits.sort()
        return hits[0][2], hits[0][3]

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.KeyPress and self.isVisible() and self._adding:
            if event.key() == Qt.Key.Key_Escape:
                self._btn_add.setChecked(False)
                return True
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            return False
        if obj is not self.view.viewport():
            return False
        if not self.isVisible():
            return False
        if kind == QEvent.Type.MouseMove and self._drag_id is None:
            return False
        if kind != QEvent.Type.MouseMove and event.button() != Qt.MouseButton.LeftButton:
            return False
        if kind == QEvent.Type.MouseButtonPress and self.view._space_down:
            return False

        pos = event.position().toPoint()
        scene_pt = self.view.mapToScene(pos)
        sx = max(0, min(self.ctx.width - 1, int(round(scene_pt.x()))))
        sy = max(0, min(self.ctx.height - 1, int(round(scene_pt.y()))))

        if kind == QEvent.Type.MouseButtonPress:
            if self._adding:
                self._add_at(sx, sy)
                return True
            hit = self._hit_test(pos, scene_pt)
            if hit is None:
                return True
            self._selected_id, self._drag_start_xy = hit
            self._drag_id = self._selected_id
            self._drag_start_scene = scene_pt
            self._drag_cur_xy = self._drag_start_xy
            self.refresh()
            return True

        if kind == QEvent.Type.MouseMove and self._drag_id is not None:
            dx = round(scene_pt.x() - self._drag_start_scene.x())
            dy = round(scene_pt.y() - self._drag_start_scene.y())
            nx = max(0, min(self.ctx.width - 1, self._drag_start_xy[0] + dx))
            ny = max(0, min(self.ctx.height - 1, self._drag_start_xy[1] + dy))
            self._drag_cur_xy = (nx, ny)
            self._updating_ui = True
            self._populate_form()
            self._updating_ui = False
            self._redraw_overlays()
            return True

        if kind == QEvent.Type.MouseButtonRelease and self._drag_id is not None:
            did = self._drag_id
            final_xy = self._drag_cur_xy
            start_xy = self._drag_start_xy
            self._drag_id = None
            self._drag_cur_xy = None
            if final_xy is not None and final_xy != start_xy:
                self._commit_drag(did, final_xy[0], final_xy[1])
            else:
                self._redraw_overlays()
            return True

        return False
