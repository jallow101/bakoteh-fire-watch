"""Download satellite fire detections (NASA FIRMS) around Bakoteh.

Needs a free FIRMS MAP_KEY: https://firms.modaps.eosdis.nasa.gov/api/map_key/
Set it as the environment variable FIRMS_MAP_KEY.

    python -m pipeline.fetch_fires --history      # full archive since HISTORY_START
    python -m pipeline.fetch_fires                # last 10 days, near-real-time

Output: data/fires.csv (deduplicated, with distance to the site and an
`at_site` flag).
"""
from __future__ import annotations

import argparse
import io
import math
import os
import time
from datetime import date, timedelta

import pandas as pd
import requests

from .config import (DATA, FIRMS_ARCHIVE_SOURCES, FIRMS_BBOX, FIRMS_NRT_SOURCES,
                     HISTORY_START, SITE, SITE_MATCH_RADIUS_M)

API = "https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{src}/{bbox}/{days}/{day}"
OUT = DATA / "fires.csv"
CHUNK_DAYS = 10  # FIRMS area API returns at most 10 days per call


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _get(key: str, src: str, start: date, days: int) -> pd.DataFrame:
    bbox = ",".join(str(v) for v in FIRMS_BBOX)
    url = API.format(key=key, src=src, bbox=bbox, days=days, day=start.isoformat())
    for attempt in range(4):
        r = requests.get(url, timeout=60)
        if r.status_code == 429:           # rate limit: 5000 calls / 10 min
            time.sleep(30 * (attempt + 1))
            continue
        r.raise_for_status()
        text = r.text.strip()
        if not text or text.lower().startswith(("invalid", "error")):
            raise RuntimeError(f"FIRMS said: {text[:200]}")
        df = pd.read_csv(io.StringIO(text))
        if df.empty:
            return df
        df["source"] = src
        return df
    raise RuntimeError(f"FIRMS rate-limited repeatedly for {src} {start}")


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """MODIS and VIIRS use slightly different column names; unify them."""
    df = df.rename(columns={"bright_ti4": "brightness", "bright_ti5": "bright_t31"})
    df["confidence"] = df["confidence"].astype(str).str.lower().map(
        lambda c: {"l": "low", "n": "nominal", "h": "high"}.get(
            c, "high" if c.isdigit() and int(c) >= 80 else "nominal" if c.isdigit() and int(c) >= 30
            else "low" if c.isdigit() else c))
    df["acq_time"] = df["acq_time"].astype(int).map(lambda t: f"{t:04d}")
    df["dist_m"] = [haversine_m(SITE["lat"], SITE["lon"], a, b)
                    for a, b in zip(df["latitude"], df["longitude"])]
    df["at_site"] = df["dist_m"] <= SITE_MATCH_RADIUS_M
    keep = ["latitude", "longitude", "acq_date", "acq_time", "satellite", "source",
            "brightness", "frp", "confidence", "daynight", "dist_m", "at_site"]
    return df[[c for c in keep if c in df.columns]]


def fetch(key: str, sources: list[str], start: date, end: date) -> pd.DataFrame:
    frames = []
    for src in sources:
        d = start
        while d <= end:
            n = min(CHUNK_DAYS, (end - d).days + 1)
            try:
                part = _get(key, src, d, n)
            except requests.HTTPError as e:
                print(f"  {src} {d}: {e}")
                part = pd.DataFrame()
            if not part.empty:
                frames.append(part)
            d += timedelta(days=n)
        print(f"  {src}: done")
    if not frames:
        return pd.DataFrame()
    return normalise(pd.concat(frames, ignore_index=True))


def merge_save(new: pd.DataFrame) -> pd.DataFrame:
    old = pd.read_csv(OUT, dtype={"acq_time": str}) if OUT.exists() else pd.DataFrame()
    allf = pd.concat([old, new], ignore_index=True)
    if "source" in allf:                       # never mix synthetic rows into real data
        allf = allf[allf["source"].astype(str) != "SAMPLE"]
    if allf.empty:
        return allf
    # An NRT detection is later replaced by the archive one: keep one per
    # satellite pass and location.
    allf["_k"] = (allf["satellite"].astype(str) + allf["acq_date"].astype(str) + allf["acq_time"].astype(str)
                  + allf["latitude"].round(3).astype(str) + allf["longitude"].round(3).astype(str))
    allf["_sp"] = allf["source"].astype(str).str.endswith("_SP")
    allf = (allf.sort_values("_sp", ascending=False).drop_duplicates("_k")
                .drop(columns=["_k", "_sp"]).sort_values(["acq_date", "acq_time"]))
    allf.to_csv(OUT, index=False)
    return allf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", action="store_true", help="pull the full archive")
    args = ap.parse_args()
    key = os.environ.get("FIRMS_MAP_KEY")
    if not key:
        raise SystemExit("Set FIRMS_MAP_KEY (free from firms.modaps.eosdis.nasa.gov/api/map_key/)")
    today = date.today()
    if args.history:
        new = fetch(key, FIRMS_ARCHIVE_SOURCES, date.fromisoformat(HISTORY_START), today)
        new = pd.concat([new, fetch(key, FIRMS_NRT_SOURCES, today - timedelta(days=90), today)])
    else:
        new = fetch(key, FIRMS_NRT_SOURCES, today - timedelta(days=9), today)
    allf = merge_save(new)
    print(f"{len(allf)} detections saved, {int(allf['at_site'].sum()) if len(allf) else 0} at the dumpsite")


if __name__ == "__main__":
    main()
