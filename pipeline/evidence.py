"""Satellite evidence for every fire day at the dumpsite.

For each day FIRMS detected fire at the site this builds an evidence record:

  * Sentinel-2 true colour (10 m) of the site from the last clear pass BEFORE
    the fire and the first clear pass ON/AFTER it - what the site looked like.
  * Sentinel-2 SWIR false colour (B12-B8A-B4) of the after pass. Active flames
    glow bright yellow/orange, fresh burn scars turn dark. Hot pixels and the
    NBR drop (dNBR) are measured automatically.
  * NASA daily VIIRS/MODIS true-colour image (250 m) of the wider area on the
    fire day itself, to show any smoke plume, with that day's FIRMS points.
  * An evidence tier:
        A  flames seen by Sentinel-2 on/after the day
        B  new burn scar between the before and after passes (dNBR >= 0.10)
        C  FIRMS only, strong (>=2 detections or a high-confidence one)
        D  FIRMS only, single low/nominal detection
        N  reported on the ground (data/known_fires.csv), nothing seen by satellite

    python -m pipeline.evidence                 # all fire days
    python -m pipeline.evidence --since 2024-01-01
    python -m pipeline.evidence --max-days 50   # newest 50 only

Outputs:
    docs/evidence/s2/<scene>_true.jpg, <scene>_swir.jpg   (shared between days)
    docs/evidence/daily/<date>.jpg                         (NASA daily image)
    data/evidence_register.csv                             (one row per fire day)
    data/evidence_scenes.json                              (scene cache)
    data/s2_chips/<scene>.npz                              (raw bands, not committed:
        lets you change thresholds or the site centre without downloading again)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from io import BytesIO

import numpy as np
import pandas as pd
import requests
from PIL import Image, ImageDraw

from .config import DATA, DNBR_BURN, DOCS, HOT_B12_MIN, HOT_RATIO, SITE

EV = DOCS / "evidence"
S2_DIR, DAILY_DIR = EV / "s2", EV / "daily"
CACHE = DATA / "evidence_scenes.json"
CHIPS = DATA / "s2_chips"
REGISTER = DATA / "evidence_register.csv"
CATALOG = "https://planetarycomputer.microsoft.com/api/stac/v1"
GIBS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
CHIP_HALF_M = 900          # Sentinel-2 chip: 1.8 km square around the site
CORE_M = 260               # dumpsite core used for cloud check and NBR
DAILY_HALF_DEG = 0.15      # NASA daily image: ~33 km square
AFTER_DAYS, BEFORE_DAYS = 6, 25
SCALE = 3                  # upscale chips for display
CHIP_MARGIN_M = 400        # extra raw margin, so the site can move this far from the cache
WORKERS = 6                # parallel scene downloads
# Skip directory listings when opening remote files; retry dropped connections.
for _k, _v in {"GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR", "GDAL_HTTP_MAX_RETRY": "4",
               "GDAL_HTTP_RETRY_DELAY": "3", "GDAL_HTTP_TIMEOUT": "60"}.items():
    os.environ.setdefault(_k, _v)
# NASA daily layers with the first date each one covers, in order of preference.
DAILY_LAYERS = [("VIIRS_SNPP", "2015-11-24"), ("VIIRS_NOAA20", "2018-01-05"),
                ("VIIRS_NOAA21", "2024-01-17"), ("MODIS_Terra", "2000-02-24"),
                ("MODIS_Aqua", "2002-07-04")]


# ---------------------------------------------------------------- helpers
def _site_xy(crs):
    from pyproj import Transformer
    return Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(SITE["lon"], SITE["lat"])


def _crs(item):
    p = item.properties
    return f"EPSG:{p['proj:epsg']}" if p.get("proj:epsg") else p.get("proj:code")


def load_chip(item) -> dict:
    """Raw bands around the site, 20 m bands repeated onto the 10 m grid.

    Cached on disk; downloaded again only if the site moved out of the cache."""
    crs = _crs(item)
    x, y = (round(v / 20) * 20 for v in _site_xy(crs))        # snap to the 20 m grid
    b = (x - CHIP_HALF_M, y - CHIP_HALF_M, x + CHIP_HALF_M, y + CHIP_HALF_M)
    f = CHIPS / f"{item.id}.npz"
    if f.exists():
        with np.load(f) as z:
            big = z["bounds"]
            if big[0] <= b[0] and big[1] <= b[1] and big[2] >= b[2] and big[3] >= b[3]:
                return _crop({k: z[k] for k in z.files}, big, b)
    import planetary_computer
    import rasterio
    from rasterio.windows import from_bounds
    h = CHIP_HALF_M + CHIP_MARGIN_M
    big = np.array([x - h, y - h, x + h, y + h])
    for attempt in range(4):
        try:
            # sign now, not at search time: links expire after about an hour
            a = planetary_computer.sign(item).assets
            raw = {"bounds": big}
            for k in ("SCL", "B04", "B8A", "B11", "B12", "visual"):
                with rasterio.open(a[k].href) as src:
                    arr = src.read(window=from_bounds(*big, transform=src.transform),
                                   boundless=True, fill_value=0)
                    step = round(src.res[0] / 10)
                arr = arr.repeat(step, 1).repeat(step, 2)
                raw[k] = arr.transpose(1, 2, 0) if k == "visual" else arr[0]
            break
        except Exception:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    CHIPS.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, **raw)
    tmp.replace(f)
    return _crop(raw, big, b)


def _crop(raw, big, b):
    r, c, n = round((big[3] - b[3]) / 10), round((b[0] - big[0]) / 10), round((b[2] - b[0]) / 10)
    return {"bounds": b, **{k: v[r:r + n, c:c + n] for k, v in raw.items() if k != "bounds"}}


def hot_mask(b11, b12):
    """Flames or glowing waste: much brighter at 2.2 um than at 1.6 um.

    Sunlit ground, roofs, smoke and cloud are about equal or darker at 2.2 um, so
    the ratio does the work; clouds in SCL are NOT masked because SCL often
    labels the fire's own smoke as cloud."""
    return (b12 > HOT_B12_MIN) & (b12 > HOT_RATIO * b11)


