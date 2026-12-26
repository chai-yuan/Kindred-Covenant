"""主工作台窗口 MapStudioWindow：分层数据流检查器 + 像素级画布 + 主题插件切换 + JSON 回写。"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStatusBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from engine.canvas import create_transparent_canvas, save_png_lossless
from engine.context import WorldContext
from engine.factions import MAP_MODES, MEMBERSHIPS, apply_map_mode
from engine.pipeline import Pipeline, StepConfig, StepResult
from engine.step import StepRegistry
from engine.theme import ThemeManager
from ui.canvas_view import PixelMapView
from ui.city_label_editor import CityLabelEditor
from ui.inspector_panel import InspectorPanel
from ui.layout_editor import LayoutEditor
from ui.route_editor import RouteEditor


_DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #202227;
    color: #e4e7ec;
    font-size: 13px;
}
QGroupBox {
    border: 1px solid #353942;
    border-radius: 4px;
    margin-top: 10px;
    padding-top: 8px;
    font-weight: bold;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: #9ec5ff;
}
QListWidget {
    background-color: #191b20;
    border: 1px solid #323640;
    outline: none;
}
QListWidget::item {
    padding: 6px 8px;
    border-bottom: 1px solid #262932;
}
QListWidget::item:selected {
    background-color: #2a4d80;
    color: #ffffff;
}
QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background-color: #17191e;
    border: 1px solid #3c414d;
    border-radius: 3px;
    padding: 3px 6px;
    color: #f0f2f5;
}
QPushButton {
    background-color: #2f333d;
    border: 1px solid #444957;
    border-radius: 3px;
    padding: 4px 10px;
}
QPushButton:hover {
    background-color: #3c4250;
}
QToolBar {
    background-color: #262930;
    border-bottom: 1px solid #363a45;
    spacing: 6px;
    padding: 4px;
}
QTabWidget::pane {
    border: 1px solid #323640;
}
QTabBar::tab {
    background-color: #262930;
    padding: 6px 12px;
    border: 1px solid #323640;
}
QTabBar::tab:selected {
    background-color: #2a4d80;
    color: white;
}
"""


