"""暗夜战略态势图：左侧渐变遮罩与 Markdown 历史梗概排版。"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from engine.canvas import parse_hex_color
from engine.context import WorldContext
from engine.fonts import get_styled_font


def _wrap_cjk_text(text: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, max_width: int) -> List[str]:
    """按像素宽度自动折行中英文混排文本，避免行首出现孤立中文标点。"""
    no_start = set("，。、；：！？）】》”’·—…,.!?;:)]}")
    lines: List[str] = []
    cur = ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        candidate = cur + ch
        if font.getlength(candidate) <= max_width or not cur:
            cur = candidate
        else:
            if ch in no_start and len(cur) > 1:
                lines.append(cur + ch)
                cur = ""
            else:
                lines.append(cur)
                cur = ch
    if cur:
        lines.append(cur)
    return lines


def _parse_inline_bold(text: str) -> List[Tuple[str, bool]]:
    parts = text.split("**")
    spans: List[Tuple[str, bool]] = []
    for idx, part in enumerate(parts):
        if part:
            spans.append((part, idx % 2 == 1))
    return spans


def _wrap_styled_spans(
    spans: List[Tuple[str, bool]],
    font_reg: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    font_bold: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
) -> List[List[Tuple[str, bool]]]:
    no_start = set("，。、；：！？）】》”’·—…,.!?;:)]}")
    lines: List[List[Tuple[str, bool]]] = []
    cur_chars: List[Tuple[str, bool]] = []
    cur_w = 0.0

    def flush() -> None:
        nonlocal cur_chars, cur_w
        if not cur_chars:
            return
        merged: List[Tuple[str, bool]] = []
        for ch, is_b in cur_chars:
            if merged and merged[-1][1] == is_b:
                merged[-1] = (merged[-1][0] + ch, is_b)
            else:
                merged.append((ch, is_b))
        lines.append(merged)
        cur_chars = []
        cur_w = 0.0

    for seg_text, is_bold in spans:
        f = font_bold if is_bold else font_reg
        for ch in seg_text:
            if ch == "\n":
                flush()
                continue
            cw = float(f.getlength(ch))
            if cur_w + cw <= max_width or not cur_chars:
                cur_chars.append((ch, is_bold))
                cur_w += cw
            elif ch in no_start and len(cur_chars) > 1:
                cur_chars.append((ch, is_bold))
                flush()
            else:
                flush()
                cur_chars.append((ch, is_bold))
                cur_w = cw
    flush()
    return lines


def _draw_styled_line(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    line_spans: List[Tuple[str, bool]],
    font_reg: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    font_bold: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    color_reg: Tuple[int, int, int, int],
    color_bold: Tuple[int, int, int, int],
) -> None:
    cx = float(x)
    for seg, is_bold in line_spans:
        f = font_bold if is_bold else font_reg
        col = color_bold if is_bold else color_reg
        draw.text((cx, y), seg, font=f, fill=col, anchor="lm")
        cx += float(f.getlength(seg))


def _parse_markdown_blocks(md_text: str) -> List[Tuple[str, str]]:
    """极简稳健的 Markdown 块解析器：支持注释、# / ## / ###、> 引用、--- 分隔线、- 列表与正文段落。"""
    cleaned = re.sub(r"<!--.*?-->", "", md_text, flags=re.S)
    blocks: List[Tuple[str, str]] = []
    para_buf: List[str] = []
    quote_buf: List[str] = []

    def flush_para() -> None:
        if para_buf:
            blocks.append(("p", "".join(para_buf).strip()))
            para_buf.clear()

    def flush_quote() -> None:
        if quote_buf:
            blocks.append(("quote", "".join(quote_buf).strip()))
            quote_buf.clear()

    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            flush_para()
            flush_quote()
            continue
        if line.startswith(">"):
            flush_para()
            quote_buf.append(line.lstrip(">").strip())
            continue
        flush_quote()
        if line in ("---", "***", "___") or (len(line) >= 3 and set(line) <= {"-", "*"}):
            flush_para()
            blocks.append(("hr", ""))
        elif line.startswith("### "):
            flush_para()
            blocks.append(("h3", line[4:].strip()))
        elif line.startswith("## "):
            flush_para()
            blocks.append(("h2", line[3:].strip()))
        elif line.startswith("# "):
            flush_para()
            blocks.append(("h1", line[2:].strip()))
        elif line.startswith("- ") or line.startswith("* "):
            flush_para()
            blocks.append(("li", line[2:].strip()))
        else:
            para_buf.append(line)

    flush_para()
    flush_quote()
    return blocks


