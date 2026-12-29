"""Offline test that the loader applies the zero-buildings rule before the hand-researched events."""
import unittest
from unittest import mock

from engine import campus_research, datacenters as dc

ROW = {"date": "2026-01-01", "status": "No buildings operational yet.", "buildings": 0, "power_mw": 0}
SITE = {"source": "epoch", "status": "operational", "power_mw": 0, "timeline": [ROW]}
CANCEL = {"id": "end", "date": "2026-02-01", "as_of": "2026-02-02", "summary": "Cancelled.", "status": "cancelled",
          "upstream_status": "under construction", "sources": [{"title": "Notice", "url": "https://example.org/n"}]}


class LoadTests(unittest.TestCase):
    def test_zero_building_campuses(self):
        epoch = {"sites": [{**SITE, "id": "epoch:a", "name": "A"}, {**SITE, "id": "epoch:b", "name": "B"}]}
        sites, dedup = {}, {}
        with mock.patch.object(dc, "_read", lambda name, default=None: epoch if name == "epoch.json" else default), \
             mock.patch.object(dc, "_planned", lambda: []), \
             mock.patch.object(dc, "DIR", dc.DIR / "none-for-tests"), \
             mock.patch.object(dc, "_sites", sites), mock.patch.object(dc, "_dedup", dedup), \
             mock.patch.object(campus_research, "load", lambda: {"epoch:b": [CANCEL]}):
            dc._load()
        self.assertEqual(sites["epoch:a"]["status"], "under construction")
        self.assertEqual(sites["epoch:b"]["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
