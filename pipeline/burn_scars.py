"""Burn scars and hot pixels from Sentinel-2 (10-20 m, every ~5 days).

FIRMS (375 m) says *that* something burned; Sentinel-2 shows *where* inside
the dumpsite. For every clear scene this computes the Normalised Burn Ratio
(NBR) over the site, the change since the previous clear scene (dNBR), and
flags very bright shortwave-infrared pixels that indicate active flames at
the moment of the overpass (~11:30 local).

Uses Microsoft Planetary Computer's free STAC catalogue (no account needed).

    python -m pipeline.burn_scars --start 2025-11-01

Outputs data/s2_timeseries.csv and data/burn_scar_latest.geojson
"""
from __future__ import annotations

import argparse
import json
from datetime import date

import numpy as np
import pandas as pd
import planetary_computer
import rasterio
from pyproj import Transformer
from pystac_client import Client
from rasterio.features import shapes
from rasterio.warp import Resampling, reproject
from rasterio.windows import from_bounds

from .config import DATA, SITE

CATALOG = "https://planetarycomputer.microsoft.com/api/stac/v1"
HALF = 700                      # analysis box half-width around the site, metres
DNBR_BURN = 0.10                # common low-severity burn threshold
CLEAR = {4, 5, 6, 7, 11}        # SCL: vegetation, bare, water, unclassified, snow


def _box(crs):
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x, y = t.transform(SITE["lon"], SITE["lat"])
    return x - HALF, y - HALF, x + HALF, y + HALF


def _read(href, bounds, like=None):
    with rasterio.open(href) as src:
        win = from_bounds(*bounds, transform=src.transform)
        arr = src.read(1, window=win, boundless=True).astype("float32")
        tr = src.window_transform(win)
        crs = src.crs
    if like is not None and arr.shape != like[0]:
        out = np.zeros(like[0], "float32")
        reproject(arr, out, src_transform=tr, src_crs=crs, dst_transform=like[1],
                  dst_crs=crs, resampling=Resampling.nearest)
        return out, like[1], crs
    return arr, tr, crs


def scene_stats(item):
    a = item.assets
    crs = f"EPSG:{item.properties['proj:epsg']}" if "proj:epsg" in item.properties \
        else item.properties.get("proj:code")
    bounds = _box(crs)
    b8a, tr, crs = _read(a["B8A"].href, bounds)                 # NIR 20 m
    grid = (b8a.shape, tr)
    b11, _, _ = _read(a["B11"].href, bounds, grid)
    b12, _, _ = _read(a["B12"].href, bounds, grid)
    scl, _, _ = _read(a["SCL"].href, bounds, grid)
    # L2A reflectance = (DN - 1000)/10000 for processing baseline >= 4.0
    off = 1000 if float(item.properties.get("s2:processing_baseline", "4.0")) >= 4 else 0
    b8a, b11, b12 = [(b - off) / 10000 for b in (b8a, b11, b12)]
    clear = np.isin(scl, list(CLEAR))
    nbr = np.where(clear, (b8a - b12) / (b8a + b12 + 1e-6), np.nan)
    hot = clear & (b12 > 0.5) & (b12 > b11 * 1.1)               # flaming-front heuristic
    return nbr, hot, clear.mean(), tr, crs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=f"{date.today().year - 1}-11-01")
    ap.add_argument("--end", default=date.today().isoformat())
    args = ap.parse_args()

    cat = Client.open(CATALOG, modifier=planetary_computer.sign_inplace)
    d = 0.01
    items = sorted(cat.search(collections=["sentinel-2-l2a"],
                              bbox=[SITE["lon"] - d, SITE["lat"] - d, SITE["lon"] + d, SITE["lat"] + d],
                              datetime=f"{args.start}/{args.end}",
                              query={"eo:cloud_cover": {"lt": 60}}).items(),
                   key=lambda i: i.datetime)
    print(f"{len(items)} Sentinel-2 scenes")

    rows, prev, latest = [], None, None
    for it in items:
        try:
            nbr, hot, clear_frac, tr, crs = scene_stats(it)
        except Exception as e:                                    # flaky tile, skip
            print("  skip", it.id, e)
            continue
        if clear_frac < 0.7:
            continue
        r = {"date": it.datetime.date().isoformat(), "scene": it.id,
             "clear_frac": round(float(clear_frac), 2),
             "nbr_mean": round(float(np.nanmean(nbr)), 4), "hot_pixels": int(hot.sum())}
        if prev is not None and prev.shape == nbr.shape:
            dn = prev - nbr
            burned = dn > DNBR_BURN
            r["burned_ha"] = round(float(burned.sum()) * 0.04, 2)  # 20 m pixel = 0.04 ha
            latest = (burned, tr, crs, r["date"])
        rows.append(r)
        prev = nbr

    pd.DataFrame(rows).to_csv(DATA / "s2_timeseries.csv", index=False)
    if latest:
        burned, tr, crs, day = latest
        back = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        feats = []
        for geom, v in shapes(burned.astype("uint8"), mask=burned, transform=tr):
            geom["coordinates"] = [[list(back.transform(x, y)) for x, y in ring]
                                   for ring in geom["coordinates"]]
            feats.append({"type": "Feature", "geometry": geom, "properties": {"date": day}})
        (DATA / "burn_scar_latest.geojson").write_text(
            json.dumps({"type": "FeatureCollection", "features": feats}))
        print(f"latest burn scar ({day}): {len(feats)} patches")


if __name__ == "__main__":
    main()