def draw_history_sidebar(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    ctx: WorldContext,
    spec: Dict[str, Any],
) -> None:
    """左侧边缘自然延伸的渐变黑色遮罩 + 可编辑的 Markdown 白色宋体梗概。"""
    if not spec.get("enabled", True):
        return

    solid_x = int(spec.get("fade_solid_x", 1020))
    end_x = max(solid_x + 40, int(spec.get("fade_end_x", 1680)))
    end_x = min(ctx.width, end_x)
    fc = parse_hex_color(spec.get("fade_color", "#05070A"))
    max_alpha = int(spec.get("fade_max_alpha", 238))

    xs = np.arange(end_x, dtype=np.float32)
    t = np.clip((xs - solid_x) / max(1.0, float(end_x - solid_x)), 0.0, 1.0)
    alpha_1d = np.round(max_alpha * (1.0 - (3.0 * t * t - 2.0 * t * t * t))).astype(np.uint8)

    fade_arr = np.empty((ctx.height, end_x, 4), dtype=np.uint8)
    fade_arr[:, :, 0] = fc[0]
    fade_arr[:, :, 1] = fc[1]
    fade_arr[:, :, 2] = fc[2]
    fade_arr[:, :, 3] = alpha_1d[None, :]
    img.alpha_composite(Image.fromarray(fade_arr, mode="RGBA"), (0, 0))

    md_text = ""
    md_rel = str(spec.get("markdown_path", "")).strip()
    if md_rel:
        md_path = ctx.resolve_path(md_rel)
        if md_path.exists():
            md_text = md_path.read_text(encoding="utf-8")

    if not md_text:
        lines_fb: List[str] = []
        if spec.get("title"):
            lines_fb.append(f"# {spec['title']}")
        if spec.get("subtitle"):
            lines_fb.append(f"### {spec['subtitle']}")
        if spec.get("epigraph"):
            lines_fb.append(f"> {spec['epigraph']}")
        for sec in spec.get("sections", []):
            if sec.get("era"):
                lines_fb.append(f"### {sec['era']}")
            if sec.get("heading"):
                lines_fb.append(f"## {sec['heading']}")
            for p in sec.get("paragraphs", []):
                lines_fb.append(str(p))
        md_text = "\n\n".join(lines_fb)

    blocks = _parse_markdown_blocks(md_text)
    if not blocks:
        return

    text_x = int(spec.get("text_x", 115))
    cur_y = int(spec.get("text_y", 310))
    text_w = int(spec.get("text_width", 985))
    max_y = int(spec.get("max_bottom_y", ctx.height - 120))

    accent = parse_hex_color(spec.get("accent_color", "#D9B978"))
    tc = parse_hex_color(spec.get("text_color", "#F0EFE8"))
    bc = parse_hex_color(spec.get("body_color", "#DDDCD4"))

    f_h1 = get_styled_font("serif_black", 68)
    f_h2 = get_styled_font("serif", 38)
    f_h3 = get_styled_font("serif_med", 23)
    f_quote = get_styled_font("serif_med", 30)
    f_body = get_styled_font("serif_reg", 28)
    f_body_bold = get_styled_font("serif", 28)

    col_h1 = (tc[0], tc[1], tc[2], 255)
    col_h2 = (tc[0], tc[1], tc[2], 250)
    col_h3 = (accent[0], accent[1], accent[2], 230)
    col_quote = (242, 234, 212, 240)
    col_body = (bc[0], bc[1], bc[2], 235)
    col_bold = (252, 250, 242, 255)

    for idx_b, (btype, content) in enumerate(blocks):
        if cur_y > max_y - 60:
            break
        if btype == "h1":
            for ln in _wrap_cjk_text(content, f_h1, text_w):
                draw.text((text_x, cur_y + 34), ln, font=f_h1, fill=col_h1, anchor="lm")
                cur_y += 82
            cur_y += 10
        elif btype == "h2":
            for ln in _wrap_cjk_text(content, f_h2, text_w):
                draw.text((text_x, cur_y + 20), ln, font=f_h2, fill=col_h2, anchor="lm")
                cur_y += 52
            cur_y += 10
        elif btype == "h3":
            if idx_b > 1:
                cur_y += 14
            for ln in _wrap_cjk_text(content, f_h3, text_w):
                draw.text((text_x, cur_y + 14), ln, font=f_h3, fill=col_h3, anchor="lm")
                cur_y += 34
            cur_y += 4
        elif btype == "quote":
            q_lines = _wrap_cjk_text(content, f_quote, text_w - 30)
            q_step = 48
            bar_h = len(q_lines) * q_step - 6
            draw.line([(text_x + 4, cur_y + 4), (text_x + 4, cur_y + bar_h)], fill=(accent[0], accent[1], accent[2], 210), width=4)
            for i_q, ln in enumerate(q_lines):
                draw.text((text_x + 26, cur_y + 22 + i_q * q_step), ln, font=f_quote, fill=col_quote, anchor="lm")
            cur_y += bar_h + 28
        elif btype == "hr":
            cur_y += 10
            draw.line([(text_x, cur_y), (text_x + text_w, cur_y)], fill=(235, 232, 220, 72), width=1)
            cur_y += 28
        elif btype == "li":
            spans = _parse_inline_bold(content)
            wrapped = _wrap_styled_spans(spans, f_body, f_body_bold, text_w - 28)
            for i_l, ln_spans in enumerate(wrapped):
                if cur_y > max_y:
                    break
                if i_l == 0:
                    draw.text((text_x + 4, cur_y + 16), "·", font=f_body_bold, fill=col_h3, anchor="lm")
                _draw_styled_line(draw, text_x + 26, cur_y + 16, ln_spans, f_body, f_body_bold, col_body, col_bold)
                cur_y += 45
            cur_y += 10
        else:
            spans = _parse_inline_bold(content)
            wrapped = _wrap_styled_spans(spans, f_body, f_body_bold, text_w)
            for ln_spans in wrapped:
                if cur_y > max_y:
                    break
                _draw_styled_line(draw, text_x, cur_y + 16, ln_spans, f_body, f_body_bold, col_body, col_bold)
                cur_y += 45
            cur_y += 18
