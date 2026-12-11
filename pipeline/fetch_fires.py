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
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import requests

from .config import (DATA, FIRMS_ARCHIVE_SOURCES, FIRMS_BBOX, FIRMS_NRT_SOURCES,
                     HISTORY_START, SITE, SITE_MATCH_M)
from .fence import edge_distance_m

API = "https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{src}/{bbox}/{days}/{day}"
AVAILABILITY = "https://firms.modaps.eosdis.nasa.gov/api/data_availability/csv/{key}/ALL"
STATUS = "https://firms.modaps.eosdis.nasa.gov/mapserver/mapkey_status/?MAP_KEY={key}"
OUT = DATA / "fires.csv"
CHUNK_DAYS = 5   # FIRMS area API accepts a day range of 1..5 per call
WORKERS = 3      # parallel calls


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _over_quota(key: str) -> bool:
    """FIRMS answers "Invalid MAP_KEY" both for a bad key and for a good key that
    used up its 5000 transactions / 10 min (a 5-day query costs ~10). Ask which."""
    try:
        s = requests.get(STATUS.format(key=key), timeout=60).json()
        return int(s["current_transactions"]) >= 0.98 * int(s["transaction_limit"])
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return False


def _request(url: str, key: str) -> str:
    """GET with retries. The key is part of the URL, so it is masked in errors."""
    problem, attempt, waits = "", -1, 0
    while attempt < 5:
        attempt += 1
        try:
            r = requests.get(url, timeout=60)
        except requests.RequestException as e:      # dropped connection, timeout
            problem = f"{type(e).__name__}: {e}"
            time.sleep(5 * (attempt + 1))
            continue
        text = r.text.strip()
        if (r.status_code == 429 or "transaction limit" in text[:300].lower()
                or ("invalid map_key" in text[:300].lower() and _over_quota(key))):
            problem, waits = "rate limited", waits + 1
            if waits > 40:
                break
            time.sleep(30)                          # the quota frees up within 10 minutes
            attempt -= 1                            # waiting is not a failed attempt
            continue
        if r.status_code >= 500:
            problem = f"HTTP {r.status_code}"
            time.sleep(5 * (attempt + 1))
            continue
        if "invalid map_key" in text[:300].lower() and attempt < 2:
            problem = "Invalid MAP_KEY"
            time.sleep(15)                          # quota may have rolled over in between
            continue
        if not r.ok or not text or text.lower().startswith(("invalid", "error")):
            problem = f"HTTP {r.status_code}: {text[:200]}"
            break                                   # bad request or key: retrying won't help
        return text
    raise RuntimeError("FIRMS: " + problem.replace(key, "<MAP_KEY>"))


def _get(key: str, src: str, start: date, days: int) -> pd.DataFrame:
    bbox = ",".join(str(v) for v in FIRMS_BBOX)
    url = API.format(key=key, src=src, bbox=bbox, days=days, day=start.isoformat())
    df = pd.read_csv(io.StringIO(_request(url, key)))
    if not df.empty:
        df["source"] = src
    return df


def availability(key: str) -> dict[str, tuple[date, date]]:
    """First and last date FIRMS holds for each source."""
    df = pd.read_csv(io.StringIO(_request(AVAILABILITY.format(key=key), key)))
    return {r.data_id: (date.fromisoformat(r.min_date), date.fromisoformat(r.max_date))
            for r in df.itertuples()}


