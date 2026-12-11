/* OceanMind AI - single-page frontend (vanilla JS, Leaflet, Plotly). No build step. */
const $ = (s, e = document) => e.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = s => s ? String(s).replace('T', ' ').slice(0, 16) : '—';
const fmtMonth = s => { if (!s) return '—'; const d = new Date(String(s).slice(0, 10) + 'T00:00:00Z'); return isNaN(d) ? String(s).slice(0, 7) : d.toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' }); };
const cap = s => s ? s.charAt(0).toUpperCase() + s.slice(1) : '';
const validCoord = (lat, lon) => Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && lon >= -180 && lon <= 360;
const n2 = (v, d = 2) => (v === null || v === undefined || isNaN(v)) ? '—' : Number(v).toFixed(d);
const badge = (t, cls) => `<span class="badge b-${cls || t}">${esc(t)}</span>`;
async function api(path, opts = {}) {
  const r = await fetch('/api' + path, { headers: { 'Content-Type': 'application/json' }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  if (!r.ok) { let m = r.statusText; try { const j = await r.json(); m = j.detail || m; } catch (e) {} throw new Error(typeof m === 'string' ? m : JSON.stringify(m)); }
  return r.json();
}
const view = () => $('#view');
const lay = (o = {}) => ({ paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)', font: { color: '#cbd5e1', size: 12 },
  margin: { l: 58, r: 20, t: 28, b: 46 }, legend: { orientation: 'h', y: -0.22 }, ...o });
const ax = (title, extra = {}) => ({ title, gridcolor: '#17406a', zerolinecolor: '#17406a', ...extra });
const plot = (id, data, layout) => Plotly.newPlot(id, data, layout, { responsive: true, displaylogo: false });

let map = null;
function killMap() { if (map) { map.remove(); map = null; } }
function mkMap(id) {
  killMap();
  map = L.map(id, { preferCanvas: true, worldCopyJump: true }).setView([14, 72], 4);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19,
    attribution: '© OpenStreetMap contributors' }).addTo(map);
  return map;
}
const dot = (lat, lon, color, r = 5, o = {}) => L.circleMarker([lat, lon], { radius: r, color, fillColor: color, fillOpacity: .75, weight: 1, ...o });

/* ---------------- router ---------------- */
const routes = { dashboard, explorer, anomalies, anomaly, forecast, copilot, monitoring, transparency };
async function route() {
  const [, name, arg] = (location.hash || '#/dashboard').split('/');
  const fn = routes[name] || dashboard;
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('active', a.dataset.r === (name === 'anomaly' ? 'anomalies' : name)));
  killMap(); view().innerHTML = '<div class="loading">Loading…</div>';
  try { await fn(arg); } catch (e) { view().innerHTML = `<div class="card err">Could not load this page: ${esc(e.message)}</div>`; console.error(e); }
}
window.addEventListener('hashchange', route);
window.addEventListener('load', async () => {
  try { const o = await api('/overview');
    if (o.synthetic_data) $('#banner').innerHTML = '<div class="banner">⚠ <b>Synthetic sample data.</b> The observations shown are generated for development/demo and are NOT real ocean measurements. Ingest real ARGO data to replace them (see README).</div>';
  } catch (e) {}
  route();
});

