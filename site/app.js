"use strict";

const ALL = "All";

let DATA = null;
const filters = { region: ALL, event: ALL, patch: ALL, map: ALL };

/* ---------- filtering ---------- */
function match(row) {
  return ["region", "event", "patch", "map"].every((k) => filters[k] === ALL || row[k] === filters[k]);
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
  const rows = DATA.ult_rounds; // only offer choices that have ult data
  fillSelect("f-region", rows.map((r) => r.region), "region");
  fillSelect("f-event", rows.map((r) => r.event), "event");
  fillSelect("f-patch", rows.map((r) => r.patch), "patch");
  fillSelect("f-map", rows.map((r) => r.map), "map");
}

/* ---------- sections ---------- */
function renderKpis() {
  const c = DATA.counts;
  const items = [
    [c.series, "Series stored"],
    [c.maps, "Maps with a complete record"],
    [c.rounds_with_economy, "Rounds with economy (live only)"],
    [c.ults, "Ults captured (live only)"],
  ];
  $("kpis").innerHTML = items.map(([v, l]) => `<div class="kpi"><div class="v">${fmtInt(v)}</div><div class="l">${l}</div></div>`).join("");
  $("updated").textContent = `Updated ${new Date(DATA.generated_at).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}.`;
  $("sample-banner").hidden = !DATA.sample;
}

/* Round win rate by ult: one row for every agent in the data, even with no ults yet. */
const ULT_COLUMNS = [
  { key: "agent", label: "Agent" },
  { key: "all", label: "All rounds" },
  { key: "clean", label: "Without mirrors" },
  { key: "mirror", label: "Mirrors only" },
  { key: "first", label: "Ulted first in mirror" },
];
const ultSort = { key: "all", by: "n", desc: true };
function renderUltWinRates() {
  const names = [...DATA.comps.flatMap((r) => r.comp), ...DATA.ult_rounds.map((r) => r.agent)];
  const agents = new Map([...new Set(names)].filter((a) => a && a !== "?").map((a) => [a, {
    agent: a, all: { n: 0, won: 0 }, clean: { n: 0, won: 0 }, mirror: { n: 0, won: 0 }, first: { n: 0, won: 0 },
  }]));
  for (const r of DATA.ult_rounds.filter((x) => match(x) && agents.has(x.agent))) {
    const a = agents.get(r.agent);
    const split = r.mirror == null ? [] : [r.mirror ? "mirror" : "clean"]; // null: can't tell if it was a mirror
    for (const k of ["all", ...split]) { a[k].n += r.rounds; a[k].won += r.won; }
    a.first.n += r.first_rounds || 0; a.first.won += r.first_won || 0;
  }
  const { key, by, desc } = ultSort;
  const value = (a) => (by === "n" ? a[key].n || null : pct(a[key].won, a[key].n));
  const list = [...agents.values()].sort((a, b) => {
    const names = a.agent.localeCompare(b.agent);
    if (key === "agent") return desc ? -names : names;
    const x = value(a), y = value(b);
    if (x == null || y == null) return (x == null) - (y == null) || names; // no data goes last either way
    return (desc ? y - x : x - y) || b[key].n - a[key].n || names;
  });
  const head = (k, b, label, num) => {
    const on = key === k && by === b;
    return `<th${num ? ' class="num"' : ""}${on ? ` aria-sort="${desc ? "descending" : "ascending"}"` : ""}>` +
      `<button type="button" class="sort" data-key="${k}" data-by="${b}">${label}${on ? (desc ? " ▼" : " ▲") : ""}</button></th>`;
  };
  const tips = {
    all: (a, c) => `${a} ult used: won ${c.won} of ${c.n} rounds, mirrors included`,
    clean: (a, c) => `Only one team used a ${a} ult: that team won ${c.won} of ${c.n} rounds`,
    mirror: (a, c) => `Both teams used a ${a} ult in ${c.n / 2} rounds (each counts once per team)`,
    first: (a, c) => `The team that used its ${a} ult first won ${c.won} of ${c.n} mirror rounds`,
  };
  const table = $("ult-winrates");
  table.innerHTML = `<thead><tr>${ULT_COLUMNS.map((c) => (c.key === "agent"
    ? head("agent", "name", c.label)
    : head(c.key, "rate", c.label) + head(c.key, "n", "Rounds", true))).join("")}</tr></thead><tbody>` +
    list.map((a) => `<tr><td>${esc(a.agent)}</td>${ULT_COLUMNS.slice(1).map(({ key: k }) =>
      (a[k].n ? `<td>${barCell(pct(a[k].won, a[k].n), tips[k](a.agent, a[k]))}</td><td class="num">${a[k].n}</td>`
        : `<td class="muted" data-tip="No rounds captured for these filters yet">–</td><td></td>`),
    ).join("")}</tr>`).join("") + "</tbody>";
  table.querySelectorAll("button.sort").forEach((b) => {
    b.onclick = () => {
      const same = ultSort.key === b.dataset.key && ultSort.by === b.dataset.by;
      ultSort.desc = same ? !ultSort.desc : b.dataset.key !== "agent";
      ultSort.key = b.dataset.key; ultSort.by = b.dataset.by;
      renderUltWinRates();
      table.querySelector(`button[data-key="${ultSort.key}"][data-by="${ultSort.by}"]`).focus();
    };
  });
}

function render() {
  renderUltWinRates();
}

fetch("data.json", { cache: "no-cache" })
  .then((r) => { if (!r.ok) throw new Error(`data.json: HTTP ${r.status}`); return r.json(); })
  .then((d) => { DATA = d; renderKpis(); setupFilters(); render(); })
  .catch((e) => { document.querySelector("main, .viz-root").insertAdjacentHTML("beforeend", `<p class="banner">Could not load data: ${esc(e.message)}</p>`); });
