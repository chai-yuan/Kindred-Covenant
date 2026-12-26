"""城市与重要地标图层：支持首都、重要城市与普通城镇三级符号，读取 data/cities.json。"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

from engine.canvas import parse_hex_color
from engine.context import WorldContext
from engine.fonts import load_cjk_font
from engine.step import BaseStep, ParamSpec, register_step

CITY_TIERS: Tuple[Tuple[str, str], ...] = (
    ("capital", "首都 / 阵营中枢"),
    ("major", "重要城市 / 枢纽"),
    ("town", "普通城镇 / 据点"),
)

LABEL_ANCHORS: Tuple[Tuple[str, str], ...] = (
    ("lm", "点位右侧"),
    ("rm", "点位左侧"),
    ("mb", "点位上方"),
    ("mt", "点位下方"),
)


def _star_points(cx: float, cy: float, r_outer: float, r_inner: float) -> List[Tuple[float, float]]:
    pts: List[Tuple[float, float]] = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        r = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def default_offset_for_anchor(anchor: str, tier: str) -> Tuple[int, int]:
    dist = 18 if tier == "capital" else (14 if tier == "major" else 11)
    return {
        "lm": (dist, 0),
        "rm": (-dist, 0),
        "mb": (0, -dist),
        "mt": (0, dist),
    }.get(anchor, (dist, 0))


@register_step
class CitiesStep(BaseStep):
    step_type = "cities"
    display_name = "城市与地标"
    description = "绘制 data/cities.json 中的首都、重要城市与城镇符号及地名；可在右侧「城市与标注」页直接增删与拖动。"
    data_deps = frozenset({"world", "cities"})
    param_specs = (
        ParamSpec("show_capitals", "显示首都 / 中枢", "bool", True),
        ParamSpec("show_major", "显示重要城市 / 枢纽", "bool", True),
        ParamSpec("show_towns", "显示普通城镇", "bool", True),
        ParamSpec(
            "font_style",
            "字体风格",
            "choice",
            "sans",
            choices=(("sans", "黑体无衬线"), ("serif", "宋体衬线")),
        ),
        ParamSpec("capital_font_size", "首都字号", "int", 28, min_val=12, max_val=72, step=1),
        ParamSpec("city_font_size", "重要城市字号", "int", 23, min_val=10, max_val=60, step=1),
        ParamSpec("town_font_size", "普通城镇字号", "int", 19, min_val=10, max_val=48, step=1),
        ParamSpec("capital_color", "首都符号颜色", "color", "#B8332A"),
        ParamSpec("city_color", "城市符号颜色", "color", "#222A36"),
        ParamSpec("ring_fill", "符号底色", "color", "#FAF7EE"),
        ParamSpec("text_color", "地名颜色", "color", "#1E242B"),
        ParamSpec("stroke_color", "文字描边色", "color", "#F8F6F0"),
        ParamSpec("stroke_width", "文字描边粗细(px)", "int", 3, min_val=0, max_val=8, step=1),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        img = Image.new("RGBA", (ctx.width, ctx.height), (0, 0, 0, 0))
        if not ctx.cities:
            return np.asarray(img, dtype=np.uint8)

        draw = ImageDraw.Draw(img, "RGBA")
        style = str(params["font_style"])
        cap_font = load_cjk_font(style, int(params["capital_font_size"]))
        maj_font = load_cjk_font(style, int(params["city_font_size"]))
        twn_font = load_cjk_font(style, int(params["town_font_size"]))

        cap_col = parse_hex_color(params["capital_color"])
        city_col = parse_hex_color(params["city_color"])
        ring_fill = parse_hex_color(params["ring_fill"])
        text_col = parse_hex_color(params["text_color"])
        stroke_col = parse_hex_color(params["stroke_color"])
        stroke_w = int(params["stroke_width"])

        for city in ctx.cities:
            if not city.get("enabled", True):
                continue
            tier = str(city.get("tier", "major"))
            if tier == "capital" and not params["show_capitals"]:
                continue
            if tier == "major" and not params["show_major"]:
                continue
            if tier == "town" and not params["show_towns"]:
                continue
            pos = city.get("pos")
            if not pos or len(pos) < 2:
                continue
            x, y = int(round(pos[0])), int(round(pos[1]))

            if tier == "capital":
                draw.ellipse((x - 13, y - 13, x + 13, y + 13), fill=ring_fill, outline=cap_col, width=3)
                draw.polygon(_star_points(x, y, 8.5, 3.8), fill=cap_col)
                font = cap_font
                sw = stroke_w
            elif tier == "major":
                draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill=ring_fill, outline=city_col, width=2)
                draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=city_col)
                font = maj_font
                sw = stroke_w
            else:
                draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=ring_fill, outline=city_col, width=2)
                draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=city_col)
                font = twn_font
                sw = max(1, stroke_w - 1) if stroke_w > 0 else 0

            name = str(city.get("name", "")).strip()
            if name and city.get("show_label", True):
                anchor = str(city.get("label_anchor", "lm"))
                off = city.get("label_offset")
                if off and len(off) >= 2:
                    dx, dy = int(off[0]), int(off[1])
                else:
                    dx, dy = default_offset_for_anchor(anchor, tier)
                draw.text(
                    (x + dx, y + dy),
                    name,
                    font=font,
                    fill=text_col,
                    anchor=anchor,
                    stroke_width=sw,
                    stroke_fill=stroke_col,
                )

        return np.asarray(img, dtype=np.uint8)
