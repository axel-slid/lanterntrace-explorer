#!/usr/bin/env python3
"""Improved LanternTrace models, scored on the unchanged frozen benchmark.

Two new models, both selected using first-report targets through 2023 only:

  Activity-gravity kernel (mechanistic, three fitted exponents)
      risk_i = [sum_j log(1 + reports_j,last year) exp(-alpha d_ij)]
               * suitability_i^b * population_i^g1 * observer_effort_i^g2
      Propagule pressure from actively reporting cells, times establishment
      suitability, times the chance that a new population is noticed.

  Activity hazard (statistical, five features, logistic regression)
      transport reaction-diffusion risk, activity kernel, population,
      observer effort, 45 km occupied neighbourhood.

The 2024 and 2025 outcomes are never used for selection or fitting.
"""

from __future__ import annotations

import itertools
import json
import math

import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import improve_lib as L
import literature_baselines as B

study = L.study
RESULTS = L.HERE / "results" / "improvement"

HAZARD_FEATURES = ["transport_risk", "k0.045_act", "log_pop", "log_effort", "local_45km"]
HAZARD_C = 0.08          # published OG-RDE value, not retuned
HAZARD_WEIGHT_CAP = 12.0  # published OG-RDE value, not retuned
GRAVITY_GRID = {
    "alpha": (.03, .045, .07, .1),
    "source": ("occupied", "activity"),
    "suitability_power": (0, .5, 1, 2),
    "population_power": (0, .5, 1, 2, 3),
    "effort_power": (0, .25, .5, 1),
}


def _unit(grid: np.ndarray) -> np.ndarray:
    return grid / grid.max()


def gravity_risk(origin: int, p: dict) -> np.ndarray:
    d = L.data()
    source = d.history[origin] if p["source"] == "occupied" else np.log1p(d.annual_counts[origin])
    pressure = L.kernel_sum(source, L.exp_kernel(p["alpha"]))
    suitability = np.sqrt(np.clip(d.cov["host"], 1e-3, 1) * np.clip(d.cov["climate"], 1e-3, 1))
    population = _unit(np.log1p(gaussian_filter(L.population_grid(), 1.0)))
    effort = _unit(np.log1p(L.host_effort_grid()))
    return (pressure * suitability ** p["suitability_power"]
            * (.05 + population) ** p["population_power"]
            * (.05 + effort) ** p["effort_power"])


def tune_gravity() -> tuple[dict, pd.DataFrame]:
    rows = []
    names = list(GRAVITY_GRID)
    for values in itertools.product(*GRAVITY_GRID.values()):
        p = dict(zip(names, values))
        aps = [L.score(t, gravity_risk(t - 1, p))["ap"] for t in L.INNER_TARGETS]
        rows.append({**p, "inner_mean_ap": float(np.mean(aps)), "inner_worst_ap": float(np.min(aps))})
    table = pd.DataFrame(rows).sort_values(["inner_mean_ap", "inner_worst_ap"], ascending=False).reset_index(drop=True)
    return {n: table.loc[0, n].item() if hasattr(table.loc[0, n], "item") else table.loc[0, n] for n in names}, table


def hazard_fit_predict(Xtr, ytr, years, Xte):
    weights = np.ones(len(ytr))
    for year in np.unique(years):
        m = years == year
        scale = min(HAZARD_WEIGHT_CAP, math.sqrt(max((ytr[m] == 0).sum(), 1) / max((ytr[m] == 1).sum(), 1)))
        weights[m & (ytr > 0)] = scale
    model = make_pipeline(StandardScaler(), LogisticRegression(C=HAZARD_C, max_iter=3000))
    model.fit(Xtr, ytr, logisticregression__sample_weight=weights)
    hazard_fit_predict.last_model = model
    return model.predict_proba(Xte)[:, 1]


def hazard_grid(target: int) -> np.ndarray:
    end = min(target, L.FROZEN_TRAINING_END)
    Xtr, ytr, years = L.training_set(end, HAZARD_FEATURES)
    Xte, _, _ = L.design(target, HAZARD_FEATURES)
    return L.to_grid(target, hazard_fit_predict(Xtr, ytr, years, Xte))


INTERIM_TARGET = 2026  # records through 2 August 2026 only
NEW_MODELS = ("Activity hazard", "Activity-gravity kernel", "Hazard + gravity ensemble")


