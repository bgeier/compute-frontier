import json
import tempfile
import unittest
from pathlib import Path

from validate_updates import validate_no2

GOOD = {"site": "epoch:colossus-2", "onset": "2026-01-15", "status": "sustained", "verdict": "campus",
        "note": "NO2 downwind rose.", "date": "2027-01-03",
        "sources": [{"title": "Paper", "url": "https://example.org/paper"}]}


class No2ReviewTests(unittest.TestCase):
    def check(self, *reviews):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "no2_reviews.json"
            p.write_text(json.dumps({"reviews": list(reviews)}))
            return validate_no2(p)

    def test_accepts_valid_reviews(self):
        self.assertEqual(self.check(), 0)
        self.assertEqual(self.check(GOOD, {**GOOD, "site": "epoch:x", "verdict": "unclear", "sources": []}), 2)

    def test_rejects_mistakes(self):
        for bad in ({"status": "single"}, {"verdict": "guilty"}, {"onset": "2026-01-16"}, {"onset": "Jan 2026"},
                    {"date": "2026-01-01"}, {"note": " "}, {"sources": []}):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.check({**GOOD, **bad})
        with self.assertRaises(ValueError):
            self.check(GOOD, GOOD)


if __name__ == "__main__":
    unittest.main()
