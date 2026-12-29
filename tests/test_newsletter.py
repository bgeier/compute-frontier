"""Offline tests for the Monday email: what goes in it, and that it can only ever be a draft."""
import io
import json
import unittest

from engine import newsletter as nl


def run(date, since, *items, **kw):
    return {"date": date, "since": since, "items": list(items),
            "totals": {"campuses": 113, "operational_gw": 12.88, "change": {"operational_gw": 0.1}}, **kw}


def status(name, **kw):
    return {"kind": "status", "id": "epoch:" + name.lower(), "name": name, "before": "building", "after": "operational", **kw}


class ComposeTests(unittest.TestCase):
    def test_covers_every_run_since_the_last_weekly_one(self):
        runs = [run("2026-12-07", "2026-12-01", status("Old")), run("2026-12-08", "2026-12-07", status("Midweek")),
                run("2026-12-15", "2026-12-08", status("Late"))]                    # that Monday's run finished on Tuesday
        body = nl.compose({"runs": runs})[1]
        self.assertIn("Midweek", body)
        self.assertIn("Late", body)
        self.assertNotIn("Old", body)
        body = nl.compose({"runs": runs + [run("2026-12-21", "2026-12-15", status("New"))]})[1]
        self.assertIn("New", body)
        self.assertNotIn("Late", body)

    def test_uses_the_sites_power_totals(self):
        changes = {"runs": [run("2026-12-07", "2026-12-01", status("A"))]}
        power = {"companies": ["a", "b"], "mw": {"operational": 16800, "building": 30500, "planned": 6200}}
        self.assertIn("**16.8 GW** operational, **30.5 GW** building and **6.2 GW** planned", nl.compose(changes, power=power)[1])
        self.assertNotIn("GW", nl.compose(changes)[1])

    def test_quiet_week_and_first_publish_make_no_email(self):
        self.assertIsNone(nl.compose({"runs": []}))
        self.assertIsNone(nl.compose({"runs": [run("2026-12-07", "2026-12-01")]}))
        self.assertIsNone(nl.compose({"runs": [run("2026-12-07", None, status("A"), baseline=True)]}))

    def test_public_text_cannot_format_link_or_template(self):
        bad = "X](http://evil.example) <img src=x> {{ subscriber.email }} {% if %} **b** https://evil.example"
        it = {**status("X"), "id": "epoch:x) [a](http://evil.example", "name": bad, "source": "javascript:alert(1)"}
        body = nl.compose({"runs": [run("2026-12-07", "2026-12-01", it)]})[1]
        line = next(x for x in body.splitlines() if x.startswith("- "))
        for s in ("X](", "<img", "{{", "{%", "https://evil", "http://evil", "javascript"):
            self.assertNotIn(s, line)

    def test_no2_alert_wording(self):
        it = {"kind": "no2_alert", "id": "epoch:a", "name": "A", "before": None, "after": {"onset": "2026-01-15", "ongoing": True}}
        self.assertIn("is up since 2026-01-15", nl.compose({"runs": [run("2026-12-07", "2026-12-01", it)]})[1])


class FakeApi:
    def __init__(self, existing=(), status="draft"):
        self.calls, self.existing, self.status = [], existing, status

    def __call__(self, req, timeout):
        self.calls.append(req)
        out = {"status": self.status} if req.get_method() == "POST" else {"results": [{"subject": s} for s in self.existing]}
        return io.BytesIO(json.dumps(out).encode())


class DraftTests(unittest.TestCase):
    def test_only_ever_creates_a_draft(self):
        api = FakeApi()
        self.assertIn("Draft saved", nl.create("S", "B", "k", "2026-12-07", api))
        self.assertEqual(json.loads(api.calls[-1].data), {"subject": "S", "body": "B", "status": "draft"})
        with self.assertRaises(RuntimeError):
            nl.create("S", "B", "k", "2026-12-07", FakeApi(status="about_to_send"))

    def test_one_draft_a_week(self):
        api = FakeApi(existing=["S"])
        self.assertIn("already", nl.create("S", "B", "k", "2026-12-07", api))
        self.assertEqual([c.get_method() for c in api.calls], ["GET"])
        keys = {nl.request("S", "B", "k", d).get_header("X-idempotency-key") for d in ("2026-12-07", "2026-12-09")}
        self.assertEqual(len(keys), 1)
        self.assertNotIn(nl.request("S", "B", "k", "2026-12-14").get_header("X-idempotency-key"), keys)


if __name__ == "__main__":
    unittest.main()
