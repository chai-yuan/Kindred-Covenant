"""海运、铁路、陆路和非公开贸易。图上编号对应右侧动态名录。"""

import math

import numpy as np
from PIL import Image, ImageDraw

from engine.canvas import parse_hex_color
from engine.fonts import load_cjk_font
from engine.routes import KINDS, route_path, visible_segments
from engine.step import BaseStep, ParamSpec, register_step


def _stroke(draw, path, kind, color, width, halo):
    if len(path) < 2:
        return
    points = list(map(tuple, path.round().astype(int).tolist()))
    draw.line(points, fill=halo, width=width + 4, joint="curve")
    if kind in ("sea", "hidden"):
        length, period = (26, 38) if kind == "sea" else (5, 15)
        for i in range(0, len(points), period):
            draw.line(points[i:i + length], fill=color, width=width)
    else:
        draw.line(points, fill=color, width=width, joint="curve")
        if kind == "rail":
            for i in range(7, len(path)-3, 15):
                dx, dy = path[i+3] - path[i-3]
                n = np.array([-dy, dx]) * (width + 2) / max(1, math.hypot(dx, dy))
                draw.line([tuple(path[i]-n), tuple(path[i]+n)], fill=color, width=3)


def _badge(draw, point, index, font, color, paper):
    x, y = point
    draw.ellipse((x-22, y-22, x+22, y+22), fill=color, outline=paper, width=3)
    draw.text((x, y-1), f"{index:02}", fill=paper, font=font, anchor="mm")


def _legend(draw, ctx, entries, params, number_font):
    title, body = load_cjk_font("sans", 50), load_cjk_font("sans", 34)
    x, top = params["legend_x"], params["legend_y"]
    paper, ink = params["paper"], params["ink"]
    networks = dict.fromkeys(r.get("network", "private") for _, r, _ in entries)
    height = 185 + len(entries)*60 + len(networks)*85
    draw.rectangle((x, top, x+1210, top+height), fill=paper, outline=ink, width=3)
    draw.text((x+48, top+60), "航道与贸易通路", font=title, fill=ink, anchor="lm")
    draw.text((x+1160, top+60), "线路及集散点为示意", font=body, fill=ink, anchor="rm")
    y = top+122
    for network in networks:
        faction = ctx.factions.get(network)
        heading = faction["name"] if faction else "民间与非公开往来"
        draw.line((x+48, y, x+1160, y), fill=ink, width=1)
        draw.text((x+48, y+43), heading, font=body, fill=ink, anchor="lm")
        y += 85
        for i, route, color in entries:
            if route.get("network", "private") != network:
                continue
            _badge(draw, (x+70, y+18), i, number_font, color, paper)
            kind = route["kind"]
            sample = np.array([(x+115+j, y+18) for j in range(113)])
            _stroke(draw, sample, kind, color, 6, paper)
            draw.text((x+248, y+18), "暗道" if kind == "hidden" else KINDS[kind], font=body, fill=ink, anchor="lm")
            name = route["name"]
            if body.getlength(name) > 735:
                while body.getlength(name + "…") > 735:
                    name = name[:-1]
                name += "…"
            draw.text((x+425, y+18), name, font=body, fill=ink, anchor="lm")
            y += 60


@register_step
class RoutesStep(BaseStep):
    step_type = "routes"
    display_name = "航道与贸易通路"
    description = "编号与右侧名录对应。可切换到「线路」页拖动节点，或编辑 data/routes.json。"
    data_deps = frozenset({"world", "routes"})
    param_specs = (
        *(ParamSpec(f"show_{k}", label, "bool", True) for k, label in KINDS.items()),
        ParamSpec("show_nodes", "标记集散点", "bool", True),
        ParamSpec("show_numbers", "线路编号", "bool", True),
        ParamSpec("show_legend", "线路名录", "bool", True),
        ParamSpec("legend_x", "名录 X", "int", 5500, min_val=0),
        ParamSpec("legend_y", "名录 Y", "int", 850, min_val=0),
        ParamSpec("width_scale", "线宽倍率", "float", 1.0, min_val=0.4, max_val=3, step=0.1),
        ParamSpec("private_color", "民间贸易颜色", "color", "#A0441B"),
        ParamSpec("paper", "底色与描边", "color", "#F6F4EB"),
        ParamSpec("ink", "文字颜色", "color", "#24394B"),
        ParamSpec("light_lines", "浅色线条", "bool", False),
    )

    def render(self, ctx, canvas, params):
        image = Image.new("RGBA", (ctx.width, ctx.height))
        draw = ImageDraw.Draw(image)
        number_font = load_cjk_font("sans", 24)
        paper = params["paper"]
        entries, badges, nodes = [], [], {}
        for i, route in enumerate(ctx.route_data["routes"].values(), 1):
            kind = route["kind"]
            if not route.get("enabled", True) or not params["show_" + kind]:
                continue
            faction = ctx.factions.get(route.get("network"), {})
            color = faction.get("border_color", params["private_color"])
            if params["light_lines"]:
                color = faction.get("light_border_color", color)
            color = parse_hex_color(route.get("color", color))
            entries.append((i, route, color))
            width = max(1, round(params["width_scale"] * route.get("width", 6)))
            path = route_path(ctx, route)
            for section in visible_segments(path, ctx.width):
                _stroke(draw, section, kind, color, width, paper)
            if route.get("arrow") and len(path) > 10:
                end = path[-1].copy()
                delta = end - path[max(0, len(path)-35)]
                end[0] %= ctx.width
                unit = delta / max(1, np.linalg.norm(delta))
                base = end - 12 * unit
                wing = np.array([-unit[1], unit[0]]) * 15
                draw.polygon([tuple(base), tuple(base-32*unit+wing), tuple(base-32*unit-wing)], fill=color)
            for point in (path[0], path[-1]):
                nodes[round(point[0]) % ctx.width, round(point[1])] = color
            mark = path[round((len(path)-1)*route.get("badge_at", 0.5))]
            badges.append(((mark[0] % ctx.width, mark[1]), i, color))
        if params["show_nodes"]:
            for (x, y), color in nodes.items():
                draw.ellipse((x-10, y-10, x+10, y+10), outline=paper, width=3, fill=color)
                draw.ellipse((x-3, y-3, x+3, y+3), fill=paper)
        if params["show_numbers"]:
            for point, i, color in badges:
                _badge(draw, point, i, number_font, color, paper)
        if entries and params["show_legend"]:
            _legend(draw, ctx, entries, params, number_font)
        return np.asarray(image)