/* ---------------- dashboard ---------------- */
async function dashboard() {
  const [o, an, al] = await Promise.all([api('/overview'), api('/anomalies?limit=300'), api('/alerts?limit=6')]);
  const k = (v, l, s = '') => `<div class="card kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="s">${s}</div></div>`;
  view().innerHTML = `<h1>Dashboard</h1><p class="sub">Live status computed from the application database.</p>
  <div class="grid g4">${k(o.profiles.toLocaleString(), 'Profiles', `${o.floats} floats`)}${k(o.valid_profiles.toLocaleString(), 'Profiles passing QC')}
  ${k(o.valid_temperature_observations.toLocaleString(), 'Valid temperature obs.')}${k(o.anomalies, 'Potential anomalies', `${o.open_alerts} open alerts`)}
  ${k(o.monitored_regions, 'Monitored regions')}${k(fmt(o.last_ingestion), 'Last ingestion', o.sources.join(', '))}</div>
  <div class="grid g21" style="margin-top:14px"><div class="card"><h2>Observation map <span class="sub">— latest float positions (cyan) and potential anomalies (red)</span></h2><div id="m" class="map"></div></div>
  <div class="card"><h2>Recent alerts</h2><div id="al"></div></div></div>
  <div class="card" style="margin-top:14px"><h2>Observation coverage (profiles per month)</h2><div id="cov" class="chart sm"></div></div>`;
  const m = mkMap('m'), pts = [];
  o.latest_positions.forEach(p => { if (!validCoord(p.lat, p.lon)) return; dot(p.lat, p.lon, '#22d3ee', 4).bindPopup(`Float ${esc(p.wmo)}<br>${fmt(p.time)}`).addTo(m); pts.push([p.lat, p.lon]); });
  const seen = new Set();
  an.items.forEach(a => { const key = a.profile_id; if (seen.has(key) || !validCoord(a.lat, a.lon)) return; seen.add(key);
    dot(a.lat, a.lon, '#f87171', 8).bindPopup(`<b>Potential anomaly</b><br>${a.parameter} ${a.deviation >= 0 ? '+' : ''}${n2(a.deviation)}<br><a href="#/anomaly/${a.id}">Open details</a>`).addTo(m); pts.push([a.lat, a.lon]); });
  if (pts.length) m.fitBounds(pts, { padding: [20, 20] });
  $('#al').innerHTML = al.items.length ? al.items.map(a => `<div style="margin-bottom:10px"><a href="#/anomaly/${a.anomaly_id}">Anomaly #${a.anomaly_id}</a> ${badge(a.severity)}<br><span class="sub" style="margin:0">${esc(a.region)} · ${esc(a.summary)}<br>${fmt(a.obs_time)}</span></div>`).join('') + '<a href="#/monitoring">All alerts →</a>' : '<div class="empty">No alerts yet.</div>';
  if (o.coverage.length) plot('cov', [{ x: o.coverage.map(c => c.month), y: o.coverage.map(c => c.profiles), type: 'bar', marker: { color: '#3b82f6' } }],
    lay({ xaxis: ax(''), yaxis: ax('Profiles') })); else $('#cov').innerHTML = '<div class="empty">No coverage data.</div>';
}

/* ---------------- explorer ---------------- */
async function explorer() {
  const regs = (await api('/regions')).regions;
  view().innerHTML = `<h1>Ocean Explorer</h1><p class="sub">Click profiles on the map (up to 4) to compare their temperature and salinity against depth.</p>
  <div class="card"><div class="bar"><label>Region<select id="rg"><option value="">All</option>${regs.map(r => `<option>${esc(r.name)}</option>`).join('')}</select></label>
  <label>Period<select id="dy"><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="365">Last year</option><option value="">All time</option></select></label>
  <button class="pri" id="go">Load profiles</button><button class="ghost" id="clr">Clear selection</button><span id="cnt" class="sub" style="margin:0"></span></div>
  <div class="grid g2"><div id="m" class="map"></div><div><div id="c1" class="chart sm"></div><div id="c2" class="chart sm"></div></div></div></div>
  <div class="card" style="margin-top:14px"><h2>Selected profile levels &amp; QC</h2><div id="tbl" class="scroll"><div class="empty">Select a profile on the map.</div></div></div>`;
  let sel = [], layer = null; const cache = {};
  const m = mkMap('m');
  async function load() {
    const q = new URLSearchParams({ limit: 2000 }); if ($('#rg').value) q.set('region', $('#rg').value); if ($('#dy').value) q.set('days', $('#dy').value);
    const d = await api('/profiles?' + q);
    if (layer) layer.remove(); layer = L.layerGroup().addTo(m); const pts = []; let skipped = 0;
    d.items.forEach(p => { if (!validCoord(p.lat, p.lon)) { skipped++; return; } const c = p.qc_status === 'invalid' ? '#64748b' : p.has_anomaly ? '#f87171' : '#22d3ee';
      dot(p.lat, p.lon, c, p.has_anomaly ? 7 : 4).on('click', () => pick(p.id)).bindTooltip(`Float ${esc(p.wmo)} · cycle ${p.cycle ?? '?'} · ${fmt(p.time)}`).addTo(layer); pts.push([p.lat, p.lon]); });
    $('#cnt').textContent = `${pts.length} of ${d.total} profiles mapped` + (skipped ? ` (${skipped} invalid coordinates omitted)` : '');
    if (pts.length) m.fitBounds(pts, { padding: [20, 20] });
  }
  async function pick(id) { if (!sel.includes(id)) sel.push(id); if (sel.length > 4) sel.shift(); for (const i of sel) cache[i] ||= await api('/profiles/' + i); draw(); }
  function draw() {
    const cols = ['#22d3ee', '#f59e0b', '#a78bfa', '#34d399']; const t1 = [], t2 = [];
    sel.forEach((id, i) => { const p = cache[id], lv = p.levels;
      const f = k => lv.filter(l => l[k] !== null && l[k + '_status'] !== 'invalid' && l.depth !== null);
      const name = `${p.wmo} c${p.cycle ?? '?'} ${fmt(p.time).slice(0, 10)}`;
      const T = f('temperature'), S = f('salinity');
      t1.push({ x: T.map(l => l.temperature), y: T.map(l => l.depth), name, mode: 'lines+markers', line: { color: cols[i] }, marker: { size: 4 } });
      t2.push({ x: S.map(l => l.salinity), y: S.map(l => l.depth), name, mode: 'lines+markers', line: { color: cols[i] }, marker: { size: 4 } }); });
    plot('c1', t1, lay({ xaxis: ax('Temperature (°C)'), yaxis: ax('Depth (m)', { autorange: 'reversed' }), title: { text: 'Temperature vs depth', font: { size: 13 } } }));
    plot('c2', t2, lay({ xaxis: ax('Salinity (PSU)'), yaxis: ax('Depth (m)', { autorange: 'reversed' }), title: { text: 'Salinity vs depth', font: { size: 13 } } }));
    const p = cache[sel[sel.length - 1]];
    $('#tbl').innerHTML = `<p class="sub">Profile ${p.id} · ${esc(p.uid)} · ${p.lat}, ${p.lon} · ${fmt(p.time)} · ${badge(p.qc_status)} ${esc(p.qc_reason || '')}</p><table><thead><tr><th>Pressure</th><th>Depth</th><th>Temp</th><th>QC</th><th>Salinity</th><th>QC</th><th>Reason</th></tr></thead><tbody>${p.levels.map(l => `<tr><td>${n2(l.pressure, 0)}</td><td>${n2(l.depth, 1)}</td><td>${n2(l.temperature)}</td><td>${badge(l.temperature_status)}</td><td>${n2(l.salinity, 3)}</td><td>${badge(l.salinity_status)}</td><td>${esc(l.qc_reason || '')}</td></tr>`).join('')}</tbody></table>`;
  }
  $('#go').onclick = load; $('#clr').onclick = () => { sel = []; ['c1', 'c2'].forEach(i => Plotly.purge(i)); $('#tbl').innerHTML = '<div class="empty">Select a profile on the map.</div>'; };
  await load();
}

