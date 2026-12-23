"""地图制作工具核心引擎包（与 GUI 完全解耦）。"""

from .canvas import (
    BLEND_MODES,
    composite_layer,
    create_transparent_canvas,
    parse_hex_color,
    rgb_to_hex,
    save_png_lossless,
)
from .context import ProvinceGeomStats, WorldContext
from .pipeline import Pipeline, StepConfig, StepResult
from .step import BaseStep, ParamSpec, StepRegistry, register_step
from .theme import Theme, ThemeManager

__all__ = [
    "BLEND_MODES",
    "BaseStep",
    "ParamSpec",
    "Pipeline",
    "ProvinceGeomStats",
    "StepConfig",
    "StepRegistry",
    "StepResult",
    "Theme",
    "ThemeManager",
    "WorldContext",
    "composite_layer",
    "create_transparent_canvas",
    "parse_hex_color",
    "register_step",
    "rgb_to_hex",
    "save_png_lossless",
]
