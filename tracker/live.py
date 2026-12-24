"""Live capture for the stats that GRID Open Access does not keep per round.

GRID keeps economy (loadoutValue, money) and ultimatePoints only on the current map snapshot,
so this polls each live series about every 10 seconds (Open Access allows 6 calls per series
per minute) and records:

  * round economy: the highest team loadout value seen while all ten players were alive,
    which is the closest snapshot to "what each team bought";
  * ult usage: a player's ultimatePoints dropping between two polls means they used their ult,
    except when the game itself lowers everyone's points (see points_reset).

The data is delayed 5 minutes by GRID; that does not matter for these stats.
"""
from __future__ import annotations

import datetime as dt
import http.client
import json
import logging
import sqlite3
import time

from . import queries
from .collect import excluded, iso, list_series, store_summary, upsert_series_list
from .grid import GridClient, GridError

log = logging.getLogger("tracker.live")

# Open Access allows 6 calls per series per minute. Spacing them evenly matters: sending them
# back to back uses the whole minute's allowance in seconds and leaves the rest of it unwatched.
POLL_SECONDS = 10.1
# A series can start late or early: keep checking from this long before its scheduled start...
EARLY = dt.timedelta(minutes=15)
# ...and keep a run waiting for it until this long after.
LATE = dt.timedelta(hours=3)
# A series scheduled longer ago than this is no longer watched, even if GRID never marks it
# finished. This is also what stops runs from handing off forever.
LOOKBACK = dt.timedelta(hours=12)
# Give up (and fail visibly) after this long without one successful answer from GRID.
MAX_OUTAGE_SECONDS = 900
# A cast takes an ult from full (6 or more points) to zero. A drop of 3 or less is not a cast: every
# overtime round starts with all players set to 3 points short of full, which lowers anyone above that.
MIN_ULT_DROP = 4
FIRST_ROUND_OF_SECOND_HALF = 13
# Every round opens with a buy phase of at least 30 seconds, in which nobody can ult. If the last
# poll was this recent and saw the previous round, the new round is still in its buy phase.
BUY_PHASE_SECONDS = 25
# After a longer gap the round clock can still show it: buy phases count down from 30 or 45, and the
# playing time only gets down to 45 at least 85 seconds (30 of buying, 55 of play) into a round.
BUY_CLOCK_MAX = 45
BUY_CLOCK_MAX_GAP = 80
TRANSIENT = (GridError, OSError, http.client.HTTPException, ValueError)


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def current_round(game: dict) -> int | None:
    rounds = [s for s in game.get("segments") or [] if s.get("type") == "round" and s.get("started")]
    live = [s["sequenceNumber"] for s in rounds if not s.get("finished")]
    if live:
        return max(live)
    return None


def lineup(team: dict) -> list[dict]:
    """The team's players in the map. GRID sometimes also lists a substitute or coach, without an agent."""
    players = team.get("players") or []
    return [p for p in players if (p.get("character") or {}).get("name")] or players


def points_reset(rnd: int | None, prev_round: int | None, points: list[int | None]) -> bool:
    """True if ultimate points went down because the second half began, not because of ults.

    The game sets everyone to zero at half-time. Seen from one poll to the next that looks like
    up to ten ults at once. An ult cast in the last seconds of round 12 can't be told apart from
    the reset, so it is not counted either.
    """
    if points and all(p == 0 for p in points):
        return True
    if rnd is None:
        return False
    if prev_round is None:
        return rnd == FIRST_ROUND_OF_SECOND_HALF
    return prev_round < FIRST_ROUND_OF_SECOND_HALF <= rnd


def still_buying(all_alive: bool, gap_seconds: float, clock_seconds: int | None) -> bool:
    """True if a round that started after the last poll is certainly still in its buy phase."""
    if not all_alive:
        return False
    if gap_seconds <= BUY_PHASE_SECONDS:
        return True
    return clock_seconds is not None and 0 < clock_seconds <= BUY_CLOCK_MAX and gap_seconds <= BUY_CLOCK_MAX_GAP


def place_ult(rnd: int | None, prev_round: int | None, buying: bool) -> tuple[int | None, bool, str | None]:
    """Decide which round an ult belongs to when its points dropped between two polls.

    rnd is the live round at this poll, prev_round the live round at the previous poll, and
    buying says whether rnd is certainly still in its buy phase (see still_buying).
    Returns (round_no, uncertain, reason); reason is None when both polls saw the same round.

    Polls are about 10 seconds apart, so a round can end and the next begin between them.
    Nobody ults in the buy phase, so an ult first seen there was cast at the end of the previous
    round. After a longer gap in the polling, it could have been cast in either round.
    """
    if rnd is not None and rnd == prev_round:
        return rnd, False, None
    if rnd is None:
        return prev_round, True, "no_live_round"
    if prev_round is None:
        return rnd, True, "no_previous_round"
    if rnd - prev_round != 1:
        return rnd, True, "rounds_skipped"
    if buying:
        return prev_round, False, "round_change_buy_phase"
    return rnd, True, "round_change_in_play"


