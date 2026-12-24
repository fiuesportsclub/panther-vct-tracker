"use strict";
/* Made-up ranked matches in the shape of Riot's MatchDto (VAL-MATCH-V1). No real player or match
   is in here. A small round simulator plays the matches, and a profile gives the sample player
   known habits, so the tests can check that the analysis finds those and nothing else. */
(function (root) {
  const C = typeof module === "object" && module.exports ? require("./content.js") : root.HabitContent;
  const AGENTS = Object.values(C.ROLES).flat();
  const agentId = (name) => "sample-agent-" + name.toLowerCase().replace(/[^a-z]/g, "");
  const ENTRY = { Duelist: 1.6, Initiator: 1.1, Controller: 0.8, Sentinel: 0.75 };
  const ME = "sample-player";

  function rng(seed) {
    return () => {
      seed = (seed + 0x6d2b79f5) | 0;
      let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* 1 means "same as everyone else" for each habit */
  const NEUTRAL = { firstDeath: 1, trade: 1, giveBack: 1, careless: 1, quietAttack: 1, offBuy: 0, lead: 0, plant: 0, tilt: 1, maps: {}, agents: ["Jett", "Raze"] };
  const PROFILES = {
    duelist: { label: "Duelist who rushes in", seed: 14, matches: 40, firstDeath: 1.9, giveBack: 8, maps: { Split: -0.3 }, agents: ["Jett", "Raze", "Neon"] },
    controller: { label: "Controller who plays far from the team", seed: 32, matches: 40, trade: 0.3, quietAttack: 0.5, lead: -0.09, tilt: 1.5, agents: ["Omen", "Viper", "Clove"] },
    fresh: { label: "New player with 6 matches", seed: 5, matches: 6, firstDeath: 1.5, agents: ["Sova", "Fade"] },
  };

  function generate(profile) {
    const p = { ...NEUTRAL, ...profile }, rnd = rng(p.seed);
    const pick = (a) => a[Math.floor(rnd() * a.length)];
    const weighted = (ids, w) => { let r = rnd() * ids.reduce((s, x) => s + w(x), 0); for (const x of ids) if ((r -= w(x)) <= 0) return x; return ids[ids.length - 1]; };
    const pool = ["Ascent", "Bind", "Haven", "Lotus", "Split", "Sunset"];
    const mapPath = Object.fromEntries(Object.entries(C.MAPS).map(([k, v]) => [v, k]));
    const matches = [];
    let clock = Date.UTC(2026, 10, 2, 23, 0), left = 0, streak = 0;
    for (let g = 0; g < p.matches; g++) {
      if (left-- <= 0) { left = Math.floor(rnd() * 4); clock += (20 + Math.floor(rnd() * 30)) * 3600000; streak = 0; }
      const map = pick(pool), tilted = streak >= 2 && p.tilt !== 1;
      const teams = ["Blue", "Red"], myTeam = pick(teams);
      const players = [];
      for (const t of teams) {
        const mineHere = t === myTeam ? pick(p.agents) : null;
        const picks = mineHere ? [mineHere] : [];
        for (const role of ["Duelist", "Initiator", "Controller", "Sentinel"]) if (!picks.some((a) => C.roleOf(a) === role)) picks.push(pick(C.ROLES[role]));
        while (picks.length < 5) { const a = pick(AGENTS); if (!picks.includes(a)) picks.push(a); }
        picks.slice(0, 5).forEach((a, i) => players.push({ puuid: mineHere && i === 0 ? ME : `sample-${g}-${t}-${i}`, gameName: "Sample", tagLine: "0000", teamId: t, characterId: agentId(a), competitiveTier: 15, role: C.roleOf(a), skill: 0.8 + rnd() * 0.4 }));
      }
      const by = new Map(players.map((x) => [x.puuid, x])), form = (rnd() - 0.5) * 0.12;
      const bank = new Map(players.map((x) => [x.puuid, 800])), kept = new Map(), rounds = [], won = { Blue: 0, Red: 0 }, lossRun = { Blue: 0, Red: 0 };
      for (let n = 0; n < 60; n++) {
        if (n === 0 || n === 12) { players.forEach((x) => bank.set(x.puuid, 800)); kept.clear(); lossRun.Blue = lossRun.Red = 0; }
        if (n >= 24) { players.forEach((x) => bank.set(x.puuid, 5000)); kept.clear(); }
        const half = n < 12 ? 0 : n < 24 ? 1 : n % 2, attack = half === 0 ? "Red" : "Blue";
        /* buys */
        const eco = new Map();
        for (const t of teams) {
          const ids = players.filter((x) => x.teamId === t).map((x) => x.puuid);
          const avg = ids.reduce((s, x) => s + bank.get(x) + (kept.get(x) || 0), 0) / 5, plan = n === 0 || n === 12 || avg >= 4100;
          for (const id of ids) {
            const have = bank.get(id), gear = kept.get(id) || 0;
            let buy = plan;
            if (rnd() < (id === ME ? 0.05 + p.offBuy : 0.05)) buy = !buy;
            const spent = buy ? Math.min(have, Math.max(0, 4900 - gear)) : Math.min(have, 400), rest = have - spent;
            eco.set(id, { loadoutValue: gear + spent, spent, remaining: rest, weapon: "", armor: "" });
            bank.set(id, rest);
          }
        }
        /* the fight */
        const alive = new Set(by.keys()), kills = [], ids = (t) => [...alive].filter((x) => by.get(x).teamId === t);
        const value = (t) => players.filter((x) => x.teamId === t).reduce((s, x) => s + eco.get(x.puuid).loadoutValue, 0);
        let t = 6000 + rnd() * 16000, plant = null, planter = null, code = null, winner = null, defuse = 0, opener = null, defuser = null;
        for (;;) {
          const atk = ids(attack), defTeam = attack === "Red" ? "Blue" : "Red", def = ids(defTeam);
          if (!def.length) { winner = attack; code = "Elimination"; break; }
          if (!atk.length && !plant) { winner = defTeam; code = "Elimination"; break; }
          if (!plant && t > 22000 && rnd() < 0.2 && atk.length) { plant = t; planter = pick(atk); }
          if (plant && t > plant + 45000) { winner = attack; code = "Detonate"; break; }
          if (plant && !atk.length) { if (t + 7000 < plant + 45000) { t += 7000; winner = defTeam; code = "Defuse"; defuse = Math.round(t); defuser = pick(def); } else { t = plant + 45000; winner = attack; code = "Detonate"; } break; }
          if (!plant && t > 100000) { winner = defTeam; code = ""; break; }
          const mine = ids(myTeam), foe = ids(myTeam === "Red" ? "Blue" : "Red"), lead = mine.length - foe.length;
          const strength = (v) => v.reduce((s, x) => s + by.get(x).skill, 0);
          const money = (value(myTeam) - value(myTeam === "Red" ? "Blue" : "Red")) / 25000;
          let edge = strength(mine) / (strength(mine) + strength(foe)) + money * 0.12 + form + (p.maps[map] || 0) * 0.5;
          if (lead >= 1 && opener === myTeam) edge += p.lead;
          if (plant && attack === myTeam) edge += p.plant;
          const last = kills[kills.length - 1];
          let killTeam = rnd() < Math.max(0.04, Math.min(0.96, edge)) ? myTeam : myTeam === "Red" ? "Blue" : "Red", killer = null, victim = null;
          /* a teammate close by answers the last kill */
          if (last && alive.has(last.killer) && rnd() < 0.34 * (last.victim === ME ? p.trade : 1)) {
            const mates = ids(by.get(last.victim).teamId);
            if (mates.length) { killer = pick(mates); victim = last.killer; t = last.timeSinceRoundStartMillis + 600 + rnd() * 3900; killTeam = by.get(killer).teamId; }
          }
          if (!killer) {
            const from = ids(killTeam), to = [...alive].filter((x) => by.get(x).teamId !== killTeam);
            const myLead = by.get(ME).teamId !== killTeam ? to.length - from.length : 0;
            victim = weighted(to, (x) => {
              let w = kills.length ? 1 : ENTRY[by.get(x).role];
              if (x === ME) {
                if (!kills.length) w *= p.firstDeath;
                if (tilted) w *= p.tilt;
                if (kills.length === 1 && kills[0].killer === ME && t - kills[0].timeSinceRoundStartMillis < 10000) w *= p.giveBack;
                if (myLead >= 2) w *= p.careless;
              }
              return w;
            });
            killer = weighted(from, (x) => by.get(x).skill * (x === ME ? (attack === myTeam ? p.quietAttack : 1) * (tilted ? 1 / p.tilt : 1) : 1));
          }
          const helpers = ids(by.get(killer).teamId).filter((x) => x !== killer && rnd() < 0.13 * (x === ME && attack === myTeam ? p.quietAttack : 1));
          alive.delete(victim);
          if (!opener) opener = killTeam;
          kills.push({ timeSinceGameStartMillis: 0, timeSinceRoundStartMillis: Math.round(t), killer, victim, victimLocation: { x: 0, y: 0 }, assistants: helpers, playerLocations: [], finishingDamage: { damageType: "Weapon", damageItem: "", isSecondaryFireMode: false } });
          t += 1500 + -Math.log(1 - rnd()) * 9000;
        }
        won[winner]++;
        rounds.push({
          roundNum: n, roundResult: { Elimination: "Eliminated", Detonate: "Bomb detonated", Defuse: "Bomb defused", "": "Round timer expired" }[code], roundResultCode: code, winningTeam: winner,
          winningTeamRole: winner === attack ? "Attacker" : "Defender", bombPlanter: planter, bombDefuser: defuser, plantRoundTime: plant ? Math.round(plant) : 0, defuseRoundTime: defuse, plantSite: planter ? "A" : "",
          playerStats: players.map((x) => ({ puuid: x.puuid, kills: kills.filter((k) => k.killer === x.puuid), damage: [], score: 0, economy: eco.get(x.puuid), ability: null })),
        });
        /* money for the next round */
        const loser = winner === "Red" ? "Blue" : "Red";
        lossRun[loser]++; lossRun[winner] = 0;
        for (const x of players) {
          bank.set(x.puuid, Math.min(9000, bank.get(x.puuid) + (x.teamId === winner ? 3000 : 1900 + 500 * Math.min(2, lossRun[loser] - 1)) + 200 * kills.filter((k) => k.killer === x.puuid).length));
          kept.set(x.puuid, alive.has(x.puuid) ? eco.get(x.puuid).loadoutValue : 0);
        }
        const hi = Math.max(won.Red, won.Blue), lo = Math.min(won.Red, won.Blue);
        if (hi >= 13 && hi - lo >= 2) break;
      }
      const length = rounds.length * 100000, best = won.Red > won.Blue ? "Red" : won.Blue > won.Red ? "Blue" : null;
      matches.push({
        matchInfo: { matchId: `sample-match-${g}`, mapId: mapPath[map], gameLengthMillis: length, gameStartMillis: clock, provisioningFlowId: "Matchmaking", isCompleted: true, customGameName: "", queueId: "competitive", gameMode: "", isRanked: true, seasonId: "sample" },
        players: players.map(({ role, skill, ...x }) => x), coaches: [],
        teams: teams.map((id) => ({ teamId: id, won: id === best, roundsPlayed: rounds.length, roundsWon: won[id], numPoints: won[id] })),
        roundResults: rounds,
      });
      streak = best && best !== myTeam ? streak + 1 : 0;
      clock += length + (4 + Math.floor(rnd() * 12)) * 60000;
    }
    return matches;
  }

  const content = { agents: Object.fromEntries(AGENTS.map((a) => [agentId(a), a])), maps: C.MAPS, roleOf: C.roleOf };
  const api = { generate, PROFILES, NEUTRAL, ME, content };
  if (typeof module === "object" && module.exports) module.exports = api; else root.HabitSample = api;
})(typeof self !== "undefined" ? self : this);
