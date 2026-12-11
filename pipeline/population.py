"""How many people would be breathing the smoke (WorldPop 100 m population).

    python -m pipeline.population            # exposure for each forecast hour
    python -m pipeline.population --refresh  # rebuild the population grid first

Outputs
    data/population_grid.csv      people per ~100 m cell within 10 km of the site
    docs/population.js            the same grid for the dashboard
    data/people_forecast.csv      per forecast hour and burn rate, people above 35.4 ug/m3

Counts are residents at home: WorldPop does not know who is at work, at school or
indoors. The smoke is the plume model, so read the totals as an order of magnitude.

WorldPop Global 2015-2030, release R2025A v1, constrained, licence CC BY 4.0.
https://hub.worldpop.org
"""
from __future__ import annotations

import argparse
import json
import math

import numpy as np
import pandas as pd
import requests

from .config import BURN_RATES, DATA, DOCS, POP_HALF_M, POP_YEAR, SITE
from .plume import concentration_grid, emission_ug_s, stability

URL = ("https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A/{y}/GMB/v1/100m/"
       "constrained/gmb_pop_{y}_CN_100m_R2025A_v1.tif")
GRID = DATA / "population_grid.csv"
OUT = DATA / "people_forecast.csv"
UNHEALTHY = 35.4


def build_grid() -> pd.DataFrame:
    import rasterio
    from rasterio.windows import from_bounds
    tif = DATA / "worldpop" / URL.format(y=POP_YEAR).rsplit("/", 1)[1]
    if not tif.exists():
        r = requests.get(URL.format(y=POP_YEAR), timeout=180)
        r.raise_for_status()
        tif.parent.mkdir(exist_ok=True)
        tif.write_bytes(r.content)
    dlat = POP_HALF_M / 111_320
    dlon = dlat / math.cos(math.radians(SITE["lat"]))
    with rasterio.open(tif) as src:
        win = from_bounds(SITE["lon"] - dlon, SITE["lat"] - dlat, SITE["lon"] + dlon,
                          SITE["lat"] + dlat, src.transform).round_offsets().round_lengths()
        a = src.read(1, window=win, masked=True).filled(0)
        t, step = src.window_transform(win), src.res
    a = np.where(a > 0, a, 0)
    rows, cols = np.nonzero(a)
    grid = pd.DataFrame({"lat": (t.f + (rows + .5) * t.e).round(6), "lon": (t.c + (cols + .5) * t.a).round(6),
                         "people": a[rows, cols].round(2)})
    grid.to_csv(GRID, index=False)
    # Compact form for the browser: row, column and people, flattened.
    flat = [v for r, c, p in zip(rows.tolist(), cols.tolist(), a[rows, cols].round(1).tolist()) for v in (r, c, p)]
    (DOCS / "population.js").write_text("window.POPULATION = " + json.dumps({
        "year": POP_YEAR, "north": t.f, "west": t.c, "dlat": step[1], "dlon": step[0],
        "rows": a.shape[0], "cols": a.shape[1], "half_m": POP_HALF_M, "cells": flat},
        separators=(",", ":")) + ";\n")
    return grid


def load_grid() -> pd.DataFrame:
    g = pd.read_csv(GRID) if GRID.exists() else build_grid()
    k = 111_320
    g["dx"] = (g["lon"] - SITE["lon"]) * k * math.cos(math.radians(SITE["lat"]))
    g["dy"] = (g["lat"] - SITE["lat"]) * k
    return g


def people_by_hour(hours: pd.DataFrame, grid: pd.DataFrame, scenario: str = "surface") -> np.ndarray:
    """People in cells above 35.4 ug/m3 for each hour, if the dump burned."""
    q = emission_ug_s(BURN_RATES[scenario])
    dx, dy, pop = (grid[c].to_numpy() for c in ("dx", "dy", "people"))
    out = []
    for w in hours.itertuples():
        cls = stability(w.wind_speed_10m, w.shortwave_radiation, w.cloud_cover)
        c = concentration_grid(dx, dy, w.wind_direction_10m, w.wind_speed_10m, cls, q)
        out.append(pop[c > UNHEALTHY].sum())
    return np.array(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    if ap.parse_args().refresh or not GRID.exists() or not (DOCS / "population.js").exists():
        build_grid()
    grid = load_grid()
    fc = pd.read_csv(DATA / "forecast_hourly.csv", parse_dates=["time"])
    out = pd.DataFrame({"time": fc["time"], **{s: people_by_hour(fc, grid, s).round().astype(int) for s in BURN_RATES}})
    out.to_csv(OUT, index=False)
    r = np.hypot(grid["dx"], grid["dy"])
    print(f"{grid.loc[r <= 1000, 'people'].sum():,.0f} people live within 1 km, "
          f"{grid.loc[r <= 3000, 'people'].sum():,.0f} within 3 km")
    print(out.describe(percentiles=[.5]).loc[["50%", "max"], list(BURN_RATES)].to_string())


if __name__ == "__main__":
    main()
