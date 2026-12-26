# 世界地图制作工坊（Kindred Map Studio）1.1

基于 **像素级底图 + JSON 结构化设定** 的分层地图构建流水线与可视化工作台。

- **输入画布**：`7200 × 3200`，等距圆柱投影，`20 px = 1°`，沿赤道和经线每度 80 km。
- **架构原则**：
  - **素材与工具分离**：底图 PNG、矢量徽记、人物立绘、专题图文与 Krita 原稿统一放在仓库上层 `../素材/`；通用世界观表（国家/省份/阵营/城市/线路）放在 `data/`。
  - **构建流与 UI 完全分离**：无头构建入口 [build.py](build.py) 与引擎 `engine/` 零 `PySide6` 依赖（SVG 渲染使用无头 `resvg-py`）；桌面交互工作台由 [studio.py](studio.py) 独立启动。
  - **声明式管线与目标清单**：图层的缓存依赖由各算子的 `data_deps` 声明；常用成品图在 [config/project.json](config/project.json) 的 `targets` 中统一管理，支持单次加载底图一键批量出图。
- **省份唯一键**：采用 `{国界图RGB}+{省份图RGB}` 复合键（如 `#B34D22+#906756`），不同国家内出现相同省份 RGB 也不会冲突。

---

## 快速启动

依赖通过 `uv` 分层管理：

```bash
cd 地图制作工具

# 仅安装无头构建流水线依赖（numpy + pillow + resvg-py，不含 PySide6）
uv sync

# 若需启动桌面可视化工作台，追加安装 studio 界面依赖（PySide6）
uv sync --extra studio
```

### 1. 无头构建流水线（`build.py`）

```bash
# 查看所有声明的成品构建目标 / 主题插件
.venv/bin/python build.py --list-targets
.venv/bin/python build.py --list-themes

# 一键构建全部成品图（7200×3200 底图只加载一次）
.venv/bin/python build.py --all

# 构建指定成品目标（可一次传多个）
.venv/bin/python build.py --target trade_507 night_briefing_507

# 临时按主题/模式单图渲染
.venv/bin/python build.py --theme modern_atlas --map-mode nation --out output/507_国家图.png

# 同时导出每一步的中间合成图
.venv/bin/python build.py --theme parchment_vintage --dump-steps output/steps
```

### 2. 可视化交互工作台（`studio.py`）

```bash
# 启动默认主题工作台
.venv/bin/python studio.py

# 指定初始主题或政区方案
.venv/bin/python studio.py --theme night_briefing
.venv/bin/python studio.py --theme modern_atlas --map-mode trade
```

---

## 目录结构

```text
仓库根目录/
├── 素材/                                  # 【统一素材来源：底图、徽记、立绘、专题与原稿】
│   ├── 底图/                              # 海岸线图.png / 河流与湖泊.png / 国界图.png / 省份图.png
│   ├── 徽记/                              # 现代国家联盟.svg / 意识国家联合体.svg
│   ├── 立绘/                              # 角色立绘及尺寸说明
│   ├── 原稿/                              # Krita (.kra) 工程原稿
│   └── 专题/507_暗夜态势/                 # briefing_507.json / briefing_507_sidebar.md / cns_labor_table.csv
│
└── 地图制作工具/
    ├── pyproject.toml                     # 核心构建依赖 vs [studio] 界面可选依赖
    ├── build.py                           # 【无头构建流 CLI，零 PySide6 依赖】
    ├── studio.py                          # 【PySide6 可视化工作台入口】
    ├── config/project.json                # 画布/投影参数、素材路径、数据路径与 targets 成品清单
    ├── data/                              # 【通用世界观结构化数据】
    │   ├── factions.json                  # 阵营定义、身份选项、配色、徽记路径与阵营名锚点
    │   ├── nations.json                   # 国家设定（名称、配色、联盟、首都、国名锚点等）
    │   ├── provinces.json                 # 省份设定（复合键 -> 省名、归属国家、地形、省名锚点等）
    │   ├── cities.json                    # 城市地标（首都/重要城市/城镇）与自由文字标注
    │   └── routes.json                    # 共享集散点、贸易线路和资料出处
    ├── engine/                            # 【纯构建引擎层，零 GUI 依赖】
    │   ├── context.py                     # WorldContext 素材与数据加载、索引与坐标换算
    │   ├── pipeline.py                    # 分层数据流执行引擎 + 声明式增量缓存
    │   ├── builder.py                     # 目标清单解析与多目标批构建
    │   ├── step.py                        # BaseStep 算子基类（data_deps）、ParamSpec 与 StepRegistry
    │   ├── theme.py                       # 主题插件发现与加载器（支持单文件或 steps/ 子包）
    │   ├── canvas.py                      # 透明底图创建、RGBA 混合合成与无损 PNG 保存
    │   ├── geography.py                   # 等距圆柱投影、坐标转换与大圆距离
    │   ├── factions.py                    # 阵营身份、配色与政区方案
    │   ├── routes.py                      # 线路投影、平滑与跨图边处理
    │   ├── fonts.py                       # 统一 CJK 字体加载与缓存
    │   ├── svg.py                         # 基于 resvg-py 的无头 SVG 栅格化与缓存
    │   └── steps/                         # 内置标准图层算子
    │       ├── _morph.py                  # 纯 NumPy 像素形态学与边界提取
    │       ├── ocean_fill.py              # 海洋渐变与浅海带
    │       ├── land_fill.py               # 陆地与无主荒地基底
    │       ├── province_fill.py           # 国家/省份/联盟填色 + 主题统一调色
    │       ├── borders.py                 # 海岸线、省界（支持虚线）、国界
    │       ├── rivers.py                  # 河流与湖泊掩码叠加
    │       ├── faction_overlay.py         # 阵营外缘、SVG 徽记、阵营名与动态名录
    │       ├── routes.py                  # 航道、贸易通路与编号名录
    │       ├── cities.py                  # 城市与重要地标（三级符号与方位偏移）
    │       ├── graticule.py               # 主次经纬网、特殊纬线与四边刻度
    │       ├── labels.py                  # 中文字体标注（支持 JSON 锚点覆盖与自定义文字）
    │       └── map_legend.py              # 自动联动管线的基础图例、气温注记与多纬度比例尺
    ├── themes/                            # 【主题风格插件目录】
    │   ├── modern_atlas/                  # 现代政区地图集
    │   ├── dark_tactical/                 # 暗黑战略沙盘
    │   ├── parchment_vintage/             # 古典羊皮纸（custom_steps.py 单文件算子示例）
    │   └── night_briefing/                # 暗夜战略态势图（steps/ 模块化算子包）
    │       ├── theme.json
    │       └── steps/
    │           ├── common.py              # 共享色表与专题配置加载
    │           ├── terrain.py             # 暗夜政区与战术国界/前沿警示线
    │           ├── lights.py              # 卫星夜景灯光与发光路网
    │           ├── labels.py              # 跨洲弯曲大字与暗夜地名/城市标
    │           ├── sidebar.py             # 左侧边缘渐变与 Markdown 梗概排版
    │           ├── hud.py                 # 阵营悬浮情报组（徽记、立绘、议会图、工时表）
    │           └── finish.py              # 胶片暗角与模拟光栅质感收尾
    ├── ui/                                # 【PySide6 可视化工作台，仅单向依赖 engine】
    │   ├── canvas_view.py                 # 像素精确画布（无模糊缩放、拖拽、选省高亮、测距）
    │   ├── inspector_panel.py             # 自动生成图层参数面板 + 省份/国家 JSON 编辑器
    │   ├── layout_editor.py               # 版面摆件可视化拖拽摆放（图例、比例尺、名录、徽记与悬浮组）
    │   ├── city_label_editor.py           # 城市地标、国名标注与自定义文字可视化编辑与拖拽
    │   ├── route_editor.py                # 线路选择、控制点拖动与撤销
    │   └── main_window.py                 # 主窗口
    └── output/                            # 成品输出目录（git 忽略）
```

