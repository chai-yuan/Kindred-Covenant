"""阵营外轮廓、矢量徽记与索引，成员名单从有效领土推导。"""

from collections import defaultdict

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from core.canvas import parse_hex_color
from core.context import WorldContext
from core.factions import MEMBERSHIPS
from core.step import BaseStep, ParamSpec, register_step
from ._morph import erode_mask
from .labels import _load_cjk_font


DASH_PERIODS = {"observer": 35, "ally": 17}


def _border_color(faction, params):
    color = faction.get("border_color", faction.get("color", params["ink"]))
    if params["light_borders"]:
        color = faction.get("light_border_color", color)
    return parse_hex_color(color)


def _render_svg(path, width):
    """在内存中用 QtSvg 栅格化透明徽记，不需要创建窗口或 QApplication。"""
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(str(path))
    box = renderer.viewBoxF()
    if not renderer.isValid() or box.isEmpty():
        raise ValueError(f"无法读取阵营徽记：{path}")
    height = max(1, round(width * box.height() / box.width()))
    surface = QImage(width * 2, height * 2, QImage.Format.Format_RGBA8888)
    surface.fill(0)
    painter = QPainter(surface)
    try:
        renderer.render(painter)
    finally:
        painter.end()
    icon = Image.frombytes("RGBA", (surface.width(), surface.height()), bytes(surface.constBits()))
    return icon.resize((width, height), Image.Resampling.LANCZOS)


