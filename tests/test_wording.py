"""Offline tests for how changes are worded, and for corrections reaching the change log."""
import unittest

from engine import changes, newsletter, post_draft
from engine.wording import clip, day, plain_name

TOTALS = {"campuses": 1, "operational_gw": 0, "h100e": 0, "change": {}}


class ClipTests(unittest.TestCase):
    def test_ends_at_a_whole_sentence(self):
        first = "The first building is operational, by our estimate."
        self.assertEqual(clip(f"{first} A second one, by Acme Inc. of the U.S. Midwest, is under way " + "x" * 420), first + " […]")
        self.assertEqual(clip(f"{first} A longer note that was cut in the mid…"), first + " […]")
        self.assertEqual(clip(first + " […]"), first + " […]")

    def test_abbreviations_and_decimals_do_not_end_a_sentence(self):
        text = "The permit was issued to Acme Power Holdings Inc. Of the 41 units, 12.5 MW each, some run in the U.S. South " + "y " * 220
        self.assertTrue(clip(text).endswith("…"))

    def test_short_text_is_unchanged_and_long_words_are_not_split(self):
        self.assertEqual(clip("Short.  Text"), "Short. Text")
        out = clip("word " * 100, 50)
        self.assertLessEqual(len(out), 50)
        self.assertTrue(out.endswith("word…"))


class NameTests(unittest.TestCase):
    def test_epa_names(self):
        for raw, want in {
            "ENTERGY LOUISIANA LLC - FRANKLIN FARMS POWER STATION (FFPS)": "Entergy Louisiana LLC - Franklin Farms Power Station (FFPS)",
            "CITY OF MANASSAS WTP": "City of Manassas WTP",
            "AMAZON DATA SERVICES, INC. IAD-61": "Amazon Data Services, Inc. IAD-61",
            "ALLEN FOSSIL PLANT TVA": "Allen Fossil Plant TVA",
            "THE TRAVELERS INDEMNITY CO": "The Travelers Indemnity Co",
            "SAT2 SAT3 SAT4": "SAT2 SAT3 SAT4",
            "Core Scientific, Inc.": "Core Scientific, Inc.",
            "NOVEC": "NOVEC",
            "CASEY'S STORE NO 74": "Casey's Store No 74",
            "MICROSOFT": "Microsoft",
        }.items():
            self.assertEqual(plain_name(raw), want)

    def test_days(self):
        self.assertEqual(day("2026-12-09"), "9 December 2026")
        self.assertEqual(day("2026-12"), "2026-12")


class SentenceTests(unittest.TestCase):
    def test_no_internal_wording(self):
        e = {"date": "2026-12-22", "text": "Building 2 in the West Zone is operational. A notice said the fil…", "basis": "inferred"}
        past = post_draft.notable({"kind": "timeline_past", "id": "epoch:a", "name": "A", "after": e})[1]
        self.assertEqual(past, "A: the date Epoch AI projected, 22 December 2026, has passed. Its entry for that date: "
                               "“Building 2 in the West Zone is operational. […]” (inferred `**`)")
        permit = post_draft.notable({"kind": "air_permit", "id": "epoch:a", "name": "A",
                                     "after": {"name": "HEAVISIDE LLC", "flag": "data center", "km": 2.7}})[1]
        self.assertEqual(permit, "A: the EPA now lists an air permit for Heaviside LLC, a data center 2.7 km away")


class FakeExport:
    date = "2026-12-29"

    def __init__(self, *timeline, override=None):
        self.timeline, self.override, self.history = list(timeline), override, {}

    def dossier(self, _):
        return {"timeline": self.timeline, "status_override": self.override}


def ours(text, date="2026-12-09", **kw):
    return {"date": date, "status": text, "basis": "cited", "origin": "compute-frontier", "links": ["https://example.org/new"], **kw}


