"""右侧双标签检查器：自动生成图层参数控件 + 点击省份/国家直接编辑并回写 JSON。"""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from engine.canvas import BLEND_MODES
from engine.context import WorldContext
from engine.factions import MEMBERSHIPS
from engine.pipeline import StepConfig
from engine.step import ParamSpec, StepRegistry


class ColorPickerWidget(QWidget):
    """带色块预览、拾色器弹窗和十六进制输入框的颜色控件。"""

    color_changed = Signal(str)

    def __init__(self, initial_hex: str = "#FFFFFF", parent=None) -> None:
        super().__init__(parent)
        self._hex = initial_hex.upper()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self._btn = QPushButton()
        self._btn.setFixedSize(28, 22)
        self._btn.clicked.connect(self._open_dialog)

        self._edit = QLineEdit(self._hex)
        self._edit.setMaxLength(9)
        self._edit.editingFinished.connect(self._on_text_edited)

        layout.addWidget(self._btn)
        layout.addWidget(self._edit, 1)
        self._refresh_swatch()

    def value(self) -> str:
        return self._hex

    def set_value(self, hex_str: str) -> None:
        self._hex = hex_str.upper()
        self._edit.blockSignals(True)
        self._edit.setText(self._hex)
        self._edit.blockSignals(False)
        self._refresh_swatch()

    def _refresh_swatch(self) -> None:
        self._btn.setStyleSheet(
            f"background-color: {self._hex}; border: 1px solid #666; border-radius: 3px;"
        )

    def _open_dialog(self) -> None:
        col = QColorDialog.getColor(QColor(self._hex), self, "选择颜色")
        if col.isValid():
            self._hex = col.name(QColor.NameFormat.HexRgb).upper()
            self._edit.setText(self._hex)
            self._refresh_swatch()
            self.color_changed.emit(self._hex)

    def _on_text_edited(self) -> None:
        txt = self._edit.text().strip()
        if not txt.startswith("#"):
            txt = "#" + txt
        col = QColor(txt)
        if col.isValid():
            self._hex = txt.upper()
            self._refresh_swatch()
            self.color_changed.emit(self._hex)
        else:
            self._edit.setText(self._hex)