def all_scores(target: int, gravity_parameters: dict, literature: dict | None = None) -> dict[str, np.ndarray]:
    d = L.data()
    origin = target - 1
    mask, _ = L.mask_and_truth(target)
    scores = {
        "Cook-2021 kernel": study.cook_2021_kernel(d.history[origin]),
        "Ruzzier-2025 transfer": study.ruzzier_2025_transfer(d, origin),
        "PoPS (published parameters)": B.pops_published_risk(origin),
        "Strombom-2024 form (published p)": B.strombom_risk(origin, B.STROMBOM_PUBLISHED),
        **{name: B.BEST_CASE[name][0](origin, p) for name, p in (literature or {}).items()},
        "Eco-RD": study.eco_rd_risk(d, origin, 12, L.eco_parameters()),
        "Covariate hazard": study.predict_ogrde(d, target, False, False, covariate_only=True,
                                                training_end_year=min(target, L.FROZEN_TRAINING_END))[0],
        "OG-RDE": study.predict_ogrde(d, target, False, False,
                                      training_end_year=min(target, L.FROZEN_TRAINING_END))[0],
        "Activity-gravity kernel": gravity_risk(origin, gravity_parameters),
        "Activity hazard": hazard_grid(target),
    }
    scores["Hazard + gravity ensemble"] = (.5 * study.percentile_grid(scores["Activity hazard"], mask)
                                           + .5 * study.percentile_grid(scores["Activity-gravity kernel"], mask))
    return scores


def paired_bootstrap(block_df: pd.DataFrame, reference: str, competitor: str, seed: int = 73491, n: int = 5000) -> dict:
    wide = block_df.pivot_table(index=["year", "block"], columns="model", values="average_precision").dropna()
    delta = (wide[reference] - wide[competitor]).rename("delta").reset_index()
    blocks = delta["block"].unique()
    rng = np.random.default_rng(seed)
    by_block = {b: delta.loc[delta.block == b, "delta"].to_numpy() for b in blocks}
    draws = np.empty(n)
    for i in range(n):
        sample = blocks[rng.integers(0, len(blocks), len(blocks))]
        draws[i] = np.concatenate([by_block[b] for b in sample]).mean()
    return {"reference": reference, "competitor": competitor,
            "mean_delta_block_ap": float(delta["delta"].mean()),
            "ci_low": float(np.quantile(draws, .025)), "ci_high": float(np.quantile(draws, .975)),
            "probability_reference_better": float((draws > 0).mean()),
            "paired_block_years": int(len(delta)), "unique_blocks": int(len(blocks))}


def pooled_bootstrap(year_cells: dict, reference: str, competitor: str, seed: int = 73491, n: int = 5000) -> dict:
    """Resample 2-degree blocks, recompute whole-domain AP per year, average the two years."""
    rng = np.random.default_rng(seed)
    blocks = np.unique(np.concatenate([v["block"] for v in year_cells.values()]))
    draws = np.empty(n)
    for i in range(n):
        sample = blocks[rng.integers(0, len(blocks), len(blocks))]
        deltas = []
        for v in year_cells.values():
            idx = np.concatenate([np.flatnonzero(v["block"] == b) for b in sample])
            y = v["y"][idx]
            if y.sum() == 0:
                continue
            deltas.append(average_precision_score(y, v[reference][idx]) - average_precision_score(y, v[competitor][idx]))
        draws[i] = np.mean(deltas)
    return {"reference": reference, "competitor": competitor,
            "ci_low": float(np.quantile(draws, .025)), "ci_high": float(np.quantile(draws, .975)),
            "probability_reference_better": float((draws > 0).mean())}


APP_MODELS = {
    "Activity-gravity kernel": "activity_gravity_kernel",
    "Activity hazard": "activity_hazard",
    "PoPS (published parameters)": "pops_2022_published",
    "PoPS form (retuned)": "pops_form_retuned",
    "Strombom-2024 form (retuned)": "strombom_2024_form",
}


