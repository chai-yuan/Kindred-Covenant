"""航道与贸易通路的通用几何。数据使用经纬度，预览与制图共用同一条轨迹。"""

import json
import math
from pathlib import Path

import numpy as np

from .canvas import parse_hex_color


KINDS = {"sea": "海运", "rail": "铁路", "land": "陆路", "hidden": "非公开通路"}


def validate_routes(data, factions):
    def check_point(point):
        if isinstance(point, str):
            point = data["nodes"][point]
        lon, lat = point
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("经纬度超出范围")

    for key, route in data["routes"].items():
        try:
            if route["kind"] not in KINDS or not route["name"] or len(route["points"]) < 2:
                raise ValueError("需要名称、有效的线路类型和至少两个节点")
            if route.get("network", "private") not in (*factions, "private"):
                raise ValueError("未知所属网络")
            if not 0 <= route.get("badge_at", 0.5) <= 1 or not 1 <= route.get("width", 6) <= 40:
                raise ValueError("编号位置须在 0 到 1 之间，线宽须在 1 到 40 之间")
            if "color" in route:
                parse_hex_color(route["color"])
            for point in route["points"]:
                check_point(point)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"线路 {key} 数据有误：{exc}") from exc


def save_routes(path: Path, data: dict):
    """将每条线路的点列放在同一行，方便直接改 JSON。"""
    def format_value(value, level=0):
        if not isinstance(value, dict) or not value:
            return json.dumps(value, ensure_ascii=False, allow_nan=False)
        indent = "  " * level
        rows = [f"{indent}  {json.dumps(k, ensure_ascii=False)}: {format_value(v, level + 1)}"
                for k, v in value.items()]
        return "{\n" + ",\n".join(rows) + "\n" + indent + "}"

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(format_value(data) + "\n", encoding="utf-8")
    tmp.replace(path)


def control_points(ctx, route):
    nodes = ctx.route_data["nodes"]
    return [ctx.lonlat_to_pixel(*(nodes[p] if isinstance(p, str) else p)) for p in route["points"]]


def trace(points, width, smooth=True, pins=()):
    """按约 1px 等弧长采样。局部圆角避免远端节点牵动窄水道，横向接缝取短路。"""
    pts = np.asarray(points, dtype=float).copy()
    for i in range(1, len(pts)):
        pts[i, 0] += round((pts[i-1, 0] - pts[i, 0]) / width) * width
    pinned = {tuple(pts[i]) for i in pins}
    pts = pts[np.r_[True, np.any(np.diff(pts, axis=0), axis=1)]]
    if len(pts) == 1:
        return pts
    if smooth:
        path = [pts[0]]
        t = np.linspace(0, 1, 17)[:, None]
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            if tuple(b) in pinned:
                path.append(b)
                continue
            left, right = math.dist(a, b), math.dist(b, c)
            radius = min(left, right) * 0.35
            start = b + (a - b) * radius / left
            end = b + (c - b) * radius / right
            path.extend((1-t)**2 * start + 2*t*(1-t)*b + t**2 * end)
        pts = np.array([*path, pts[-1]])
    distances = np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]
    samples = np.linspace(0, distances[-1], math.ceil(distances[-1]) + 1)
    return np.column_stack([np.interp(samples, distances, axis) for axis in pts.T])


def route_path(ctx, route, points=None):
    pins = [i for i, point in enumerate(route["points"]) if isinstance(point, str)]
    return trace(points if points is not None else control_points(ctx, route),
                 ctx.width, route.get("smooth", True), pins)


def visible_segments(path, width):
    """在画布左右边缘断开，避免越界航线横穿整幅地图。"""
    wrapped = path.copy()
    wrapped[:, 0] %= width
    cuts = np.flatnonzero(np.abs(np.diff(wrapped[:, 0])) > width / 2) + 1
    return np.split(wrapped, cuts)
