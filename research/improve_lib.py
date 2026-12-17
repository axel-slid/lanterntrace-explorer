#!/usr/bin/env python3
"""Shared harness for the LanternTrace model-improvement study.

Protocol (unchanged from the frozen benchmark, so numbers are comparable):
  * endpoint: first report in a previously unreported 0.2-degree U.S. land cell
  * every choice (features, model family, hyperparameters) is made on rolling
    origins with targets <= 2023 only
  * the chosen configuration is fitted once on targets 2018-2023 and scored on
    2024 and 2025 without refitting
"""

from __future__ import annotations

import csv
import functools
import importlib.util
import json
import pathlib
import sys
import zipfile

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter
from sklearn.metrics import average_precision_score, roc_auc_score

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
CACHE = ROOT / ".model-cache"

spec = importlib.util.spec_from_file_location("lt_study", HERE / "run_sota_study.py")
study = importlib.util.module_from_spec(spec)
sys.modules["lt_study"] = study
spec.loader.exec_module(study)
builder = study.builder

INNER_TARGETS = [2020, 2021, 2022, 2023]
FROZEN_TARGETS = [2024, 2025]
FIRST_TRAIN_TARGET = 2018
FROZEN_TRAINING_END = 2024  # exclusive: last training target is 2023


@functools.lru_cache(maxsize=1)
def data():
    return study.load_data()


@functools.lru_cache(maxsize=1)
def first_year_grid() -> np.ndarray:
    d = data()
    first = np.full(builder.SHAPE, 9999, dtype=int)
    for year in sorted(d.history):
        first[(d.history[year] > 0) & (first == 9999)] = year
    return first


@functools.lru_cache(maxsize=1)
def distance_matrix_km() -> np.ndarray:
    lat = builder.LAT_GRID.ravel()
    lon = builder.LON_GRID.ravel()
    dy = (lat[:, None] - lat[None, :]) * 111.0
    dx = (lon[:, None] - lon[None, :]) * 111.0 * np.cos(np.radians((lat[:, None] + lat[None, :]) / 2))
    return np.hypot(dx, dy).astype(np.float32)


CENSUS_INPUTS = {
    "co-est2024-alldata.csv": "https://www2.census.gov/programs-surveys/popest/datasets/2020-2024/counties/totals/co-est2024-alldata.csv",
    "2024_Gaz_counties_national.zip": "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_counties_national.zip",
}


