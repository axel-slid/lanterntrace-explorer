---
title: "LanternTrace: project guide"
---

# What the project is

LanternTrace predicts where the spotted lanternfly (*Lycorma delicatula*) will be **reported for the first time next year** in the northeastern United States. The question is not "where is it?" but "which new places will report it next?", so surveillance can go there first.

The map is a grid of 0.2° cells (about 22 km by 16 km) from 37–47° N and 82–68° W: 50 rows × 70 columns, of which 1,652 are US land cells. For each year the models rank the cells that have no reports yet, and we check how high the cells that actually got their first report that year were ranked.

Main result (paper, Table 3): two models that weight each recent report by distance, population and observer effort score best (mean AP 0.542 for the statistical activity hazard, 0.540 for the activity-gravity kernel), ahead of every published model. The best physics model, Eco-RD, scores 0.490 and 0.496 on 2024 and 2025.

# What is in this folder

| File | What it is |
|---|---|
| LanternTrace-paper.pdf | The full paper |
| LanternTrace-guide.docx | This guide |
| LanternTrace-data.ipynb | Notebook: loads the data, shows where it comes from, builds the grid |
| data/gbif_spotted_lanternfly_reports.csv | All 62,791 GBIF spotted lanternfly records used |
| data/gbif_metadata.json | How the GBIF snapshot was pulled |
| data/grid_cells.csv | One row per grid cell: every input layer, first-report year, reports per year |
| netlogo/ | The NetLogo simulator (open LanternTrace.nlogox) |

Full code, every experiment and the website: https://github.com/axel-slid/lanterntrace-explorer

# Data and where it comes from