def _stretch(a, lo, hi):
    return np.clip((a - lo) / (hi - lo), 0, 1) ** 0.8


def _annotate(img: Image.Image, label: str) -> Image.Image:
    d = ImageDraw.Draw(img)
    w, h = img.size
    r = (math.sqrt(SITE["area_ha"] * 1e4 / math.pi) / (2 * CHIP_HALF_M)) * w
    d.ellipse([w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r], outline=(255, 255, 255), width=2)
    bar = 500 / (2 * CHIP_HALF_M) * w                      # 500 m scale bar
    d.rectangle([10, h - 18, 10 + bar, h - 13], fill=(255, 255, 255))
    d.text((12, h - 32), "500 m", fill=(255, 255, 255))
    d.rectangle([0, 0, w, 20], fill=(0, 0, 0))
    d.text((6, 4), label, fill=(255, 255, 255))
    return img


# ---------------------------------------------------------------- Sentinel-2
def render_scene(item) -> dict:
    """Make true-colour and SWIR chips of one scene; measure flames and NBR."""
    crs = _crs(item)
    z = load_chip(item)
    b, scl = z["bounds"], z["SCL"]
    n = scl.shape[0]
    yy, xx = np.mgrid[:n, :n]
    core = (xx - n / 2) ** 2 + (yy - n / 2) ** 2 <= (CORE_M / 10) ** 2
    bad = np.isin(scl, [0, 3, 8, 9, 10])                    # nodata, shadow, cloud, cirrus
    cloud = float(bad[core].mean())
    meta = {"scene": item.id, "date": item.datetime.date().isoformat(), "cloud_core": round(cloud, 2)}
    off = 1000 if float(item.properties.get("s2:processing_baseline", "4.0")) >= 4 else 0
    refl = lambda k: (z[k].astype("float32") - off) / 10000
    b04, b8a, b11, b12 = refl("B04"), refl("B8A"), refl("B11"), refl("B12")
    rgb = z["visual"]

    nbr = (b8a - b12) / (b8a + b12 + 1e-6)
    hot = hot_mask(b11, b12) & (scl != 0)
    hot_px = round(int(hot[core].sum()) / 4)                # each 20 m pixel fills four 10 m cells
    if cloud > 0.3 and hot_px < 2:                          # keep "cloudy" scenes with flames: that is smoke
        meta["usable"] = False
        return meta
    clear = core & ~bad
    nbr_core = round(float(nbr[clear].mean()), 4) if cloud <= 0.3 else None
    swir = np.dstack([_stretch(b12, 0.02, 0.45), _stretch(b8a, 0.02, 0.45), _stretch(b04, 0.01, 0.25)])
    swir = (swir * 255).astype("uint8")
    swir[hot] = (255, 255, 0)

    S2_DIR.mkdir(parents=True, exist_ok=True)
    big = (n * SCALE, n * SCALE)
    tc = Image.fromarray(rgb.astype("uint8")).resize(big, Image.BILINEAR)
    sw = Image.fromarray(swir).resize(big, Image.NEAREST)
    _annotate(tc, f"Sentinel-2 true colour  {meta['date']}").save(S2_DIR / f"{item.id}_true.jpg", quality=82)
    _annotate(sw, f"Sentinel-2 SWIR (flames yellow)  {meta['date']}").save(S2_DIR / f"{item.id}_swir.jpg", quality=82)

    from pyproj import Transformer
    back = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    lon0, lat0 = back.transform(b[0], b[1])
    lon1, lat1 = back.transform(b[2], b[3])
    meta.update(usable=True, hot_px=hot_px, nbr_core=nbr_core,
                true=f"evidence/s2/{item.id}_true.jpg", swir=f"evidence/s2/{item.id}_swir.jpg",
                bounds=[[round(lat0, 6), round(lon0, 6)], [round(lat1, 6), round(lon1, 6)]])
    return meta


