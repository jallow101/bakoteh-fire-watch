"""Turn hourly weather + fire detections into one row per day.

Target `fire` = 1 if any satellite fire pixel fell on the dumpsite that day.
Features for day D use only what is known on the morning of D: the weather
forecast for D, the weather that already happened, and fires up to D-1.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FEATURES = [
    "tmax", "rh_min", "rh_mean", "wind_mean", "wind_max", "gust_max", "cloud_mean",
    "rain", "rain_7d", "rain_30d", "days_since_rain", "vpd_max",
    "harmattan", "season_sin", "season_cos",
    "fire_lag1", "fires_7d", "fires_30d", "days_since_fire",
]


def _vpd_kpa(t_c, rh):
    es = 0.6108 * np.exp(17.27 * t_c / (t_c + 237.3))
    return es * (1 - rh / 100)


def daily_weather(hourly: pd.DataFrame) -> pd.DataFrame:
    h = hourly.copy()
    h["time"] = pd.to_datetime(h["time"])
    h["date"] = h["time"].dt.normalize()
    rad = np.deg2rad(h["wind_direction_10m"])
    # wind blowing FROM direction -> u,v components for a proper circular mean
    h["u"] = -h["wind_speed_10m"] * np.sin(rad)
    h["v"] = -h["wind_speed_10m"] * np.cos(rad)
    h["vpd"] = _vpd_kpa(h["temperature_2m"], h["relative_humidity_2m"])
    g = h.groupby("date")
    d = pd.DataFrame({
        "tmax": g["temperature_2m"].max(),
        "rh_min": g["relative_humidity_2m"].min(),
        "rh_mean": g["relative_humidity_2m"].mean(),
        "wind_mean": g["wind_speed_10m"].mean(),
        "wind_max": g["wind_speed_10m"].max(),
        "gust_max": g["wind_gusts_10m"].max() if "wind_gusts_10m" in h else g["wind_speed_10m"].max(),
        "cloud_mean": g["cloud_cover"].mean() if "cloud_cover" in h else 0.0,
        "rain": g["precipitation"].sum(),
        "vpd_max": g["vpd"].max(),
        "u": g["u"].mean(), "v": g["v"].mean(),
    })
    d["wind_from"] = (np.rad2deg(np.arctan2(-d["u"], -d["v"])) + 360) % 360
    # Harmattan: dry north-easterly trade wind (from ~0-100 deg) with low humidity
    d["harmattan"] = ((d["wind_from"].between(0, 100)) & (d["rh_min"] < 40)).astype(int)
    return d.drop(columns=["u", "v"])


def add_rain_memory(d: pd.DataFrame) -> pd.DataFrame:
    d = d.sort_index().copy()
    d["rain_7d"] = d["rain"].rolling(7, min_periods=1).sum()
    d["rain_30d"] = d["rain"].rolling(30, min_periods=1).sum()
    wet = d["rain"] >= 1.0
    run, out = 60, []                      # assume dry at series start, capped
    for w in wet:
        run = 0 if w else min(run + 1, 240)
        out.append(run)
    d["days_since_rain"] = out
    doy = d.index.dayofyear
    d["season_sin"] = np.sin(2 * np.pi * doy / 365.25)
    d["season_cos"] = np.cos(2 * np.pi * doy / 365.25)
    return d


def daily_fires(fires: pd.DataFrame, index: pd.DatetimeIndex) -> pd.Series:
    f = fires[fires["at_site"].astype(bool)] if len(fires) else fires
    counts = (pd.to_datetime(f["acq_date"]).dt.normalize().value_counts()
              if len(f) else pd.Series(dtype=int))
    return counts.reindex(index, fill_value=0).astype(int)


def add_fire_memory(d: pd.DataFrame, n: pd.Series) -> pd.DataFrame:
    d = d.copy()
    d["n_fire"] = n
    d["fire"] = (n > 0).astype(int)
    prev = d["fire"].shift(1, fill_value=0)
    d["fire_lag1"] = prev
    d["fires_7d"] = prev.rolling(7, min_periods=1).sum()
    d["fires_30d"] = prev.rolling(30, min_periods=1).sum()
    run, out = 365, []
    for p in prev:
        run = 1 if p else min(run + 1, 365)
        out.append(run)
    d["days_since_fire"] = out
    return d


def build_training_table(hourly: pd.DataFrame, fires: pd.DataFrame) -> pd.DataFrame:
    d = add_rain_memory(daily_weather(hourly))
    return add_fire_memory(d, daily_fires(fires, d.index))


def build_forecast_table(past_hourly: pd.DataFrame, fc_hourly: pd.DataFrame,
                         fires: pd.DataFrame) -> pd.DataFrame:
    """Rows for the forecast days, with memory features carried from the past.

    Fire memory for future days assumes no further detections after today,
    which is the honest default (we don't know yet)."""
    allh = pd.concat([past_hourly, fc_hourly]).drop_duplicates("time", keep="last")
    d = add_rain_memory(daily_weather(allh))
    d = add_fire_memory(d, daily_fires(fires, d.index))
    fc_days = pd.to_datetime(fc_hourly["time"]).dt.normalize().unique()
    return d.loc[d.index.isin(fc_days)]
