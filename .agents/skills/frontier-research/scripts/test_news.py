import json
import tempfile
import unittest
from pathlib import Path

from collect_news import canonical, collect, parse
from prepare_review import pending

FEED={"id":"fixture","url":"https://example.org/feed"}
RSS=b"""<rss version="2.0"><channel>
<item><title>Campus construction paused</title><link>https://example.org/story?utm_source=rss</link>
<pubDate>Sun, 6 Dec 2026 12:00:00 GMT</pubDate><description>Do not archive this body</description></item>
<item><title>Duplicate</title><link>https://example.org/story#fragment</link></item>
</channel></rss>"""
ATOM=b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<title>Another campus</title><link href="https://example.org/other"/>
<updated>2026-12-07T00:00:00Z</updated></entry></feed>"""

class NewsTests(unittest.TestCase):
    def test_metadata_and_canonical(self):
        rows=list(parse(RSS,FEED,"2026-12-06T12:00:00+00:00"))
        self.assertEqual(rows[0]["id"],rows[1]["id"])
        self.assertNotIn("description",rows[0])
        self.assertEqual(canonical("https://EXAMPLE.org/a?b=1&utm_medium=rss#x"),"https://example.org/a?b=1")
        self.assertIsNone(canonical("javascript:alert(1)"))
        self.assertEqual(len(list(parse(ATOM,FEED,"2026-12-07"))),1)
        for encoding in ("utf-8", "utf-16"):
            with self.subTest(encoding=encoding), self.assertRaisesRegex(ValueError, "DTD"):
                list(parse('<!DOCTYPE rss><rss/>'.encode(encoding), FEED, "2026-12-07"))
        self.assertEqual(canonical("https://example.org/story?oc=1&a=one&a=two"),
                         "https://example.org/story?oc=1&a=one&a=two")

    def test_archive_and_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            ledger=root/"ledger.json"
            self.assertTrue(collect(root,[FEED],lambda _:RSS,"2026-12-06T12:00:00+00:00"))
            self.assertTrue(collect(root,[FEED],lambda _:RSS,"2026-12-07T12:00:00+00:00"))
            rows=list(pending(root,ledger,"2026-12-07"))
            self.assertEqual(len(rows),1)
            sid=rows[0]["id"]
            ledger.write_text(json.dumps({"decisions":{sid:{"outcome":"deferred","revisit_on":"2026-12-08"}}}))
            self.assertEqual(list(pending(root,ledger,"2026-12-07")),[])
            self.assertEqual(len(list(pending(root,ledger,"2026-12-08"))),1)
            ledger.write_text(json.dumps({"decisions":{sid:{"outcome":"accepted"}}}))
            self.assertEqual(list(pending(root,ledger,"2026-12-08")),[])
            self.assertFalse(collect(root,[FEED],lambda _:b"not XML","2026-12-08T12:00:00+00:00"))
            index=json.loads((root/"index.json").read_text())
            self.assertEqual(index["days"],{"2026-12-06":1})
            self.assertFalse(index["feeds"]["fixture"]["ok"])

if __name__ == "__main__":
    unittest.main()
