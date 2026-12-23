"""等距圆柱投影：东经、北纬为正；经度在 ±180° 换向，画幅接缝独立于零经线。"""

from dataclasses import dataclass
import math


def format_degree(value: float, *, longitude: bool, decimals: int = 2) -> str:
    value = round(value, decimals)
    suffix = ""
    if value and not (longitude and abs(value) == 180):
        directions = "EW" if longitude else "NS"
        suffix = directions[0 if value > 0 else 1]
    return f"{abs(value):.{decimals}f}°{suffix}"


@dataclass(frozen=True)
class Geography:
    prime_meridian_x: float
    equator_y: float
    pixels_per_degree: float
    km_per_pixel: float
    axial_tilt: float

    def __post_init__(self) -> None:
        if self.pixels_per_degree <= 0 or self.km_per_pixel <= 0:
            raise ValueError("每度像素数与赤道每像素公里数必须为正数")
        if not 0 <= self.axial_tilt <= 90:
            raise ValueError("地轴倾角应在 0° 到 90° 之间")

    def pixel_to_lonlat(self, x: float, y: float) -> tuple[float, float]:
        lon = (x - self.prime_meridian_x) / self.pixels_per_degree
        lat = (self.equator_y - y) / self.pixels_per_degree
        return (lon + 180) % 360 - 180, lat

    def lonlat_to_pixel(self, lon: float, lat: float) -> tuple[float, float]:
        """返回连续像素坐标；裁掉的极区仍在画布外，不吸附至边缘。"""
        x = (self.prime_meridian_x + lon * self.pixels_per_degree) % (360 * self.pixels_per_degree)
        return x, self.equator_y - lat * self.pixels_per_degree

    def great_circle_km(self, x1: float, y1: float, x2: float, y2: float) -> float:
        """两点间的球面最短距离，跨画布接缝时也取短弧。"""
        lon1, lat1 = map(math.radians, self.pixel_to_lonlat(x1, y1))
        lon2, lat2 = map(math.radians, self.pixel_to_lonlat(x2, y2))
        a = (math.sin((lat2 - lat1) / 2) ** 2
             + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
        angle = 2 * math.asin(min(1.0, math.sqrt(max(0.0, a))))
        return math.degrees(angle) * self.pixels_per_degree * self.km_per_pixel
