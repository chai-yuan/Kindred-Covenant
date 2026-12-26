"""统一 CJK 字体加载与缓存：供内置图层算子与主题插件共享。"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Tuple

from PIL import ImageFont

FontType = ImageFont.FreeTypeFont | ImageFont.ImageFont

_SANS_CANDIDATES: Tuple[Tuple[str, int | None], ...] = (
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", None),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc", None),
    ("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf", None),
    ("C:/Windows/Fonts/msyhbd.ttc", None),
    ("/System/Library/Fonts/PingFang.ttc", None),
)

_SERIF_CANDIDATES: Tuple[Tuple[str, int | None], ...] = (
    ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", None),
    ("/usr/share/fonts/opentype/noto/NotoSerifCJK-SemiBold.ttc", None),
    ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Medium.ttc", None),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", None),
    ("C:/Windows/Fonts/simsun.ttc", None),
)

_STYLED_TABLES: Dict[str, Tuple[Tuple[str, int | None], ...]] = {
    "serif_reg": (
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Medium.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
    ),
    "serif_med": (
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Medium.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-SemiBold.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", 2),
    ),
    "serif": (
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-SemiBold.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Medium.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
    ),
    "serif_black": (
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Black.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc", 2),
    ),
    "sans_bold": (
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc", 2),
    ),
    "sans": (
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc", 2),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2),
    ),
}

_FONT_CACHE: Dict[Tuple[str, int], FontType] = {}


def _load_from_table(cache_key: Tuple[str, int], table: Tuple[Tuple[str, int | None], ...]) -> FontType:
    cached = _FONT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    size = cache_key[1]
    for path_str, idx in table:
        p = Path(path_str)
        if not p.exists():
            continue
        if idx is not None:
            try:
                font = ImageFont.truetype(str(p), size=size, index=idx)
                _FONT_CACHE[cache_key] = font
                return font
            except OSError:
                pass
        try:
            font = ImageFont.truetype(str(p), size=size)
            _FONT_CACHE[cache_key] = font
            return font
        except OSError:
            continue
    font = ImageFont.load_default()
    _FONT_CACHE[cache_key] = font
    return font


def load_cjk_font(style: str, size: int) -> FontType:
    """加载标准黑体（sans）或宋体（serif）CJK 字体。"""
    key = ("std_serif" if style == "serif" else "std_sans", int(size))
    table = _SERIF_CANDIDATES if style == "serif" else _SANS_CANDIDATES
    return _load_from_table(key, table)


def get_styled_font(kind: str, size: int) -> FontType:
    """加载精细字重字体（serif_reg / serif_med / serif / serif_black / sans / sans_bold）。"""
    table = _STYLED_TABLES.get(kind, _STYLED_TABLES["serif_med"])
    return _load_from_table((f"styled_{kind}", int(size)), table)
