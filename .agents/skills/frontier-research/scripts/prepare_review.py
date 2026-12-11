"""Emit unreviewed news metadata; keep deferred items available for later review."""
import argparse
import json
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

def pending(store, ledger, today):
    index = json.loads((store/"index.json").read_text())
    decisions = json.loads(ledger.read_text()) if ledger.exists() else {}
    if index.get("schema") != 1 or (decisions and decisions.get("schema", 1) != 1):
        raise ValueError("unsupported news archive or decisions schema")
    reviewed = decisions.get("decisions", {})
    for day in sorted(index["days"]):
        if datetime.strptime(day, "%Y-%m-%d").date().isoformat() != day:
            raise ValueError(f"invalid archive date: {day}")
        rows = json.loads((store / "days" / f"{day}.json").read_text(encoding="utf-8"))
        if len(rows) != index["days"][day]:
            raise ValueError(f"archive count disagrees with index for {day}")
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
    p.add_argument("--today",default=datetime.now(ZoneInfo("America/New_York")).date().isoformat())
    a = p.parse_args()
    if datetime.strptime(a.today, "%Y-%m-%d").date().isoformat() != a.today:
        p.error("--today must be YYYY-MM-DD")
    for row in pending(a.store, a.ledger, a.today):
        print(json.dumps(row,ensure_ascii=False))

if __name__ == "__main__":
    main()