---

## 世界历 507 年末成图方案

| 目标 ID | 成品图 | 主题 | 政区模式 | 说明 |
| --- | --- | --- | --- | --- |
| `trade_507` | `output/507_贸易图.png` | `modern_atlas` | `trade` | 阵营色 + 经纬网 + 阵营名录 + 19 条可见贸易通路 |
| `night_briefing_507` | `output/507_暗夜态势图.png` | `night_briefing` | — | 卫星夜景灯光、热点前沿线、跨洲弯曲大字与阵营情报 HUD |
| `nation_507` | `output/507_国家图.png` | `modern_atlas` | `nation` | 各国原色 + 省内轻微明暗变化，关闭阵营外缘与线路 |
| `faction_507` | `output/507_阵营图.png` | `modern_atlas` | `faction` | 同阵营统一色系区分成员身份，开启阵营外缘与名录 |
| `mixed_507` | `output/507_混合图.png` | `modern_atlas` | `mixed` | 各国原色 + 阵营外缘与名录 |
| `parchment` | `output/world_parchment_vintage.png` | `parchment_vintage` | — | 古典羊皮纸海图风格 |
| `dark_tactical` | `output/world_dark_tactical.png` | `dark_tactical` | — | 暗黑战略沙盘风格 |

- 阵营矢量徽记位于 [现代国家联盟.svg](../素材/徽记/现代国家联盟.svg) 与 [意识国家联合体.svg](../素材/徽记/意识国家联合体.svg)，在 `data/factions.json` 的 `emblem.path` 中引用。
- 507 暗夜态势图的图文配置、侧边栏 Markdown 与联合体工时核算表均位于 `../素材/专题/507_暗夜态势/`。
- 本初子午线在 [config/project.json](config/project.json) 中设为 `prime_meridian_x = 4450`，地轴倾角 `axial_tilt = 20°`（回归线 ±20°、极圈 ±70°）。

---

## 交互工作台操作速查

- **缩放**：鼠标滚轮（以光标为中心无级缩放，保持像素锐利）
- **平移**：按住 **右键 / 中键 / 空格+左键** 拖动
- **快捷键**：`F` 适应全图 · `1` 100% 原始像素 · `Ctrl+S` 保存并回写 JSON
- **查看每一步**：点击左侧管线中任意一步，可在顶部切换 **“累积到此步”** 或 **“仅看当前单层（透明底）”**
- **可视化编辑**：
  - **省份 / 国家 JSON** 页：点选地图省份修改名称、颜色、阵营与归属，国界线自动重算。
  - **线路** 页：拖动白点改当前线路、拖动蓝点改共享节点，`Shift + 左击` 插入拐点。
  - **城市与标注** 页：增删/拖拽城市、国名及自定义文字；自动读取当前主题地名算子的独立坐标字段。
  - **版面** 页：直接拖拽图例、比例尺、名录、阵营徽记与暗夜悬浮组。

---

## 如何扩展新主题或算子？

1. **仅调整配色/图层顺序/参数**：在 `themes/` 下复制任意目录并修改 `theme.json` 即可自动发现。
2. **新增自定义算子**：
   - 少量算子可放在 `themes/<主题名>/custom_steps.py`（参考 `parchment_vintage`）；
   - 复杂主题可拆为 `themes/<主题名>/steps/` 子包（参考 `night_briefing`）；
   - 继承 `engine.step.BaseStep`，使用 `@register_step` 注册，并通过 `data_deps = frozenset(...)` 声明数据依赖。
