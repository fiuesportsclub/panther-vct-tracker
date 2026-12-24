"use strict";
/* Run with: node --test tests/habits/engine.test.js */
const test = require("node:test");
const assert = require("node:assert/strict");
const E = require("../../site/habits/engine.js");
const S = require("../../site/habits/sample.js");

/* ---------- a tiny hand-written match, so every count can be checked by eye ---------- */
const RED = ["me", "r2", "r3", "r4", "r5"], BLUE = ["b1", "b2", "b3", "b4", "b5"];
const AGENT = ["Jett", "Sova", "Omen", "Cypher", "Raze"];
const content = { agents: Object.fromEntries(AGENT.map((a) => [a, a])), maps: { m: "Ascent" }, roleOf: S.content.roleOf };
const eco = (loadoutValue = 4000, spent = 4000, remaining = 0) => ({ loadoutValue, spent, remaining });
/* kills: [seconds, killer, victim, assistants?] */
function round(n, winner, code, kills, extra = {}, buys = {}) {
  return {
    roundNum: n, winningTeam: winner, winningTeamRole: winner === "Red" ? "Attacker" : "Defender", roundResultCode: code,
    bombPlanter: null, plantRoundTime: 0, defuseRoundTime: 0, ...extra,
    playerStats: [...RED, ...BLUE].map((id) => ({
      puuid: id, economy: buys[id] || eco(),
      kills: kills.filter((k) => k[1] === id).map(([t, killer, victim, assistants = []]) => ({ timeSinceRoundStartMillis: t * 1000, killer, victim, assistants })),
    })),
  };
}
function match(rounds, i = 0, over = {}) {
  const w = (t) => rounds.filter((r) => r.winningTeam === t).length;
  return {
    matchInfo: { matchId: "x" + i, mapId: "m", queueId: "competitive", isCompleted: true, gameStartMillis: i * 1e9, gameLengthMillis: 2e6, ...over },
    players: [...RED, ...BLUE].map((puuid, k) => ({ puuid, teamId: k < 5 ? "Red" : "Blue", characterId: AGENT[k % 5] })),
    teams: ["Red", "Blue"].map((teamId) => ({ teamId, won: w(teamId) > rounds.length / 2, roundsWon: w(teamId), roundsPlayed: rounds.length })),
    roundResults: rounds,
  };
}
const habits = (rounds) => Object.fromEntries(E.analyze([match(rounds)], "me", content).habits.map((h) => [h.id, h]));
const count = (h) => [h.x, h.n];

test("first death: kills arrive unsorted, and a tie for first is skipped", () => {
  const h = habits([
    round(1, "Blue", "", [[30, "b1", "r2"], [10, "b2", "me"]]),
    round(2, "Blue", "", [[10, "b1", "r2"], [30, "b2", "me"]]),
    round(3, "Blue", "", [[10, "b1", "r2"], [10, "b2", "me"]]),
    round(4, "Blue", "", []),
  ]);
  assert.deepEqual(count(h["first-death"]), [1, 2]);
});

test("untraded: the killer must die to a teammate within 5 seconds", () => {
  const h = habits([
    round(1, "Blue", "", [[10, "b1", "me"], [15, "r2", "b1"]]),
    round(2, "Blue", "", [[10, "b1", "me"], [15.001, "r2", "b1"]]),
    round(3, "Blue", "", [[10, "b1", "me"], [12, "r2", "b2"]]),
    /* last player alive cannot be traded, so it is not a chance */
    round(4, "Blue", "Elimination", [[1, "b1", "r2"], [2, "b1", "r3"], [3, "b1", "r4"], [4, "b1", "r5"], [5, "b1", "me"]]),
  ]);
  assert.deepEqual(count(h.untraded), [2, 3]);
});

test("give-back: dying within 10 seconds of your own first kill", () => {
  const h = habits([
    round(1, "Blue", "", [[10, "me", "b1"], [20, "b2", "me"]]),
    round(2, "Blue", "", [[10, "me", "b1"], [20.001, "b2", "me"]]),
    round(3, "Blue", "", [[10, "r2", "b1"], [12, "b2", "me"]]),
    round(4, "Blue", "", [[10, "b1", "r2"]]), // b1 plays the same role: a habit needs someone to compare with
  ]);
  assert.deepEqual(count(h["give-back"]), [1, 2]);
});

