"""How each data center gets its power, from hand research in engine/data/power_source.json.

Each researched site lists parts, one per way it is powered, and each part cites its own sources:

  grid          power from the local utility over the grid
  utility_gas   new gas plants a utility is building for this campus, approved by its regulator
  onsite_gas    the campus's own gas generation, on site or a dedicated plant behind the meter
                (turbines, engines or gas fuel cells, temporary or mobile turbines included)
  onsite_other  other dedicated generation: nuclear, solar, batteries

A site that isn't listed is unknown. The nearby-plant and utility sections of a dossier
(engine/power.py, engine/utility.py) are context by location; this file is what sources say.

    python -m engine.power_source     # check the file's format

The QA gate runs the same check, plus site ids and source URLs, in
.agents/skills/frontier-research/scripts/validate_updates.py.
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

log = logging.getLogger("atlas.power_source")
PATH = Path(__file__).parent / "data" / "power_source.json"
KINDS = ("onsite_gas", "utility_gas", "onsite_other", "grid")    # the order the map and dossier show them
STAGES = ("operating", "approved", "proposed")
EVIDENCE = ("confirmed", "reported")


def _load() -> dict:
    # Read each time: it's a small file edited by hand, and edits should show without a restart.
    try:
        return json.loads(PATH.read_text())["sites"]
    except (OSError, ValueError, KeyError) as e:
        log.warning("power_source.json unreadable: %s", e)
        return {}


def problems(sites: dict | None = None) -> list[str]:
    """Format problems in the file: unknown kinds, stages or evidence, or a part with no https source."""
    out = []
    for sid, rec in (_load() if sites is None else sites).items():
        if ":" not in sid:
            out.append(f"{sid}: id should look like 'epoch:<slug>' or 'planned:<slug>'")
        parts = rec.get("parts") if isinstance(rec, dict) else None
        if not isinstance(parts, list) or not parts:
            out.append(f"{sid}: no parts")
            continue
        for i, p in enumerate(parts):
            where = f"{sid} part {i + 1}"
            if p.get("kind") not in KINDS:
                out.append(f"{where}: kind {p.get('kind')!r} not one of {', '.join(KINDS)}")
            if p.get("stage") not in STAGES:
                out.append(f"{where}: stage {p.get('stage')!r} not one of {', '.join(STAGES)}")
            if p.get("evidence") not in EVIDENCE:
                out.append(f"{where}: evidence {p.get('evidence')!r} not one of {', '.join(EVIDENCE)}")
            if not isinstance(p.get("note"), str) or not p["note"].strip():
                out.append(f"{where}: no note")
            srcs = p.get("sources")
            if not isinstance(srcs, list) or not srcs or not all(
                    isinstance(s, dict) and isinstance(s.get("title"), str)
                    and str(s.get("url", "")).startswith("https://") for s in srcs):
                out.append(f"{where}: needs sources, each with a title and an https url")
    return out


def for_site(site_id: str) -> dict | None:
    """The researched record for one site, parts in KINDS order, or None when unknown."""
    rec = _load().get(site_id)
    if not isinstance(rec, dict) or not isinstance(rec.get("parts"), list):
        return None
    parts = sorted((p for p in rec["parts"] if p.get("kind") in KINDS), key=lambda p: KINDS.index(p["kind"]))
    if not parts:
        return None
    return {"kinds": list(dict.fromkeys(p["kind"] for p in parts)), "parts": parts, "as_of": rec.get("as_of")}


def kinds_by_site() -> dict[str, str]:
    """Site id -> its kinds joined by commas, for the map's filter (a map property can't be a list)."""
    out = {}
    for sid in _load():
        rec = for_site(sid)
        if rec:
            out[sid] = ",".join(rec["kinds"])
    return out


def main() -> int:
    bad = problems()
    for b in bad:
        print(b)
    print(f"{len(_load())} sites, {len(bad)} problems")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