class SeriesTracker:
    """Keeps the previous snapshot of one series so changes between polls can be detected.

    The snapshot is also stored in live_state, so when one run hands off to the next, the new
    run compares its first poll with the old run's last one.
    """

    def __init__(self, conn: sqlite3.Connection, series_id: str):
        self.conn, self.series_id = conn, series_id
        self.ult_points: dict[tuple[str, str], int] = {}  # (game_id, player_id) -> points
        self.last_round: dict[str, int | None] = {}
        self.last_seen: dict[str, dt.datetime] = {}  # when each map was last polled
        self.in_play = False  # a map was being played at the last poll
        for r in conn.execute("SELECT game_id, last_round, ult_points, updated_at FROM live_state WHERE series_id = ?",
                              (series_id,)):
            self.last_round[r["game_id"]] = r["last_round"]
            self.last_seen[r["game_id"]] = dt.datetime.fromisoformat(r["updated_at"].replace("Z", "+00:00"))
            for player, pts in json.loads(r["ult_points"]).items():
                self.ult_points[(r["game_id"], player)] = pts

    def forget(self) -> None:
        """Drop the stored snapshot once the series is no longer watched."""
        self.conn.execute("DELETE FROM live_state WHERE series_id = ?", (self.series_id,))
        self.conn.commit()

    def observe(self, state: dict, captured_at: dt.datetime | None = None) -> dict:
        captured_at = captured_at or _now()
        found = {"economy": 0, "ults": 0}
        self.in_play = False
        for g in state.get("games") or []:
            if not g.get("started") or g.get("finished") or not g.get("map"):
                continue
            self.in_play = True
            self._ensure_map(g)
            rnd = current_round(g)
            prev_round = self.last_round.get(g["id"])
            teams = g.get("teams") or []
            alive = {t["id"]: sum(1 for p in lineup(t) if p.get("alive")) for t in teams}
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
            seen = self.last_seen.get(g["id"])
            gap = (captured_at - seen).total_seconds() if seen else float("inf")
            self.last_seen[g["id"]] = captured_at
            buying = still_buying(all_alive, gap, clock.get("currentSeconds"))
            reset = points_reset(rnd, prev_round, [p.get("ultimatePoints") for t in teams for p in lineup(t)])
            for t in teams:
                enemy = next((o for o in teams if o["id"] != t["id"]), None)
                for p in t.get("players") or []:
                    key = (g["id"], p["id"])
                    pts = p.get("ultimatePoints")
                    if pts is None:
                        continue
                    before = self.ult_points.get(key)
                    self.ult_points[key] = pts
                    if before is None or before - pts < MIN_ULT_DROP or reset:
                        continue
                    round_no, uncertain, reason = place_ult(rnd, prev_round, buying)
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
            points = {player: pts for (gid, player), pts in self.ult_points.items() if gid == g["id"]}
            self.conn.execute("INSERT OR REPLACE INTO live_state VALUES (?,?,?,?,?)",
                              (g["id"], self.series_id, rnd, json.dumps(points), iso(captured_at)))
        self.conn.commit()
        return found

    def _ensure_map(self, g: dict) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO maps (game_id, series_id, seq, map, finished) VALUES (?,?,?,?,0)",
            (g["id"], self.series_id, g.get("sequenceNumber"), (g["map"]["name"] or "").title()),
        )


def refresh_schedule(client: GridClient, conn: sqlite3.Connection, ahead: dt.timedelta) -> None:
    now = _now()
    upsert_series_list(conn, list_series(client, now - LOOKBACK, now + ahead))


def scheduled(conn: sqlite3.Connection, start: dt.datetime, end: dt.datetime) -> list[str]:
    """Unfinished real matches (no test feeds) scheduled between start and end."""
    rows = conn.execute(
        "SELECT id, tournament FROM series WHERE finished = 0 AND start_time > ? AND start_time <= ? "
        "ORDER BY start_time", (iso(start), iso(end))).fetchall()
    return [r["id"] for r in rows if not excluded(r["tournament"])]


def store_finished(client: GridClient, conn: sqlite3.Connection, series_id: str) -> None:
    summary = client.series_state(queries.SERIES_SUMMARY, series_id).get("seriesState")
    if summary:
        store_summary(conn, series_id, summary)
        conn.execute("UPDATE series SET finished = 1, summary_at = ? WHERE id = ?", (iso(_now()), series_id))
        conn.commit()


def find_started(client: GridClient, conn: sqlite3.Connection, candidates: list[str],
                 on_error) -> dict[str, dict]:
    """First snapshot of each candidate being played now. Ones that already ended are stored on the way.
    One series failing must not hide the others, so errors go to on_error(what, error)."""
    live = {}
    for sid in candidates:
        try:
            state = client.series_state(queries.SERIES_LIVE, sid, attempts=1).get("seriesState")
            if not state or not state.get("started"):
                continue
            if state.get("finished"):
                store_finished(client, conn, sid)
            else:
                log.info("Live: series %s", sid)
                live[sid] = state
        except TRANSIENT as e:
            on_error(f"Series {sid}: start check", e)
    return live


