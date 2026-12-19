# LanternTrace in NetLogo

Forecasts where the spotted lanternfly will be first reported next year, on a grid of 70 × 50 cells (0.2° each, 82–68° W, 37–47° N). Reports come from GBIF, 2014–2026.

## Open it

1. Install NetLogo 7: https://www.netlogo.org/download (Mac: `brew install --cask netlogo`).
2. Unzip this folder and keep all files together.
3. Double-click `LanternTrace.nlogox`. On a Mac, if it asks whether to open an app from the internet, click **Open**.
4. **setup** resets to the start year. **play / pause** runs month by month. **step** runs one month.
5. Pick a **model** and **start-year**, set **years-to-run**, press **setup**, then **play / pause**.

White outlines: cells reported by the start year. Pink outlines: new reports since then (what the model should predict).

## Inputs per cell

| Symbol | Meaning (scaled 0–1) |
|---|---|
| u | lanternfly density (the model's state) |
| H | host plants (six food-plant groups) |
| C | climate suitability |
| T | transport corridors (roads, rail) |
| U | urban |
| P, E | population, observer effort |
| B_elev, B_slope | elevation and slope barriers |
| land | land fraction |

Start: u = max(reported, 0.74 × blur(reported, σ = 0.8 cells)).

## The models (one step = one month)

**Eco-RD (best physics model)**

    u ← u + D · div(k ∇u) + r · S · u(1 − u)
    S = sqrt( H^a · C^b ),   k = land · (0.08 + 0.92 S)
    fitted: D = 0.28, r = 0.24, a = 1, b = 1.6

**Fisher-KPP, Climate RD, Transport RD, Full mechanistic** (the same equation with terms switched on or off)

    du/dt = s(t)·0.19·div(k ∇u)                       diffusion
          + 0.018(u_south − u) + 0.012(u_west − u)    drift
          + s(t)·0.13·g·u(1 − u)                      growth
          + 0.035·G4[u(0.25+0.75T)(0.35+0.65U)]·(0.2+0.8T)(0.25+0.75H)   long jumps
    k = B_elev · B_slope · land · (1 + 0.75T)
    g = (0.28+0.72H)(0.30+0.70C)(0.78+0.35U)
    s(t) = 0.22 + 0.78·max(0, sin(π(m−2)/12))^1.4    season
    G4 = Gaussian blur, σ = 4 cells

- Fisher-KPP: diffusion + growth.
- Climate RD: adds climate to growth.
- Transport RD: adds corridors, urban and jumps.
- Full mechanistic: every term.

**Activity-gravity kernel (best overall; not physics, one map per year)**

    risk_i = [ Σ_j ln(1 + n_j) · exp(−0.045 · d_ij) ] · (0.05 + P_i)^3 · (0.05 + E_i)^0.25

n_j = reports in cell j last year, d_ij = distance in km.

## Score

Average precision: rank the cells not yet reported, and check how high the cells first reported in the next year land. 1 = perfect, and random ≈ the share of cells that are new.

Predicting 2024 from 2023, at month 12:

| Model | AP |
|---|---|
| Activity-gravity kernel | 0.529 |
| Eco-RD | 0.490 |
| Transport RD | 0.478 |
| Climate RD | 0.469 |
| Fisher-KPP | 0.464 |
| Full mechanistic | 0.443 |

The **paper value** box shows these, so you can check the model is unchanged. Tools > BehaviorSpace > "paper check" reruns all six.

## Your job

Explore whether this project is plausible. Change the sliders and terms, try other start years, and see what moves the score and what the map does. The equations are in the **Code** tab.
