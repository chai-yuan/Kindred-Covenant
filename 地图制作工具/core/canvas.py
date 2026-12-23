"""像素级 RGBA 画布创建、混合合成与无损输出工具。"""

from __future__ import annotations

from pathlib import Path
from typing import Tuple

import numpy as np
from PIL import Image

BLEND_MODES = ("normal", "multiply", "screen", "overlay")


def create_transparent_canvas(width: int, height: int) -> np.ndarray:
    """创建一张指定尺寸的全透明 RGBA (uint8) 画布。"""
    return np.zeros((height, width, 4), dtype=np.uint8)


def parse_hex_color(hex_str: str, default_alpha: int = 255) -> Tuple[int, int, int, int]:
    """解析 #RGB / #RRGGBB / #RRGGBBAA 为 (R, G, B, A)。"""
    s = hex_str.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) == 6:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), default_alpha)
    if len(s) == 8:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
    raise ValueError(f"无效的十六进制颜色值: {hex_str!r}")


def rgb_to_hex(r: int, g: int, b: int) -> str:
    """将 RGB 整数转换为大写 #RRGGBB。"""
    return f"#{int(r) & 255:02X}{int(g) & 255:02X}{int(b) & 255:02X}"


def packed_rgb_to_hex(packed: int) -> str:
    """将 24-bit 打包整数 0xRRGGBB 转为 #RRGGBB。"""
    return f"#{int(packed) & 0xFFFFFF:06X}"


def hex_to_packed_rgb(hex_str: str) -> int:
    """将 #RRGGBB 转为 24-bit 整数。"""
    r, g, b, _ = parse_hex_color(hex_str)
    return (r << 16) | (g << 8) | b


def _blend_rgb(dst: np.ndarray, src: np.ndarray, mode: str) -> np.ndarray:
    """在 [0, 1] 浮点空间执行 RGB 混合模式计算。"""
    if mode == "multiply":
        return dst * src
    if mode == "screen":
        return 1.0 - (1.0 - dst) * (1.0 - src)
    if mode == "overlay":
        return np.where(dst < 0.5, 2.0 * dst * src, 1.0 - 2.0 * (1.0 - dst) * (1.0 - src))
    return src


def composite_layer(
    base: np.ndarray,
    layer: np.ndarray,
    blend_mode: str = "normal",
    opacity: float = 1.0,
) -> np.ndarray:
    """将 RGBA 透明层按指定混合模式与不透明度合成到 base 画布上，返回新数组。

    针对 7200×3200 大画布做了稀疏像素优化：仅计算 layer alpha > 0 的区域。
    """
    opacity = float(np.clip(opacity, 0.0, 1.0))
    if opacity <= 0.0:
        return base.copy()

    src_alpha_u8 = layer[:, :, 3]
    active_mask = src_alpha_u8 > 0
    if not np.any(active_mask):
        return base.copy()

    # 快速通道：normal + 不透明度 100% + 全图不透明覆盖
    if blend_mode == "normal" and opacity >= 0.9999 and np.all(src_alpha_u8 == 255):
        return layer.copy()

    out = base.copy()

    # 快速通道：normal + 不透明度 100% + 仅含纯不透明像素（边界、河流、填色等极常见情况）
    if blend_mode == "normal" and opacity >= 0.9999:
        opaque_mask = src_alpha_u8 == 255
        if np.array_equal(opaque_mask, active_mask):
            out[opaque_mask] = layer[opaque_mask]
            return out

    # 通用 Porter-Duff Source-Over + 混合模式（仅在 active_mask 像素上运算）
    src_px = layer[active_mask].astype(np.float32) * (1.0 / 255.0)
    dst_px = base[active_mask].astype(np.float32) * (1.0 / 255.0)

    sa = src_px[:, 3:4] * opacity
    da = dst_px[:, 3:4]
    out_a = sa + da * (1.0 - sa)

    src_rgb = src_px[:, :3]
    dst_rgb = dst_px[:, :3]

    if blend_mode == "normal":
        out_rgb_premul = src_rgb * sa + dst_rgb * (da * (1.0 - sa))
    else:
        blended = _blend_rgb(dst_rgb, src_rgb, blend_mode)
        out_rgb_premul = (
            sa * ((1.0 - da) * src_rgb + da * blended)
            + da * (1.0 - sa) * dst_rgb
        )

    safe_a = np.where(out_a > 1e-6, out_a, 1.0)
    out_rgb = np.clip(out_rgb_premul / safe_a, 0.0, 1.0)
    out_a_clipped = np.clip(out_a, 0.0, 1.0)

    res = np.empty_like(src_px, dtype=np.uint8)
    res[:, :3] = np.rint(out_rgb * 255.0).astype(np.uint8)
    res[:, 3:4] = np.rint(out_a_clipped * 255.0).astype(np.uint8)

    out[active_mask] = res
    return out


def save_png_lossless(rgba: np.ndarray, output_path: str | Path) -> Path:
    """无损保存 RGBA 画布为精确像素的 PNG 文件。"""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.fromarray(rgba, mode="RGBA")
    img.save(path, format="PNG", compress_level=3)
    return path