/* ---------------- anomalies ---------------- */
async function anomalies() {
  const regs = (await api('/regions')).regions;
  view().innerHTML = `<h1>Anomaly Monitoring</h1><p class="sub">Potential anomalies from the robust z-score detector. “Potential” = statistical outlier vs. baseline, not a validated ocean event.</p>
  <div class="card"><h2>Run detection</h2><div class="bar"><label>Region<select id="rr">${regs.map(r => `<option>${esc(r.name)}</option>`).join('')}</select></label>
  <label>Parameter<select id="rp"><option>temperature</option><option>salinity</option></select></label>
  <label>Window (days)<input id="rw" type="number" value="30" min="7" max="365" style="width:90px"></label>
  <label>|z| threshold<input id="rz" type="number" value="3.5" step="0.5" min="2" max="10" style="width:90px"></label>
  <button class="pri" id="run">Run detection</button></div><div id="res"></div></div>
  <div class="card" style="margin-top:14px"><div class="bar"><label>Region<select id="fr"><option value="">All</option>${regs.map(r => `<option>${esc(r.name)}</option>`).join('')}</select></label>
  <label>Severity<select id="fs"><option value="">All</option><option>low</option><option>moderate</option><option>high</option></select></label><span id="tot" class="sub" style="margin:0"></span></div>
  <div class="scroll" style="max-height:560px"><table><thead><tr><th>ID</th><th>Observed</th><th>Region</th><th>Param</th><th>Depth</th><th>Location</th><th>Observed</th><th>Baseline</th><th>Dev.</th><th>|z|</th><th>Severity</th><th>QC</th><th>Neighbours</th></tr></thead><tbody id="tb"></tbody></table></div></div>`;
  async function list() {
    const q = new URLSearchParams({ limit: 300 }); if ($('#fr').value) q.set('region', $('#fr').value); if ($('#fs').value) q.set('severity', $('#fs').value);
    const d = await api('/anomalies?' + q); $('#tot').textContent = `${d.total} potential anomalies`;
    $('#tb').innerHTML = d.items.map(a => `<tr class="click" onclick="location.hash='#/anomaly/${a.id}'"><td>#${a.id}</td><td>${fmt(a.obs_time)}</td><td>${esc(a.region)}</td><td>${a.parameter}</td><td>${a.depth_min}–${a.depth_max} m</td><td>${n2(a.lat, 1)}, ${n2(a.lon, 1)}</td><td>${n2(a.observed_value)}</td><td>${n2(a.baseline_value)}</td><td>${a.deviation >= 0 ? '+' : ''}${n2(a.deviation)}</td><td>${n2(Math.abs(a.robust_z), 1)}</td><td>${badge(a.severity)}</td><td>${badge(a.qc_status)}</td><td>${a.spatially_consistent ? '✔ consistent' : 'isolated'}</td></tr>`).join('') || '<tr><td colspan="13" class="empty">No anomalies for this filter.</td></tr>';
  }
  $('#fr').onchange = $('#fs').onchange = list;
  $('#run').onclick = async e => { e.target.disabled = true; $('#res').innerHTML = '<div class="loading">Running…</div>';
    try { const r = await api('/analytics/anomalies/run', { method: 'POST', body: { region: $('#rr').value, parameter: $('#rp').value, window_days: +$('#rw').value, z_threshold: +$('#rz').value } });
      $('#res').innerHTML = r.status === 'ok' ? `<div class="note">Evaluated <b>${r.profiles_evaluated}</b> profiles (${r.cells_evaluated} profile×depth-bin cells) from ${fmt(r.window_start)} · baseline ${esc(r.baseline_period)}. Flagged ${r.flagged_cells}; <b>${r.new_anomalies} new</b> stored (already-known ones are not duplicated).<br>ML cross-check: ${r.ml_crosscheck.status === 'ok' ? `Isolation Forest flagged ${r.ml_crosscheck.isolation_forest_flagged_profiles} profiles, statistical method ${r.ml_crosscheck.statistical_flagged_profiles}, overlap ${r.ml_crosscheck.overlap}.` : esc(r.ml_crosscheck.reason)}</div>` : `<div class="note warn">${esc(r.message)}</div>`;
      list(); } catch (err) { $('#res').innerHTML = `<div class="err">${esc(err.message)}</div>`; } e.target.disabled = false; };
  await list();
}

