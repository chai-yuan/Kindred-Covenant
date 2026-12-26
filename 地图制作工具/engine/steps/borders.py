"""像素精确边界图层：海岸线、国界线、省界线（独立算子，可任意排序和调色）。"""

from __future__ import annotations

from typing import Any, Dict

import numpy as np

from engine.canvas import create_transparent_canvas, parse_hex_color
from engine.context import WorldContext
from engine.step import BaseStep, ParamSpec, register_step
from ._morph import dilate_mask, erode_mask, extract_id_boundaries


@register_step
class CoastlineBorderStep(BaseStep):
    step_type = "coastline_border"
    display_name = "海岸线描边"
    description = "提取海陆交界像素轮廓，支持内描边、外描边或双侧居中描边。"
    data_deps = frozenset()
    param_specs = (
        ParamSpec("color", "海岸线颜色", "color", "#3A5A70"),
        ParamSpec("thickness", "线宽(px)", "int", 1, min_val=1, max_val=8, step=1),
        ParamSpec(
            "placement",
            "描边位置",
            "choice",
            "outer",
            choices=(
                ("outer", "海侧外描边（不吃陆地）"),
                ("inner", "陆侧内描边"),
                ("center", "海陆双侧居中"),
            ),
        ),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        layer = create_transparent_canvas(ctx.width, ctx.height)
        thickness = max(1, int(params["thickness"]))
        placement = params["placement"]

        if placement == "outer":
            edge = dilate_mask(ctx.land_mask, thickness, connectivity=8) & ctx.ocean_mask
        elif placement == "inner":
            edge = ctx.land_mask & (~erode_mask(ctx.land_mask, thickness, connectivity=4))
        else:
            r_out = max(1, (thickness + 1) // 2)
            r_in = max(1, thickness // 2)
            outer = dilate_mask(ctx.land_mask, r_out, connectivity=8) & ctx.ocean_mask
            inner = ctx.land_mask & (~erode_mask(ctx.land_mask, r_in, connectivity=4))
            edge = outer | inner

        r, g, b, a = parse_hex_color(params["color"])
        layer[edge] = (r, g, b, a)
        return layer


@register_step
class ProvinceBorderStep(BaseStep):
    step_type = "province_border"
    display_name = "省界线"
    description = "提取同一国家内部不同省份之间的像素级省界，支持虚线样式。"
    data_deps = frozenset({"world"})
    param_specs = (
        ParamSpec("color", "省界颜色", "color", "#4A4A4A"),
        ParamSpec("thickness", "线宽(px)", "int", 1, min_val=1, max_val=5, step=1),
        ParamSpec("internal_only", "仅绘制国内省界（避让国界）", "bool", True),
        ParamSpec("dashed", "像素虚线样式", "bool", False),
        ParamSpec("dash_period", "虚线周期(px)", "int", 6, min_val=2, max_val=20, step=1),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        layer = create_transparent_canvas(ctx.width, ctx.height)
        prov_edge = extract_id_boundaries(ctx.province_id_map, ignore_zero=True, both_sides=False)

        if params["internal_only"]:
            nation_map, _ = ctx.get_effective_nation_map()
            nation_edge = extract_id_boundaries(nation_map, ignore_zero=True, both_sides=True)
            prov_edge &= ~nation_edge

        thickness = int(params["thickness"])
        if thickness > 1:
            prov_edge = dilate_mask(prov_edge, thickness - 1, connectivity=4)

        if params["dashed"]:
            period = max(2, int(params["dash_period"]))
            half = max(1, period // 2)
            ys = np.arange(ctx.height, dtype=np.int32).reshape(-1, 1)
            xs = np.arange(ctx.width, dtype=np.int32).reshape(1, -1)
            dash_mask = ((xs + ys) % period) < half
            prov_edge &= dash_mask

        prov_edge &= ctx.land_mask
        r, g, b, a = parse_hex_color(params["color"])
        layer[prov_edge] = (r, g, b, a)
        return layer


@register_step
class NationBorderStep(BaseStep):
    step_type = "nation_border"
    display_name = "国界线"
    description = "基于 JSON 有效归属提取精确国界线（修改省份归属后国界自动重算）。"
    data_deps = frozenset({"world"})
    param_specs = (
        ParamSpec("color", "国界颜色", "color", "#1E1E22"),
        ParamSpec("thickness", "线宽(px)", "int", 2, min_val=1, max_val=10, step=1),
        ParamSpec("include_unclaimed", "包含与无主地的边界", "bool", True),
    )

    def render(self, ctx: WorldContext, canvas: np.ndarray, params: Dict[str, Any]) -> np.ndarray:
        layer = create_transparent_canvas(ctx.width, ctx.height)
        nation_map, _ = ctx.get_effective_nation_map()

        if params["include_unclaimed"]:
            # 把无主陆地与有归属国家之间的边界也纳入，但排除海洋
            edge = extract_id_boundaries(nation_map, ignore_zero=False, both_sides=False)
            edge &= ctx.land_mask
        else:
            edge = extract_id_boundaries(nation_map, ignore_zero=True, both_sides=False)

        thickness = int(params["thickness"])
        if thickness > 1:
            edge = dilate_mask(edge, thickness - 1, connectivity=8)

        edge &= ctx.land_mask
        r, g, b, a = parse_hex_color(params["color"])
        layer[edge] = (r, g, b, a)
        return layer
