"""Generate SYNTHETIC weather and fire data so the whole pipeline and the
dashboard can be tried before you have a FIRMS key. Nothing here is real.

    python -m pipeline.make_sample_data
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from .config import DATA, SITE

rng = np.random.default_rng(7)


def weather(start: date, end: date) -> pd.DataFrame:
    t = pd.date_range(start, end + timedelta(days=1), freq="h", inclusive="left")
    doy, hr = t.dayofyear.values, t.hour.values
    wet = np.exp(-((doy - 225) / 38.0) ** 2)                # rainy season Jul-Oct
    harm = np.exp(-((((doy + 365 - 20) % 365) - 0) / 60.0) ** 2)  # Harmattan peak ~Jan
    diurnal = np.sin((hr - 8) / 24 * 2 * np.pi)
    temp = 27 + 3 * (1 - wet) + 4 * diurnal + rng.normal(0, 1, len(t))
    rh = np.clip(60 + 25 * wet - 25 * harm - 15 * diurnal + rng.normal(0, 6, len(t)), 8, 100)
    rain = np.where(rng.random(len(t)) < 0.05 * wet, rng.gamma(1.2, 4, len(t)), 0.0)
    # NE Harmattan in the dry season, NW sea breeze in the afternoon, SW monsoon when wet
    base = np.where(wet > 0.4, 230, np.where(harm > 0.3, 45, 330))
    wdir = (base + np.where((hr > 12) & (hr < 19) & (wet < 0.4), -40, 0) + rng.normal(0, 25, len(t))) % 360
    ws = np.clip(3 + 1.5 * diurnal + 1.2 * harm + rng.gamma(2, 0.5, len(t)), 0.3, 14)
    sw = np.clip(900 * np.sin((hr - 6) / 12 * np.pi), 0, None) * (1 - 0.5 * wet)
    return pd.DataFrame({"time": t, "temperature_2m": temp.round(1), "relative_humidity_2m": rh.round(),
                         "precipitation": rain.round(1), "wind_speed_10m": ws.round(1),
                         "wind_direction_10m": wdir.round(), "wind_gusts_10m": (ws * 1.6).round(1),
                         "cloud_cover": np.clip(70 * wet + rng.normal(15, 15, len(t)), 0, 100).round(),
                         "shortwave_radiation": sw.round()})


def fires(w: pd.DataFrame) -> pd.DataFrame:
    d = w.set_index("time").resample("D").agg({"relative_humidity_2m": "min", "precipitation": "sum",
                                               "wind_speed_10m": "max"})
    dry = (d["precipitation"].rolling(20, min_periods=1).sum() < 2).astype(float)
    rows, prev = [], 0
    for day, r in d.iterrows():
        z = -4.2 + 2.2 * dry[day] + 0.04 * (40 - r.relative_humidity_2m) + 0.15 * r.wind_speed_10m + 1.6 * prev
        prev = int(rng.random() < 1 / (1 + np.exp(-z)))
        if prev:
            for _ in range(rng.integers(1, 4)):
                rows.append({"latitude": SITE["lat"] + rng.normal(0, 0.0015),
                             "longitude": SITE["lon"] + rng.normal(0, 0.0015),
                             "acq_date": day.strftime("%Y-%m-%d"), "acq_time": rng.choice(["0130", "0215", "1320", "1405"]),
                             "satellite": rng.choice(["N", "N20", "N21"]), "source": "SAMPLE",
                             "brightness": round(rng.normal(330, 8), 1), "frp": round(rng.gamma(2, 2.5), 1),
                             "confidence": rng.choice(["nominal", "high", "low"], p=[.6, .25, .15]),
                             "daynight": "D", "dist_m": 0.0, "at_site": True})
    # a few unrelated regional fires for context
    for day in rng.choice(d.index[dry.values > 0], 60):
        rows.append({"latitude": SITE["lat"] + rng.uniform(-0.05, 0.05), "longitude": SITE["lon"] + rng.uniform(-0.09, 0.09),
                     "acq_date": pd.Timestamp(day).strftime("%Y-%m-%d"), "acq_time": "1320", "satellite": "N20", "source": "SAMPLE",
                     "brightness": 325.0, "frp": 3.0, "confidence": "nominal", "daynight": "D",
                     "dist_m": 5000.0, "at_site": False})
    f = pd.DataFrame(rows)
    from .fetch_fires import haversine_m
    f["dist_m"] = [haversine_m(SITE["lat"], SITE["lon"], a, b) for a, b in zip(f.latitude, f.longitude)]
    f["at_site"] = f["dist_m"] <= 750
    f["fence_m"] = f["dist_m"]
    return f.sort_values(["acq_date", "acq_time"])


def sample_evidence(f: pd.DataFrame, n_days: int = 40):
    """Fake evidence images so the evidence viewer can be tried. Clearly watermarked."""
    import json, math
    from PIL import Image, ImageDraw, ImageFilter
    from .config import DOCS
    from .evidence import CHIP_HALF_M, REGISTER
    out = DOCS / "evidence" / "sample"
    out.mkdir(parents=True, exist_ok=True)
    dlat = CHIP_HALF_M / 111320
    dlon = CHIP_HALF_M / (111320 * math.cos(math.radians(SITE["lat"])))
    bounds = [[SITE["lat"] - dlat, SITE["lon"] - dlon], [SITE["lat"] + dlat, SITE["lon"] + dlon]]

    def chip(path, kind, seed):
        g = np.random.default_rng(seed)
        base = g.normal(0, 1, (90, 90, 3))
        if kind == "swir":
            col = np.array([150, 110, 120]); img = col + base * 25
        elif kind == "daily":
            col = np.array([90, 120, 80]); img = col + base * 20
        else:
            col = np.array([150, 130, 105]); img = col + base * 22
        im = Image.fromarray(np.clip(img, 0, 255).astype("uint8")).resize((540, 540), Image.BILINEAR)
        im = im.filter(ImageFilter.GaussianBlur(4)); d = ImageDraw.Draw(im)
        d.ellipse([200, 200, 340, 340], fill=(120, 115, 110) if kind != "swir" else (70, 60, 60))
        if kind == "swir":
            for _ in range(g.integers(2, 7)):
                x, y = g.integers(220, 320, 2); d.rectangle([x, y, x + 8, y + 8], fill=(255, 255, 0))
        if kind == "daily":
            d.polygon([(270, 270), (120, 520), (230, 540)], fill=(200, 200, 205))
        d.rectangle([0, 0, 540, 24], fill=(0, 0, 0))
        d.text((6, 6), f"SAMPLE IMAGE - NOT REAL - {kind}", fill=(255, 210, 80))
        im.save(path, quality=75)

    site = f[f["at_site"]]
    days = sorted(site["acq_date"].unique(), reverse=True)[:n_days]
    rows = []
    for i, day in enumerate(days):
        dp = site[site["acq_date"] == day]
        for kind in ("before", "after", "swir", "daily"):
            chip(out / f"{day}_{kind}.jpg", kind, i * 10 + len(kind))
        t = ["A", "B", "C", "D"][i % 4]
        rows.append({"date": day, "detections": len(dp), "max_frp": dp["frp"].max(),
                     "times": " ".join(sorted(set(dp["acq_time"]))), "satellites": " ".join(sorted(set(dp["satellite"]))),
                     "tier": t, "evidence": {"A": "Sentinel-2 saw 4 flaming pixels (sample)", "B": "New burn scar (dNBR 0.14) (sample)",
                                             "C": f"{len(dp)} satellite fire detections (sample)", "D": "Single satellite detection (sample)"}[t],
                     "before_date": day, "before_true": f"evidence/sample/{day}_before.jpg",
                     "after_date": day, "after_true": f"evidence/sample/{day}_after.jpg",
                     "after_swir": f"evidence/sample/{day}_swir.jpg", "after_bounds": json.dumps(bounds),
                     "hot_px": 4 if t == "A" else 0, "dnbr": 0.14 if t == "B" else 0.02,
                     "daily": f"evidence/sample/{day}_daily.jpg"})
    pd.DataFrame(rows).to_csv(REGISTER, index=False)


def main():
    today = date.today()
    w = weather(date(2019, 1, 1), today + timedelta(days=6))
    past, fut = w[w.time < pd.Timestamp(today)], w[w.time >= pd.Timestamp(today)]
    past.to_csv(DATA / "weather_hourly.csv", index=False)
    fut.to_csv(DATA / "forecast_hourly.csv", index=False)
    f = fires(past)
    f.to_csv(DATA / "fires.csv", index=False)
    sample_evidence(f)
    print(f"SAMPLE data: {len(past)} weather hours, {len(f)} fake detections")


if __name__ == "__main__":
    main()