async function anomaly(id) {
  const a = await api('/anomalies/' + id), ev = a.evidence, b = ev.baseline, u = a.parameter === 'temperature' ? '°C' : 'PSU';
  const p = a.profile;
  view().innerHTML = `<p><a href="#/anomalies">← All anomalies</a></p><h1>Potential ${a.parameter} anomaly #${a.id} ${badge(a.severity)}</h1>
  <p class="sub">${esc(a.region)} · ${fmt(a.obs_time)} UTC · ${a.depth_min}–${a.depth_max} m</p>
  <div class="note ${ev.spatially_consistent ? '' : 'warn'}" style="margin-bottom:14px">${esc(a.explanation)}</div>
  <div class="grid g2"><div class="card"><h2>Details</h2><dl class="kv">
  <dt>Location</dt><dd>${n2(a.lat, 3)}, ${n2(a.lon, 3)} (profile #${p.id}, float ${esc(p.wmo)})</dd>
  <dt>Observed (bin mean)</dt><dd><b>${n2(a.observed_value)} ${u}</b> from ${ev.n_levels} valid levels</dd>
  <dt>Historical baseline</dt><dd>median ${n2(b.median)} ${u}, robust scale ${n2(b.scale)} (MAD ${n2(b.mad)}), n=${b.n}</dd>
  <dt>Baseline definition</dt><dd>${esc(b.period)} · same calendar month ±1 · this region &amp; depth bin</dd>
  <dt>Deviation</dt><dd><b>${a.deviation >= 0 ? '+' : ''}${n2(a.deviation)} ${u}</b> (robust z = ${n2(a.robust_z, 1)})</dd>
  <dt>Detection method</dt><dd>${esc(a.detection_method)} · threshold |z| ≥ ${ev.z_threshold}</dd>
  <dt>Data quality</dt><dd>${badge(a.qc_status)} only QC-valid levels used (suspect/invalid excluded)</dd>
  <dt>Uncertainty</dt><dd>${esc(a.uncertainty)}</dd><dt>Source</dt><dd>${esc(p.source)} · ${esc(p.uid)}</dd></dl>
  <p style="margin-top:12px"><button class="pri" onclick="location.hash='#/copilot/${a.id}'">✦ Ask Copilot to explain</button></p></div>
  <div class="card"><h2>Location &amp; nearby profiles (≤300 km, ±15 days)</h2><div id="m" class="map sm"></div></div></div>
  <div class="grid g2" style="margin-top:14px"><div class="card"><h2>This profile vs baseline, by depth bin</h2><div id="c1" class="chart"></div></div>
  <div class="card"><h2>${a.parameter} vs depth (this profile)</h2><div id="c2" class="chart"></div></div></div>
  <div class="card" style="margin-top:14px"><h2>Nearby observations (same depth bin)</h2><p class="sub">${ev.neighbors.length} examined, ${ev.neighbors_flagged} also beyond threshold → ${ev.spatially_consistent ? 'spatially consistent' : 'isolated / unconfirmed'}.</p>
  <div class="scroll"><table><thead><tr><th>Profile</th><th>Distance</th><th>Δ days</th><th>Value</th><th>z</th></tr></thead><tbody>${ev.neighbors.map(n => `<tr><td>#${n.profile_id}</td><td>${n.distance_km} km</td><td>${n.days_apart}</td><td>${n2(n.value)}</td><td>${n.z === null ? '—' : n2(n.z, 1)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No nearby profiles.</td></tr>'}</tbody></table></div></div>
  <div class="card" style="margin-top:14px"><h2>Possible interpretations &amp; limitations</h2><ul><li>A statistical outlier can reflect a real warm/cold feature (e.g. eddy), a regional change, or an instrument/data issue — this tool cannot distinguish these.</li>${ev.limitations.map(l => `<li>${esc(l)}</li>`).join('')}<li>No causal conclusion is drawn.</li></ul></div>`;
  const m = mkMap('m'); L.circle([a.lat, a.lon], { radius: 300000, color: '#3b82f6', weight: 1, fillOpacity: .05 }).addTo(m);
  const pts = [[a.lat, a.lon]]; ev.neighbors.forEach(n => { dot(n.lat, n.lon, n.z !== null && Math.abs(n.z) >= ev.z_threshold ? '#fb923c' : '#22d3ee', 6).bindTooltip(`#${n.profile_id}: ${n2(n.value)} (z ${n.z === null ? '—' : n2(n.z, 1)})`).addTo(m); pts.push([n.lat, n.lon]); });
  dot(a.lat, a.lon, '#f87171', 10).addTo(m); m.fitBounds(pts, { padding: [30, 30], maxZoom: 7 });
  const cmp = a.comparison;
  plot('c1', [{ x: cmp.map(c => c.label), y: cmp.map(c => c.median), mode: 'markers', name: `Baseline median ± ${ev.z_threshold}σ(robust)`, marker: { color: '#e2edf8', size: 9, symbol: 'diamond' }, error_y: { type: 'data', array: cmp.map(c => c.scale * ev.z_threshold), color: '#8aa6c1', thickness: 2, width: 8 } },
    { x: cmp.map(c => c.label), y: cmp.map(c => c.value), type: 'bar', name: 'This profile', marker: { color: cmp.map(c => Math.abs(c.z) >= ev.z_threshold ? '#f87171' : '#3b82f6') }, opacity: .8, width: .35 }],
    lay({ yaxis: ax(`${a.parameter} (${u})`), xaxis: ax('Depth bin'), barmode: 'overlay' }));
  const lv = p.levels.filter(l => l[a.parameter] !== null && l[a.parameter + '_status'] !== 'invalid' && l.depth !== null);
  plot('c2', [{ x: lv.map(l => l[a.parameter]), y: lv.map(l => l.depth), mode: 'lines+markers', name: 'Observed', line: { color: '#f87171' }, marker: { size: 4 } }],
    lay({ xaxis: ax(`${a.parameter} (${u})`), yaxis: ax('Depth (m)', { autorange: 'reversed' }), shapes: [{ type: 'rect', xref: 'paper', x0: 0, x1: 1, y0: a.depth_min, y1: a.depth_max, fillcolor: 'rgba(248,113,113,.12)', line: { width: 0 } }] }));
}

