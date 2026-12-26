"""暗夜战略态势图：卫星夜景灯光与发光路网算子。"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from engine.context import WorldContext
from engine.routes import route_path, visible_segments
from engine.step import BaseStep, ParamSpec, register_step
from engine.steps._morph import dilate_mask

from .common import DEFAULT_BRIEFING_JSON, load_briefing_json


def _jittered_road_points(
    p0: Tuple[float, float], p1: Tuple[float, float], rng: np.random.Generator
) -> List[Tuple[float, float]]:
    """生成带轻微自然弯曲的路网折线，避免僵硬直线。"""
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 24:
        return [p0, p1]
    segs = max(2, min(6, int(dist // 30)))
    nx, ny = -dy / dist, dx / dist
    pts = [p0]
    amp = min(14.0, dist * 0.09)
    for i in range(1, segs):
        t = i / segs
        bend = math.sin(t * math.pi) * rng.uniform(-amp, amp)
        pts.append((x0 + dx * t + nx * bend, y0 + dy * t + ny * bend))
    pts.append(p1)
    return pts


@register_step
class NightCityLightsStep(BaseStep):
    step_type = "night_city_lights"
    display_name = "卫星夜景灯光与路网"
    description = "结合人口、经济指数、海岸、河网与铁道干线，程序化生成多级泛光的夜间城市群与发光干线网。"
    data_deps = frozenset({"world", "routes", "cities", "briefing"})
    param_specs = (
        ParamSpec("briefing_json", "态势配置文件", "str", DEFAULT_BRIEFING_JSON),
        ParamSpec("city_density", "城镇灯光密度", "float", 1.0, min_val=0.2, max_val=2.2, step=0.1),
        ParamSpec("road_brightness", "发光路网亮度", "float", 0.85, min_val=0.0, max_val=1.8, step=0.05),
        ParamSpec("bloom_intensity", "泛光强度", "float", 1.05, min_val=0.2, max_val=2.0, step=0.05),
        ParamSpec("seed", "城市分布种子", "int", 50712, min_val=0, max_val=99999, step=1),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        rng = np.random.default_rng(int(params["seed"]))
        briefing = load_briefing_json(ctx, str(params["briefing_json"]))
        density = float(params["city_density"])
        road_br = float(params["road_brightness"])
        bloom = float(params["bloom_intensity"])

        wide_img = Image.new("L", (ctx.width, ctx.height), 0)
        mid_img = Image.new("L", (ctx.width, ctx.height), 0)
        core_img = Image.new("L", (ctx.width, ctx.height), 0)
        road_img = Image.new("L", (ctx.width, ctx.height), 0)

        d_wide = ImageDraw.Draw(wide_img)
        d_mid = ImageDraw.Draw(mid_img)
        d_core = ImageDraw.Draw(core_img)
        d_road = ImageDraw.Draw(road_img)

        coast_band = ctx.land_mask & dilate_mask(ctx.ocean_mask, 16)
        river_band = ctx.land_mask & dilate_mask(ctx.river_mask, 10)

        nation_map, ids = ctx.get_effective_nation_map()
        nid_to_idx = {nid: i for i, nid in enumerate(ids) if nid}

        manual_hubs: Dict[str, List[Tuple[float, float, float]]] = {}
        route_hubs: Dict[str, List[Tuple[float, float, float]]] = {}
        city_list = ctx.cities if getattr(ctx, "cities", None) else briefing.get("major_cities", [])
        for mc in city_list:
            if not mc.get("enabled", True):
                continue
            pos = mc.get("pos")
            if not pos or len(pos) < 2:
                continue
            px_c, py_c = float(pos[0]), float(pos[1])
            nid = mc.get("nation_id") or ctx.nation_id_at(int(round(px_c)), int(round(py_c)))
            if nid:
                tier = mc.get("tier", "major")
                default_w = 1.85 if tier == "capital" else (1.35 if tier == "major" else 0.95)
                w = float(mc.get("light_scale", default_w))
                manual_hubs.setdefault(nid, []).append((px_c, py_c, w))

        for _, lonlat in ctx.route_data.get("nodes", {}).items():
            px, py = ctx.lonlat_to_pixel(float(lonlat[0]), float(lonlat[1]))
            ix, iy = int(round(px)) % ctx.width, int(np.clip(round(py), 0, ctx.height - 1))
            idx = int(nation_map[iy, ix])
            if idx > 0 and ctx.land_mask[iy, ix]:
                nid = ids[idx]
                route_hubs.setdefault(nid, []).append((float(ix), float(iy), 0.92))

        for nid, ndata in ctx.nations.items():
            idx = nid_to_idx.get(nid)
            if not idx:
                continue
            nmask = (nation_map == idx) & ctx.land_mask
            ys, xs = np.nonzero(nmask)
            if len(xs) < 400:
                continue

            pop = float(ndata.get("population_wan", 1000))
            econ = float(ndata.get("economy_index", 150))
            urban_score = (pop / 2000.0) * 0.5 + (econ / 260.0) * 0.5

            is_frosttuft = nid == "#A0AABC"
            is_reserve = nid == "#58AD00"

            dedup_hubs: List[Tuple[float, float, float]] = list(manual_hubs.get(nid, []))
            for hx, hy, hw in route_hubs.get(nid, []):
                if all(math.hypot(hx - ox, hy - oy) > 35 for ox, oy, _ in dedup_hubs):
                    dedup_hubs.append((hx, hy, hw))
            if not dedup_hubs:
                cx, cy = int(xs.mean()), int(ys.mean())
                if not nmask[cy, cx]:
                    pick = int(rng.integers(0, len(xs)))
                    cx, cy = int(xs[pick]), int(ys[pick])
                dedup_hubs.append((float(cx), float(cy), 1.15))

            if is_reserve:
                n_secondary = 3
                n_towns = 14
            elif is_frosttuft:
                n_secondary = 4
                n_towns = 22
            else:
                n_secondary = max(5, int(round((10 + urban_score * 20) * density)))
                n_towns = max(22, int(round((45 + urban_score * 115) * density)))

            fav_mask = nmask & (coast_band | river_band)
            fys, fxs = np.nonzero(fav_mask)

            cities: List[Tuple[float, float, float]] = list(dedup_hubs)
            for _ in range(n_secondary):
                if len(fxs) > 50 and rng.random() < 0.65:
                    p = int(rng.integers(0, len(fxs)))
                    cx, cy = float(fxs[p]), float(fys[p])
                else:
                    p = int(rng.integers(0, len(xs)))
                    cx, cy = float(xs[p]), float(ys[p])
                if all(math.hypot(cx - ox, cy - oy) > 28 for ox, oy, _ in cities):
                    weight = float(rng.uniform(0.48, 0.88) * min(1.22, 0.68 + urban_score * 0.32))
                    cities.append((cx, cy, weight))

            for cx, cy, w in cities:
                r_wide = max(4, int(round((9 + 14.5 * w) * (0.78 if is_frosttuft else 1.0))))
                r_mid = max(2, int(round(3.5 + 5.6 * w)))
                r_core = max(1, int(round(1.5 + 2.5 * w)))
                val_w = int(np.clip(105 + 88 * w, 80, 250))
                val_m = int(np.clip(145 + 82 * w, 120, 255))
                d_wide.ellipse((cx - r_wide, cy - r_wide, cx + r_wide, cy + r_wide), fill=val_w)
                d_mid.ellipse((cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid), fill=val_m)
                d_core.ellipse((cx - r_core, cy - r_core, cx + r_core, cy + r_core), fill=255)

                sprawl_n = int(round((5 if is_frosttuft else 12) * w * density))
                spread = 11.0 if is_frosttuft else (16.0 + 21.0 * w)
                for _ in range(sprawl_n):
                    ang = rng.uniform(0, 2 * math.pi)
                    rad = abs(rng.normal(0, spread))
                    sx = int(round(cx + math.cos(ang) * rad))
                    sy = int(round(cy + math.sin(ang) * rad))
                    if 0 <= sx < ctx.width and 0 <= sy < ctx.height and nmask[sy, sx]:
                        sr = 1 if rng.random() < 0.72 else 2
                        sv = int(rng.integers(120, 235))
                        d_mid.ellipse((sx - sr - 1, sy - sr - 1, sx + sr + 1, sy + sr + 1), fill=sv // 2)
                        d_core.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=sv)

            for _ in range(n_towns):
                if is_frosttuft and cities:
                    hx, hy, _ = cities[int(rng.integers(0, len(cities)))]
                    tx = int(round(hx + rng.normal(0, 14)))
                    ty = int(round(hy + rng.normal(0, 14)))
                    if not (0 <= tx < ctx.width and 0 <= ty < ctx.height and nmask[ty, tx]):
                        continue
                elif len(fxs) > 50 and rng.random() < 0.45:
                    p = int(rng.integers(0, len(fxs)))
                    tx, ty = int(fxs[p]), int(fys[p])
                else:
                    p = int(rng.integers(0, len(xs)))
                    tx, ty = int(xs[p]), int(ys[p])
                tv = int(rng.integers(70, 175))
                d_core.point((tx, ty), fill=tv)
                if rng.random() < 0.35:
                    d_mid.ellipse((tx - 1, ty - 1, tx + 1, ty + 1), fill=tv // 2)

            if road_br > 1e-4 and len(cities) >= 2 and not is_frosttuft:
                pts_arr = np.array([(c[0], c[1]) for c in cities], dtype=np.float32)
                drawn_edges = set()
                max_link = 220.0 if nid in ("#B34D22", "#5E008F", "#254900") else 175.0
                for i in range(len(cities)):
                    dists = np.hypot(pts_arr[:, 0] - pts_arr[i, 0], pts_arr[:, 1] - pts_arr[i, 1])
                    order = np.argsort(dists)[1:5]
                    for j in order:
                        j = int(j)
                        if dists[j] > max_link:
                            continue
                        key = (min(i, j), max(i, j))
                        if key in drawn_edges:
                            continue
                        t_s = np.linspace(0.0, 1.0, 12)
                        lx = np.clip(np.rint(pts_arr[i, 0] * (1 - t_s) + pts_arr[j, 0] * t_s).astype(int), 0, ctx.width - 1)
                        ly = np.clip(np.rint(pts_arr[i, 1] * (1 - t_s) + pts_arr[j, 1] * t_s).astype(int), 0, ctx.height - 1)
                        if ctx.land_mask[ly, lx].mean() < 0.72:
                            continue
                        drawn_edges.add(key)
                        poly = _jittered_road_points(
                            (float(pts_arr[i, 0]), float(pts_arr[i, 1])),
                            (float(pts_arr[j, 0]), float(pts_arr[j, 1])),
                            rng,
                        )
                        w_edge = (cities[i][2] + cities[j][2]) * 0.5
                        val = int(np.clip((68 + 62 * w_edge) * road_br, 25, 185))
                        d_road.line(poly, fill=val, width=1)
                        if w_edge > 0.95:
                            d_mid.line(poly, fill=val // 2, width=2)

        if road_br > 1e-4:
            for route in ctx.route_data.get("routes", {}).values():
                if not route.get("enabled", True):
                    continue
                kind = route.get("kind", "")
                if kind not in ("rail", "land"):
                    continue
                path = route_path(ctx, route)
                for sec in visible_segments(path, ctx.width):
                    if len(sec) < 2:
                        continue
                    pts = list(map(tuple, sec.round().astype(int).tolist()))
                    is_rail = kind == "rail"
                    val_r = int(np.clip((180 if is_rail else 120) * road_br, 40, 235))
                    d_road.line(pts, fill=val_r, width=2 if is_rail else 1)
                    d_mid.line(pts, fill=val_r // 2, width=4 if is_rail else 2)
                    if is_rail:
                        d_wide.line(pts, fill=val_r // 3, width=7)

        hw, hh = ctx.width // 2, ctx.height // 2
        wide_blur = wide_img.resize((hw, hh), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(radius=14))
        wide_arr = np.asarray(wide_blur.resize((ctx.width, ctx.height), Image.Resampling.BILINEAR), dtype=np.float32)

        mid_blur = mid_img.filter(ImageFilter.GaussianBlur(radius=4))
        mid_arr = np.asarray(mid_blur, dtype=np.float32)

        road_blur = road_img.filter(ImageFilter.GaussianBlur(radius=1))
        road_arr = np.asarray(road_img, dtype=np.float32) * 0.75 + np.asarray(road_blur, dtype=np.float32) * 0.45

        core_arr = np.asarray(core_img, dtype=np.float32)

        coastal_halo_mask = dilate_mask(ctx.land_mask, 5)
        wide_arr *= coastal_halo_mask
        mid_arr *= coastal_halo_mask
        road_arr *= ctx.land_mask
        core_arr *= ctx.land_mask

        r_ch = (wide_arr * 1.05 + mid_arr * 1.00 + road_arr * 1.00 + core_arr * 1.00) * bloom
        g_ch = (wide_arr * 0.56 + mid_arr * 0.80 + road_arr * 0.66 + core_arr * 0.96) * bloom
        b_ch = (wide_arr * 0.16 + mid_arr * 0.40 + road_arr * 0.28 + core_arr * 0.84) * bloom
        a_ch = np.maximum.reduce([wide_arr * 0.85, mid_arr * 0.95, road_arr * 0.95, core_arr]) * bloom

        out = np.empty((ctx.height, ctx.width, 4), dtype=np.uint8)
        out[:, :, 0] = np.clip(r_ch, 0, 255).astype(np.uint8)
        out[:, :, 1] = np.clip(g_ch, 0, 255).astype(np.uint8)
        out[:, :, 2] = np.clip(b_ch, 0, 255).astype(np.uint8)
        out[:, :, 3] = np.clip(a_ch, 0, 255).astype(np.uint8)
        return out
