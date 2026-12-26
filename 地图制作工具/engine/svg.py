"""纯无头 SVG 矢量栅格化模块：基于 resvg-py，彻底摆脱 PySide6/Qt 依赖。"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Dict, Optional, Tuple

from PIL import Image
import resvg_py

_SVG_CACHE: Dict[Tuple[str, int, int], Image.Image] = {}


def render_svg(
    path: str | Path,
    target_width: int,
    *,
    strict: bool = True,
) -> Optional[Image.Image]:
    """将 SVG 文件以 2x 超采样无损栅格化为指定宽度的透明 RGBA Image。"""
    p = Path(path).resolve()
    if not p.exists():
        if strict:
            raise FileNotFoundError(f"找不到矢量素材：{p}")
        return None

    width = max(1, int(target_width))
    mtime_ns = p.stat().st_mtime_ns
    cache_key = (str(p), mtime_ns, width)
    cached = _SVG_CACHE.get(cache_key)
    if cached is not None:
        return cached.copy()

    try:
        png_bytes = resvg_py.svg_to_bytes(svg_path=str(p), width=width * 2)
    except Exception as exc:
        if strict:
            raise ValueError(f"无法渲染矢量素材：{p}") from exc
        return None

    img_2x = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    target_h = max(1, round(width * img_2x.height / max(1, img_2x.width)))
    icon = img_2x.resize((width, target_h), Image.Resampling.LANCZOS)

    _SVG_CACHE[cache_key] = icon
    return icon.copy()