/* ---------------- forecast ---------------- */
const FORECAST_MODELS = {
  persistence: { label: 'Persistence', desc: 'Carries forward the most recent monthly mean.' },
  seasonal_climatology: { label: 'Seasonal climatology', desc: 'Historical average for each calendar month.' },
  linear_trend_seasonal: { label: 'Linear trend + seasonal', desc: 'Linear long-term trend combined with an annual seasonal cycle.' }
};

async function forecast() {
  const r = await api('/regions');
  view().innerHTML = `<h1>Forecasting</h1><p class="sub">Short-term statistical projections of monthly regional means by depth bin. Candidate models are compared on a chronological 6-month hold-out window and shown only when sufficient historical coverage exists.</p>
  <div class="card"><div class="bar"><label>Region<select id="fr">${r.regions.map(x => `<option>${esc(x.name)}</option>`).join('')}</select></label>
  <label>Parameter<select id="fp"><option value="temperature">Temperature</option><option value="salinity">Salinity</option></select></label>
  <label>Depth bin<select id="fd">${r.depth_bins.map((d, i) => `<option value="${i}" ${i === 1 ? 'selected' : ''}>${d}</option>`).join('')}</select></label>
  <label>Horizon (months)<input id="fh" type="number" min="1" max="12" value="6" style="width:90px"></label><button class="pri" id="go">Run forecast</button></div><div id="out"></div></div>`;
  async function runForecast() {
    const btn = $('#go'); btn.disabled = true; $('#out').innerHTML = '<div class="loading">Fitting models…</div>';
    try {
      const f = await api('/forecast', { method: 'POST', body: { region: $('#fr').value, parameter: $('#fp').value, depth_bin: +$('#fd').value, horizon: +$('#fh').value } });
      if (!f.available) { $('#out').innerHTML = `<div class="note warn"><b>Forecast unavailable.</b> ${esc(f.reason)}</div>`; }
      else {
        const bestInfo = FORECAST_MODELS[f.best_model] || { label: f.best_model, desc: '' };
        const f0 = f.forecast[0], f1 = f.forecast[f.forecast.length - 1];
        const half = f0.upper - f0.value;
        $('#out').innerHTML = `<div class="note" style="margin-bottom:14px"><b>Selected model: ${esc(bestInfo.label)}</b> for <b>${esc(f.region)}</b> ${esc(f.parameter)} (${esc(f.depth_bin)}). Projected values span <b>${fmtMonth(f0.month)}</b> (${n2(f0.value)} ${esc(f.unit)}) to <b>${fmtMonth(f1.month)}</b> (${n2(f1.value)} ${esc(f.unit)}), with an approximate ±${n2(half)} ${esc(f.unit)} interval.</div>
        <div id="fc" class="chart"></div>
        <div class="grid g2" style="margin-top:14px">
          <div>
            <h2>Model evaluation (hold-out: ${fmtMonth(f.test_period[0])} – ${fmtMonth(f.test_period[1])})</h2>
            <table><thead><tr><th>Model</th><th>MAE (${esc(f.unit)})</th><th>RMSE (${esc(f.unit)})</th></tr></thead>
            <tbody>${f.models.map(m => { const info = FORECAST_MODELS[m.name] || { label: m.name, desc: '' }; return `<tr><td><b>${esc(info.label)}</b> ${m.name === f.best_model ? badge('best', 'ok') : ''}<br><span class="sub" style="margin:0;font-size:12px">${esc(info.desc)}</span></td><td>${n2(m.mae)}</td><td>${n2(m.rmse)}</td></tr>`; }).join('')}</tbody></table>
            <p class="sub" style="margin:10px 0 0">Training window: ${fmtMonth(f.train_period[0])} – ${fmtMonth(f.train_period[1])} (${f.observed.length} valid months total). ${esc(f.interval_note)}</p>
          </div>
          <div class="note warn" style="align-self:start"><b>Methodological limitations</b><ul>${f.limitations.map(l => `<li>${esc(l)}</li>`).join('')}</ul></div>
        </div>`;
        const o = f.observed, p = f.forecast;
        plot('fc', [
          { x: o.map(d => d.month), y: o.map(d => d.value), name: 'Observed monthly mean', line: { color: '#22d3ee' } },
          { x: p.map(d => d.month), y: p.map(d => d.upper), line: { width: 0 }, showlegend: false, hoverinfo: 'skip' },
          { x: p.map(d => d.month), y: p.map(d => d.lower), fill: 'tonexty', fillcolor: 'rgba(251,191,36,.2)', line: { width: 0 }, name: 'Approx. 95% interval' },
          { x: p.map(d => d.month), y: p.map(d => d.value), name: `Forecast (${bestInfo.label})`, line: { color: '#fbbf24', dash: 'dash' }, mode: 'lines+markers' }
        ], lay({ yaxis: ax(`${cap(f.parameter)} (${f.unit}) — ${f.depth_bin}`), xaxis: ax('Month') }));
      }
    } catch (err) { $('#out').innerHTML = `<div class="err">${esc(err.message)}</div>`; }
    btn.disabled = false;
  }
  $('#go').onclick = runForecast;
  await runForecast();
}

