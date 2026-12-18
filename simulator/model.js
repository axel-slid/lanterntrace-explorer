// LanternTrace simulator: JavaScript port of the study's spread equations.
// Every function mirrors a Python function; the comment above each names it.
// Grids are flat Float64Arrays in row-major order, row 0 = southern edge.
(function (root) {
  'use strict';

  function makeGrid(data) {
    const g = data.grid;
    const n = g.rows * g.cols;
    const lat = new Float64Array(g.rows);
    for (let i = 0; i < g.rows; i += 1) lat[i] = g.south + (i + 0.5) * g.step;
    const lon = new Float64Array(g.cols);
    for (let j = 0; j < g.cols; j += 1) lon[j] = g.west + (j + 0.5) * g.step;
    const layers = {};
    for (const [name, values] of Object.entries(data.layers)) layers[name] = Float64Array.from(values);
    return { rows: g.rows, cols: g.cols, n, step: g.step, lat, lon, layers };
  }

  // scipy.ndimage.gaussian_filter(x, sigma) with its defaults (mode='reflect', truncate=4).
  function gaussian(grid, x, sigma) {
    const radius = Math.floor(4 * sigma + 0.5);
    const w = [];
    let total = 0;
    for (let k = -radius; k <= radius; k += 1) { const v = Math.exp(-0.5 * (k / sigma) ** 2); w.push(v); total += v; }
    for (let k = 0; k < w.length; k += 1) w[k] /= total;
    const reflect = (i, size) => {
      const period = 2 * size;
      let r = ((i % period) + period) % period;
      return r < size ? r : period - 1 - r;
    };
    const { rows, cols } = grid;
    const tmp = new Float64Array(grid.n);
    const out = new Float64Array(grid.n);
    for (let i = 0; i < rows; i += 1) {
      for (let j = 0; j < cols; j += 1) {
        let s = 0;
        for (let k = -radius; k <= radius; k += 1) s += w[k + radius] * x[reflect(i + k, rows) * cols + j];
        tmp[i * cols + j] = s;
      }
    }
    for (let i = 0; i < rows; i += 1) {
      for (let j = 0; j < cols; j += 1) {
        let s = 0;
        for (let k = -radius; k <= radius; k += 1) s += w[k + radius] * tmp[i * cols + reflect(j + k, cols)];
        out[i * cols + j] = s;
      }
    }
    return out;
  }

  // builder.diffusion_divergence: finite-volume div(k grad u), no-flux edges,
  // harmonic face conductivity, cells rescaled to a 20 km reference.
  function divergence(grid, u, k) {
    const { rows, cols, lat, step } = grid;
    const out = new Float64Array(grid.n);
    const dy = step * 111.0;
    const wy = (20 / dy) ** 2;
    for (let i = 0; i < rows; i += 1) {
      const dx = step * 111.0 * Math.cos(lat[i] * Math.PI / 180);
      const wx = (20 / dx) ** 2;
      for (let j = 0; j < cols; j += 1) {
        const c = i * cols + j;
        const nb = [
          [Math.max(i - 1, 0) * cols + j, wy], [Math.min(i + 1, rows - 1) * cols + j, wy],
          [i * cols + Math.max(j - 1, 0), wx], [i * cols + Math.min(j + 1, cols - 1), wx],
        ];
        let s = 0;
        for (const [m, wt] of nb) s += wt * (2 * k[c] * k[m] / (k[c] + k[m] + 1e-15)) * (u[m] - u[c]);
        out[c] = s / 4;
      }
    }
    return out;
  }

  // builder.advance (without the learned residual). Returns the new state and
  // the per-cell terms so the page can show what each term contributed.
  function advance(grid, u, flags, month, scales) {
    const L = grid.layers;
    const n = grid.n;
    const season = flags.seasonal ? 0.22 + 0.78 * Math.max(0, Math.sin((month - 2) / 12 * Math.PI)) ** 1.4 : 1;
    const conductivity = new Float64Array(n);
    for (let c = 0; c < n; c += 1) {
      let r = 1;
      if (flags.elevation) r *= L.elevation_barrier[c];
      if (flags.slope) r *= L.slope_barrier[c];
      r *= flags.water ? L.land[c] : 0.05 + 0.95 * L.land[c];
      conductivity[c] = r * (1 + (flags.corridor ? 0.75 * L.corridor[c] : 0));
    }
    const div = divergence(grid, u, conductivity);
    const diffusion = new Float64Array(n);
    const growth = new Float64Array(n);
    const jump = new Float64Array(n);
    const advection = new Float64Array(n);
    for (let c = 0; c < n; c += 1) diffusion[c] = scales.diffusion * 0.19 * season * div[c];
    if (flags.advection) {
      const { rows, cols } = grid;
      for (let i = 0; i < rows; i += 1) {
        for (let j = 0; j < cols; j += 1) {
          const c = i * cols + j;
          const south = u[Math.max(i - 1, 0) * cols + j];
          const west = u[i * cols + Math.max(j - 1, 0)];
          advection[c] = scales.advection * (0.018 * (south - u[c]) + 0.012 * (west - u[c]));
        }
      }
    }
    if (flags.growth) {
      for (let c = 0; c < n; c += 1) {
        let g = 1;
        if (flags.host) g *= 0.28 + 0.72 * L.host[c];
        if (flags.climate) g *= 0.30 + 0.70 * L.climate[c];
        if (flags.urban) g *= 0.78 + 0.35 * L.urban[c];
        growth[c] = scales.growth * 0.13 * season * g * u[c] * (1 - u[c]);
      }
    }
    if (flags.jumps) {
      const src = new Float64Array(n);
      for (let c = 0; c < n; c += 1) src[c] = u[c] * (0.25 + 0.75 * L.corridor[c]) * (0.35 + 0.65 * L.urban[c]);
      const spread = gaussian(grid, src, 4.0);
      for (let c = 0; c < n; c += 1) jump[c] = scales.jump * 0.035 * spread[c] * (0.2 + 0.8 * L.corridor[c]) * (0.25 + 0.75 * L.host[c]);
    }
    const next = new Float64Array(n);
    for (let c = 0; c < n; c += 1) {
      const v = (u[c] + diffusion[c] + advection[c] + growth[c] + jump[c]) * L.land[c];
      next[c] = Math.min(1, Math.max(0, v));
    }
    return { state: next, terms: { diffusion, advection, growth, jump } };
  }

  // study.eco_suitability
  function ecoSuitability(grid, p) {
    const L = grid.layers;
    const out = new Float64Array(grid.n);
    for (let c = 0; c < grid.n; c += 1) {
      const host = p.hostFloor + (1 - p.hostFloor) * L.host[c];
      const climate = p.climateFloor + (1 - p.climateFloor) * L.climate[c];
      out[c] = Math.min(1, Math.max(0, Math.sqrt(host ** p.hostPower * climate ** p.climatePower) * L.land[c]));
    }
    return out;
  }

  // One month of study.eco_rd_risk's loop.
  function ecoStep(grid, u, suitability, conductivity, p) {
    const div = divergence(grid, u, conductivity);
    const diffusion = new Float64Array(grid.n);
    const growth = new Float64Array(grid.n);
    const next = new Float64Array(grid.n);
    for (let c = 0; c < grid.n; c += 1) {
      diffusion[c] = p.diffusion * div[c];
      growth[c] = p.growth * suitability[c] * u[c] * (1 - u[c]);
      next[c] = Math.min(1, Math.max(0, u[c] + diffusion[c] + growth[c]));
    }
    return { state: next, terms: { diffusion, growth } };
  }

  // Starting field used by physics_risk and eco_rd_risk: max(occupied, 0.74 * blur(occupied, 0.8)).
  function startState(grid, occupied, sigma = 0.8, weight = 0.74) {
    const blur = gaussian(grid, occupied, sigma);
    const out = new Float64Array(grid.n);
    for (let c = 0; c < grid.n; c += 1) out[c] = Math.max(occupied[c], blur[c] * weight);
    return out;
  }

  // Score only new frontier pressure: final - occupied * final (as in the study).
  function frontierRisk(state, occupied) {
    const out = new Float64Array(state.length);
    for (let c = 0; c < state.length; c += 1) out[c] = Math.min(1, Math.max(0, state[c] - occupied[c] * state[c]));
    return out;
  }

  // run_improvement_study.gravity_risk (activity source).
  function gravityRisk(grid, data, origin, p) {
    const L = grid.layers;
    const counts = data.annualCounts[String(origin)] || [];
    const source = new Float64Array(grid.n);
    for (let c = 0; c < grid.n; c += 1) source[c] = Math.log1p(counts[c] || 0);
    const { rows, cols, lat, lon } = grid;
    const pressure = new Float64Array(grid.n);
    const active = [];
    for (let c = 0; c < grid.n; c += 1) if (source[c] > 0) active.push(c);
    for (let i = 0; i < rows; i += 1) {
      for (let j = 0; j < cols; j += 1) {
        let s = 0;
        for (const m of active) {
          const mi = Math.floor(m / cols);
          const mj = m % cols;
          const dy = (lat[i] - lat[mi]) * 111.0;
          const dx = (lon[j] - lon[mj]) * 111.0 * Math.cos((lat[i] + lat[mi]) / 2 * Math.PI / 180);
          s += Math.exp(-p.alpha * Math.hypot(dx, dy)) * source[m];
        }
        pressure[i * cols + j] = s;
      }
    }
    const out = new Float64Array(grid.n);
    for (let c = 0; c < grid.n; c += 1) {
      const suit = Math.sqrt(Math.min(1, Math.max(1e-3, L.host[c])) * Math.min(1, Math.max(1e-3, L.climate[c])));
      out[c] = pressure[c] * suit ** p.suitability_power * (0.05 + data.population[c]) ** p.population_power
        * (0.05 + data.effort[c]) ** p.effort_power;
    }
    return out;
  }

  function occupiedAt(grid, data, origin) {
    const out = new Float64Array(grid.n);
    for (let c = 0; c < grid.n; c += 1) out[c] = data.firstYear[c] <= origin ? 1 : 0;
    return out;
  }

  // sklearn.metrics.average_precision_score on the study's eligible cells
  // (land, not yet reported at the origin); positives = first reports in the target year.
  function averagePrecision(grid, data, risk, origin, target) {
    const items = [];
    let positives = 0;
    for (let c = 0; c < grid.n; c += 1) {
      if (grid.layers.land[c] <= 0.5 || data.firstYear[c] <= origin) continue;
      const y = data.firstYear[c] <= target ? 1 : 0;
      positives += y;
      items.push([risk[c], y]);
    }
    if (!positives) return { ap: NaN, positives: 0, candidates: items.length };
    items.sort((a, b) => b[0] - a[0]);
    let tp = 0; let fp = 0; let ap = 0; let lastRecall = 0;
    for (let k = 0; k < items.length; k += 1) {
      if (items[k][1]) tp += 1; else fp += 1;
      if (k + 1 < items.length && items[k + 1][0] === items[k][0]) continue;
      const recall = tp / positives;
      ap += (recall - lastRecall) * (tp / (tp + fp));
      lastRecall = recall;
    }
    return { ap, positives, candidates: items.length };
  }

  const api = { makeGrid, gaussian, divergence, advance, ecoSuitability, ecoStep, startState, frontierRisk, gravityRisk, occupiedAt, averagePrecision };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.SimModel = api;
}(typeof window !== 'undefined' ? window : globalThis));
