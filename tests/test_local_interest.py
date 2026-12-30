"""Offline tests for the reporter kit's ranking: what counts as a status change, and cancelled campuses."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import local_interest as li  # noqa: E402


P, U, O, S, X = "planned", "under construction", "operational", "stalled", "unknown"


class StatusChangeTests(unittest.TestCase):
    def test_only_real_changes_are_news(self):
        for path, news in [
            ([P, U], [(P, U)]),
            ([U, O], [(U, O)]),
            ([P, S, U], [(P, S), (S, U)]),
            ([O, U], []),                       # a wrong label corrected
            ([U, O, U], []),                    # the wrong change goes too
            ([P, O, U], [(P, U)]),              # it did start, it just hadn't opened
            ([P, U, O, U], [(P, U)]),
            ([U, O, U, O], [(U, O)]),           # it opened later
            ([X, O], []),                       # a first label
            ([U, X], []),
            ([U, X, U], []),
            ([U, X, O], [(U, O)]),              # opened after a note that didn't say
            ([X, S], [(X, S)]),
        ]:
            items = [{"before": a, "after": b, "run": str(i)} for i, (a, b) in enumerate(zip(path, path[1:]))]
            with self.subTest(path=path):
                self.assertEqual([(c["before"], c["after"]) for c in li.real_changes(items)], news)

    def test_changes_are_joined_across_runs(self):
        def run(date, before, after):
            return {"date": date, "since": "2026-12-01", "items": [
                {"kind": "status", "id": "epoch:a", "before": before, "after": after}]}
        got = li.status_changes({"runs": [run("2026-12-15", U, X), run("2026-12-30", X, O)]})
        self.assertEqual(got, {"epoch:a": [{"before": U, "after": O, "run": "2026-12-30"}]})
        self.assertEqual(li.status_changes({"runs": [run("2026-12-30", O, U)]}), {})


class CancelledTests(unittest.TestCase):
    def test_cancelled_campus_is_named_but_not_ranked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sites" / "epoch").mkdir(parents=True)
            for slug, status in (("alpha", "under construction"), ("beta", "cancelled")):
                (root / "sites" / "epoch" / f"{slug}.json").write_text(json.dumps(
                    {"id": f"epoch:{slug}", "source": "epoch", "name": slug.title(), "status": status,
                     "country": "United States",
                     "timeline": [{"date": "2028-01-01", "power_mw": 300, "projected": True}]}))
            (root / "campuses.json").write_text(json.dumps(
                {"features": [{"properties": {"id": f"epoch:{s}"}} for s in ("alpha", "beta")]}))
            text = li.markdown(li.rank(root), 25, li.SITE_URL, root)
        self.assertIn("| 1 | Alpha |", text)
        self.assertIn("**Cancelled, so not ranked:** Beta.", text)
        self.assertNotIn("| Beta |", text)


if __name__ == "__main__":
    unittest.main()
