"""阵营关系与成图预设。归属只在国家表中记录一次。"""

MEMBERSHIPS = {
    "core": "核心国",
    "constituent": "加盟国",
    "member": "正式成员",
    "administered": "委员会直辖",
    "observer": "观察成员",
    "ally": "外部盟友",
}

MAP_MODES = {"nation": "国家图", "faction": "阵营图", "mixed": "国家与阵营混合图", "trade": "航道与贸易图"}


def apply_map_mode(steps, mode: str) -> None:
    """只修改管线的相关参数，仍可按普通图层逐项调节或保存主题。"""
    for step in steps:
        if step.step_type == "province_fill":
            step.params["color_mode"] = "alliance" if mode in ("faction", "trade") else "nation_tinted"
        elif step.step_type == "faction_overlay":
            step.enabled = mode != "nation"
        elif step.step_type == "routes":
            step.enabled = mode == "trade"


def faction_color(nation: dict, faction: dict) -> str:
    role = nation["membership"]
    if role == "ally":
        return nation["color"]
    return faction.get("membership_colors", {}).get(role, faction["color"])
