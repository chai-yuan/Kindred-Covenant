"""经纬网、特殊纬线和图内刻度。绘图与工作台共用同一投影。"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from engine.canvas import parse_hex_color
from engine.context import WorldContext
from engine.fonts import load_cjk_font
from engine.geography import format_degree
from engine.step import BaseStep, ParamSpec, register_step


def _ticks(ctx: WorldContext, longitude: bool) -> list[tuple[int, int]]:
    """按真实度数取整度刻度，180° 只画一次。"""
    ticks = []
    for degree in (range(-180, 180) if longitude else range(-90, 91)):
        if longitude:
            pos = round(ctx.lonlat_to_pixel(degree, 0)[0])
            limit = ctx.width
        else:
            pos = round(ctx.lonlat_to_pixel(0, degree)[1])
            limit = ctx.height
        if 0 <= pos < limit:
            ticks.append((pos, degree))
    return sorted(ticks)


def _draw_frame(draw, size, ticks, longitude, interval, font, ink, halo):
    """各边每度一短刻，主刻度标数值；留出角落以免两轴文字重叠。"""
    w, h = size
    limit = w if longitude else h
    last_end = 0
    for pos, degree in ticks:
        major = degree % interval == 0
        length = 19 if major else 11 if degree % 5 == 0 else 5
        if longitude:
            lines = [(pos, 0, pos, length), (pos, h - 1, pos, h - 1 - length)]
            anchors = [(pos, 27, "mt"), (pos, h - 28, "mb")]
        else:
            lines = [(0, pos, length, pos), (w - 1, pos, w - 1 - length, pos)]
            anchors = [(27, pos, "lm"), (w - 28, pos, "rm")]
        for line in lines:
            draw.line(line, fill=ink, width=2 if major else 1)
        if not major:
            continue
        text = format_degree(degree, longitude=longitude, decimals=0)
        half = (font.getlength(text) if longitude else font.size) / 2
        margin = 30 + font.size
        if pos - half < max(last_end, margin) or pos + half > limit - margin:
            continue
        for x, y, anchor in anchors:
            draw.text((x, y), text, font=font, anchor=anchor, fill=ink, stroke_width=2, stroke_fill=halo)
        last_end = pos + half + 8


@register_step
class GraticuleStep(BaseStep):
    step_type = "graticule"
    display_name = "经纬网"
    description = "按工程零经线和地轴倾角绘制。建议放在陆地、政区填色之后，地名之前。"
    param_specs = (
        ParamSpec("step_degrees", "主网间隔 (°)", "int", 15, min_val=5, max_val=60, step=5),
        ParamSpec("minor_degrees", "次网间隔 (0 关闭)", "int", 5, min_val=0, max_val=30),
        ParamSpec("color", "网格线颜色", "color", "#557A95"),
        ParamSpec("equator_color", "赤道/零经线颜色", "color", "#365B75"),
        ParamSpec("special_color", "回归线/极圈颜色", "color", "#365B75"),
        ParamSpec("line_width", "主网线宽 (px)", "int", 1, min_val=1, max_val=4),
        ParamSpec("ocean_only", "仅在海洋绘制线条", "bool", False),
        ParamSpec("land_opacity", "陆地线条强度 (%)", "int", 45, min_val=0, max_val=100),
        ParamSpec("show_tropics", "南北回归线", "bool", True),
        ParamSpec("show_polar_circles", "南北极圈", "bool", True),
        ParamSpec("show_names", "特殊线名称", "bool", True),
        ParamSpec("show_frame", "四边刻度与度数", "bool", True),
        ParamSpec("font_size", "标注字号 (px)", "int", 28, min_val=12, max_val=60),
        ParamSpec("ink", "标注与刻度颜色", "color", "#22475F"),
        ParamSpec("halo", "标注描边颜色", "color", "#CDE4EF"),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: dict) -> np.ndarray:
        w, h = ctx.width, ctx.height
        image = Image.new("RGBA", (w, h))
        draw = ImageDraw.Draw(image)
        major = max(1, int(params["step_degrees"]))
        minor = max(0, int(params["minor_degrees"]))
        width = int(params["line_width"])
        grid = parse_hex_color(params["color"])
        axis = parse_hex_color(params["equator_color"])
        special = parse_hex_color(params["special_color"])
        meridians, parallels = _ticks(ctx, True), _ticks(ctx, False)

        for ticks, vertical in ((meridians, True), (parallels, False)):
            for pos, degree in ticks:
                if degree == 0:
                    continue
                if degree % major == 0:
                    alpha, lw = 0.52, width
                elif minor and degree % minor == 0:
                    alpha, lw = 0.20, 1
                else:
                    continue
                line = (pos, 0, pos, h - 1) if vertical else (0, pos, w - 1, pos)
                draw.line(line, fill=(*grid[:3], round(grid[3] * alpha)), width=lw)

        x0, y0 = map(round, ctx.lonlat_to_pixel(0, 0))
        tilt = float(ctx.geography.axial_tilt)
        names = [(y0, "赤道  0°")]
        # 虚线为回归线，点划线为极圈；间隙清空重合的普通纬线。
        for enabled, latitude, name, dotted in (
            (params["show_tropics"], tilt, "回归线", False),
            (params["show_polar_circles"], 90 - tilt, "极圈", True),
        ):
            if not enabled:
                continue
            for sign, prefix in ((1, "北"), (-1, "南")):
                lat = sign * latitude
                y = round(ctx.lonlat_to_pixel(0, lat)[1])
                if not 0 <= y < h or any(row == y for row, _ in names):
                    continue
                if lat.is_integer():
                    draw.line((0, y, w - 1, y), fill=(0, 0, 0, 0), width=width)
                for x in range(0, w, 44 if dotted else 32):
                    draw.line((x, y, x + 20, y), fill=special, width=width + 1)
                    if dotted:
                        draw.line((x + 30, y, x + 33, y), fill=special, width=width + 1)
                names.append((y, f"{prefix}{name}  {latitude:g}°{'N' if sign > 0 else 'S'}"))

        draw.line((0, y0, w - 1, y0), fill=axis, width=width + 1)
        draw.line((x0, 0, x0, h - 1), fill=axis, width=width + 1)
        # 海陆强度只影响网线，边框读数与文字始终完整。
        strength = 0 if params["ocean_only"] else int(params["land_opacity"])
        if strength < 100:
            alpha = np.array(image.getchannel("A"))
            mask = ctx.land_mask & (alpha > 0)
            alpha[mask] = np.rint(alpha[mask] * (strength / 100)).astype(np.uint8)
            image.putalpha(Image.fromarray(alpha))

        font = load_cjk_font("sans", int(params["font_size"]))
        ink, halo = parse_hex_color(params["ink"]), parse_hex_color(params["halo"])
        if params["show_frame"]:
            _draw_frame(draw, image.size, meridians, True, major, font, ink, halo)
            _draw_frame(draw, image.size, parallels, False, major, font, ink, halo)
        if params["show_names"]:
            style = dict(font=font, fill=ink, stroke_width=2, stroke_fill=halo)
            for y, name in names:
                draw.text((w - 5 * font.size, y - 10), name, anchor="rb", **style)
            right = x0 < w / 2
            draw.text((x0 + (12 if right else -12), 55 + font.size), "本初子午线",
                      anchor="lt" if right else "rt", **style)
        return np.asarray(image)
