"""Offline tests for the two-week NO2 alert rule and for what a public build may show."""
import asyncio
import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from engine import changes, checks, no2

WINS = no2.windows(dt.date(2026, 12, 20))
NOISE = (0.1, -0.1, 0.05, -0.05)            # keeps the "before" spread small, so 2.0 is a clear alert


def rows(high=(), size=2.0, wins=WINS):
    out = []
    for i, (a, b) in enumerate(wins):
        out.append({"start": str(a), "end": str(b), "n": 12, "v": NOISE[i % 4] + (size if i in high else 0)})
    return out


def judge(high=(), size=2.0):
    with mock.patch.object(no2, "windows", lambda: WINS):
        return no2.judge(rows(high, size))


N = len(WINS)


class RuleTests(unittest.TestCase):
    def test_statuses(self):
        self.assertEqual(judge()["status"], "none")
        self.assertEqual(judge({50})["status"], "single")
        self.assertEqual(judge({50, 52})["status"], "single")
        self.assertEqual(judge({50, 51}, 0.6)["status"], "small")
        v = judge({50, 51})
        self.assertEqual((v["status"], v["onset"]), ("sustained", str(WINS[50][0])))

    def test_unusable_window_does_not_break_a_pair(self):
        r = rows({50, 52})
        r[51]["v"] = None
        with mock.patch.object(no2, "windows", lambda: WINS):
            self.assertEqual(no2.judge(r)["status"], "sustained")

    def test_ongoing_follows_the_newest_windows(self):
        self.assertTrue(judge({N - 2, N - 1})["ongoing"])
        self.assertTrue(judge({N - 3, N - 2})["ongoing"])
        self.assertFalse(judge({N - 6, N - 5})["ongoing"])

    def test_a_new_episode_has_its_own_onset(self):
        old = {45, 46}
        self.assertEqual(judge(old)["onset"], str(WINS[45][0]))
        again = judge(old | {N - 2, N - 1})
        self.assertEqual(again["onset"], str(WINS[N - 2][0]))
        self.assertEqual(again["alerts"], [str(WINS[i][0]) for i in (N - 2, N - 1)])
        # A short dip is the same episode.
        self.assertEqual(judge({45, 46, 50, 51})["onset"], str(WINS[45][0]))

    def test_an_old_sustained_rise_does_not_lend_its_status_to_a_new_small_one(self):
        r = rows({45, 46})
        for i in (N - 2, N - 1):
            r[i]["v"] = 0.6
        with mock.patch.object(no2, "windows", lambda: WINS):
            v = no2.judge(r)
        self.assertEqual((v["status"], v["onset"]), ("small", str(WINS[N - 2][0])))


REF, TWIN, QUIET = "epoch:colossus-2", "epoch:twin", "epoch:quiet"
SITES = {i: {"id": i, "name": i, "source": "epoch", "lat": la, "lon": -90.0} for i, la in
         ((REF, 35.0), (TWIN, 35.001), (QUIET, 40.0))}
SECRET = str(WINS[N - 2][0])


