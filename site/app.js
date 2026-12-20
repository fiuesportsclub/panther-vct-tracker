"use strict";

const BUYS = ["Eco", "Semi-eco", "Semi-buy", "Full buy"];
const ADV_ORDER = ["-4", "-3", "-2", "-1", "Even", "+1", "+2", "+3", "+4"];
const CLOCK_ORDER = ["0-20s", "20-40s", "40-60s", "60-80s", "80-100s"];
const ALL = "All";
const $ = (id) => document.getElementById(id);
const pct = (a, b) => (b ? (100 * a) / b : null);
const fmtPct = (v) => (v == null ? "–" : `${v.toFixed(0)}%`);
const fmtInt = (v) => v.toLocaleString("en-US");
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

let DATA = null;
const filters = { region: ALL, event: ALL, patch: ALL, map: ALL, team: ALL };

/* ---------- tooltip ---------- */
const tip = $("tooltip");
document.addEventListener("pointermove", (e) => {
  const el = e.target.closest("[data-tip]");
  if (!el) { tip.hidden = true; return; }
  tip.textContent = el.dataset.tip;
  tip.hidden = false;
  const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  const y = Math.min(e.clientY + 14, window.innerHeight - tip.offsetHeight - 8);
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
});

/* ---------- colour for the diverging heatmap (win % around 50) ---------- */
function cssVar(name) {
  return getComputedStyle(document.querySelector(".viz-root")).getPropertyValue(name).trim();
}
function hexToLin(hex) {
  const n = parseInt(hex.replace("#", ""), 16);
  return [16, 8, 0].map((s) => { const c = ((n >> s) & 255) / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
}
function linToHex(lin) {
  return "#" + lin.map((c) => {
    const v = c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055;
    return Math.round(Math.max(0, Math.min(1, v)) * 255).toString(16).padStart(2, "0");
  }).join("");
}
function divergingColor(winPct) {
  const t = Math.max(-1, Math.min(1, (winPct - 50) / 40)); // saturates at 10% and 90%
  const mid = hexToLin(cssVar("--div-mid"));
  const pole = hexToLin(cssVar(t >= 0 ? "--div-pos" : "--div-neg"));
  const a = Math.abs(t);
  const lin = mid.map((m, i) => m + (pole[i] - m) * a);
  const lum = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
  return { bg: linToHex(lin), fg: lum > 0.22 ? "#191919" : "#ffffff" };
}

/* ---------- filtering ---------- */
function match(row, keys = ["region", "event", "patch", "map"]) {
  return keys.every((k) => filters[k] === ALL || row[k] === filters[k]);
}
function fillSelect(id, values, key) {
  const sel = $(id);
  const keep = filters[key];
  const opts = [ALL, ...[...new Set(values)].filter(Boolean).sort()];
  sel.innerHTML = opts.map((v) => `<option${v === keep ? " selected" : ""}>${esc(v)}</option>`).join("");
  if (!opts.includes(keep)) filters[key] = ALL;
  sel.onchange = () => { filters[key] = sel.value; render(); };
}
function setupFilters() {
  const rows = [...DATA.comps, ...DATA.buys, ...DATA.ults];
  fillSelect("f-region", rows.map((r) => r.region), "region");
  fillSelect("f-event", rows.map((r) => r.event), "event");
  fillSelect("f-patch", rows.map((r) => r.patch), "patch");
  fillSelect("f-map", rows.map((r) => r.map), "map");
  fillSelect("f-team", DATA.buys.map((r) => r.team), "team");
  $("min-picks").oninput = render;
}

function barCell(value, tipText) {
  const w = value == null ? 0 : Math.max(0, Math.min(100, value));
  return `<div class="bar-cell" data-tip="${esc(tipText)}"><div class="track"><div class="fill" style="width:${w}%"></div></div><span class="val">${fmtPct(value)}</span></div>`;
}

/* ---------- sections ---------- */
function renderKpis() {
  const c = DATA.counts;
  const items = [
    [c.series, "Series stored"],
    [c.maps, "Maps stored"],
    [c.rounds_with_economy, "Rounds with economy (live only)"],
    [c.ults, "Ults captured (live only)"],
  ];
  $("kpis").innerHTML = items.map(([v, l]) => `<div class="kpi"><div class="v">${fmtInt(v)}</div><div class="l">${l}</div></div>`).join("");
  $("updated").textContent = `Updated ${new Date(DATA.generated_at).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}.`;
  $("sample-banner").hidden = !DATA.sample;
}

function renderComps() {
  const rows = DATA.comps.filter((r) => match(r));
  const teamsOnMap = {};
  const byComp = new Map();
  for (const r of rows) {
    teamsOnMap[r.map] = (teamsOnMap[r.map] || 0) + r.maps;
    const key = r.map + "|" + r.comp.join(",");
    const a = byComp.get(key) || { map: r.map, comp: r.comp, maps: 0, map_wins: 0, rounds: 0, rounds_won: 0, atk_rounds: 0, atk_won: 0, def_rounds: 0, def_won: 0 };
    for (const k of ["maps", "map_wins", "rounds", "rounds_won", "atk_rounds", "atk_won", "def_rounds", "def_won"]) a[k] += r[k] || 0;
    byComp.set(key, a);
  }
  const min = Math.max(1, +$("min-picks").value || 1);
  const list = [...byComp.values()].filter((a) => a.maps >= min)
    .sort((a, b) => (a.map === b.map ? b.maps - a.maps : a.map.localeCompare(b.map)));
  const table = $("comps");
  if (!list.length) { table.innerHTML = `<tr><td class="empty">No comps match these filters.</td></tr>`; return; }
  table.innerHTML = `<thead><tr><th>Map</th><th>Comp</th><th class="num">Picks</th><th class="num">Pick rate</th>
    <th>Map win rate</th><th class="num">Round win</th><th class="num">Attack</th><th class="num">Defense</th></tr></thead><tbody>` +
    list.slice(0, 200).map((a) => {
      const mw = pct(a.map_wins, a.maps);
      return `<tr><td>${esc(a.map)}</td>
        <td><div class="agents">${a.comp.map((g) => `<span class="agent">${esc(g)}</span>`).join("")}</div></td>
        <td class="num">${a.maps}</td>
        <td class="num">${fmtPct(pct(a.maps, teamsOnMap[a.map]))}</td>
        <td>${barCell(mw, `${a.map_wins} wins in ${a.maps} maps`)}</td>
        <td class="num" data-tip="${a.rounds_won} of ${a.rounds} rounds">${fmtPct(pct(a.rounds_won, a.rounds))}</td>
        <td class="num" data-tip="${a.atk_won} of ${a.atk_rounds} attack rounds">${fmtPct(pct(a.atk_won, a.atk_rounds))}</td>
        <td class="num" data-tip="${a.def_won} of ${a.def_rounds} defense rounds">${fmtPct(pct(a.def_won, a.def_rounds))}</td></tr>`;
    }).join("") + "</tbody>";
}

function meters(el, rows) {
  if (!rows.some((r) => r.n)) { el.innerHTML = `<div class="empty">No rounds captured for these filters yet.</div>`; return; }
  el.innerHTML = rows.map((r) => {
    const v = pct(r.won, r.n);
    return `<div class="row" data-tip="${esc(`${r.label}: ${r.won} of ${r.n} rounds won`)}"><span>${esc(r.label)}</span>
      <div class="track"><div class="fill" style="width:${v ?? 0}%"></div></div>
      <span class="fig">${fmtPct(v)} <span class="muted">n=${r.n}</span></span></div>`;
  }).join("");
}

function renderBuys() {
  const t = DATA.buy_thresholds;
  $("buy-note").textContent = `Buy type comes from the team's total loadout value while all ten players were still alive: ` +
    t.map((b, i) => `${b.name} ${i + 1 < t.length ? `${fmtInt(b.min_loadout)}–${fmtInt(t[i + 1].min_loadout - 1)}` : `${fmtInt(b.min_loadout)}+`}`).join(", ") +
    ` credits. Pistol rounds (1 and 13) are left out. Only matches the tracker captured live are included.`;
  const rows = DATA.buys.filter((r) => match(r, ["region", "event", "patch", "map", "team"]));
  const cell = {};
  const own = {};
  for (const r of rows) {
    const k = r.buy + "|" + r.opp_buy;
    cell[k] = cell[k] || { n: 0, won: 0 };
    cell[k].n += r.rounds; cell[k].won += r.won;
    own[r.buy] = own[r.buy] || { n: 0, won: 0 };
    own[r.buy].n += r.rounds; own[r.buy].won += r.won;
  }
  const table = $("buy-matrix");
  table.innerHTML = `<thead><tr><th></th>${BUYS.map((b) => `<th>vs ${esc(b)}</th>`).join("")}</tr></thead><tbody>` +
    BUYS.map((mine) => `<tr><th class="row">${esc(mine)}</th>${BUYS.map((theirs) => {
      const c = cell[mine + "|" + theirs];
      if (!c || !c.n) return `<td class="muted" data-tip="No ${mine} vs ${theirs} rounds">–</td>`;
      const v = pct(c.won, c.n);
      const col = divergingColor(v);
      return `<td style="background:${col.bg};color:${col.fg}" data-tip="${esc(`${mine} vs ${theirs}: won ${c.won} of ${c.n} rounds`)}">${fmtPct(v)}<small>n=${c.n}</small></td>`;
    }).join("")}</tr>`).join("") + "</tbody>";
  const lo = divergingColor(10).bg, mid = divergingColor(50).bg, hi = divergingColor(90).bg;
  $("heat-legend").innerHTML = `<span>10%</span><span class="ramp" style="background:linear-gradient(90deg,${lo},${mid},${hi})"></span><span>90% round win rate</span>`;
  meters($("buy-meters"), BUYS.map((b) => ({ label: b, n: own[b]?.n || 0, won: own[b]?.won || 0 })));
}

function renderUlts() {
  const rows = DATA.ults.filter((r) => match(r));
  const agents = new Map(), adv = {}, clock = {};
  for (const r of rows) {
    const a = agents.get(r.agent) || { agent: r.agent, uses: 0, decided: 0, won: 0, ahead: 0, even: 0, behind: 0, buys: {} };
    a.uses += r.uses; a.decided += r.decided || 0; a.won += r.round_won || 0;
    if (r.advantage === "Even") a.even += r.uses; else if (r.advantage.startsWith("+")) a.ahead += r.uses; else if (r.advantage.startsWith("-")) a.behind += r.uses;
    a.buys[r.buy] = (a.buys[r.buy] || 0) + r.uses;
    agents.set(r.agent, a);
    adv[r.advantage] = adv[r.advantage] || { n: 0, won: 0 };
    adv[r.advantage].n += r.decided || 0; adv[r.advantage].won += r.round_won || 0;
    clock[r.clock] = (clock[r.clock] || 0) + r.uses;
  }
  const clean = {};
  for (const r of (DATA.ult_rounds || []).filter((x) => match(x) && !x.mirror)) {
    clean[r.agent] = clean[r.agent] || { n: 0, won: 0 };
    clean[r.agent].n += r.rounds; clean[r.agent].won += r.won;
  }
  const list = [...agents.values()].sort((a, b) => b.uses - a.uses);
  const table = $("ult-agents");
  if (!list.length) {
    table.innerHTML = `<tr><td class="empty">No ults captured for these filters yet. Ult data only comes from matches the tracker watched live.</td></tr>`;
  } else {
    table.innerHTML = `<thead><tr><th>Agent</th><th class="num">Ults</th><th>Round won after ult</th><th class="num">No mirror</th>
      <th class="num">Used ahead</th><th class="num">Even</th><th class="num">Behind</th><th>Most common buy</th></tr></thead><tbody>` +
      list.map((a) => {
        const top = Object.entries(a.buys).sort((x, y) => y[1] - x[1])[0];
        return `<tr><td>${esc(a.agent)}</td><td class="num">${a.uses}</td>
          <td>${barCell(pct(a.won, a.decided), `${a.won} of ${a.decided} rounds won after a ${a.agent} ult`)}</td>
          <td class="num" data-tip="${esc(`${clean[a.agent]?.won || 0} of ${clean[a.agent]?.n || 0} rounds, leaving out rounds where both teams used a ${a.agent} ult`)}">${fmtPct(pct(clean[a.agent]?.won || 0, clean[a.agent]?.n || 0))}</td>
          <td class="num">${fmtPct(pct(a.ahead, a.uses))}</td><td class="num">${fmtPct(pct(a.even, a.uses))}</td>
          <td class="num">${fmtPct(pct(a.behind, a.uses))}</td>
          <td>${esc(top ? `${top[0]} (${fmtPct(pct(top[1], a.uses))})` : "–")}</td></tr>`;
      }).join("") + "</tbody>";
  }
  meters($("ult-adv"), ADV_ORDER.filter((k) => adv[k]).map((k) => ({ label: k === "Even" ? "Even" : `${k} players`, n: adv[k].n, won: adv[k].won })));
  const totalClock = Object.values(clock).reduce((s, v) => s + v, 0);
  const el = $("ult-clock");
  if (!totalClock) { el.innerHTML = `<div class="empty">No ults captured for these filters yet.</div>`; return; }
  el.innerHTML = CLOCK_ORDER.filter((k) => clock[k]).map((k) => {
    const v = pct(clock[k], totalClock);
    return `<div class="row" data-tip="${esc(`${clock[k]} ults with ${k} on the clock`)}"><span>${k}</span>
      <div class="track"><div class="fill" style="width:${v}%"></div></div><span class="fig">${fmtPct(v)} <span class="muted">n=${clock[k]}</span></span></div>`;
  }).join("");
}

let ultAgent = "Neon";
function renderUltPick() {
  const rows = (DATA.ult_rounds || []).filter((r) => match(r));
  const agents = [...new Set([...(DATA.ult_rounds || []).map((r) => r.agent), "Neon"])].sort();
  const sel = $("f-ult-agent");
  sel.innerHTML = agents.map((a) => `<option${a === ultAgent ? " selected" : ""}>${esc(a)}</option>`).join("");
  sel.onchange = () => { ultAgent = sel.value; renderUltPick(); };
  const sum = (mirror) => rows.filter((r) => r.agent === ultAgent && r.mirror === mirror)
    .reduce((a, r) => ({ n: a.n + r.rounds, won: a.won + r.won }), { n: 0, won: 0 });
  const clean = sum(false), mirror = sum(true);
  const tiles = [
    [fmtPct(pct(clean.won, clean.n)), `Rounds won after a ${ultAgent} ult (no mirror)`],
    [fmtInt(clean.n), "Team-rounds counted"],
    [fmtInt(mirror.n / 2), "Mirror rounds left out"],
  ];
  $("ult-pick-result").innerHTML = clean.n || mirror.n
    ? tiles.map(([v, l]) => `<div class="kpi"><div class="v">${v}</div><div class="l">${esc(l)}</div></div>`).join("")
    : `<div class="empty">No ${esc(ultAgent)} ults captured for these filters yet. Ult data only comes from matches the tracker watched live.</div>`;
}

function render() {
  renderComps();
  renderBuys();
  renderUlts();
  renderUltPick();
}

fetch("data.json", { cache: "no-cache" })
  .then((r) => { if (!r.ok) throw new Error(`data.json: HTTP ${r.status}`); return r.json(); })
  .then((d) => { DATA = d; renderKpis(); setupFilters(); render(); })
  .catch((e) => { document.querySelector("main, .viz-root").insertAdjacentHTML("beforeend", `<p class="banner">Could not load data: ${esc(e.message)}</p>`); });
