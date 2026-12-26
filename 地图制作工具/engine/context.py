"""全局世界上下文 WorldContext：管理底图素材与通用世界 JSON 数据。

核心约定：
- 省份唯一键采用复合键 "{nation_hex}+{province_hex}"，确保不同国家内出现相同省份 RGB 也不会冲突。
- 直接消费 `../素材/底图/` 下的现成底图，不包含任何临时预处理逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
from PIL import Image

from .canvas import hex_to_packed_rgb, packed_rgb_to_hex
from .factions import MEMBERSHIPS
from .geography import Geography, format_degree
from .routes import validate_routes

Image.MAX_IMAGE_PIXELS = None


@dataclass(frozen=True)
class ProvinceGeomStats:
    """单个省份在底图上的像素级几何统计信息。"""

    prov_key: str
    province_index: int
    raw_nation_hex: str
    raw_province_hex: str
    pixel_count: int
    area_km2: float
    bbox: Tuple[int, int, int, int]  # (x_min, y_min, x_max, y_max)
    centroid: Tuple[int, int]  # (cx, cy)


class WorldContext:
    """全局输入信息容器，作为所有渲染步骤共享的唯一真相源。"""

    def __init__(self, project_config_path: str | Path) -> None:
        self.project_config_path = Path(project_config_path).resolve()
        self.tool_root = self.project_config_path.parent.parent
        self.config: Dict[str, Any] = {}

        # 空间与比例尺信息
        self.width: int = 7200
        self.height: int = 3200
        self.pixels_per_degree: float = 20.0
        self.km_per_pixel: float = 4.0

        # 版本号（供 Pipeline 按声明式 data_deps 精准失效缓存）
        self.raster_version: int = 0
        self.data_version: int = 0
        self.route_version: int = 0
        self.city_version: int = 0
        self.label_version: int = 0
        self.briefing_version: int = 0

        # 栅格底图矩阵
        self.land_mask: np.ndarray = np.zeros((1, 1), dtype=bool)
        self.ocean_mask: np.ndarray = np.ones((1, 1), dtype=bool)
        self.river_mask: np.ndarray = np.zeros((1, 1), dtype=bool)
        self.nation_rgb_map: np.ndarray = np.zeros((1, 1), dtype=np.int32)
        self.province_rgb_map: np.ndarray = np.zeros((1, 1), dtype=np.int32)

        # (nation_rgb, province_rgb) 复合索引矩阵：0 表示无归属/海洋，1..N 对应唯一省份
        self.province_id_map: np.ndarray = np.zeros((1, 1), dtype=np.int32)
        self.id_to_province_key: List[str] = [""]
        self.province_key_to_id: Dict[str, int] = {}
        self.province_stats: Dict[str, ProvinceGeomStats] = {}

        # 结构化设定 JSON
        self.nations_path: Path = self.tool_root / "data" / "nations.json"
        self.provinces_path: Path = self.tool_root / "data" / "provinces.json"
        self.factions_path: Path = self.tool_root / "data" / "factions.json"
        self.routes_path: Path = self.tool_root / "data" / "routes.json"
        self.cities_path: Path = self.tool_root / "data" / "cities.json"

        self.nations: Dict[str, Dict[str, Any]] = {}
        self.provinces: Dict[str, Dict[str, Any]] = {}
        self.factions: Dict[str, Dict[str, Any]] = {}
        self.faction_meta: Dict[str, Any] = {}
        self.nation_meta: Dict[str, Any] = {}
        self.province_meta: Dict[str, Any] = {}
        self.route_data: Dict[str, Any] = {"nodes": {}, "routes": {}}
        self.cities: List[Dict[str, Any]] = []
        self.custom_labels: List[Dict[str, Any]] = []
        self.cities_meta: Dict[str, Any] = {}

        # 通用外部 JSON 内存草稿覆盖（编辑器实时预览用，与具体主题解耦）
        self._draft_json_overrides: Dict[str, Dict[str, Any]] = {}

        # 当前管线中其他已启用步骤的解析快照（供图例等汇总图层联动读取）
        self.active_steps: Dict[str, Dict[str, Any]] = {}

        # 派生缓存（随 data_version 懒计算）
        self._cached_effective_nation_version: int = -1
        self._cached_effective_nation_map: Optional[np.ndarray] = None
        self._cached_nation_id_list: List[str] = [""]
        self._cached_nation_key_to_idx: Dict[str, int] = {}
        self._cached_nation_centroids: Dict[str, Tuple[int, int]] = {}

        self.load_all()

    # ------------------------------------------------------------------
    # 路径解析与外部 JSON 读取
    # ------------------------------------------------------------------
    def resolve_path(self, rel_or_abs: str | Path) -> Path:
        p = Path(rel_or_abs)
        if p.is_absolute():
            return p
        return (self.tool_root / p).resolve()

    def load_external_json(self, rel_or_abs: str | Path) -> Dict[str, Any]:
        """读取外部专题 JSON；若编辑器存在未保存草稿，则优先返回内存草稿。"""
        path = self.resolve_path(rel_or_abs)
        override = self._draft_json_overrides.get(str(path))
        if override is not None:
            return override
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def get_or_load_draft_json(self, rel_or_abs: str | Path) -> Tuple[Optional[Path], Dict[str, Any]]:
        """供编辑器获取可原地修改的外部 JSON 内存草稿。"""
        path = self.resolve_path(rel_or_abs)
        key = str(path)
        if key in self._draft_json_overrides:
            return path, self._draft_json_overrides[key]
        if not path.exists():
            return None, {}
        data = json.loads(path.read_text(encoding="utf-8"))
        self._draft_json_overrides[key] = data
        return path, data

    def save_draft_json(self, path: Path) -> bool:
        """将指定外部 JSON 的内存草稿回写磁盘。"""
        key = str(path.resolve())
        data = self._draft_json_overrides.get(key)
        if data is None:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return True

    def clear_draft_json(self) -> None:
        self._draft_json_overrides.clear()

    def versions_for(self, deps: Iterable[str]) -> Dict[str, int]:
        """返回指定数据依赖集合对应的当前版本号字典。"""
        table = {
            "world": self.data_version,
            "routes": self.route_version,
            "cities": self.city_version,
            "labels": self.label_version,
            "briefing": self.briefing_version,
        }
        return {dep: table[dep] for dep in sorted(set(deps)) if dep in table}

    # ------------------------------------------------------------------
    # 加载与重载
    # ------------------------------------------------------------------
    def load_all(self) -> None:
        """加载工程配置、全部底图和 JSON 设定数据。"""
        with self.project_config_path.open("r", encoding="utf-8") as f:
            self.config = json.load(f)

        canvas_cfg = self.config.get("canvas", {})
        self.width = int(canvas_cfg.get("width", 7200))
        self.height = int(canvas_cfg.get("height", 3200))
        self.pixels_per_degree = float(canvas_cfg.get("pixels_per_degree", 20.0))
        self.km_per_pixel = float(canvas_cfg.get("km_per_pixel", 4.0))
        geo = self.config.get("geography", {})
        self.geography = Geography(
            prime_meridian_x=float(geo.get("prime_meridian_x", self.width / 2)),
            equator_y=self.height / 2,
            pixels_per_degree=self.pixels_per_degree,
            km_per_pixel=self.km_per_pixel,
            axial_tilt=float(geo.get("axial_tilt", 23.5)),
        )

        data_cfg = self.config.get("data", {})
        self.nations_path = self.resolve_path(data_cfg.get("nations", "data/nations.json"))
        self.factions_path = self.resolve_path(data_cfg.get("factions", "data/factions.json"))
        self.routes_path = self.resolve_path(data_cfg.get("routes", "data/routes.json"))
        self.cities_path = self.resolve_path(data_cfg.get("cities", "data/cities.json"))
        self.provinces_path = self.resolve_path(data_cfg.get("provinces", "data/provinces.json"))

        self.reload_rasters()
        self.reload_json_data()

    def _load_packed_rgb(self, path: Path) -> np.ndarray:
        if not path.exists():
            raise FileNotFoundError(f"找不到底图文件: {path}")
        img = Image.open(path).convert("RGB")
        if img.size != (self.width, self.height):
            raise ValueError(
                f"底图 {path.name} 尺寸为 {img.size}，与工程设定 {(self.width, self.height)} 不一致"
            )
        arr = np.asarray(img, dtype=np.uint8)
        return (
            (arr[:, :, 0].astype(np.int32) << 16)
            | (arr[:, :, 1].astype(np.int32) << 8)
            | arr[:, :, 2].astype(np.int32)
        )

    def reload_rasters(self) -> None:
        """重新读取所有 PNG 底图并重建 (国家RGB+省份RGB) 复合索引与几何统计。"""
        inputs = self.config.get("inputs", {})
        coast_path = self.resolve_path(inputs["coastline"])
        nation_path = self.resolve_path(inputs["nations_map"])
        prov_path = self.resolve_path(inputs["provinces_map"])
        river_path = self.resolve_path(inputs["rivers"])

        coast_rgb = self._load_packed_rgb(coast_path)
        self.nation_rgb_map = self._load_packed_rgb(nation_path)
        self.province_rgb_map = self._load_packed_rgb(prov_path)
        river_rgb = self._load_packed_rgb(river_path)

        # 非纯黑像素视为陆地 / 河流掩码
        self.land_mask = coast_rgb != 0
        self.ocean_mask = ~self.land_mask
        self.river_mask = river_rgb != 0

        # 使用 48-bit 组合键 (nation_rgb << 24 | province_rgb) 确保唯一性
        combo = (self.nation_rgb_map.astype(np.int64) << 24) | self.province_rgb_map.astype(np.int64)
        uniq_combos, inverse = np.unique(combo, return_inverse=True)
        inverse_2d = inverse.reshape((self.height, self.width)).astype(np.int32)

        # 保证 index 0 严格对应 0 (#000000+#000000)
        if len(uniq_combos) > 0 and uniq_combos[0] == 0:
            self.province_id_map = inverse_2d
            ordered_combos = uniq_combos
        else:
            self.province_id_map = inverse_2d + 1
            ordered_combos = np.concatenate(([np.int64(0)], uniq_combos))

        self.id_to_province_key = [""]
        self.province_key_to_id = {}
        self.province_stats = {}

        n_ids = len(ordered_combos)
        flat_ids = self.province_id_map.ravel()
        counts = np.bincount(flat_ids, minlength=n_ids)

        ys = np.repeat(np.arange(self.height, dtype=np.int64), self.width)
        xs = np.tile(np.arange(self.width, dtype=np.int64), self.height)
        sum_x = np.bincount(flat_ids, weights=xs, minlength=n_ids)
        sum_y = np.bincount(flat_ids, weights=ys, minlength=n_ids)

        x_min = np.full(n_ids, self.width, dtype=np.int32)
        y_min = np.full(n_ids, self.height, dtype=np.int32)
        x_max = np.full(n_ids, -1, dtype=np.int32)
        y_max = np.full(n_ids, -1, dtype=np.int32)
        xs32 = xs.astype(np.int32)
        ys32 = ys.astype(np.int32)
        np.minimum.at(x_min, flat_ids, xs32)
        np.minimum.at(y_min, flat_ids, ys32)
        np.maximum.at(x_max, flat_ids, xs32)
        np.maximum.at(y_max, flat_ids, ys32)

        px_area_km2 = self.km_per_pixel * self.km_per_pixel

        for idx in range(1, n_ids):
            c_val = int(ordered_combos[idx])
            n_rgb = (c_val >> 24) & 0xFFFFFF
            p_rgb = c_val & 0xFFFFFF
            n_hex = packed_rgb_to_hex(n_rgb)
            p_hex = packed_rgb_to_hex(p_rgb)
            prov_key = f"{n_hex}+{p_hex}"

            self.id_to_province_key.append(prov_key)
            self.province_key_to_id[prov_key] = idx

            cnt = int(counts[idx])
            cx = int(round(sum_x[idx] / cnt)) if cnt > 0 else 0
            cy = int(round(sum_y[idx] / cnt)) if cnt > 0 else 0
            self.province_stats[prov_key] = ProvinceGeomStats(
                prov_key=prov_key,
                province_index=idx,
                raw_nation_hex=n_hex,
                raw_province_hex=p_hex,
                pixel_count=cnt,
                area_km2=cnt * px_area_km2,
                bbox=(int(x_min[idx]), int(y_min[idx]), int(x_max[idx]), int(y_max[idx])),
                centroid=(cx, cy),
            )

        self.raster_version += 1
        self._cached_effective_nation_version = -1

    def reload_json_data(self) -> None:
        """检查新数据的引用后再替换当前工程，保留资料来源和版本信息。"""
        def load_table(path: Path, key: str) -> tuple[dict, dict]:
            if not path.exists():
                return {}, {}
            raw = json.loads(path.read_text(encoding="utf-8"))
            meta = raw.pop("_meta", {})
            return raw.get(key, raw), meta

        factions, faction_meta = load_table(self.factions_path, "factions")
        nations, nation_meta = load_table(self.nations_path, "nations")
        provinces, province_meta = load_table(self.provinces_path, "provinces")
        route_data = {"nodes": {}, "routes": {}}
        if self.routes_path.exists():
            route_data.update(json.loads(self.routes_path.read_text(encoding="utf-8")))
            validate_routes(route_data, factions)
        for fid, faction in factions.items():
            roles = faction.get("roles", MEMBERSHIPS)
            if not roles or any(role not in MEMBERSHIPS for role in roles):
                raise ValueError(f"阵营 {fid} 的可用身份列表无效：{roles}")
        for nid, nation in nations.items():
            fid, role = nation.get("faction"), nation.get("membership")
            if (fid or role) and (fid not in factions or role not in factions[fid].get("roles", MEMBERSHIPS)):
                raise ValueError(f"{nid} 的阵营或身份无效：{fid} / {role}")
        self.factions, self.faction_meta = factions, faction_meta
        self._draft_json_overrides.clear()
        self.route_data = route_data
        self.route_version += 1
        self.nations, self.nation_meta = nations, nation_meta
        self.provinces, self.province_meta = provinces, province_meta
        if self.cities_path.exists():
            raw_cities = json.loads(self.cities_path.read_text(encoding="utf-8"))
            self.cities_meta = dict(raw_cities.get("_meta", {}))
            self.cities = list(raw_cities.get("cities", []))
            self.custom_labels = list(raw_cities.get("custom_labels", []))
        else:
            self.cities_meta = {}
            self.cities = []
            self.custom_labels = []

        self._ensure_memory_entries()
        self.data_version += 1
        self.city_version += 1
        self.label_version += 1
        self.briefing_version += 1
        self._cached_effective_nation_version = -1

    def _ensure_memory_entries(self) -> None:
        for prov_key, st in self.province_stats.items():
            raw_nation_id = self.provinces.get(prov_key, {}).get("nation_id", st.raw_nation_hex)
            if raw_nation_id != "#000000" and raw_nation_id not in self.nations:
                self.nations[raw_nation_id] = {
                    "name": "",
                    "short_name": "",
                    "color": raw_nation_id,
                    "government": "未知",
                    "capital": "",
                    "label_pos": None,
                    "note": "由底图自动发现，尚未填写设定",
                }
            if prov_key not in self.provinces:
                self.provinces[prov_key] = {
                    "name": "",
                    "nation_id": raw_nation_id,
                    "province_color": st.raw_province_hex,
                    "terrain": "",
                    "label_pos": None,
                    "note": "疑为微区域或边界像素" if st.pixel_count < 100 else "",
                }

    def save_json_data(self) -> None:
        """将当前内存中的国家与省份设定整齐地回写到 JSON 文件。"""
        self.nations_path.parent.mkdir(parents=True, exist_ok=True)
        self.provinces_path.parent.mkdir(parents=True, exist_ok=True)

        nations_payload = {
            "_meta": self.nation_meta,
            "nations": self.nations,
        }
        provinces_payload = {
            "_meta": self.province_meta,
            "provinces": self.provinces,
        }

        with self.nations_path.open("w", encoding="utf-8") as f:
            json.dump(nations_payload, f, ensure_ascii=False, indent=2)
        with self.provinces_path.open("w", encoding="utf-8") as f:
            json.dump(provinces_payload, f, ensure_ascii=False, indent=2)

    def save_factions_data(self) -> None:
        """将当前内存中的阵营设定整齐回写到 factions.json。"""
        self.factions_path.parent.mkdir(parents=True, exist_ok=True)
        payload: Dict[str, Any] = {}
        if self.faction_meta:
            payload["_meta"] = self.faction_meta
        payload["factions"] = self.factions
        with self.factions_path.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def save_cities_data(self) -> None:
        """将当前内存中的城市与自定义文字标注回写到 cities.json。"""
        self.cities_path.parent.mkdir(parents=True, exist_ok=True)
        payload: Dict[str, Any] = {}
        if self.cities_meta:
            payload["_meta"] = self.cities_meta
        payload["cities"] = self.cities
        payload["custom_labels"] = self.custom_labels
        with self.cities_path.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    def mark_data_modified(self) -> None:
        """通知系统世界设定数据已更新，促使依赖 world/cities/labels 的管线步骤重算。"""
        self.data_version += 1
        self.city_version += 1
        self.label_version += 1
        self._cached_effective_nation_version = -1

    def mark_cities_modified(self) -> None:
        """仅城市数据变化：只使依赖 cities 的图层失效。"""
        self.city_version += 1

    def mark_labels_modified(self) -> None:
        """仅文字标注变化：只使依赖 labels 的图层失效。"""
        self.label_version += 1

    def mark_briefing_modified(self) -> None:
        """仅专题态势草稿变化：只使依赖 briefing 的图层失效。"""
        self.briefing_version += 1

    # ------------------------------------------------------------------
    # 派生映射：考虑 JSON 归属覆盖后的有效国家索引矩阵
    # ------------------------------------------------------------------
    def _rebuild_effective_nation_cache(self) -> None:
        nation_ids_sorted = sorted(self.nations.keys())
        self._cached_nation_id_list = [""] + nation_ids_sorted
        self._cached_nation_key_to_idx = {nid: i + 1 for i, nid in enumerate(nation_ids_sorted)}

        n_provs = len(self.id_to_province_key)
        lut = np.zeros(n_provs, dtype=np.int32)

        acc_x: Dict[str, float] = {}
        acc_y: Dict[str, float] = {}
        acc_w: Dict[str, int] = {}

        for pid in range(1, n_provs):
            prov_key = self.id_to_province_key[pid]
            pdata = self.provinces.get(prov_key, {})
            st = self.province_stats[prov_key]
            nid = pdata.get("nation_id", st.raw_nation_hex)
            n_idx = self._cached_nation_key_to_idx.get(nid, 0)
            lut[pid] = n_idx
            if nid and n_idx > 0 and st.pixel_count > 0:
                acc_x[nid] = acc_x.get(nid, 0.0) + st.centroid[0] * st.pixel_count
                acc_y[nid] = acc_y.get(nid, 0.0) + st.centroid[1] * st.pixel_count
                acc_w[nid] = acc_w.get(nid, 0) + st.pixel_count

        self._cached_effective_nation_map = lut[self.province_id_map]
        self._cached_nation_centroids = {
            nid: (int(round(acc_x[nid] / acc_w[nid])), int(round(acc_y[nid] / acc_w[nid])))
            for nid in acc_w
            if acc_w[nid] > 0
        }
        self._cached_effective_nation_version = self.data_version

    def get_effective_nation_map(self) -> Tuple[np.ndarray, List[str]]:
        """返回结合 JSON 归属修改后的国家索引矩阵 (H, W) int32 与索引->nation_id 列表。"""
        if (
            self._cached_effective_nation_map is None
            or self._cached_effective_nation_version != self.data_version
        ):
            self._rebuild_effective_nation_cache()
        assert self._cached_effective_nation_map is not None
        return self._cached_effective_nation_map, self._cached_nation_id_list

    def get_nation_centroid(self, nation_id: str) -> Optional[Tuple[int, int]]:
        """获取国家标注锚点：优先使用 nations.json 中的 label_pos，否则用像素质心。"""
        ndata = self.nations.get(nation_id)
        if ndata and isinstance(ndata.get("label_pos"), (list, tuple)) and len(ndata["label_pos"]) == 2:
            return (int(ndata["label_pos"][0]), int(ndata["label_pos"][1]))
        return self.nation_center(nation_id)

    def nation_center(self, nation_id: str) -> Optional[Tuple[int, int]]:
        """有效领土质心，不受文字位置调整影响。"""
        if self._cached_effective_nation_version != self.data_version:
            self._rebuild_effective_nation_cache()
        return self._cached_nation_centroids.get(nation_id)

    def get_province_label_pos(self, prov_key: str) -> Optional[Tuple[int, int]]:
        """获取省份标注锚点：优先使用 provinces.json 中的 label_pos，否则用几何质心。"""
        pdata = self.provinces.get(prov_key)
        if pdata and isinstance(pdata.get("label_pos"), (list, tuple)) and len(pdata["label_pos"]) == 2:
            return (int(pdata["label_pos"][0]), int(pdata["label_pos"][1]))
        st = self.province_stats.get(prov_key)
        return st.centroid if st else None

    # ------------------------------------------------------------------
    # 坐标换算与像素查询
    # ------------------------------------------------------------------
    def pixel_to_lonlat(self, x: int, y: int) -> Tuple[float, float]:
        return self.geography.pixel_to_lonlat(x, y)

    def lonlat_to_pixel(self, lon: float, lat: float) -> Tuple[float, float]:
        return self.geography.lonlat_to_pixel(lon, lat)

    def format_lonlat(self, x: int, y: int) -> str:
        lon, lat = self.pixel_to_lonlat(x, y)
        return f"{format_degree(lon, longitude=True)}, {format_degree(lat, longitude=False)}"

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def province_key_at(self, x: int, y: int) -> Optional[str]:
        if not self.in_bounds(x, y):
            return None
        pid = int(self.province_id_map[y, x])
        if pid <= 0:
            return None
        return self.id_to_province_key[pid]

    def nation_id_at(self, x: int, y: int) -> Optional[str]:
        pkey = self.province_key_at(x, y)
        if not pkey:
            return None
        pdata = self.provinces.get(pkey)
        if pdata and pdata.get("nation_id"):
            return str(pdata["nation_id"])
        st = self.province_stats.get(pkey)
        return st.raw_nation_hex if st else None

    def get_province_mask(self, prov_key: str) -> Optional[np.ndarray]:
        pid = self.province_key_to_id.get(prov_key)
        if not pid:
            return None
        return self.province_id_map == pid

    def get_packed_color_for_nation(self, nation_id: str) -> int:
        ndata = self.nations.get(nation_id, {})
        color_hex = ndata.get("color") or nation_id
        if isinstance(color_hex, str) and color_hex.startswith("#"):
            return hex_to_packed_rgb(color_hex)
        return 0xCCCCCC