test("careless: dying while two or more players up", () => {
  const h = habits([
    round(1, "Red", "", [[1, "r2", "b1"], [2, "r2", "b2"], [3, "b3", "me"]]),
    round(2, "Red", "", [[1, "r2", "b1"], [2, "r2", "b2"], [3, "b3", "r2"], [4, "b3", "me"]]),
    round(3, "Red", "", [[1, "r2", "b1"], [2, "b3", "me"], [3, "r2", "b2"], [4, "r2", "b3"]]),
  ]);
  assert.deepEqual(count(h.careless), [1, 2]);
});

test("quiet rounds: a kill, assist, survival or trade each makes a round useful", () => {
  const h = habits([
    round(1, "Blue", "", [[10, "b1", "me"]]),
    round(2, "Blue", "", [[10, "b1", "me"], [12, "r3", "b1"]]),
    round(3, "Blue", "", [[5, "r2", "b2", ["me"]], [10, "b1", "me"]]),
    round(4, "Blue", "", [[5, "me", "b2"], [10, "b1", "me"]]),
    round(5, "Blue", "", [[5, "b2", "r2"]]),
  ]);
  assert.deepEqual(count(h["quiet-attack"]), [1, 5]);
  assert.deepEqual(count(h["quiet-defense"]), [0, 0]);
});

test("kills after the round is decided do not count", () => {
  const wipe = BLUE.map((b, i) => [i + 1, "r2", b]);
  const h = habits([
    round(1, "Red", "Elimination", [...wipe, [7, "b1", "me"]]),
    round(2, "Red", "Detonate", [[80, "b1", "me"]], { bombPlanter: "r2", plantRoundTime: 30000 }),
    round(3, "Blue", "Defuse", [[62, "b1", "me"]], { bombPlanter: "r2", plantRoundTime: 30000, defuseRoundTime: 60000 }),
  ]);
  assert.deepEqual(count(h.untraded), [0, 0]);
  assert.deepEqual(count(h["quiet-attack"]), [0, 3]);
});

test("off-buy: pistols and overtime are left out, and being broke or keeping a rifle is not a choice", () => {
  const poor = Object.fromEntries(["r2", "r3", "r4", "r5"].map((p) => [p, eco(500, 500, 1000)]));
  const h = habits([
    round(0, "Blue", "", [], {}, { me: eco(500, 500, 9000) }),
    round(24, "Blue", "", [], {}, { me: eco(500, 500, 9000) }),
    round(1, "Blue", "", [], {}, { me: eco(500, 500, 5000) }),
    round(2, "Blue", "", [], {}, { me: eco(500, 500, 100) }),
    round(3, "Blue", "", [], {}, { ...poor, me: eco(4500, 4500, 0) }),
    round(4, "Blue", "", [], {}, { ...poor, me: eco(4500, 0, 1000) }),
  ]);
  assert.deepEqual(count(h["off-buy"]), [2, 4]);
});

test("team habits: lost after the first kill, lost after planting", () => {
  const plant = { bombPlanter: "r3", plantRoundTime: 30000 };
  const h = habits([
    round(1, "Blue", "", [[1, "r2", "b1"]]),
    round(2, "Red", "", [[1, "r2", "b1"]]),
    round(3, "Blue", "", [[1, "b1", "r2"]]),
    round(4, "Blue", "Defuse", [], { ...plant, defuseRoundTime: 60000 }),
    round(5, "Red", "Detonate", [], plant),
    { ...round(13, "Blue", "Detonate", [], { bombPlanter: "b3", plantRoundTime: 30000 }), winningTeamRole: "Attacker" },
  ]);
  assert.deepEqual(count(h["lost-lead"]), [1, 2]);
  assert.deepEqual(count(h["lost-plant"]), [1, 2]);
});

test("sides: read from the plant or the rest of the half when Riot leaves the role out", () => {
  const strip = (r) => ({ ...r, winningTeamRole: undefined });
  const m = match([strip(round(0, "Blue", "", [])), strip(round(1, "Blue", "", [], { bombPlanter: "r2" })), strip(round(12, "Blue", "", []))]);
  assert.deepEqual(E.sideTeams(m), ["Red", "Red", null]);
});

