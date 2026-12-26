"""基础地理图例与多纬度比例尺算子。

特点：
- 自动联动当前管线中已启用的边界、水系、陆地与经纬网图层，实时同步颜色与线型；
- 支持经典单条赤道比例尺与等距圆柱投影专用的多纬度变比例尺（0°–60°）；
- 基础图例框与比例尺框各自独立开关和定位，便于适配不同主题与版面留白。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

from engine.canvas import parse_hex_color
from engine.context import WorldContext
from engine.fonts import load_cjk_font
from engine.step import BaseStep, ParamSpec, register_step

RGBA = Tuple[int, int, int, int]


def _blend_on_paper(color: RGBA, paper: RGBA, opacity: float) -> RGBA:
    """将带不透明度的图层色柔和混合到底纸色上，保证图例样本清晰可辨。"""
    paper_lum = 0.299 * paper[0] + 0.587 * paper[1] + 0.114 * paper[2]
    if paper_lum < 60:
        # 深色底纸上不再向纯黑压暗，保留图层本色以维持清晰对比度
        return (color[0], color[1], color[2], 255)
    eff = max(0.60, min(1.0, float(opacity))) * (color[3] / 255.0)
    r = round(color[0] * eff + paper[0] * (1.0 - eff))
    g = round(color[1] * eff + paper[1] * (1.0 - eff))
    b = round(color[2] * eff + paper[2] * (1.0 - eff))
    return (r, g, b, 255)


def _with_alpha(color: RGBA, alpha: int) -> RGBA:
    return (color[0], color[1], color[2], max(0, min(255, int(alpha))))


def _collect_legend_items(ctx: WorldContext, paper: RGBA) -> List[Dict[str, Any]]:
    """从当前管线已启用图层自动提取基础图例条目。"""
    active = getattr(ctx, "active_steps", {}) or {}
    items: List[Dict[str, Any]] = []

    # 1. 国界线
    if "nation_border" in active:
        st = active["nation_border"]
        p = st["params"]
        col = _blend_on_paper(parse_hex_color(p.get("color", "#1E2229")), paper, st["opacity"])
        items.append({"kind": "solid", "label": "国界线", "color": col, "width": max(4, min(7, int(p.get("thickness", 2)) * 2))})
    elif "tactical_borders" in active:
        st = active["tactical_borders"]
        p = st["params"]
        col = _blend_on_paper(parse_hex_color(p.get("border_color", "#DCEEFF")), paper, st["opacity"])
        items.append({"kind": "solid", "label": "国界线", "color": col, "width": 4})

    # 2. 国内省界
    if "province_border" in active:
        st = active["province_border"]
        p = st["params"]
        col = _blend_on_paper(parse_hex_color(p.get("color", "#3B3E45")), paper, st["opacity"])
        items.append({
            "kind": "dashed" if p.get("dashed", False) else "solid",
            "label": "国内省界",
            "color": col,
            "width": 3,
            "dash": (12, 10),
        })

    # 3. 海岸线
    if "coastline_border" in active:
        st = active["coastline_border"]
        p = st["params"]
        col = _blend_on_paper(parse_hex_color(p.get("color", "#38607A")), paper, st["opacity"])
        shallow = None
        if "ocean_fill" in active:
            op = active["ocean_fill"]["params"]
            if int(op.get("shallow_width", 0)) > 0:
                shallow = parse_hex_color(op.get("shallow_color", "#D6ECF7"))
        items.append({"kind": "coast", "label": "海岸线", "color": col, "shallow": shallow, "width": 3})
    elif "tactical_borders" in active:
        st = active["tactical_borders"]
        p = st["params"]
        col = _blend_on_paper(parse_hex_color(p.get("coast_color", "#4BA8D8")), paper, st["opacity"])
        items.append({"kind": "coast", "label": "海岸线", "color": col, "shallow": None, "width": 3})

    # 4. 河流与湖泊
    if "rivers" in active:
        st = active["rivers"]
        p = st["params"]
        col = _blend_on_paper(parse_hex_color(p.get("color", "#5CA5D6")), paper, st["opacity"])
        items.append({"kind": "river", "label": "河流与湖泊", "color": col, "width": 4})

    # 5. 未划界陆地
    if "land_fill" in active:
        st = active["land_fill"]
        p = st["params"]
        col = parse_hex_color(p.get("color", "#EAE6DA"))
        items.append({"kind": "swatch", "label": "未划界陆地", "color": col})

    # 6. 前沿警示线（暗夜态势图）
    if "tactical_borders" in active and active["tactical_borders"]["params"].get("show_frontlines", False):
        items.append({
            "kind": "dual",
            "label": "前沿警示线",
            "color": (232, 62, 51, 255),
            "secondary": (242, 188, 61, 255),
            "width": 4,
        })

    # 7. 经纬网特殊线（自动跟随 project.json 的地轴倾角）
    if "graticule" in active:
        st = active["graticule"]
        p = st["params"]
        tilt = float(ctx.geography.axial_tilt)
        eq_col = _blend_on_paper(parse_hex_color(p.get("equator_color", "#3C6B8A")), paper, st["opacity"])
        sp_col = _blend_on_paper(parse_hex_color(p.get("special_color", "#426F89")), paper, st["opacity"])
        items.append({"kind": "solid", "label": "赤道 / 本初子午线", "color": eq_col, "width": 4})
        if p.get("show_tropics", True):
            items.append({
                "kind": "dashed",
                "label": f"回归线（{tilt:g}°）",
                "color": sp_col,
                "width": 3,
                "dash": (18, 10),
            })
        if p.get("show_polar_circles", True):
            polar_lat = 90.0 - tilt
            items.append({
                "kind": "dashdot",
                "label": f"极圈（{polar_lat:g}°）",
                "color": sp_col,
                "width": 3,
            })

    return items


def _draw_symbol(draw: ImageDraw.ImageDraw, item: Dict[str, Any], x0: int, x1: int, cy: int, ink: RGBA) -> None:
    kind = item["kind"]
    col = item["color"]
    w = int(item.get("width", 4))

    if kind == "solid":
        draw.line((x0, cy, x1, cy), fill=col, width=w)
    elif kind == "dashed":
        on_len, off_len = item.get("dash", (16, 10))
        period = on_len + off_len
        pos = x0
        while pos < x1:
            end = min(x1, pos + on_len)
            draw.line((pos, cy, end, cy), fill=col, width=w)
            pos += period
    elif kind == "dashdot":
        pos = x0
        while pos < x1:
            end = min(x1, pos + 18)
            draw.line((pos, cy, end, cy), fill=col, width=w)
            dot_x = pos + 25
            if dot_x + 3 <= x1:
                draw.line((dot_x, cy, dot_x + 4, cy), fill=col, width=w)
            pos += 36
    elif kind == "coast":
        shallow = item.get("shallow")
        if shallow is not None:
            draw.rectangle((x0, cy + 1, x1, cy + 9), fill=shallow)
        draw.line((x0, cy, x1, cy), fill=col, width=w)
    elif kind == "river":
        pts = []
        span = max(1, x1 - x0)
        for i in range(span + 1):
            t = i / span
            y = cy + math.sin(t * math.tau * 1.5) * 6.0
            pts.append((x0 + i, y))
        draw.line(pts, fill=col, width=w, joint="curve")
    elif kind == "swatch":
        draw.rectangle((x0 + 8, cy - 12, x1 - 8, cy + 12), fill=col, outline=_with_alpha(ink, 150), width=2)
    elif kind == "dual":
        draw.line((x0, cy - 3, x1, cy - 3), fill=col, width=w)
        draw.line((x0, cy + 3, x1, cy + 3), fill=item["secondary"], width=max(2, w - 1))


def _draw_legend_box(
    draw: ImageDraw.ImageDraw,
    ctx: WorldContext,
    params: Dict[str, Any],
    paper: RGBA,
    ink: RGBA,
) -> None:
    items = _collect_legend_items(ctx, paper)
    climate_note = str(params["climate_note"]).strip() if params["show_climate"] else ""
    if not items and not climate_note:
        return

    style = params["font_style"]
    title_font = load_cjk_font(style, 44)
    body_font = load_cjk_font(style, 31)
    note_font = load_cjk_font(style, 29)

    cols = max(1, min(3, int(params["columns"])))
    box_w = int(params["box_width"])
    pad_x = 46
    row_h = 48
    n_rows = math.ceil(len(items) / cols) if items else 0

    header_h = 80
    body_top_pad = 16 if n_rows else 0
    bottom_pad = 20 if n_rows else 14
    box_h = header_h + body_top_pad + n_rows * row_h + bottom_pad

    x = int(params["legend_x"])
    y = int(params["legend_y"])

    draw.rectangle((x, y, x + box_w, y + box_h), fill=paper, outline=ink, width=3)
    draw.text((x + pad_x, y + 44), "图例", font=title_font, fill=ink, anchor="lm")
    if climate_note:
        draw.text((x + box_w - pad_x, y + 46), climate_note, font=note_font, fill=_with_alpha(ink, 220), anchor="rm")

    if n_rows:
        div_y = y + header_h
        draw.line((x + pad_x, div_y, x + box_w - pad_x, div_y), fill=_with_alpha(ink, 95), width=2)
        col_gap = 36
        inner_w = box_w - 2 * pad_x
        col_w = (inner_w - col_gap * (cols - 1)) / cols
        sym_w = 88
        for idx, item in enumerate(items):
            r = idx // cols
            c = idx % cols
            cx0 = round(x + pad_x + c * (col_w + col_gap))
            cy = div_y + body_top_pad + r * row_h + row_h // 2
            _draw_symbol(draw, item, cx0, cx0 + sym_w, cy, ink)
            draw.text((cx0 + sym_w + 22, cy), item["label"], font=body_font, fill=ink, anchor="lm")


def _scale_ticks(max_km: int) -> List[int]:
    if max_km <= 1000:
        step = 250
    elif max_km <= 2000:
        step = 500
    elif max_km <= 3000:
        step = 1000
    else:
        step = 1000
    ticks = list(range(0, max_km + 1, step))
    if ticks[-1] != max_km:
        ticks.append(max_km)
    return ticks


def _draw_scale_box(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    ctx: WorldContext,
    params: Dict[str, Any],
    paper: RGBA,
    ink: RGBA,
    accent: RGBA,
) -> None:
    km_per_px = float(ctx.geography.km_per_pixel)
    max_km = max(250, int(params["scale_max_km"]))
    ticks = _scale_ticks(max_km)

    style = params["font_style"]
    title_font = load_cjk_font(style, 40)
    sub_font = load_cjk_font(style, 26)
    tick_font = load_cjk_font(style, 25)
    lat_font = load_cjk_font(style, 26)

    x = int(params["scale_x"])
    y = int(params["scale_y"])
    pad_x = 46

    if params["scale_style"] == "single":
        bar_w = max_km / km_per_px
        box_w = max(int(params["box_width"]), round(bar_w + pad_x * 2 + 60))
        box_h = 176
        draw.rectangle((x, y, x + box_w, y + box_h), fill=paper, outline=ink, width=3)
        draw.text((x + pad_x, y + 40), "比例尺（千米）", font=title_font, fill=ink, anchor="lm")
        draw.text((x + box_w - pad_x, y + 42), "赤道与经线", font=sub_font, fill=_with_alpha(ink, 200), anchor="rm")
        draw.line((x + pad_x, y + 72, x + box_w - pad_x, y + 72), fill=_with_alpha(ink, 90), width=2)

        bar_x0 = round(x + (box_w - bar_w) / 2)
        bar_y0 = y + 98
        bar_h = 18
        for i in range(len(ticks) - 1):
            tx0 = round(bar_x0 + ticks[i] / km_per_px)
            tx1 = round(bar_x0 + ticks[i + 1] / km_per_px)
            fill = accent if i % 2 == 0 else paper
            draw.rectangle((tx0, bar_y0, tx1, bar_y0 + bar_h), fill=fill, outline=ink, width=2)
        for d in ticks:
            tx = round(bar_x0 + d / km_per_px)
            label = f"{d} km" if d == ticks[-1] else str(d)
            draw.text((tx, bar_y0 + bar_h + 12), label, font=tick_font, fill=ink, anchor="mt")
        return

    # 多纬度变比例尺（0° ~ 60° 连续曲线图）
    lat_max = 60.0
    lat_marks = (0, 20, 40, 60)
    max_bar_px = max_km / (km_per_px * math.cos(math.radians(lat_max)))

    left_margin = 104   # 含左侧纬度标签（0°/20°/40°/60°）
    right_margin = 92   # 含右侧 "2000 km" 标注余量
    box_w = max(int(params["box_width"]), math.ceil(left_margin + max_bar_px + right_margin))

    header_h = 68
    top_label_space = 50
    graph_h = 146
    bottom_label_space = 50
    box_h = header_h + top_label_space + graph_h + bottom_label_space

    draw.rectangle((x, y, x + box_w, y + box_h), fill=paper, outline=ink, width=3)
    draw.text((x + pad_x, y + 36), "多纬度比例尺（千米）", font=title_font, fill=ink, anchor="lm")
    draw.text((x + box_w - pad_x, y + 38), "沿经线同 0° 纬线", font=sub_font, fill=_with_alpha(ink, 200), anchor="rm")
    draw.line((x + pad_x, y + header_h, x + box_w - pad_x, y + header_h), fill=_with_alpha(ink, 95), width=2)

    # 若面板比 60° 最大宽度更宽，水平居中对齐图表区域
    used_w = left_margin + max_bar_px + right_margin
    extra_x = max(0.0, (box_w - used_w) / 2.0)
    gx0 = x + left_margin + extra_x
    gy0 = y + header_h + top_label_space
    gy1 = gy0 + graph_h

    def _pt(km: float, lat_deg: float) -> Tuple[float, float]:
        px = km / (km_per_px * math.cos(math.radians(lat_deg)))
        py = gy0 + (lat_deg / lat_max) * graph_h
        return (gx0 + px, py)

    sample_lats = [deg * 0.5 for deg in range(0, int(lat_max * 2) + 1)]

    # 使用 2x 超采样绘制曲线与填充带，抗锯齿如矢量印刷
    ss = 2
    patch_x0 = math.floor(gx0) - 4
    patch_y0 = math.floor(gy0) - 12
    patch_w = math.ceil(max_bar_px) + 12
    patch_h = math.ceil(graph_h) + 24
    patch = Image.new("RGBA", (patch_w * ss, patch_h * ss), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(patch, "RGBA")

    def _ppt(km: float, lat_deg: float) -> Tuple[float, float]:
        px, py = _pt(km, lat_deg)
        return ((px - patch_x0) * ss, (py - patch_y0) * ss)

    # 1. 交替浅色填充带（让等距曲线读数一目了然）
    band_dark = _with_alpha(accent, 48)
    band_light = _with_alpha(accent, 16)
    for i in range(len(ticks) - 1):
        d0, d1 = ticks[i], ticks[i + 1]
        left_curve = [_ppt(d0, deg) for deg in sample_lats]
        right_curve = [_ppt(d1, deg) for deg in reversed(sample_lats)]
        pdraw.polygon(left_curve + right_curve, fill=band_dark if i % 2 == 0 else band_light)

    # 2. 纬度水平参考线（0°, 20°, 40°, 60°）
    for deg in lat_marks:
        lx0, ly = _ppt(0, deg)
        lx1, _ = _ppt(max_km, deg)
        is_edge = deg in (0, int(lat_max))
        line_col = ink if is_edge else _with_alpha(ink, 145)
        pdraw.line((lx0, ly, lx1, ly), fill=line_col, width=2 * ss if is_edge else ss)

    # 3. 顶部 0° 与底部 60° 经典黑白/主题交替刻度细条
    bar_t = 7
    bar_fill_light = (paper[0], paper[1], paper[2], 255)
    for deg, y_off in ((0, -bar_t), (int(lat_max), 0)):
        _, base_y = _ppt(0, deg)
        for i in range(len(ticks) - 1):
            tx0, _ = _ppt(ticks[i], deg)
            tx1, _ = _ppt(ticks[i + 1], deg)
            fill = accent if i % 2 == 0 else bar_fill_light
            pdraw.rectangle(
                (tx0, base_y + y_off * ss, tx1, base_y + (y_off + bar_t) * ss),
                fill=fill,
                outline=ink,
                width=ss,
            )

    # 4. 等距光滑曲线（连接 0° 到 60° 的各里程刻度）
    for i, d in enumerate(ticks):
        curve = [_ppt(d, deg) for deg in sample_lats]
        is_bound = i == 0 or i == len(ticks) - 1
        pdraw.line(curve, fill=ink if is_bound else _with_alpha(ink, 190), width=2 * ss if is_bound else round(1.5 * ss))

    smooth = patch.resize((patch_w, patch_h), Image.Resampling.LANCZOS)
    image.alpha_composite(smooth, (patch_x0, patch_y0))

    # 5. 左侧纬度标签与顶部/底部公里数标注
    for deg in lat_marks:
        _, ly = _pt(0, deg)
        draw.text((gx0 - 16, ly), f"{deg}°", font=lat_font, fill=ink, anchor="rm")
    for d in ticks:
        label = f"{d} km" if d == ticks[-1] else str(d)
        tx_top, _ = _pt(d, 0)
        tx_bot, _ = _pt(d, lat_max)
        draw.text((tx_top, gy0 - bar_t - 7), label, font=tick_font, fill=ink, anchor="mb")
        draw.text((tx_bot, gy1 + bar_t + 8), label, font=tick_font, fill=ink, anchor="mt")


@register_step
class MapLegendStep(BaseStep):
    step_type = "map_legend"
    display_name = "图例与多纬度比例尺"
    description = "自动同步已启用图层的颜色与线型，绘制基础地理图例、气温注记与等距圆柱多纬度比例尺。"
    data_deps = frozenset()
    depends_on_pipeline = True
    param_specs = (
        ParamSpec("show_legend", "显示基础图例", "bool", True),
        ParamSpec("legend_x", "图例 X", "int", 5500, min_val=0, max_val=7200, step=10),
        ParamSpec("legend_y", "图例 Y", "int", 2465, min_val=0, max_val=3200, step=10),
        ParamSpec("show_climate", "显示气温注记", "bool", True),
        ParamSpec("climate_note", "气温注记", "str", "全球年均温  10.5 °C"),
        ParamSpec("columns", "图例列数", "int", 2, min_val=1, max_val=3, step=1),
        ParamSpec("show_scale", "显示比例尺", "bool", True),
        ParamSpec(
            "scale_style",
            "比例尺样式",
            "choice",
            "multi_lat",
            choices=(
                ("multi_lat", "多纬度比例尺（0°–60°）"),
                ("single", "单条赤道比例尺"),
            ),
        ),
        ParamSpec("scale_max_km", "比例尺量程 (km)", "int", 2000, min_val=500, max_val=4000, step=500),
        ParamSpec("scale_x", "比例尺 X", "int", 5500, min_val=0, max_val=7200, step=10),
        ParamSpec("scale_y", "比例尺 Y", "int", 2788, min_val=0, max_val=3200, step=10),
        ParamSpec("box_width", "面板宽度 (px)", "int", 1210, min_val=640, max_val=2000, step=10),
        ParamSpec(
            "font_style",
            "字体风格",
            "choice",
            "sans",
            choices=(("sans", "现代黑体"), ("serif", "古典宋体")),
        ),
        ParamSpec("paper", "面板底色", "color", "#F6F4EB"),
        ParamSpec("paper_opacity", "底色不透明度 (%)", "int", 100, min_val=0, max_val=100, step=2),
        ParamSpec("ink", "文字与边框色", "color", "#24394B"),
        ParamSpec("accent", "比例尺强调色", "color", "#3C6B8A"),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        image = Image.new("RGBA", (ctx.width, ctx.height), (0, 0, 0, 0))
        if not params["show_legend"] and not params["show_scale"]:
            return np.asarray(image)

        draw = ImageDraw.Draw(image, "RGBA")
        paper_base = parse_hex_color(params["paper"])
        paper_alpha = round(paper_base[3] * (int(params["paper_opacity"]) / 100.0))
        paper = _with_alpha(paper_base, paper_alpha)
        ink = parse_hex_color(params["ink"])
        accent = parse_hex_color(params["accent"])

        if params["show_legend"]:
            _draw_legend_box(draw, ctx, params, paper, ink)
        if params["show_scale"]:
            _draw_scale_box(image, draw, ctx, params, paper, ink, accent)

        return np.asarray(image)
