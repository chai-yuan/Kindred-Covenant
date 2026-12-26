"""陆地基底图层：为全部陆地（尤其是无主/未划界陆地）铺设基础底色。"""

from __future__ import annotations

from typing import Any, Dict

import numpy as np

from engine.canvas import create_transparent_canvas, parse_hex_color
from engine.context import WorldContext
from engine.step import BaseStep, ParamSpec, register_step


@register_step
class LandFillStep(BaseStep):
    step_type = "land_fill"
    display_name = "陆地底色"
    description = "为海岸线图中的所有陆地填充统一底色（无主区域也会保留此底色）。"
    data_deps = frozenset()
    param_specs = (
        ParamSpec("color", "陆地/无主地底色", "color", "#E6E2D5"),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        layer = create_transparent_canvas(ctx.width, ctx.height)
        r, g, b, a = parse_hex_color(params["color"])
        layer[ctx.land_mask] = (r, g, b, a)
        return layer