| Data | Source | Used for |
|---|---|---|
| Spotted lanternfly reports | GBIF occurrence API, taxon 5157899, US, with coordinates, snapshot 2 Aug 2026 (https://www.gbif.org/species/5157899) | First-report year of every cell (the target) and reports per year |
| Host plants | GBIF, 3,600 records each of tree-of-heaven, *Vitis*, black walnut, silver maple, *Salix*, red maple | Host layer H |
| Host weights | Nixon et al. 2020, first-instar survival days (doi:10.1093/ee/nvaa126) | How much each host group counts |
| Climate | WorldClim 2.1 BIO1, BIO3, BIO9, BIO19, 10 minute (https://www.worldclim.org) | Climate layer C |
| Elevation | WorldClim 2.1 elevation, 10 minute | Elevation and slope barriers, land mask |
| State borders | US Census 2025 cartographic boundaries | Land mask, map |
| Population | US Census 2024 county estimates, placed at county centers | Population layer P |
| Observer effort | Count of GBIF host-plant records per cell | Effort layer E (how much people report plants there) |
| Cities and corridors | Nine major cities and five main highway/rail lines, set by hand in the code | Urban U and corridor T layers |

Every input file is locked by a checksum in research/input-lock.json in the repo, so results can be reproduced exactly.

# How each cell's inputs are made

All layers are scaled 0–1.

- **land**: 1 if the cell's center is on US land.
- **H, host plants**: each host group is gridded, smoothed, log-transformed and scaled on its own, then combined with the Nixon weights.
- **C, climate**: C = 0.42·(dry-quarter temperature near 0 °C) + 0.30·(annual mean near 11 °C) + 0.16·(isothermality near 31) + 0.12·(cold-quarter rain).
- **T, corridor**: exp(−distance to nearest main corridor / 28 km).
- **U, urban**: sum of Gaussian bumps (σ 0.7°) at nine cities, weighted by size.
- **B_elev** = exp(−max(elevation − 500 m, 0) / 900). **B_slope** = exp(−2.4·max(slope − 0.25, 0)).
- **P, E**: log(1 + population) and log(1 + effort), scaled to 0–1.
- **First-report year**: the earliest dated report in the cell.

# What counts as a correct prediction

For a forecast of year t, the candidates are land cells with no report before t. A cell is a hit if its first report is in year t. Each model gives every candidate a score. **Average precision (AP)** measures how high the hits are ranked: 1 is perfect, and a random ranking scores about the share of candidates that are hits.

**Rule for experiments:** choose settings using only 2019–2023, then score 2024 and 2025 once. 2026 data stops on 2 Aug 2026, so it is incomplete.

# The models and their equations

u is the lanternfly density in a cell (0–1). The start is u = max(reported, 0.74 × blur(reported, σ = 0.8 cells)). One step is one month. After 12 months, each candidate cell's u is its risk score.

## Eco-RD (main physics model)

u ← u + D · div(k ∇u) + r · S · u(1 − u)

S = √(H^a · C^b), k = land · (0.08 + 0.92 S)

Fitted values: D = 0.28, r = 0.24, a = 1, b = 1.6.

Plain words: lanternflies spread to neighbouring cells (diffusion), faster where host plants and climate are good (k), and grow locally (logistic growth), faster where hosts and climate are good (S).

## Physics family (Fisher-KPP, Climate RD, Transport RD, Full mechanistic)

du/dt = s(t)·0.19·div(k ∇u) + 0.018(u_south − u) + 0.012(u_west − u) + s(t)·0.13·g·u(1 − u) + 0.035·G4[u(0.25 + 0.75T)(0.35 + 0.65U)]·(0.2 + 0.8T)(0.25 + 0.75H)

k = B_elev · B_slope · land · (1 + 0.75T), g = (0.28 + 0.72H)(0.30 + 0.70C)(0.78 + 0.35U), s(t) = 0.22 + 0.78·max(0, sin(π(m − 2)/12))^1.4, G4 = Gaussian blur with σ = 4 cells (long jumps along roads and cities).

| Model | Terms switched on |
|---|---|
| Fisher-KPP | diffusion, growth |
| Climate RD | + climate in growth |
| Transport RD | + corridors, urban, long jumps |
| Full mechanistic | every term, including season, drift, elevation, slope, water |

## Activity-gravity kernel (best simple model)

risk_i = [Σ_j ln(1 + n_j) · exp(−0.045 · d_ij)] · (0.05 + P_i)^3 · (0.05 + E_i)^0.25

n_j = reports in cell j last year, d_ij = distance in km. Plain words: new reports appear near places that had many reports last year, and where many people live and report.

# Results (from the paper)

| Model | 2024 AP | 2025 AP |
|---|---|---|
| Activity hazard (statistical) | 0.525 | 0.559 |
| Activity-gravity kernel | 0.529 | 0.551 |
| Covariate hazard (statistical) | 0.495 | 0.527 |
| Eco-RD | 0.490 | 0.496 |
| PoPS form, re-fitted | 0.473 | 0.507 |
| Transport RD | 0.478 | 0.482 |
| Climate RD | 0.469 | 0.480 |
| Fisher-KPP | 0.464 | 0.480 |
| Cook-2021 | 0.435 | 0.458 |
| Ruzzier-2025 transfer | 0.316 | 0.370 |
| PoPS, published parameters | 0.310 | 0.376 |
| Distance only | 0.275 | 0.288 |

# Known limits

- Reports are opportunistic. A cell with no report may have lanternflies that nobody reported.
- The models predict reports, not insect numbers.
- All results are on past years. Nothing has been tested on a future year yet.
- Report activity and observer effort explain more than climate or host plants, which may partly reflect where people look.

# How to run it

1. **NetLogo simulator:** install NetLogo 7 (https://www.netlogo.org/download), open netlogo/LanternTrace.nlogox, press setup, then play / pause. Change sliders and press setup again. netlogo/README.md has the details.
2. **Notebook:** open LanternTrace-data.ipynb in Jupyter or VS Code and run all cells (needs pandas, numpy and matplotlib).
3. **Full study:** clone the GitHub repo and follow its README to rerun every experiment.

# Your job

Explore whether this project is plausible. Do the predictions make sense? Do the data support the claims? What would you change or test next?
