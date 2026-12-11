"""Meteosat-12 fire alerts at the dumpsite, every 10 minutes (EUMETSAT, no key needed).

    python -m pipeline.meteosat            # the days since the last run
    python -m pipeline.meteosat --history  # everything EUMETSAT View holds

Writes data/meteosat_frp.csv (one row per pixel and time), data/meteosat_state.json
and, for each big fire, a few heat pictures in docs/evidence/meteosat/.

It sees when a big fire starts, peaks and fades. It misses small ones: in
November 2026 it reported nothing under about 4 MW at night and 8 MW by day.
These alerts are shown beside the NASA record and do not change the fire days,
because they only go back to July 2026.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pandas as pd
import requests
from PIL import Image, ImageDraw

from .config import DATA, DOCS, SITE
from .fence import KX, KY, edge_distance_m

URL = "https://view.eumetsat.int/geoserver/"
FIRST_DAY = "2026-07-23"          # the layer starts here
FENCE_M = 1500                    # pixels are 1 km wide, and a strong fire also heats the ones around it
MIN_CONFIDENCE = 30               # leave out alerts the product itself marks as doubtful
EVENT_GAP = pd.Timedelta(days=3)  # quiet for longer than this: a new fire
OUT, STATE = DATA / "meteosat_frp.csv", DATA / "meteosat_state.json"
PICS = DOCS / "evidence" / "meteosat"
COLS = ["time", "latitude", "longitude", "frp", "frp_error", "confidence", "fence_m"]


def _get(path: str, params: dict) -> requests.Response:
    for attempt in range(3):
        try:
            r = requests.get(URL + path, params=params, timeout=100)
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def fetch_day(day: pd.Timestamp) -> list[dict] | None:
    """Alerts near the dump on one day, or None if the service did not answer."""
    la, lo, h = SITE["lat"], SITE["lon"], .05
    z = "%Y-%m-%dT%H:%M:%SZ"
    try:
        feats = _get("ows", {
            "service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": "mtg_fd:frp",
            "outputFormat": "application/json",
            "cql_filter": f"time >= '{day.strftime(z)}' AND time < '{(day + timedelta(days=1)).strftime(z)}' "
                          f"AND BBOX(geom,{la - h},{lo - h},{la + h},{lo + h})"}).json()["features"]
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"  Meteosat {day.date()}: {type(e).__name__}", flush=True)
        return None
    out = []
    for p in (f["properties"] for f in feats):
        d = edge_distance_m(p["Lat"], p["Lon"])
        if d <= FENCE_M:
            # Datetime is when the satellite scanned this spot, about 6 minutes into each 10
            out.append(dict(zip(COLS, (p["Datetime"][:16], p["Lat"], p["Lon"], p["FRP"], p["FRPerr"], p["Confidence"], round(d)))))
    return out


def load() -> pd.DataFrame:
    return pd.read_csv(OUT) if OUT.exists() else pd.DataFrame(columns=COLS)


def events(df: pd.DataFrame) -> list[dict]:
    """Alerts grouped into fires, with the total fire power at each time."""
    df = df[df["confidence"] >= MIN_CONFIDENCE]
    if df.empty:
        return []
    s = df.groupby("time")["frp"].sum().round(1)
    s.index = pd.to_datetime(s.index)
    s = s.sort_index()
    out = []
    for _, g in s.groupby((s.index.to_series().diff() > EVENT_GAP).cumsum()):
        f = lambda t: t.strftime("%Y-%m-%dT%H:%M")
        peak = g.idxmax()
        out.append({"start": f(g.index[0]), "end": f(g.index[-1]), "peak": f(peak), "peak_mw": float(g.max()),
                    "points": [[f(t), float(v)] for t, v in g.items()],
                    "frames": [{"t": f(t), "label": lab, "src": f"evidence/meteosat/{t:%Y%m%d-%H%M}.png"}
                               for lab, t in frame_times(g.index[0], peak)]})
    return out


def frame_times(start, peak):
    times = [("Half an hour before", start - pd.Timedelta(minutes=30)),
             ("20 minutes before the alert", start - pd.Timedelta(minutes=20)),
             ("First fire alert", start), ("Strongest", peak),
             ("2 hours after the peak", peak + pd.Timedelta(hours=2))]
    return [(lab, t) for i, (lab, t) in enumerate(times) if t not in [x for _, x in times[:i]]]


def picture(t: pd.Timestamp, path) -> None:
    """Heat picture: the hotter the ground, the redder. The dump is circled."""
    la, lo, h, n = SITE["lat"] - .03, SITE["lon"] + .03, .17, 420
    slot = t.floor("10min")
    r = _get("wms", {"service": "WMS", "version": "1.3.0", "request": "GetMap", "layers": "mtg_fd:rgb_firetemperature",
                     "crs": "EPSG:4326", "bbox": f"{la - h},{lo - h},{la + h},{lo + h}", "width": n, "height": n,
                     "format": "image/png", "styles": "", "time": slot.strftime("%Y-%m-%dT%H:%M:%SZ")})
    img = Image.open(BytesIO(r.content)).convert("RGB")
    if all(a == b for a, b in img.getextrema()):
        raise OSError("empty picture")
    x, y = (SITE["lon"] - lo + h) / (2 * h) * n, (la + h - SITE["lat"]) / (2 * h) * n
    rad = 2500 / KY / (2 * h) * n
    d = ImageDraw.Draw(img)
    d.ellipse([x - rad * KY / KX, y - rad, x + rad * KY / KX, y + rad], outline=(255, 255, 255), width=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, optimize=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", action="store_true")
    args = ap.parse_args()
    today = pd.Timestamp(datetime.now(timezone.utc).date())
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    start = pd.Timestamp(FIRST_DAY)
    if state.get("checked_to") and not args.history:       # re-read two days, in case alerts arrived late
        start = max(start, pd.Timestamp(state["checked_to"]) - timedelta(days=2))
    days = pd.date_range(start, today)
    with ThreadPoolExecutor(3) as ex:
        got = list(ex.map(fetch_day, days))
    ok = [d.strftime("%Y-%m-%d") for d, g in zip(days, got) if g is not None]
    if not ok:
        print("Meteosat: no answer from EUMETSAT, keeping what is saved")
        return
    old = load()
    new = pd.DataFrame([r for g in got if g for r in g], columns=COLS)
    df = pd.concat([x for x in (old[~old["time"].str[:10].isin(ok)], new) if len(x)] or [old])
    df = df.drop_duplicates(["time", "latitude", "longitude"]).sort_values(["time", "longitude"])
    df.to_csv(OUT, index=False)
    # stop at the first day that failed, so the next run tries it again
    failed = [d for d, g in zip(days, got) if g is None]
    STATE.write_text(json.dumps({"since": FIRST_DAY, "checked_to": ((failed[0] - timedelta(days=1)) if failed else today).strftime("%Y-%m-%d")}) + "\n")
    ev = events(df)
    for e in ev:
        for fr in e["frames"]:
            path = DOCS / fr["src"]
            ready = pd.Timestamp(fr["t"], tz="UTC") < pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=1)
            if ready and not path.exists():
                try:
                    picture(pd.Timestamp(fr["t"]), path)
                except (requests.RequestException, OSError) as x:
                    print("  Meteosat picture failed", fr["t"], type(x).__name__)
    print(f"Meteosat: {len(df)} alerts at the dumpsite in {len(ev)} fires" + (f", {len(failed)} days to retry" if failed else ""))


if __name__ == "__main__":
    main()
