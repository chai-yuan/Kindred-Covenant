"""图层算子基类 BaseStep、参数描述 ParamSpec 与全局注册表 StepRegistry。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple, Type

import numpy as np

from .context import WorldContext


@dataclass(frozen=True)
class ParamSpec:
    """声明单个图层参数的元信息，GUI 据此自动生成对应控件。"""

    name: str
    label: str
    kind: str  # "color" | "int" | "float" | "bool" | "choice" | "str"
    default: Any
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    step: Optional[float] = None
    choices: Tuple[Tuple[str, str], ...] = field(default_factory=tuple)  # ((value, display_label), ...)
    description: str = ""


class BaseStep(ABC):
    """数据流管线中单个处理步骤的抽象基类。

    默认约定：
    - `replaces_canvas = False`：render() 返回本步骤独立生成的 RGBA 透明图层，由管线按
      blend_mode 与 opacity 合成到当前画布。
    - `replaces_canvas = True`：render() 直接基于当前画布做全局滤镜/调色处理并返回新画布。
    """

    step_type: str = ""
    display_name: str = ""
    description: str = ""
    depends_on_json: bool = False
    replaces_canvas: bool = False
    param_specs: Sequence[ParamSpec] = ()

    def resolve_params(self, raw_params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """用默认值补齐缺失参数。"""
        resolved = {spec.name: spec.default for spec in self.param_specs}
        if raw_params:
            resolved.update(raw_params)
        return resolved

    @abstractmethod
    def render(
        self,
        ctx: WorldContext,
        canvas: np.ndarray,
        params: Dict[str, Any],
    ) -> np.ndarray:
        """执行本层渲染，返回 (H, W, 4) uint8 RGBA 图像。"""
        raise NotImplementedError


class StepRegistry:
    """全局步骤注册表，支持内置算子与主题插件自定义算子统一注册。"""

    _steps: Dict[str, Type[BaseStep]] = {}

    @classmethod
    def register(cls, step_cls: Type[BaseStep]) -> Type[BaseStep]:
        if not step_cls.step_type:
            raise ValueError(f"Step 类 {step_cls.__name__} 必须定义非空的 step_type")
        cls._steps[step_cls.step_type] = step_cls
        return step_cls

    @classmethod
    def get(cls, step_type: str) -> Type[BaseStep]:
        if step_type not in cls._steps:
            raise KeyError(f"未注册的图层算子类型: {step_type!r}，可用类型: {sorted(cls._steps)}")
        return cls._steps[step_type]

    @classmethod
    def create(cls, step_type: str) -> BaseStep:
        return cls.get(step_type)()

    @classmethod
    def list_types(cls) -> List[str]:
        return sorted(cls._steps.keys())

    @classmethod
    def all_classes(cls) -> Dict[str, Type[BaseStep]]:
        return dict(cls._steps)


def register_step(step_cls: Type[BaseStep]) -> Type[BaseStep]:
    """类装饰器：将 BaseStep 子类注册到全局 StepRegistry。"""
    return StepRegistry.register(step_cls)
