"""主题插件管理器 ThemeManager：动态扫描 themes/ 目录加载风格配置与自定义算子（单文件或子包）。"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import json
from pathlib import Path
import sys
from typing import Dict, List, Optional

from .pipeline import StepConfig


@dataclass
class Theme:
    """单个地图风格主题插件。"""

    id: str
    name: str
    description: str
    theme_dir: Path
    steps: List[StepConfig]
    custom_steps_file: Optional[Path] = None

    def clone_steps(self) -> List[StepConfig]:
        return [StepConfig.from_dict(s.to_dict(), i) for i, s in enumerate(self.steps)]


class ThemeManager:
    """扫描并加载 themes/<theme_id>/ 下的主题插件。"""

    def __init__(self, themes_root: str | Path) -> None:
        self.themes_root = Path(themes_root).resolve()
        self.themes: Dict[str, Theme] = {}
        self._loaded_modules: set[str] = set()
        self.discover_themes()

    def discover_themes(self) -> Dict[str, Theme]:
        """扫描主题目录，自动加载各主题可选的 steps/ 子包或 custom_steps.py 及 theme.json。"""
        self.themes.clear()
        if not self.themes_root.exists():
            return self.themes

        for subdir in sorted(self.themes_root.iterdir()):
            if not subdir.is_dir() or subdir.name.startswith((".", "_")):
                continue
            manifest = subdir / "theme.json"
            if not manifest.exists():
                continue

            custom_source: Optional[Path] = None
            steps_pkg_init = subdir / "steps" / "__init__.py"
            custom_py = subdir / "custom_steps.py"
            if steps_pkg_init.exists():
                self._load_custom_steps_package(subdir.name, steps_pkg_init)
                custom_source = steps_pkg_init.parent
            elif custom_py.exists():
                self._load_custom_steps_module(subdir.name, custom_py)
                custom_source = custom_py

            with manifest.open("r", encoding="utf-8") as f:
                data = json.load(f)

            theme_id = str(data.get("id") or subdir.name)
            steps = [StepConfig.from_dict(s, i) for i, s in enumerate(data.get("steps", []))]
            self.themes[theme_id] = Theme(
                id=theme_id,
                name=str(data.get("name") or theme_id),
                description=str(data.get("description") or ""),
                theme_dir=subdir,
                steps=steps,
                custom_steps_file=custom_source,
            )
        return self.themes

    def _load_custom_steps_package(self, theme_folder: str, init_path: Path) -> None:
        pkg_name = f"map_theme_plugin_{theme_folder}_steps"
        if pkg_name in self._loaded_modules:
            return
        spec = importlib.util.spec_from_file_location(
            pkg_name,
            init_path,
            submodule_search_locations=[str(init_path.parent)],
        )
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            sys.modules[pkg_name] = module
            spec.loader.exec_module(module)
            self._loaded_modules.add(pkg_name)

    def _load_custom_steps_module(self, theme_folder: str, module_path: Path) -> None:
        mod_name = f"map_theme_plugin_{theme_folder}_custom_steps"
        if mod_name in self._loaded_modules:
            return
        spec = importlib.util.spec_from_file_location(mod_name, module_path)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
            self._loaded_modules.add(mod_name)

    def list_themes(self) -> List[Theme]:
        return list(self.themes.values())

    def get(self, theme_id: str) -> Theme:
        if theme_id not in self.themes:
            raise KeyError(f"找不到主题 {theme_id!r}，可用主题: {sorted(self.themes)}")
        return self.themes[theme_id]

    def save_theme_steps(self, theme_id: str, steps: List[StepConfig]) -> Path:
        """将当前在界面调好的参数保存回对应主题的 theme.json。"""
        theme = self.get(theme_id)
        manifest = theme.theme_dir / "theme.json"
        with manifest.open("r", encoding="utf-8") as f:
            data = json.load(f)
        data["steps"] = [s.to_dict() for s in steps]
        with manifest.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        theme.steps = [StepConfig.from_dict(s.to_dict(), i) for i, s in enumerate(steps)]
        return manifest