class StepParamsTab(QWidget):
    """根据当前选中步骤的 ParamSpec 自动渲染可调参数界面。"""

    step_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._current_cfg: Optional[StepConfig] = None

        # 轻微防抖，避免滑块连续拖动触发大量重复渲染
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(90)
        self._debounce.timeout.connect(self.step_changed.emit)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        outer.addWidget(self._scroll)

        self._container = QWidget()
        self._vbox = QVBoxLayout(self._container)
        self._vbox.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._scroll.setWidget(self._container)

    def _clear_layout(self) -> None:
        while self._vbox.count():
            item = self._vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def load_step(self, cfg: Optional[StepConfig]) -> None:
        self._current_cfg = cfg
        self._clear_layout()

        if cfg is None:
            tip = QLabel("请在左侧管线列表中选择一个图层步骤。")
            tip.setWordWrap(True)
            tip.setStyleSheet("color: #9aa0a6; padding: 12px;")
            self._vbox.addWidget(tip)
            return

        step_cls = StepRegistry.get(cfg.step_type)
        step_impl = step_cls()
        resolved = step_impl.resolve_params(cfg.params)

        # 头部说明
        header = QLabel(f"<b>{cfg.name}</b><br><span style='color:#9aa0a6;'>算子类型: {cfg.step_type}</span>")
        header.setWordWrap(True)
        self._vbox.addWidget(header)

        if step_cls.description:
            desc = QLabel(step_cls.description)
            desc.setWordWrap(True)
            desc.setStyleSheet("color: #b0b6be; font-size: 12px; margin-bottom: 6px;")
            self._vbox.addWidget(desc)

        # 图层混合设置组
        blend_box = QGroupBox("图层合成设置")
        blend_form = QFormLayout(blend_box)

        blend_combo = QComboBox()
        for m in BLEND_MODES:
            blend_combo.addItem(m, m)
        blend_combo.setCurrentText(cfg.blend_mode)
        blend_combo.currentTextChanged.connect(self._on_blend_changed)
        blend_form.addRow("混合模式", blend_combo)

        op_row = QWidget()
        op_h = QHBoxLayout(op_row)
        op_h.setContentsMargins(0, 0, 0, 0)
        op_slider = QSlider(Qt.Orientation.Horizontal)
        op_slider.setRange(0, 100)
        op_slider.setValue(int(round(cfg.opacity * 100)))
        op_label = QLabel(f"{int(round(cfg.opacity * 100))}%")
        op_label.setFixedWidth(36)

        def on_op(val: int) -> None:
            op_label.setText(f"{val}%")
            if self._current_cfg is not None:
                self._current_cfg.opacity = val / 100.0
                self._debounce.start()

        op_slider.valueChanged.connect(on_op)
        op_h.addWidget(op_slider, 1)
        op_h.addWidget(op_label)
        blend_form.addRow("不透明度", op_row)

        self._vbox.addWidget(blend_box)

        # 动态参数组
        params_box = QGroupBox("算子参数")
        form = QFormLayout(params_box)
        if not step_cls.param_specs:
            form.addRow(QLabel("该步骤无可调参数。"))
        else:
            for spec in step_cls.param_specs:
                widget = self._build_param_widget(spec, resolved.get(spec.name, spec.default))
                form.addRow(spec.label, widget)
        self._vbox.addWidget(params_box)

    def _on_blend_changed(self, mode: str) -> None:
        if self._current_cfg is not None:
            self._current_cfg.blend_mode = mode
            self._debounce.start()

    def _update_param(self, key: str, val: Any, immediate: bool = False) -> None:
        if self._current_cfg is None:
            return
        self._current_cfg.params[key] = val
        if immediate:
            self._debounce.stop()
            self.step_changed.emit()
        else:
            self._debounce.start()

    def _build_param_widget(self, spec: ParamSpec, value: Any) -> QWidget:
        if spec.kind == "color":
            w = ColorPickerWidget(str(value))
            w.color_changed.connect(lambda c, k=spec.name: self._update_param(k, c, immediate=True))
            return w

        if spec.kind == "bool":
            w = QCheckBox()
            w.setChecked(bool(value))
            w.toggled.connect(lambda v, k=spec.name: self._update_param(k, bool(v), immediate=True))
            return w

        if spec.kind == "choice":
            w = QComboBox()
            cur_idx = 0
            for idx, (val, label) in enumerate(spec.choices):
                w.addItem(label, val)
                if val == value:
                    cur_idx = idx
            w.setCurrentIndex(cur_idx)
            w.currentIndexChanged.connect(
                lambda i, cb=w, k=spec.name: self._update_param(k, cb.itemData(i), immediate=True)
            )
            return w

        if spec.kind == "int":
            spin = QSpinBox()
            spin.setRange(
                int(spec.min_val if spec.min_val is not None else -10000),
                int(spec.max_val if spec.max_val is not None else 10000),
            )
            spin.setSingleStep(int(spec.step or 1))
            spin.setValue(int(value))
            spin.valueChanged.connect(lambda v, k=spec.name: self._update_param(k, int(v)))
            return spin

        if spec.kind == "float":
            spin = QDoubleSpinBox()
            spin.setDecimals(2)
            spin.setRange(
                float(spec.min_val if spec.min_val is not None else -1000.0),
                float(spec.max_val if spec.max_val is not None else 1000.0),
            )
            spin.setSingleStep(float(spec.step or 0.05))
            spin.setValue(float(value))
            spin.valueChanged.connect(lambda v, k=spec.name: self._update_param(k, float(v)))
            return spin

        line = QLineEdit(str(value))
        line.editingFinished.connect(lambda le=line, k=spec.name: self._update_param(k, le.text(), immediate=True))
        return line


