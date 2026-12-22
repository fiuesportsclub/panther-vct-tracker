import json
import pathlib
import tempfile
import unittest

from tracker import analyze, db, sample
from tracker.collect import region_of, store_summary
from tracker.grid import GridClient, GridError
from tracker.live import SeriesTracker, place_ult


def snapshot(rnd, alive=(5, 5), loadout=(20000, 4000), ult=(3, 0), finished=False):
    return {"games": [{
        "id": "g1", "sequenceNumber": 1, "started": True, "finished": False, "map": {"name": "ascent"},
        "clock": {"currentSeconds": 70, "ticksBackwards": True, "type": "gameClock"},
        "teams": [{
            "id": t, "name": t, "side": "attacker" if t == "A" else "defender",
            "loadoutValue": loadout[i], "money": 1000,
            "players": [{"id": f"{t}{k}", "name": f"{t}{k}", "character": {"name": "Sova"},
                         "alive": k < alive[i], "ultimatePoints": ult[i]} for k in range(5)],
        } for i, t in enumerate("AB")],
        "segments": [{"type": "round", "sequenceNumber": rnd, "started": True, "finished": finished,
                      "teams": [{"id": "A"}, {"id": "B"}]}],
    }]}


class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = db.connect(pathlib.Path(self.tmp.name) / "t.db")
        self.conn.execute("INSERT INTO series (id, tournament, region) VALUES ('s1', 'VCT Americas', 'Americas')")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_buy_thresholds(self):
        self.assertEqual(analyze.buy_type(0), "Eco")
        self.assertEqual(analyze.buy_type(4999), "Eco")
        self.assertEqual(analyze.buy_type(5000), "Semi-eco")
        self.assertEqual(analyze.buy_type(10000), "Semi-buy")
        self.assertEqual(analyze.buy_type(19999), "Semi-buy")
        self.assertEqual(analyze.buy_type(20000), "Full buy")
        self.assertIsNone(analyze.buy_type(None))

    def test_region(self):
        self.assertEqual(region_of("VCT 2027: EMEA Kickoff"), "EMEA")
        self.assertEqual(region_of("VALORANT Masters Toronto"), "International")
        self.assertEqual(region_of("Champions Tour Pacific Stage 1"), "Pacific")
        for event, region in [
            ("Challengers France - Stage 1 2026 (Playoffs: Playoffs)", "EMEA"),
            ("Challengers Spain - Split 3 2026", "EMEA"),
            ("Challengers MENA - Pulse 2026 (Swiss: Group A)", "EMEA"),
            ("Challengers Türkiye - Kickoff 2026", "EMEA"),
            ("Türkiye - Türkiye Qualifier Playoffs", "EMEA"),
            ("Challengers DACH - Split 1 2026 (Regular Season: Regular Season)", "EMEA"),
            ("Challengers North//East - Split 1 2026", "EMEA"),
            ("Challengers BR - Split 1 2026", "Americas"),
            ("Challengers NA - Split 1 2026 (Swiss: Swiss)", "Americas"),
            ("Challengers JPN - Stage 1 2026", "Pacific"),
            ("Challengers KR - Split 2 2026", "Pacific"),
            ("Challengers SEA - Split 1 2026 (Regular Season: Regular Season)", "Pacific"),
            ("All SEA - South East Asia Qualifier Playoffs", "Pacific"),
            ("Challengers South Asia - Split 1 2026", "Pacific"),
            ("VCT CN - Stage 1 2026", "China"),
        ]:
            self.assertEqual(region_of(event), region, event)

    def test_place_ult(self):
        self.assertEqual(place_ult(7, 7, False), (7, False, None))
        self.assertEqual(place_ult(8, 7, True), (7, False, "round_change_all_alive"))
        self.assertEqual(place_ult(8, 7, False), (8, True, "round_change_after_death"))
        self.assertEqual(place_ult(9, 7, True), (9, True, "rounds_skipped"))
        self.assertEqual(place_ult(None, 7, True), (7, True, "no_live_round"))
        self.assertEqual(place_ult(8, None, True), (8, True, "no_previous_round"))

    def test_ult_across_round_change_goes_to_previous_round(self):
        tr = SeriesTracker(self.conn, "s1")
        tr.observe(snapshot(5, alive=(2, 3), ult=(7, 2)))
        tr.observe(snapshot(6, ult=(0, 2)))  # new round, all ten alive: cast at the end of round 5
        u = self.conn.execute("SELECT * FROM ult_uses").fetchone()
        self.assertEqual((u["round_no"], u["round_uncertain"], u["prev_round"], u["round_reason"]),
                         (5, 0, 5, "round_change_all_alive"))
        tr.observe(snapshot(6, ult=(7, 2)))
        tr.observe(snapshot(7, alive=(4, 5), ult=(0, 2)))  # someone already died: stays uncertain
        u = self.conn.execute("SELECT * FROM ult_uses WHERE prev_round = 6").fetchone()
        self.assertEqual((u["round_no"], u["round_uncertain"], u["round_reason"]),
                         (7, 1, "round_change_after_death"))

    def test_legacy_uncertain_ults_reassigned_and_test_series_dropped(self):
        self.conn.execute("INSERT INTO series (id, tournament) VALUES ('t1', 'GRID-TEST')")
        self.conn.execute("INSERT INTO maps (game_id, series_id, map, finished) VALUES ('g1','s1','Ascent',1)")
        self.conn.execute("INSERT INTO maps (game_id, series_id, map, finished) VALUES ('gt','t1','Icebox',1)")
        for gid in ("g1", "gt"):
            for rnd, a_won in ((3, 1), (4, 0)):
                self.conn.execute("INSERT INTO rounds VALUES (?, ?, 'A', 'attacker', ?, NULL)", (gid, rnd, a_won))
                self.conn.execute("INSERT INTO rounds VALUES (?, ?, 'B', 'defender', ?, NULL)", (gid, rnd, 1 - a_won))
        # Old-style rows: uncertain, stored under the new round (4), no prev_round/round_reason.
        for gid, player, alive in (("g1", "A1", (5, 5)), ("g1", "A2", (5, 4)), ("gt", "A1", (5, 5))):
            self.conn.execute(
                "INSERT INTO ult_uses (game_id, round_no, round_uncertain, team_id, player_id, agent,"
                " points_before, team_alive, enemy_alive) VALUES (?, 4, 1, 'A', ?, 'Neon', 7, ?, ?)",
                (gid, player, *alive))
        out = pathlib.Path(self.tmp.name) / "data.json"
        analyze.build(self.conn, out)
        data = json.loads(out.read_text())
        self.assertEqual({r["event"] for r in data["ults"]}, {"VCT Americas"})
        self.assertEqual(data["counts"]["ults"], 2)
        self.assertEqual(data["counts"]["ults_unplaced"], 1)
        neon = [(r["mirror"], r["rounds"], r["won"]) for r in data["ult_rounds"]]
        self.assertEqual(neon, [(False, 1, 1)])  # credited to round 3, which A won
        decided = sum(r.get("decided", 0) for r in data["ults"])
        self.assertEqual(decided, 1)  # the unplaced row no longer borrows round 4's result

    def test_economy_keeps_highest_loadout_before_first_death(self):
        tr = SeriesTracker(self.conn, "s1")
        tr.observe(snapshot(2, loadout=(8000, 2000)))
        tr.observe(snapshot(2, loadout=(21000, 3500)))
        tr.observe(snapshot(2, alive=(4, 5), loadout=(30000, 9000)))  # after a death: ignored
        rows = {r["team_id"]: (r["loadout_value"], r["samples"]) for r in
                self.conn.execute("SELECT * FROM round_economy WHERE round_no = 2")}
        self.assertEqual(rows, {"A": (21000, 2), "B": (3500, 2)})

    def test_ult_detected_when_points_drop(self):
        tr = SeriesTracker(self.conn, "s1")
        tr.observe(snapshot(5, ult=(7, 2)))
        tr.observe(snapshot(5, alive=(5, 3), ult=(0, 3)))
        uses = self.conn.execute("SELECT * FROM ult_uses").fetchall()
        self.assertEqual(len(uses), 5)  # all five A players dropped from 7 to 0
        u = uses[0]
        self.assertEqual((u["round_no"], u["team_alive"], u["enemy_alive"], u["points_before"]), (5, 5, 3, 7))
        self.assertEqual(u["round_uncertain"], 0)
        tr.observe(snapshot(5, alive=(5, 3), ult=(0, 3)))  # no change: no new rows
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM ult_uses").fetchone()[0], 5)

    def test_store_summary_and_analyze(self):
        game = {"id": "g1", "sequenceNumber": 1, "finished": True, "map": {"name": "ASCENT"},
                "titleVersion": {"name": "11.10"},
                "teams": [{"id": t, "name": t, "won": t == "A", "score": 13 if t == "A" else 7,
                           "players": [{"id": f"{t}{k}", "character": {"name": a}} for k, a in
                                       enumerate(["jett", "sova", "omen", "killjoy", "kayo"])]}
                          for t in "AB"],
                "segments": [{"type": "round", "sequenceNumber": 2, "teams": [
                    {"id": "A", "side": "attacker", "won": True, "winType": "opponentEliminated"},
                    {"id": "B", "side": "defender", "won": False}]}]}
        store_summary(self.conn, "s1", {"games": [game]})
        SeriesTracker(self.conn, "s1").observe(snapshot(2, loadout=(21000, 3000)))
        out = pathlib.Path(self.tmp.name) / "data.json"
        analyze.build(self.conn, out)
        data = json.loads(out.read_text())
        comp = data["comps"][0]
        self.assertEqual(comp["map"], "Ascent")
        self.assertEqual(comp["comp"], ["Jett", "Kayo", "Killjoy", "Omen", "Sova"])
        self.assertEqual((comp["atk_rounds"], comp["atk_won"]), (1, 1))
        buys = {(b["team"], b["buy"], b["opp_buy"]): b["won"] for b in data["buys"]}
        self.assertEqual(buys, {("A", "Full buy", "Eco"): 1, ("B", "Eco", "Full buy"): 0})

    def test_ult_rounds_drop_mirrors(self):
        self.conn.execute("INSERT INTO maps (game_id, series_id, map, finished) VALUES ('g1','s1','Ascent',1)")
        for rnd, a_won in ((3, 1), (4, 0), (5, 1)):
            self.conn.execute("INSERT INTO rounds VALUES ('g1', ?, 'A', 'attacker', ?, NULL)", (rnd, a_won))
            self.conn.execute("INSERT INTO rounds VALUES ('g1', ?, 'B', 'defender', ?, NULL)", (rnd, 1 - a_won))
        ults = [(3, "A", "Neon"), (4, "A", "Neon"), (4, "B", "Neon"), (5, "B", "Sova"), (5, "A", "Neon")]
        for rnd, team, agent in ults:
            self.conn.execute(
                "INSERT INTO ult_uses (game_id, round_no, round_uncertain, team_id, player_id, agent, points_before)"
                " VALUES ('g1', ?, 0, ?, ?, ?, 7)", (rnd, team, team + agent, agent))
        rows = analyze.ult_rounds(self.conn, analyze._map_context(self.conn))
        neon = {r["mirror"]: (r["rounds"], r["won"]) for r in rows if r["agent"] == "Neon"}
        self.assertEqual(neon, {False: (2, 2), True: (2, 1)})  # rounds 3 and 5 count; round 4 is a mirror

    def test_ult_rounds_mirror_first_ult(self):
        self.conn.execute("INSERT INTO maps (game_id, series_id, map, finished) VALUES ('g1','s1','Ascent',1)")
        # round 3: A ults first and wins; round 4: B first and loses; round 5: same poll, no first
        for rnd, a_at, b_at in ((3, "08:00:10", "08:00:20"), (4, "08:02:20", "08:02:10"), (5, "08:04:10", "08:04:10")):
            for team, at in (("A", a_at), ("B", b_at)):
                self.conn.execute("INSERT INTO rounds VALUES ('g1', ?, ?, 'attacker', ?, NULL)", (rnd, team, team == "A"))
                self.conn.execute(
                    "INSERT INTO ult_uses (game_id, round_no, round_uncertain, team_id, player_id, agent, points_before,"
                    " captured_at) VALUES ('g1', ?, 0, ?, ?, 'Neon', 7, ?)", (rnd, team, team, f"2027-01-11T{at}Z"))
        row, = analyze.ult_rounds(self.conn, analyze._map_context(self.conn))
        self.assertEqual((row["mirror"], row["rounds"], row["won"], row["first_rounds"], row["first_won"]),
                         (True, 6, 3, 2, 1))

    def test_sample_pipeline(self):
        sample.fill(self.conn, seed=1, n_series=3)
        out = pathlib.Path(self.tmp.name) / "data.json"
        counts = analyze.build(self.conn, out)
        self.assertEqual(counts["series"] >= 3, True)
        self.assertGreater(counts["rounds_with_economy"], 0)
        self.assertGreater(counts["ults"], 0)

    def test_client_retries_rate_limit_then_raises_on_other_errors(self):
        calls = []

        def transport(url, query, variables):
            calls.append(url)
            if len(calls) == 1:
                return {"errors": [{"message": "rate limited (HTTP 429)"}]}
            return {"data": {"ok": True}}

        import tracker.grid as grid
        real_sleep = grid.time.sleep
        grid.time.sleep = lambda s: None
        try:
            c = GridClient(transport=transport)
            self.assertEqual(c.central("q"), {"ok": True})
            bad = GridClient(transport=lambda *a: {"errors": [{"message": "Cannot query field"}]})
            with self.assertRaises(GridError):
                bad.series_state("q", "1")
        finally:
            grid.time.sleep = real_sleep


if __name__ == "__main__":
    unittest.main()
