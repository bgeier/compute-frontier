"""Offline tests for the reporter kit's ranking: what counts as a status change, and cancelled campuses."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import local_interest as li  # noqa: E402


class StatusChangeTests(unittest.TestCase):
    def test_only_real_changes_are_news(self):
        for before, after, news in [
            ("planned", "under construction", True),
            ("under construction", "operational", True),
            ("planned", "stalled", True),
            ("stalled", "under construction", True),
            ("operational", "under construction", False),
            ("under construction", "planned", False),
            ("unknown", "operational", False),
            ("under construction", "unknown", False),
        ]:
            with self.subTest(before=before, after=after):
                self.assertEqual(li.is_news(before, after), news)

    def test_label_corrections_are_left_out(self):
        def item(sid, before, after):
            return {"kind": "status", "id": sid, "before": before, "after": after}
        changes = {"runs": [{"date": "2026-12-30", "since": "2026-12-28", "items": [
            item("epoch:a", "operational", "under construction"), item("epoch:b", "planned", "stalled")]}]}
        self.assertEqual(list(li.status_changes(changes)), ["epoch:b"])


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
