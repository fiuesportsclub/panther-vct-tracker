"""Made-up matches for previewing the dashboard and testing the pipeline without an API key.

The fake snapshots go through the same code as real ones (store_summary and SeriesTracker),
so this doubles as an end-to-end test. Nothing here is real VCT data.
"""
from __future__ import annotations

import random
import sqlite3

from .collect import region_of, store_summary
from .live import SeriesTracker

MAPS = ["Ascent", "Bind", "Haven", "Lotus", "Pearl", "Split", "Sunset"]
POOLS = {
    "Ascent": [["Jett", "Sova", "Killjoy", "Omen", "Kayo"], ["Jett", "Sova", "Cypher", "Astra", "Breach"]],
    "Bind": [["Raze", "Skye", "Viper", "Brimstone", "Cypher"], ["Raze", "Fade", "Viper", "Harbor", "Gekko"]],
    "Haven": [["Jett", "Sova", "Breach", "Killjoy", "Omen"], ["Neon", "Fade", "Cypher", "Omen", "Breach"]],
    "Lotus": [["Raze", "Fade", "Viper", "Omen", "Killjoy"], ["Neon", "Skye", "Vyse", "Astra", "Gekko"]],
    "Pearl": [["Jett", "Fade", "Viper", "Astra", "Killjoy"], ["Neon", "Sova", "Harbor", "Cypher", "Kayo"]],
    "Split": [["Raze", "Skye", "Viper", "Omen", "Cypher"], ["Jett", "Breach", "Viper", "Astra", "Killjoy"]],
    "Sunset": [["Neon", "Fade", "Cypher", "Omen", "Breach"], ["Raze", "Sova", "Viper", "Clove", "Killjoy"]],
}
TEAMS = ["Sample Team A", "Sample Team B", "Sample Team C", "Sample Team D", "Sample Team E", "Sample Team F"]
EVENTS = ["VCT Sample Americas Stage 1", "VCT Sample EMEA Stage 1", "VCT Sample Pacific Stage 1"]
ULT_COST = 7


def _buy(bank: int, rnd: int, rng: random.Random) -> int:
    if rnd in (1, 13):
        return rng.randint(3, 4) * 800
    if bank >= 22000:
        return rng.randint(21000, 25000)
    if bank >= 17000:
        return rng.randint(11000, 19000)
    if bank >= 12500:
        return rng.randint(5500, 9500)
    return rng.randint(1500, 4500)


def _play_map(conn, rng, sid, gid, seq, map_name, teams, comps):
    tracker = SeriesTracker(conn, sid)
    bank = {t: 4000 for t in teams}
    score = {t: 0 for t in teams}
    ult = {(t, i): 0 for t in teams for i in range(5)}
    rounds = []
    rnd = 0
    while max(score.values()) < 13 or abs(score[teams[0]] - score[teams[1]]) < 2:
        rnd += 1
        if rnd in (1, 13):
            bank = {t: 800 * 5 for t in teams}
        loadout = {t: _buy(bank[t], rnd, rng) for t in teams}
        side = {teams[0]: "attacker" if rnd <= 12 else "defender"}
        side[teams[1]] = "defender" if side[teams[0]] == "attacker" else "attacker"

        def snapshot(alive):
            return {"games": [{
                "id": gid, "sequenceNumber": seq, "started": True, "finished": False,
                "map": {"name": map_name}, "clock": {"currentSeconds": rng.randint(5, 95),
                                                     "ticksBackwards": True, "type": "gameClock"},
                "teams": [{
                    "id": t, "name": t, "side": side[t], "loadoutValue": loadout[t],
                    "money": max(bank[t] - loadout[t], 0),
                    "players": [{
                        "id": f"{t}-{i}", "name": f"{t[-1]}{i}", "character": {"name": comps[t][i]},
                        "alive": i < alive[t], "ultimatePoints": ult[(t, i)],
                    } for i in range(5)],
                } for t in teams],
                "segments": [{"type": "round", "sequenceNumber": rnd, "started": True, "finished": False,
                              "teams": [{"id": t, "side": side[t]} for t in teams]}],
            }]}

        tracker.observe(snapshot({t: 5 for t in teams}))
        p_win = 0.5 + (loadout[teams[0]] - loadout[teams[1]]) / 60000
        # ults used this round
        for (t, i), pts in ult.items():
            if pts >= ULT_COST and rng.random() < 0.6:
                ult[(t, i)] = 0
                if t == teams[0]:
                    p_win += 0.05
                else:
                    p_win -= 0.05
        mid = {t: rng.randint(2, 5) for t in teams}
        tracker.observe(snapshot(mid))
        winner = teams[0] if rng.random() < min(max(p_win, 0.05), 0.95) else teams[1]
        score[winner] += 1
        for t in teams:
            carry = int(loadout[t] * (0.6 if t == winner else 0.25))  # survivors keep their guns
            bank[t] = min(max(bank[t] - loadout[t], 0) + (15000 if t == winner else 9500) + carry, 45000)
            for i in range(5):
                ult[(t, i)] = min(ult[(t, i)] + rng.choice([1, 1, 2]), ULT_COST)
        rounds.append({"type": "round", "sequenceNumber": rnd, "teams": [
            {"id": t, "side": side[t], "won": t == winner,
             "winType": rng.choice(["opponentEliminated", "bombExploded", "bombDefused", "timeExpired"])
             if t == winner else None} for t in teams]})
    return {
        "id": gid, "sequenceNumber": seq, "finished": True, "map": {"name": map_name},
        "titleVersion": {"name": rng.choice(["11.08", "11.10"])},
        "teams": [{"id": t, "name": t, "won": score[t] > score[o], "score": score[t],
                   "players": [{"id": f"{t}-{i}", "name": f"{t[-1]}{i}", "character": {"name": comps[t][i]}}
                               for i in range(5)]}
                  for t, o in (teams, teams[::-1])],
        "segments": rounds,
    }


def fill(conn: sqlite3.Connection, seed: int = 7, n_series: int = 24) -> None:
    rng = random.Random(seed)
    for n in range(n_series):
        sid = f"sample-{n}"
        event = rng.choice(EVENTS)
        teams = rng.sample(TEAMS, 2)
        conn.execute("INSERT OR REPLACE INTO series VALUES (?,?,?,?,?,1,?)",
                     (sid, f"2026-0{1 + n % 9}-1{n % 9}T18:00:00Z", event, region_of(event),
                      str(teams), "sample"))
        games, wins = [], {t: 0 for t in teams}
        for seq, map_name in enumerate(rng.sample(MAPS, 3), start=1):
            if max(wins.values()) == 2:
                break
            comps = {t: rng.choice(POOLS[map_name]) for t in teams}
            g = _play_map(conn, rng, sid, f"{sid}-g{seq}", seq, map_name, teams, comps)
            games.append(g)
            wins[next(t["id"] for t in g["teams"] if t["won"])] += 1
        store_summary(conn, sid, {"games": games})
    conn.commit()