/* ---------------- copilot ---------------- */
async function copilot(prefillId) {
  const sg = (await api('/copilot/suggestions')).items;
  view().innerHTML = `<h1>AI Copilot</h1><p class="sub">Answers are built from tool calls to the database and analytics — never from model memory.</p>
  <div class="card"><div class="chips">${sg.map(s => `<span class="chip">${esc(s)}</span>`).join('')}</div><div id="chat" class="chat"></div>
  <div class="row2"><input id="q" placeholder="Ask about ocean conditions, anomalies, evidence, forecasts…"><button class="pri" id="send">Send</button></div></div>`;
  const chat = $('#chat');
  const add = (cls, html) => { const d = document.createElement('div'); d.className = 'msg ' + cls; d.innerHTML = html; chat.appendChild(d); chat.scrollTop = chat.scrollHeight; return d; };
  add('a', 'Hello! I can look up anomalies, show the evidence behind an alert, compare regions, summarise data coverage and run forecasts. Try a suggestion above.');
  async function send(text) {
    if (!text.trim()) return; add('u', esc(text)); $('#q').value = ''; const w = add('a', '<i>Calling tools…</i>');
    try { const r = await api('/copilot/chat', { method: 'POST', body: { message: text } });
      const body = esc(r.answer).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
      const tools = r.tool_calls.map(t => `<span class="tool">tool: ${esc(t.tool)}(${esc(Object.entries(t.args).filter(([, v]) => v != null).map(([k, v]) => k + '=' + v).join(', '))})</span>`).join('');
      const links = [...new Set(r.sources.anomaly_ids)].map(i => `<a href="#/anomaly/${i}">anomaly #${i}</a>`).join(' · ');
      w.innerHTML = body + `<div style="margin-top:8px">${tools}</div>` + (links ? `<div class="sub" style="margin:6px 0 0">Sources: ${links}</div>` : '') + `<div class="sub" style="margin:4px 0 0;font-size:11px">mode: ${esc(r.mode)}</div>`;
    } catch (e) { w.innerHTML = `<span class="err">${esc(e.message)}</span>`; } }
  chat.parentElement.querySelectorAll('.chip').forEach(c => c.onclick = () => send(c.textContent));
  $('#send').onclick = () => send($('#q').value); $('#q').onkeydown = e => { if (e.key === 'Enter') send($('#q').value); };
  if (prefillId) send(`Explain anomaly ${prefillId} and show its evidence`);
}