class RewordedTests(unittest.TestCase):
    def fixed(self, logged, *current, origin="compute-frontier", **kw):
        it = {"kind": "timeline_new", "id": "epoch:a", "name": "A", "before": None, "source": "https://example.org/old",
              "after": {"date": "2026-12-09", "text": logged, "basis": "cited", "mark": "", "origin": origin, **kw}}
        old = FakeExport()
        old.history = {"runs": [{"date": "2026-12-28", "since": "2026-12-21", "items": [it], "totals": TOTALS}]}
        run = {"date": "2026-12-29", "since": "2026-12-28", "items": [], "totals": TOTALS}
        return changes.history(old, run, FakeExport(*current))

    def test_a_correction_reaches_the_log_the_feed_and_the_email(self):
        hist = self.fixed("Emissions rose after operations began in Jan…", ours("Emissions rose after late 2025.", research_id="r1"))
        it = hist["runs"][0]["items"][0]
        self.assertEqual((it["after"]["text"], it["reworded"], it["source"]),
                         ("Emissions rose after late 2025.", "2026-12-29", "https://example.org/new"))
        self.assertIn("(updated 2026-12-29)", changes.line(it))
        self.assertNotIn("operations began", changes.rss(hist).decode())
        self.assertIn("after late 2025", newsletter.compose({"runs": hist["runs"][:1]})[1])

    def test_a_different_cut_is_not_a_correction(self):
        it = self.fixed("One whole sentence that is long enough. And then som…",
                        ours("One whole sentence that is long enough. And then some more.", links=["https://example.org/old"]))["runs"][0]["items"][0]
        self.assertNotIn("reworded", it)
        self.assertEqual(it["source"], "https://example.org/old")

    def test_left_alone_when_unclear_whose_or_which(self):
        for args, kw in (((ours("New text."),), {"origin": None}),                       # Epoch's
                         ((ours("One."), ours("Two.")), {}),                             # two on that date
                         ((), {}),                                                       # gone
                         ((ours("New text.", research_id="other"),), {"research_id": "r1"})):
            self.assertEqual(self.fixed("Old text.", *args, **kw)["runs"][0]["items"][0]["after"]["text"], "Old text.")

    def test_added_caveat_date_and_source_are_corrections(self):
        kw = {"research_id": "r1"}
        for now in (ours("Building 1 runs. The operator denies this.", **kw),
                    ours("Building 1 runs.", date="2026-10-09", **kw),
                    ours("Building 1 runs.", **kw)):                                    # only its link differs
            it = self.fixed("Building 1 runs.", now, **kw)["runs"][0]["items"][0]
            self.assertEqual((it["reworded"], it["after"]["date"], it["after"]["text"], it["source"]),
                             ("2026-12-29", now["date"], now["status"], "https://example.org/new"))

    def status(self, logged, *timeline, override):
        it = {"kind": "status", "id": "epoch:a", "name": "A", "before": "unknown", "after": "operational",
              "source": "https://example.org/new", "entry": {"date": "2026-12-09", "text": logged, "origin": "compute-frontier"}}
        return changes._reworded([{"items": [it]}], FakeExport(*timeline, override=override))[0]["items"][0]

    def test_status_claims_follow_the_status_not_the_timeline(self):
        it = self.status("Handed over in May.", ours("Unrelated."), override=ours("Handed over in June."))
        self.assertEqual((it["entry"]["text"], it["reworded"]), ("Handed over in June.", "2026-12-29"))
        self.assertEqual(self.status("Handed over in May.", ours("Unrelated."), override=None)["entry"]["text"], "Handed over in May.")

    def test_a_second_run_the_same_day_changes_nothing_more(self):
        new = FakeExport(ours("Right.", research_id="r1"))
        old = FakeExport()
        old.history = self.fixed("Wrong.", ours("Right.", research_id="r1"))
        run = {"date": "2026-12-29", "since": "2026-12-28", "items": [], "totals": TOTALS}
        self.assertEqual(changes.history(old, run, new)["runs"][0], old.history["runs"][0])


if __name__ == "__main__":
    unittest.main()
