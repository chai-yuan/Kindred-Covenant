"""分层数据流执行引擎 Pipeline：从全透明画布开始逐层合成，支持声明式增量缓存与单步检查。"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import time
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from .canvas import composite_layer, create_transparent_canvas
from .context import WorldContext
from .step import BaseStep, StepRegistry


@dataclass
class StepConfig:
    """管线中单个图层节点的实例配置。"""

    id: str
    step_type: str
    name: str
    enabled: bool = True
    blend_mode: str = "normal"
    opacity: float = 1.0
    params: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.step_type,
            "name": self.name,
            "enabled": self.enabled,
            "blend_mode": self.blend_mode,
            "opacity": self.opacity,
            "params": dict(self.params),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any], index: int = 0) -> "StepConfig":
        step_type = str(data["type"])
        return cls(
            id=str(data.get("id") or f"step_{index:02d}_{step_type}"),
            step_type=step_type,
            name=str(data.get("name") or step_type),
            enabled=bool(data.get("enabled", True)),
            blend_mode=str(data.get("blend_mode", "normal")),
            opacity=float(data.get("opacity", 1.0)),
            params=dict(data.get("params") or {}),
        )


@dataclass
class StepResult:
    """单个步骤执行后的缓存记录。"""

    step_id: str
    composite: np.ndarray
    elapsed_ms: float
    cache_hit: bool
    cache_key: str


class Pipeline:
    """有向分层地图渲染管线。"""

    def __init__(self, steps: Optional[List[StepConfig]] = None) -> None:
        self.steps: List[StepConfig] = list(steps or [])
        self._cache: List[StepResult] = []
        self._isolated_cache: Dict[str, tuple[str, np.ndarray]] = {}

    def set_steps(self, steps: List[StepConfig]) -> None:
        self.steps = list(steps)

    def clear_cache(self) -> None:
        self._cache.clear()
        self._isolated_cache.clear()

    def _pipeline_snapshot(self, exclude_index: int) -> Dict[str, Dict[str, Any]]:
        """收集当前管线中其他已启用步骤的解析参数与不透明度，供图例图层联动。"""
        snapshot: Dict[str, Dict[str, Any]] = {}
        for i, other in enumerate(self.steps):
            if i == exclude_index or not other.enabled:
                continue
            impl = StepRegistry.create(other.step_type)
            snapshot[other.step_type] = {
                "params": impl.resolve_params(other.params),
                "opacity": round(float(other.opacity), 4),
            }
        return snapshot

    def _compute_cache_key(
        self,
        prev_key: str,
        ctx: WorldContext,
        cfg: StepConfig,
        step_impl: BaseStep,
        pipeline_snapshot: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> str:
        payload = {
            "prev": prev_key,
            "w": ctx.width,
            "h": ctx.height,
            "raster_v": ctx.raster_version,
            "deps": ctx.versions_for(step_impl.effective_data_deps()),
            "id": cfg.id,
            "type": cfg.step_type,
            "enabled": cfg.enabled,
            "blend": cfg.blend_mode,
            "opacity": round(float(cfg.opacity), 4),
            "params": step_impl.resolve_params(cfg.params),
        }
        if step_impl.depends_on_pipeline:
            payload["pipeline_snapshot"] = pipeline_snapshot or {}
            payload["axial_tilt"] = float(ctx.geography.axial_tilt)
            payload["km_per_pixel"] = float(ctx.geography.km_per_pixel)
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        return hashlib.sha1(raw).hexdigest()

    def run(
        self,
        ctx: WorldContext,
        up_to_index: Optional[int] = None,
        on_step_done: Optional[Callable[[int, StepConfig, StepResult], None]] = None,
    ) -> List[StepResult]:
        """从全透明底图开始执行管线至 up_to_index（含），自动跳过未变更的缓存步骤。"""
        if not self.steps:
            self._cache = []
            return []

        last_idx = len(self.steps) - 1 if up_to_index is None else min(up_to_index, len(self.steps) - 1)
        new_cache: List[StepResult] = []

        current_canvas: Optional[np.ndarray] = None
        prev_key = f"TRANSPARENT:{ctx.width}x{ctx.height}"

        for idx in range(last_idx + 1):
            cfg = self.steps[idx]
            step_impl = StepRegistry.create(cfg.step_type)
            snapshot = self._pipeline_snapshot(idx) if step_impl.depends_on_pipeline else None
            cache_key = self._compute_cache_key(prev_key, ctx, cfg, step_impl, snapshot)

            if idx < len(self._cache) and self._cache[idx].cache_key == cache_key:
                cached = self._cache[idx]
                res = StepResult(
                    step_id=cached.step_id,
                    composite=cached.composite,
                    elapsed_ms=0.0,
                    cache_hit=True,
                    cache_key=cache_key,
                )
                new_cache.append(res)
                current_canvas = cached.composite
                prev_key = cache_key
                if on_step_done:
                    on_step_done(idx, cfg, res)
                continue

            if current_canvas is None:
                current_canvas = create_transparent_canvas(ctx.width, ctx.height)

            t0 = time.perf_counter()
            if not cfg.enabled:
                out_canvas = current_canvas
            else:
                resolved = step_impl.resolve_params(cfg.params)
                if snapshot is not None:
                    ctx.active_steps = snapshot
                layer_img = step_impl.render(ctx, current_canvas, resolved)
                if step_impl.replaces_canvas:
                    out_canvas = (
                        layer_img
                        if cfg.opacity >= 0.9999 and cfg.blend_mode == "normal"
                        else composite_layer(current_canvas, layer_img, cfg.blend_mode, cfg.opacity)
                    )
                else:
                    out_canvas = composite_layer(current_canvas, layer_img, cfg.blend_mode, cfg.opacity)

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            res = StepResult(
                step_id=cfg.id,
                composite=out_canvas,
                elapsed_ms=elapsed_ms,
                cache_hit=False,
                cache_key=cache_key,
            )
            new_cache.append(res)
            current_canvas = out_canvas
            prev_key = cache_key
            if on_step_done:
                on_step_done(idx, cfg, res)

        self._cache = new_cache
        return list(new_cache)

    def render_isolated_layer(self, ctx: WorldContext, step_index: int) -> np.ndarray:
        """按需获取某一步骤独立输出的透明图层（不与此前步骤叠加），用于单层体检。"""
        if step_index < 0 or step_index >= len(self.steps):
            return create_transparent_canvas(ctx.width, ctx.height)

        cfg = self.steps[step_index]
        if not cfg.enabled:
            return create_transparent_canvas(ctx.width, ctx.height)

        step_impl = StepRegistry.create(cfg.step_type)
        if step_index == 0:
            prev_canvas = create_transparent_canvas(ctx.width, ctx.height)
            prev_key = f"TRANSPARENT:{ctx.width}x{ctx.height}"
        else:
            if len(self._cache) < step_index:
                self.run(ctx, up_to_index=step_index - 1)
            prev_canvas = self._cache[step_index - 1].composite
            prev_key = self._cache[step_index - 1].cache_key

        snapshot = self._pipeline_snapshot(step_index) if step_impl.depends_on_pipeline else None
        iso_key = self._compute_cache_key(prev_key, ctx, cfg, step_impl, snapshot)
        cached = self._isolated_cache.get(cfg.id)
        if cached and cached[0] == iso_key:
            return cached[1]

        resolved = step_impl.resolve_params(cfg.params)
        if snapshot is not None:
            ctx.active_steps = snapshot
        layer_img = step_impl.render(ctx, prev_canvas, resolved)
        self._isolated_cache.clear()
        self._isolated_cache[cfg.id] = (iso_key, layer_img)
        return layer_img
