"""Which fire days were probably heavy-smoke days, and who was downwind.

    python -m pipeline.smoke_days      # writes data/smoke_days.csv

Satellites see heat, not smoke, so this is an estimate for people to confirm or
reject on docs/review.html. A fire day counts as "heavy smoke likely" when the
fire was both lasting and strong: seen on at least HEAVY_PASSES separate
overpasses, with a peak fire radiative power of at least HEAVY_FRP_MW.

Who was downwind comes from the plume model with that day's real hourly wind and
the "surface" burn rate, and people in that smoke from WorldPop, so hours are comparable between days, not measurements.
"""
from __future__ import annotations

import json

import pandas as pd

from .config import BURN_RATES, DATA, HEAVY_FRP_MW, HEAVY_PASSES, NEIGHBOURHOODS
from .population import load_grid, people_by_hour
from .plume import concentration, emission_ug_s, offset_m, stability

OUT = DATA / "smoke_days.csv"
UNHEALTHY = 35.4


def passes(times) -> int:
    """Overpasses, counting satellites within 20 minutes of each other once."""
    n, last = 0, None
    for t in sorted({int(t[:2]) * 60 + int(t[2:]) for t in times}):
        if last is None or t - last > 20:
            n += 1
        last = t
    return n


def downwind(hours: pd.DataFrame) -> list[dict]:
    q, out = emission_ug_s(BURN_RATES["surface"]), []
    for p in NEIGHBOURHOODS:
        dx, dy = offset_m(p["lat"], p["lon"])
        c = [concentration(dx, dy, w.wind_direction_10m, w.wind_speed_10m,
                           stability(w.wind_speed_10m, w.shortwave_radiation, w.cloud_cover), q)
             for w in hours.itertuples()]
        n = sum(v > UNHEALTHY for v in c)
        if n:
            out.append({"name": p["name"], "hours": n, "peak": round(max(c))})
    return sorted(out, key=lambda r: (-r["hours"], -r["peak"]))


def main():
    fires = pd.read_csv(DATA / "fires.csv", dtype={"acq_time": str})
    site = fires[fires["at_site"].astype(bool)]
    wx = pd.read_csv(DATA / "weather_hourly.csv", parse_dates=["time"])
    by_day = dict(tuple(wx.groupby(wx["time"].dt.strftime("%Y-%m-%d"))))
    known = pd.read_csv(DATA / "known_fires.csv")["date"] if (DATA / "known_fires.csv").exists() else []
    grid = load_grid()
    rows = []
    for day in sorted(set(site["acq_date"]) | set(known)):
        d = site[site["acq_date"] == day]
        n, frp = passes(d["acq_time"]), float(d["frp"].max()) if len(d) else 0.0
        people = people_by_hour(by_day[day], grid) if day in by_day else None
        rows.append({"date": day, "passes": n, "max_frp": round(frp, 1),
                     "people_peak": None if people is None else int(people.max()),
                     "people_peak_hour": None if people is None else int(by_day[day]["time"].dt.hour.iloc[people.argmax()]),
                     "people_median": None if people is None else int(sorted(people)[len(people) // 2]),
                     "heavy": n >= HEAVY_PASSES and frp >= HEAVY_FRP_MW,
                     "downwind": json.dumps(downwind(by_day[day]) if day in by_day else [])})
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False)
    print(f"{len(out)} days, {int(out['heavy'].sum())} likely heavy smoke")


if __name__ == "__main__":
    main()
