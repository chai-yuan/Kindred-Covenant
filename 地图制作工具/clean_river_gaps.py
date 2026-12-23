"""用河湖两岸已有的政区色，补齐国界图和省份图中被水系挖掉的像素。"""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image


def fill_gaps(
    nations: np.ndarray, provinces: np.ndarray, land: np.ndarray, water: np.ndarray
) -> tuple[int, int]:
    """原地同步补色，返回（已填像素数，找不到岸边归属的像素数）。"""
    has_nation = nations[:, :, :3].any(axis=2)
    has_province = provinces[:, :, :3].any(axis=2)
    known = land & has_nation & has_province
    y, x = np.nonzero(land & water & ~has_nation & ~has_province)
    total = y.size

    # 每轮只从上一轮已确定的四邻域取色，两岸等速向水中推进。
    # 等距时按上、左、下、右取第一个；裁到图边，避免负下标绕到对岸。
    height, width = land.shape
    while y.size:
        ny = (y[:, None] + [-1, 0, 1, 0]).clip(0, height - 1)
        nx = (x[:, None] + [0, -1, 0, 1]).clip(0, width - 1)
        neighbors = known[ny, nx]
        ready = neighbors.any(axis=1)
        if not ready.any():
            break

        direction = neighbors[ready].argmax(axis=1)
        src = ny[ready, direction], nx[ready, direction]
        dst = y[ready], x[ready]
        # 两张图必须复制同一个像素，避免造出 JSON 中不存在的国家+省份组合。
        nations[dst] = nations[src]
        provinces[dst] = provinces[src]
        known[dst] = True
        y, x = y[~ready], x[~ready]

    return total - y.size, y.size


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir", type=Path, default=Path(__file__).resolve().parents[1] / "图片",
        help="四张原始 PNG 所在目录（默认：仓库的图片目录）",
    )
    args = parser.parse_args()
    source = args.source_dir
    output = source / "清理后"
    if output.resolve() == source.resolve():
        parser.error("输出目录不能指向原图目录")

    with (
        Image.open(source / "国界图.png") as nation_image,
        Image.open(source / "省份图.png") as province_image,
        Image.open(source / "海岸线图.png") as coast_image,
        Image.open(source / "河流与湖泊.png") as river_image,
    ):
        if not (nation_image.size == province_image.size == coast_image.size == river_image.size):
            parser.error("四张底图尺寸必须一致")
        land = np.asarray(coast_image.convert("RGB")).any(axis=2)
        water = np.asarray(river_image.convert("RGB")).any(axis=2)
        nations = np.array(nation_image.convert("RGBA"))
        provinces = np.array(province_image.convert("RGBA"))
        filled, remaining = fill_gaps(nations, provinces, land, water)

        output.mkdir(exist_ok=True)
        for image, pixels in ((nation_image, nations), (province_image, provinces)):
            path = output / Path(image.filename).name
            Image.fromarray(pixels).save(path, dpi=image.info.get("dpi"))
            print(f"已保存：{path}")

    print(f"两张图同步填补 {filled:,} 个河湖像素，保留 {remaining:,} 个无归属来源的像素。")


if __name__ == "__main__":
    main()
