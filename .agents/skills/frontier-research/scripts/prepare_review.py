"""Emit unreviewed news metadata; keep deferred items available for later review."""
import argparse
import json
from pathlib import Path
from datetime import date

def pending(store, ledger, today):
    index = json.loads((store/"index.json").read_text())
    decisions = json.loads(ledger.read_text()) if ledger.exists() else {}
    reviewed = decisions.get("decisions", {})
    for day in sorted(index["days"]):
        rows = json.loads((store/"days"/(day+".json")).read_text())
        for row in rows:
            decision = reviewed.get(row["id"], {})
            if decision.get("outcome") in ("accepted","duplicate","irrelevant","rejected"):
                continue
            if decision.get("outcome") == "deferred" and decision.get("revisit_on","") > today:
                continue
            yield row

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--store",type=Path,required=True)
    p.add_argument("--ledger",type=Path,default=Path("engine/data/news_review.json"))
    p.add_argument("--today",default=date.today().isoformat())
    a = p.parse_args()
    for row in pending(a.store,a.ledger,a.today):
        print(json.dumps(row,ensure_ascii=False))

if __name__ == "__main__":
    main()