class PublicTests(unittest.TestCase):
    """What a public build shows of an alert nobody has reviewed: that it is waiting, and no more."""

    def setUp(self):
        self.reviews = {}
        pts = {REF: {"lat": 35.0, "lon": -90.0, "at": None, "shared": False},
               TWIN: {"lat": 35.0, "lon": -90.0, "at": None, "shared": True},
               QUIET: {"lat": 40.0, "lon": -90.0, "at": None, "shared": False}}
        self.series = {"35.000,-90.000": rows({N - 2, N - 1}), "40.000,-90.000": rows()}
        for p in (mock.patch.object(no2, "windows", lambda: WINS),
                  mock.patch.object(no2, "points", lambda rough=False: pts),
                  mock.patch.object(no2, "controls", lambda p: []),
                  mock.patch.object(no2, "series", lambda k: json.loads(json.dumps(self.series[k]))),
                  mock.patch.object(no2, "reviews", lambda: self.reviews),
                  mock.patch.object(no2, "_maps", lambda k, v: {"before": [[0]]}),
                  mock.patch.object(no2, "_fossil", lambda: []),
                  mock.patch.object(no2, "_watch", lambda: []),
                  mock.patch.object(no2.dc, "get", SITES.get),
                  mock.patch.object(no2.dc, "PUBLIC", True)):
            p.start()
            self.addCleanup(p.stop)

    def review(self, site, **kw):
        self.reviews[site] = {"site": site, "onset": SECRET, "status": "sustained", "verdict": "campus",
                              "note": "x", "date": "2026-12-28", **kw}

    def test_unreviewed_alert_is_held_everywhere(self):
        self.assertEqual(no2.for_site(REF), {"status": "review", "watch": None})
        self.assertIsNone(no2.for_site(QUIET)["compare"])
        s = {x["id"]: x for x in no2.summary()["sites"]}[REF]
        self.assertEqual(s["status"], "review")
        self.assertFalse(any(s[k] for k in ("onset", "ongoing", "peak", "latest", "season")) or any(s["z"]) or any(s["rise"]))
        self.assertIsNone(checks.no2_leak(no2.for_site(REF)))

    def test_reviewed_watch_entry_waits_with_the_alert(self):
        entry = {"site": REF, "no2": "signal", "reviewed": True, "why": "w", "next": "n", "sources": [], "plants": [
            {"name": "p", "mw": 1, "state": "operating", "mobile": True, "permit": "none", "controls": "unstated"}]}
        with mock.patch.object(no2, "_watch", lambda: [entry]):
            self.assertEqual(no2.for_site(REF), {"status": "review", "watch": None})
            self.assertIsNone({x["id"]: x for x in no2.summary()["sites"]}[REF]["tier"])
            self.review(REF)
            self.review(TWIN)
            self.assertEqual(no2.for_site(REF)["watch"]["tier"], "confirmed")
        self.assertIsNotNone(checks.no2_leak({"status": "review", "watch": {"reviewed": True, "tier": "confirmed"}}))

    def test_review_releases_it_only_when_it_matches(self):
        self.review(REF, onset="2025-07-01")
        self.review(TWIN)
        self.assertEqual(no2.for_site(REF)["status"], "review")
        self.review(REF)
        self.assertEqual(no2.for_site(REF)["status"], "sustained")
        self.assertIsNotNone(no2.for_site(QUIET)["compare"])

    def test_shared_measurement_is_held_with_its_twin(self):
        self.review(TWIN)
        self.assertEqual(no2.for_site(TWIN)["status"], "review")
        self.assertEqual({x["id"]: x["status"] for x in no2.summary()["sites"]}, {REF: "review", TWIN: "review", QUIET: "none"})

    def test_unfinished_campus_shows_no_readings(self):
        self.series["40.000,-90.000"] = rows()[:20]
        v = no2.for_site(QUIET)
        self.assertEqual((v["status"], v["windows"], v["maps"]), ("pending", [], None))

    def test_local_build_shows_everything(self):
        with mock.patch.object(no2.dc, "PUBLIC", False):
            v = no2.for_site(REF)
        self.assertEqual((v["status"], v["review"]), ("sustained", None))
        self.assertIsNotNone(checks.no2_leak(v))


class WatchListTests(unittest.TestCase):
    def run_with(self, text, public):
        read = lambda p, *a, **k: text if text is not None else (_ for _ in ()).throw(FileNotFoundError())   # noqa: E731
        with mock.patch.object(Path, "read_text", read), mock.patch.object(no2.dc, "PUBLIC", public):
            return no2._watch()

    def test_missing_file_and_unreviewed_entries(self):
        self.assertEqual(self.run_with(None, False), [])
        text = json.dumps({"campuses": [{"site": "a"}, {"site": "b", "reviewed": True}]})
        self.assertEqual(len(self.run_with(text, False)), 2)
        self.assertEqual([c["site"] for c in self.run_with(text, True)], ["b"])


