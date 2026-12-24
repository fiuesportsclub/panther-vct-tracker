"""Turn the database into site/data.json: aggregated rows only, no raw feed data.

Every row carries map, region, event and patch so the dashboard can filter and re-sum them.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import pathlib
import sqlite3

from .collect import comp_of, excluded, region_of
from .live import BUY_CLOCK_MAX, FIRST_ROUND_OF_SECOND_HALF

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


def _complete(teams: list[sqlite3.Row], rounds: list[sqlite3.Row]) -> bool:
    """True if GRID's record of a finished map fits the rules of the game.

    In a few maps GRID lost rounds, or kept rounds that were replayed after a rollback. Then the
    score isn't a final score, the winner has fewer rounds, or the sides don't swap after round 12.
    """
    if len(teams) != 2 or sum(t["won"] for t in teams) != 1:
        return False
    winner, loser = sorted(teams, key=lambda t: -t["won"])
    high, low = winner["score"] or 0, loser["score"] or 0
    if not (high == 13 and low <= 11 or high > 13 and high - low == 2):
        return False
    for t in teams:
        mine = [r for r in rounds if r["team_id"] == t["team_id"]]
        if sum(r["won"] for r in mine) != t["score"]:
            return False
        halves = [{side_of(r["side"]) for r in mine if first <= r["round_no"] <= first + 11} for first in (1, 13)]
        if any(len(h) > 1 for h in halves) or halves[0] == halves[1]:
            return False
    return True


def _left_out_maps(conn: sqlite3.Connection) -> set[str]:
    """Finished maps that no table should count: incomplete records, and second copies of a map
    that GRID lists twice in the same series."""
    teams, rounds = collections.defaultdict(list), collections.defaultdict(list)
    for t in conn.execute("SELECT game_id, team_id, won, score FROM map_teams"):
        teams[t["game_id"]].append(t)
    for r in conn.execute("SELECT * FROM rounds ORDER BY round_no, team_id"):
        rounds[r["game_id"]].append(r)
    out, seen = set(), set()
    for m in conn.execute("SELECT game_id, series_id, map FROM maps WHERE finished = 1 ORDER BY series_id, seq"):
        gid = m["game_id"]
        copy = (m["series_id"], m["map"], tuple((r["round_no"], r["team_id"], r["won"], r["win_type"])
                                                for r in rounds[gid]))
        if not _complete(teams[gid], rounds[gid]) or copy in seen:
            out.add(gid)
        seen.add(copy)
    return out


def _map_context(conn: sqlite3.Connection) -> dict[str, dict]:
    """Map id -> filter fields. Test/sandbox series and maps with a broken record are left out, so
    every table skips them.
    The region is worked out again from the event name so older rows pick up regex fixes."""
    rows = conn.execute(
        """SELECT m.game_id, m.series_id, m.finished, m.map, m.patch, s.tournament
           FROM maps m JOIN series s ON s.id = m.series_id"""
    ).fetchall()
    left_out = _left_out_maps(conn)
    return {
        r["game_id"]: {"map": r["map"], "patch": r["patch"] or "?", "event": r["tournament"] or "?",
                       "region": region_of(r["tournament"]), "series": r["series_id"], "finished": r["finished"]}
        for r in rows if not excluded(r["tournament"]) and r["game_id"] not in left_out
    }


def _legacy_round_change(u: sqlite3.Row) -> bool:
    """Rows written before round_reason existed only say that the round changed between two polls.
    They stored the new round, and those polls could be about a minute apart."""
    return bool(u["round_uncertain"]) and u["round_reason"] is None and u["round_no"] is not None


def is_points_reset(u: sqlite3.Row) -> bool:
    """Older rows that are the half-time reset of everyone's ult points, not ults. The live poller
    no longer stores these (see live.points_reset)."""
    return _legacy_round_change(u) and u["round_no"] == FIRST_ROUND_OF_SECOND_HALF


def ult_round(u: sqlite3.Row) -> int | None:
    """The round an ult_uses row counts toward, or None if it can't be placed for sure.

    For older rows, the ult belongs to the previous round if the new one was still in its buy
    phase: all ten players alive and the clock at 45 or less. With polls a minute apart, the
    playing time can't have run down that far yet (the same reasoning as live.still_buying).
    """
    if u["round_no"] is None:
        return None
    if not u["round_uncertain"]:
        return u["round_no"]
    if (_legacy_round_change(u) and not is_points_reset(u) and u["team_alive"] == 5 and u["enemy_alive"] == 5
            and 0 < (u["clock_seconds"] or 0) <= BUY_CLOCK_MAX):
        return u["prev_round"] if u["prev_round"] is not None else u["round_no"] - 1
    return None


def possible_rounds(u: sqlite3.Row) -> set[int]:
    """Every round an ult that ult_round can't place may have been cast in."""
    if u["round_no"] is None:
        return set()
    first = u["prev_round"] if u["prev_round"] is not None else u["round_no"] - 1
    return set(range(min(first, u["round_no"]), u["round_no"] + 1))


