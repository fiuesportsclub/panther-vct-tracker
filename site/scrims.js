"use strict";

/* Team scrims page. Until Riot approves the app, the data below is made up by a seeded generator.
   Once Sign in with Riot is live, the backend will build the same shape from VAL-MATCH-V1 match data:
   roundResults[].playerStats[].economy.loadoutValue (buy types), roundResults[].playerStats[].ability.ultimateEffects
   (ult use per round), roundResults[].roundResultCode (how the round ended), players[].characterId (comps).
   Only our team's players are ever named; the other team appears only as a team total. */

const ALL = "All";
const BUY_FLOORS = [["Eco", 0], ["Semi-eco", 5000], ["Semi-buy", 10000], ["Full buy", 20000]];
const PISTOLS = new Set([1, 13]);
const WIN_TYPES = ["Elimination", "Spike detonated", "Spike defused", "Time ran out"];
const filters = { map: ALL, side: ALL };
let DATA = null;

const buyType = (v) => BUY_FLOORS.reduce((label, [name, floor]) => (v >= floor ? name : label), "Eco");
const sideName = (s) => (s === "atk" ? "Attack" : "Defense");

/* ---------- made-up sample data ---------- */
function mulberry32(seed) {
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function sampleData() {
  const rnd = mulberry32(2027);
  const pick = (arr) => arr[Math.floor(rnd() * arr.length)];
  const COMPS = {
    Ascent: [["Jett", "Sova", "KAY/O", "Omen", "Killjoy"], ["Raze", "Sova", "Breach", "Astra", "Cypher"]],
    Bind: [["Raze", "Skye", "Brimstone", "Viper", "Cypher"], ["Yoru", "Gekko", "Harbor", "Viper", "Deadlock"]],
    Haven: [["Jett", "Sova", "Breach", "Omen", "Killjoy"], ["Neon", "Fade", "Breach", "Clove", "Cypher"]],
    Lotus: [["Raze", "Fade", "Breach", "Omen", "Killjoy"], ["Neon", "Gekko", "Tejo", "Clove", "Vyse"]],
    Split: [["Raze", "Skye", "Breach", "Astra", "Cypher"], ["Yoru", "Tejo", "Breach", "Omen", "Viper"]],
  };
  const OPPONENTS = ["Opponent team A", "Opponent team B", "Opponent team C", "Opponent team D"];
  const scrims = [];
  const start = Date.UTC(2027, 0, 12);
  for (let i = 0; i < 18; i++) {
    const map = pick(Object.keys(COMPS));
    const comp = pick(COMPS[map]);
    const firstSide = rnd() < 0.5 ? "atk" : "def";
    const rounds = [];
    let us = 0, them = 0, ourBank = 800, theirBank = 800;
    for (let n = 1; ; n++) {
      const half = n <= 12 ? 0 : n <= 24 ? 1 : n % 2;
      const side = half === 0 ? firstSide : firstSide === "atk" ? "def" : "atk";
      const ourLoad = PISTOLS.has(n) ? 3200 + Math.floor(rnd() * 900) : Math.min(24500, Math.max(1500, ourBank + Math.floor(rnd() * 3000)));
      const theirLoad = PISTOLS.has(n) ? 3200 + Math.floor(rnd() * 900) : Math.min(24500, Math.max(1500, theirBank + Math.floor(rnd() * 3000)));
      const edge = (ourLoad - theirLoad) / 40000 + (side === "def" ? 0.03 : -0.01);
      const won = rnd() < 0.52 + edge;
      const ults = comp.filter(() => rnd() < (ourLoad >= 20000 ? 0.13 : 0.06));
      const r = rnd();
      const how = side === "atk"
        ? (won ? (r < 0.6 ? 0 : 1) : (r < 0.55 ? 0 : r < 0.8 ? 2 : 3))
        : (won ? (r < 0.6 ? 0 : r < 0.8 ? 2 : 3) : (r < 0.6 ? 0 : 1));
      rounds.push({ n, side, won, our_loadout: ourLoad, their_loadout: theirLoad, ults, how: WIN_TYPES[how] });
      // Rough economy: winners full buy; losers save after a lost buy round, then buy again.
      const next = (win, load) => (PISTOLS.has(n) ? (win ? 12000 : 1500) : win ? 21000 : load >= 15000 ? 2500 : 17500);
      if (won) us++; else them++;
      ourBank = next(won, ourLoad); theirBank = next(!won, theirLoad);
      if ((us >= 13 || them >= 13) && Math.abs(us - them) >= 2) break;
    }
    scrims.push({
      date: new Date(start + i * 3.5 * 86400000).toISOString().slice(0, 10),
      map, opponent: pick(OPPONENTS), comp, rounds,
    });
  }
  const mine = [
    ["2027-03-09", "Team scrim (custom)", "Lotus", "Omen", "18/12/7", 241, "Won 13–9"],
    ["2027-03-08", "Competitive", "Bind", "Viper", "14/15/6", 198, "Lost 10–13"],
    ["2027-03-05", "Team scrim (custom)", "Haven", "Omen", "21/14/4", 266, "Won 13–11"],
    ["2027-03-04", "Unrated", "Split", "Astra", "9/13/11", 162, "Lost 6–13"],
    ["2027-03-02", "Team scrim (custom)", "Ascent", "Omen", "16/16/9", 219, "Lost 11–13"],
  ].map(([date, mode, map, agent, kda, acs, result]) => ({ date, mode, map, agent, kda, acs, result }));
  return { sample: true, members_opted_in: 9, scrims: scrims.reverse(), mine };
}

/* ---------- filters ---------- */
function fill(id, values, key) {
  const sel = $(id);
  sel.innerHTML = [ALL, ...values].map((v) => `<option${v === filters[key] ? " selected" : ""}>${esc(v)}</option>`).join("");
  sel.onchange = () => { filters[key] = sel.value; render(); };
}
const mapOk = (s) => filters.map === ALL || s.map === filters.map;
const sideOk = (r) => filters.side === ALL || sideName(r.side) === filters.side;
function rows() {
  const out = [];
  for (const s of DATA.scrims.filter(mapOk)) for (const r of s.rounds.filter(sideOk)) out.push({ s, r });
  return out;
}

/* ---------- sections ---------- */
function score(s) {
  const us = s.rounds.filter((r) => r.won).length;
  return { us, them: s.rounds.length - us };
}

function renderKpis() {
  const scrims = DATA.scrims.filter(mapOk);
  const rr = rows();
  const mapsWon = scrims.filter((s) => { const x = score(s); return x.us > x.them; }).length;
  const items = [
    [fmtInt(scrims.length), "Maps played"],
    [fmtPct(pct(mapsWon, scrims.length)), "Maps won"],
    [fmtInt(rr.length), "Rounds"],
    [fmtPct(pct(rr.filter((x) => x.r.won).length, rr.length)), "Rounds won"],
    [fmtInt(DATA.members_opted_in), "Members sharing data"],
  ];
  $("kpis").innerHTML = items.map(([v, l]) => `<div class="kpi"><div class="v">${v}</div><div class="l">${l}</div></div>`).join("");
}

function renderRecent() {
  const list = DATA.scrims.filter(mapOk).slice(0, 12);
  $("recent").innerHTML = `<thead><tr><th>Date</th><th>Map</th><th>Opponent</th><th class="num">Score</th><th>Our comp</th><th class="num">Pistols won</th></tr></thead><tbody>` +
    list.map((s) => {
      const x = score(s);
      const pistols = s.rounds.filter((r) => PISTOLS.has(r.n));
      return `<tr><td>${esc(s.date)}</td><td>${esc(s.map)}</td><td>${esc(s.opponent)}</td>
        <td class="num"><span class="${x.us > x.them ? "win" : "loss"}">${x.us}–${x.them}</span></td>
        <td><div class="agents">${s.comp.map((g) => `<span class="agent">${esc(g)}</span>`).join("")}</div></td>
        <td class="num">${pistols.filter((r) => r.won).length} of ${pistols.length}</td></tr>`;
    }).join("") + "</tbody>";
}

function renderComps() {
  const by = new Map();
  for (const s of DATA.scrims.filter(mapOk)) {
    const key = s.map + "|" + s.comp.join(",");
    const a = by.get(key) || { map: s.map, comp: s.comp, maps: 0, wins: 0, atk: [0, 0], def: [0, 0] };
    const x = score(s);
    a.maps++; if (x.us > x.them) a.wins++;
    for (const r of s.rounds) { a[r.side][0] += r.won ? 1 : 0; a[r.side][1]++; }
    by.set(key, a);
  }
  const list = [...by.values()].sort((a, b) => (a.map === b.map ? b.maps - a.maps : a.map.localeCompare(b.map)));
  const table = $("comps");
  if (!list.length) { table.innerHTML = `<tr><td class="empty">No scrims on this map yet.</td></tr>`; return; }
  table.innerHTML = `<thead><tr><th>Map</th><th>Comp</th><th class="num">Maps</th><th>Map win rate</th><th class="num">Round win</th><th class="num">Attack</th><th class="num">Defense</th></tr></thead><tbody>` +
    list.map((a) => {
      const rw = a.atk[0] + a.def[0], rn = a.atk[1] + a.def[1];
      return `<tr><td>${esc(a.map)}</td><td><div class="agents">${a.comp.map((g) => `<span class="agent">${esc(g)}</span>`).join("")}</div></td>
        <td class="num">${a.maps}</td><td>${barCell(pct(a.wins, a.maps), `${a.wins} wins in ${a.maps} maps`)}</td>
        <td class="num" data-tip="${rw} of ${rn} rounds">${fmtPct(pct(rw, rn))}</td>
        <td class="num" data-tip="${a.atk[0]} of ${a.atk[1]} attack rounds">${fmtPct(pct(a.atk[0], a.atk[1]))}</td>
        <td class="num" data-tip="${a.def[0]} of ${a.def[1]} defense rounds">${fmtPct(pct(a.def[0], a.def[1]))}</td></tr>`;
    }).join("") + "</tbody>";
}

function renderBuys() {
  $("buy-note").textContent = "Buy type comes from each team's total loadout value at the start of the round: " +
    BUY_FLOORS.map(([name, floor], i) => (i + 1 < BUY_FLOORS.length ? `${name} ${fmtInt(floor)}–${fmtInt(BUY_FLOORS[i + 1][1] - 1)}` : `${name} ${fmtInt(floor)}+`)).join(", ") +
    " credits, the same cutoffs as the Pro stats page. Pistol rounds (1 and 13) are shown on their own.";
  const cell = {}, own = {}, pistol = { Attack: { n: 0, won: 0 }, Defense: { n: 0, won: 0 } };
  for (const { r } of rows()) {
    if (PISTOLS.has(r.n)) { const p = pistol[sideName(r.side)]; p.n++; p.won += r.won ? 1 : 0; continue; }
    const mine = buyType(r.our_loadout), theirs = buyType(r.their_loadout);
    const k = mine + "|" + theirs;
    cell[k] = cell[k] || { n: 0, won: 0 }; cell[k].n++; cell[k].won += r.won ? 1 : 0;
    own[mine] = own[mine] || { n: 0, won: 0 }; own[mine].n++; own[mine].won += r.won ? 1 : 0;
  }
  $("buy-matrix").innerHTML = `<thead><tr><th></th>${BUYS.map((b) => `<th>vs ${esc(b)}</th>`).join("")}</tr></thead><tbody>` +
    BUYS.map((mine) => `<tr><th class="row">${esc(mine)}</th>${BUYS.map((theirs) => {
      const c = cell[mine + "|" + theirs];
      if (!c || !c.n) return `<td class="muted" data-tip="No ${mine} vs ${theirs} rounds">–</td>`;
      const v = pct(c.won, c.n), col = divergingColor(v);
      return `<td style="background:${col.bg};color:${col.fg}" data-tip="${esc(`${mine} vs ${theirs}: won ${c.won} of ${c.n} rounds`)}">${fmtPct(v)}<small>n=${c.n}</small></td>`;
    }).join("")}</tr>`).join("") + "</tbody>";
  const lo = divergingColor(10).bg, mid = divergingColor(50).bg, hi = divergingColor(90).bg;
  $("heat-legend").innerHTML = `<span>10%</span><span class="ramp" style="background:linear-gradient(90deg,${lo},${mid},${hi})"></span><span>90% round win rate</span>`;
  meters($("buy-meters"), BUYS.map((b) => ({ label: b, n: own[b]?.n || 0, won: own[b]?.won || 0 })));
  meters($("pistol-meters"), ["Attack", "Defense"].filter((s) => filters.side === ALL || filters.side === s)
    .map((s) => ({ label: `${s} pistol`, n: pistol[s].n, won: pistol[s].won })));
}

function renderUlts() {
  const by = new Map();
  for (const { s, r } of rows()) {
    for (const agent of s.comp) {
      const a = by.get(agent) || { agent, ults: 0, with: [0, 0], without: [0, 0], full: 0 };
      const used = r.ults.includes(agent);
      const bucket = used ? a.with : a.without;
      bucket[0] += r.won ? 1 : 0; bucket[1]++;
      if (used) { a.ults++; if (buyType(r.our_loadout) === "Full buy") a.full++; }
      by.set(agent, a);
    }
  }
  const list = [...by.values()].filter((a) => a.ults).sort((a, b) => b.ults - a.ults);
  const table = $("ults");
  if (!list.length) { table.innerHTML = `<tr><td class="empty">No ults recorded for these filters.</td></tr>`; return; }
  table.innerHTML = `<thead><tr><th>Agent</th><th class="num">Ults</th><th class="num">Per 10 rounds</th><th>Won with ult</th><th class="num">Won without</th><th class="num">On a full buy</th></tr></thead><tbody>` +
    list.map((a) => {
      const played = a.with[1] + a.without[1];
      return `<tr><td>${esc(a.agent)}</td><td class="num">${a.ults}</td>
        <td class="num" data-tip="${a.ults} ults in ${played} rounds played">${(10 * a.ults / played).toFixed(1)}</td>
        <td>${barCell(pct(a.with[0], a.with[1]), `${a.with[0]} of ${a.with[1]} rounds won when ${a.agent} ulted`)}</td>
        <td class="num" data-tip="${a.without[0]} of ${a.without[1]} rounds won without a ${esc(a.agent)} ult">${fmtPct(pct(a.without[0], a.without[1]))}</td>
        <td class="num">${fmtPct(pct(a.full, a.ults))}</td></tr>`;
    }).join("") + "</tbody>";
}

function renderHow() {
  const won = {}, lost = {};
  for (const { r } of rows()) { const t = r.won ? won : lost; t[r.how] = (t[r.how] || 0) + 1; }
  for (const [id, tally] of [["won-how", won], ["lost-how", lost]]) {
    const total = Object.values(tally).reduce((a, b) => a + b, 0);
    meters($(id), WIN_TYPES.filter((w) => tally[w]).map((w) => ({ label: w, n: total, won: tally[w], tip: `${w}: ${tally[w]} of ${total} rounds` })));
  }
}

function renderMine() {
  $("mine").innerHTML = `<thead><tr><th>Date</th><th>Mode</th><th>Map</th><th>Agent</th><th class="num">K/D/A</th><th class="num">ACS</th><th>Result</th></tr></thead><tbody>` +
    DATA.mine.map((m) => `<tr><td>${esc(m.date)}</td><td>${esc(m.mode)}</td><td>${esc(m.map)}</td><td>${esc(m.agent)}</td>
      <td class="num">${esc(m.kda)}</td><td class="num">${m.acs}</td><td>${esc(m.result)}</td></tr>`).join("") + "</tbody>";
}

function render() {
  renderKpis(); renderRecent(); renderComps(); renderBuys(); renderUlts(); renderHow();
}

DATA = sampleData();
fill("f-map", [...new Set(DATA.scrims.map((s) => s.map))].sort(), "map");
fill("f-side", ["Attack", "Defense"], "side");
renderMine();
render();
for (const id of ["rso-btn", "optout-btn"]) {
  $(id).addEventListener("click", () => {
    $("rso-help").textContent = "This button is a preview. It starts working once Riot approves the app.";
  });
}