def search_scenes(start: date, end: date):
    from pystac_client import Client
    cat = Client.open(CATALOG)
    d = 0.005
    items = cat.search(collections=["sentinel-2-l2a"],
                       bbox=[SITE["lon"] - d, SITE["lat"] - d, SITE["lon"] + d, SITE["lat"] + d],
                       datetime=f"{start}/{end}", query={"eo:cloud_cover": {"lt": 80}}).items()
    # one item per acquisition date (overlapping tiles duplicate it)
    by_day = {}
    for it in items:
        by_day.setdefault(it.datetime.date(), it)
    return [by_day[k] for k in sorted(by_day)]


# ---------------------------------------------------------------- NASA daily
def daily_image(day: str, pts: pd.DataFrame) -> str | None:
    out = DAILY_DIR / f"{day}.jpg"
    if out.exists():
        return f"evidence/daily/{day}.jpg"
    h = DAILY_HALF_DEG
    s, w, n, e = SITE["lat"] - h, SITE["lon"] - h, SITE["lat"] + h, SITE["lon"] + h
    best = None                                  # (share of empty pixels, layer, image)
    for layer, since in DAILY_LAYERS:
        if day < since:
            continue
        params = {"SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.3.0",
                  "LAYERS": f"{layer}_CorrectedReflectance_TrueColor",
                  "CRS": "EPSG:4326", "BBOX": f"{s},{w},{n},{e}", "WIDTH": 540, "HEIGHT": 540,
                  "FORMAT": "image/jpeg", "TIME": day}
        try:
            r = requests.get(GIBS, params=params, timeout=60)
            r.raise_for_status()
            if not r.headers.get("content-type", "").startswith("image"):
                continue
        except requests.RequestException as ex:
            print("  daily image failed", day, layer, type(ex).__name__)
            continue
        im = Image.open(BytesIO(r.content)).convert("RGB")
        empty = float((np.asarray(im).max(axis=2) < 8).mean())   # outage or swath gap = black
        if best is None or empty < best[0]:
            best = (empty, layer, im)
        if empty < 0.02:
            break
    if best is None or best[0] > 0.5:
        return None
    _, layer, img = best
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    d = ImageDraw.Draw(img)
    px = lambda lat, lon: ((lon - w) / (e - w) * 540, (n - lat) / (n - s) * 540)
    for p in pts.itertuples():
        cx, cy = px(p.latitude, p.longitude)
        d.rectangle([cx - 4, cy - 4, cx + 4, cy + 4], outline=(255, 40, 40), width=2)
    cx, cy = px(SITE["lat"], SITE["lon"])
    d.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], outline=(255, 255, 255), width=2)
    d.rectangle([0, 0, 540, 20], fill=(0, 0, 0))
    d.text((6, 4), f"NASA {layer.replace('_', ' ')} true colour {day} - red = fire pixels",
           fill=(255, 255, 255))
    img.save(out, quality=82)
    return f"evidence/daily/{day}.jpg"


# ---------------------------------------------------------------- main
def dnbr_of(before, after):
    if not before or not after or before["nbr_core"] is None or after["nbr_core"] is None:
        return None
    return round(before["nbr_core"] - after["nbr_core"], 3)