/* ---------------- monitoring ---------------- */
async function monitoring() {
  const [mr, al, rg] = await Promise.all([api('/monitoring-regions'), api('/alerts?limit=50'), api('/regions')]);
  view().innerHTML = `<h1>Monitoring Regions</h1><p class="sub">Enabled regions are analysed automatically on a schedule (and on demand). New anomalies create one alert each — never duplicates.</p>
  <div class="grid g2"><div class="card"><h2>Create a monitored region</h2><div class="bar"><label>Preset<select id="pr"><option value="">Custom…</option>${rg.regions.filter(r => r.type === 'preset').map(r => `<option value='${JSON.stringify(r.bbox)}'>${esc(r.name)}</option>`).join('')}</select></label>
  <label>Name<input id="nm" placeholder="My region"></label></div><div class="bar">
  <label>Lat min<input id="a0" type="number" step="0.5" style="width:90px"></label><label>Lat max<input id="a1" type="number" step="0.5" style="width:90px"></label>
  <label>Lon min<input id="o0" type="number" step="0.5" style="width:90px"></label><label>Lon max<input id="o1" type="number" step="0.5" style="width:90px"></label></div>
  <div class="bar"><label>Parameters<select id="pm"><option value="temperature">temperature</option><option value="temperature,salinity">temperature + salinity</option></select></label>
  <label>Frequency (min)<input id="fq" type="number" value="60" min="5" style="width:90px"></label><button class="pri" id="mk">Create</button></div><div id="msg"></div></div>
  <div class="card"><h2>Regions</h2><div class="scroll"><table><thead><tr><th>Name</th><th>Bounds (lat, lon)</th><th>Params</th><th>Last run</th><th></th></tr></thead><tbody>${mr.items.map(r => `<tr><td>${esc(r.name)}<br>${badge(r.enabled ? 'enabled' : 'disabled', r.enabled ? 'ok' : 'acknowledged')}</td><td>${r.bbox[0]}…${r.bbox[1]}, ${r.bbox[2]}…${r.bbox[3]}</td><td>${r.parameters.join(', ')}</td><td>${fmt(r.last_run)}</td><td><button data-run="${r.id}">Run now</button> <button class="ghost" data-tg="${r.id}" data-en="${r.enabled}">${r.enabled ? 'Disable' : 'Enable'}</button></td></tr>`).join('') || '<tr><td colspan="5" class="empty">No regions yet.</td></tr>'}</tbody></table></div></div></div>
  <div class="card" style="margin-top:14px"><h2>Alert history (${al.total})</h2><div class="scroll"><table><thead><tr><th>Alert</th><th>Region</th><th>Observed</th><th>Summary</th><th>Severity</th><th>Status</th><th></th></tr></thead><tbody>${al.items.map(a => `<tr><td><a href="#/anomaly/${a.anomaly_id}">#${a.id} → anomaly ${a.anomaly_id}</a></td><td>${esc(a.region)}</td><td>${fmt(a.obs_time)}</td><td>${esc(a.summary)}</td><td>${badge(a.severity)}</td><td>${badge(a.status)}</td><td>${a.status === 'open' ? `<button class="ghost" data-ack="${a.id}">Acknowledge</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="7" class="empty">No alerts.</td></tr>'}</tbody></table></div></div>`;
  $('#pr').onchange = e => { if (!e.target.value) return; const b = JSON.parse(e.target.value); $('#a0').value = b[0]; $('#a1').value = b[1]; $('#o0').value = b[2]; $('#o1').value = b[3]; $('#nm').value ||= e.target.selectedOptions[0].text + ' (monitor)'; };
  $('#mk').onclick = async () => { try { await api('/monitoring-regions', { method: 'POST', body: { name: $('#nm').value, lat_min: +$('#a0').value, lat_max: +$('#a1').value, lon_min: +$('#o0').value, lon_max: +$('#o1').value, parameters: $('#pm').value.split(','), frequency_min: +$('#fq').value } }); monitoring(); }
    catch (e) { $('#msg').innerHTML = `<div class="err">${esc(e.message)}</div>`; } };
  document.querySelectorAll('[data-run]').forEach(b => b.onclick = async () => { b.disabled = true; b.textContent = 'Running…'; try { await api(`/monitoring-regions/${b.dataset.run}/run`, { method: 'POST' }); } catch (e) { alert(e.message); } monitoring(); });
  document.querySelectorAll('[data-tg]').forEach(b => b.onclick = async () => { await api('/monitoring-regions/' + b.dataset.tg, { method: 'PATCH', body: { enabled: b.dataset.en !== 'true' } }); monitoring(); });
  document.querySelectorAll('[data-ack]').forEach(b => b.onclick = async () => { await api(`/alerts/${b.dataset.ack}/ack`, { method: 'POST' }); monitoring(); });
}

