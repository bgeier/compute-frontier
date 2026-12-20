"""Spike (docs/SPIKE-emissions.md): Markdown tables from emissions_spike.py outputs.

    python3 scripts/emissions_spike_report.py <out>/tempo-l3.json [<out>/tropomi.json ...]

Prints, per run: the cost per window, the baseline (mean and SD of the enhancement over the
pre-operation windows) and one row per window with scenes, wind, enhancement and z.
"""
from __future__ import annotations

import json
import statistics as st
import sys


def e15(v):
    return "" if v is None else f"{v / 1e15:.2f}"


def report(path: str) -> None:
    d = json.load(open(path))
    w = d["windows"]
    cost = d["cost"]
    no2 = cost.get("no2", {})
    scenes = sum(x.get("scenes", 0) for x in w)
    fetched = sum(x["windy"] for x in w)
    print(f"### {d['instrument']} at {d['lat']}, {d['lon']} (wind: {d.get('wind', 'era5')})\n")
    print(f"- Windows: {len(w)}; granules listed: {sum(x['granules'] for x in w)}; "
          f"windy (fetched): {fetched}; valid scenes kept: {scenes}")
    for k, v in cost.items():
        print(f"- {k}: {v['requests']} requests, {v['bytes'] / 1e6:.1f} MB, {v['request_seconds'] / 3600:.2f} request-hours")
    if no2:
        print(f"- Per fetched granule: {no2['requests'] / max(fetched, 1):.1f} requests, "
              f"{no2['bytes'] / max(fetched, 1) / 1e3:.0f} kB, {no2['request_seconds'] / max(fetched, 1):.1f} request-s")
        print(f"- Per window: {no2['requests'] / len(w):.0f} requests, {no2['bytes'] / len(w) / 1e6:.1f} MB")
    print(f"- Wall time: {d['wall_seconds'] / 3600:.2f} h at concurrency {d.get('concurrency')}\n")
    a, b = d.get("baseline", ["", ""])
    for key in ("enh", "enh_bg"):
        base = [x[key] for x in w if a <= x["start"] < b and x.get(key) is not None]
        if len(base) >= 2:
            print(f"- Baseline {key} ({a} to {b}, {len(base)} windows): mean {e15(st.mean(base))}, "
                  f"SD {e15(st.stdev(base))} ×10¹⁵ molec/cm²")
    print("\n| Window | Scenes | Wind m/s | Down | Up | Down − up | z | Bg-subtracted | z |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for x in w:
        print(f"| {x['start']} | {x.get('scenes', 0)} | {x.get('mean_wind') or ''} | {e15(x.get('down'))} | "
              f"{e15(x.get('up'))} | {e15(x.get('enh'))} | {x.get('z_enh', '')} | {e15(x.get('enh_bg'))} | "
              f"{x.get('z_enh_bg', '')} |")
    print()


if __name__ == "__main__":
    for p in sys.argv[1:]:
        report(p)
