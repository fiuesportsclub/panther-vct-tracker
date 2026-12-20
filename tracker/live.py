"""Live capture for the stats that GRID Open Access does not keep per round.

GRID keeps economy (loadoutValue, money) and ultimatePoints only on the current map snapshot,
so this polls each live series about every 10 seconds (Open Access allows 6 calls per series
per minute) and records:

  * round economy: the highest team loadout value seen while all ten players were alive,
    which is the closest snapshot to "what each team bought";
  * ult usage: a player's ultimatePoints dropping between two polls means they used their ult.

The data is delayed 5 minutes by GRID; that does not matter for these stats.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
import time

from . import queries
from .collect import excluded, iso, list_series, store_summary, upsert_series_list
from .grid import GridClient

log = logging.getLogger("tracker.live")



def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def current_round(game: dict) -> int | None:
    rounds = [s for s in game.get("segments") or [] if s.get("type") == "round" and s.get("started")]
    live = [s["sequenceNumber"] for s in rounds if not s.get("finished")]
    if live:
        return max(live)
    return None


def place_ult(rnd: int | None, prev_round: int | None, all_alive: bool) -> tuple[int | None, bool, str | None]:
    """Decide which round an ult belongs to when its points dropped between two polls.

    rnd is the live round at this poll, prev_round the live round at the previous poll.
    Returns (round_no, uncertain, reason); reason is None when both polls saw the same round.

    Polls are about 10 seconds apart, so a round can end and the next begin between them.
    If the new round still shows all ten players alive, it is still in (or just past) the buy
    phase, where nobody ults, so the ult was cast at the end of the previous round.
    """
    if rnd is not None and rnd == prev_round:
        return rnd, False, None
    if rnd is None:
        return prev_round, True, "no_live_round"
    if prev_round is None:
        return rnd, True, "no_previous_round"
    if rnd - prev_round != 1:
        return rnd, True, "rounds_skipped"
    if all_alive:
        return prev_round, False, "round_change_all_alive"
    return rnd, True, "round_change_after_death"


class SeriesTracker:
    """Keeps the previous snapshot of one series so changes between polls can be detected."""

    def __init__(self, conn: sqlite3.Connection, series_id: str):
        self.conn, self.series_id = conn, series_id
        self.ult_points: dict[tuple[str, str], int] = {}  # (game_id, player_id) -> points
        self.last_round: dict[str, int | None] = {}

    def observe(self, state: dict, captured_at: dt.datetime | None = None) -> dict:
        captured_at = captured_at or _now()
        found = {"economy": 0, "ults": 0}
        for g in state.get("games") or []:
            if not g.get("started") or g.get("finished") or not g.get("map"):
                continue
            self._ensure_map(g)
            rnd = current_round(g)
            prev_round = self.last_round.get(g["id"])
            teams = g.get("teams") or []
            alive = {t["id"]: sum(1 for p in t.get("players") or [] if p.get("alive")) for t in teams}
            all_alive = len(teams) == 2 and all(n == 5 for n in alive.values())

            if rnd is not None and all_alive:
                for t in teams:
                    if t.get("loadoutValue") is None:
                        continue
                    self.conn.execute(
                        """INSERT INTO round_economy VALUES (?,?,?,?,?,1)
                           ON CONFLICT(game_id, round_no, team_id) DO UPDATE SET
                             money = CASE WHEN excluded.loadout_value > loadout_value
                                          THEN excluded.money ELSE money END,
                             loadout_value = MAX(loadout_value, excluded.loadout_value),
                             samples = samples + 1""",
                        (g["id"], rnd, t["id"], t["loadoutValue"], t.get("money")),
                    )
                    found["economy"] += 1

            clock = g.get("clock") or {}
            for t in teams:
                enemy = next((o for o in teams if o["id"] != t["id"]), None)
                for p in t.get("players") or []:
                    key = (g["id"], p["id"])
                    pts = p.get("ultimatePoints")
                    if pts is None:
                        continue
                    before = self.ult_points.get(key)
                    self.ult_points[key] = pts
                    if before is None or pts >= before or before == 0:
                        continue
                    round_no, uncertain, reason = place_ult(rnd, prev_round, all_alive)
                    self.conn.execute(
                        """INSERT OR IGNORE INTO ult_uses (game_id, round_no, round_uncertain, prev_round,
                             round_reason, team_id, player_id, player_name, agent, points_before, clock_seconds,
                             clock_ticks_backwards, clock_type, team_alive, enemy_alive, team_loadout, captured_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (g["id"], round_no, int(uncertain), prev_round, reason, t["id"], p["id"],
                         p.get("name"), ((p.get("character") or {}).get("name") or "").title() or None,
                         before, clock.get("currentSeconds"), int(bool(clock.get("ticksBackwards"))), clock.get("type"),
                         alive.get(t["id"]), alive.get(enemy["id"]) if enemy else None,
                         t.get("loadoutValue"), iso(captured_at)),
                    )
                    found["ults"] += 1
            self.last_round[g["id"]] = rnd
        self.conn.commit()
        return found

    def _ensure_map(self, g: dict) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO maps (game_id, series_id, seq, map, finished) VALUES (?,?,?,?,0)",
            (g["id"], self.series_id, g.get("sequenceNumber"), (g["map"]["name"] or "").title()),
        )


