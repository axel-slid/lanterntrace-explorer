#!/usr/bin/env python3
"""Export the grids the browser simulator needs (simulator/sim-data.js).

The simulator re-implements the study's equations in JavaScript. This script
also writes Python reference outputs for origin 2023 so the page can check that
its port matches the study code cell for cell.
"""

from __future__ import annotations

import json
import pathlib

import numpy as np

import improve_lib as L
import run_improvement_study as R

study, builder = L.study, L.builder
OUT = L.ROOT / "simulator" / "sim-data.js"
REFERENCE_ORIGIN = 2023


def grid(values: np.ndarray, digits: int = 5) -> list[float]:
    return [round(float(v), digits) for v in np.asarray(values, dtype=float).ravel()]


def main() -> None:
    d = L.data()
    eco = L.eco_parameters()
    gravity = json.loads((L.HERE / "results" / "improvement" / "summary.json").read_text())["gravityParameters"]
    population = R._unit(np.log1p(builder.gaussian_filter(L.population_grid(), 1.0)))
    effort = R._unit(np.log1p(L.host_effort_grid()))
    years = sorted(d.annual_counts)

    origin = REFERENCE_ORIGIN
    reference = {
        "fisher": study.physics_risk(d, origin, "fisher", 12),
        "climate": study.physics_risk(d, origin, "climate", 12),
        "transport": study.physics_risk(d, origin, "transport", 12),
        "full": study.physics_risk(d, origin, "full", 12),
        "eco_rd": study.eco_rd_risk(d, origin, 12, eco),
        "gravity": R.gravity_risk(origin, gravity),
    }
    reference_ap = {name: L.score(origin + 1, risk)["ap"] for name, risk in reference.items()}

    payload = {
        "grid": {"west": builder.WEST, "east": builder.EAST, "south": builder.SOUTH,
                 "north": builder.NORTH, "step": builder.STEP,
                 "rows": builder.SHAPE[0], "cols": builder.SHAPE[1]},
        "layers": {name: grid(d.cov[name]) for name in
                   ("land", "host", "climate", "corridor", "urban", "elevation_barrier", "slope_barrier")},
        "population": grid(population),
        "effort": grid(effort),
        "firstYear": [int(v) for v in L.first_year_grid().ravel()],
        "annualCounts": {str(y): [int(v) for v in np.asarray(d.annual_counts[y]).ravel()] for y in years},
        "ecoParameters": eco,
        "ecoNumerical": study.ECO_NUMERICAL_SETTINGS,
        "physicsFlags": study.PHYSICS,
        "gravityParameters": gravity,
        "reference": {"origin": origin, "ap": reference_ap,
                      "risk": {name: grid(risk, 7) for name, risk in reference.items()}},
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("window.SimData = " + json.dumps(payload, separators=(",", ":")) + ";\n")
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB); reference AP for {origin + 1}: "
          + ", ".join(f"{k} {v:.3f}" for k, v in reference_ap.items()))


if __name__ == "__main__":
    main()