class MapStudioWindow(QMainWindow):
    """分层世界地图制作与交互式 JSON 编辑工作台。"""

    def __init__(self, project_config_path: str | Path, initial_theme_id: Optional[str] = None) -> None:
        super().__init__()
        self.ctx = WorldContext(project_config_path)
        self.theme_manager = ThemeManager(self.ctx.tool_root / "themes")
        self.pipeline = Pipeline()
        self._last_results: List[StepResult] = []
        self._current_theme_id: str = ""
        self._view_mode: str = "composite"  # "composite" | "isolated"
        self._interaction_mode: str = "select"  # "select" | "place_nation_label" | "place_province_label" | "measure"
        self._updating_list: bool = False

        self.setWindowTitle(
            f"{self.ctx.config.get('project_name', '世界地图工坊')} "
            f"[{self.ctx.width}×{self.ctx.height} | {int(self.ctx.pixels_per_degree)}px/°]"
        )
        self.resize(1520, 920)
        self.setStyleSheet(_DARK_STYLESHEET)

        self._build_toolbar()
        self._build_main_layout()
        self._build_statusbar()
        self._bind_shortcuts()

        # 加载默认主题并首帧渲染
        default_tid = initial_theme_id or self.ctx.config.get("default_theme", "modern_atlas")
        if default_tid not in self.theme_manager.themes and self.theme_manager.themes:
            default_tid = next(iter(self.theme_manager.themes))
        self._select_theme(default_tid)
        self.canvas_view.fit_to_view()

    # ------------------------------------------------------------------
    # 界面构建
    # ------------------------------------------------------------------
    def _build_toolbar(self) -> None:
        tb = QToolBar("主工具栏")
        tb.setMovable(False)
        self.addToolBar(tb)

        tb.addWidget(QLabel(" 主题插件: "))
        self.theme_combo = QComboBox()
        self.theme_combo.setMinimumWidth(165)
        for theme in self.theme_manager.list_themes():
            self.theme_combo.addItem(f"{theme.name} ({theme.id})", theme.id)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        tb.addWidget(self.theme_combo)

        act_save_theme = QAction("保存主题配置", self)
        act_save_theme.triggered.connect(self._on_save_theme)
        tb.addAction(act_save_theme)

        tb.addSeparator()
        tb.addWidget(QLabel(" 预览模式: "))
        self.view_mode_combo = QComboBox()
        self.view_mode_combo.addItem("累积到此步（从透明底图叠加）", "composite")
        self.view_mode_combo.addItem("仅看当前单层（透明底检查）", "isolated")
        self.view_mode_combo.currentIndexChanged.connect(self._on_view_mode_changed)
        tb.addWidget(self.view_mode_combo)

        tb.addSeparator()
        tb.addWidget(QLabel(" 交互工具: "))
        self.tool_combo = QComboBox()
        self.tool_combo.addItem("点选省份 / 查属性", "select")
        self.tool_combo.addItem("点击设置国名坐标", "place_nation_label")
        self.tool_combo.addItem("点击设置省名坐标", "place_province_label")
        self.tool_combo.addItem("测距尺（球面 / 图上）", "measure")
        self.tool_combo.currentIndexChanged.connect(self._on_tool_mode_changed)
        tb.addWidget(self.tool_combo)

        tb.addSeparator()
        act_fit = QAction("适应窗口 (F)", self)
        act_fit.triggered.connect(lambda: self.canvas_view.fit_to_view())
        tb.addAction(act_fit)

        act_100 = QAction("100% 原像素 (1)", self)
        act_100.triggered.connect(lambda: self.canvas_view.reset_zoom_100())
        tb.addAction(act_100)

        tb.addSeparator()
        act_reload = QAction("重载底图 PNG", self)
        act_reload.triggered.connect(self._on_reload_rasters)
        tb.addAction(act_reload)

        act_export = QAction("导出无损 PNG", self)
        act_export.triggered.connect(self._on_export_png)
        tb.addAction(act_export)

    def _build_main_layout(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(splitter)

        # ---- 左侧：分层数据流管线面板 ----
        left_panel = QWidget()
        left_panel.setMinimumWidth(250)
        left_panel.setMaximumWidth(360)
        lv = QVBoxLayout(left_panel)
        lv.setContentsMargins(6, 6, 6, 6)
        lv.setSpacing(6)

        presets = QPushButton("切换政区方案")
        menu = QMenu(presets)
        for key, title in MAP_MODES.items():
            menu.addAction(title).triggered.connect(lambda checked=False, m=key: self.apply_map_mode(m))
        presets.setMenu(menu)
        lv.addWidget(presets)

        title = QLabel("<b>数据流管线（点击任意一步实时预览）</b>")
        lv.addWidget(title)

        self.step_list = QListWidget()
        self.step_list.currentRowChanged.connect(self._on_step_selected)
        self.step_list.itemChanged.connect(self._on_step_item_toggled)
        lv.addWidget(self.step_list, 1)

        btn_row = QHBoxLayout()
        btn_add = QPushButton("+ 新增层")
        btn_add.clicked.connect(self._on_add_step)
        btn_del = QPushButton("- 删除")
        btn_del.clicked.connect(self._on_remove_step)
        btn_up = QPushButton("上移")
        btn_up.clicked.connect(lambda: self._move_selected_step(-1))
        btn_down = QPushButton("下移")
        btn_down.clicked.connect(lambda: self._move_selected_step(1))
        for b in (btn_add, btn_del, btn_up, btn_down):
            btn_row.addWidget(b)
        lv.addLayout(btn_row)

        self.pipeline_info_lbl = QLabel("就绪")
        self.pipeline_info_lbl.setStyleSheet("color: #9aa0a6; font-size: 12px;")
        lv.addWidget(self.pipeline_info_lbl)

        # ---- 中间：像素精确地图画布 ----
        self.canvas_view = PixelMapView(self.ctx.width, self.ctx.height, self.ctx.km_per_pixel)
        self.canvas_view.pixel_hovered.connect(self._on_pixel_hovered)
        self.canvas_view.pixel_left.connect(self._on_pixel_left)
        self.canvas_view.pixel_clicked.connect(self._on_pixel_clicked)
        self.canvas_view.copy_coordinates.connect(self._copy_coordinates)
        self.canvas_view.zoom_changed.connect(self._on_zoom_changed)
        self.canvas_view.measure_updated.connect(self._on_measure_updated)

        # ---- 右侧：参数与 JSON 编辑器 ----
        self.inspector = InspectorPanel(self.ctx)
        self.inspector.step_tab.step_changed.connect(self._rerun_and_display)
        self.inspector.entity_tab.data_saved.connect(self._on_json_data_saved)
        self.inspector.entity_tab.locate_province_requested.connect(self._on_locate_province)
        self.inspector.entity_tab.request_place_label_mode.connect(self._enter_place_label_mode)
        self.routes = RouteEditor(self.ctx, self.canvas_view)
        self.inspector.addTab(self.routes, "线路")
        self.routes.changed.connect(self._rerun_and_display)
        self.layout_editor = LayoutEditor(
            self.ctx,
            self.pipeline,
            self.canvas_view,
            lambda: self.theme_manager.save_theme_steps(self._current_theme_id, self.pipeline.steps),
        )
        self.inspector.addTab(self.layout_editor, "版面")
        self.layout_editor.changed.connect(self._on_layout_changed)
        self.layout_editor.saved_message.connect(lambda msg: self.statusBar().showMessage(msg, 4500))
        self.city_label_editor = CityLabelEditor(
            self.ctx,
            self.pipeline,
            self.canvas_view,
            lambda: self._current_theme_id,
        )
        self.inspector.addTab(self.city_label_editor, "城市与标注")
        self.city_label_editor.changed.connect(self._rerun_and_display)
        self.city_label_editor.saved_message.connect(lambda msg: self.statusBar().showMessage(msg, 4500))
        self.inspector.currentChanged.connect(self._on_inspector_tab)

        splitter.addWidget(left_panel)
        splitter.addWidget(self.canvas_view)
        splitter.addWidget(self.inspector)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)

    def _build_statusbar(self) -> None:
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lbl_coord = QLabel("像素: - | 经纬度: -")
        self.lbl_coord.setToolTip("在地图上单击右键复制 [经度, 纬度]，东经和北纬为正")
        self.lbl_entity = QLabel("悬停区域: -")
        self.lbl_zoom = QLabel("缩放: 100%")
        self.lbl_perf = QLabel("耗时: -")

        sb.addWidget(self.lbl_coord, 2)
        sb.addWidget(self.lbl_entity, 3)
        sb.addPermanentWidget(self.lbl_perf)
        sb.addPermanentWidget(self.lbl_zoom)

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save_active)

    def _save_active(self) -> None:
        if self.routes.isVisible():
            self.routes.setFocus()
            self.routes.save_changes()
        elif self.layout_editor.isVisible():
            self.layout_editor.setFocus()
            self.layout_editor.save_changes()
        elif self.city_label_editor.isVisible():
            self.city_label_editor.setFocus()
            self.city_label_editor.save_changes()
        else:
            self.inspector.entity_tab.apply_and_save()

    def _on_layout_changed(self) -> None:
        # 同步右侧步骤参数面板（若当前正选中对应图层）并立刻局部重绘
        step_idx = self._selected_step_index()
        if 0 <= step_idx < len(self.pipeline.steps):
            self.inspector.step_tab.load_step(self.pipeline.steps[step_idx])
        self._rerun_and_display()

    def _on_inspector_tab(self, index: int) -> None:
        active_w = self.inspector.widget(index)
        if active_w is self.routes:
            self.tool_combo.setCurrentIndex(0)
            self.view_mode_combo.setCurrentIndex(0)
            self.canvas_view.set_province_highlight(None)
            self.canvas_view.set_anchor_marker(None)
            if any(s.step_type == "routes" and not s.enabled for s in self.pipeline.steps):
                self.apply_map_mode("trade")
            self.step_list.setCurrentRow(len(self.pipeline.steps))
        elif active_w is self.layout_editor:
            self.tool_combo.setCurrentIndex(0)
            self.view_mode_combo.setCurrentIndex(0)
            self.canvas_view.set_province_highlight(None)
            self.canvas_view.set_anchor_marker(None)
            self.step_list.setCurrentRow(len(self.pipeline.steps))
            self.layout_editor.refresh()
        elif active_w is self.city_label_editor:
            self.tool_combo.setCurrentIndex(0)
            self.view_mode_combo.setCurrentIndex(0)
            self.canvas_view.set_province_highlight(None)
            self.canvas_view.set_anchor_marker(None)
            self.step_list.setCurrentRow(len(self.pipeline.steps))
            self.city_label_editor.refresh()

    def _discard_route_edits(self) -> bool:
        if self.routes.dirty:
            reply = QMessageBox.question(self, "线路尚未保存", "放弃未保存的线路修改？",
                                         QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply != QMessageBox.Yes:
                return False
        if self.layout_editor.dirty:
            reply = QMessageBox.question(self, "版面尚未保存", "放弃未保存的版面位置修改？",
                                         QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply != QMessageBox.Yes:
                return False
        if self.city_label_editor.dirty:
            reply = QMessageBox.question(self, "城市与标注尚未保存", "放弃未保存的城市与文字标注修改？",
                                         QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply != QMessageBox.Yes:
                return False
        return True

    def closeEvent(self, event):
        if self._discard_route_edits():
            super().closeEvent(event)
        else:
            event.ignore()

    # ------------------------------------------------------------------
    # 主题与步骤列表管理
    # ------------------------------------------------------------------
    def _select_theme(self, theme_id: str) -> None:
        theme = self.theme_manager.get(theme_id)
        self._current_theme_id = theme_id

        idx = self.theme_combo.findData(theme_id)
        if idx >= 0:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(idx)
            self.theme_combo.blockSignals(False)

        self.pipeline.set_steps(theme.clone_steps())
        self.pipeline.clear_cache()
        self._rebuild_step_list(select_row=len(self.pipeline.steps))  # 默认选中最后一步
        self.layout_editor.clear_state()
        self.city_label_editor.refresh()
        self._rerun_and_display()

    def _rebuild_step_list(self, select_row: int = 0) -> None:
        self._updating_list = True
        self.step_list.clear()

        # 第 0 行固定代表起点：全透明底图
        base_item = QListWidgetItem(f"00 全透明底图 ({self.ctx.width}×{self.ctx.height})")
        base_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        self.step_list.addItem(base_item)

        for cfg in self.pipeline.steps:
            item = QListWidgetItem(cfg.name)
            item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsUserCheckable
            )
            item.setCheckState(Qt.CheckState.Checked if cfg.enabled else Qt.CheckState.Unchecked)
            self.step_list.addItem(item)

        self._updating_list = False
        clamped = max(0, min(select_row, self.step_list.count() - 1))
        self.step_list.setCurrentRow(clamped)

    def _selected_step_index(self) -> int:
        """返回选中的管线步骤索引；-1 表示选中第 0 行（全透明起点底图）。"""
        return self.step_list.currentRow() - 1

    def _refresh_step_list_labels(self) -> None:
        self._updating_list = True
        for i, cfg in enumerate(self.pipeline.steps):
            item = self.step_list.item(i + 1)
            if item is None:
                continue
            suffix = ""
            if i < len(self._last_results):
                r = self._last_results[i]
                if not cfg.enabled:
                    suffix = "  [关闭]"
                elif r.cache_hit:
                    suffix = "  [缓存]"
                else:
                    suffix = f"  [{r.elapsed_ms:.0f}ms]"
            item.setText(f"{cfg.name}{suffix}")
        self._updating_list = False

    # ------------------------------------------------------------------
    # 管线执行与画布显示
    # ------------------------------------------------------------------
    def _rerun_and_display(self) -> None:
        step_idx = self._selected_step_index()
        if step_idx < 0:
            self.canvas_view.set_rgba_image(create_transparent_canvas(self.ctx.width, self.ctx.height))
            self.lbl_perf.setText("起点: 全透明画布")
            return

        results = self.pipeline.run(self.ctx, up_to_index=step_idx)
        self._last_results = results
        self._refresh_step_list_labels()

        total_ms = sum(r.elapsed_ms for r in results)
        hits = sum(1 for r in results if r.cache_hit)
        self.lbl_perf.setText(f"本次重算: {total_ms:.0f} ms (缓存命中 {hits}/{len(results)})")
        self.pipeline_info_lbl.setText(
            f"当前查看第 {step_idx + 1}/{len(self.pipeline.steps)} 步 · "
            f"{'累积合成' if self._view_mode == 'composite' else '仅本层透明输出'}"
        )

        if self._view_mode == "isolated":
            iso = self.pipeline.render_isolated_layer(self.ctx, step_idx)
            self.canvas_view.set_rgba_image(iso)
        else:
            self.canvas_view.set_rgba_image(results[step_idx].composite)

    # ------------------------------------------------------------------
    # 交互回调
    # ------------------------------------------------------------------
    def _on_theme_combo_changed(self, idx: int) -> None:
        tid = self.theme_combo.itemData(idx)
        if tid and tid != self._current_theme_id:
            if not self._discard_route_edits():
                old_idx = self.theme_combo.findData(self._current_theme_id)
                if old_idx >= 0:
                    self.theme_combo.blockSignals(True)
                    self.theme_combo.setCurrentIndex(old_idx)
                    self.theme_combo.blockSignals(False)
                return
            if self.inspector.currentWidget() is self.routes:
                self.inspector.setCurrentWidget(self.inspector.step_tab)
            self._select_theme(tid)

    def apply_map_mode(self, mode: str) -> None:
        if mode != "trade" and self.inspector.currentWidget() is self.routes:
            self.inspector.setCurrentWidget(self.inspector.step_tab)
        apply_map_mode(self.pipeline.steps, mode)
        self.view_mode_combo.setCurrentIndex(0)
        self._rebuild_step_list(select_row=len(self.pipeline.steps))
        self.layout_editor.refresh()
        self.statusBar().showMessage(f"已切换至{MAP_MODES[mode]}，可用“保存主题配置”保留方案。", 3500)

    def _on_view_mode_changed(self, idx: int) -> None:
        self._view_mode = str(self.view_mode_combo.itemData(idx) or "composite")
        self._rerun_and_display()

    def _on_tool_mode_changed(self, idx: int) -> None:
        self._interaction_mode = str(self.tool_combo.itemData(idx) or "select")
        if self._interaction_mode != "select" and self.inspector.currentWidget() in (self.routes, self.layout_editor, self.city_label_editor):
            self.inspector.setCurrentWidget(self.inspector.step_tab)
        self.canvas_view.set_tool_mode(self._interaction_mode)

    def _enter_place_label_mode(self, target: str) -> None:
        mode = "place_nation_label" if target == "nation" else "place_province_label"
        idx = self.tool_combo.findData(mode)
        if idx >= 0:
            self.tool_combo.setCurrentIndex(idx)
        self.statusBar().showMessage(
            f"请在地图上左键点击新的{'国名' if target == 'nation' else '省名'}标注位置…", 4000
        )

    def _on_step_selected(self, row: int) -> None:
        if self._updating_list:
            return
        step_idx = row - 1
        if 0 <= step_idx < len(self.pipeline.steps):
            self.inspector.step_tab.load_step(self.pipeline.steps[step_idx])
        else:
            self.inspector.step_tab.load_step(None)
        self._rerun_and_display()

    def _on_step_item_toggled(self, item: QListWidgetItem) -> None:
        if self._updating_list:
            return
        row = self.step_list.row(item)
        step_idx = row - 1
        if 0 <= step_idx < len(self.pipeline.steps):
            self.pipeline.steps[step_idx].enabled = item.checkState() == Qt.CheckState.Checked
            self.layout_editor.refresh()
            self._rerun_and_display()

    def _on_add_step(self) -> None:
        all_cls = StepRegistry.all_classes()
        options = [f"{cls.display_name} ({stype})" for stype, cls in sorted(all_cls.items())]
        keys = [stype for stype, _ in sorted(all_cls.items())]
        choice, ok = QInputDialog.getItem(self, "新增图层步骤", "选择要添加的算子类型:", options, 0, False)
        if not ok or not choice:
            return
        stype = keys[options.index(choice)]
        cls = all_cls[stype]
        insert_at = max(0, self._selected_step_index() + 1)
        new_cfg = StepConfig(
            id=f"custom_{len(self.pipeline.steps) + 1:02d}_{stype}",
            step_type=stype,
            name=f"{len(self.pipeline.steps) + 1:02d} {cls.display_name}",
            enabled=True,
            blend_mode="normal",
            opacity=1.0,
            params={},
        )
        self.pipeline.steps.insert(insert_at, new_cfg)
        self._rebuild_step_list(select_row=insert_at + 1)
        self._rerun_and_display()

    def _on_remove_step(self) -> None:
        idx = self._selected_step_index()
        if idx < 0 or idx >= len(self.pipeline.steps):
            return
        self.pipeline.steps.pop(idx)
        self._rebuild_step_list(select_row=max(0, idx))
        self._rerun_and_display()

    def _move_selected_step(self, delta: int) -> None:
        idx = self._selected_step_index()
        new_idx = idx + delta
        if idx < 0 or new_idx < 0 or new_idx >= len(self.pipeline.steps):
            return
        self.pipeline.steps[idx], self.pipeline.steps[new_idx] = (
            self.pipeline.steps[new_idx],
            self.pipeline.steps[idx],
        )
        self._rebuild_step_list(select_row=new_idx + 1)
        self._rerun_and_display()

    def _on_pixel_hovered(self, x: int, y: int) -> None:
        self.lbl_coord.setText(f"像素: ({x}, {y}) | 经纬度: {self.ctx.format_lonlat(x, y)}")
        pkey = self.ctx.province_key_at(x, y)
        if pkey:
            pdata = self.ctx.provinces.get(pkey, {})
            st = self.ctx.province_stats[pkey]
            nid = pdata.get("nation_id", st.raw_nation_hex)
            nation = self.ctx.nations.get(nid, {})
            faction = self.ctx.factions.get(nation.get("faction"), {})
            parts = [faction.get("name"), MEMBERSHIPS.get(nation.get("membership")),
                     nation.get("name") or "未归属", pdata.get("name")]
            self.lbl_entity.setText(" / ".join(p for p in parts if p) + f"  ({st.area_km2:,.0f} km²)")
        elif self.ctx.land_mask[y, x]:
            self.lbl_entity.setText("无主陆地 / 未划界区域")
        else:
            self.lbl_entity.setText("海洋")

    def _on_pixel_left(self) -> None:
        self.lbl_coord.setText("像素: - | 经纬度: -")
        self.lbl_entity.setText("悬停区域: -")

    def _copy_coordinates(self, x: int, y: int) -> None:
        lon, lat = self.ctx.pixel_to_lonlat(x, y)
        text = f"[{lon:.2f}, {lat:.2f}]"
        QApplication.clipboard().setText(text)
        self.statusBar().showMessage(f"已复制 [经度, 纬度]：{text}  ·  像素 ({x}, {y})", 3500)

    def _on_pixel_clicked(self, x: int, y: int) -> None:
        if self._interaction_mode == "place_nation_label":
            self.inspector.entity_tab.set_placed_anchor("nation", x, y)
            self.canvas_view.set_anchor_marker((x, y))
            self.tool_combo.setCurrentIndex(0)
            self.statusBar().showMessage(f"已更新国名标注坐标为 ({x}, {y}) 并回写 JSON", 3500)
            return

        if self._interaction_mode == "place_province_label":
            self.inspector.entity_tab.set_placed_anchor("province", x, y)
            self.canvas_view.set_anchor_marker((x, y))
            self.tool_combo.setCurrentIndex(0)
            self.statusBar().showMessage(f"已更新省名标注坐标为 ({x}, {y}) 并回写 JSON", 3500)
            return

        pkey = self.ctx.province_key_at(x, y)
        if not pkey:
            self.canvas_view.set_province_highlight(None)
            self.canvas_view.set_anchor_marker(None)
            self.inspector.entity_tab.select_province(None)
            return

        self._highlight_province(pkey)
        self.inspector.entity_tab.select_province(pkey)
        self.inspector.setCurrentWidget(self.inspector.entity_tab)

    def _highlight_province(self, pkey: str) -> None:
        st = self.ctx.province_stats.get(pkey)
        if not st:
            self.canvas_view.set_province_highlight(None)
            return
        x0, y0, x1, y1 = st.bbox
        sub_mask = self.ctx.province_id_map[y0 : y1 + 1, x0 : x1 + 1] == st.province_index
        self.canvas_view.set_province_highlight(sub_mask, offset_x=x0, offset_y=y0)
        self.canvas_view.set_anchor_marker(self.ctx.get_province_label_pos(pkey))

    def _on_locate_province(self, pkey: str) -> None:
        st = self.ctx.province_stats.get(pkey)
        if st:
            self.canvas_view.focus_on_rect(*st.bbox)

    def _on_json_data_saved(self) -> None:
        self._rerun_and_display()
        self.statusBar().showMessage("JSON 数据已回写磁盘，相关图层已自动刷新。", 3500)

    def _on_zoom_changed(self, zoom: float) -> None:
        self.lbl_zoom.setText(f"缩放: {zoom * 100:.0f}%")

    def _on_measure_updated(self, px_dist: float, km_dist: float, x1: int, y1: int, x2: int, y2: int) -> None:
        sphere_km = self.ctx.geography.great_circle_km(x1, y1, x2, y2)
        self.statusBar().showMessage(
            f"球面最短距离 {sphere_km:,.1f} km  |  图上直线 {px_dist:,.1f} px（平面 {km_dist:,.1f} km）"
            f"  |  {self.ctx.format_lonlat(x1, y1)} → {self.ctx.format_lonlat(x2, y2)}", 6000
        )

    def _on_reload_rasters(self) -> None:
        if not self._discard_route_edits():
            return
        try:
            self.ctx.reload_rasters()
            self.ctx.reload_json_data()
            self.routes.reload()
            self.layout_editor.clear_state()
            self.city_label_editor.clear_state()
            self.inspector.entity_tab.select_province(self.inspector.entity_tab.selected_province_key)
            self._rerun_and_display()
            self.statusBar().showMessage("已重新加载全部底图 PNG 与 JSON。", 3500)
        except Exception as exc:
            QMessageBox.critical(self, "重载失败", str(exc))

    def _on_save_theme(self) -> None:
        try:
            saved_path = self.theme_manager.save_theme_steps(self._current_theme_id, self.pipeline.steps)
            self.statusBar().showMessage(f"主题配置已保存到 {saved_path}", 4000)
        except Exception as exc:
            QMessageBox.critical(self, "保存主题失败", str(exc))

    def _on_export_png(self) -> None:
        default_dir = self.ctx.tool_root / self.ctx.config.get("output_dir", "output")
        default_dir.mkdir(parents=True, exist_ok=True)
        default_file = default_dir / f"world_{self._current_theme_id}.png"
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "导出无损像素级世界地图 PNG",
            str(default_file),
            "PNG 图像 (*.png)",
        )
        if not out_path:
            return
        try:
            results = self.pipeline.run(self.ctx)
            if not results:
                rgba = create_transparent_canvas(self.ctx.width, self.ctx.height)
            else:
                rgba = results[-1].composite
            save_png_lossless(rgba, out_path)
            self.statusBar().showMessage(f"已导出无损 PNG: {out_path}", 5000)
        except Exception as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