class EntityEditorTab(QWidget):
    """点击地图省份后，直接编辑省份和所属国家的 JSON 属性并回写磁盘。"""

    data_saved = Signal()
    locate_province_requested = Signal(str)
    request_place_label_mode = Signal(str)  # "nation" | "province"

    def __init__(self, ctx: WorldContext, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._selected_prov_key: Optional[str] = None
        self._selected_nation_id: Optional[str] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll, 1)

        body = QWidget()
        vbox = QVBoxLayout(body)
        vbox.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(body)

        self._hint_label = QLabel("在左侧地图上点击任意省份，即可查看并编辑该省与所属国家的 JSON 数据。")
        self._hint_label.setWordWrap(True)
        self._hint_label.setStyleSheet("color: #9aa0a6; padding: 4px;")
        vbox.addWidget(self._hint_label)

        # ---- 省份编辑组 ----
        self._prov_box = QGroupBox("当前省份（provinces.json）")
        p_form = QFormLayout(self._prov_box)

        self._prov_key_lbl = QLabel("-")
        self._prov_key_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._prov_geom_lbl = QLabel("-")
        self._prov_name_edit = QLineEdit()
        self._prov_nation_combo = QComboBox()
        self._prov_terrain_edit = QLineEdit()

        p_anchor_row = QWidget()
        p_ah = QHBoxLayout(p_anchor_row)
        p_ah.setContentsMargins(0, 0, 0, 0)
        self._prov_anchor_lbl = QLabel("自动质心")
        btn_pick_p = QPushButton("地图点选")
        btn_pick_p.clicked.connect(lambda: self.request_place_label_mode.emit("province"))
        btn_rst_p = QPushButton("重置")
        btn_rst_p.clicked.connect(self._reset_prov_anchor)
        p_ah.addWidget(self._prov_anchor_lbl, 1)
        p_ah.addWidget(btn_pick_p)
        p_ah.addWidget(btn_rst_p)

        self._prov_note_edit = QTextEdit()
        self._prov_note_edit.setFixedHeight(58)

        p_form.addRow("复合唯一键", self._prov_key_lbl)
        p_form.addRow("像素 / 面积", self._prov_geom_lbl)
        p_form.addRow("省份名称", self._prov_name_edit)
        p_form.addRow("归属国家", self._prov_nation_combo)
        p_form.addRow("地形标签", self._prov_terrain_edit)
        p_form.addRow("省名锚点", p_anchor_row)
        p_form.addRow("备注", self._prov_note_edit)

        self._btn_locate = QPushButton("镜头聚焦到本省")
        self._btn_locate.clicked.connect(self._on_locate_clicked)
        p_form.addRow(self._btn_locate)

        vbox.addWidget(self._prov_box)

        # ---- 国家编辑组 ----
        self._nation_box = QGroupBox("所属国家（nations.json）")
        n_form = QFormLayout(self._nation_box)

        self._nation_id_lbl = QLabel("-")
        self._nation_id_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._nation_name_edit = QLineEdit()
        self._nation_short_edit = QLineEdit()
        self._nation_color_picker = ColorPickerWidget("#CCCCCC")
        self._faction_combo = QComboBox()
        self._membership_combo = QComboBox()
        self._faction_combo.currentIndexChanged.connect(self._refresh_memberships)
        self._nation_stats = QLabel()
        self._nation_stats.setWordWrap(True)
        self._nation_stats.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._nation_gov_edit = QLineEdit()
        self._nation_cap_edit = QLineEdit()

        n_anchor_row = QWidget()
        n_ah = QHBoxLayout(n_anchor_row)
        n_ah.setContentsMargins(0, 0, 0, 0)
        self._nation_anchor_lbl = QLabel("自动质心")
        btn_pick_n = QPushButton("地图点选")
        btn_pick_n.clicked.connect(lambda: self.request_place_label_mode.emit("nation"))
        btn_rst_n = QPushButton("重置")
        btn_rst_n.clicked.connect(self._reset_nation_anchor)
        n_ah.addWidget(self._nation_anchor_lbl, 1)
        n_ah.addWidget(btn_pick_n)
        n_ah.addWidget(btn_rst_n)

        self._nation_note_edit = QTextEdit()
        self._nation_note_edit.setFixedHeight(58)

        n_form.addRow("国家键 ID", self._nation_id_lbl)
        n_form.addRow("国家全称", self._nation_name_edit)
        n_form.addRow("简称", self._nation_short_edit)
        n_form.addRow("国家颜色", self._nation_color_picker)
        n_form.addRow("关联阵营", self._faction_combo)
        n_form.addRow("关系身份", self._membership_combo)
        n_form.addRow("设定数据", self._nation_stats)
        n_form.addRow("政体", self._nation_gov_edit)
        n_form.addRow("首都", self._nation_cap_edit)
        n_form.addRow("国名锚点", n_anchor_row)
        n_form.addRow("备注", self._nation_note_edit)

        vbox.addWidget(self._nation_box)

        # 底部操作按钮
        self._btn_save = QPushButton("应用修改并回写 JSON (Ctrl+S)")
        self._btn_save.setMinimumHeight(34)
        self._btn_save.setStyleSheet(
            "QPushButton { background-color: #2d6cdf; color: white; font-weight: bold; border-radius: 4px; }"
            "QPushButton:hover { background-color: #3a7af0; }"
        )
        self._btn_save.clicked.connect(self.apply_and_save)
        outer.addWidget(self._btn_save)

        self._prov_box.setEnabled(False)
        self._nation_box.setEnabled(False)
        self._btn_save.setEnabled(False)

    @property
    def selected_province_key(self) -> Optional[str]:
        return self._selected_prov_key

    @property
    def selected_nation_id(self) -> Optional[str]:
        return self._selected_nation_id

    def refresh_nation_choices(self) -> None:
        self._prov_nation_combo.blockSignals(True)
        self._prov_nation_combo.clear()
        self._prov_nation_combo.addItem("（无归属 / 荒地）", "#000000")
        for nid, ndata in sorted(self._ctx.nations.items()):
            title = f"{ndata.get('name') or '未命名'} ({nid})"
            self._prov_nation_combo.addItem(title, nid)
        self._prov_nation_combo.blockSignals(False)

    def _refresh_memberships(self) -> None:
        faction = self._ctx.factions.get(self._faction_combo.currentData())
        self._membership_combo.clear()
        self._membership_combo.setEnabled(bool(faction))
        if faction:
            for role in faction.get("roles", MEMBERSHIPS):
                self._membership_combo.addItem(MEMBERSHIPS[role], role)

    def select_province(self, prov_key: Optional[str]) -> None:
        self._selected_prov_key = prov_key
        if not prov_key or prov_key not in self._ctx.province_stats:
            self._selected_nation_id = None
            self._prov_box.setEnabled(False)
            self._nation_box.setEnabled(False)
            self._btn_save.setEnabled(False)
            return

        self.refresh_nation_choices()
        st = self._ctx.province_stats[prov_key]
        pdata = self._ctx.provinces[prov_key]
        nid = str(pdata.get("nation_id") or st.raw_nation_hex)
        self._selected_nation_id = nid

        self._prov_box.setEnabled(True)
        self._btn_save.setEnabled(True)

        self._prov_key_lbl.setText(prov_key)
        self._prov_geom_lbl.setText(f"{st.pixel_count:,} px · {st.area_km2:,.0f} km²")
        self._prov_name_edit.setText(str(pdata.get("name", "")))
        self._prov_terrain_edit.setText(str(pdata.get("terrain", "")))
        self._prov_note_edit.setPlainText(str(pdata.get("note", "")))

        idx = self._prov_nation_combo.findData(nid)
        if idx >= 0:
            self._prov_nation_combo.setCurrentIndex(idx)

        p_pos = pdata.get("label_pos")
        self._prov_anchor_lbl.setText(f"({p_pos[0]}, {p_pos[1]})" if p_pos else f"自动 {st.centroid}")

        # 加载国家面板
        if nid and nid != "#000000" and nid in self._ctx.nations:
            ndata = self._ctx.nations[nid]
            self._nation_box.setEnabled(True)
            self._nation_id_lbl.setText(nid)
            self._nation_name_edit.setText(str(ndata.get("name", "")))
            self._nation_short_edit.setText(str(ndata.get("short_name", "")))
            self._nation_color_picker.set_value(str(ndata.get("color", nid)))
            self._faction_combo.clear()
            self._faction_combo.addItem("未结盟", None)
            for fid, faction in self._ctx.factions.items():
                self._faction_combo.addItem(faction["name"], fid)
            self._faction_combo.setCurrentIndex(max(0, self._faction_combo.findData(ndata.get("faction"))))
            self._membership_combo.setCurrentIndex(self._membership_combo.findData(ndata.get("membership")))
            self._nation_stats.setText("\n".join(
                f"{label}：{ndata[key]:,}{unit}" for key, label, unit in (
                    ("population_wan", "人口估算", " 万人"),
                    ("capacity_su", "承载力", " SU"),
                    ("economy_index", "经济指数", ""),
                ) if key in ndata
            ) or "—")
            self._nation_gov_edit.setText(str(ndata.get("government", "")))
            self._nation_cap_edit.setText(str(ndata.get("capital", "")))
            self._nation_note_edit.setPlainText(str(ndata.get("note", "")))
            n_pos = ndata.get("label_pos")
            auto_c = self._ctx.get_nation_centroid(nid)
            self._nation_anchor_lbl.setText(f"({n_pos[0]}, {n_pos[1]})" if n_pos else f"自动 {auto_c}")
        else:
            self._nation_box.setEnabled(False)
            self._nation_id_lbl.setText("无归属")

    def set_placed_anchor(self, target: str, x: int, y: int) -> None:
        """从画布点选设置国家或省份的标注坐标，并立即回写 JSON。"""
        if target == "province" and self._selected_prov_key:
            self._ctx.provinces[self._selected_prov_key]["label_pos"] = [int(x), int(y)]
            self._prov_anchor_lbl.setText(f"({x}, {y})")
            self._ctx.save_json_data()
            self._ctx.mark_data_modified()
            self.data_saved.emit()
        elif target == "nation" and self._selected_nation_id and self._selected_nation_id in self._ctx.nations:
            self._ctx.nations[self._selected_nation_id]["label_pos"] = [int(x), int(y)]
            self._nation_anchor_lbl.setText(f"({x}, {y})")
            self._ctx.save_json_data()
            self._ctx.mark_data_modified()
            self.data_saved.emit()

    def _reset_prov_anchor(self) -> None:
        if self._selected_prov_key and self._selected_prov_key in self._ctx.provinces:
            self._ctx.provinces[self._selected_prov_key]["label_pos"] = None
            st = self._ctx.province_stats[self._selected_prov_key]
            self._prov_anchor_lbl.setText(f"自动 {st.centroid}")
            self._ctx.save_json_data()
            self._ctx.mark_data_modified()
            self.data_saved.emit()

    def _reset_nation_anchor(self) -> None:
        if self._selected_nation_id and self._selected_nation_id in self._ctx.nations:
            self._ctx.nations[self._selected_nation_id]["label_pos"] = None
            auto_c = self._ctx.get_nation_centroid(self._selected_nation_id)
            self._nation_anchor_lbl.setText(f"自动 {auto_c}")
            self._ctx.save_json_data()
            self._ctx.mark_data_modified()
            self.data_saved.emit()

    def _on_locate_clicked(self) -> None:
        if self._selected_prov_key:
            self.locate_province_requested.emit(self._selected_prov_key)

    def apply_and_save(self) -> None:
        if not self._selected_prov_key:
            return
        pdata = self._ctx.provinces[self._selected_prov_key]
        pdata["name"] = self._prov_name_edit.text().strip()
        new_nid = str(self._prov_nation_combo.currentData() or "#000000")
        pdata["nation_id"] = new_nid
        pdata["terrain"] = self._prov_terrain_edit.text().strip()
        pdata["note"] = self._prov_note_edit.toPlainText().strip()

        if self._selected_nation_id and self._selected_nation_id in self._ctx.nations and self._nation_box.isEnabled():
            ndata = self._ctx.nations[self._selected_nation_id]
            ndata["name"] = self._nation_name_edit.text().strip()
            ndata["short_name"] = self._nation_short_edit.text().strip()
            ndata["color"] = self._nation_color_picker.value()
            fid = self._faction_combo.currentData()
            if fid:
                ndata.pop("alliance", None)
                ndata["faction"] = fid
                ndata["membership"] = self._membership_combo.currentData()
            else:
                ndata.pop("faction", None)
                ndata.pop("membership", None)
            ndata["government"] = self._nation_gov_edit.text().strip()
            ndata["capital"] = self._nation_cap_edit.text().strip()
            ndata["note"] = self._nation_note_edit.toPlainText().strip()

        self._ctx.save_json_data()
        self._ctx.mark_data_modified()
        # 如果省份刚被划给另一个国家，同步刷新右侧国家面板
        if new_nid != self._selected_nation_id:
            self.select_province(self._selected_prov_key)
        self.data_saved.emit()


class InspectorPanel(QTabWidget):
    """右侧主检查器，聚合图层参数调节与 JSON 设定编辑器。"""

    def __init__(self, ctx: WorldContext, parent=None) -> None:
        super().__init__(parent)
        self.step_tab = StepParamsTab(self)
        self.entity_tab = EntityEditorTab(ctx, self)
        self.addTab(self.step_tab, "图层参数")
        self.addTab(self.entity_tab, "省份 / 国家 JSON")
        self.setMinimumWidth(310)
        self.setMaximumWidth(420)
