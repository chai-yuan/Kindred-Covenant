"""国家与省份填色图层：基于 (国界RGB+省份RGB) 复合索引与 JSON 设定高速查表着色。"""

from __future__ import annotations

import hashlib
from typing import Any, Dict

import numpy as np

from engine.canvas import create_transparent_canvas, parse_hex_color
from engine.context import WorldContext
from engine.factions import faction_color
from engine.step import BaseStep, ParamSpec, register_step
from ._morph import adjust_rgb_palette


_ALLIANCE_FALLBACK_COLORS = [
    "#4E79A7",
    "#E15759",
    "#76B7B2",
    "#59A14F",
    "#EDC948",
    "#B07AA1",
    "#F28E2B",
    "#9C755F",
]


def _alliance_color_hex(alliance: str) -> str:
    if not alliance or alliance in ("无", "中立", "None"):
        return "#B8B5AA"
    digest = int(hashlib.md5(alliance.encode("utf-8")).hexdigest()[:8], 16)
    return _ALLIANCE_FALLBACK_COLORS[digest % len(_ALLIANCE_FALLBACK_COLORS)]


@register_step
class ProvinceFillStep(BaseStep):
    step_type = "province_fill"
    display_name = "政区填色"
    description = "按国家色、省份原色、国家微调色或联盟色为所有已划界省份上色，支持主题统一调色。"
    data_deps = frozenset({"world"})
    param_specs = (
        ParamSpec(
            "color_mode",
            "着色模式",
            "choice",
            "nation_tinted",
            choices=(
                ("nation", "国家纯色（来自 nations.json）"),
                ("nation_tinted", "国家色 + 省内轻微明暗区分"),
                ("province_raw", "省份底图原始 RGB"),
                ("alliance", "阵营色 + 成员身份"),
            ),
        ),
        ParamSpec("saturation", "饱和度倍率", "float", 0.78, min_val=0.0, max_val=2.0, step=0.05),
        ParamSpec("brightness", "亮度倍率", "float", 1.05, min_val=0.2, max_val=2.0, step=0.05),
        ParamSpec("tint_color", "统一色调倾向", "color", "#F5EFE0"),
        ParamSpec("tint_strength", "色调融合强度", "float", 0.12, min_val=0.0, max_val=1.0, step=0.02),
        ParamSpec("clip_to_land", "裁切到陆地掩码内", "bool", True),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        n_provs = len(ctx.id_to_province_key)
        lut = np.zeros((n_provs, 4), dtype=np.uint8)

        mode = params["color_mode"]
        raw_rgb = np.zeros((n_provs, 3), dtype=np.uint8)
        valid_mask = np.zeros(n_provs, dtype=bool)

        for pid in range(1, n_provs):
            prov_key = ctx.id_to_province_key[pid]
            st = ctx.province_stats[prov_key]
            pdata = ctx.provinces.get(prov_key, {})
            nation_id = pdata.get("nation_id", st.raw_nation_hex)
            if not nation_id or nation_id == "#000000":
                continue

            ndata = ctx.nations.get(nation_id, {})
            if mode == "province_raw":
                c_hex = pdata.get("province_color") or st.raw_province_hex
                r, g, b, _ = parse_hex_color(c_hex)
            elif mode == "alliance":
                faction = ctx.factions.get(ndata.get("faction"))
                if faction:
                    c_hex = faction_color(ndata, faction)
                elif ndata.get("alliance"):
                    c_hex = _alliance_color_hex(ndata["alliance"])  # 兼容旧工程
                else:
                    c_hex = "#B8AA96"
                r, g, b, _ = parse_hex_color(c_hex)
            else:
                c_hex = ndata.get("color") or nation_id
                r, g, b, _ = parse_hex_color(c_hex)
                if mode == "nation_tinted":
                    # 根据省份复合键生成稳定微调 (-8% ~ +8%)，让同国各省隐约可辨
                    h_val = int(hashlib.md5(prov_key.encode("utf-8")).hexdigest()[:4], 16)
                    delta = ((h_val % 17) - 8) * 2.5
                    r = int(np.clip(r + delta, 0, 255))
                    g = int(np.clip(g + delta, 0, 255))
                    b = int(np.clip(b + delta, 0, 255))

            raw_rgb[pid] = (r, g, b)
            valid_mask[pid] = True

        tr, tg, tb, _ = parse_hex_color(params["tint_color"])
        adjusted = adjust_rgb_palette(
            raw_rgb,
            saturation_scale=float(params["saturation"]),
            brightness_scale=float(params["brightness"]),
            tint_rgb=(tr, tg, tb),
            tint_strength=float(params["tint_strength"]),
        )
        lut[valid_mask, :3] = adjusted[valid_mask]
        lut[valid_mask, 3] = 255

        layer = lut[ctx.province_id_map]
        if params["clip_to_land"]:
            layer[ctx.ocean_mask] = 0
        return layer
