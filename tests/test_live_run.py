"""The live poller's loop, run against a made-up GRID feed and a fake clock."""
import datetime as dt
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.test_tracker import snapshot
from tracker import db, grid, live, queries
from tracker.grid import GridClient, GridError

T0 = dt.datetime(2027, 1, 11, 8, 0, tzinfo=dt.timezone.utc)
SCRIPT = pathlib.Path(__file__).resolve().parent.parent / ".github" / "scripts" / "wait-for-poller.sh"


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += max(seconds, 0.001)

    def now(self):
        return T0 + dt.timedelta(seconds=self.t)


class FakeGrid:
    """series: id -> (scheduled minute, start minute, end minute, tournament)."""

    def __init__(self, clock, series, breaks=()):
        self.clock, self.series, self.breaks = clock, series, breaks
        self.polls = []  # (seconds, series id)
        self.down = lambda minute, sid: False

    def __call__(self, url, query, variables):
        self.clock.t += 0.3
        minute = self.clock.t / 60
        sid = variables.get("id")
        if self.down(minute, sid):
            raise GridError("HTTP 500")
        if query == queries.LIST_SERIES:
            nodes = [{"id": s, "startTimeScheduled": live.iso(T0 + dt.timedelta(minutes=v[0])),
                      "tournament": {"name": v[3]}, "teams": []} for s, v in self.series.items()]
            nodes = [n for n in nodes if variables["from"] <= n["startTimeScheduled"] <= variables["to"]]
            return {"data": {"allSeries": {"pageInfo": {"hasNextPage": False}, "edges": [{"node": n} for n in nodes]}}}
        _, start, end, _ = self.series[sid]
        if start is None or minute < start:
            return {"data": {"seriesState": None}}
        if query == queries.SERIES_LIVE:
            self.polls.append((self.clock.t, sid))
        state = snapshot(int((minute - start) // 2) + 1)
        state["games"][0]["id"] = f"{sid}-g1"
        if minute >= end or any(a <= minute < b for a, b in self.breaks):
            state["games"][0]["finished"] = True
        return {"data": {"seriesState": {"started": True, "finished": minute >= end, **state}}}


class LiveRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name) / "t.db"
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        self.clock = FakeClock()
        for target, value in ((live, self.clock), (grid, self.clock)):
            p = mock.patch.object(target, "time", value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(live, "_now", self.clock.now)
        p.start()
        self.addCleanup(p.stop)
        live.log.setLevel("ERROR")

    def run_live(self, feed, **kw):
        return live.run(GridClient(transport=feed), self.conn, **kw)

    def test_waits_for_a_late_match_and_catches_it_from_the_start(self):
        feed = FakeGrid(self.clock, {"s1": (150, 190, 260, "VCT Pacific")})
        res = self.run_live(feed)
        self.assertFalse(res["handoff"])
        self.assertLessEqual(feed.polls[0][0] - 190 * 60, 31)
        rounds = {r[0] for r in self.conn.execute("SELECT round_no FROM round_economy")}
        self.assertEqual(rounds, set(range(1, 36)))
        self.assertEqual(self.conn.execute("SELECT finished FROM series").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM live_state").fetchone()[0], 0)

    def test_polls_are_evenly_spaced(self):
        feed = FakeGrid(self.clock, {"s1": (0, 0, 60, "VCT Pacific"), "s2": (0, 0, 60, "VCT EMEA")})
        self.run_live(feed)
        for sid in ("s1", "s2"):
            times = [t for t, s in feed.polls if s == sid]
            gaps = [b - a for a, b in zip(times, times[1:])]
            self.assertLess(max(gaps), 15)
            self.assertGreaterEqual(min(gaps[:-1]), 9.5)

    def test_hands_off_when_time_runs_out_during_a_match(self):
        feed = FakeGrid(self.clock, {"s1": (0, 0, 400, "VCT Pacific")})
        res = self.run_live(feed, budget_minutes=120)
        self.assertTrue(res["handoff"])
        self.assertAlmostEqual(self.clock.t / 60, 120, delta=0.5)

    def test_prefers_to_hand_off_between_maps(self):
        feed = FakeGrid(self.clock, {"s1": (0, 0, 400, "VCT Pacific")}, breaks=[(100, 105), (130, 135)])
        res = self.run_live(feed, budget_minutes=180, soft_minutes=120)
        self.assertTrue(res["handoff"])
        self.assertAlmostEqual(self.clock.t / 60, 130, delta=0.5)

    def test_hands_off_while_waiting_for_a_match(self):
        feed = FakeGrid(self.clock, {"s1": (170, 170, 300, "VCT Pacific")})
        self.assertTrue(self.run_live(feed, budget_minutes=60)["handoff"])

    def test_ends_without_handoff_when_nothing_real_is_due(self):
        feed = FakeGrid(self.clock, {
            "test": (-10, -10, 9999, "GRID-TEST"),           # test feed: always "live"
            "soon-test": (30, 30, 9999, "GRID-TEST"),
            "zombie": (-13 * 60, -13 * 60, 9999, "VCT CN"),  # never closed by GRID
            "no-show": (-200, None, None, "VCT CN"),         # never started
            "tomorrow": (1500, 1500, 1600, "VCT Pacific"),
        })
        res = self.run_live(feed)
        self.assertEqual((res["handoff"], res["polls"]), (False, 0))
        self.assertLess(self.clock.t, 60)

    def test_series_never_closed_by_grid_does_not_hand_off_forever(self):
        feed = FakeGrid(self.clock, {"zombie": (0, 0, 99999, "VCT CN")})
        runs = 1
        while self.run_live(feed)["handoff"]:
            runs += 1
            self.assertLess(runs, 5)
        self.assertLess(self.clock.t / 3600, 12.2)

    def test_match_that_ended_during_the_gap_is_stored(self):
        feed = FakeGrid(self.clock, {"s1": (-90, -90, -1, "VCT Pacific")})
        self.run_live(feed)
        self.assertEqual(self.conn.execute("SELECT finished FROM series").fetchone()[0], 1)

    def test_short_errors_and_one_bad_series_are_survived(self):
        feed = FakeGrid(self.clock, {"bad": (0, 0, 60, "VCT CN"), "s1": (0, 0, 60, "VCT Pacific")})
        feed.down = lambda minute, sid: sid == "bad" or 20 < minute < 25
        res = self.run_live(feed, budget_minutes=70)
        self.assertGreater(res["errors"], 0)
        self.assertEqual(res["series"], ["s1"])
        self.assertGreater(res["polls"], 300)

    def test_long_outage_fails_visibly(self):
        feed = FakeGrid(self.clock, {"s1": (0, 0, 300, "VCT Pacific")})
        feed.down = lambda minute, sid: True
        with self.assertRaises(GridError):
            self.run_live(feed)
        self.assertLess(self.clock.t / 60, 20)

    def test_ult_during_the_handoff_is_counted_by_the_next_run(self):
        self.conn.execute("INSERT INTO series (id, tournament) VALUES ('s1', 'VCT Pacific')")
        live.SeriesTracker(self.conn, "s1").observe(snapshot(5, alive=(2, 3), ult=(7, 2)))
        copy = pathlib.Path(self.tmp.name) / "saved" / "copy.db"
        db.checkpoint(self.conn, copy)  # what the old run saves and the next one restores
        conn = db.connect(copy)
        self.addCleanup(conn.close)
        found = live.SeriesTracker(conn, "s1").observe(snapshot(6, ult=(0, 2)))
        self.assertEqual(found["ults"], 5)
        rows = conn.execute("SELECT DISTINCT round_no, round_uncertain FROM ult_uses").fetchall()
        self.assertEqual([tuple(r) for r in rows], [(5, 0)])


class WaitScriptTests(unittest.TestCase):
    def run_script(self, *args, exit_code=None, started=0):
        with tempfile.TemporaryDirectory() as tmp:
            work = pathlib.Path(tmp)
            (work / "live.log").write_text("hello\n")
            (work / "started").write_text(str(started))
            if exit_code is not None:
                (work / "live.exit").write_text(str(exit_code))
            return subprocess.run([str(SCRIPT), *args], env={"WORK_DIR": tmp, "PATH": "/usr/bin:/bin"},
                                  capture_output=True, text=True, timeout=30)

    def test_time_reached_while_running(self):
        res = self.run_script("60")
        self.assertEqual((res.returncode, res.stdout), (0, "hello\n"))

    def test_poller_ended_first(self):
        self.assertEqual(self.run_script("60", exit_code=0).returncode, 1)

    def test_wait_for_the_end(self):
        self.assertEqual(self.run_script(exit_code=0).returncode, 0)


if __name__ == "__main__":
    unittest.main()
