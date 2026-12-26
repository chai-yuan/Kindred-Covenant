"""海洋底色图层：支持纯色、纬度渐变以及像素级近海浅滩阶梯光晕。"""

from __future__ import annotations

from typing import Any, Dict

import numpy as np

from engine.canvas import create_transparent_canvas, parse_hex_color
from engine.context import WorldContext
from engine.step import BaseStep, ParamSpec, register_step
from ._morph import dilate_mask


@register_step
class OceanFillStep(BaseStep):
    step_type = "ocean_fill"
    display_name = "海洋底色"
    description = "填充海洋区域，支持赤道-极地渐变和近海浅水带。"
    data_deps = frozenset()
    param_specs = (
        ParamSpec("color", "深海基色", "color", "#A8CBE0"),
        ParamSpec("use_lat_gradient", "启用纬度渐变", "bool", True),
        ParamSpec("polar_color", "高纬度海色", "color", "#8BB3CC"),
        ParamSpec("shallow_width", "浅海带宽度(px)", "int", 6, min_val=0, max_val=30, step=1),
        ParamSpec("shallow_color", "浅海带颜色", "color", "#CBE4F2"),
        ParamSpec("ocean_only", "仅填充海洋掩码", "bool", True),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        layer = create_transparent_canvas(ctx.width, ctx.height)
        r, g, b, a = parse_hex_color(params["color"])
        mask = ctx.ocean_mask if params["ocean_only"] else np.ones((ctx.height, ctx.width), dtype=bool)

        if params["use_lat_gradient"]:
            pr, pg, pb, _ = parse_hex_color(params["polar_color"])
            # 纬度归一化：赤道 0.0 -> 两极 1.0
            y_norm = np.abs(np.linspace(-1.0, 1.0, ctx.height, dtype=np.float32)).reshape(-1, 1)
            row_r = np.rint(r * (1.0 - y_norm) + pr * y_norm).astype(np.uint8)
            row_g = np.rint(g * (1.0 - y_norm) + pg * y_norm).astype(np.uint8)
            row_b = np.rint(b * (1.0 - y_norm) + pb * y_norm).astype(np.uint8)

            grad = np.empty((ctx.height, ctx.width, 4), dtype=np.uint8)
            grad[:, :, 0] = row_r
            grad[:, :, 1] = row_g
            grad[:, :, 2] = row_b
            grad[:, :, 3] = a
            layer[mask] = grad[mask]
        else:
            layer[mask] = (r, g, b, a)

        shallow_w = int(params["shallow_width"])
        if shallow_w > 0:
            sr, sg, sb, _ = parse_hex_color(params["shallow_color"])
            # 分成两级柔和浅海阶梯（外圈淡、内圈亮）
            outer = dilate_mask(ctx.land_mask, shallow_w, connectivity=8) & ctx.ocean_mask
            inner_w = max(1, shallow_w // 2)
            inner = dilate_mask(ctx.land_mask, inner_w, connectivity=8) & ctx.ocean_mask

            if np.any(outer):
                base_px = layer[outer, :3].astype(np.float32)
                sh_col = np.array([sr, sg, sb], dtype=np.float32)
                layer[outer, :3] = np.rint(base_px * 0.55 + sh_col * 0.45).astype(np.uint8)
                layer[outer, 3] = a
            if np.any(inner):
                base_px = layer[inner, :3].astype(np.float32)
                sh_col = np.array([sr, sg, sb], dtype=np.float32)
                layer[inner, :3] = np.rint(base_px * 0.25 + sh_col * 0.75).astype(np.uint8)
                layer[inner, 3] = a

        return layer
