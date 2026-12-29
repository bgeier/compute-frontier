import json
import tempfile
import unittest
from pathlib import Path

from engine.campus_research import apply, not_built
from engine.changes import Export, build_run, history, markdown, rss, site_path
from engine.post_draft import draft

ID = "epoch:test-campus"
DAY = "2026-12-14"
URL = "https://example.org/operator"
SOURCE = [{"title": "Operator notice", "url": URL}]
ROW = {"date": "2026-11-01", "status": "Construction began.", "power_mw": 0}
CAMPUS = {"id": ID, "name": "Test Campus", "source": "epoch", "status": "under construction",
          "power_mw": 0, "timeline": [ROW]}
PAUSE = {"id": "pause", "date": "2026-12-09", "as_of": "2026-12-11", "summary": "Construction paused pending financing.",
         "status": "stalled", "upstream_status": "under construction", "sources": SOURCE}


def classify(text):
    return "operational" if "operational" in text else "under construction"


def write_export(root, site, day):
    def put(rel, value):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    put("status.json", {"exported_at": day})
    put(site_path(ID), site)
    put("campuses.json", {"features": [{"properties": site, "geometry": {"coordinates": [0, 0]}}]})
    return Export(root)


class ResearchTests(unittest.TestCase):
    def test_status_attribution_and_same_day_retry(self):
        updated = apply(CAMPUS, [PAUSE], DAY, classify)
        self.assertEqual(updated["status"], "stalled")
        self.assertEqual(updated["upstream_status"], CAMPUS["status"])
        self.assertEqual(updated["timeline"], CAMPUS["timeline"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = write_export(root / "old", CAMPUS, "2026-12-07")
            new = write_export(root / "new", updated, DAY)
            run = build_run(old, new)
            status, = run["items"]
            self.assertEqual((status["kind"], status["source"]), ("status", URL))
            self.assertEqual(run["totals"]["change"]["campuses"], 0)
            self.assertIn("Compute Frontier research", markdown(run))
            new.history = history(old, run)
            rerun = history(new, build_run(new, new))
            self.assertEqual(rerun["runs"][-1], run)
            self.assertIn(URL, draft(rerun))
            self.assertIn(b"stalled", rss(rerun))

    def test_zero_counts_are_not_operational(self):
        zero = {**ROW, "status": "No buildings operational yet.", "buildings": 0}
        site = {**CAMPUS, "status": "operational", "timeline": [zero, {**zero, "date": "2027-06-01", "power_mw": 90}]}
        self.assertEqual(not_built(site, DAY)["status"], "under construction")
        for known in ({"buildings": 1}, {"power_mw": 20}, {"buildings": None}):
            running = {**site, "timeline": [{**zero, **known}]}
            self.assertEqual(not_built(running, DAY), running)

    def test_newer_upstream_status_takes_precedence(self):
        epoch = {**CAMPUS, "timeline": [ROW, {**ROW, "date": "2026-12-13", "status": "Work resumed"}]}
        self.assertEqual(apply(epoch, [PAUSE], DAY, classify), epoch)

    def test_timeline_revision_labels_and_preserves_upstream(self):
        estimate = {"date": "2026-12-13", "status": "Building 1 is operational. Estimated from imagery.",
                    "basis": "inferred", "power_mw": 80, "projected": False}
        site = {**CAMPUS, "status": "operational", "timeline": [ROW, estimate]}
        revision = {"id": "schedule", "date": "2026-12-09", "as_of": "2026-12-11",
                    "summary": "The operator targets Q1 2027 for delivery.", "sources": SOURCE,
                    "supersedes": [{"date": "2026-12-13", "status_prefix": "Building 1 is operational"}]}
        overlay = apply(site, [revision], DAY, classify)
        self.assertEqual(overlay["status"], "under construction")
        self.assertEqual(overlay["upstream_status"], "operational")
        self.assertEqual(overlay["timeline"][-1], {**estimate, "superseded_by": "schedule"})
        self.assertNotIn("superseded_by", estimate)
        self.assertEqual(overlay["timeline"][1]["links"], SOURCE)
        projected = {**CAMPUS, "timeline": [ROW, {**estimate, "projected": True}]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = write_export(root / "old", projected, "2026-12-07")
            new = write_export(root / "new", overlay, DAY)
            item, = build_run(old, new)["items"]
            self.assertEqual((item["kind"], item["source"]), ("timeline_new", URL))
        updated = {**site, "timeline": [ROW, {**estimate, "status": "Operator confirms delivery."}]}
        self.assertNotIn("superseded_by", apply(updated, [revision], DAY, classify)["timeline"][-1])
