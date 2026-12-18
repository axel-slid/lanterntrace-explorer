#!/usr/bin/env python3
"""Write the NetLogo model's inputs: netlogo/lanterntrace-data.txt and the basemap images.

Reads simulator/sim-data.js (made by export_simulator_data.py) so NetLogo and the
browser simulator use the same numbers. Rows run south to north, as in the study.
"""

from __future__ import annotations

import json
import pathlib

from PIL import Image, ImageDraw, ImageFont

import improve_lib as L

builder = L.builder
ROOT = L.ROOT
OUT = ROOT / "netlogo"
SCALE = 24  # basemap pixels per grid cell
CITIES = [("Philadelphia", -75.16, 39.95), ("New York", -74.01, 40.71), ("Washington", -77.04, 38.90),
          ("Boston", -71.06, 42.36), ("Pittsburgh", -80.00, 40.44), ("Baltimore", -76.61, 39.29),
          ("Albany", -73.76, 42.65), ("Buffalo", -78.88, 42.89), ("Richmond", -77.44, 37.54)]


def nl_list(values) -> str:
    return "[" + " ".join(f"{v:.6g}" if isinstance(v, float) else str(v) for v in values) + "]"


def write_data(data: dict) -> None:
    lines = []
    for name in ("land", "host", "climate", "corridor", "urban", "elevation_barrier", "slope_barrier"):
        lines += [f'"{name}"', nl_list(data["layers"][name])]
    lines += ['"population"', nl_list(data["population"]), '"effort"', nl_list(data["effort"])]
    lines += ['"firstYear"', nl_list(data["firstYear"])]
    years = sorted(data["annualCounts"], key=int)
    lines += ['"countYears"', nl_list([int(y) for y in years])]
    for year in years:
        lines += [f'"counts{year}"', nl_list(data["annualCounts"][year])]
    lines += ['"referenceAP"', nl_list([data["reference"]["ap"][k] for k in ("fisher", "climate", "transport", "full", "eco_rd", "gravity")])]
    (OUT / "lanterntrace-data.txt").write_text("\n".join(lines) + "\n")


def basemap(with_grid: bool) -> Image.Image:
    g = builder
    cols, rows = g.SHAPE[1], g.SHAPE[0]
    width, height = cols * SCALE, rows * SCALE
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    to_xy = lambda lon, lat: ((lon - g.WEST) / (g.EAST - g.WEST) * width, (g.NORTH - lat) / (g.NORTH - g.SOUTH) * height)
    if with_grid:
        for j in range(cols + 1):
            draw.line([(j * SCALE, 0), (j * SCALE, height)], fill=(255, 255, 255, 40), width=1)
        for i in range(rows + 1):
            draw.line([(0, i * SCALE), (width, i * SCALE)], fill=(255, 255, 255, 40), width=1)
    _, rings = g.load_us_state_geometry()
    for ring in rings:
        draw.line([to_xy(lon, lat) for lon, lat in ring], fill=(235, 240, 235, 210), width=2)
    font = ImageFont.truetype("/System/Library/Fonts/HelveticaNeue.ttc", 22)
    for name, lon, lat in CITIES:
        x, y = to_xy(lon, lat)
        draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill=(255, 255, 255, 255))
        draw.text((x + 7, y - 13), name, font=font, fill=(255, 255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0, 200))
    return image


def main() -> None:
    text = (ROOT / "simulator" / "sim-data.js").read_text()
    data = json.loads(text[text.index("{"): text.rindex("}") + 1])
    OUT.mkdir(exist_ok=True)
    write_data(data)
    basemap(False).save(OUT / "basemap.png")
    basemap(True).save(OUT / "basemap-grid.png")
    print(f"wrote {OUT}/lanterntrace-data.txt, basemap.png, basemap-grid.png")


if __name__ == "__main__":
    main()
