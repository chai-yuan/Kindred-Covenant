"""暗夜战略态势图：七八十年代胶片暗角与模拟光栅质感收尾算子。"""

from __future__ import annotations

from typing import Any, Dict

import numpy as np
from PIL import Image

from engine.context import WorldContext
from engine.step import BaseStep, ParamSpec, register_step


@register_step
class RetroAnalogFinishStep(BaseStep):
    step_type = "retro_finish"
    display_name = "七八十年代胶片与模拟光栅质感"
    description = "叠加极克制的四角胶片暗角、微细水平模拟光栅线与细胶片颗粒，营造冷战时代战略投影与胶片印制质感。"
    data_deps = frozenset()
    param_specs = (
        ParamSpec("vignette_strength", "四角暗角强度", "float", 0.18, min_val=0.0, max_val=0.6, step=0.02),
        ParamSpec("scanline_opacity", "模拟光栅暗度", "float", 0.045, min_val=0.0, max_val=0.25, step=0.01),
        ParamSpec("scanline_pitch", "光栅间距(px)", "int", 4, min_val=2, max_val=10, step=1),
        ParamSpec("film_grain", "胶片颗粒强度", "float", 0.018, min_val=0.0, max_val=0.08, step=0.004),
        ParamSpec("seed", "颗粒种子", "int", 1979, min_val=0, max_val=9999, step=1),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        h, w = ctx.height, ctx.width
        vig = float(params["vignette_strength"])
        scan = float(params["scanline_opacity"])
        pitch = max(2, int(params["scanline_pitch"]))
        grain = float(params["film_grain"])

        dark_alpha = np.zeros((h, w), dtype=np.float32)

        if vig > 1e-4:
            sw, sh = w // 4, h // 4
            yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
            nx = (xx / max(1.0, sw - 1.0)) * 2.0 - 1.0
            ny = (yy / max(1.0, sh - 1.0)) * 2.0 - 1.0
            r2 = nx * nx * 0.85 + ny * ny
            v_small = np.clip((r2 - 0.55) / 1.30, 0.0, 1.0) ** 1.65 * vig
            v_img = Image.fromarray(np.clip(v_small * 255.0, 0, 255).astype(np.uint8), mode="L").resize(
                (w, h), Image.Resampling.BILINEAR
            )
            dark_alpha += np.asarray(v_img, dtype=np.float32) / 255.0

        if scan > 1e-4:
            dark_alpha[::pitch, :] += scan

        out = np.zeros((h, w, 4), dtype=np.uint8)
        out[:, :, 0] = 4
        out[:, :, 1] = 6
        out[:, :, 2] = 9
        out[:, :, 3] = np.clip(dark_alpha * 255.0, 0, 255).astype(np.uint8)

        if grain > 1e-4:
            rng = np.random.default_rng(int(params["seed"]))
            tile = rng.normal(0.0, 1.0, (256, 256)).astype(np.float32)
            noise = np.tile(tile, (h // 256 + 1, w // 256 + 1))[:h, :w]
            pos = noise > 0.6
            if np.any(pos):
                a_add = np.clip(noise[pos] * grain * 255.0, 0, 28).astype(np.uint8)
                cur_a = out[pos, 3].astype(np.int32)
                use_light = cur_a < 28
                ys_p, xs_p = np.nonzero(pos)
                yl, xl = ys_p[use_light], xs_p[use_light]
                out[yl, xl, 0] = 242
                out[yl, xl, 1] = 236
                out[yl, xl, 2] = 222
                out[yl, xl, 3] = a_add[use_light]

        return out
