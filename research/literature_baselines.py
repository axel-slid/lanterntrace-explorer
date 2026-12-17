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