class FillTests(unittest.TestCase):
    """One bad or empty scan listing must not end the run."""

    def fill(self, scans):
        async def weather(c, p, a, b):
            return {}

        async def dap(c, url, *e):
            return {"latitude": [1.0, 2.0], "longitude": [1.0, 2.0]}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"EARTHDATA_TOKEN": "test"}), \
                mock.patch.object(no2, "windows", lambda: self.wins), mock.patch.object(no2, "_scans", scans), \
                mock.patch.object(no2, "_weather", weather), mock.patch.object(no2, "_dap", dap), \
                mock.patch.object(no2, "points", lambda rough=False: {"a": {"lat": 35.0, "lon": -90.0}}), \
                mock.patch.object(no2, "controls", lambda p: []), \
                mock.patch.object(no2, "_window", lambda a: {}), \
                mock.patch.object(no2.dc, "_write", lambda f, v: self.wrote.append(f)):
            return asyncio.run(no2._fill(None, 1, 2, Path(d) / "lock"))

    def setUp(self):
        self.wrote = []
        self.wins = no2.windows()[-8:]

    def test_newest_window_empty_and_one_listing_fails(self):
        async def scans(c, a, b):
            if a == self.wins[-1][0]:
                return []
            if a == self.wins[-3][0]:
                raise httpx.ConnectError("down")
            return [(dt.datetime(2026, 1, 1), "https://example.org/x")]
        self.fill(scans)
        names = {no2._file(a) for a, _ in self.wins}
        self.assertEqual(set(self.wrote), names - {no2._file(self.wins[-1][0]), no2._file(self.wins[-3][0])})

    def test_no_scans_at_all_keeps_the_cache(self):
        async def scans(c, a, b):
            return []
        self.assertEqual(self.fill(scans)["added"], 0)
        self.assertEqual(self.wrote, [])


TOTALS = {"campuses": 1, "operational_gw": 1.0, "h100e": 1, "change": {"campuses": 0, "operational_gw": 0.0, "h100e": 0}}


class ChangeLogTests(unittest.TestCase):
    def test_dossier_leaks(self):
        self.assertIsNone(checks.no2_leak({"status": "review", "watch": None}))
        self.assertIsNotNone(checks.no2_leak({"status": "review", "watch": None, "onset": SECRET}))
        self.assertIsNotNone(checks.no2_leak({"status": "none", "watch": {"reviewed": False}}))

    def change(self, old, new):
        got = changes.diff_surroundings("epoch:x", "X", {"no2": old}, {"no2": new})
        return [changes.line(it) for it in got]

    def test_alert_lines(self):
        up, eased = ({"status": "sustained", "onset": "2026-01-15", "ongoing": on} for on in (True, False))
        self.assertEqual(self.change(up, up), [])
        self.assertIn("up since", self.change({"status": "review"}, up)[0])
        self.assertIn("has eased", self.change(up, eased)[0])
        self.assertIn("up again", self.change(eased, up)[0])
        self.assertIn("up since", self.change(eased, {**up, "onset": "2026-11-01"})[0])
        self.assertEqual(self.change(up, {"status": "review"}), [])
        self.assertIn("(source unclear)", self.change({"status": "review"}, {**up, "review": {"verdict": "unclear"}})[0])

    def test_a_same_day_rerun_keeps_the_weekly_kind(self):
        def log(before, now):
            old = mock.Mock(history={"runs": [{"date": "2026-12-07", "since": "2026-12-01", "items": [], "kind": before, "totals": TOTALS}]})
            return changes.history(old, {"date": "2026-12-07", "since": "2026-12-07", "items": [], "kind": now, "totals": TOTALS})["runs"]
        self.assertEqual([r["kind"] for r in log("weekly", "manual")], ["weekly"])
        self.assertEqual([r["kind"] for r in log("manual", "weekly")], ["weekly"])


if __name__ == "__main__":
    unittest.main()
