"""Turn the database into site/data.json: aggregated rows only, no raw feed data.

Every row carries map, region, event and patch so the dashboard can filter and re-sum them.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import pathlib
import sqlite3

from .collect import excluded, region_of

SITE_DATA = pathlib.Path(__file__).resolve().parent.parent / "site" / "data.json"

# Team loadout value (sum of five players) at the start of the round, VLR.gg's convention.
BUY_TYPES = [("Eco", 0), ("Semi-eco", 5000), ("Semi-buy", 10000), ("Full buy", 20000)]
PISTOL_ROUNDS = {1, 13}  # first round of each half in regulation


def buy_type(loadout: int | None) -> str | None:
    if loadout is None:
        return None
    label = BUY_TYPES[0][0]
    for name, floor in BUY_TYPES:
        if loadout >= floor:
            label = name
    return label


def side_of(raw: str | None) -> str | None:
    raw = (raw or "").lower()
    if raw.startswith("att"):
        return "atk"
    if raw.startswith("def"):
        return "def"
    return None


def advantage_label(team_alive: int | None, enemy_alive: int | None) -> str | None:
    if team_alive is None or enemy_alive is None:
        return None
    d = team_alive - enemy_alive
    return "Even" if d == 0 else (f"+{d}" if d > 0 else str(d))


def clock_bucket(seconds: int | None) -> str | None:
    if seconds is None:
        return None
    lo = min(seconds // 20 * 20, 80)
    return f"{lo}-{lo + 20}s"


def _map_context(conn: sqlite3.Connection) -> dict[str, dict]:
    """Map id -> filter fields. Test/sandbox series are left out, so every table skips them.
    The region is worked out again from the event name so older rows pick up regex fixes."""
    rows = conn.execute(
        """SELECT m.game_id, m.series_id, m.finished, m.map, m.patch, s.tournament
           FROM maps m JOIN series s ON s.id = m.series_id"""
    ).fetchall()
    return {
        r["game_id"]: {"map": r["map"], "patch": r["patch"] or "?", "event": r["tournament"] or "?",
                       "region": region_of(r["tournament"]), "series": r["series_id"], "finished": r["finished"]}
        for r in rows if not excluded(r["tournament"])
    }


def ult_round(u: sqlite3.Row) -> int | None:
    """The round an ult_uses row counts toward, or None if it can't be placed for sure.

    Rows written before round_reason existed that were uncertain because the round changed
    between polls stored the new round. If all ten players were still alive at that poll, the
    ult was cast at the end of the previous round (the same rule live.place_ult applies now).
    """
    if u["round_no"] is None:
        return None
    if not u["round_uncertain"]:
        return u["round_no"]
    if u["round_reason"] is None and u["team_alive"] == 5 and u["enemy_alive"] == 5:
        return u["prev_round"] if u["prev_round"] is not None else u["round_no"] - 1
    return None


def comps(conn: sqlite3.Connection, ctx: dict) -> list[dict]:
    agg: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    teams = conn.execute(
        """SELECT mt.game_id, mt.team_id, mt.comp, mt.won FROM map_teams mt
           JOIN maps m ON m.game_id = mt.game_id WHERE m.finished = 1 AND mt.comp IS NOT NULL"""
    ).fetchall()
    rounds = collections.defaultdict(list)
    for r in conn.execute("SELECT game_id, team_id, side, won FROM rounds"):
        rounds[(r["game_id"], r["team_id"])].append((side_of(r["side"]), r["won"]))
    for t in teams:
        c = ctx.get(t["game_id"])
        if not c:
            continue
        key = (c["map"], t["comp"], c["region"], c["event"], c["patch"])
        a = agg[key]
        a["maps"] += 1
        a["map_wins"] += t["won"]
        for side, won in rounds[(t["game_id"], t["team_id"])]:
            a["rounds"] += 1
            a["rounds_won"] += won
            if side:
                a[f"{side}_rounds"] += 1
                a[f"{side}_won"] += won
    return [
        {"map": k[0], "comp": k[1].split(","), "region": k[2], "event": k[3], "patch": k[4], **dict(v)}
        for k, v in sorted(agg.items())
    ]


def buys(conn: sqlite3.Connection, ctx: dict) -> list[dict]:
    econ = {
        (r["game_id"], r["round_no"], r["team_id"]): r["loadout_value"]
        for r in conn.execute("SELECT game_id, round_no, team_id, loadout_value FROM round_economy")
    }
    names = {(r["game_id"], r["team_id"]): r["team_name"] for r in conn.execute(
        "SELECT game_id, team_id, team_name FROM map_teams")}
    by_round = collections.defaultdict(list)
    for r in conn.execute("SELECT game_id, round_no, team_id, won FROM rounds"):
        by_round[(r["game_id"], r["round_no"])].append(r)
    agg: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    for (gid, rnd), pair in by_round.items():
        c = ctx.get(gid)
        if not c or len(pair) != 2 or rnd in PISTOL_ROUNDS:
            continue
        for me, opp in (pair, pair[::-1]):
            mine = buy_type(econ.get((gid, rnd, me["team_id"])))
            theirs = buy_type(econ.get((gid, rnd, opp["team_id"])))
            if not mine or not theirs:
                continue
            key = (c["map"], c["region"], c["event"], c["patch"], names.get((gid, me["team_id"]), "?"),
                   mine, theirs)
            agg[key]["rounds"] += 1
            agg[key]["won"] += me["won"]
    return [
        {"map": k[0], "region": k[1], "event": k[2], "patch": k[3], "team": k[4], "buy": k[5],
         "opp_buy": k[6], **dict(v)}
        for k, v in sorted(agg.items())
    ]


def ults(conn: sqlite3.Connection, ctx: dict) -> list[dict]:
    won = {(r["game_id"], r["round_no"], r["team_id"]): r["won"]
           for r in conn.execute("SELECT game_id, round_no, team_id, won FROM rounds")}
    agg: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    for u in conn.execute("SELECT * FROM ult_uses"):
        c = ctx.get(u["game_id"])
        if not c:
            continue
        rnd = ult_round(u)
        outcome = won.get((u["game_id"], rnd, u["team_id"])) if rnd is not None else None
        key = (c["map"], c["region"], c["event"], c["patch"], u["agent"] or "?",
               buy_type(u["team_loadout"]) or "Unknown",
               advantage_label(u["team_alive"], u["enemy_alive"]) or "Unknown",
               clock_bucket(u["clock_seconds"]) or "Unknown")
        a = agg[key]
        a["uses"] += 1
        if outcome is not None:
            a["decided"] += 1
            a["round_won"] += outcome
    return [
        {"map": k[0], "region": k[1], "event": k[2], "patch": k[3], "agent": k[4], "buy": k[5],
         "advantage": k[6], "clock": k[7], **dict(v)}
        for k, v in sorted(agg.items())
    ]


def ult_rounds(conn: sqlite3.Connection, ctx: dict) -> list[dict]:
    """Team-rounds in which the team used a given agent's ult, split by whether the other team
    also used that same agent's ult in the same round (a "mirror"). Rounds whose ult could not
    be placed in one round for sure are left out.

    In a mirror one team wins and the other loses, so the win rate over both is always 50%.
    first_rounds/first_won count only the team that ulted first, when the polls could tell."""
    won = {(r["game_id"], r["round_no"], r["team_id"]): r["won"]
           for r in conn.execute("SELECT game_id, round_no, team_id, won FROM rounds")}
    # (game, round, agent) -> {team: when it was first seen using the ult}
    used: dict[tuple, dict[str, str]] = collections.defaultdict(dict)
    for u in conn.execute("SELECT * FROM ult_uses WHERE agent IS NOT NULL"):
        rnd = ult_round(u)
        if rnd is not None:
            teams = used[(u["game_id"], rnd, u["agent"])]
            seen = u["captured_at"] or ""
            teams[u["team_id"]] = min(teams.get(u["team_id"], seen), seen)
    agg: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    for (gid, rnd, agent), teams in used.items():
        c = ctx.get(gid)
        if not c:
            continue
        mirror = len(teams) > 1
        first = min(teams, key=teams.get) if mirror and len(set(teams.values())) > 1 else None
        for team in teams:
            outcome = won.get((gid, rnd, team))
            if outcome is None:
                continue
            key = (c["map"], c["region"], c["event"], c["patch"], agent, mirror)
            agg[key]["rounds"] += 1
            agg[key]["won"] += outcome
            if team == first:
                agg[key]["first_rounds"] += 1
                agg[key]["first_won"] += outcome
    return [
        {"map": k[0], "region": k[1], "event": k[2], "patch": k[3], "agent": k[4], "mirror": k[5], **dict(v)}
        for k, v in sorted(agg.items())
    ]


def build(conn: sqlite3.Connection, out: pathlib.Path = SITE_DATA) -> dict:
    ctx = _map_context(conn)
    finished_series = {r["id"] for r in conn.execute("SELECT id, tournament FROM series WHERE finished = 1")
                       if not excluded(r["tournament"])}
    econ_rounds = {(r[0], r[1]) for r in conn.execute("SELECT game_id, round_no FROM round_economy")
                   if r[0] in ctx}
    ult_rows = [u for u in conn.execute("SELECT * FROM ult_uses") if u["game_id"] in ctx]
    data = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "buy_thresholds": [{"name": n, "min_loadout": f} for n, f in BUY_TYPES],
        "counts": {
            "series": len(finished_series),
            "maps": sum(1 for c in ctx.values() if c["finished"]),
            "rounds_with_economy": len(econ_rounds),
            "ults": len(ult_rows),
            "ults_unplaced": sum(1 for u in ult_rows if ult_round(u) is None),
        },
        "comps": comps(conn, ctx),
        "buys": buys(conn, ctx),
        "ults": ults(conn, ctx),
        "ult_rounds": ult_rounds(conn, ctx),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, separators=(",", ":")))
    return data["counts"]


def mark_sample(out: pathlib.Path = SITE_DATA) -> None:
    """Flag data.json as made-up so the dashboard shows a banner."""
    data = json.loads(out.read_text())
    data["sample"] = True
    out.write_text(json.dumps(data, separators=(",", ":")))
