"""世界地图无头构建流水线入口（零 PySide6 / GUI 依赖）。

用法示例：
  python build.py --list-targets
  python build.py --all
  python build.py --target trade_507 night_briefing_507
  python build.py --theme modern_atlas --map-mode nation --out output/custom.png
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

TOOL_ROOT = Path(__file__).resolve().parent
if str(TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOL_ROOT))

import engine.steps  # noqa: E402, F401  注册全部内置图层算子
from engine.builder import build_targets, load_targets, render_map  # noqa: E402
from engine.context import WorldContext  # noqa: E402
from engine.factions import MAP_MODES  # noqa: E402
from engine.theme import ThemeManager  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="亲族与共约 · 世界地图无头构建流水线")
    parser.add_argument(
        "--config",
        type=Path,
        default=TOOL_ROOT / "config" / "project.json",
        help="工程配置文件路径（默认 config/project.json）",
    )
    parser.add_argument("--list-targets", action="store_true", help="列出工程配置中声明的全部成品构建目标")
    parser.add_argument("--list-themes", action="store_true", help="列出全部可用主题插件")
    parser.add_argument("--all", action="store_true", help="批量构建全部声明的成品目标（底图只加载一次）")
    parser.add_argument("--target", nargs="+", metavar="ID", help="按目标 ID 构建一个或多个成品图")
    parser.add_argument("--theme", type=str, default=None, help="临时单图构建：指定主题插件 ID")
    parser.add_argument(
        "--map-mode",
        choices=MAP_MODES,
        help="临时单图构建：政区方案（nation 国家 / faction 阵营 / mixed 混合 / trade 贸易）",
    )
    parser.add_argument("--out", type=Path, default=None, help="临时单图构建：输出 PNG 路径")
    parser.add_argument("--dump-steps", type=Path, default=None, help="导出每一步的中间合成 PNG 到指定目录")
    args = parser.parse_args(argv)

    if args.list_themes:
        tm = ThemeManager(TOOL_ROOT / "themes")
        for t in tm.list_themes():
            plugin_tag = " [含自定义算子]" if t.custom_steps_file else ""
            print(f"- {t.id}: {t.name}{plugin_tag}\n    {t.description}")
        return 0

    if args.list_targets:
        ctx = WorldContext(args.config)
        targets = load_targets(ctx)
        for t in targets.values():
            mode = f" ({t.map_mode})" if t.map_mode else ""
            print(f"- {t.id}: {t.label} -> theme={t.theme}{mode}, out={t.out}")
        return 0

    if args.all or args.target:
        build_targets(
            args.config,
            target_ids=None if args.all else args.target,
            dump_steps_root=args.dump_steps,
        )
        return 0

    if args.theme or args.map_mode or args.out or args.dump_steps:
        ctx = WorldContext(args.config)
        tm = ThemeManager(ctx.tool_root / "themes")
        render_map(
            ctx,
            tm,
            theme_id=args.theme,
            map_mode=args.map_mode,
            output_path=args.out,
            dump_steps_dir=args.dump_steps,
        )
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
