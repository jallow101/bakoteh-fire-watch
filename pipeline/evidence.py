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

    python -m pipeline.evidence                 # all fire days
    python -m pipeline.evidence --since 2024-01-01
    python -m pipeline.evidence --max-days 50   # newest 50 only

Outputs:
    docs/evidence/s2/<scene>_true.jpg, <scene>_swir.jpg   (shared between days)
    docs/evidence/daily/<date>.jpg                         (NASA daily image)
    data/evidence_register.csv                             (one row per fire day)
    data/evidence_scenes.json                              (scene cache)
"""
from __future__ import annotations

import argparse
import json
import math
from datetime import date, timedelta

import numpy as np
import pandas as pd
import requests
from PIL import Image, ImageDraw

from .config import DATA, DOCS, SITE

EV = DOCS / "evidence"
S2_DIR, DAILY_DIR = EV / "s2", EV / "daily"
CACHE = DATA / "evidence_scenes.json"
REGISTER = DATA / "evidence_register.csv"
CATALOG = "https://planetarycomputer.microsoft.com/api/stac/v1"
GIBS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
CHIP_HALF_M = 900          # Sentinel-2 chip: 1.8 km square around the site
CORE_M = 260               # dumpsite core used for cloud check and NBR
DAILY_HALF_DEG = 0.15      # NASA daily image: ~33 km square
AFTER_DAYS, BEFORE_DAYS = 6, 25
SCALE = 3                  # upscale chips for display


# ---------------------------------------------------------------- helpers
def _site_xy(crs):
    from pyproj import Transformer
    return Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform(SITE["lon"], SITE["lat"])


def _crs(item):
    p = item.properties
    return f"EPSG:{p['proj:epsg']}" if p.get("proj:epsg") else p.get("proj:code")


def _read(href, bounds, shape=None, bands=None, resampling="bilinear"):
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds
    with rasterio.open(href) as src:
        win = from_bounds(*bounds, transform=src.transform)
        kw = {"window": win, "boundless": True}
        if shape:
            kw.update(out_shape=((len(bands) if bands else 1),) + shape,
                      resampling=getattr(Resampling, resampling))
        arr = src.read(bands or 1, **kw)
    return arr if bands else (arr[0] if arr.ndim == 3 else arr)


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
    x, y = _site_xy(crs)
    b = (x - CHIP_HALF_M, y - CHIP_HALF_M, x + CHIP_HALF_M, y + CHIP_HALF_M)
    n = int(2 * CHIP_HALF_M / 10)
    shape = (n, n)
    a = item.assets
    scl = _read(a["SCL"].href, b, shape, resampling="nearest")
    yy, xx = np.mgrid[:n, :n]
    core = (xx - n / 2) ** 2 + (yy - n / 2) ** 2 <= (CORE_M / 10) ** 2
    bad = np.isin(scl, [0, 3, 8, 9, 10])                    # nodata, shadow, cloud, cirrus
    cloud = float(bad[core].mean())
    meta = {"scene": item.id, "date": item.datetime.date().isoformat(), "cloud_core": round(cloud, 2)}
    if cloud > 0.3:
        meta["usable"] = False
        return meta

    off = 1000 if float(item.properties.get("s2:processing_baseline", "4.0")) >= 4 else 0
    refl = lambda k: (_read(a[k].href, b, shape).astype("float32") - off) / 10000
    b04, b8a, b11, b12 = refl("B04"), refl("B8A"), refl("B11"), refl("B12")
    rgb = _read(a["visual"].href, b, shape, bands=[1, 2, 3]).transpose(1, 2, 0)

    nbr = (b8a - b12) / (b8a + b12 + 1e-6)
    hot = (~bad) & (b12 > 0.5) & (b12 > 1.1 * b11)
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
    meta.update(usable=True, hot_px=int(hot[core].sum()), nbr_core=round(float(np.nanmean(nbr[core & ~bad])), 4),
                true=f"evidence/s2/{item.id}_true.jpg", swir=f"evidence/s2/{item.id}_swir.jpg",
                bounds=[[round(lat0, 6), round(lon0, 6)], [round(lat1, 6), round(lon1, 6)]])
    return meta


def search_scenes(start: date, end: date):
    import planetary_computer
    from pystac_client import Client
    cat = Client.open(CATALOG, modifier=planetary_computer.sign_inplace)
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
    layer = ("VIIRS_SNPP_CorrectedReflectance_TrueColor" if day >= "2015-11-24"
             else "MODIS_Terra_CorrectedReflectance_TrueColor")
    h = DAILY_HALF_DEG
    s, w, n, e = SITE["lat"] - h, SITE["lon"] - h, SITE["lat"] + h, SITE["lon"] + h
    params = {"SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.3.0", "LAYERS": layer,
              "CRS": "EPSG:4326", "BBOX": f"{s},{w},{n},{e}", "WIDTH": 540, "HEIGHT": 540,
              "FORMAT": "image/jpeg", "TIME": day}
    try:
        r = requests.get(GIBS, params=params, timeout=60)
        r.raise_for_status()
        if not r.headers.get("content-type", "").startswith("image"):
            return None
    except requests.RequestException as ex:
        print("  daily image failed", day, ex)
        return None
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    from io import BytesIO
    img = Image.open(BytesIO(r.content)).convert("RGB")
    d = ImageDraw.Draw(img)
    px = lambda lat, lon: ((lon - w) / (e - w) * 540, (n - lat) / (n - s) * 540)
    for p in pts.itertuples():
        cx, cy = px(p.latitude, p.longitude)
        d.rectangle([cx - 4, cy - 4, cx + 4, cy + 4], outline=(255, 40, 40), width=2)
    cx, cy = px(SITE["lat"], SITE["lon"])
    d.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], outline=(255, 255, 255), width=2)
    d.rectangle([0, 0, 540, 20], fill=(0, 0, 0))
    d.text((6, 4), f"NASA {layer.split('_Corrected')[0].replace('_', ' ')} true colour {day} - red = fire pixels",
           fill=(255, 255, 255))
    img.save(out, quality=82)
    return f"evidence/daily/{day}.jpg"


# ---------------------------------------------------------------- main
def tier(n, conf_high, after, before) -> tuple[str, str]:
    if after and after.get("hot_px", 0) > 0 and after["date_gap"] <= 1:
        return "A", f"Sentinel-2 saw {after['hot_px']} flaming pixels"
    if after and before:
        dnbr = before["nbr_core"] - after["nbr_core"]
        if dnbr >= 0.10:
            return "B", f"New burn scar (dNBR {dnbr:.2f})"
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
    days = sorted(site["acq_date"].unique(), reverse=True)
    if args.max_days:
        days = days[: args.max_days]
    if not days:
        raise SystemExit("No fire days at the site in the chosen range.")
    print(f"{len(days)} fire days")

    first = date.fromisoformat(min(days)) - timedelta(days=BEFORE_DAYS)
    last = min(date.fromisoformat(max(days)) + timedelta(days=AFTER_DAYS), date.today())
    scenes = search_scenes(max(first, date(2015, 6, 27)), last)
    print(f"{len(scenes)} Sentinel-2 acquisition dates")
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}

    def meta_for(item):
        if item.id not in cache:
            try:
                cache[item.id] = render_scene(item)
            except Exception as ex:                  # broken tile: remember and move on
                cache[item.id] = {"scene": item.id, "usable": False, "error": str(ex)[:120]}
            CACHE.write_text(json.dumps(cache))
        return cache[item.id]

    rows = []
    for k, day in enumerate(days, 1):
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
        rows.append({
            "date": day, "detections": len(dpts), "max_frp": dpts["frp"].max(),
            "times": " ".join(sorted(set(dpts["acq_time"].astype(str)))),
            "satellites": " ".join(sorted(set(dpts["satellite"].astype(str)))),
            "tier": t, "evidence": why,
            "before_date": before and before["date"], "before_true": before and before["true"],
            "after_date": after and after["date"], "after_true": after and after["true"],
            "after_swir": after and after["swir"], "after_bounds": after and json.dumps(after["bounds"]),
            "hot_px": after and after.get("hot_px"),
            "dnbr": round(before["nbr_core"] - after["nbr_core"], 3) if before and after else None,
            "daily": None if args.no_daily else daily_image(day, allpts),
        })
        if k % 10 == 0:
            print(f"  {k}/{len(days)}")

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
