"""无头地图构建器：负责目标清单解析、单图渲染与多目标批量构建。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from .canvas import save_png_lossless
from .context import WorldContext
from .factions import apply_map_mode
from .pipeline import Pipeline, StepConfig, StepResult
from .theme import ThemeManager


@dataclass(frozen=True)
class BuildTarget:
    """config/project.json 中声明的单个成品地图构建目标。"""

    id: str
    label: str
    theme: str
    out: str
    map_mode: Optional[str] = None


def load_targets(ctx: WorldContext) -> Dict[str, BuildTarget]:
    """从工程配置读取全部声明式成品构建目标。"""
    raw = ctx.config.get("targets", {})
    targets: Dict[str, BuildTarget] = {}
    for tid, spec in raw.items():
        targets[tid] = BuildTarget(
            id=str(tid),
            label=str(spec.get("label") or tid),
            theme=str(spec["theme"]),
            out=str(spec["out"]),
            map_mode=spec.get("map_mode"),
        )
    return targets


def render_map(
    ctx: WorldContext,
    theme_manager: ThemeManager,
    *,
    theme_id: Optional[str] = None,
    map_mode: Optional[str] = None,
    output_path: Optional[Path] = None,
    dump_steps_dir: Optional[Path] = None,
    log: Callable[[str], None] = print,
) -> Optional[Path]:
    """执行单张地图的完整渲染流水线并输出无损 PNG。"""
    tid = theme_id or ctx.config.get("default_theme", "modern_atlas")
    theme = theme_manager.get(tid)

    pipe = Pipeline(theme.clone_steps())
    if map_mode:
        apply_map_mode(pipe.steps, map_mode)

    mode_tag = f" | 模式: {map_mode}" if map_mode else ""
    log(f"[渲染] 主题: {theme.name} ({theme.id}){mode_tag} | 画布: {ctx.width}×{ctx.height}")

    def _on_step(idx: int, cfg: StepConfig, res: StepResult) -> None:
        tag = "缓存" if res.cache_hit else f"{res.elapsed_ms:.1f} ms"
        state = "启用" if cfg.enabled else "跳过"
        log(f"  [{idx + 1:02d}] {cfg.name} ({cfg.step_type}) - {state} - {tag}")

    results = pipe.run(ctx, on_step_done=_on_step)
    if not results:
        log("管线为空，未输出图像。")
        return None

    if dump_steps_dir is not None:
        dump_steps_dir.mkdir(parents=True, exist_ok=True)
        for idx, (cfg, res) in enumerate(zip(pipe.steps, results)):
            p = dump_steps_dir / f"{idx + 1:02d}_{cfg.id}.png"
            save_png_lossless(res.composite, p)
        log(f"[完成] 已导出全部 {len(results)} 步中间图至: {dump_steps_dir}")

    final_out = output_path or (ctx.tool_root / ctx.config.get("output_dir", "output") / f"world_{tid}.png")
    save_png_lossless(results[-1].composite, final_out)
    log(f"[完成] 已输出无损成品图: {final_out}")
    return final_out


def build_targets(
    config_path: Path,
    target_ids: Optional[Sequence[str]] = None,
    *,
    dump_steps_root: Optional[Path] = None,
    log: Callable[[str], None] = print,
) -> List[Path]:
    """复用同一 WorldContext 批量构建多个成品目标（底图只加载一次）。"""
    import engine.steps  # noqa: F401  确保内置算子已注册

    ctx = WorldContext(config_path)
    tm = ThemeManager(ctx.tool_root / "themes")
    all_targets = load_targets(ctx)

    chosen_ids = list(target_ids) if target_ids else list(all_targets.keys())
    if not chosen_ids:
        raise ValueError("工程配置中未定义任何构建目标（targets）")

    missing = [tid for tid in chosen_ids if tid not in all_targets]
    if missing:
        raise KeyError(f"未知构建目标: {missing}，可用目标: {sorted(all_targets)}")

    outputs: List[Path] = []
    for tid in chosen_ids:
        t = all_targets[tid]
        log(f"\n=== 目标 [{t.id}] {t.label} ===")
        out_path = ctx.resolve_path(t.out)
        dump_dir = (dump_steps_root / t.id) if dump_steps_root is not None else None
        saved = render_map(
            ctx,
            tm,
            theme_id=t.theme,
            map_mode=t.map_mode,
            output_path=out_path,
            dump_steps_dir=dump_dir,
            log=log,
        )
        if saved is not None:
            outputs.append(saved)
    return outputs
