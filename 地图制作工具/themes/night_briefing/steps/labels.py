"""暗夜战略态势图：跨洲弧形大字与暗夜地名/首都城市标算子。"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from engine.canvas import create_transparent_canvas, parse_hex_color
from engine.context import WorldContext
from engine.fonts import get_styled_font
from engine.step import BaseStep, ParamSpec, register_step

from .common import DEFAULT_BRIEFING_JSON, load_briefing_json


def _cubic_bezier(p0, p1, p2, p3, t: float) -> Tuple[float, float]:
    u = 1.0 - t
    x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
    y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
    return (x, y)


def _sample_curve_arclen(pts: Sequence[Sequence[float]], n_samples: int = 400) -> Tuple[np.ndarray, np.ndarray]:
    if len(pts) == 4:
        ts = np.linspace(0.0, 1.0, n_samples)
        xy = np.array([_cubic_bezier(pts[0], pts[1], pts[2], pts[3], float(t)) for t in ts], dtype=np.float64)
    else:
        xy = np.array(pts, dtype=np.float64)
    diffs = np.diff(xy, axis=0)
    seg_lens = np.hypot(diffs[:, 0], diffs[:, 1])
    cum = np.concatenate([[0.0], np.cumsum(seg_lens)])
    return xy, cum


@register_step
class CurvedBannerStep(BaseStep):
    step_type = "curved_banner"
    display_name = "跨洲弧形发光大字"
    description = "沿贝塞尔曲线逐字旋转排版超大发光衬线字体（如横跨东西大陆的「现代国家联盟」）。"
    data_deps = frozenset({"briefing"})
    param_specs = (
        ParamSpec("briefing_json", "态势配置文件", "str", DEFAULT_BRIEFING_JSON),
        ParamSpec("scale", "字号倍率", "float", 1.0, min_val=0.5, max_val=1.8, step=0.05),
        ParamSpec("glow_radius", "外发光半径(px)", "int", 14, min_val=0, max_val=32, step=2),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        briefing = load_briefing_json(ctx, str(params["briefing_json"]))
        banners = briefing.get("curved_banners", [])
        if not banners:
            return create_transparent_canvas(ctx.width, ctx.height)

        img = Image.new("RGBA", (ctx.width, ctx.height), (0, 0, 0, 0))
        scale = float(params["scale"])
        glow_r = int(params["glow_radius"])

        for b in banners:
            text = str(b.get("text", "")).strip()
            pts = b.get("points", [])
            if not text or len(pts) < 2:
                continue
            font_size = max(24, int(round(float(b.get("font_size", 140)) * scale)))
            font = get_styled_font("serif_black", font_size)
            fill_rgba = parse_hex_color(b.get("color", "#EDF6FF"))
            glow_rgba = parse_hex_color(b.get("glow_color", "#5CC2FF"))
            stroke_rgba = parse_hex_color(b.get("stroke_color", "#06101E"))
            opacity = float(b.get("opacity", 0.94))

            xy, cum = _sample_curve_arclen(pts)
            total_len = float(cum[-1])
            n_chars = len(text)
            if n_chars == 1:
                char_s = [total_len * 0.5]
            else:
                margin = total_len * 0.04
                char_s = np.linspace(margin, total_len - margin, n_chars)

            for ch, s in zip(text, char_s):
                idx = int(np.clip(np.searchsorted(cum, s), 1, len(xy) - 1))
                s0, s1 = cum[idx - 1], cum[idx]
                frac = 0.0 if s1 <= s0 else (s - s0) / (s1 - s0)
                cx = xy[idx - 1, 0] + (xy[idx, 0] - xy[idx - 1, 0]) * frac
                cy = xy[idx - 1, 1] + (xy[idx, 1] - xy[idx - 1, 1]) * frac

                i_prev = max(0, idx - 6)
                i_next = min(len(xy) - 1, idx + 6)
                dx = xy[i_next, 0] - xy[i_prev, 0]
                dy = xy[i_next, 1] - xy[i_prev, 1]
                angle_deg = -math.degrees(math.atan2(dy, dx))

                pad = font_size + glow_r * 2 + 24
                patch_size = pad * 2
                patch = Image.new("RGBA", (patch_size, patch_size), (0, 0, 0, 0))

                if glow_r > 0:
                    g_patch = Image.new("RGBA", (patch_size, patch_size), (0, 0, 0, 0))
                    gd = ImageDraw.Draw(g_patch)
                    gd.text(
                        (pad, pad),
                        ch,
                        font=font,
                        fill=(glow_rgba[0], glow_rgba[1], glow_rgba[2], 210),
                        anchor="mm",
                        stroke_width=6,
                        stroke_fill=(glow_rgba[0], glow_rgba[1], glow_rgba[2], 180),
                    )
                    g_patch = g_patch.filter(ImageFilter.GaussianBlur(radius=glow_r))
                    patch.alpha_composite(g_patch)

                s_patch = Image.new("RGBA", (patch_size, patch_size), (0, 0, 0, 0))
                sd = ImageDraw.Draw(s_patch)
                sd.text(
                    (pad + 5, pad + 6),
                    ch,
                    font=font,
                    fill=(4, 9, 16, 235),
                    anchor="mm",
                    stroke_width=6,
                    stroke_fill=(4, 9, 16, 220),
                )
                s_patch = s_patch.filter(ImageFilter.GaussianBlur(radius=5))
                patch.alpha_composite(s_patch)

                pd = ImageDraw.Draw(patch)
                pd.text(
                    (pad, pad),
                    ch,
                    font=font,
                    fill=(fill_rgba[0], fill_rgba[1], fill_rgba[2], int(255 * opacity)),
                    anchor="mm",
                    stroke_width=4,
                    stroke_fill=(stroke_rgba[0], stroke_rgba[1], stroke_rgba[2], 235),
                )

                rotated = patch.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)
                px = int(round(cx - rotated.width / 2))
                py = int(round(cy - rotated.height / 2))
                img.alpha_composite(rotated, (px, py))

        return np.asarray(img, dtype=np.uint8)


def _star_polygon(cx: float, cy: float, r_outer: float, r_inner: float) -> List[Tuple[float, float]]:
    """生成正五角星顶点，用于醒目标注首都与阵营中枢。"""
    pts: List[Tuple[float, float]] = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        r = r_outer if i % 2 == 0 else r_inner
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


@register_step
class NightLabelsStep(BaseStep):
    step_type = "night_labels"
    display_name = "暗夜地名与首都城市标"
    description = "使用高质感粗衬线宋体绘制国家名（联盟成员自动缩小以衬托跨洲大字），并以五角星环/双环标出首都与重点城市。"
    data_deps = frozenset({"world", "cities", "labels", "briefing"})
    label_pos_field = "night_label_pos"

    # 默认避让跨洲大字的联盟成员标签偏移（唯一定义源，渲染与 UI 编辑器共用）
    UMS_LABEL_OFFSET: Dict[str, Tuple[int, int]] = {
        "#001943": (210, 95),   # 联盟核心国略右下移，完全避开“联”字
        "#266CE5": (-10, 125),  # 海贝涟略下移
        "#2B4063": (0, -75),    # 络泽结略上移
        "#0041B1": (45, 95),    # 季鸢束加盟国略下移
        "#4B90FF": (-55, 110),  # 缀榴宿略左下移，避开“盟”字
    }

    param_specs = (
        ParamSpec("briefing_json", "态势配置文件", "str", DEFAULT_BRIEFING_JSON),
        ParamSpec("nation_font_size", "独立/联合体国名字号", "int", 54, min_val=20, max_val=120),
        ParamSpec("ums_member_scale", "联盟成员国字号倍率", "float", 0.70, min_val=0.4, max_val=1.2, step=0.05),
        ParamSpec("show_cities", "显示重点城市标", "bool", True),
        ParamSpec("city_font_size", "城市名字号", "int", 25, min_val=12, max_val=48),
    )

    @classmethod
    def resolve_nation_label_pos(
        cls,
        ctx: WorldContext,
        nation_id: str,
    ) -> Optional[Tuple[int, int]]:
        ndata = ctx.nations.get(nation_id, {})
        night_pos = ndata.get(cls.label_pos_field)
        if isinstance(night_pos, (list, tuple)) and len(night_pos) == 2:
            return (int(night_pos[0]), int(night_pos[1]))
        pos = ctx.get_nation_centroid(nation_id)
        if not pos:
            return None
        ox, oy = cls.UMS_LABEL_OFFSET.get(nation_id, (0, 0))
        return (int(pos[0] + ox), int(pos[1] + oy))

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        briefing = load_briefing_json(ctx, str(params["briefing_json"]))
        img = Image.new("RGBA", (ctx.width, ctx.height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        base_size = int(params["nation_font_size"])
        ums_scale = float(params["ums_member_scale"])

        if params["show_cities"]:
            base_cf = int(params["city_font_size"])
            cap_font = get_styled_font("serif", base_cf + 7)
            maj_font = get_styled_font("serif_med", base_cf)
            twn_font = get_styled_font("serif_reg", max(14, base_cf - 4))
            city_list = ctx.cities if getattr(ctx, "cities", None) else briefing.get("major_cities", [])
            for mc in city_list:
                if not mc.get("enabled", True):
                    continue
                pos = mc.get("pos")
                if not pos or len(pos) < 2:
                    continue
                name = str(mc.get("name", "")).strip()
                show_lbl = bool(mc.get("show_label", True)) and bool(name)
                x, y = int(round(pos[0])), int(round(pos[1]))
                tier = str(mc.get("tier", "major"))
                off = mc.get("label_offset")
                anchor = str(mc.get("label_anchor", "lm"))

                if tier == "capital":
                    draw.ellipse((x - 19, y - 19, x + 19, y + 19), fill=(255, 198, 92, 62))
                    draw.ellipse((x - 14, y - 14, x + 14, y + 14), fill=(8, 12, 18, 225), outline=(255, 226, 146, 245), width=2)
                    draw.polygon(_star_polygon(x, y, 10.5, 4.5), fill=(255, 232, 152, 255))
                    if show_lbl:
                        lx = x + (int(off[0]) if off else 20)
                        ly = y + (int(off[1]) if off else 0)
                        draw.text(
                            (lx, ly),
                            name,
                            font=cap_font,
                            fill=(255, 242, 204, 252),
                            anchor=anchor,
                            stroke_width=4,
                            stroke_fill=(5, 9, 15, 240),
                        )
                elif tier == "major":
                    draw.ellipse((x - 12, y - 12, x + 12, y + 12), fill=(235, 220, 175, 46))
                    draw.ellipse((x - 8, y - 8, x + 8, y + 8), fill=(8, 12, 18, 225), outline=(232, 234, 224, 240), width=2)
                    draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(255, 238, 192, 250))
                    if show_lbl:
                        lx = x + (int(off[0]) if off else 14)
                        ly = y + (int(off[1]) if off else 0)
                        draw.text(
                            (lx, ly),
                            name,
                            font=maj_font,
                            fill=(232, 236, 230, 235),
                            anchor=anchor,
                            stroke_width=3,
                            stroke_fill=(5, 9, 15, 235),
                        )
                else:
                    draw.ellipse((x - 8, y - 8, x + 8, y + 8), fill=(210, 224, 235, 36))
                    draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=(8, 12, 18, 220), outline=(206, 220, 230, 225), width=2)
                    if show_lbl:
                        lx = x + (int(off[0]) if off else 11)
                        ly = y + (int(off[1]) if off else 0)
                        draw.text(
                            (lx, ly),
                            name,
                            font=twn_font,
                            fill=(210, 222, 228, 220),
                            anchor=anchor,
                            stroke_width=3,
                            stroke_fill=(5, 9, 15, 230),
                        )

        nation_pixels: Dict[str, int] = {}
        for pkey, st in ctx.province_stats.items():
            nid = ctx.provinces.get(pkey, {}).get("nation_id", st.raw_nation_hex)
            if nid and nid != "#000000":
                nation_pixels[nid] = nation_pixels.get(nid, 0) + st.pixel_count

        for nid, ndata in ctx.nations.items():
            if not ndata.get("show_label", True):
                continue
            if nation_pixels.get(nid, 0) < 1500:
                continue
            is_ums_body = ndata.get("faction") == "ums" and ndata.get("membership") != "ally"
            name = (ndata.get("short_name") if is_ums_body else ndata.get("name")) or ndata.get("name", "")
            if not name:
                continue
            resolved_pos = self.resolve_nation_label_pos(ctx, nid)
            if not resolved_pos:
                continue
            tx, ty = resolved_pos

            scale = float(ndata.get("label_scale", 1.0)) * (ums_scale if is_ums_body else 1.0)
            fsize = max(20, int(round(base_size * scale)))
            font = get_styled_font("serif", fsize)

            if ndata.get("leader"):
                center = ctx.nation_center(nid)
                if center and center != (tx, ty):
                    draw.line([(tx, ty), center], fill=(5, 10, 18, 220), width=5)
                    draw.line([(tx, ty), center], fill=(175, 220, 245, 210), width=2)
                    cx, cy = center
                    draw.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=(220, 245, 255, 240), outline=(5, 10, 18, 230), width=2)

            text_fill = (198, 224, 248, 225) if is_ums_body else (244, 247, 252, 248)
            spaced = "\u2009".join(name) if len(name) <= 5 else name
            draw.text(
                (tx, ty),
                spaced,
                font=font,
                fill=text_fill,
                anchor="mm",
                stroke_width=4,
                stroke_fill=(5, 10, 18, 235),
            )

        for cl in getattr(ctx, "custom_labels", []):
            if not cl.get("enabled", True):
                continue
            text = str(cl.get("text") or "").strip()
            pos = cl.get("pos")
            if not text or not pos or len(pos) < 2:
                continue
            c_size = max(12, int(cl.get("font_size", 34)))
            c_font = get_styled_font("serif_med", c_size)
            c_fill = parse_hex_color(cl["color"]) if cl.get("color") else (220, 234, 244, 235)
            draw.text(
                (int(round(pos[0])), int(round(pos[1]))),
                text,
                font=c_font,
                fill=c_fill,
                anchor="mm",
                stroke_width=4,
                stroke_fill=(5, 10, 18, 235),
            )

        return np.asarray(img, dtype=np.uint8)
