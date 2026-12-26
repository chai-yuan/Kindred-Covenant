"""世界地图交互可视化工作台启动入口（PySide6 桌面端，与无头构建流完全分离）。"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

TOOL_ROOT = Path(__file__).resolve().parent
if str(TOOL_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOL_ROOT))

import engine.steps  # noqa: E402, F401  注册全部内置图层算子
from engine.factions import MAP_MODES  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="亲族与共约 · 世界地图交互工作台")
    parser.add_argument(
        "--config",
        type=Path,
        default=TOOL_ROOT / "config" / "project.json",
        help="工程配置文件路径（默认 config/project.json）",
    )
    parser.add_argument("--theme", type=str, default=None, help="初始加载的主题插件 ID")
    parser.add_argument(
        "--map-mode",
        choices=MAP_MODES,
        help="启动后切换的政区方案：nation / faction / mixed / trade",
    )
    args = parser.parse_args(argv)

    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:
        print(
            "未安装 PySide6，无法启动桌面工作台。请运行 `uv sync --extra studio` 安装界面依赖，"
            "或使用 `build.py` 进行无头构建。",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    from ui.main_window import MapStudioWindow

    app = QApplication(sys.argv)
    win = MapStudioWindow(args.config, initial_theme_id=args.theme)
    if args.map_mode:
        win.apply_map_mode(args.map_mode)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