def tier(n, conf_high, after, before) -> tuple[str, str]:
    if after and after.get("hot_px", 0) > 0 and after["date_gap"] <= 1:
        return "A", f"Sentinel-2 saw {after['hot_px']} flaming pixels"
    dnbr = dnbr_of(before, after)
    if dnbr is not None and dnbr >= DNBR_BURN:
        return "B", f"New burn scar (dNBR {dnbr:.2f})"
    if n == 0:
        return "N", "Reported on the ground, no satellite detection"
    if n >= 2 or conf_high:
        return "C", f"{n} satellite fire detections" + (" incl. high confidence" if conf_high else "")
    return "D", "Single satellite detection"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--max-days", type=int)
    ap.add_argument("--no-daily", action="store_true", help="skip NASA daily images")
    args = ap.parse_args()

    fires = pd.read_csv(DATA / "fires.csv", dtype={"acq_time": str})
    site = fires[fires["at_site"].astype(bool)].copy()
    if args.since:
        site = site[site["acq_date"] >= args.since]
    if args.until:
        site = site[site["acq_date"] <= args.until]
    days = set(site["acq_date"])
    if (DATA / "known_fires.csv").exists():            # reported fires, even if FIRMS missed them
        days |= {d for d in pd.read_csv(DATA / "known_fires.csv")["date"]
                 if (not args.since or d >= args.since) and (not args.until or d <= args.until)}
    days = sorted(days, reverse=True)
    if args.max_days:
        days = days[: args.max_days]
    if not days:
        raise SystemExit("No fire days at the site in the chosen range.")
    print(f"{len(days)} fire days")

    first = date.fromisoformat(min(days)) - timedelta(days=BEFORE_DAYS)
    last = min(date.fromisoformat(max(days)) + timedelta(days=AFTER_DAYS), date.today())
    scenes = search_scenes(max(first, date(2015, 6, 27)), last)
    print(f"{len(scenes)} Sentinel-2 acquisition dates")
    # Cached results only hold for the same site centre and thresholds.
    setup = [SITE["lat"], SITE["lon"], CORE_M, CHIP_HALF_M, HOT_B12_MIN, HOT_RATIO]
    saved = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    cache = saved["scenes"] if saved.get("setup") == setup else {}
    lock, scene_locks = threading.Lock(), {i.id: threading.Lock() for i in scenes}

    def meta_for(item):
        with scene_locks[item.id]:
            if item.id not in cache:
                try:
                    m = render_scene(item)
                except Exception as ex:          # not cached on disk, so the next run retries
                    print(f"  scene failed {item.id}: {str(ex)[:120]}", flush=True)
                    m = {"scene": item.id, "usable": False, "error": str(ex)[:120]}
                with lock:
                    cache[item.id] = m
                    keep = {k: v for k, v in cache.items() if "error" not in v}
                    CACHE.write_text(json.dumps({"setup": setup, "scenes": keep}))
            return cache[item.id]

    def one_day(day):
        D = date.fromisoformat(day)
        after = before = None
        for it in (i for i in scenes if D <= i.datetime.date() <= D + timedelta(days=AFTER_DAYS)):
            m = meta_for(it)
            if m.get("usable"):
                after = {**m, "date_gap": (it.datetime.date() - D).days}
                break
        for it in (i for i in reversed(scenes) if D - timedelta(days=BEFORE_DAYS) <= i.datetime.date() < D):
            m = meta_for(it)
            if m.get("usable"):
                before = m
                break
        dpts = site[site["acq_date"] == day]
        allpts = fires[fires["acq_date"] == day]
        t, why = tier(len(dpts), (dpts["confidence"].astype(str) == "high").any(), after, before)
        if t != "A":                                       # flames on a nearby day: context, not proof for this day
            near = []
            if before and (before.get("hot_px") or 0) >= 2:
                near.append(f"{(D - date.fromisoformat(before['date'])).days} days before")
            if after and (after.get("hot_px") or 0) >= 2:
                near.append(f"{after['date_gap']} days after")
            if near:
                why += f"; Sentinel-2 saw flames {' and '.join(near)}"
                why = why.replace(" 1 days", " 1 day")
        return {
            "date": day, "detections": len(dpts), "max_frp": dpts["frp"].max() if len(dpts) else None,
            "times": " ".join(sorted(set(dpts["acq_time"].astype(str)))),
            "satellites": " ".join(sorted(set(dpts["satellite"].astype(str)))),
            "tier": t, "evidence": why,
            "before_date": before and before["date"], "before_true": before and before["true"],
            "after_date": after and after["date"], "after_true": after and after["true"],
            "after_swir": after and after["swir"], "after_bounds": after and json.dumps(after["bounds"]),
            "hot_px": after and after.get("hot_px"),
            "dnbr": dnbr_of(before, after),
            "daily": None if args.no_daily else daily_image(day, allpts),
        }

    rows = []
    with ThreadPoolExecutor(WORKERS) as ex:
        for k, row in enumerate(ex.map(one_day, days), 1):
            rows.append(row)
            if k % 10 == 0:
                print(f"  {k}/{len(days)}", flush=True)

    reg = pd.DataFrame(rows)
    if REGISTER.exists():                              # keep days outside this run's range
        old = pd.read_csv(REGISTER)
        old = old[~old["before_true"].astype(str).str.contains("evidence/sample")
                  & ~old["after_true"].astype(str).str.contains("evidence/sample")]
        reg = pd.concat([old[~old["date"].isin(reg["date"])], reg])
    reg.sort_values("date", ascending=False).to_csv(REGISTER, index=False)
    print(reg["tier"].value_counts().sort_index().to_string())


if __name__ == "__main__":
    main()
