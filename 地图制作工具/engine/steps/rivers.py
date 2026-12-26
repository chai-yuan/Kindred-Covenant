"""河流与湖泊掩码叠加图层。"""

from __future__ import annotations

from typing import Any, Dict

import numpy as np

from engine.canvas import create_transparent_canvas, parse_hex_color
from engine.context import WorldContext
from engine.step import BaseStep, ParamSpec, register_step
from ._morph import dilate_mask


@register_step
class RiversStep(BaseStep):
    step_type = "rivers"
    display_name = "河流与湖泊"
    description = "渲染河流与湖泊掩码图，默认保持 1:1 原始像素，也支持按像素加粗。"
    data_deps = frozenset()
    param_specs = (
        ParamSpec("color", "水体颜色", "color", "#5BA2D0"),
        ParamSpec("dilate_px", "加粗像素(px)", "int", 0, min_val=0, max_val=4, step=1),
        ParamSpec("clip_to_land", "仅在陆地内显示", "bool", True),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        layer = create_transparent_canvas(ctx.width, ctx.height)
        mask = ctx.river_mask
        dilate_px = int(params["dilate_px"])
        if dilate_px > 0:
            mask = dilate_mask(mask, dilate_px, connectivity=4)
        if params["clip_to_land"]:
            mask = mask & ctx.land_mask

        r, g, b, a = parse_hex_color(params["color"])
        layer[mask] = (r, g, b, a)
        return layer