def find_live_series(client: GridClient, conn: sqlite3.Connection, lookback_hours: int = 12) -> list[str]:
    now = _now()
    nodes = list_series(client, now - dt.timedelta(hours=lookback_hours), now + dt.timedelta(minutes=30))
    upsert_series_list(conn, nodes)
    done = {r[0] for r in conn.execute("SELECT id FROM series WHERE finished = 1")}
    live = []
    for n in nodes:
        if n["id"] in done:
            continue
        tournament = (n.get("tournament") or {}).get("name") or ""
        if excluded(tournament):
            log.info("Skipping %s (%s): excluded tournament", n["id"], tournament)
            continue
        if dt.datetime.fromisoformat(n["startTimeScheduled"].replace("Z", "+00:00")) > now:
            continue
        state = client.series_state(queries.SERIES_LIVE, n["id"]).get("seriesState")
        if state and state.get("started") and not state.get("finished"):
            log.info("Live: series %s, %s, scheduled %s", n["id"], tournament, n["startTimeScheduled"])
            live.append(n["id"])
    return live


def upcoming_within(conn: sqlite3.Connection, minutes: int) -> bool:
    now = _now()
    row = conn.execute(
        "SELECT 1 FROM series WHERE finished = 0 AND start_time > ? AND start_time <= ? LIMIT 1",
        (iso(now), iso(now + dt.timedelta(minutes=minutes))),
    ).fetchone()
    return row is not None


def run(client: GridClient, conn: sqlite3.Connection, budget_minutes: float = 330,
        series_ids: list[str] | None = None, wait_for_upcoming: int = 45,
        rediscover_every: float = 300) -> dict:
    """Poll live series until none are live (or the time budget runs out).

    series_ids pins the poller to given ids (for example the sandbox loop feed) and skips discovery.
    """
    deadline = time.monotonic() + budget_minutes * 60
    trackers: dict[str, SeriesTracker] = {}
    totals = {"polls": 0, "economy": 0, "ults": 0, "series": set()}
    next_discovery = 0.0
    while time.monotonic() < deadline:
        if series_ids is None and time.monotonic() >= next_discovery:
            for sid in find_live_series(client, conn):
                trackers.setdefault(sid, SeriesTracker(conn, sid))
            next_discovery = time.monotonic() + rediscover_every
        elif series_ids is not None:
            for sid in series_ids:
                trackers.setdefault(sid, SeriesTracker(conn, sid))

        if not trackers:
            if series_ids is None and upcoming_within(conn, wait_for_upcoming):
                log.info("No live series yet, one is scheduled soon; waiting.")
                time.sleep(60)
                continue
            break

        for sid in list(trackers):
            state = client.series_state(queries.SERIES_LIVE, sid).get("seriesState")  # rate-limited per series
            totals["polls"] += 1
            if not state:
                continue
            found = trackers[sid].observe(state)
            totals["economy"] += found["economy"]
            totals["ults"] += found["ults"]
            totals["series"].add(sid)
            if found["economy"] or found["ults"]:
                log.info("Series %s: %d economy samples, %d ults", sid, found["economy"], found["ults"])
            if state.get("finished") and series_ids is None:
                summary = client.series_state(queries.SERIES_SUMMARY, sid).get("seriesState")
                if summary:
                    store_summary(conn, sid, summary)
                    conn.execute("UPDATE series SET finished = 1, summary_at = ? WHERE id = ?", (iso(_now()), sid))
                    conn.commit()
                del trackers[sid]
            elif series_ids is not None:
                # Sandbox / pinned mode: keep round results current from the live snapshot.
                store_summary(conn, sid, state)
    totals["series"] = sorted(totals["series"])
    return totals
