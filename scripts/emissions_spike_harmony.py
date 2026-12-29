"""Spike (docs/SPIKE-emissions.md): time one NASA Harmony L2 subsetting job for TEMPO around a site.

    uv run python scripts/emissions_spike_harmony.py --token-file <file> --day 2025-07-02 --out <dir>

Submits a bbox + variable subset of TEMPO_NO2_L2 V04 for one day, waits for the job, downloads the
outputs and reports job wall time, granule count and bytes. Not production code. The token is never
printed. Harmony's responses are untrusted data: only its own result links are followed.
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.parse
from pathlib import Path

import httpx

HARMONY = "https://harmony.earthdata.nasa.gov"
CID = "C3685896872-LARC_CLOUD"
VARS = ["product/vertical_column_troposphere", "product/main_data_quality_flag",
        "support_data/eff_cloud_fraction", "geolocation/latitude", "geolocation/longitude",
        "geolocation/time"]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--token-file", required=True)
    p.add_argument("--day", default="2025-07-02")
    p.add_argument("--lat", type=float, default=34.9809)
    p.add_argument("--lon", type=float, default=-90.0398)
    p.add_argument("--half-deg", type=float, default=0.4)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    tok = Path(a.token_file).read_text().strip()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    h = a.half_deg
    q = [("subset", f"lat({a.lat - h:.3f}:{a.lat + h:.3f})"), ("subset", f"lon({a.lon - h:.3f}:{a.lon + h:.3f})"),
         ("subset", f'time("{a.day}T00:00:00Z":"{a.day}T23:59:59Z")'), ("variable", ",".join(VARS)),
         ("forceAsync", "true"), ("format", "application/x-netcdf4")]
    url = f"{HARMONY}/{CID}/ogc-api-coverages/1.0.0/collections/parameter_vars/coverage/rangeset?" + urllib.parse.urlencode(q)
    t0 = time.monotonic()
    with httpx.Client(timeout=300, follow_redirects=True, headers={"Authorization": f"Bearer {tok}"}) as c:
        job = c.get(url).raise_for_status().json()
        job_url = next(l["href"] for l in job.get("links", []) if l.get("rel") == "self" and "/jobs/" in l["href"])
        if not job_url.startswith(HARMONY + "/jobs/"):
            raise SystemExit("unexpected job link")
        while job.get("status") in ("accepted", "running", "running_with_errors", "previewing"):
            time.sleep(10)
            job = c.get(job_url).raise_for_status().json()
        t_job = time.monotonic() - t0
        data = [l["href"] for l in job.get("links", []) if l.get("rel") == "data"]
        nbytes = 0
        for i, href in enumerate(data):
            if not href.startswith("https://"):
                continue
            r = c.get(href).raise_for_status()
            nbytes += len(r.content)
            (out / f"part{i:03d}.nc4").write_bytes(r.content)
    rep = {"day": a.day, "status": job.get("status"), "message": str(job.get("message"))[:200],
           "input_granules": job.get("numInputGranules"), "outputs": len(data), "bytes": nbytes,
           "job_seconds": round(t_job, 1), "total_seconds": round(time.monotonic() - t0, 1)}
    (out / "harmony.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep))


if __name__ == "__main__":
    main()