def run(client: GridClient, conn: sqlite3.Connection, budget_minutes: float = 325,
        soft_minutes: float | None = None, series_ids: list[str] | None = None,
        wait_minutes: float = 180, rediscover_every: float = 300, start_check_every: float = 30) -> dict:
    """Poll live series, and wait for ones scheduled in the next wait_minutes.

    Ends when nothing is live or due, or when the time budget runs out. In the second case
    "handoff" is true: another run should start right away. After soft_minutes the run ends at
    the first moment no map is being played, so the handoff falls between maps when it can.

    series_ids pins the poller to given ids (for example the sandbox loop feed) and skips discovery.
    """
    started = time.monotonic()
    deadline = started + budget_minutes * 60
    soft_deadline = started + (budget_minutes if soft_minutes is None else soft_minutes) * 60
    ahead = dt.timedelta(minutes=wait_minutes)
    pinned = series_ids is not None
    trackers: dict[str, SeriesTracker] = {sid: SeriesTracker(conn, sid) for sid in series_ids or []}
    next_poll: dict[str, float] = {}
    ended: set[str] = set()  # finished; the final summary is fetched at the next poll slot, so it
                             # never waits on the rate limit while other series need polling
    totals = {"polls": 0, "economy": 0, "ults": 0, "empty": 0, "errors": 0, "series": set(), "handoff": False}
    status: dict[str, str] = {}  # last logged status of each series
    next_refresh = next_check = 0.0
    last_ok = started
    waiting_logged = False

    def failed(what: str, error: Exception) -> None:
        totals["errors"] += 1
        log.warning("%s failed: %s", what, error)
        if time.monotonic() - last_ok > MAX_OUTAGE_SECONDS:
            raise error

    def log_status(sid: str, now: str) -> None:
        if status.get(sid) != now:
            status[sid] = now
            log.info("Series %s: %s", sid, now)

    def observe(sid: str, state: dict) -> None:
        found = trackers[sid].observe(state)
        totals["polls"] += 1
        totals["economy"] += found["economy"]
        totals["ults"] += found["ults"]
        totals["series"].add(sid)
        log_status(sid, "map in play" if trackers[sid].in_play else "no map in play")
        if found["economy"] or found["ults"]:
            log.info("Series %s: %d economy samples, %d ults", sid, found["economy"], found["ults"])

    def due() -> list[str]:
        now = _now()
        return [s for s in scheduled(conn, now - LATE, now + ahead) if s not in trackers]

    while True:
        now = time.monotonic()
        if now >= deadline or (now >= soft_deadline and not any(t.in_play for t in trackers.values())):
            totals["handoff"] = not pinned and bool(trackers or due())
            break

        if not pinned and now >= next_check:
            next_check = now + start_check_every
            utc = _now()
            since = utc - LATE
            if now >= next_refresh:
                try:
                    refresh_schedule(client, conn, ahead)
                    last_ok = time.monotonic()
                except TRANSIENT as e:
                    failed("Listing series", e)
                    if not trackers:
                        time.sleep(start_check_every)
                        continue
                else:
                    next_refresh = now + rediscover_every
                    since = utc - LOOKBACK
                    current = set(scheduled(conn, since, utc + ahead))
                    for sid in [s for s in trackers if s not in current]:
                        log.info("Series %s: no longer watched", sid)
                        trackers.pop(sid).forget()
            candidates = [s for s in scheduled(conn, since, utc + EARLY) if s not in trackers]
            for sid, state in find_started(client, conn, candidates, failed).items():
                trackers[sid] = SeriesTracker(conn, sid)
                next_poll[sid] = time.monotonic() + POLL_SECONDS
                observe(sid, state)

        if not trackers:
            if pinned or not due():
                break
            if not waiting_logged:
                log.info("No live series yet, one is scheduled soon; waiting.")
                waiting_logged = True
            time.sleep(max(0.0, min(next_check, deadline) - time.monotonic()))
            continue
        waiting_logged = False

        for sid in list(trackers):
            if time.monotonic() < next_poll.get(sid, 0.0):
                continue
            next_poll[sid] = time.monotonic() + POLL_SECONDS
            try:
                if sid in ended:
                    store_finished(client, conn, sid)
                    log.info("Series %s: finished", sid)
                    trackers.pop(sid).forget()
                    continue
                state = client.series_state(queries.SERIES_LIVE, sid, attempts=1).get("seriesState")
                last_ok = time.monotonic()
                if not state:
                    totals["empty"] += 1
                    log_status(sid, "GRID has no data right now")
                    continue
                observe(sid, state)
                if pinned:
                    # Sandbox / pinned mode: keep round results current from the live snapshot.
                    store_summary(conn, sid, state)
                elif state.get("finished"):
                    ended.add(sid)
            except TRANSIENT as e:
                failed(f"Series {sid}: poll", e)

        wake = [next_poll.get(s, 0.0) for s in trackers] + [deadline] + ([] if pinned else [next_check])
        time.sleep(max(0.0, min(wake) - time.monotonic()))
    totals["series"] = sorted(totals["series"])
    return totals