def tag_site(df: pd.DataFrame) -> pd.DataFrame:
    """Distance to the dumpsite (centre and fence), and whether that counts as a hit."""
    df["dist_m"] = [haversine_m(SITE["lat"], SITE["lon"], a, b)
                    for a, b in zip(df["latitude"], df["longitude"])]
    df["fence_m"] = [round(edge_distance_m(a, b)) if d < 5000 else round(d)
                     for a, b, d in zip(df["latitude"], df["longitude"], df["dist_m"])]
    df["at_site"] = df["fence_m"] <= SITE_MATCH_M
    return df


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """MODIS and VIIRS use slightly different column names; unify them.
    Call it per source: after mixing, the rename would give two brightness columns."""
    df = df.rename(columns={"bright_ti4": "brightness", "bright_ti5": "bright_t31"})
    df["confidence"] = df["confidence"].astype(str).str.lower().map(
        lambda c: {"l": "low", "n": "nominal", "h": "high"}.get(
            c, "high" if c.isdigit() and int(c) >= 80 else "nominal" if c.isdigit() and int(c) >= 30
            else "low" if c.isdigit() else c))
    df["acq_time"] = df["acq_time"].astype(int).map(lambda t: f"{t:04d}")
    df = tag_site(df)
    keep = ["latitude", "longitude", "acq_date", "acq_time", "satellite", "source",
            "brightness", "frp", "confidence", "daynight", "dist_m", "fence_m", "at_site"]
    return df[[c for c in keep if c in df.columns]]


def fetch(key: str, sources: list[str], start: date, end: date,
          avail: dict[str, tuple[date, date]]) -> tuple[pd.DataFrame, int, int]:
    """Returns (detections, failed calls, total calls)."""
    frames, failed, total = [], 0, 0

    def one(job):
        src, d, n = job
        try:
            return _get(key, src, d, n)
        except RuntimeError as e:
            print(f"  {src} {d}: {e}", flush=True)
            return None

    for src in sources:
        if src not in avail:
            print(f"  {src}: not offered by FIRMS any more, skipped")
            continue
        d, last = max(start, avail[src][0]), min(end, avail[src][1])
        if d > last:
            print(f"  {src}: no data in this period (FIRMS has {avail[src][0]} to {avail[src][1]})")
            continue
        jobs, first = [], d
        while d <= last:
            n = min(CHUNK_DAYS, (last - d).days + 1)
            jobs.append((src, d, n))
            d += timedelta(days=n)
        with ThreadPoolExecutor(WORKERS) as ex:
            parts = list(ex.map(one, jobs))
        bad = sum(p is None for p in parts)
        got = [p for p in parts if p is not None and not p.empty]
        frames += got
        failed, total = failed + bad, total + len(jobs)
        print(f"  {src}: {first} to {last}, {sum(map(len, got))} detections"
              + (f", {bad} of {len(jobs)} calls FAILED" if bad else ""), flush=True)
    new = pd.concat([normalise(f) for f in frames], ignore_index=True) if frames else pd.DataFrame()
    return new, failed, total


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
    allf = tag_site(allf)      # saved rows too: the site may have changed in site.json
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
    avail = availability(key)
    if args.history:
        start = date.fromisoformat(HISTORY_START)
        # Continue each satellite's NRT feed from the day after its archive ends
        # (the lag varies, over 90 days at times); without an archive, take 90 days.
        new, failed, total = fetch(key, FIRMS_ARCHIVE_SOURCES, start, today, avail)
        for src in FIRMS_NRT_SOURCES:
            sp = src.replace("_NRT", "_SP")
            since = (avail[sp][1] + timedelta(days=1) if sp in FIRMS_ARCHIVE_SOURCES and sp in avail
                     else today - timedelta(days=90))
            part, f, t = fetch(key, [src], since, today, avail)
            new = pd.concat([new, part], ignore_index=True)
            failed, total = failed + f, total + t
    else:
        new, failed, total = fetch(key, FIRMS_NRT_SOURCES, today - timedelta(days=9), today, avail)
    allf = merge_save(new)
    print(f"{len(allf)} detections saved, {int(allf['at_site'].sum()) if len(allf) else 0} at the dumpsite")
    # A hole in the history would silently teach the model "no fire" on those
    # days. A daily run re-reads the last 10 days, so it can tolerate some.
    if failed and (args.history or failed == total):
        raise SystemExit(f"{failed} of {total} FIRMS calls failed; what arrived is saved, run again to fill the gaps")


if __name__ == "__main__":
    main()
