"""内置图层算子包：导入此包即自动向 StepRegistry 注册全部标准算子。"""

from .borders import CoastlineBorderStep, NationBorderStep, ProvinceBorderStep
from .faction_overlay import FactionOverlayStep
from .graticule import GraticuleStep
from .labels import LabelsStep
from .land_fill import LandFillStep
from .ocean_fill import OceanFillStep
from .province_fill import ProvinceFillStep
from .rivers import RiversStep
from .routes import RoutesStep

__all__ = [
    "CoastlineBorderStep",
    "FactionOverlayStep",
    "GraticuleStep",
    "LabelsStep",
    "LandFillStep",
    "NationBorderStep",
    "OceanFillStep",
    "ProvinceBorderStep",
    "ProvinceFillStep",
    "RiversStep",
    "RoutesStep",
]