def export_app_benchmark(metrics: pd.DataFrame, block_df: pd.DataFrame, year_scores: dict, comparisons: list) -> None:
    """Write generated/improved-benchmark.js, merged by the app into the frozen replay."""
    blocks = block_df[block_df.year.isin(L.FROZEN_TARGETS)]
    block_summary = study.bootstrap_summary(blocks).set_index("model")
    models = []
    for name, model_id in APP_MODELS.items():
        annual = metrics[metrics.model == name].set_index("year")
        eco = paired_bootstrap(blocks, name, "Eco-RD", n=2500)
        models.append({
            "id": model_id, "name": name,
            "metrics": {str(y): {"averagePrecision": round(float(annual.loc[y, "ap"]), 6),
                                 "recallAt5Pct": round(float(annual.loc[y, "r5"]), 6)} for y in L.FROZEN_TARGETS},
            "blockAveragePrecision": round(float(block_summary.loc[name, "block_ap_mean"]), 6),
            "blockInterval": [round(float(block_summary.loc[name, "block_ap_low"]), 6),
                              round(float(block_summary.loc[name, "block_ap_high"]), 6)],
            "ecoRdDifference": {"mean": round(eco["mean_delta_block_ap"], 6),
                                "interval": [round(eco["ci_low"], 6), round(eco["ci_high"], 6)],
                                "meaning": f"{name} minus Eco-RD within-block AP"},
        })
    years = {}
    for year in L.FROZEN_TARGETS:
        mask, _ = L.mask_and_truth(year)
        years[str(year)] = {"scores": {
            model_id: np.round(study.percentile_grid(year_scores[year][name], mask).ravel(), 4).tolist()
            for name, model_id in APP_MODELS.items()}}
    literature = [
        {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items()
         if k in ("years", "competitor", "competitor_ap", "reference_ap", "mean_delta_ap", "pooled_ci_low",
                  "pooled_ci_high", "pooled_probability_reference_better")}
        for row in comparisons if row["reference"] == "Activity-gravity kernel"
    ]
    payload = {
        "metadata": {
            "title": "Activity models and literature benchmark",
            "selection": "features, model family and parameters chosen on 2020-2023 first-report targets only",
            "targets": L.FROZEN_TARGETS,
            "source": "research/run_improvement_study.py; research/results/improvement/",
        },
        "models": models, "years": years, "kernelVersusLiterature": literature,
    }
    text = "window.LanternTraceImproved = " + json.dumps(payload, separators=(",", ":"), allow_nan=False) + ";\n"
    (L.ROOT / "generated" / "improved-benchmark.js").write_text(text)


def make_figure(metrics: pd.DataFrame, comparisons: list) -> None:
    import matplotlib.pyplot as plt
    study.set_plot_style()
    holdout = metrics[metrics.year.isin(L.FROZEN_TARGETS)].groupby("model")["ap"].mean().sort_values()
    holdout = holdout.drop(index=["Hazard + gravity ensemble", "Cook-2021 form (retuned)"], errors="ignore")
    new, published = "#176B55", "#C8553D"
    colors = [new if m in ("Activity hazard", "Activity-gravity kernel")
              else published if ("published" in m or "transfer" in m or m == "Cook-2021 kernel") else "#9AA5A0"
              for m in holdout.index]
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.5), gridspec_kw={"width_ratios": [1.15, 1]})
    axes[0].barh(holdout.index, holdout.values, color=colors)
    for y, value in enumerate(holdout.values):
        axes[0].text(value + .005, y, f"{value:.3f}", va="center", fontsize=7)
    axes[0].set_xlim(0, .62)
    axes[0].set_xlabel("Mean AP, frozen 2024-2025")
    axes[0].set_title("Annual ranking performance", loc="left")
    rows = [r for r in comparisons if r["reference"] == "Activity-gravity kernel" and r["years"] == "2024-2026"
            and r["competitor"] not in ("Cook-2021 form (retuned)",)]
    rows.sort(key=lambda r: r["mean_delta_ap"])
    for y, r in enumerate(rows):
        axes[1].plot([r["pooled_ci_low"], r["pooled_ci_high"]], [y, y], color="#333333", lw=1.2)
        axes[1].plot(r["mean_delta_ap"], y, "o", color=new, ms=4)
    axes[1].axvline(0, color="#999999", lw=.8, ls="--")
    axes[1].set_yticks(range(len(rows)), [r["competitor"] for r in rows], fontsize=7)
    axes[1].set_xlabel("Kernel AP minus competitor AP, 2024-2026\n(95% geographic-block bootstrap)")
    axes[1].set_title("Paired advantage", loc="left")
    fig.tight_layout()
    study.save_figure(fig, "fig10_literature_benchmark")


