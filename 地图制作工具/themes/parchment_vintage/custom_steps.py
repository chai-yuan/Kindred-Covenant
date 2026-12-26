"""古典羊皮纸主题插件专属算子示例（自动注册进 StepRegistry）。"""

from __future__ import annotations

from typing import Any, Dict

import numpy as np

from engine.canvas import create_transparent_canvas, parse_hex_color
from engine.context import WorldContext
from engine.step import BaseStep, ParamSpec, register_step
from engine.steps._morph import dilate_mask


@register_step
class ParchmentCoastRippleStep(BaseStep):
    step_type = "parchment_coast_ripple"
    display_name = "复古海岸水波纹"
    description = "【主题插件算子】在海岸线外侧生成古典海图风格的等距细波纹轮廓线。"
    data_deps = frozenset()
    param_specs = (
        ParamSpec("color", "水波纹颜色", "color", "#8C785B"),
        ParamSpec("rings", "波纹圈数", "int", 3, min_val=1, max_val=6, step=1),
        ParamSpec("spacing_px", "圈距(px)", "int", 5, min_val=2, max_val=16, step=1),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        layer = create_transparent_canvas(ctx.width, ctx.height)
        r, g, b, _ = parse_hex_color(params["color"])
        rings = int(params["rings"])
        spacing = int(params["spacing_px"])

        cur_mask = ctx.land_mask
        for ring_idx in range(1, rings + 1):
            expanded = dilate_mask(cur_mask, spacing, connectivity=8)
            outer_edge = dilate_mask(expanded, 1, connectivity=4) & (~expanded) & ctx.ocean_mask
            ring_alpha = max(35, int(190 / ring_idx))
            layer[outer_edge] = (r, g, b, ring_alpha)
            cur_mask = expanded

        return layer


@register_step
class ParchmentGrainStep(BaseStep):
    step_type = "parchment_grain"
    display_name = "羊皮纸颗粒质感"
    description = "【主题插件算子】在全图叠加无缝平铺的程序化纸张颗粒与轻微暗角。"
    data_deps = frozenset()
    param_specs = (
        ParamSpec("paper_color", "纸张暖色基调", "color", "#EDE1C7"),
        ParamSpec("grain_strength", "颗粒强度", "float", 0.08, min_val=0.0, max_val=0.35, step=0.01),
        ParamSpec("vignette_strength", "边缘暗角强度", "float", 0.18, min_val=0.0, max_val=0.6, step=0.02),
        ParamSpec("seed", "随机种子", "int", 42, min_val=0, max_val=9999, step=1),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        # 生成 256×256 无缝噪声块并平铺到 7200×3200（速度极快且零模糊）
        rng = np.random.default_rng(int(params["seed"]))
        tile_h, tile_w = 256, 256
        noise = rng.normal(loc=0.0, scale=1.0, size=(tile_h, tile_w)).astype(np.float32)
        tiled = np.tile(noise, (ctx.height // tile_h + 1, ctx.width // tile_w + 1))[
            : ctx.height, : ctx.width
        ]

        pr, pg, pb, _ = parse_hex_color(params["paper_color"])
        grain = float(params["grain_strength"]) * 255.0
        vig = float(params["vignette_strength"])

        # 计算轻柔四周暗角系数
        if vig > 1e-4:
            yn = np.linspace(-1.0, 1.0, ctx.height, dtype=np.float32).reshape(-1, 1)
            xn = np.linspace(-1.0, 1.0, ctx.width, dtype=np.float32).reshape(1, -1)
            dist2 = np.clip((xn * xn + yn * yn) * 0.5, 0.0, 1.0)
            vig_factor = 1.0 - dist2 * vig
        else:
            vig_factor = 1.0

        delta = tiled * grain
        layer = np.empty((ctx.height, ctx.width, 4), dtype=np.uint8)
        layer[:, :, 0] = np.clip((pr + delta) * vig_factor, 0, 255).astype(np.uint8)
        layer[:, :, 1] = np.clip((pg + delta) * vig_factor, 0, 255).astype(np.uint8)
        layer[:, :, 2] = np.clip((pb + delta) * vig_factor, 0, 255).astype(np.uint8)
        layer[:, :, 3] = 255
        return layer
