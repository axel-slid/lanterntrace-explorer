// LanternTrace physics simulator page. Equations live in model.js.
(function () {
  'use strict';
  const data = window.SimData;
  const M = window.SimModel;
  const grid = M.makeGrid(data);
  const L = grid.layers;
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const MAX_MONTHS = 60;
  const LAST_TARGET = Math.max(...data.firstYear.filter((y) => y < 9999));
  const $ = (id) => document.getElementById(id);
  const fmt = (v, d = 3) => (Number.isFinite(v) ? v.toFixed(d) : '–');

  const RD_TERMS = ['growth', 'host', 'climate', 'urban', 'elevation', 'slope', 'water', 'corridor', 'jumps', 'advection', 'seasonal'];
  const DEFAULTS = {
    rd: { diffusion: 1, growth: 1, jump: 1, advection: 1 },
    eco: { ...data.ecoParameters },
    kernel: { alpha: data.gravityParameters.alpha, suitability_power: data.gravityParameters.suitability_power,
      population_power: data.gravityParameters.population_power, effort_power: data.gravityParameters.effort_power },
  };
  const SLIDERS = {
    rd: [['diffusion', 'D  diffusion ×', 0, 3, .05], ['growth', 'r  growth ×', 0, 3, .05], ['jump', 'J  jumps ×', 0, 3, .05], ['advection', 'A  drift ×', 0, 3, .05]],
    eco: [['diffusion', 'D  diffusion', 0, .5, .01], ['growth', 'r  growth', 0, .5, .01], ['hostFloor', 'h₀  host floor', 0, 1, .05],
      ['climateFloor', 'c₀  climate floor', 0, 1, .05], ['hostPower', 'a  host power', 0, 3, .1], ['climatePower', 'b  climate power', 0, 3, .1]],
    kernel: [['alpha', 'α  decay /km', .005, .2, .005], ['suitability_power', 's  suitability power', 0, 3, .25],
      ['population_power', 'p  population power', 0, 4, .25], ['effort_power', 'e  effort power', 0, 2, .25]],
  };

  const sim = { model: 'eco_rd', origin: 2023, month: 0, u: null, occupied: null, terms: null, risk: null, display: null,
    params: { rd: { ...DEFAULTS.rd }, eco: { ...DEFAULTS.eco }, kernel: { ...DEFAULTS.kernel } }, flags: {}, timer: null };
  const kind = () => (sim.model === 'eco_rd' ? 'eco' : sim.model === 'gravity' ? 'kernel' : 'rd');

  // ---------- simulation ----------
  function reset() {
    stop();
    sim.month = 0;
    sim.occupied = M.occupiedAt(grid, data, sim.origin);
    sim.terms = null;
    if (kind() === 'kernel') {
      sim.risk = M.gravityRisk(grid, data, sim.origin, sim.params.kernel);
      sim.display = percentile(sim.risk);
    } else {
      const n = data.ecoNumerical;
      sim.u = kind() === 'eco' ? M.startState(grid, sim.occupied, n.initialSmoothingSigmaCells, n.initialSmoothingWeight) : M.startState(grid, sim.occupied);
      prepareEco();
      sim.display = sim.u;
      sim.risk = M.frontierRisk(sim.u, sim.occupied);
    }
    render();
  }

  function prepareEco() {
    if (kind() !== 'eco') return;
    const p = sim.params.eco;
    sim.suitability = M.ecoSuitability(grid, p);
    const floor = data.ecoNumerical.minimumConductivity;
    sim.conductivity = sim.suitability.map((s, c) => L.land[c] * (floor + (1 - floor) * s));
  }

  function step() {
    if (kind() === 'kernel') {
      if (sim.origin >= LAST_TARGET - 1) return stop();
      sim.origin += 1;
      $('origin').value = sim.origin;
      return reset();
    }
    if (sim.month >= MAX_MONTHS) return stop();
    const out = kind() === 'eco'
      ? M.ecoStep(grid, sim.u, sim.suitability, sim.conductivity, sim.params.eco)
      : M.advance(grid, sim.u, sim.flags, sim.month % 12, sim.params.rd);
    sim.u = out.state;
    sim.terms = out.terms;
    sim.month += 1;
    sim.display = sim.u;
    sim.risk = M.frontierRisk(sim.u, sim.occupied);
    render();
  }

  function play() {
    if (sim.timer) return stop();
    if (kind() !== 'kernel' && sim.month >= MAX_MONTHS) reset();
    $('play').textContent = '❚❚ Pause';
    sim.timer = setInterval(step, $('fast').checked ? 60 : kind() === 'kernel' ? 900 : 300);
  }

  function stop() {
    clearInterval(sim.timer);
    sim.timer = null;
    $('play').textContent = '▶ Play';
  }

  function percentile(values) {
    const idx = [];
    for (let c = 0; c < grid.n; c += 1) if (L.land[c] > 0) idx.push(c);
    idx.sort((a, b) => values[a] - values[b]);
    const out = new Float64Array(grid.n);
    idx.forEach((c, r) => { out[c] = r / (idx.length - 1); });
    return out;
  }

  // ---------- text panels ----------
  function clockText() {
    const target = sim.origin + 1;
    if (kind() === 'kernel') return `Risk for ${target}, from ${sim.origin} reports`;
    if (sim.month === 0) return `Start: reports to end of ${sim.origin}`;
    const m = sim.month - 1;
    return `Month ${sim.month} · ${MONTHS[m % 12]} ${target + Math.floor(m / 12)}`;
  }

  const B = (v, d = 2) => `<b>${fmt(v, d)}</b>`;
  function equationHtml() {
    if (kind() === 'eco') {
      const p = sim.params.eco;
      return `u ← u + ${B(p.diffusion)}·∇·(k(x)∇u) + ${B(p.growth)}·S(x)·u(1−u)
        <div class="def">S(x) = √[ (${B(p.hostFloor)} + ${B(1 - p.hostFloor)}·H)<sup>${B(p.hostPower, 1)}</sup> · (${B(p.climateFloor)} + ${B(1 - p.climateFloor)}·C)<sup>${B(p.climatePower, 1)}</sup> ]<br>
        k(x) = land · (0.08 + 0.92·S(x)) &nbsp; · one step = one month<br>
        H host-tree density, C climate suitability, u ∈ [0,1] density</div>`;
    }
    if (kind() === 'kernel') {
      const p = sim.params.kernel;
      return `risk<sub>i</sub> = [ Σ<sub>j</sub> ln(1+n<sub>j</sub>) · e<sup>−${B(p.alpha, 3)}·d<sub>ij</sub></sup> ] · S<sub>i</sub><sup>${B(p.suitability_power, 2)}</sup> · (0.05+P<sub>i</sub>)<sup>${B(p.population_power, 2)}</sup> · (0.05+E<sub>i</sub>)<sup>${B(p.effort_power, 2)}</sup>
        <div class="def">n<sub>j</sub> reports in cell j during ${sim.origin}, d<sub>ij</sub> distance in km<br>
        S = √(H·C), P population, E observer effort (both scaled to [0,1])<br>
        map shows each cell's percentile rank</div>`;
    }
    const f = sim.flags;
    const p = sim.params.rd;
    const t = (on, html) => `<span class="${on ? '' : 'off'}">${html}</span>`;
    const s = f.seasonal ? 's(t)·' : '';
    const k = [f.elevation ? 'B<sub>elev</sub>' : '', f.slope ? 'B<sub>slope</sub>' : '', f.water ? 'land' : '(0.05+0.95·land)', f.corridor ? '(1+0.75·T)' : ''].filter(Boolean).join('·');
    const g = [f.host ? '(0.28+0.72H)' : '', f.climate ? '(0.30+0.70C)' : '', f.urban ? '(0.78+0.35U)' : ''].filter(Boolean).join('·') || '1';
    return `∂u/∂t = ${s}${B(0.19 * p.diffusion, 3)}·∇·(k(x)∇u)
      ${t(f.advection, `+ ${B(p.advection)}·(0.018(u<sub>S</sub>−u) + 0.012(u<sub>W</sub>−u))`)}
      ${t(f.growth, `+ ${s}${B(0.13 * p.growth, 3)}·g(x)·u(1−u)`)}
      ${t(f.jumps, `+ ${B(0.035 * p.jump, 3)}·G<sub>σ=4</sub>[u(0.25+0.75T)(0.35+0.65U)]·(0.2+0.8T)(0.25+0.75H)`)}
      <div class="def">k(x) = ${k}<br>g(x) = ${g}${f.seasonal ? '<br>s(t) = 0.22 + 0.78·max(0, sin(π(m−2)/12))<sup>1.4</sup>' : ''}<br>
      H host, C climate, T corridor, U urban, G Gaussian blur · one step = one month</div>`;
  }

  function renderTerms() {
    const box = $('terms');
    if (kind() !== 'rd') { box.innerHTML = ''; return; }
    box.innerHTML = '<span class="muted">Terms: </span>' + RD_TERMS.map((name) =>
      `<label><input type="checkbox" data-flag="${name}" ${sim.flags[name] ? 'checked' : ''}/> ${name}</label>`).join('');
    box.querySelectorAll('input').forEach((input) => input.addEventListener('change', () => {
      sim.flags[input.dataset.flag] = input.checked;
      renderSliders();
      reset();
    }));
  }

  function renderSliders() {
    const k = kind();
    const box = $('sliders');
    box.innerHTML = '';
    for (const [key, label, min, max, stepSize] of SLIDERS[k]) {
      if (k === 'rd' && ((key === 'jump' && !sim.flags.jumps) || (key === 'advection' && !sim.flags.advection) || (key === 'growth' && !sim.flags.growth))) continue;
      const row = document.createElement('div');
      row.className = 'slider';
      row.innerHTML = `<span>${label}</span><input type="range" min="${min}" max="${max}" step="${stepSize}" value="${sim.params[k][key]}"/><span>${fmt(sim.params[k][key], 3)}</span>`;
      const input = row.querySelector('input');
      input.addEventListener('input', () => {
        sim.params[k][key] = Number(input.value);
        row.lastChild.textContent = fmt(sim.params[k][key], 3);
        $('equation').innerHTML = equationHtml();
      });
      input.addEventListener('change', reset);
      box.appendChild(row);
    }
  }

  function scoreText() {
    const target = sim.origin + 1;
    if (target > LAST_TARGET) { $('ap').textContent = '–'; $('apNote').textContent = 'No later reports to score against.'; return; }
    const r = M.averagePrecision(grid, data, sim.risk, sim.origin, target);
    $('ap').textContent = fmt(r.ap);
    const partial = target === LAST_TARGET ? ' (partial year)' : '';
    const when = kind() === 'kernel' ? '' : sim.month === 12 ? ' The paper scores this month.' : ' The paper scores at month 12.';
    $('apNote').textContent = `Against the ${r.positives} cells first reported in ${target}${partial}, out of ${r.candidates} unreported land cells.${when}`;
  }

  // ---------- map ----------
  let map;
  const cellFeatures = [];
  function buildFeatures() {
    const h = grid.step / 2;
    for (let i = 0; i < grid.rows; i += 1) {
      for (let j = 0; j < grid.cols; j += 1) {
        const c = i * grid.cols + j;
        if (L.land[c] <= 0) continue;
        const x = grid.lon[j]; const y = grid.lat[i];
        cellFeatures.push({ type: 'Feature', id: c, properties: { c, v: 0, b: 0, known: 0, target: 0 },
          geometry: { type: 'Polygon', coordinates: [[[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h], [x - h, y - h]]] } });
      }
    }
  }

  function render() {
    $('clock').textContent = clockText();
    $('equation').innerHTML = equationHtml();
    $('legendTitle').textContent = kind() === 'kernel' ? 'risk percentile' : 'density u';
    scoreText();
    if (!map || !map.getSource('cells')) return;
    const bgName = $('background').value;
    const bg = bgName ? (data[bgName] || L[bgName]) : null;
    const target = sim.origin + 1;
    for (const f of cellFeatures) {
      const c = f.properties.c;
      f.properties.v = sim.display[c];
      f.properties.b = bg ? bg[c] : 0;
      f.properties.known = data.firstYear[c] <= sim.origin ? 1 : 0;
      f.properties.target = data.firstYear[c] === target ? 1 : 0;
    }
    map.getSource('cells').setData({ type: 'FeatureCollection', features: cellFeatures });
    map.setLayoutProperty('bg', 'visibility', bg ? 'visible' : 'none');
    map.setLayoutProperty('gridlines', 'visibility', $('showGrid').checked ? 'visible' : 'none');
    map.setLayoutProperty('known', 'visibility', $('showKnown').checked ? 'visible' : 'none');
    map.setLayoutProperty('target', 'visibility', $('showTarget').checked ? 'visible' : 'none');
    if (hovered != null) showCell(hovered);
  }

  let hovered = null;
  function showCell(c) {
    hovered = c;
    const i = Math.floor(c / grid.cols); const j = c % grid.cols;
    const rows = [
      ['lat, lon', `${grid.lat[i].toFixed(1)}, ${grid.lon[j].toFixed(1)}`],
      [kind() === 'kernel' ? 'risk percentile' : 'density u', fmt(sim.display[c])],
      ['first reported', data.firstYear[c] < 9999 ? data.firstYear[c] : 'never'],
      [`reports in ${sim.origin}`, (data.annualCounts[String(sim.origin)] || [])[c] || 0],
      ['host H', fmt(L.host[c], 2)], ['climate C', fmt(L.climate[c], 2)], ['corridor T', fmt(L.corridor[c], 2)],
      ['urban U', fmt(L.urban[c], 2)], ['population P', fmt(data.population[c], 2)], ['effort E', fmt(data.effort[c], 2)],
    ];
    if (sim.terms) for (const [name, values] of Object.entries(sim.terms)) rows.push([`last step: ${name}`, (values[c] >= 0 ? '+' : '') + values[c].toExponential(2)]);
    $('cell').innerHTML = `<table class="cell">${rows.map(([a, b]) => `<tr><td>${a}</td><td>${b}</td></tr>`).join('')}</table>`;
  }

  function initMap() {
    buildFeatures();
    map = new maplibregl.Map({ container: 'map', style: 'https://tiles.openfreemap.org/styles/dark',
      bounds: [[data.grid.west, data.grid.south], [data.grid.east, data.grid.north]], fitBoundsOptions: { padding: 20 }, attributionControl: { compact: true } });
    map.on('load', () => {
      map.addSource('cells', { type: 'geojson', data: { type: 'FeatureCollection', features: cellFeatures } });
      map.addLayer({ id: 'bg', type: 'fill', source: 'cells', paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'b'], 0, '#0e1d2a', 1, '#5fb3ff'], 'fill-opacity': 0.75 } });
      map.addLayer({ id: 'state', type: 'fill', source: 'cells', paint: {
        'fill-color': ['interpolate', ['linear'], ['get', 'v'], 0, '#2b5a4a', 0.25, '#c9e86a', 0.6, '#ffb25a', 1, '#ff5a3c'],
        'fill-opacity': ['interpolate', ['linear'], ['get', 'v'], 0, 0, 0.01, 0.35, 0.2, 0.8, 1, 0.9] } });
      map.addLayer({ id: 'gridlines', type: 'line', source: 'cells', paint: { 'line-color': '#ffffff', 'line-opacity': 0.09, 'line-width': 0.5 } });
      map.addLayer({ id: 'known', type: 'line', source: 'cells', filter: ['==', ['get', 'known'], 1], paint: { 'line-color': '#ffffff', 'line-opacity': 0.75, 'line-width': 1 } });
      map.addLayer({ id: 'target', type: 'line', source: 'cells', filter: ['==', ['get', 'target'], 1], paint: { 'line-color': '#ff5ad2', 'line-width': 2 } });
      map.on('mousemove', 'state', (e) => { if (e.features[0]) showCell(e.features[0].properties.c); });
      render();
    });
  }

  // ---------- wiring ----------
  function selectModel() {
    sim.model = $('model').value;
    if (kind() === 'rd') sim.flags = { ...data.physicsFlags[sim.model] };
    renderTerms();
    renderSliders();
    reset();
  }

  for (let y = 2016; y < LAST_TARGET; y += 1) $('origin').insertAdjacentHTML('beforeend', `<option value="${y}">start ${y} → score ${y + 1}</option>`);
  $('origin').value = sim.origin;
  $('origin').addEventListener('change', () => { sim.origin = Number($('origin').value); reset(); });
  $('model').addEventListener('change', selectModel);
  $('play').addEventListener('click', play);
  $('step').addEventListener('click', () => { stop(); step(); });
  $('reset').addEventListener('click', reset);
  $('fast').addEventListener('change', () => { if (sim.timer) { stop(); play(); } });
  $('defaults').addEventListener('click', () => { const k = kind(); sim.params[k] = { ...DEFAULTS[k] }; renderSliders(); reset(); });
  ['showGrid', 'showKnown', 'showTarget', 'background'].forEach((id) => $(id).addEventListener('change', render));
  selectModel();
  initMap();
}());
