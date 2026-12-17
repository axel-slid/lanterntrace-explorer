#!/usr/bin/env python3
"""Geographic transfer check on the widened domain (35-47N, 90-68W).

Parameters are NOT refitted: every model uses the values selected on the
original domain's 2020-2023 targets (results/improvement/summary.json). The
wider domain adds the Ohio and southern fronts, which no selection step saw.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score

import improve_lib as L
import run_dar_study as dar

dar.apply_domain(L.builder)
dar.model_all_land(L.builder)

import literature_baselines as B  # noqa: E402
import run_improvement_study as R  # noqa: E402

study = L.study
TARGETS = [2024, 2025, 2026]


def main() -> None:
    frozen = json.loads((R.RESULTS / "summary.json").read_text())
    d = L.data()
    land = d.cov["land"]
    us = dar.us_mask(L.builder) & (land > .5)
    hosts, _ = dar.host_layers(L.builder, land, d.cov)
    d.cov["host"] = hosts["measured"]

    blob = json.loads(dar.EXPANDED_HOSTS.read_text())
    effort = np.zeros(L.builder.SHAPE)
    for taxon in blob["taxa"]:
        if taxon["tier"] != "measured":
            continue
        for lon, lat in taxon["points"]:
            x = int((lon - L.builder.WEST) / L.builder.STEP)
            y = int((lat - L.builder.SOUTH) / L.builder.STEP)
            if 0 <= x < L.builder.SHAPE[1] and 0 <= y < L.builder.SHAPE[0]:
                effort[y, x] += 1
    L.host_effort_grid = lambda: effort

    lit = frozen["literatureBestCaseParameters"]
    rows, cells = [], {}
    for target in TARGETS:
        origin = target - 1
        mask = study.eligible_mask(d, origin) & us
        y = study.target_new_cells(d, origin, target)[mask]
        scores = {
            "Activity-gravity kernel": R.gravity_risk(origin, frozen["gravityParameters"]),
            "Cook-2021 kernel": study.cook_2021_kernel(d.history[origin]),
            "PoPS (published parameters)": B.pops_published_risk(origin),
            "Strombom-2024 form (published p)": B.strombom_risk(origin, B.STROMBOM_PUBLISHED),
            **{name: B.BEST_CASE[name][0](origin, p) for name, p in lit.items() if "Cook" not in name},
        }
        cells[target] = {"y": y, "block": study.spatial_block_grid()[mask]}
        for name, grid in scores.items():
            s = np.nan_to_num(grid[mask])
            cells[target][name] = s
            rows.append({"year": target, "model": name, "positives": int(y.sum()), "candidates": int(mask.sum()),
                         "ap": float(average_precision_score(y, s)), "r5": study.recall_at_fraction(y, s, .05)})
    metrics = pd.DataFrame(rows)
    out = R.RESULTS / "wide_domain"
    out.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(out / "metrics.csv", index=False)
    print(metrics.pivot(index="model", columns="year", values="ap").round(3).to_string())
    print(metrics.groupby("year")[["positives", "candidates"]].first().to_string())
    comparisons = []
    for label, years in (("2024-2025", [2024, 2025]), ("2024-2026", TARGETS)):
        mean_ap = metrics[metrics.year.isin(years)].groupby("model")["ap"].mean()
        for competitor in mean_ap.index:
            if competitor == "Activity-gravity kernel":
                continue
            b = R.pooled_bootstrap({y: cells[y] for y in years}, "Activity-gravity kernel", competitor)
            comparisons.append({"years": label, "competitor": competitor, "competitor_ap": float(mean_ap[competitor]),
                                "kernel_ap": float(mean_ap["Activity-gravity kernel"]),
                                "delta": float(mean_ap["Activity-gravity kernel"] - mean_ap[competitor]),
                                "ci_low": b["ci_low"], "ci_high": b["ci_high"],
                                "probability_better": b["probability_reference_better"]})
    table = pd.DataFrame(comparisons)
    table.to_csv(out / "paired_comparisons.csv", index=False)
    print(table.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
