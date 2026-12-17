#!/usr/bin/env python3
"""Literature-form comparators, each given its best case.

Every model keeps the functional form of the cited paper but has its free
parameters re-fitted on this benchmark's 2020-2023 first-report targets, the
same data used to select the new models. "Published" variants keep the cited
values. None is a numerical replication of the original study.
"""

from __future__ import annotations

import functools
import itertools

import numpy as np
from scipy.ndimage import gaussian_filter, uniform_filter

import improve_lib as L

study = L.study


def tune(risk_fn, grid: dict) -> tuple[dict, float]:
    best, best_ap = None, -1.0
    for values in itertools.product(*grid.values()):
        p = dict(zip(grid, values))
        ap = float(np.mean([L.score(t, risk_fn(t - 1, p))["ap"] for t in L.INNER_TARGETS]))
        if ap > best_ap:
            best, best_ap = p, ap
    return best, best_ap


# Cook et al. 2021: SpatialProx = 1 - prod(1 - exp(-alpha d)).
COOK_GRID = {"alpha": (.01, .02, .03, .045, .06, .08, .1, .15, .2)}


def cook_risk(origin: int, p: dict) -> np.ndarray:
    return study.cook_2021_kernel(L.data().history[origin], p["alpha"])


# Ruzzier et al. 2025: logistic resistance on suitability, cost-distance decay.
RUZZIER_GRID = {"scale": (2.5, 5, 10, 25.418, 50, 100, 200), "k": (1, 2, 5, 15), "x0": (.3, .5, .7, .9)}


def ruzzier_risk(origin: int, p: dict) -> np.ndarray:
    params = study.MODEL_PARAMETERS["ruzzier2025Transfer"]
    saved = dict(params)
    params.update({"annualDispersalKm": p["scale"], "resistanceLogisticK": p["k"], "resistanceInflection": p["x0"]})
    try:
        return study.ruzzier_2025_transfer(L.data(), origin)
    finally:
        params.update(saved)


# Jones et al. 2022 (PoPS): reproduction on hosts, a natural Cauchy kernel with
# probability gamma, network (rail/road corridor) dispersal otherwise,
# establishment limited by host and temperature. Deterministic expected value.
POPS_GRID = {"alpha1": (5, 10, 20, 40), "alpha2": (50, 100, 200, 400), "gamma": (.5, .8, .95, .99, 1.0),
             "host_source": (0, 1), "host_est": (0, .5, 1), "climate_est": (0, 1)}


@functools.lru_cache(maxsize=None)
def cauchy_kernel(scale: float) -> np.ndarray:
    k = 1 / (1 + (L.distance_matrix_km() / scale) ** 2)
    return (k / k.sum(axis=0, keepdims=True)).astype(np.float32)


def pops_risk(origin: int, p: dict) -> np.ndarray:
    d = L.data()
    host = np.clip(d.cov["host"], 1e-3, 1)
    source = d.history[origin] * host ** p["host_source"]
    corridor = d.cov["corridor"]
    natural = L.kernel_sum(source, cauchy_kernel(p["alpha1"]))
    network = corridor * L.kernel_sum(source * corridor, cauchy_kernel(p["alpha2"]))
    pressure = p["gamma"] * natural + (1 - p["gamma"]) * network
    return pressure * host ** p["host_est"] * np.clip(d.cov["climate"], 1e-3, 1) ** p["climate_est"]


# Jones et al. 2022, published posterior modes read from their Fig. 7:
# beta 1.75 groups, natural Cauchy scale 25 m, 94.8% natural dispersal,
# rail travel uniform between 5.02 km and 1,000 km. Their 5 km national rasters,
# rail network, Daymet temperature index and MaxEnt tree-of-heaven map are
# replaced by this benchmark's 0.2-degree grid, corridor layer, climate index
# and host layer, so this is a parameter transfer, not a replication.
POPS_PUBLISHED = {"beta": 1.75, "alpha1_m": 25.0, "gamma": .948, "dmin_km": 5.02, "dmax_km": 1000.0,
                  "corridor_threshold": .7}


@functools.lru_cache(maxsize=1)
def _pops_published_kernels():
    p = POPS_PUBLISHED
    d_m = np.maximum(L.distance_matrix_km().astype(np.float64) * 1000, 1.0)
    lat = L.builder.LAT_GRID.ravel()
    area_m2 = (L.builder.STEP * 111e3) ** 2 * np.cos(np.radians(lat))
    radial = (2 / np.pi) * p["alpha1_m"] / (p["alpha1_m"] ** 2 + d_m ** 2)
    natural = radial / (2 * np.pi * d_m) * area_m2[:, None]
    np.fill_diagonal(natural, 0)
    d_km = d_m / 1000
    in_range = (d_km >= p["dmin_km"]) & (d_km <= p["dmax_km"])
    cell_km = L.builder.STEP * 111.0
    network = in_range * cell_km / (2 * (p["dmax_km"] - p["dmin_km"]))
    return natural.astype(np.float32), network.astype(np.float32)


def pops_published_risk(origin: int, _: dict | None = None) -> np.ndarray:
    p = POPS_PUBLISHED
    d = L.data()
    natural, network = _pops_published_kernels()
    climate = np.clip(d.cov["climate"], 0, 1)
    host = np.clip(d.cov["host"], 0, 1)
    rail = (d.cov["corridor"] > p["corridor_threshold"]).astype(float)
    dispersers = p["beta"] * d.history[origin] * climate
    by_rail = dispersers * rail * (1 - p["gamma"])
    arrivals = L.kernel_sum(dispersers - by_rail, natural) + rail * L.kernel_sum(by_rail, network)
    return 1 - np.exp(-arrivals * host * climate)


# Strombom et al. 2024: adjacency spread 1-(1-p)^n plus population-share
# spread among units on primary transport corridors.
STROMBOM_GRID = {"p": (.05, .1, .2519, .5), "corridor_threshold": (.3, .5, .8), "half": (.5, 1.0)}
STROMBOM_PUBLISHED = {"p": .2519, "corridor_threshold": .5, "half": .5}


def strombom_risk(origin: int, p: dict) -> np.ndarray:
    d = L.data()
    occupied = d.history[origin]
    neighbours = uniform_filter(occupied, size=3, mode="constant") * 9 - occupied
    on_corridor = (d.cov["corridor"] > p["corridor_threshold"]) & (d.cov["land"] > .5)
    population = gaussian_filter(L.population_grid(), 1.0) * on_corridor
    share = population / max(population.sum(), 1e-9)
    infested_corridor = float((occupied * on_corridor).sum())
    adjacency = 1 - (1 - p["p"]) ** neighbours
    corridor = p["half"] * (1 - (1 - share) ** infested_corridor)
    return 1 - (1 - adjacency) * (1 - corridor)


BEST_CASE = {
    "Cook-2021 form (retuned)": (cook_risk, COOK_GRID),
    "Ruzzier-2025 form (retuned)": (ruzzier_risk, RUZZIER_GRID),
    "PoPS form (retuned)": (pops_risk, POPS_GRID),
    "Strombom-2024 form (retuned)": (strombom_risk, STROMBOM_GRID),
}
