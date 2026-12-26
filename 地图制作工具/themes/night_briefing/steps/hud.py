"""暗夜战略态势图：海域阵营情报 HUD 面板算子（徽记、立绘框、半圆议会、工时锚定表与经济折线图）。"""

from __future__ import annotations

import csv
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from engine.canvas import parse_hex_color
from engine.context import WorldContext
from engine.fonts import get_styled_font
from engine.step import BaseStep, ParamSpec, register_step

from .common import DEFAULT_BRIEFING_JSON, load_briefing_json, render_svg_icon
from .sidebar import draw_history_sidebar


def _draw_corner_brackets(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    color: Tuple[int, int, int, int],
    arm: int = 26,
    width: int = 4,
) -> None:
    x1, y1, x2, y2 = box
    draw.line([(x1, y1 + arm), (x1, y1), (x1 + arm, y1)], fill=color, width=width)
    draw.line([(x2 - arm, y1), (x2, y1), (x2, y1 + arm)], fill=color, width=width)
    draw.line([(x1, y2 - arm), (x1, y2), (x1 + arm, y2)], fill=color, width=width)
    draw.line([(x2 - arm, y2), (x2, y2), (x2, y2 - arm)], fill=color, width=width)


def _draw_portrait_slot(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    ctx: WorldContext,
    x: int,
    y: int,
    w: int,
    h: int,
    leader: Dict[str, Any],
    accent: Tuple[int, int, int, int],
) -> None:
    """加载真实立绘并等比裁切贴图；若尚无图片，则绘制占位框。"""
    rel_path = leader.get("portrait_path", "")
    loaded: Optional[Image.Image] = None
    if rel_path:
        p = ctx.resolve_path(rel_path)
        if p.exists():
            try:
                src = Image.open(p).convert("RGBA")
                src_ratio = src.width / max(1, src.height)
                dst_ratio = w / max(1, h)
                if src_ratio > dst_ratio:
                    new_w = int(round(src.height * dst_ratio))
                    left = (src.width - new_w) // 2
                    src = src.crop((left, 0, left + new_w, src.height))
                else:
                    new_h = int(round(src.width / dst_ratio))
                    top = int(round((src.height - new_h) * 0.25))
                    top = max(0, min(src.height - new_h, top))
                    src = src.crop((0, top, src.width, top + new_h))
                loaded = src.resize((w, h), Image.Resampling.LANCZOS)
            except OSError:
                loaded = None

    if loaded is not None:
        img.alpha_composite(loaded, (x, y))
    else:
        tint = parse_hex_color(leader.get("placeholder_tint", "#4CA8FF"))
        slot = Image.new("RGBA", (w, h), (13, 21, 33, 245))
        sd = ImageDraw.Draw(slot)
        for gx in range(20, w, 24):
            sd.line([(gx, 0), (gx, h)], fill=(tint[0], tint[1], tint[2], 24), width=1)
        for gy in range(20, h, 24):
            sd.line([(0, gy), (w, gy)], fill=(tint[0], tint[1], tint[2], 24), width=1)
        for ry in range(0, h // 2, 4):
            alpha = int(42 * (1.0 - ry / (h / 2)))
            sd.rectangle((0, ry, w, ry + 4), fill=(tint[0], tint[1], tint[2], alpha))

        cx = w // 2
        head_y = int(h * 0.30)
        head_r = int(w * 0.165)
        sil_fill = (tint[0] // 3 + 18, tint[1] // 3 + 26, tint[2] // 3 + 38, 215)
        sil_edge = (tint[0], tint[1], tint[2], 145)
        shoulder = [
            (cx - int(w * 0.34), h),
            (cx - int(w * 0.28), int(h * 0.62)),
            (cx - int(w * 0.09), int(h * 0.50)),
            (cx + int(w * 0.09), int(h * 0.50)),
            (cx + int(w * 0.28), int(h * 0.62)),
            (cx + int(w * 0.34), h),
        ]
        sd.polygon(shoulder, fill=sil_fill, outline=sil_edge)
        sd.ellipse(
            (cx - head_r, head_y - head_r, cx + head_r, head_y + int(head_r * 1.1)),
            fill=sil_fill,
            outline=sil_edge,
            width=2,
        )
        hint = str(leader.get("placeholder_hint", ""))
        if "记事板" in hint:
            bx1, by1 = cx + int(w * 0.06), int(h * 0.58)
            bx2, by2 = cx + int(w * 0.33), int(h * 0.84)
            sd.rounded_rectangle(
                (bx1, by1, bx2, by2),
                radius=5,
                fill=(24, 42, 46, 235),
                outline=(accent[0], accent[1], accent[2], 200),
                width=2,
            )
            sd.rectangle((bx1 + 18, by1 - 6, bx2 - 18, by1 + 6), fill=(accent[0], accent[1], accent[2], 210))
            for ly in range(by1 + 18, by2 - 10, 12):
                sd.line([(bx1 + 10, ly), (bx2 - 12, ly)], fill=(accent[0], accent[1], accent[2], 120), width=2)

        sd.rectangle((0, h - 98, w, h), fill=(7, 12, 20, 215))
        f_tag = get_styled_font("sans_bold", 18)
        f_hint = get_styled_font("sans", 19)
        sd.text((w // 2, 22), "PORTRAIT SLOT · 3:4", font=f_tag, fill=(accent[0], accent[1], accent[2], 190), anchor="mm")
        lines = [ln.strip() for ln in hint.splitlines() if ln.strip()] or ["待补充角色立绘"]
        start_y = h - 76 if len(lines) >= 2 else h - 52
        for idx_l, ln in enumerate(lines[:3]):
            sd.text((w // 2, start_y + idx_l * 26), ln, font=f_hint, fill=(215, 232, 245, 230), anchor="mm")

        img.alpha_composite(slot, (x, y))

    draw.rectangle((x, y, x + w, y + h), outline=(accent[0], accent[1], accent[2], 150), width=2)
    _draw_corner_brackets(draw, (x - 2, y - 2, x + w + 2, y + h + 2), (accent[0], accent[1], accent[2], 245), arm=18, width=3)


def _draw_hemicycle(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    r_inner: int,
    r_outer: int,
    legend_width: int,
    spec: Dict[str, Any],
    accent: Tuple[int, int, int, int],
) -> int:
    """绘制无背景半圆议会点阵图，返回底部 Y 坐标。"""
    groups = spec.get("groups", [])
    total = sum(int(g.get("count", 0)) for g in groups)
    if total <= 0:
        return cy

    n_rows = max(3, int(spec.get("rows", 5)))
    radii = np.linspace(r_inner, r_outer, n_rows)
    raw_counts = radii / radii.sum() * total
    row_counts = np.floor(raw_counts).astype(int)
    rem = total - int(row_counts.sum())
    if rem > 0:
        frac_idx = np.argsort(-(raw_counts - row_counts))
        for k in frac_idx[:rem]:
            row_counts[k] += 1

    seats: List[Tuple[float, float, float]] = []
    for r, cnt in zip(radii, row_counts):
        if cnt <= 0:
            continue
        angles = [math.pi / 2] if cnt == 1 else np.linspace(math.pi - 0.03, 0.03, int(cnt))
        for ang in angles:
            sx = cx + r * math.cos(float(ang))
            sy = cy - r * math.sin(float(ang))
            seats.append((float(ang), sx, sy))
    seats.sort(key=lambda item: (-item[0], -item[2]))

    colors: List[Tuple[int, int, int, int]] = []
    for g in groups:
        c = parse_hex_color(g.get("color", "#4CA8FF"))
        colors.extend([c] * int(g.get("count", 0)))

    dot_r = max(7, min(11, int((r_outer - r_inner) / (n_rows * 2.45))))
    for (_, sx, sy), col in zip(seats, colors):
        draw.ellipse((sx - dot_r - 2, sy - dot_r - 2, sx + dot_r + 2, sy + dot_r + 2), fill=(col[0], col[1], col[2], 62))
        draw.ellipse((sx - dot_r, sy - dot_r, sx + dot_r, sy + dot_r), fill=(col[0], col[1], col[2], 248))

    f_big = get_styled_font("serif_black", 96)
    f_sub = get_styled_font("serif_med", 26)
    draw.text(
        (cx, cy - 72),
        str(spec.get("center_value", total)),
        font=f_big,
        fill=(244, 242, 234, 255),
        anchor="mm",
        stroke_width=4,
        stroke_fill=(5, 9, 15, 225),
    )
    draw.text(
        (cx, cy - 8),
        str(spec.get("center_sub", "")),
        font=f_sub,
        fill=(192, 214, 228, 235),
        anchor="mm",
        stroke_width=3,
        stroke_fill=(5, 9, 15, 215),
    )

    line_y = cy + 26
    draw.line([(cx - r_outer - 28, line_y), (cx + r_outer + 28, line_y)], fill=(accent[0], accent[1], accent[2], 165), width=2)
    f_title = get_styled_font("serif", 38)
    draw.text(
        (cx, line_y + 42),
        str(spec.get("title", "")),
        font=f_title,
        fill=(242, 240, 232, 252),
        anchor="mm",
        stroke_width=4,
        stroke_fill=(5, 9, 15, 230),
    )

    f_leg = get_styled_font("serif_med", 25)
    leg_y = line_y + 92
    max_lbl_w = max((f_leg.getlength(f"{g.get('label', '')}  ·  {g.get('count', '')}") for g in groups), default=220)
    col_w = max(int(max_lbl_w) + 72, min(int(legend_width * 0.48), int(r_outer + 36)))
    left_x = cx - col_w + 16
    for idx_g, g in enumerate(groups):
        col_i = idx_g % 2
        row_i = idx_g // 2
        gx = left_x + col_i * (col_w + 24)
        gy = leg_y + row_i * 44
        c = parse_hex_color(g.get("color", "#4A98D6"))
        draw.ellipse((gx, gy - 9, gx + 18, gy + 9), fill=c, outline=(5, 9, 15, 220), width=2)
        lbl = f"{g.get('label', '')}  ·  {g.get('count', '')}"
        draw.text(
            (gx + 28, gy),
            lbl,
            font=f_leg,
            fill=(226, 230, 224, 245),
            anchor="lm",
            stroke_width=3,
            stroke_fill=(5, 9, 15, 225),
        )

    rows_leg = (len(groups) + 1) // 2
    return leg_y + rows_leg * 44 + 12


def _draw_econ_line_chart(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    w: int,
    h: int,
    spec: Dict[str, Any],
    accent: Tuple[int, int, int, int],
    sec_accent: Tuple[int, int, int, int],
) -> None:
    """绘制冷战荧光示波器风格经济演进折线图。"""
    pts = spec.get("points", [])
    if len(pts) < 2:
        return

    f_title = get_styled_font("serif", 32)
    f_sub = get_styled_font("serif_reg", 20)
    draw.text(
        (x, y + 16),
        str(spec.get("title", "")),
        font=f_title,
        fill=(240, 244, 236, 252),
        anchor="lm",
        stroke_width=3,
        stroke_fill=(5, 10, 14, 230),
    )
    if spec.get("subtitle"):
        draw.text(
            (x + w, y + 18),
            str(spec["subtitle"]),
            font=f_sub,
            fill=(166, 210, 188, 225),
            anchor="rm",
            stroke_width=2,
            stroke_fill=(5, 10, 14, 220),
        )

    px1 = x + 78
    px2 = x + w - 26
    py1 = y + 66
    py2 = y + h - 54
    pw = max(1, px2 - px1)
    ph = max(1, py2 - py1)

    years = [float(p["year"]) for p in pts]
    vals = [float(p["value"]) for p in pts]
    x_min, x_max = min(years), max(years)
    y_max = float(spec.get("y_max", max(vals) * 1.15))

    def to_xy(yr: float, v: float) -> Tuple[float, float]:
        tx = (yr - x_min) / max(1e-6, x_max - x_min)
        ty = v / max(1e-6, y_max)
        return (px1 + tx * pw, py2 - ty * ph)

    f_ax = get_styled_font("serif_med", 20)
    y_ticks = [0, 350, 700, 1050, int(y_max)]
    for tv in y_ticks:
        _, ty = to_xy(x_min, tv)
        iy = int(round(ty))
        draw.line([(px1 - 6, iy), (px1, iy)], fill=(accent[0], accent[1], accent[2], 175), width=2)
        for dx in range(px1, px2, 16):
            draw.line([(dx, iy), (min(px2, dx + 7), iy)], fill=(accent[0], accent[1], accent[2], 54), width=1)
        draw.text(
            (px1 - 14, iy),
            f"{tv:,}",
            font=f_ax,
            fill=(176, 212, 194, 220),
            anchor="rm",
            stroke_width=2,
            stroke_fill=(5, 10, 14, 220),
        )

    draw.line([(px1, py1), (px1, py2)], fill=(accent[0], accent[1], accent[2], 155), width=2)
    draw.line([(px1, py2), (px2, py2)], fill=(accent[0], accent[1], accent[2], 175), width=2)

    coords = [to_xy(yr, v) for yr, v in zip(years, vals)]

    area_layer = Image.new("RGBA", (w + 20, h + 20), (0, 0, 0, 0))
    ad = ImageDraw.Draw(area_layer)
    poly_rel = [(cx - x, cy - y) for cx, cy in coords] + [(coords[-1][0] - x, py2 - y), (coords[0][0] - x, py2 - y)]
    ad.polygon(poly_rel, fill=(accent[0], accent[1], accent[2], 46))
    arr = np.asarray(area_layer, dtype=np.float32)
    ys_idx = np.arange(arr.shape[0], dtype=np.float32)[:, None]
    fade = np.clip(1.0 - (ys_idx - (py1 - y)) / max(1.0, ph) * 0.85, 0.08, 1.0)
    arr[:, :, 3] *= fade
    img.alpha_composite(Image.fromarray(arr.astype(np.uint8)), (x, y))

    glow_layer = Image.new("RGBA", (w + 40, h + 40), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)
    rel_pts = [(cx - x + 20, cy - y + 20) for cx, cy in coords]
    gd.line(rel_pts, fill=(accent[0], accent[1], accent[2], 215), width=9, joint="curve")
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=7))
    img.alpha_composite(glow_layer, (x - 20, y - 20))

    draw.line(coords, fill=(220, 252, 232, 255), width=4, joint="curve")

    f_val = get_styled_font("serif", 22)
    f_tag = get_styled_font("serif_med", 20)
    for i, (p, (cx, cy)) in enumerate(zip(pts, coords)):
        yr = int(p["year"])
        val = int(p["value"])
        tag = str(p.get("tag", ""))
        is_key = bool(tag) or i in (0, len(pts) - 1)

        if is_key:
            for dy in range(int(cy) + 10, py2, 10):
                draw.line([(cx, dy), (cx, min(py2, dy + 4))], fill=(accent[0], accent[1], accent[2], 78), width=1)

        r = 7 if is_key else 5
        draw.ellipse((cx - r - 4, cy - r - 4, cx + r + 4, cy + r + 4), fill=(accent[0], accent[1], accent[2], 88))
        draw.ellipse(
            (cx - r, cy - r, cx + r, cy + r),
            fill=(sec_accent if i == len(pts) - 1 else accent),
            outline=(245, 252, 245, 255),
            width=2,
        )

        if yr == 482:
            val_pos, val_anc = (cx + 14, cy - 24), "lm"
        elif yr == 503:
            val_pos, val_anc = (cx - 10, cy - 28), "rm"
        elif yr == 504:
            val_pos, val_anc = (cx - 8, cy - 34), "rm"
        elif yr == 507:
            val_pos, val_anc = (cx - 2, cy - 28), "rm"
        else:
            val_pos, val_anc = (cx, cy - 26), "mm"

        if is_key:
            draw.text(
                val_pos,
                f"{val:,}",
                font=f_val,
                fill=(255, 238, 185, 255) if i == len(pts) - 1 else (236, 250, 240, 248),
                anchor=val_anc,
                stroke_width=3,
                stroke_fill=(5, 10, 14, 230),
            )

        if yr in (482, 495, 498, 503, 507):
            draw.line([(cx, py2), (cx, py2 + 6)], fill=(accent[0], accent[1], accent[2], 175), width=2)
            draw.text(
                (cx, py2 + 24),
                f"{yr}",
                font=f_ax,
                fill=(196, 226, 210, 235),
                anchor="mm",
                stroke_width=2,
                stroke_fill=(5, 10, 14, 220),
            )

        if yr == 482:
            draw.text((cx + 14, cy + 20), "建联", font=f_tag, fill=(185, 230, 206, 230), anchor="lm", stroke_width=2, stroke_fill=(5, 10, 14, 225))
        elif yr == 498:
            draw.text((cx + 14, cy + 22), "茸栖森跨海接入", font=f_tag, fill=(185, 230, 206, 235), anchor="lm", stroke_width=2, stroke_fill=(5, 10, 14, 225))
        elif yr == 504:
            draw.text((cx + 125, cy + 92), "祈符雨 / 桦洛莎观察接入", font=f_tag, fill=(204, 238, 174, 235), anchor="rm", stroke_width=2, stroke_fill=(5, 10, 14, 225))


def _load_labor_table_data(ctx: WorldContext, spec: Dict[str, Any]) -> Tuple[List[str], List[Dict[str, Any]]]:
    """加载工时核算锚定表（千分之，1000 = 基准 1.00）。"""
    csv_rel = str(spec.get("csv_path", "")).strip()
    if csv_rel:
        csv_path = ctx.resolve_path(csv_rel)
        if csv_path.exists():
            with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
                raw_rows = [r for r in csv.reader(f) if any(cell.strip() for cell in r)]
            if len(raw_rows) >= 2:
                header = [c.strip() for c in raw_rows[0]]
                has_role = len(header) >= 3 and header[1] in ("身份", "状态", "role")
                start_col = 2 if has_role else 1
                categories = header[start_col:]
                rows: List[Dict[str, Any]] = []
                for r in raw_rows[1:]:
                    name = r[0].strip() if len(r) > 0 else ""
                    if not name:
                        continue
                    role = r[1].strip() if has_role and len(r) > 1 else ""
                    vals: List[Optional[float]] = []
                    for ci in range(len(categories)):
                        raw_v = r[start_col + ci].strip() if start_col + ci < len(r) else ""
                        if not raw_v or raw_v in ("-", "—", "–"):
                            vals.append(None)
                        else:
                            try:
                                vals.append(float(raw_v))
                            except ValueError:
                                vals.append(None)
                    rows.append({"name": name, "role": role, "values": vals})
                return categories, rows

    categories = [str(c) for c in spec.get("categories", [])]
    rows = []
    for item in spec.get("rows", []):
        rows.append({
            "name": str(item.get("name", "")),
            "role": str(item.get("role", "")),
            "values": [None if v is None else float(v) for v in item.get("values", [])],
        })
    return categories, rows


def _draw_labor_table(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    ctx: WorldContext,
    x: int,
    y: int,
    w: int,
    spec: Dict[str, Any],
    accent: Tuple[int, int, int, int],
    sec_accent: Tuple[int, int, int, int],
) -> int:
    """绘制意识国家联合体工时核算锚定表（千分之）。"""
    categories, rows = _load_labor_table_data(ctx, spec)
    if not categories or not rows:
        return y

    n_cats = len(categories)
    f_title = get_styled_font("serif", 32)
    f_sub = get_styled_font("serif_reg", 20)
    f_hdr = get_styled_font("serif_med", 22)
    f_name = get_styled_font("serif_med", 23)
    f_role = get_styled_font("serif_reg", 16)
    f_val = get_styled_font("serif_med", 22)
    f_val_hi = get_styled_font("serif", 23)

    draw.text(
        (x, y + 18),
        str(spec.get("title", "工时核算锚定表（千分之）")),
        font=f_title,
        fill=(240, 244, 236, 252),
        anchor="lm",
        stroke_width=3,
        stroke_fill=(5, 10, 14, 230),
    )
    if spec.get("subtitle"):
        draw.text(
            (x + w, y + 20),
            str(spec["subtitle"]),
            font=f_sub,
            fill=(166, 210, 188, 225),
            anchor="rm",
            stroke_width=2,
            stroke_fill=(5, 10, 14, 220),
        )

    table_top = y + 52
    name_col_w = 216
    cat_col_w = (w - name_col_w) / max(1, n_cats)
    hdr_h = 46
    row_h = 46
    table_h = hdr_h + len(rows) * row_h

    bg = Image.new("RGBA", (w, table_h), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(bg, "RGBA")
    bg_draw.rectangle((0, 0, w - 1, table_h - 1), fill=(7, 17, 22, 168), outline=(accent[0], accent[1], accent[2], 125), width=2)
    bg_draw.rectangle((0, 0, w - 1, hdr_h), fill=(accent[0], accent[1], accent[2], 34))

    col_max = [
        max((v for r in rows if ci < len(r["values"]) and (v := r["values"][ci]) is not None), default=1000.0)
        for ci in range(n_cats)
    ]

    for ri, row in enumerate(rows):
        ry0 = hdr_h + ri * row_h
        if ri % 2 == 1:
            bg_draw.rectangle((1, ry0, w - 2, ry0 + row_h), fill=(255, 255, 255, 8))
        for ci in range(n_cats):
            val = row["values"][ci] if ci < len(row["values"]) else None
            if val is None or val <= 0:
                continue
            cx0 = round(name_col_w + ci * cat_col_w)
            cx1 = round(name_col_w + (ci + 1) * cat_col_w)
            is_anchor = val >= 1000.0 - 1e-6 or (col_max[ci] > 0 and val >= col_max[ci] - 1e-6)
            if is_anchor:
                bg_draw.rectangle((cx0 + 2, ry0 + 3, cx1 - 2, ry0 + row_h - 3), fill=(sec_accent[0], sec_accent[1], sec_accent[2], 54))
            elif val >= 800.0:
                bg_draw.rectangle((cx0 + 2, ry0 + 3, cx1 - 2, ry0 + row_h - 3), fill=(accent[0], accent[1], accent[2], 36))
            elif val >= 650.0:
                bg_draw.rectangle((cx0 + 2, ry0 + 3, cx1 - 2, ry0 + row_h - 3), fill=(accent[0], accent[1], accent[2], 16))

    img.alpha_composite(bg, (x, table_top))

    draw.line([(x, table_top + hdr_h), (x + w, table_top + hdr_h)], fill=(accent[0], accent[1], accent[2], 165), width=2)
    draw.text(
        (x + 18, table_top + hdr_h // 2),
        "成员",
        font=f_hdr,
        fill=(210, 238, 222, 245),
        anchor="lm",
        stroke_width=2,
        stroke_fill=(5, 10, 14, 210),
    )
    for ci, cat in enumerate(categories):
        cx = x + name_col_w + (ci + 0.5) * cat_col_w
        draw.line(
            [
                (round(x + name_col_w + ci * cat_col_w), table_top + 6),
                (round(x + name_col_w + ci * cat_col_w), table_top + table_h - 6),
            ],
            fill=(accent[0], accent[1], accent[2], 42),
            width=1,
        )
        draw.text(
            (cx, table_top + hdr_h // 2),
            cat,
            font=f_hdr,
            fill=(214, 240, 226, 248),
            anchor="mm",
            stroke_width=2,
            stroke_fill=(5, 10, 14, 210),
        )

    for ri, row in enumerate(rows):
        ry0 = table_top + hdr_h + ri * row_h
        rcy = ry0 + row_h // 2
        if ri > 0:
            draw.line([(x + 10, ry0), (x + w - 10, ry0)], fill=(accent[0], accent[1], accent[2], 46), width=1)
        draw.text(
            (x + 18, rcy),
            row["name"],
            font=f_name,
            fill=(240, 246, 240, 252),
            anchor="lm",
            stroke_width=2,
            stroke_fill=(5, 10, 14, 215),
        )
        if row.get("role"):
            role_col = (158, 220, 188, 210) if row["role"] == "正式" else (218, 206, 152, 215)
            draw.text((x + name_col_w - 14, rcy), row["role"], font=f_role, fill=role_col, anchor="rm")
        for ci in range(n_cats):
            val = row["values"][ci] if ci < len(row["values"]) else None
            cx = x + name_col_w + (ci + 0.5) * cat_col_w
            if val is None:
                draw.text((cx, rcy), "—", font=f_val, fill=(140, 168, 156, 175), anchor="mm")
                continue
            is_anchor = val >= 1000.0 - 1e-6 or (col_max[ci] > 0 and val >= col_max[ci] - 1e-6)
            txt = f"{int(round(val))}" if abs(val - round(val)) < 1e-6 else f"{val:.1f}"
            draw.text(
                (cx, rcy),
                txt,
                font=f_val_hi if is_anchor else f_val,
                fill=(255, 236, 176, 255) if is_anchor else (218, 236, 224, 238),
                anchor="mm",
                stroke_width=2,
                stroke_fill=(5, 10, 14, 215),
            )

    return table_top + table_h


def _draw_ums_overlay(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    ctx: WorldContext,
    spec: Dict[str, Any],
) -> None:
    """现代国家联盟（UMS）无背景悬浮组：阵营标志 + 标题 + 180 席半圆议会图。"""
    if not spec.get("enabled", True):
        return
    x = int(spec["x"])
    y = int(spec["y"])
    w = int(spec.get("width", 1560))
    accent = parse_hex_color(spec.get("accent_color", "#64B2E8"))
    show_leader = bool(spec.get("show_leader", False))

    head_cx = x + (int(w * 0.34) if show_leader else w // 2)
    svg_rel = spec.get("emblem_svg", "")
    emblem_bottom = y + 320
    if svg_rel:
        icon = render_svg_icon(ctx, svg_rel, int(spec.get("emblem_width", 410)))
        if icon is not None:
            halo = Image.new("RGBA", icon.size, (236, 198, 102, 92))
            halo.putalpha(icon.getchannel("A").filter(ImageFilter.GaussianBlur(radius=12)))
            ex = int(round(head_cx - icon.width / 2))
            ey = y + 8
            img.alpha_composite(halo, (ex, ey))
            img.alpha_composite(icon, (ex, ey))
            emblem_bottom = ey + icon.height

    f_title = get_styled_font("serif_black", 68)
    f_sub = get_styled_font("serif_med", 24)
    draw.text(
        (head_cx, emblem_bottom + 46),
        str(spec.get("title", "")),
        font=f_title,
        fill=(244, 242, 234, 255),
        anchor="mm",
        stroke_width=5,
        stroke_fill=(5, 9, 15, 235),
    )
    subtitle = str(spec.get("subtitle", "")).strip()
    if subtitle:
        draw.text(
            (head_cx, emblem_bottom + 100),
            subtitle,
            font=f_sub,
            fill=(accent[0], accent[1], accent[2], 230),
            anchor="mm",
            stroke_width=3,
            stroke_fill=(5, 9, 15, 225),
        )

    leader_bottom = emblem_bottom + 125
    if show_leader and spec.get("leader"):
        leader = spec["leader"]
        pw, ph = 292, 390
        px = x + int(w * 0.78) - pw // 2
        py = y + 18
        _draw_portrait_slot(img, draw, ctx, px, py, pw, ph, leader, accent)
        lcx = px + pw // 2
        draw.text(
            (lcx, py + ph + 32),
            str(leader.get("role", "")),
            font=get_styled_font("serif_med", 23),
            fill=(accent[0], accent[1], accent[2], 240),
            anchor="mm",
            stroke_width=3,
            stroke_fill=(5, 9, 15, 230),
        )
        draw.text(
            (lcx, py + ph + 72),
            str(leader.get("name", "")),
            font=get_styled_font("serif", 36),
            fill=(246, 244, 236, 255),
            anchor="mm",
            stroke_width=4,
            stroke_fill=(5, 9, 15, 235),
        )
        leader_bottom = py + ph + 115

    hemi = spec.get("hemicycle")
    if hemi:
        hemi_cy = max(emblem_bottom + 148, leader_bottom + 40) + 340
        _draw_hemicycle(
            draw,
            cx=x + w // 2,
            cy=hemi_cy,
            r_inner=178,
            r_outer=324,
            legend_width=w - 40,
            spec=hemi,
            accent=accent,
        )


def _draw_cns_overlay(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    ctx: WorldContext,
    spec: Dict[str, Any],
) -> None:
    """意识国家联合体（CNS）中上部无背景悬浮组：阵营标志 + 标题 + 工时核算锚定表。"""
    if not spec.get("enabled", True):
        return
    x = int(spec["x"])
    y = int(spec["y"])
    w = int(spec.get("width", 1300))
    accent = parse_hex_color(spec.get("accent_color", "#4AD692"))
    sec_accent = parse_hex_color(spec.get("secondary_accent", "#F0C562"))
    show_leader = bool(spec.get("show_leader", False))

    head_cx = x + (int(w * 0.34) if show_leader else w // 2)
    svg_rel = spec.get("emblem_svg", "")
    emblem_bottom = y + 260
    if svg_rel:
        icon = render_svg_icon(ctx, svg_rel, int(spec.get("emblem_width", 330)))
        if icon is not None:
            halo = Image.new("RGBA", icon.size, (110, 228, 178, 82))
            halo.putalpha(icon.getchannel("A").filter(ImageFilter.GaussianBlur(radius=10)))
            ex = int(round(head_cx - icon.width / 2))
            ey = y + 4
            img.alpha_composite(halo, (ex, ey))
            img.alpha_composite(icon, (ex, ey))
            emblem_bottom = ey + icon.height

    f_title = get_styled_font("serif_black", 58)
    f_sub = get_styled_font("serif_med", 22)
    draw.text(
        (head_cx, emblem_bottom + 36),
        str(spec.get("title", "")),
        font=f_title,
        fill=(242, 246, 240, 255),
        anchor="mm",
        stroke_width=5,
        stroke_fill=(5, 10, 14, 235),
    )
    subtitle = str(spec.get("subtitle", "")).strip()
    if subtitle:
        draw.text(
            (head_cx, emblem_bottom + 82),
            subtitle,
            font=f_sub,
            fill=(accent[0], accent[1], accent[2], 230),
            anchor="mm",
            stroke_width=3,
            stroke_fill=(5, 10, 14, 225),
        )

    leader_bottom = emblem_bottom + 106
    if show_leader and spec.get("leader"):
        leader = spec["leader"]
        pw, ph = 228, 304
        px = x + int(w * 0.78) - pw // 2
        py = y + 10
        _draw_portrait_slot(img, draw, ctx, px, py, pw, ph, leader, accent)
        lcx = px + pw // 2
        draw.text(
            (lcx, py + ph + 28),
            str(leader.get("role", "")),
            font=get_styled_font("serif_med", 21),
            fill=(accent[0], accent[1], accent[2], 240),
            anchor="mm",
            stroke_width=3,
            stroke_fill=(5, 10, 14, 230),
        )
        draw.text(
            (lcx, py + ph + 62),
            str(leader.get("name", "")),
            font=get_styled_font("serif", 30),
            fill=(244, 248, 244, 255),
            anchor="mm",
            stroke_width=4,
            stroke_fill=(5, 10, 14, 235),
        )
        leader_bottom = py + ph + 92

    table_spec = spec.get("labor_table")
    if table_spec:
        table_y = max(emblem_bottom + 110, leader_bottom + 12)
        _draw_labor_table(img, draw, ctx, x + 12, table_y, w - 24, table_spec, accent, sec_accent)
    elif spec.get("econ_chart"):
        chart_y = max(emblem_bottom + 114, leader_bottom + 14)
        _draw_econ_line_chart(img, draw, x + 16, chart_y, w - 32, 360, spec["econ_chart"], accent, sec_accent)


@register_step
class BriefingHudStep(BaseStep):
    step_type = "briefing_hud"
    display_name = "边缘渐变梗概与阵营情报"
    description = "左侧绘制从边缘自然羽化融入海面的纯黑渐变与可编辑 Markdown 梗概；右侧与中上部悬浮展示两大阵营徽记及席位图/工时表。"
    data_deps = frozenset({"world", "briefing"})
    param_specs = (
        ParamSpec("briefing_json", "态势配置文件", "str", DEFAULT_BRIEFING_JSON),
        ParamSpec("show_history", "显示左侧渐变梗概", "bool", True),
        ParamSpec("show_ums", "显示现代国家联盟悬浮组", "bool", True),
        ParamSpec("show_cns", "显示意识国家联合体悬浮组", "bool", True),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        briefing = load_briefing_json(ctx, str(params["briefing_json"]))
        img = Image.new("RGBA", (ctx.width, ctx.height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        if params["show_history"] and "history_sidebar" in briefing:
            draw_history_sidebar(img, draw, ctx, briefing["history_sidebar"])
        if params["show_ums"] and "ums_overlay" in briefing:
            _draw_ums_overlay(img, draw, ctx, briefing["ums_overlay"])
        if params["show_cns"] and "cns_overlay" in briefing:
            _draw_cns_overlay(img, draw, ctx, briefing["cns_overlay"])

        return np.asarray(img, dtype=np.uint8)