def _ults(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return [u for u in conn.execute("SELECT * FROM ult_uses") if not is_points_reset(u)]


def comps(conn: sqlite3.Connection, ctx: dict) -> list[dict]:
    agg: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    teams = conn.execute(
        """SELECT mt.game_id, mt.team_id, mt.won FROM map_teams mt
           JOIN maps m ON m.game_id = mt.game_id WHERE m.finished = 1"""
    ).fetchall()
    # Not map_teams.comp: older rows have none if GRID listed a sixth person.
    agents = collections.defaultdict(list)
    for p in conn.execute("SELECT game_id, team_id, agent FROM map_players"):
        agents[(p["game_id"], p["team_id"])].append(p["agent"])
    rounds = collections.defaultdict(list)
    for r in conn.execute("SELECT game_id, team_id, side, won FROM rounds"):
        rounds[(r["game_id"], r["team_id"])].append((side_of(r["side"]), r["won"]))
    for t in teams:
        c = ctx.get(t["game_id"])
        comp = comp_of(agents[(t["game_id"], t["team_id"])])
        if not c or not comp:
            continue
        key = (c["map"], comp, c["region"], c["event"], c["patch"])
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
    bought = {(r["game_id"], r["round_no"], r["team_id"]): r["loadout_value"]
              for r in conn.execute("SELECT game_id, round_no, team_id, loadout_value FROM round_economy")}
    agg: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    for u in _ults(conn):
        c = ctx.get(u["game_id"])
        if not c:
            continue
        rnd = ult_round(u)
        outcome = won.get((u["game_id"], rnd, u["team_id"])) if rnd is not None else None
        # The buy is what the team started the round with; its loadout at the ult shrinks with every
        # death. Players alive and the clock were read when the ult was noticed, so they only
        # describe the ult if that was still the same round.
        same_round = not u["round_uncertain"] and u["round_reason"] is None
        key = (c["map"], c["region"], c["event"], c["patch"], u["agent"] or "?",
               buy_type(bought.get((u["game_id"], rnd, u["team_id"]))) or "Unknown",
               (advantage_label(u["team_alive"], u["enemy_alive"]) if same_round else None) or "Unknown",
               (clock_bucket(u["clock_seconds"]) if same_round else None) or "Unknown")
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
    be placed in one round for sure are left out. If the other team has such an ult that may
    belong to this round, "mirror" is null: the round counts, but not as with or without a mirror.

    In a mirror one team wins and the other loses, so the win rate over both is always 50%.
    first_rounds/first_won count only the team that ulted first, when the polls could tell."""
    won = {(r["game_id"], r["round_no"], r["team_id"]): r["won"]
           for r in conn.execute("SELECT game_id, round_no, team_id, won FROM rounds")}
    # (game, round, agent) -> {team: when it was first seen using the ult}
    used: dict[tuple, dict[str, str]] = collections.defaultdict(dict)
    maybe: dict[tuple, set[str]] = collections.defaultdict(set)  # same key -> teams that may have
    for u in _ults(conn):
        if u["agent"] is None:
            continue
        rnd = ult_round(u)
        if rnd is None:
            for r in possible_rounds(u):
                maybe[(u["game_id"], r, u["agent"])].add(u["team_id"])
        else:
            teams = used[(u["game_id"], rnd, u["agent"])]
            seen = u["captured_at"] or ""
            teams[u["team_id"]] = min(teams.get(u["team_id"], seen), seen)
    agg: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    for (gid, rnd, agent), teams in used.items():
        c = ctx.get(gid)
        if not c:
            continue
        mirror = True if len(teams) > 1 else None if maybe[(gid, rnd, agent)] - set(teams) else False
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
        for k, v in sorted(agg.items(), key=lambda kv: tuple(map(str, kv[0])))
    ]


def build(conn: sqlite3.Connection, out: pathlib.Path = SITE_DATA) -> dict:
    ctx = _map_context(conn)
    finished_series = {r["id"] for r in conn.execute("SELECT id, tournament FROM series WHERE finished = 1")
                       if not excluded(r["tournament"])}
    econ_rounds = {(r[0], r[1]) for r in conn.execute("SELECT game_id, round_no FROM round_economy")
                   if r[0] in ctx}
    ult_rows = [u for u in _ults(conn) if u["game_id"] in ctx]
    data = {
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "buy_thresholds": [{"name": n, "min_loadout": f} for n, f in BUY_TYPES],
        "counts": {
            "series": len(finished_series),
            "maps": sum(1 for c in ctx.values() if c["finished"]),
            "maps_left_out": sum(1 for m in conn.execute(
                "SELECT m.game_id, s.tournament FROM maps m JOIN series s ON s.id = m.series_id WHERE m.finished = 1")
                if not excluded(m["tournament"]) and m["game_id"] not in ctx),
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