def _emblems(image, ctx, groups, params):
    flags = {}
    for fid, faction in ctx.factions.items():
        spec = faction.get("emblem")
        if not spec or fid not in groups:
            continue
        on_map = params["show_emblems"] and "center" in spec
        in_key = params["show_legend"] and params["show_flags"] and "flag_field" in spec
        if not (on_map or in_key):
            continue
        width = max(1, round(spec.get("width", 320) * params["emblem_scale"]))
        icon = _render_svg(ctx.tool_root / spec["path"], max(120, width) if on_map else 120)
        if in_key:
            flag = Image.new("RGBA", (120, 80), spec["flag_field"])
            mark = icon.copy()
            mark.thumbnail((60, 50), Image.Resampling.LANCZOS)
            flag.alpha_composite(mark, ((120 - mark.width) // 2, (80 - mark.height) // 2))
            flags[fid] = flag
        if on_map:
            if icon.width != width:
                icon = icon.resize((width, max(1, round(icon.height * width / icon.width))), Image.Resampling.LANCZOS)
            x, y = spec["center"]
            pos = (round(x - icon.width / 2), round(y - icon.height / 2))
            if spec.get("outline"):
                halo = Image.new("RGBA", icon.size, spec["outline"])
                halo.putalpha(icon.getchannel("A").filter(ImageFilter.MaxFilter(5)))
                image.alpha_composite(halo, pos)
            image.alpha_composite(icon, pos)
    return flags


def _legend(image, ctx, groups, params, flags):
    """名单兼作线型图例；按实际内容量确定版面大小。"""
    title = _load_cjk_font("sans", 57)
    heading = _load_cjk_font("sans", 47)
    body = _load_cjk_font("sans", 39)
    ink = parse_hex_color(params["ink"])
    rows = []
    for fid in [*ctx.factions, None]:
        if fid not in groups:
            continue
        faction = ctx.factions.get(fid, {})
        color = _border_color(faction, params)
        rows.append((None, faction.get("name", "未结盟国家"), color, flags.get(fid)))
        for role in [*MEMBERSHIPS, None]:
            if role in groups[fid]:
                rows.append((role or "independent", "、".join(groups[fid][role]), color, None))

    if not rows:
        return
    caption = "  ·  ".join(filter(None, [ctx.config.get("map_date"), "阵营与政权"]))
    w = int(max([title.getlength(caption) + 100] + [
        body.getlength(name) + 485 if role else heading.getlength(name) + (250 if flag else 140)
        for role, name, _, flag in rows
    ]))
    h = 177 + sum(78 if role else 113 for role, _, _, _ in rows)
    x, y = params["legend_x"], params["legend_y"]
    draw = ImageDraw.Draw(image)
    draw.rectangle((x, y, x + w, y + h), fill=parse_hex_color(params["paper"]), outline=ink, width=3)
    draw.text((x + 50, y + 71), caption, font=title, fill=ink, anchor="lm")
    y += 138
    for role, text, color, flag in rows:
        if not role:
            draw.line((x + 50, y, x + w - 50, y), fill=(*ink[:3], 100), width=2)
            if flag:
                image.alpha_composite(flag, (x + 50, y + 21))
                draw.rectangle((x + 49, y + 20, x + 170, y + 101), outline=color, width=2)
            else:
                draw.rectangle((x + 50, y + 39, x + 65, y + 85), fill=color)
            draw.text((x + (196 if flag else 93), y + 61), text, font=heading, fill=ink, anchor="lm")
            y += 113
        else:
            if role != "independent":
                period = DASH_PERIODS.get(role, 120)
                for dx in range(0, 108, period):
                    end = min(108, dx + (period * 2 // 3 if period < 120 else period))
                    draw.line((x + 50 + dx, y + 27, x + 50 + end, y + 27), fill=color, width=9)
            draw.text((x + 188, y + 27), MEMBERSHIPS.get(role, "独立国家"), font=body, fill=ink, anchor="lm")
            draw.text((x + 432, y + 27), text, font=body, fill=ink, anchor="lm")
            y += 78


@register_step
class FactionOverlayStep(BaseStep):
    step_type = "faction_overlay"
    display_name = "阵营边界与名录"
    description = "实线表示阵营主体，长虚线表示观察成员，短虚线表示外部盟友。可与国家色或阵营色叠加。"
    depends_on_json = True
    param_specs = (
        ParamSpec("show_emblems", "海上阵营徽记", "bool", True),
        ParamSpec("emblem_scale", "徽记缩放倍率", "float", 1.0, min_val=0.25, max_val=2, step=0.05),
        ParamSpec("show_flags", "名录中的旗帜", "bool", True),
        ParamSpec("thickness", "外缘宽度 (px)", "int", 7, min_val=0, max_val=20),
        ParamSpec("light_borders", "使用浅色外缘", "bool", False),
        ParamSpec("show_names", "显示阵营名", "bool", True),
        ParamSpec("font_size", "阵营字号", "int", 65, min_val=20, max_val=160),
        ParamSpec("show_legend", "显示阵营名录", "bool", True),
        ParamSpec("legend_x", "名录 X", "int", 345, min_val=0),
        ParamSpec("legend_y", "名录 Y", "int", 835, min_val=0),
        ParamSpec("paper", "名录底色", "color", "#F6F4EB"),
        ParamSpec("ink", "名录文字", "color", "#24394B"),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: dict) -> np.ndarray:
        nation_map, ids = ctx.get_effective_nation_map()
        groups = defaultdict(lambda: defaultdict(list))
        blocks = defaultdict(list)
        for index, nid in enumerate(ids[1:], 1):
            nation = ctx.nations[nid]
            if not ctx.nation_center(nid):
                continue
            fid, role = nation.get("faction"), nation.get("membership")
            if nation.get("name"):
                groups[fid][role].append(nation.get("short_name") or nation["name"])
            if fid:
                # 核心、加盟、正式、直辖共用实线，不在内部国界重复描边。
                blocks[fid, role if role in DASH_PERIODS else "full"].append(index)

        layer = np.zeros((ctx.height, ctx.width, 4), dtype=np.uint8)
        thickness = params["thickness"]
        if thickness:
            for (fid, group), indices in blocks.items():
                lut = np.zeros(len(ids), dtype=bool)
                lut[indices] = True
                mask = lut[nation_map] & ctx.land_mask
                # 国界和海岸线留在最外侧，色带向内延伸，避免覆盖邻国。
                inner = erode_mask(mask, 1)
                edge = inner & ~erode_mask(inner, thickness)
                ys, xs = np.nonzero(edge)
                if group != "full":
                    period = DASH_PERIODS[group]
                    keep = (xs + 2 * ys) % period < period * 2 / 3
                    xs, ys = xs[keep], ys[keep]
                layer[ys, xs] = _border_color(ctx.factions[fid], params)

        image = Image.fromarray(layer)
        flags = _emblems(image, ctx, groups, params)
        if params["show_names"]:
            draw = ImageDraw.Draw(image)
            font = _load_cjk_font("sans", params["font_size"])
            for fid, faction in ctx.factions.items():
                if fid in groups:
                    for point in faction.get("label_positions", []):
                        draw.text(tuple(point), "\u2009".join(faction["name"]), anchor="mm", font=font,
                                  fill=_border_color(faction, params),
                                  stroke_width=4, stroke_fill=parse_hex_color(params["paper"]))
        if params["show_legend"]:
            _legend(image, ctx, groups, params, flags)
        return np.asarray(image)
