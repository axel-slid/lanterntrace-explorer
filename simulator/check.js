// Checks the JavaScript port against the Python reference grids in sim-data.js.
// Run: node simulator/check.js
const fs = require('fs');
const path = require('path');
const M = require('./model.js');
const text = fs.readFileSync(path.join(__dirname, 'sim-data.js'), 'utf8');
const data = JSON.parse(text.slice(text.indexOf('{'), text.lastIndexOf('}') + 1));
const grid = M.makeGrid(data);
const origin = data.reference.origin;
const occupied = M.occupiedAt(grid, data, origin);
const runs = {};
for (const name of ['fisher', 'climate', 'transport', 'full']) {
  let u = M.startState(grid, occupied);
  for (let m = 0; m < 12; m += 1) u = M.advance(grid, u, data.physicsFlags[name], m, { diffusion: 1, growth: 1, jump: 1, advection: 1 }).state;
  runs[name] = M.frontierRisk(u, occupied);
}
const p = data.ecoParameters;
const suit = M.ecoSuitability(grid, p);
const floor = data.ecoNumerical.minimumConductivity;
const cond = suit.map((s, c) => grid.layers.land[c] * (floor + (1 - floor) * s));
let u = M.startState(grid, occupied, data.ecoNumerical.initialSmoothingSigmaCells, data.ecoNumerical.initialSmoothingWeight);
for (let m = 0; m < 12; m += 1) u = M.ecoStep(grid, u, suit, cond, p).state;
runs.eco_rd = M.frontierRisk(u, occupied);
runs.gravity = M.gravityRisk(grid, data, origin, data.gravityParameters);
let ok = true;
for (const [name, risk] of Object.entries(runs)) {
  const ref = data.reference.risk[name];
  const scale = Math.max(...ref.map(Math.abs)) || 1;
  let diff = 0;
  risk.forEach((v, c) => { diff = Math.max(diff, Math.abs(v - ref[c]) / scale); });
  const ap = M.averagePrecision(grid, data, risk, origin, origin + 1).ap;
  const pass = diff < 1e-4 && Math.abs(ap - data.reference.ap[name]) < 1e-3;
  ok = ok && pass;
  console.log(`${pass ? 'PASS' : 'FAIL'} ${name.padEnd(10)} max rel diff ${diff.toExponential(1)}  AP js ${ap.toFixed(4)} py ${data.reference.ap[name].toFixed(4)}`);
}
process.exit(ok ? 0 : 1);
