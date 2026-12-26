"""暗夜战略态势图：深色调政区填色与战术国界/前沿警示线算子。"""

from __future__ import annotations

from collections import defaultdict
import hashlib
from typing import Any, Dict

import numpy as np
from PIL import Image, ImageFilter

from engine.canvas import create_transparent_canvas, parse_hex_color
from engine.context import WorldContext
from engine.step import BaseStep, ParamSpec, register_step
from engine.steps._morph import dilate_mask, erode_mask

from .common import DEFAULT_BRIEFING_JSON, NIGHT_NATION_PALETTE, load_briefing_json


@register_step
class NightProvinceFillStep(BaseStep):
    step_type = "night_province_fill"
    display_name = "暗夜政区与内缘辉光"
    description = "深邃暗调政区着色，带国界内侧发光渐变与细微卫星地形肌理，便于城市灯光高亮透出。"
    data_deps = frozenset({"world"})
    param_specs = (
        ParamSpec("brightness", "整体明度", "float", 0.92, min_val=0.3, max_val=1.6, step=0.05),
        ParamSpec("edge_glow_strength", "国界内缘提亮", "float", 0.52, min_val=0.0, max_val=1.2, step=0.04),
        ParamSpec("edge_glow_radius", "内缘辉光半径(px)", "int", 18, min_val=4, max_val=40, step=2),
        ParamSpec("terrain_grain", "卫星地形肌理强度", "float", 0.14, min_val=0.0, max_val=0.4, step=0.02),
        ParamSpec("seed", "肌理随机种子", "int", 507, min_val=0, max_val=9999, step=1),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        n_provs = len(ctx.id_to_province_key)
        lut = np.zeros((n_provs, 4), dtype=np.uint8)
        bright = float(params["brightness"])

        for pid in range(1, n_provs):
            prov_key = ctx.id_to_province_key[pid]
            st = ctx.province_stats[prov_key]
            pdata = ctx.provinces.get(prov_key, {})
            nation_id = pdata.get("nation_id", st.raw_nation_hex)
            if not nation_id or nation_id == "#000000":
                continue
            ndata = ctx.nations.get(nation_id, {})
            base_hex = NIGHT_NATION_PALETTE.get(nation_id, ndata.get("color") or nation_id)
            r, g, b, _ = parse_hex_color(base_hex)
            h_val = int(hashlib.md5(prov_key.encode("utf-8")).hexdigest()[:4], 16)
            delta = ((h_val % 15) - 7) * 1.4
            r = int(np.clip((r + delta) * bright, 0, 255))
            g = int(np.clip((g + delta) * bright, 0, 255))
            b = int(np.clip((b + delta) * bright, 0, 255))
            lut[pid] = (r, g, b, 255)

        layer = lut[ctx.province_id_map]
        layer[ctx.ocean_mask] = 0

        valid = layer[:, :, 3] > 0
        rgb = layer[:, :, :3].astype(np.float32)

        grain = float(params["terrain_grain"])
        if grain > 1e-4:
            rng = np.random.default_rng(int(params["seed"]))
            coarse = rng.normal(0.0, 1.0, (ctx.height // 16, ctx.width // 16)).astype(np.float32)
            coarse_img = Image.fromarray(np.clip((coarse * 45 + 128), 0, 255).astype(np.uint8), mode="L")
            coarse_up = np.asarray(
                coarse_img.filter(ImageFilter.GaussianBlur(radius=3)).resize(
                    (ctx.width, ctx.height), Image.Resampling.BILINEAR
                ),
                dtype=np.float32,
            )
            coarse_norm = (coarse_up - 128.0) / 128.0

            fine_tile = rng.normal(0.0, 1.0, (256, 256)).astype(np.float32)
            fine = np.tile(fine_tile, (ctx.height // 256 + 1, ctx.width // 256 + 1))[: ctx.height, : ctx.width]
            tex = 1.0 + (coarse_norm * 0.7 + fine * 0.3) * grain
            rgb *= tex[:, :, None]

        glow_str = float(params["edge_glow_strength"])
        glow_rad = int(params["edge_glow_radius"])
        if glow_str > 1e-4 and glow_rad > 0:
            nation_map, _ = ctx.get_effective_nation_map()
            edge = np.zeros((ctx.height, ctx.width), dtype=bool)
            edge[:, 1:] |= nation_map[:, 1:] != nation_map[:, :-1]
            edge[:, :-1] |= nation_map[:, :-1] != nation_map[:, 1:]
            edge[1:, :] |= nation_map[1:, :] != nation_map[:-1, :]
            edge[:-1, :] |= nation_map[:-1, :] != nation_map[1:, :]
            edge &= valid

            hw, hh = ctx.width // 2, ctx.height // 2
            edge_u8 = (edge.astype(np.uint8)) * 255
            blur_half = Image.fromarray(edge_u8, mode="L").resize((hw, hh), Image.Resampling.BILINEAR)
            blur_half = blur_half.filter(ImageFilter.GaussianBlur(radius=max(1, glow_rad // 2)))
            glow = np.asarray(blur_half.resize((ctx.width, ctx.height), Image.Resampling.BILINEAR), dtype=np.float32)
            glow = np.clip(glow / 95.0, 0.0, 1.0) * glow_str

            rgb = rgb * (1.0 + glow[:, :, None] * 1.15) + glow[:, :, None] * 18.0

        out = create_transparent_canvas(ctx.width, ctx.height)
        out[valid, :3] = np.clip(rgb[valid], 0, 255).astype(np.uint8)
        out[valid, 3] = 255
        return out


@register_step
class TacticalBordersStep(BaseStep):
    step_type = "tactical_borders"
    display_name = "战术国界与前沿警示线"
    description = "绘制荧光海岸线、带暗色托底的锐利国界、阵营外缘与热点停火/冲突前沿双色高亮线。"
    data_deps = frozenset({"world", "briefing"})
    param_specs = (
        ParamSpec("briefing_json", "态势配置文件", "str", DEFAULT_BRIEFING_JSON),
        ParamSpec("coast_color", "海岸线颜色", "color", "#4AA8D8"),
        ParamSpec("border_color", "国界线颜色", "color", "#DCEEFF"),
        ParamSpec("border_thickness", "国界线宽(px)", "int", 2, min_val=1, max_val=5),
        ParamSpec("show_frontlines", "高亮热点前沿线", "bool", True),
        ParamSpec("show_faction_rim", "显示阵营外缘带", "bool", True),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        layer = create_transparent_canvas(ctx.width, ctx.height)
        nation_map, ids = ctx.get_effective_nation_map()
        nid_to_idx = {nid: i for i, nid in enumerate(ids) if nid}

        coast_r, coast_g, coast_b, _ = parse_hex_color(params["coast_color"])
        outer1 = dilate_mask(ctx.land_mask, 1, connectivity=4) & ctx.ocean_mask
        outer3 = dilate_mask(ctx.land_mask, 3, connectivity=8) & ctx.ocean_mask & (~outer1)
        layer[outer3] = (coast_r, coast_g, coast_b, 55)
        layer[outer1] = (coast_r, coast_g, coast_b, 195)

        if params["show_faction_rim"]:
            blocks = defaultdict(list)
            for idx, nid in enumerate(ids[1:], 1):
                nd = ctx.nations.get(nid, {})
                fid, role = nd.get("faction"), nd.get("membership")
                if fid:
                    grp = role if role in ("observer", "ally") else "full"
                    blocks[(fid, grp)].append(idx)
            for (fid, grp), indices in blocks.items():
                lut = np.zeros(len(ids), dtype=bool)
                lut[indices] = True
                mask = lut[nation_map] & ctx.land_mask
                inner = erode_mask(mask, 2)
                band = inner & (~erode_mask(inner, 4))
                ys, xs = np.nonzero(band)
                if grp != "full":
                    period = 28 if grp == "observer" else 16
                    keep = (xs + 2 * ys) % period < period * 0.62
                    xs, ys = xs[keep], ys[keep]
                fac = ctx.factions.get(fid, {})
                col_hex = fac.get("light_border_color") or fac.get("color") or "#7DC9FF"
                r, g, b, _ = parse_hex_color(col_hex)
                layer[ys, xs] = (r, g, b, 175)

        nb = np.zeros((ctx.height, ctx.width), dtype=bool)
        nb[:, 1:] |= (nation_map[:, 1:] != nation_map[:, :-1]) & (nation_map[:, 1:] > 0) & (nation_map[:, :-1] > 0)
        nb[1:, :] |= (nation_map[1:, :] != nation_map[:-1, :]) & (nation_map[1:, :] > 0) & (nation_map[:-1, :] > 0)
        nb &= ctx.land_mask
        thick = int(params["border_thickness"])
        if thick > 1:
            nb_thick = dilate_mask(nb, thick - 1, connectivity=8) & ctx.land_mask
        else:
            nb_thick = nb
        nb_casing = dilate_mask(nb_thick, 1, connectivity=8) & (~nb_thick) & ctx.land_mask
        layer[nb_casing] = (6, 12, 20, 170)
        br, bg, bb, _ = parse_hex_color(params["border_color"])
        layer[nb_thick] = (br, bg, bb, 225)

        if params["show_frontlines"]:
            briefing = load_briefing_json(ctx, str(params["briefing_json"]))
            for fl in briefing.get("frontlines", []):
                idx_a = [nid_to_idx[n] for n in fl.get("group_a", []) if n in nid_to_idx]
                idx_b = [nid_to_idx[n] for n in fl.get("group_b", []) if n in nid_to_idx]
                if not idx_a or not idx_b:
                    continue
                lut_a = np.zeros(len(ids), dtype=bool)
                lut_b = np.zeros(len(ids), dtype=bool)
                lut_a[idx_a] = True
                lut_b[idx_b] = True
                mask_a = lut_a[nation_map] & ctx.land_mask
                mask_b = lut_b[nation_map] & ctx.land_mask
                t = max(2, int(fl.get("thickness", 5)))
                side_a = mask_a & dilate_mask(mask_b, t, connectivity=8)
                side_b = mask_b & dilate_mask(mask_a, t, connectivity=8)
                halo = (dilate_mask(side_a | side_b, 3, connectivity=8)) & (~(side_a | side_b)) & ctx.land_mask
                pr, pg, pb, _ = parse_hex_color(fl.get("primary_color", "#FF3B30"))
                sr, sg, sb, _ = parse_hex_color(fl.get("secondary_color", "#FFD447"))
                layer[halo] = (pr, pg, pb, 95)
                layer[side_a] = (pr, pg, pb, 245)
                layer[side_b] = (sr, sg, sb, 245)

        return layer
