"""国家与省份文字标注图层：自动读取系统 CJK 字体，支持 JSON 手动锚点覆盖。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core.canvas import create_transparent_canvas, parse_hex_color
from core.context import WorldContext
from core.step import BaseStep, ParamSpec, register_step

_SANS_FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "C:/Windows/Fonts/msyhbd.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)

_SERIF_FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-SemiBold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/simsun.ttc",
)


def _load_cjk_font(style: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _SERIF_FONT_CANDIDATES if style == "serif" else _SANS_FONT_CANDIDATES
    for candidate in candidates:
        p = Path(candidate)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


@register_step
class LabelsStep(BaseStep):
    step_type = "labels"
    display_name = "地名标注"
    description = "在国家/省份质心或 JSON 指定的 label_pos 位置绘制中文字体标注。"
    depends_on_json = True
    param_specs = (
        ParamSpec("show_nations", "显示国家名", "bool", True),
        ParamSpec("short_names", "优先使用国家简称", "bool", False),
        ParamSpec("show_provinces", "显示省份名", "bool", False),
        ParamSpec(
            "font_style",
            "字体风格",
            "choice",
            "sans",
            choices=(("sans", "黑体无衬线 (Noto Sans)"), ("serif", "宋体衬线 (Noto Serif)")),
        ),
        ParamSpec("nation_font_size", "国名字号", "int", 56, min_val=14, max_val=160, step=2),
        ParamSpec("province_font_size", "省名字号", "int", 22, min_val=10, max_val=80, step=2),
        ParamSpec("text_color", "文字颜色", "color", "#1D1F24"),
        ParamSpec("stroke_color", "描边颜色", "color", "#F8F6F0"),
        ParamSpec("stroke_width", "描边粗细(px)", "int", 4, min_val=0, max_val=12, step=1),
        ParamSpec("min_nation_pixels", "国家最小显示像素", "int", 1500, min_val=0, max_val=50000, step=500),
        ParamSpec("min_province_pixels", "省份最小显示像素", "int", 8000, min_val=0, max_val=50000, step=500),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        img = Image.new("RGBA", (ctx.width, ctx.height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        text_rgba = parse_hex_color(params["text_color"])
        stroke_rgba = parse_hex_color(params["stroke_color"])
        stroke_w = int(params["stroke_width"])
        font_style = str(params["font_style"])

        # 统计每个有效国家的像素总面积，用于过滤噪点
        nation_pixels: Dict[str, int] = {}
        for pkey, st in ctx.province_stats.items():
            nid = ctx.provinces.get(pkey, {}).get("nation_id", st.raw_nation_hex)
            if nid and nid != "#000000":
                nation_pixels[nid] = nation_pixels.get(nid, 0) + st.pixel_count

        if params["show_provinces"]:
            p_font = _load_cjk_font(font_style, int(params["province_font_size"]))
            min_p = int(params["min_province_pixels"])
            for pkey, st in ctx.province_stats.items():
                if st.pixel_count < min_p:
                    continue
                pdata = ctx.provinces.get(pkey, {})
                name = str(pdata.get("name") or "").strip()
                if not name:
                    continue
                pos = ctx.get_province_label_pos(pkey)
                if not pos:
                    continue
                draw.text(
                    pos,
                    name,
                    font=p_font,
                    fill=text_rgba,
                    anchor="mm",
                    stroke_width=max(1, stroke_w // 2) if stroke_w > 0 else 0,
                    stroke_fill=stroke_rgba,
                )

        if params["show_nations"]:
            fonts = {}
            min_n = int(params["min_nation_pixels"])
            for nid, ndata in ctx.nations.items():
                if not nation_pixels.get(nid) or nation_pixels[nid] < min_n:
                    continue
                name = str(ndata.get("name") or "").strip()
                if params["short_names"] and name:
                    name = ndata.get("short_name") or name
                if not name:
                    continue
                pos = ctx.get_nation_centroid(nid)
                if not pos:
                    continue
                size = max(1, round(params["nation_font_size"] * ndata.get("label_scale", 1)))
                if size not in fonts:
                    fonts[size] = _load_cjk_font(font_style, size)
                if ndata.get("leader"):
                    center = ctx.nation_center(nid)
                    if center and center != pos:
                        draw.line([pos, center], fill=stroke_rgba, width=5)
                        draw.line([pos, center], fill=text_rgba, width=2)
                        x, y = center
                        draw.ellipse((x-5, y-5, x+5, y+5), fill=text_rgba, outline=stroke_rgba, width=2)
                draw.text(
                    pos,
                    name,
                    font=fonts[size],
                    fill=text_rgba,
                    anchor="mm",
                    stroke_width=stroke_w,
                    stroke_fill=stroke_rgba,
                )

        return np.asarray(img, dtype=np.uint8)
