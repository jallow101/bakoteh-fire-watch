"""Hourly weather for the dumpsite from Open-Meteo (free, no key).

    python -m pipeline.fetch_weather --history   # reanalysis since HISTORY_START
    python -m pipeline.fetch_weather             # update recent days + 7-day forecast

Outputs data/weather_hourly.csv (past) and data/forecast_hourly.csv (next 7 days).
All times are UTC, which is also Gambian local time.
"""
from __future__ import annotations

import argparse
import time
from datetime import date, timedelta

import pandas as pd
import requests

from .config import DATA, HISTORY_START, SITE

VARS = ["temperature_2m", "relative_humidity_2m", "precipitation", "wind_speed_10m",
        "wind_direction_10m", "wind_gusts_10m", "cloud_cover", "shortwave_radiation"]
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
PAST = DATA / "weather_hourly.csv"
FUTURE = DATA / "forecast_hourly.csv"


def _call(url: str, **params) -> pd.DataFrame:
    base = {"latitude": SITE["lat"], "longitude": SITE["lon"], "hourly": ",".join(VARS),
            "wind_speed_unit": "ms", "timezone": "GMT"}
    for attempt in range(5):
        try:
            r = requests.get(url, params={**base, **params}, timeout=120)
            if r.status_code != 429 and r.status_code < 500:
                break
            problem = f"HTTP {r.status_code}: {r.text[:200]}"
        except requests.RequestException as e:      # dropped connection, timeout
            problem = f"{type(e).__name__}: {e}"
        print(f"  Open-Meteo retry {attempt + 1}: {problem}", flush=True)
        time.sleep(15 * (attempt + 1))
    else:
        raise RuntimeError(f"Open-Meteo failed repeatedly: {problem}")
    if not r.ok:
        raise RuntimeError(f"Open-Meteo HTTP {r.status_code}: {r.text[:300]}")
    h = r.json()["hourly"]
    df = pd.DataFrame(h).rename(columns={"time": "time"})
    df["time"] = pd.to_datetime(df["time"])
    return df


def history(start: date, end: date) -> pd.DataFrame:
    parts, d = [], start
    while d <= end:
        e = min(date(d.year, 12, 31), end)
        parts.append(_call(ARCHIVE, start_date=d.isoformat(), end_date=e.isoformat()))
        print(f"  weather {d.year}")
        d = e + timedelta(days=1)
    return pd.concat(parts, ignore_index=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", action="store_true")
    args = ap.parse_args()
    today = date.today()

    if args.history or not PAST.exists():
        past = history(date.fromisoformat(HISTORY_START), today - timedelta(days=1))
    else:
        old = pd.read_csv(PAST, parse_dates=["time"])
        # The forecast endpoint also serves the recent past (past_days), which
        # fills the few days the reanalysis archive lags behind.
        recent = _call(FORECAST, past_days=14, forecast_days=1)
        recent = recent[recent["time"] < pd.Timestamp(today)]
        past = pd.concat([old, recent]).drop_duplicates("time", keep="last")
    past = past.dropna(subset=["temperature_2m"]).sort_values("time")
    past.to_csv(PAST, index=False)

    fut = _call(FORECAST, forecast_days=7)
    fut = fut[fut["time"] >= pd.Timestamp(today)]
    fut.to_csv(FUTURE, index=False)
    print(f"weather: {len(past)} past hours, {len(fut)} forecast hours")


if __name__ == "__main__":
    main()
