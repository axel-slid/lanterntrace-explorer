#!/usr/bin/env python3
"""Build students/: data tables, NetLogo model copy and paper copy.

The guide (.docx) and notebook (.ipynb) are written by hand in students/ and
students/LanternTrace-data.ipynb; this script refreshes everything they read.
"""

from __future__ import annotations

import csv
import json
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "students"
FIELDS = ["gbif_id", "date", "longitude", "latitude", "state", "basis_of_record", "dataset_key", "license"]


def load_js(path: pathlib.Path) -> dict:
    text = path.read_text()
    return json.loads(text[text.index("{"): text.rindex("}") + 1])


def main() -> None:
    (OUT / "data").mkdir(parents=True, exist_ok=True)
    obs = load_js(ROOT / "generated" / "observations.js")
    with (OUT / "data" / "gbif_spotted_lanternfly_reports.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(FIELDS)
        for lon, lat, date, gbif_id, state, _locality, basis, dataset, license_, *_ in obs["observations"]:
            writer.writerow([gbif_id, date, lon, lat, state, basis, dataset, license_])
    (OUT / "data" / "gbif_metadata.json").write_text(json.dumps(obs["metadata"], indent=2) + "\n")

    sim = load_js(ROOT / "simulator" / "sim-data.js")
    grid = sim["grid"]
    rows, cols = grid["rows"], grid["cols"]
    layers = ["land", "host", "climate", "corridor", "urban", "elevation_barrier", "slope_barrier"]
    years = sorted(sim["annualCounts"], key=int)
    with (OUT / "data" / "grid_cells.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["cell", "row", "col", "lat_center", "lon_center", *layers, "population", "effort", "first_year",
                         *[f"reports_{y}" for y in years]])
        for c in range(rows * cols):
            i, j = divmod(c, cols)
            first = sim["firstYear"][c]
            writer.writerow([c, i, j, round(grid["south"] + (i + .5) * grid["step"], 2), round(grid["west"] + (j + .5) * grid["step"], 2),
                             *[round(sim["layers"][n][c], 5) for n in layers],
                             round(sim["population"][c], 5), round(sim["effort"][c], 5), "" if first >= 9999 else first,
                             *[sim["annualCounts"][y][c] for y in years]])

    shutil.copytree(ROOT / "netlogo", OUT / "netlogo", dirs_exist_ok=True)
    shutil.copy(ROOT / "research" / "paper" / "lanterntrace.pdf", OUT / "LanternTrace-paper.pdf")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
