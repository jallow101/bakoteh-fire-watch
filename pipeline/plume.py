"""Gaussian smoke-plume model for a dump fire.

Ground-level PM2.5 added by the fire (ug/m3, ~1-hour average) at any point,
given wind speed/direction, sunshine and cloud (which set atmospheric
stability) and how much waste is burning. The same maths runs in the
dashboard (docs/plume.js) so the two always agree.

This is a screening model: flat terrain, steady wind for the hour, no
chemistry, no buoyant plume rise. Good for "which streets get the smoke
and roughly how bad", not for regulatory numbers.

    python -m pipeline.plume     # exposure table for the forecast hours
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .config import (BURN_RATES, DATA, NEIGHBOURHOODS, PM25_BANDS, PM25_EF_G_PER_KG, SITE,
                     SOURCE_HEIGHT_M, SOURCE_RADIUS_M)

# Pasquill-Gifford class from (wind m/s, daytime insolation or night cloud)
_DAY = {  # strong, moderate, slight sun
    2: "ABB", 3: "BBC", 5: "BCC", 6: "CDD", 99: "CDD"}
_NIGHT = {  # cloudy (>=50%), clear
    2: "EF", 3: "EF", 5: "DE", 6: "DD", 99: "DD"}


def stability(wind: float, radiation_wm2: float, cloud_pct: float) -> str:
    row = next(k for k in sorted(_DAY) if wind < k)
    if radiation_wm2 > 25:                        # daytime
        i = 0 if radiation_wm2 > 600 else 1 if radiation_wm2 > 300 else 2
        return _DAY[row][i]
    return _NIGHT[row][0 if cloud_pct >= 50 else 1]


def sigmas(x: float, cls: str) -> tuple[float, float]:
    """Briggs urban dispersion coefficients (x in metres)."""
    if cls in "AB":
        return 0.32 * x / math.sqrt(1 + 0.0004 * x), 0.24 * x * math.sqrt(1 + 0.001 * x)
    if cls == "C":
        return 0.22 * x / math.sqrt(1 + 0.0004 * x), 0.20 * x
    if cls == "D":
        return 0.16 * x / math.sqrt(1 + 0.0004 * x), 0.14 * x / math.sqrt(1 + 0.0003 * x)
    return 0.11 * x / math.sqrt(1 + 0.0004 * x), 0.08 * x / math.sqrt(1 + 0.0015 * x)


MIXING_M = {"A": 1500, "B": 1200, "C": 1000, "D": 800, "E": 300, "F": 150}
WIND_EXP = {"A": 0.15, "B": 0.15, "C": 0.20, "D": 0.25, "E": 0.30, "F": 0.30}


def emission_ug_s(burn_kg_h: float) -> float:
    return burn_kg_h * PM25_EF_G_PER_KG * 1e6 / 3600


def concentration(dx_east: float, dy_north: float, wind_from_deg: float, wind10: float,
                  cls: str, q_ug_s: float, h: float = SOURCE_HEIGHT_M,
                  r0: float = SOURCE_RADIUS_M, z: float = 1.5) -> float:
    """Ground-level concentration at offset (dx, dy) metres from the source."""
    to = math.radians((wind_from_deg + 180) % 360)          # direction smoke travels
    ux, uy = math.sin(to), math.cos(to)
    x = dx_east * ux + dy_north * uy + r0                    # downwind, from upwind edge
    if x <= 1:
        return 0.0
    y = -dx_east * uy + dy_north * ux                        # crosswind
    u = max(wind10 * (h / 10) ** WIND_EXP[cls], 0.8)
    sy, sz = sigmas(x, cls)
    sy = math.hypot(sy, r0 / 2.15)
    sz = math.hypot(sz, 2.0)
    L = MIXING_M[cls]
    cross = math.exp(-y * y / (2 * sy * sy))
    if sz > 0.8 * L:                                         # well mixed under the lid
        return q_ug_s * cross / (math.sqrt(2 * math.pi) * u * sy * L)
    vert = math.exp(-(z - h) ** 2 / (2 * sz * sz)) + math.exp(-(z + h) ** 2 / (2 * sz * sz))
    return q_ug_s * cross * vert / (2 * math.pi * u * sy * sz)


def concentration_grid(dx, dy, wind_from_deg: float, wind10: float, cls: str, q_ug_s: float,
                       h: float = SOURCE_HEIGHT_M, r0: float = SOURCE_RADIUS_M, z: float = 1.5):
    """concentration() for numpy arrays of offsets. Keep the two identical."""
    to = math.radians((wind_from_deg + 180) % 360)
    ux, uy = math.sin(to), math.cos(to)
    x = dx * ux + dy * uy + r0
    out = np.zeros(len(x))
    on = x > 1
    x, y = x[on], (-dx * uy + dy * ux)[on]
    u = max(wind10 * (h / 10) ** WIND_EXP[cls], 0.8)
    if cls in "AB":
        sy, sz = 0.32 * x / np.sqrt(1 + 0.0004 * x), 0.24 * x * np.sqrt(1 + 0.001 * x)
    elif cls == "C":
        sy, sz = 0.22 * x / np.sqrt(1 + 0.0004 * x), 0.20 * x
    elif cls == "D":
        sy, sz = 0.16 * x / np.sqrt(1 + 0.0004 * x), 0.14 * x / np.sqrt(1 + 0.0003 * x)
    else:
        sy, sz = 0.11 * x / np.sqrt(1 + 0.0004 * x), 0.08 * x / np.sqrt(1 + 0.0015 * x)
    sy, sz, L = np.hypot(sy, r0 / 2.15), np.hypot(sz, 2.0), MIXING_M[cls]
    cross = np.exp(-y * y / (2 * sy * sy))
    vert = np.exp(-(z - h) ** 2 / (2 * sz * sz)) + np.exp(-(z + h) ** 2 / (2 * sz * sz))
    out[on] = np.where(sz > 0.8 * L, q_ug_s * cross / (math.sqrt(2 * math.pi) * u * sy * L),
                       q_ug_s * cross * vert / (2 * math.pi * u * sy * sz))
    return out


def band(c: float) -> str:
    return next(name for top, name in PM25_BANDS if c <= top)


def offset_m(lat: float, lon: float) -> tuple[float, float]:
    dy = (lat - SITE["lat"]) * 111_320
    dx = (lon - SITE["lon"]) * 111_320 * math.cos(math.radians(SITE["lat"]))
    return dx, dy


def exposure(hourly: pd.DataFrame, scenario: str = "surface") -> pd.DataFrame:
    q = emission_ug_s(BURN_RATES[scenario])
    rows = []
    for _, w in hourly.iterrows():
        cls = stability(w["wind_speed_10m"], w.get("shortwave_radiation", 0), w.get("cloud_cover", 0))
        for n in NEIGHBOURHOODS:
            dx, dy = offset_m(n["lat"], n["lon"])
            c = concentration(dx, dy, w["wind_direction_10m"], w["wind_speed_10m"], cls, q)
            rows.append({"time": w["time"], "place": n["name"], "stability": cls,
                         "pm25": round(c, 1), "band": band(c)})
    return pd.DataFrame(rows)


def main():
    fc = pd.read_csv(DATA / "forecast_hourly.csv", parse_dates=["time"])
    ex = exposure(fc)
    ex.to_csv(DATA / "exposure_forecast.csv", index=False)
    worst = (ex.groupby("place")["pm25"].agg(["max", lambda s: (s > 35.4).sum()])
               .rename(columns={"max": "peak_ug_m3", "<lambda_0>": "hours_over_35"}))
    print("If a surface fire burned all week (ug/m3 PM2.5 added by the smoke):")
    print(worst.sort_values("peak_ug_m3", ascending=False).to_string())


if __name__ == "__main__":
    main()