/* ---------------- transparency ---------------- */
async function transparency() {
  const [mi, ds, qc] = await Promise.all([api('/model-info'), api('/data-sources'), api('/qc/summary')]);
  const kv = o => `<dl class="kv">${Object.entries(o).map(([k, v]) => `<dt>${esc(k.replace(/_/g, ' '))}</dt><dd>${typeof v === 'object' ? esc(JSON.stringify(v)) : esc(v)}</dd>`).join('')}</dl>`;
  view().innerHTML = `<h1>Data &amp; Model Transparency</h1><p class="sub">How the numbers were produced, and what they cannot tell you.</p>
  <div class="grid g2"><div class="card"><h2>Data sources</h2>${ds.sources.map(s => `<p><b>${esc(s.name)}</b> — ${esc(s.role)}<br><span class="sub">${esc(s.status)} · ${esc(s.auth || 'no auth')}<br>${esc(s.license_note)}</span></p>`).join('')}
  <h2>Recent ingestions</h2><table><thead><tr><th>Source</th><th>Started</th><th>Status</th><th>Inserted</th></tr></thead><tbody>${ds.recent_ingestions.map(l => `<tr><td>${esc(l.source)}</td><td>${fmt(l.started_at)}</td><td>${badge(l.status === 'ok' ? 'ok' : l.status, l.status === 'ok' ? 'ok' : 'invalid')}</td><td>${l.stats?.profiles_inserted ?? 0} profiles</td></tr>`).join('')}</tbody></table></div>
  <div class="card"><h2>Quality control</h2>${kv(mi.qc)}<h2 style="margin-top:12px">QC results (current database)</h2>${kv({ profiles: qc.profile_status, 'temperature levels': qc.temperature_status, 'salinity levels': qc.salinity_status })}
  <div class="scroll" style="max-height:160px"><table><thead><tr><th>Top QC reasons</th><th>#</th></tr></thead><tbody>${qc.top_reasons.map(r => `<tr><td>${esc(r.reason)}</td><td>${r.count}</td></tr>`).join('')}</tbody></table></div></div>
  <div class="card"><h2>Anomaly detection</h2>${kv(mi.anomaly_detection)}</div><div class="card"><h2>Forecasting</h2>${kv(mi.forecasting)}<h2 style="margin-top:12px">Copilot</h2>${kv(mi.copilot)}</div></div>
  <div class="card note warn" style="margin-top:14px"><h2>Known limitations</h2><ul>${mi.known_limitations.map(l => `<li>${esc(l)}</li>`).join('')}</ul></div>`;
}
