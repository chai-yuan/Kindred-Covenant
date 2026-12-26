"""地图制作工具核心构建引擎包（零 GUI / PySide6 依赖）。"""

from .builder import BuildTarget, build_targets, load_targets, render_map
from .canvas import (
    BLEND_MODES,
    composite_layer,
    create_transparent_canvas,
    parse_hex_color,
    rgb_to_hex,
    save_png_lossless,
)
from .context import ProvinceGeomStats, WorldContext
from .fonts import get_styled_font, load_cjk_font
from .pipeline import Pipeline, StepConfig, StepResult
from .step import BaseStep, ParamSpec, StepRegistry, register_step
from .svg import render_svg
from .theme import Theme, ThemeManager

__all__ = [
    "BLEND_MODES",
    "BaseStep",
    "BuildTarget",
    "ParamSpec",
    "Pipeline",
    "ProvinceGeomStats",
    "StepConfig",
    "StepRegistry",
    "StepResult",
    "Theme",
    "ThemeManager",
    "WorldContext",
    "build_targets",
    "composite_layer",
    "create_transparent_canvas",
    "get_styled_font",
    "load_cjk_font",
    "load_targets",
    "parse_hex_color",
    "register_step",
    "render_map",
    "render_svg",
    "rgb_to_hex",
    "save_png_lossless",
]