test("only completed ranked matches count, and surrendered rounds are skipped", () => {
  const r = [round(1, "Blue", "", [[1, "b1", "me"]]), round(2, "Blue", "Surrendered", [])];
  const res = E.analyze([match(r, 1), match(r, 2, { queueId: "unrated" }), match(r, 3, { isCompleted: false })], "me", content);
  assert.equal(res.totalMatches, 1);
  assert.equal(res.matches[0].rounds.length, 1);
});

test("losing streaks reset after a win or an hour's break", () => {
  const L = [round(1, "Blue", "", [])], W = [round(1, "Red", "", [])], at = (min) => ({ gameStartMillis: min * 60000, gameLengthMillis: 30 * 60000 });
  const res = E.analyze([match(L, 1, at(0)), match(L, 2, at(40)), match(L, 3, at(80)), match(L, 4, at(300)), match(W, 5, at(340)), match(L, 6, at(380))], "me", content);
  assert.deepEqual(res.matches.map((m) => m.afterLosses), [0, 1, 2, 0, 1, 0]);
});

test("statistics match published values", () => {
  assert.ok(Math.abs(E.tUpper(2.262, 9) - 0.025) < 1e-4);
  assert.ok(Math.abs(E.tUpper(-1.833, 9) - 0.95) < 1e-4);
  assert.ok(Math.abs(E.tCrit(0.05, 30) - 1.697) < 1e-3);
  assert.deepEqual(E.bhPass([0.01, 0.04, 0.03, 0.5], 0.05), [true, false, false, false]);
  assert.deepEqual(E.bhPass([0.01, 0.03, 0.03, 0.5], 0.05), [true, true, true, false].map((v, i) => i === 0 || (v && 0.03 <= (0.05 * 3) / 4)));
});

/* ---------- planted habits: the simulator gives one habit, the analysis must find it ---------- */
const PLANTED = {
  "first-death": { firstDeath: 2.2 }, untraded: { trade: 0.15 }, "give-back": { giveBack: 60, matches: 80 }, careless: { careless: 8 },
  "quiet-attack": { quietAttack: 0 }, "off-buy": { offBuy: 0.12 }, "lost-lead": { lead: -0.35 }, "lost-plant": { plant: -0.25 },
  "after-losses": { tilt: 5, matches: 120, maps: { Ascent: -0.2, Bind: -0.2, Haven: -0.2 } }, "map:Split": { maps: { Split: -0.4 }, matches: 60 },
};
/* Chances to give a first kill back are rare (about two a match), so it often stays at "possible". */
const ACCEPT = { "give-back": ["clear", "possible"] };
for (const [id, planted] of Object.entries(PLANTED)) {
  test(`finds a planted habit: ${id}`, () => {
    let found = 0;
    for (let s = 0; s < 20; s++) {
      const r = E.analyze(S.generate({ seed: 100 + s, matches: 40, agents: ["Omen", "Viper"], ...planted }), S.ME, S.content);
      found += r.habits.find((h) => h.id === id).status === "clear" || (ACCEPT[id] || []).includes(r.habits.find((h) => h.id === id).status);
    }
    assert.ok(found >= 16, `found in ${found} of 20 players`);
  });
}

test("players with no habit are rarely told they have one", () => {
  let wrong = 0;
  const N = 150, sets = [["Jett", "Raze"], ["Omen", "Viper"], ["Sova", "Fade"], ["Cypher", "Jett", "Omen"]];
  for (let s = 0; s < N; s++) {
    const r = E.analyze(S.generate({ seed: 50000 + s, matches: s % 2 ? 40 : 20, agents: sets[s % 4] }), S.ME, S.content);
    wrong += r.habits.some((h) => h.status === "clear");
  }
  assert.ok(wrong / N <= 0.15, `${wrong} of ${N} players`);
});

test("no other player's id leaves the analysis", () => {
  const text = JSON.stringify(E.analyze(S.generate(S.PROFILES.duelist), S.ME, S.content));
  assert.ok(!/sample-\d+-/.test(text));
});
