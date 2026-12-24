import datetime as dt
import json
import pathlib
import tempfile
import unittest

from tracker import analyze, db, sample
from tracker.collect import comp_of, region_of, store_summary
from tracker.grid import GridClient, GridError
from tracker.live import SeriesTracker, place_ult, points_reset, still_buying

T0 = dt.datetime(2027, 1, 11, 8, 0, tzinfo=dt.timezone.utc)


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

    def add_map(self, a_won, gid="g1", series="s1", seq=1, name="Ascent"):
        """A finished map that A won 13-7. a_won fixes the result of some rounds: {round: True or False}."""
        spare = [True] * (13 - sum(a_won.values())) + [False] * (7 - sum(not w for w in a_won.values()))
        self.conn.execute("INSERT INTO maps (game_id, series_id, seq, map, finished) VALUES (?,?,?,?,1)",
                          (gid, series, seq, name))
        self.conn.execute("INSERT INTO map_teams VALUES (?, 'A', 'A', 1, 13, NULL), (?, 'B', 'B', 0, 7, NULL)", (gid, gid))
        for n in range(1, 21):
            won = a_won[n] if n in a_won else spare.pop()
            sides = ("attacker", "defender") if n <= 12 else ("defender", "attacker")
            self.conn.execute("INSERT INTO rounds VALUES (?, ?, 'A', ?, ?, 'x')", (gid, n, sides[0], int(won)))
            self.conn.execute("INSERT INTO rounds VALUES (?, ?, 'B', ?, ?, 'x')", (gid, n, sides[1], int(not won)))

    def maps_used(self):
        return set(analyze._map_context(self.conn))

    def test_maps_with_a_broken_record_are_left_out(self):
        for gid in ("ok", "lost-round", "extra-rounds", "no-winner", "wrong-winner", "sides"):
            self.add_map({}, gid=gid, name=gid)
        run = self.conn.execute
        run("DELETE FROM rounds WHERE game_id = 'lost-round' AND round_no = 20")
        run("UPDATE map_teams SET score = 16 WHERE game_id = 'extra-rounds' AND team_id = 'A'")
        run("UPDATE map_teams SET won = 0 WHERE game_id = 'no-winner'")
        run("UPDATE map_teams SET won = 1 - won WHERE game_id = 'wrong-winner'")
        run("UPDATE rounds SET side = CASE side WHEN 'attacker' THEN 'defender' ELSE 'attacker' END"
            " WHERE game_id = 'sides' AND round_no = 12")
        self.assertEqual(self.maps_used(), {"ok"})

    def test_overtime_scores(self):
        self.add_map({})
        for a, b, fine in ((14, 12, True), (13, 12, False), (15, 12, False), (13, 11, True), (12, 9, False)):
            rows = [{"team_id": t, "won": t == "A", "score": n} for t, n in (("A", a), ("B", b))]
            rounds = [{"team_id": t, "round_no": n, "won": (n <= a) == (t == "A"),
                       "side": "attacker" if (n <= 12) == (t == "A") else "defender"}
                      for n in range(1, a + b + 1) for t in "AB"]
            self.assertEqual(analyze._complete(rows, rounds), fine, (a, b))

    def test_map_listed_twice_counts_once(self):
        self.conn.execute("INSERT INTO series (id, tournament) VALUES ('s2', 'VCT EMEA')")
        self.add_map({3: False}, gid="first", seq=2)
        self.add_map({3: False}, gid="copy", seq=3)
        self.add_map({3: False}, gid="other-series", series="s2")
        self.assertEqual(self.maps_used(), {"first", "other-series"})

    def test_comp_ignores_a_sixth_person_without_an_agent(self):
        five = ["Omen", "Jett", "Sova", "Sage", "Raze"]
        self.assertEqual(comp_of(five + [None]), "Jett,Omen,Raze,Sage,Sova")
        self.assertIsNone(comp_of(five[:4] + [None]))
        self.assertIsNone(comp_of(five[:4] + ["Omen"]))
        self.assertIsNone(comp_of(five + ["Neon"]))

    def test_live_capture_ignores_a_sixth_person_without_an_agent(self):
        state = snapshot(5)
        state["games"][0]["teams"][0]["players"].append({"id": "coach", "name": "coach", "alive": True})
        self.assertEqual(SeriesTracker(self.conn, "s1").observe(state)["economy"], 2)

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
        self.assertEqual(place_ult(8, 7, True), (7, False, "round_change_buy_phase"))
        self.assertEqual(place_ult(8, 7, False), (8, True, "round_change_in_play"))
        self.assertEqual(place_ult(9, 7, True), (9, True, "rounds_skipped"))
        self.assertEqual(place_ult(None, 7, True), (7, True, "no_live_round"))
        self.assertEqual(place_ult(8, None, True), (8, True, "no_previous_round"))

    def test_still_buying(self):
        self.assertTrue(still_buying(True, 10, 95))
        self.assertFalse(still_buying(False, 10, 95))   # someone died: the round is being played
        self.assertFalse(still_buying(True, 55, 84))    # a minute later the round may be 16 seconds in
        self.assertTrue(still_buying(True, 55, 12))     # 88 seconds in is impossible: this is the buy clock
        self.assertFalse(still_buying(True, 120, 12))
        self.assertFalse(still_buying(True, 55, 0))
        self.assertFalse(still_buying(True, 55, None))

    def test_points_reset(self):
        self.assertTrue(points_reset(13, 12, [0, 1]))
        self.assertTrue(points_reset(13, None, [0, 1]))
        self.assertTrue(points_reset(14, 11, [0, 1]))
        self.assertTrue(points_reset(None, 12, [0, 0]))  # everyone at zero, whatever the round says
        self.assertFalse(points_reset(None, 12, [0, 1]))
        self.assertFalse(points_reset(13, 13, [0, 1]))
        self.assertFalse(points_reset(12, 11, [0, 1]))
        self.assertFalse(points_reset(14, None, [0, 1]))

    def ult_rows(self):
        return [tuple(r) for r in self.conn.execute("SELECT round_no, round_uncertain, points_before FROM ult_uses")]

    def test_half_time_reset_is_not_an_ult(self):
        tr = SeriesTracker(self.conn, "s1")
        tr.observe(snapshot(12, alive=(3, 0), ult=(8, 4)))
        tr.observe(snapshot(13, ult=(0, 0)))
        self.assertEqual(self.ult_rows(), [])
        tr.observe(snapshot(13, ult=(6, 1)))
        tr.observe(snapshot(13, alive=(5, 4), ult=(0, 1)))  # real ults later in the half still count
        self.assertEqual(self.ult_rows(), [(13, 0, 6)] * 5)

    def test_overtime_sets_points_three_short_of_full(self):
        tr = SeriesTracker(self.conn, "s1")
        tr.observe(snapshot(24, alive=(2, 0), ult=(8, 7)))
        tr.observe(snapshot(25, ult=(5, 5)))  # lowered by the game, not used
        self.assertEqual(self.ult_rows(), [])
        tr.observe(snapshot(25, ult=(8, 5)))
        tr.observe(snapshot(25, alive=(5, 3), ult=(0, 5)))
        self.assertEqual(self.ult_rows(), [(25, 0, 8)] * 5)

    def test_ult_is_not_placed_when_the_gap_between_polls_was_long(self):
        for gap, expected in ((10, (5, 0, 7)), (55, (6, 1, 7))):
            self.conn.execute("DELETE FROM ult_uses")
            self.conn.execute("DELETE FROM live_state")
            tr = SeriesTracker(self.conn, "s1")
            tr.observe(snapshot(5, alive=(2, 3), ult=(7, 2)), T0)
            tr.observe(snapshot(6, ult=(0, 2)), T0 + dt.timedelta(seconds=gap))  # clock at 70
            self.assertEqual(self.ult_rows(), [expected] * 5, gap)

    def test_ult_across_round_change_goes_to_previous_round(self):
        tr = SeriesTracker(self.conn, "s1")
        tr.observe(snapshot(5, alive=(2, 3), ult=(7, 2)))
        tr.observe(snapshot(6, ult=(0, 2)))  # new round, all ten alive: cast at the end of round 5
        u = self.conn.execute("SELECT * FROM ult_uses").fetchone()
        self.assertEqual((u["round_no"], u["round_uncertain"], u["prev_round"], u["round_reason"]),
                         (5, 0, 5, "round_change_buy_phase"))
        tr.observe(snapshot(6, ult=(7, 2)))
        tr.observe(snapshot(7, alive=(4, 5), ult=(0, 2)))  # someone already died: stays uncertain
        u = self.conn.execute("SELECT * FROM ult_uses WHERE prev_round = 6").fetchone()
        self.assertEqual((u["round_no"], u["round_uncertain"], u["round_reason"]),
                         (7, 1, "round_change_in_play"))

    def test_legacy_uncertain_ults_reassigned_and_test_series_dropped(self):
        self.conn.execute("INSERT INTO series (id, tournament) VALUES ('t1', 'GRID-TEST')")
        self.add_map({3: True, 4: False})
        self.add_map({3: True, 4: False}, gid="gt", series="t1", name="Icebox")
        # Old-style rows: uncertain, stored under the new round, no prev_round/round_reason.
        for gid, rnd, player, clock, alive in (
                ("g1", 4, "A1", 12, (5, 5)),   # buy phase: cast in round 3
                ("g1", 4, "A2", 12, (5, 4)),   # someone died: unplaced
                ("g1", 4, "A3", 84, (5, 5)),   # 16 seconds into round 4: either round, unplaced
                ("g1", 13, "A4", 15, (5, 5)),  # half-time reset: not an ult
                ("gt", 4, "A1", 12, (5, 5))):  # test feed
            self.conn.execute(
                "INSERT INTO ult_uses (game_id, round_no, round_uncertain, team_id, player_id, agent,"
                " points_before, clock_seconds, team_alive, enemy_alive) VALUES (?, ?, 1, 'A', ?, 'Neon', 7, ?, ?, ?)",
                (gid, rnd, player, clock, *alive))
        out = pathlib.Path(self.tmp.name) / "data.json"
        analyze.build(self.conn, out)
        data = json.loads(out.read_text())
        self.assertEqual({r["event"] for r in data["ults"]}, {"VCT Americas"})
        self.assertEqual(data["counts"]["ults"], 3)
        self.assertEqual(data["counts"]["ults_unplaced"], 2)
        neon = [(r["mirror"], r["rounds"], r["won"]) for r in data["ult_rounds"]]
        self.assertEqual(neon, [(False, 1, 1)])  # credited to round 3, which A won
        decided = sum(r.get("decided", 0) for r in data["ults"])
        self.assertEqual(decided, 1)  # the unplaced rows don't borrow round 4's result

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
                "segments": [{"type": "round", "sequenceNumber": n, "teams": [
                    {"id": "A", "side": "attacker" if n <= 12 else "defender", "won": n <= 13},
                    {"id": "B", "side": "defender" if n <= 12 else "attacker", "won": n > 13}]} for n in range(1, 21)]}
        store_summary(self.conn, "s1", {"games": [game]})
        SeriesTracker(self.conn, "s1").observe(snapshot(2, loadout=(21000, 3000)))
        out = pathlib.Path(self.tmp.name) / "data.json"
        analyze.build(self.conn, out)
        data = json.loads(out.read_text())
        comp = data["comps"][0]
        self.assertEqual(comp["map"], "Ascent")
        self.assertEqual(comp["comp"], ["Jett", "Kayo", "Killjoy", "Omen", "Sova"])
        self.assertEqual((comp["atk_rounds"], comp["atk_won"]), (20, 19))
        buys = {(b["team"], b["buy"], b["opp_buy"]): b["won"] for b in data["buys"]}
        self.assertEqual(buys, {("A", "Full buy", "Eco"): 1, ("B", "Eco", "Full buy"): 0})

    def test_ult_rounds_drop_mirrors(self):
        self.add_map({3: True, 4: False, 5: True})
        ults = [(3, "A", "Neon"), (4, "A", "Neon"), (4, "B", "Neon"), (5, "B", "Sova"), (5, "A", "Neon")]
        for rnd, team, agent in ults:
            self.conn.execute(
                "INSERT INTO ult_uses (game_id, round_no, round_uncertain, team_id, player_id, agent, points_before)"
                " VALUES ('g1', ?, 0, ?, ?, ?, 7)", (rnd, team, team + agent, agent))
        rows = analyze.ult_rounds(self.conn, analyze._map_context(self.conn))
        neon = {r["mirror"]: (r["rounds"], r["won"]) for r in rows if r["agent"] == "Neon"}
        self.assertEqual(neon, {False: (2, 2), True: (2, 1)})  # rounds 3 and 5 count; round 4 is a mirror

    def test_ult_rounds_mirror_first_ult(self):
        self.add_map({3: True, 4: True, 5: True})
        # round 3: A ults first and wins; round 4: B first and loses; round 5: same poll, no first
        for rnd, a_at, b_at in ((3, "08:00:10", "08:00:20"), (4, "08:02:20", "08:02:10"), (5, "08:04:10", "08:04:10")):
            for team, at in (("A", a_at), ("B", b_at)):
                self.conn.execute(
                    "INSERT INTO ult_uses (game_id, round_no, round_uncertain, team_id, player_id, agent, points_before,"
                    " captured_at) VALUES ('g1', ?, 0, ?, ?, 'Neon', 7, ?)", (rnd, team, team, f"2027-01-11T{at}Z"))
        row, = analyze.ult_rounds(self.conn, analyze._map_context(self.conn))
        self.assertEqual((row["mirror"], row["rounds"], row["won"], row["first_rounds"], row["first_won"]),
                         (True, 6, 3, 2, 1))

    def test_ult_rounds_possible_mirror_is_neither(self):
        self.add_map({3: True})
        for team, rnd, prev, reason in (("A", 3, 3, None), ("B", 4, 3, "round_change_in_play")):
            self.conn.execute(
                "INSERT INTO ult_uses (game_id, round_no, round_uncertain, prev_round, round_reason, team_id, player_id,"
                " agent, points_before) VALUES ('g1', ?, ?, ?, ?, ?, ?, 'Neon', 7)",
                (rnd, int(reason is not None), prev, reason, team, team))
        row, = analyze.ult_rounds(self.conn, analyze._map_context(self.conn))
        self.assertEqual((row["mirror"], row["rounds"], row["won"]), (None, 1, 1))

    def test_ult_details_use_the_round_of_the_ult(self):
        tr = SeriesTracker(self.conn, "s1")
        tr.observe(snapshot(5, loadout=(21000, 4000), ult=(7, 7)))
        tr.observe(snapshot(5, alive=(2, 3), loadout=(8000, 3000), ult=(0, 7)))  # full buy, mostly dead by now
        tr.observe(snapshot(6, loadout=(2000, 9000), ult=(1, 0)))  # B's ults were at the end of round 5
        rows = {(r["buy"], r["advantage"], r["clock"]): r["uses"]
                for r in analyze.ults(self.conn, analyze._map_context(self.conn))}
        self.assertEqual(rows, {("Full buy", "-1", "60-80s"): 5, ("Eco", "Unknown", "Unknown"): 5})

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
