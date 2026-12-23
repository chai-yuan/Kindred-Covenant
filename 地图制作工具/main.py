"""世界地图制作工坊启动入口：支持 PySide6 交互工作台与无头 CLI 批量渲染。"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

TOOL_ROOT = Path(__file__).resolve().parent
if str(TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOL_ROOT))

# 注册全部内置图层算子
import steps  # noqa: E402, F401
from core.canvas import save_png_lossless  # noqa: E402
from core.context import WorldContext  # noqa: E402
from core.factions import MAP_MODES, apply_map_mode  # noqa: E402
from core.pipeline import Pipeline  # noqa: E402
from core.theme import ThemeManager  # noqa: E402


def run_cli_render(
    config_path: Path,
    theme_id: str | None,
    output_path: Path | None,
    dump_steps_dir: Path | None,
    map_mode: str | None = None,
) -> int:
    ctx = WorldContext(config_path)
    tm = ThemeManager(ctx.tool_root / "themes")
    tid = theme_id or ctx.config.get("default_theme", "modern_atlas")
    theme = tm.get(tid)

    pipe = Pipeline(theme.clone_steps())
    if map_mode:
        apply_map_mode(pipe.steps, map_mode)
    print(f"[渲染] 主题: {theme.name} ({theme.id}) | 画布: {ctx.width}×{ctx.height}")

    def _log(idx: int, cfg, res) -> None:
        tag = "缓存" if res.cache_hit else f"{res.elapsed_ms:.1f} ms"
        state = "启用" if cfg.enabled else "跳过"
        print(f"  [{idx + 1:02d}] {cfg.name} ({cfg.step_type}) - {state} - {tag}")

    results = pipe.run(ctx, on_step_done=_log)
    if not results:
        print("管线为空，未输出图像。")
        return 0

    if dump_steps_dir is not None:
        dump_steps_dir.mkdir(parents=True, exist_ok=True)
        for idx, (cfg, res) in enumerate(zip(pipe.steps, results)):
            p = dump_steps_dir / f"{idx + 1:02d}_{cfg.id}.png"
            save_png_lossless(res.composite, p)
        print(f"[完成] 已导出全部 {len(results)} 步中间图至: {dump_steps_dir}")

    final_out = output_path or (ctx.tool_root / ctx.config.get("output_dir", "output") / f"world_{tid}.png")
    save_png_lossless(results[-1].composite, final_out)
    print(f"[完成] 已输出无损成品图: {final_out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="亲族与共约 · 分层世界地图制作工具")
    parser.add_argument(
        "--config",
        type=Path,
        default=TOOL_ROOT / "config" / "project.json",
        help="工程配置文件路径（默认 config/project.json）",
    )
    parser.add_argument("--theme", type=str, default=None, help="指定主题插件 ID")
    parser.add_argument("--map-mode", choices=MAP_MODES, help="政区方案：nation 国家 / faction 阵营 / mixed 混合 / trade 贸易")
    parser.add_argument("--render", action="store_true", help="无头命令行直接渲染输出 PNG")
    parser.add_argument("--out", type=Path, default=None, help="CLI 渲染输出 PNG 路径")
    parser.add_argument("--dump-steps", type=Path, default=None, help="同时导出每一步的中间合成 PNG 到指定目录")
    parser.add_argument("--list-themes", action="store_true", help="列出全部可用主题插件")
    args = parser.parse_args(argv)

    if args.list_themes:
        tm = ThemeManager(TOOL_ROOT / "themes")
        for t in tm.list_themes():
            plugin_tag = " [含自定义算子]" if t.custom_steps_file else ""
            print(f"- {t.id}: {t.name}{plugin_tag}\n    {t.description}")
        return 0

    if args.render:
        return run_cli_render(args.config, args.theme, args.out, args.dump_steps, args.map_mode)

    # 启动 PySide6 桌面可视化工作台
    from PySide6.QtWidgets import QApplication
    from ui.main_window import MapStudioWindow

    app = QApplication(sys.argv)
    win = MapStudioWindow(args.config, initial_theme_id=args.theme)
    if args.map_mode:
        win.apply_map_mode(args.map_mode)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
