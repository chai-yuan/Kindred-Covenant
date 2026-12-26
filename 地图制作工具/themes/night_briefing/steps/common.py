"""暗夜战略态势图（night_briefing）共享配置与素材加载辅助。"""

from __future__ import annotations

from typing import Any, Dict, Optional

from PIL import Image

from engine.context import WorldContext
from engine.svg import render_svg

DEFAULT_BRIEFING_JSON = "../素材/专题/507_暗夜态势/briefing_507.json"

# 暗夜战略主题专用深色调政区色表（保留阵营辨识度，同时压暗以便金色城市灯光浮现）
NIGHT_NATION_PALETTE: Dict[str, str] = {
    # 现代国家联盟（深邃午夜蓝/皇家蓝谱系）
    "#001943": "#0E2B57",  # 联盟核心国
    "#266CE5": "#133B73",  # 海贝涟
    "#51617B": "#1A3252",  # 雾凇翎
    "#4B90FF": "#17427A",  # 缀榴宿
    "#2B4063": "#122E57",  # 络泽结
    "#0041B1": "#113975",  # 季鸢束加盟国
    # 意识国家联合体（深森绿/暗琥珀/橄榄绿谱系）
    "#BEEC44": "#2C4C1C",  # 焕曳荧
    "#FFD038": "#4C3E14",  # 茵律染
    "#254900": "#123C24",  # 茸栖森
    "#58AD00": "#0E5245",  # 规约保留地
    "#478C00": "#204422",  # 祈符雨（观察成员）
    "#356800": "#183926",  # 桦洛莎（观察成员）
    # 独立传统民族国家
    "#5E008F": "#38124D",  # 季鸢束母国（深紫）
    "#B34D22": "#4A1A12",  # 茫溪渺（暗铁锈深红）
    "#A0AABC": "#212B38",  # 凝绒簇（极地冰暗灰蓝）
}


def load_briefing_json(ctx: WorldContext, rel_path: str) -> Dict[str, Any]:
    """加载专题态势 JSON（优先读取编辑器内存草稿）。"""
    return ctx.load_external_json(rel_path)


def render_svg_icon(ctx: WorldContext, rel_path: str, target_width: int) -> Optional[Image.Image]:
    """使用无头 resvg 栅格化阵营矢量徽记。"""
    if not rel_path:
        return None
    return render_svg(ctx.resolve_path(rel_path), target_width, strict=False)