def main() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    d = L.data()
    gravity_parameters, gravity_table = tune_gravity()
    gravity_table.to_csv(RESULTS / "gravity_tuning.csv", index=False)

    literature, literature_inner = {}, {}
    for name, (risk_fn, grid) in B.BEST_CASE.items():
        literature[name], literature_inner[name] = B.tune(risk_fn, grid)

    rows, block_rows, year_cells, year_scores = [], [], {}, {}
    for target in L.INNER_TARGETS + L.FROZEN_TARGETS + [INTERIM_TARGET]:
        scores = all_scores(target, gravity_parameters, literature)
        mask, truth = L.mask_and_truth(target)
        split = "holdout" if target in L.FROZEN_TARGETS else "interim2026" if target == INTERIM_TARGET else "selection"
        for name, grid in scores.items():
            rows.append({"split": split, "year": target, "model": name,
                         "positives": int(truth[mask].sum()), "candidates": int(mask.sum()),
                         **L.score(target, grid)})
        year_scores[target] = scores
        if split != "selection":
            block_rows.extend(study.block_metrics(d, target, scores, mask, truth))
            year_cells[target] = {"block": study.spatial_block_grid()[mask], "y": truth[mask],
                                  **{name: grid[mask] for name, grid in scores.items()}}
    metrics = pd.DataFrame(rows)
    metrics.to_csv(RESULTS / "metrics.csv", index=False)
    block_df = pd.DataFrame(block_rows)
    block_df.to_csv(RESULTS / "holdout_block_metrics.csv", index=False)

    summary = (metrics.groupby(["split", "model"])[["ap", "auc", "r5"]].mean()
               .reset_index().sort_values(["split", "ap"], ascending=[True, False]))
    summary.to_csv(RESULTS / "summary.csv", index=False)

    competitors = [m for m in metrics.model.unique() if m not in NEW_MODELS]
    comparisons = []
    for label, years in (("2024-2025", L.FROZEN_TARGETS), ("2026 interim", [INTERIM_TARGET]),
                         ("2024-2026", L.FROZEN_TARGETS + [INTERIM_TARGET])):
        cells = {y: year_cells[y] for y in years}
        blocks_subset = block_df[block_df.year.isin(years)]
        mean_ap = metrics[metrics.year.isin(years)].groupby("model")["ap"].mean()
        for reference in NEW_MODELS:
            for competitor in competitors:
                row = {"years": label, **paired_bootstrap(blocks_subset, reference, competitor)}
                pooled = pooled_bootstrap(cells, reference, competitor)
                row.update({"reference_ap": float(mean_ap[reference]), "competitor_ap": float(mean_ap[competitor]),
                            "mean_delta_ap": float(mean_ap[reference] - mean_ap[competitor]),
                            "pooled_ci_low": pooled["ci_low"], "pooled_ci_high": pooled["ci_high"],
                            "pooled_probability_reference_better": pooled["probability_reference_better"]})
                comparisons.append(row)
    pd.DataFrame(comparisons).to_csv(RESULTS / "holdout_paired_comparisons.csv", index=False)

    export_app_benchmark(metrics, block_df, year_scores, comparisons)
    make_figure(metrics, comparisons)

    hazard_grid(2024)
    model = hazard_fit_predict.last_model
    coefficients = dict(zip(HAZARD_FEATURES, model[-1].coef_[0].round(4).tolist()))
    (RESULTS / "summary.json").write_text(json.dumps({
        "protocol": "selection on first-report targets 2020-2023; one frozen fit on targets 2018-2023; scored on 2024 and 2025",
        "gravityParameters": gravity_parameters,
        "literatureBestCaseParameters": literature,
        "literatureBestCaseSelectionAP": literature_inner,
        "hazardFeatures": HAZARD_FEATURES,
        "hazardStandardizedCoefficients": coefficients,
        "summary": summary.to_dict(orient="records"),
        "holdoutPairedComparisons": comparisons,
    }, indent=2) + "\n")
    print(summary.to_string(index=False))
    c = pd.DataFrame(comparisons)
    print(c[["years", "reference", "competitor", "competitor_ap", "mean_delta_ap", "pooled_ci_low", "pooled_ci_high",
             "pooled_probability_reference_better", "ci_low", "ci_high"]].round(3).to_string(index=False))
    print(gravity_parameters, coefficients)
    print(metrics[metrics.split != "selection"].pivot(index="model", columns="year", values="ap").round(3).to_string())
    print(literature, literature_inner)


if __name__ == "__main__":
    main()