@functools.lru_cache(maxsize=1)
def population_grid() -> np.ndarray:
    """County population (Census Vintage 2024) deposited at internal points."""
    for name, url in CENSUS_INPUTS.items():
        if not (CACHE / name).exists():
            builder.download(url, CACHE / name)
    totals = {}
    with (CACHE / "co-est2024-alldata.csv").open(encoding="latin1", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["SUMLEV"] == "050":
                totals[row["STATE"] + row["COUNTY"]] = float(row["POPESTIMATE2024"])
    grid = np.zeros(builder.SHAPE)
    with zipfile.ZipFile(CACHE / "2024_Gaz_counties_national.zip") as archive:
        member = next(n for n in archive.namelist() if n.endswith(".txt"))
        lines = archive.read(member).decode("utf-8-sig").splitlines()
    reader = csv.DictReader(lines, delimiter="\t")
    reader.fieldnames = [n.strip() for n in reader.fieldnames]
    for raw in reader:
        row = {k.strip(): v.strip() for k, v in raw.items()}
        pop = totals.get(row["GEOID"])
        if pop is None:
            continue
        lat, lon = float(row["INTPTLAT"]), float(row["INTPTLONG"])
        x = int((lon - builder.WEST) / builder.STEP)
        y = int((lat - builder.SOUTH) / builder.STEP)
        if 0 <= x < builder.SHAPE[1] and 0 <= y < builder.SHAPE[0]:
            grid[y, x] += pop
    return grid


@functools.lru_cache(maxsize=1)
def host_effort_grid() -> np.ndarray:
    """Raw count of citizen-science host-plant records: an observer-effort proxy."""
    payload = json.loads((CACHE / "host-vegetation-ne.json").read_text())
    grid = np.zeros(builder.SHAPE)
    for _, lon, lat, *_ in payload["records"]:
        x = int((float(lon) - builder.WEST) / builder.STEP)
        y = int((float(lat) - builder.SOUTH) / builder.STEP)
        if 0 <= x < builder.SHAPE[1] and 0 <= y < builder.SHAPE[0]:
            grid[y, x] += 1
    return grid


@functools.lru_cache(maxsize=1)
def raw_climate() -> dict[str, np.ndarray]:
    elevation, bio = builder.load_worldclim()
    out = {"elev_m": np.maximum(elevation, 0)}
    out.update(bio)
    return out


def kernel_sum(weights: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    return (kernel @ weights.ravel().astype(np.float32)).reshape(builder.SHAPE)


@functools.lru_cache(maxsize=None)
def exp_kernel(alpha: float) -> np.ndarray:
    return np.exp(-alpha * distance_matrix_km())


@functools.lru_cache(maxsize=None)
def power_kernel(scale_km: float, exponent: float) -> np.ndarray:
    return np.power(1 + distance_matrix_km() / scale_km, -exponent)


@functools.lru_cache(maxsize=None)
def base_cube(origin: int) -> np.ndarray:
    """The published 18-channel feature cube (without the reporting channel refit)."""
    return study.feature_cube(data(), origin, origin + 1)


@functools.lru_cache(maxsize=1)
def eco_parameters() -> dict[str, float]:
    import pandas as pd
    tuning = pd.read_csv(HERE / "results" / "eco_rd_tuning.csv")
    return {name: float(tuning.loc[0, name]) for name in study.ECO_PARAMETER_GRID}


@functools.lru_cache(maxsize=None)
def extended_features(origin: int) -> dict[str, np.ndarray]:
    """All candidate features at a forecast origin (uses data dated <= origin only)."""
    d = data()
    occ = d.history[origin]
    first = first_year_grid()
    cum = d.cumulative_counts[origin]
    last = d.annual_counts[origin]
    two = last + d.annual_counts.get(origin - 1, 0)
    new_cells = ((first == origin)).astype(float)
    age = np.where(occ > 0, origin - first + 1, 0).astype(float)
    cube = base_cube(origin)
    f = {name: cube[..., i] for i, name in enumerate(study.FEATURE_NAMES[:17])}

    for alpha in (0.02, 0.045, 0.1, 0.2):
        K = exp_kernel(alpha)
        f[f"k{alpha}_occ"] = np.log1p(kernel_sum(occ, K))
        f[f"k{alpha}_act"] = np.log1p(kernel_sum(np.log1p(last), K))
        f[f"k{alpha}_cum"] = np.log1p(kernel_sum(np.log1p(cum), K))
        f[f"k{alpha}_new"] = np.log1p(kernel_sum(new_cells, K))
    P = power_kernel(20.0, 2.0)
    f["pow_occ"] = np.log1p(kernel_sum(occ, P))
    f["pow_act"] = np.log1p(kernel_sum(np.log1p(last), P))
    f["pow_new"] = np.log1p(kernel_sum(new_cells, P))
    f["cook"] = study.cook_2021_kernel(occ)
    dist_km = distance_transform_edt(occ <= 0) * builder.STEP * 92
    f["log_dist"] = np.log1p(dist_km)
    f["occ_n3"] = _box(occ, 1)
    f["occ_n5"] = _box(occ, 2)
    f["act_n3"] = np.log1p(_box(last, 1))
    f["act2_n5"] = np.log1p(_box(two, 2))
    f["age_n5"] = _box(age, 2) / np.maximum(_box(occ, 2), 1e-9) * (_box(occ, 2) > 0)
    pop = population_grid()
    f["log_pop"] = np.log1p(gaussian_filter(pop, 1.0))
    f["log_pop_raw"] = np.log1p(pop)
    eff = host_effort_grid()
    f["log_effort"] = np.log1p(eff)
    f["log_effort_s"] = np.log1p(gaussian_filter(eff, 1.0))
    rc = raw_climate()
    f["elev_m"] = rc["elev_m"] / 1000
    for name in ("bio_1", "bio_3", "bio_9", "bio_19"):
        f[name] = rc[name]
    f["eco_rd"] = study.eco_rd_risk(d, origin, 12, eco_parameters())
    f["ruzzier"] = study.ruzzier_2025_transfer(d, origin)
    f["gravity"] = f["k0.045_act"] + f["log_pop"]
    return f


def _box(grid: np.ndarray, radius: int) -> np.ndarray:
    from scipy.ndimage import uniform_filter
    size = 2 * radius + 1
    return uniform_filter(grid.astype(float), size=size, mode="constant") * size * size


def mask_and_truth(target: int) -> tuple[np.ndarray, np.ndarray]:
    d = data()
    mask = study.eligible_mask(d, target - 1)
    truth = study.target_new_cells(d, target - 1, target)
    return mask, truth


def design(target: int, names: list[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    f = extended_features(target - 1)
    mask, truth = mask_and_truth(target)
    X = np.column_stack([f[n][mask] for n in names])
    return X, truth[mask], mask


def training_set(end_target_exclusive: int, names: list[str], start: int = FIRST_TRAIN_TARGET):
    xs, ys, yr = [], [], []
    for target in range(start, end_target_exclusive):
        X, y, _ = design(target, names)
        xs.append(X); ys.append(y); yr.append(np.full(len(y), target))
    return np.vstack(xs), np.concatenate(ys), np.concatenate(yr)


def score(target: int, risk: np.ndarray) -> dict:
    mask, truth = mask_and_truth(target)
    y = truth[mask]
    s = np.nan_to_num(risk[mask] if risk.shape == builder.SHAPE else risk, nan=0, posinf=1, neginf=0)
    return {
        "ap": float(average_precision_score(y, s)),
        "auc": float(roc_auc_score(y, s)),
        "r5": study.recall_at_fraction(y, s, .05),
    }


def to_grid(target: int, values: np.ndarray) -> np.ndarray:
    mask, _ = mask_and_truth(target)
    grid = np.zeros(builder.SHAPE)
    grid[mask] = values
    return grid


def evaluate(fit_predict, targets, names) -> dict:
    """fit_predict(Xtr, ytr, years_tr, Xte) -> scores for the eligible cells of the target."""
    out = {}
    for target in targets:
        end = min(target, FROZEN_TRAINING_END)
        Xtr, ytr, yrs = training_set(end, names)
        Xte, _, _ = design(target, names)
        out[target] = score(target, np.asarray(fit_predict(Xtr, ytr, yrs, Xte)))
    out["mean_ap"] = float(np.mean([out[t]["ap"] for t in targets]))
    out["mean_r5"] = float(np.mean([out[t]["r5"] for t in targets]))
    return out
