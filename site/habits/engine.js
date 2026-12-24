"use strict";
/* Finds a player's costly round habits in Riot VAL-MATCH-V1 matches (MatchDto).

   How a habit is judged
   - Every habit is a bad event that can happen in a certain kind of round, for example
     "died first" in "rounds where someone died".
   - The player's rate is compared with other people in the SAME matches, so rank is already
     matched: players in the same role, or the opposing team for team habits. Map and
     after-losses habits compare the player with their own other matches.
   - Rounds in one match are not independent, so the uncertainty is worked out from match to
     match (cluster-robust standard error, t distribution), not from round counts.
   - Many habits are tested at once, so the Benjamini-Hochberg procedure holds the expected
     share of false habits among those marked "clear" to 10%.

   Nothing about any other player leaves this file: they only feed pooled averages. */
(function (root) {
  const TRADE_MS = 5000, GIVEBACK_MS = 10000, SPIKE_MS = 45000, SESSION_GAP_MS = 60 * 60000;
  const FULL_BUY = 3900, LOW_BUY = 2000, MIN_MATCHES = 8, MIN_MAP_MATCHES = 5, MIN_CHANCES = 20, FDR = 0.1;

  /* ---------- statistics ---------- */
  function logGamma(x) {
    const c = [76.18009172947146, -86.50532032941677, 24.01409824083091, -1.231739572450155, 0.1208650973866179e-2, -0.5395239384953e-5];
    let y = x, s = 1.000000000190015;
    const t = x + 5.5 - (x + 0.5) * Math.log(x + 5.5);
    for (const k of c) s += k / ++y;
    return -t + Math.log((2.5066282746310005 * s) / x);
  }
  function betaCf(a, b, x) {
    const tiny = 1e-300;
    let c = 1, d = 1 - ((a + b) * x) / (a + 1);
    d = 1 / (Math.abs(d) < tiny ? tiny : d);
    let h = d;
    for (let m = 1; m <= 300; m++) {
      let k = (m * (b - m) * x) / ((a + 2 * m - 1) * (a + 2 * m));
      d = 1 + k * d; d = 1 / (Math.abs(d) < tiny ? tiny : d); c = 1 + k / c; if (Math.abs(c) < tiny) c = tiny; h *= d * c;
      k = (-(a + m) * (a + b + m) * x) / ((a + 2 * m) * (a + 2 * m + 1));
      d = 1 + k * d; d = 1 / (Math.abs(d) < tiny ? tiny : d); c = 1 + k / c; if (Math.abs(c) < tiny) c = tiny;
      h *= d * c;
      if (Math.abs(d * c - 1) < 1e-12) break;
    }
    return h;
  }
  function betaInc(a, b, x) {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    const f = Math.exp(logGamma(a + b) - logGamma(a) - logGamma(b) + a * Math.log(x) + b * Math.log(1 - x));
    return x < (a + 1) / (a + b + 2) ? (f * betaCf(a, b, x)) / a : 1 - (f * betaCf(b, a, 1 - x)) / b;
  }
  /* P(T > t) with df degrees of freedom */
  function tUpper(t, df) {
    const p = betaInc(df / 2, 0.5, df / (df + t * t)) / 2;
    return t >= 0 ? p : 1 - p;
  }
  function tCrit(p, df) {
    let lo = 0, hi = 200;
    for (let i = 0; i < 80; i++) { const m = (lo + hi) / 2; if (tUpper(m, df) > p) lo = m; else hi = m; }
    return (lo + hi) / 2;
  }
  /* Which p-values pass Benjamini-Hochberg at rate q */
  function bhPass(ps, q) {
    const order = ps.map((p, i) => [p, i]).sort((a, b) => a[0] - b[0]);
    let k = -1;
    order.forEach(([p], i) => { if (p <= (q * (i + 1)) / ps.length) k = i; });
    const out = ps.map(() => false);
    for (let i = 0; i <= k; i++) out[order[i][1]] = true;
    return out;
  }

  /* ---------- reading one match ---------- */
  function sideTeams(match) {
    /* Attacking team for each round index. winningTeamRole and the planter say it directly; a
       round with neither takes it from another round of the same half. Overtime swaps every round. */
    const teamOf = new Map(match.players.map((p) => [p.puuid, p.teamId]));
    const ids = match.teams.map((t) => t.teamId);
    const other = (t) => ids.find((x) => x !== t);
    const known = match.roundResults.map((r) => {
      if (r.winningTeamRole === "Attacker") return r.winningTeam;
      if (r.winningTeamRole === "Defender") return other(r.winningTeam);
      return (r.bombPlanter && teamOf.get(r.bombPlanter)) || null;
    });
    const half = (n) => (n < 12 ? 0 : n < 24 ? 1 : 2 + (n % 2));
    return match.roundResults.map((r, i) => {
      if (known[i]) return known[i];
      const j = match.roundResults.findIndex((q, k) => known[k] && half(q.roundNum) === half(r.roundNum));
      return j >= 0 ? known[j] : null;
    });
  }

  function readRound(r, attack, teamOf, teamIds) {
    if (r.roundResultCode === "Surrendered" || !teamIds.includes(r.winningTeam)) return null;
    let kills = r.playerStats.flatMap((s) => s.kills || [])
      .filter((k) => teamOf.has(k.victim))
      .map((k) => ({ t: k.timeSinceRoundStartMillis, killer: teamOf.has(k.killer) ? k.killer : null, victim: k.victim, assists: k.assistants || [] }))
      .sort((a, b) => a.t - b.t);
    const revived = new Set(kills.map((k) => k.victim)).size < kills.length;
    /* Riot also records kills made after the round was decided. Those must not count. */
    let end = Infinity;
    if (r.roundResultCode === "Detonate" && r.plantRoundTime) end = r.plantRoundTime + SPIKE_MS;
    else if (r.roundResultCode === "Defuse" && r.defuseRoundTime) end = r.defuseRoundTime;
    else if (r.roundResultCode === "Elimination" && !revived) {
      const loser = teamIds.find((t) => t !== r.winningTeam);
      let left = [...teamOf.values()].filter((t) => t === loser).length;
      for (const k of kills) if (teamOf.get(k.victim) === loser && --left === 0) { end = k.t; break; }
    }
    kills = kills.filter((k) => k.t <= end);
    const isEnemyKill = (k) => k.killer && teamOf.get(k.killer) !== teamOf.get(k.victim);
    const tied = kills.length > 1 && kills[0].t === kills[1].t;
    return {
      n: r.roundNum, winner: r.winningTeam, attack, kills, revived, tied, isEnemyKill,
      planted: !!(r.bombPlanter && teamOf.has(r.bombPlanter)),
      eco: new Map(r.playerStats.map((s) => [s.puuid, s.economy])),
      traded: (d) => !!d.killer && kills.some((k) => k.victim === d.killer && isEnemyKill(k) && k.t >= d.t && k.t - d.t <= TRADE_MS && teamOf.get(k.killer) === teamOf.get(d.victim)),
    };
  }

  const median = (v) => { const s = [...v].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

  /* Every (habit, chance, happened) fact for one player in one round */
  function playerFacts(rd, id, team, mates, add, alive) {
    const { kills } = rd;
    const deaths = kills.filter((k) => k.victim === id);
    if (kills.length && !rd.tied) add("first-death", kills[0].victim === id, kills[0].t);

    for (const d of deaths.slice(0, 1)) {
      const dead = new Set(kills.filter((k) => k.t <= d.t).map((k) => k.victim));
      const mateAlive = mates.some((m) => !dead.has(m));
      if (d.killer && rd.isEnemyKill(d) && mateAlive && !rd.revived) add("untraded", !rd.traded(d), d.t);
    }
    if (kills.length && !rd.tied && rd.isEnemyKill(kills[0]) && kills[0].killer === id) {
      const d = deaths.find((k) => k.t - kills[0].t <= GIVEBACK_MS);
      add("give-back", !!d, d ? d.t : kills[0].t);
    }
    if (alive) {
      const a = alive.get(id);
      if (a) add("careless", a.died, a.t);
    }
    if (rd.attack) {
      const useful = !deaths.length || kills.some((k) => (k.killer === id && rd.isEnemyKill(k)) || (k.assists.includes(id) && k.victim !== id)) || deaths.some(rd.traded);
      add(rd.attack === team ? "quiet-attack" : "quiet-defense", !useful, deaths.length ? deaths[0].t : null);
      add("quiet-any", !useful, deaths.length ? deaths[0].t : null);
    }
    /* Pistol rounds and overtime give everyone the same money, so they say nothing about buying. */
    if (rd.n !== 0 && rd.n !== 12 && rd.n < 24) {
      const mine = rd.eco.get(id), theirs = mates.map((m) => rd.eco.get(m));
      if (mine && theirs.length === 4 && theirs.every(Boolean)) {
        const team50 = median(theirs.map((e) => e.loadoutValue));
        const couldBuy = mine.spent + mine.remaining >= FULL_BUY;
        const savedAlone = team50 >= FULL_BUY && mine.loadoutValue < LOW_BUY && couldBuy;
        const boughtAlone = team50 <= LOW_BUY && mine.loadoutValue >= FULL_BUY && mine.spent >= LOW_BUY;
        add("off-buy", savedAlone || boughtAlone, null, savedAlone ? "saved" : boughtAlone ? "bought" : null);
      }
    }
  }

  /* For everyone still up when their team leads by two or more players: did they then die while that lead stood? */
  function leadDeaths(rd, teamOf, teamIds) {
    if (rd.revived) return null;
    const alive = new Map(teamIds.map((t) => [t, new Set([...teamOf].filter(([, x]) => x === t).map(([p]) => p))]));
    const out = new Map();
    for (const k of rd.kills) {
      const vt = teamOf.get(k.victim), ot = teamIds.find((t) => t !== vt);
      if (alive.get(vt).size - alive.get(ot).size >= 2 && alive.get(ot).size > 0) out.set(k.victim, { died: true, t: k.t });
      alive.get(vt).delete(k.victim);
      for (const [a, b] of [[vt, ot], [ot, vt]]) {
        if (alive.get(a).size - alive.get(b).size >= 2 && alive.get(b).size > 0) for (const p of alive.get(a)) if (!out.has(p)) out.set(p, { died: false, t: k.t });
      }
    }
    return out;
  }

  /* ---------- habits ---------- */
  const HABITS = [
    { id: "first-death", vs: "role" }, { id: "untraded", vs: "role" }, { id: "give-back", vs: "role" },
    { id: "careless", vs: "role" }, { id: "quiet-attack", vs: "role" }, { id: "quiet-defense", vs: "role" },
    { id: "off-buy", vs: "role" }, { id: "lost-lead", vs: "team", isLoss: true }, { id: "lost-plant", vs: "team", isLoss: true },
    { id: "after-losses", vs: "self" },
  ];

  /* mine/base: Map stratum -> Map matchIndex -> [events, chances] */
  function compare(mine, base, minMatches) {
    let x = 0, n = 0, expected = 0, bx = 0, bn = 0;
    const u = new Map(), played = new Set();
    for (const [s, rows] of mine) {
      const others = base.get(s);
      if (!others) continue;
      let N = 0, X = 0, Nb = 0, Xb = 0;
      for (const [e, c] of rows.values()) { X += e; N += c; }
      for (const [e, c] of others.values()) { Xb += e; Nb += c; }
      if (!Nb || !N) continue;
      const P = Xb / Nb;
      x += X; n += N; expected += N * P; bx += N * P; bn += N;
      for (const [i, [e, c]] of rows) { played.add(i); u.set(i, (u.get(i) || 0) + e - c * P); }
      for (const [i, [e, c]] of others) u.set(i, (u.get(i) || 0) - (N / Nb) * (e - c * P));
    }
    const m = played.size;
    if (n < MIN_CHANCES || m < minMatches) return { enough: false, x, n, matches: m, rate: n ? x / n : null, baseRate: bn ? bx / bn : null };
    const extra = x - expected;
    const nAt = new Map();
    for (const rows of mine.values()) for (const [i, [, c]] of rows) nAt.set(i, (nAt.get(i) || 0) + c);
    let ss = 0;
    for (const [i, v] of u) ss += (v - ((nAt.get(i) || 0) * extra) / n) ** 2;
    const se = Math.sqrt((ss * m) / (m - 1)), df = m - 1;
    if (!(se > 0)) return { enough: false, x, n, matches: m, rate: x / n, baseRate: bx / bn };
    const p = tUpper(extra / se, df), half = tCrit(0.05, df) * se;
    return { enough: true, x, n, matches: m, rate: x / n, baseRate: bx / bn, extra, low: extra - half, high: extra + half, p };
  }

  /* matches: MatchDto[]; puuid: the signed-in player; content: { agents: {characterId: name}, maps: {mapId: name}, roleOf(name) }
     filter: { last, map } */
  function analyze(matches, puuid, content, filter = {}) {
    const all = matches
      .filter((m) => m.matchInfo.queueId === "competitive" && m.matchInfo.isCompleted && m.players.some((p) => p.puuid === puuid) && m.teams.length === 2)
      .sort((a, b) => a.matchInfo.gameStartMillis - b.matchInfo.gameStartMillis);
    /* Losing streaks are worked out before any filter, so a filter can't hide a loss. */
    let streak = 0, prevEnd = -Infinity;
    const info = all.map((m) => {
      const me = m.players.find((p) => p.puuid === puuid), i = m.matchInfo;
      if (i.gameStartMillis - prevEnd > SESSION_GAP_MS) streak = 0;
      const before = streak, mine = m.teams.find((t) => t.teamId === me.teamId), their = m.teams.find((t) => t.teamId !== me.teamId);
      const result = mine.roundsWon === their.roundsWon ? "draw" : mine.won ? "win" : "loss";
      streak = result === "loss" ? streak + 1 : 0;
      prevEnd = i.gameStartMillis + i.gameLengthMillis;
      return { m, me, before, result, us: mine.roundsWon, them: their.roundsWon };
    });
    let use = filter.map ? info.filter((x) => content.maps[x.m.matchInfo.mapId] === filter.map) : info;
    if (filter.last) use = use.slice(-filter.last);

    const mine = {}, base = {}, swing = {}, evidence = {};
    const bump = (store, habit, stratum, i, hit) => {
      const h = (store[habit] = store[habit] || new Map());
      if (!h.has(stratum)) h.set(stratum, new Map());
      const row = h.get(stratum).get(i) || [0, 0];
      row[0] += hit ? 1 : 0; row[1]++; h.get(stratum).set(i, row);
    };
    const note = (habit, hit, won) => { const s = (swing[habit] = swing[habit] || { hit: [0, 0], not: [0, 0] }); const c = hit ? s.hit : s.not; c[0] += won ? 1 : 0; c[1]++; };
    const prove = (habit, i, rd, won, t, kind) => (evidence[habit] = evidence[habit] || []).push({ match: i, round: rd.n + 1, won, t, kind: kind || null });

    const out = use.map(({ m, me, before, result, us, them }, i) => {
      const teamOf = new Map(m.players.filter((p) => m.teams.some((t) => t.teamId === p.teamId)).map((p) => [p.puuid, p.teamId]));
      const teamIds = m.teams.map((t) => t.teamId), sides = sideTeams(m);
      const roles = new Map(m.players.map((p) => [p.puuid, content.roleOf(content.agents[p.characterId])]));
      const map = content.maps[m.matchInfo.mapId] || "Unknown map";
      const rounds = [];
      m.roundResults.forEach((r, k) => {
        const rd = readRound(r, sides[k], teamOf, teamIds);
        if (!rd) return;
        const won = rd.winner === me.teamId;
        rounds.push({ n: rd.n + 1, won, side: !rd.attack ? null : rd.attack === me.teamId ? "Attack" : "Defense" });
        const alive = leadDeaths(rd, teamOf, teamIds);
        for (const [id, team] of teamOf) {
          const mates = [...teamOf].filter(([p, t]) => t === team && p !== id).map(([p]) => p);
          const self = id === puuid, role = roles.get(id), w = rd.winner === team;
          playerFacts(rd, id, team, mates, (habit, hit, t, kind) => {
            if (habit === "quiet-any") {
              if (!self) return;
              const late = before >= 2;
              bump(late ? mine : base, "after-losses", "all", i, hit);
              note("after-losses", hit, w);
              if (late && hit) prove("after-losses", i, rd, w, t);
              return;
            }
            if (!self) note(habit, hit, w);
            if (!role) return;
            bump(self ? mine : base, habit, role, i, hit);
            if (self && hit) prove(habit, i, rd, w, t, kind);
          }, alive);
        }
        /* Team habits: my team against the teams it faced */
        const team = (habit, t) => {
          const lost = rd.winner !== t;
          bump(t === me.teamId ? mine : base, habit, "all", i, lost);
          if (t === me.teamId && lost) prove(habit, i, rd, false, null);
        };
        if (rd.kills.length && !rd.tied && rd.isEnemyKill(rd.kills[0])) team("lost-lead", teamOf.get(rd.kills[0].killer));
        if (rd.planted && rd.attack) team("lost-plant", rd.attack);
        bump(mine, "map:" + map, "all", i, !won);
        if (!won) prove("map:" + map, i, rd, false, null);
      });
      return { index: i, start: m.matchInfo.gameStartMillis, map, agent: content.agents[me.characterId] || "Unknown agent", role: roles.get(puuid), result, us, them, rounds, afterLosses: before };
    });

    const defs = HABITS.map((h) => ({ ...h }));
    if (!filter.map) {
      const names = [...new Set(out.map((m) => m.map))].filter((x) => x !== "Unknown map").sort();
      for (const name of names) {
        base["map:" + name] = new Map([["all", new Map(names.filter((o) => o !== name).flatMap((o) => [...(mine["map:" + o].get("all") || [])]))]]);
        defs.push({ id: "map:" + name, vs: "self", isLoss: true, map: name });
      }
    }
    const habits = defs.map((d) => {
      const c = compare(mine[d.id] || new Map(), base[d.id] || new Map(), d.map || d.id === "after-losses" ? MIN_MAP_MATCHES : MIN_MATCHES);
      const s = swing[d.id];
      const gap = d.isLoss ? 1 : s && s.hit[1] >= MIN_CHANCES && s.not[1] >= MIN_CHANCES ? s.not[0] / s.not[1] - s.hit[0] / s.hit[1] : null;
      const perMatch = new Map();
      for (const rows of (mine[d.id] || new Map()).values()) for (const [i, v] of rows) perMatch.set(i, v);
      return { ...d, ...c, swing: gap, cost: c.enough && gap != null ? c.extra * gap : null, perMatch, evidence: evidence[d.id] || [] };
    });
    const tested = habits.filter((h) => h.enough);
    const bad = bhPass(tested.map((h) => h.p), FDR), good = bhPass(tested.map((h) => 1 - h.p), FDR);
    tested.forEach((h, i) => { h.status = bad[i] ? "clear" : good[i] ? "strength" : h.p < 0.1 ? "possible" : "none"; });
    habits.forEach((h) => { if (!h.enough) h.status = "more"; });
    const rank = { clear: 0, possible: 1, none: 2, strength: 3, more: 4 };
    habits.sort((a, b) => rank[a.status] - rank[b.status] || (b.cost ?? -1e9) - (a.cost ?? -1e9));
    return { matches: out, habits, totalMatches: info.length };
  }

  const api = { analyze, readRound, sideTeams, compare, bhPass, tUpper, tCrit, RULES: { TRADE_MS, GIVEBACK_MS, FULL_BUY, LOW_BUY, MIN_MATCHES, MIN_MAP_MATCHES, FDR } };
  if (typeof module === "object" && module.exports) module.exports = api; else root.HabitEngine = api;
})(typeof self !== "undefined" ? self : this);
