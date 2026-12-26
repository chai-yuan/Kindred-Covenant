"""纯 NumPy 高速像素形态学与边界提取工具（零抗锯齿、像素级精确）。"""

from __future__ import annotations

import numpy as np


def dilate_mask(mask: np.ndarray, radius: int, connectivity: int = 8) -> np.ndarray:
    """对二维布尔掩码执行 radius 次像素膨胀。"""
    if radius <= 0:
        return mask
    out = mask.copy()
    for _ in range(radius):
        cur = out
        nxt = cur.copy()
        nxt[1:, :] |= cur[:-1, :]
        nxt[:-1, :] |= cur[1:, :]
        nxt[:, 1:] |= cur[:, :-1]
        nxt[:, :-1] |= cur[:, 1:]
        if connectivity == 8:
            nxt[1:, 1:] |= cur[:-1, :-1]
            nxt[1:, :-1] |= cur[:-1, 1:]
            nxt[:-1, 1:] |= cur[1:, :-1]
            nxt[:-1, :-1] |= cur[1:, 1:]
        out = nxt
    return out


def erode_mask(mask: np.ndarray, radius: int, connectivity: int = 4) -> np.ndarray:
    """对二维布尔掩码执行 radius 次像素腐蚀。"""
    if radius <= 0:
        return mask
    return ~dilate_mask(~mask, radius=radius, connectivity=connectivity)


def extract_id_boundaries(
    id_map: np.ndarray,
    ignore_zero: bool = True,
    both_sides: bool = False,
) -> np.ndarray:
    """提取整数标签矩阵中不同区域之间的 1px 精确边界。

    both_sides=False 时每条边界仅占 1 像素宽；True 时边界两侧各占 1 像素（共 2px 居中）。
    """
    h, w = id_map.shape
    edge = np.zeros((h, w), dtype=bool)

    # 水平相邻差异
    diff_h = id_map[:, :-1] != id_map[:, 1:]
    if ignore_zero:
        diff_h &= (id_map[:, :-1] != 0) & (id_map[:, 1:] != 0)
    edge[:, :-1] |= diff_h
    if both_sides:
        edge[:, 1:] |= diff_h

    # 垂直相邻差异
    diff_v = id_map[:-1, :] != id_map[1:, :]
    if ignore_zero:
        diff_v &= (id_map[:-1, :] != 0) & (id_map[1:, :] != 0)
    edge[:-1, :] |= diff_v
    if both_sides:
        edge[1:, :] |= diff_v

    return edge


def adjust_rgb_palette(
    rgb: np.ndarray,
    saturation_scale: float = 1.0,
    brightness_scale: float = 1.0,
    tint_rgb: tuple[int, int, int] | None = None,
    tint_strength: float = 0.0,
) -> np.ndarray:
    """对 (N, 3) uint8 调色板执行饱和度、亮度及色调混合（极轻量，仅处理调色板行）。"""
    f = rgb.astype(np.float32) / 255.0
    if abs(saturation_scale - 1.0) > 1e-4:
        luma = (0.299 * f[:, 0:1] + 0.587 * f[:, 1:2] + 0.114 * f[:, 2:3])
        f = luma + (f - luma) * float(saturation_scale)
    if abs(brightness_scale - 1.0) > 1e-4:
        f = f * float(brightness_scale)
    if tint_rgb is not None and tint_strength > 1e-4:
        t = np.array(tint_rgb, dtype=np.float32).reshape(1, 3) / 255.0
        s = float(np.clip(tint_strength, 0.0, 1.0))
        f = f * (1.0 - s) + t * s
    return np.rint(np.clip(f, 0.0, 1.0) * 255.0).astype(np.uint8)
