"""Bundle pipeline outputs into docs/data.js for the dashboard.

    python -m pipeline.export_dashboard [--sample]
"""
from __future__ import annotations

import argparse
import ast
import json
import shutil
from datetime import datetime, timezone

import pandas as pd

from . import meteosat
from .config import (BURN_RATES, DATA, DNBR_BURN, DOCS, FENCE, FIRMS_BBOX, HEAVY_FRP_MW, HEAVY_PASSES, HISTORY_START, HOT_B12_MIN,
                     HOT_RATIO, NEIGHBOURHOODS, POP_YEAR, PM25_BANDS, PM25_EF_G_PER_KG,
                     SITE, SITE_MATCH_M, SOURCE_HEIGHT_M, SOURCE_RADIUS_M)


def _read(name, **kw):
    p = DATA / name
    return pd.read_csv(p, **kw) if p.exists() else pd.DataFrame()


# Files offered on docs/methods.html: (file, one row per, column descriptions)
DOWNLOADS = [
    ("fires.csv", "satellite detection in the area", {
        "acq_date, acq_time": "date and GMT time (HHMM)", "latitude, longitude": "centre of the detection",
        "satellite, source": "satellite and FIRMS product", "frp": "fire radiative power, MW",
        "confidence": "low, nominal or high", "dist_m, fence_m": "metres to the centre of the dumpsite, and to its fence (0 inside)", "at_site": "counted as a dumpsite fire"}),
    ("evidence_register.csv", "fire day", {
        "tier": "evidence grade A to D (N: reported by people only)", "detections, max_frp": "number and strongest fire power, MW",
        "before_date, after_date": "dates of the Sentinel-2 images", "hot_px": "burning 20 m pixels in the after image",
        "dnbr": "fall in burn ratio between the two images", "night_warmer_c": "how much warmer the dump was than the land around it, in the night heat image (degrees C)"}),
    ("meteosat_frp.csv", "Meteosat alert (one pixel, one time)", {
        "time": "GMT time the satellite scanned the dump", "latitude, longitude": "centre of the 1 km pixel", "frp, frp_error": "fire power and its uncertainty, MW",
        "confidence": "0 to 100; the site uses 30 and above", "fence_m": "metres from the pixel's centre to the fence"}),
    ("smoke_days.csv", "fire day", {
        "passes": "separate satellite passes that saw fire", "heavy": "heavy smoke likely (estimate)",
        "people_peak, people_peak_hour": "residents above 35 ug/m3 in the worst hour, and which hour (modelled)",
        "people_median": "the same for the middle hour of the day", "downwind": "hours and peak PM2.5 by neighbourhood (modelled)"}),
    ("people_forecast.csv", "forecast hour", {
        "smoulder, surface, major": "residents above 35 ug/m3 if the dump burned at that rate (modelled)"}),
    ("risk_forecast.csv", "forecast day", {"p": "chance that a satellite detects a fire", "drivers": "main weather reasons"}),
    ("known_fires.csv", "fire reported by people", {"date_basis": "stated in the report, or worked out from it", "source, url, note": "where it was reported"}),
    ("validation.csv", "reviewed day", {"fire, smoke": "reviewer's answer: yes, no or unsure", "note": "reviewer's note"}),
]
DRY_BINS = [(0, 0, "0"), (1, 3, "1-3"), (4, 7, "4-7"), (8, 14, "8-14"), (15, 30, "15-30"),
            (31, 60, "31-60"), (61, 120, "61-120"), (121, 999, "over 120")]


def dry_spell() -> list[dict]:
    """Fire days by days since rain, counted up to the evening before."""
    t = _read("daily_table.csv")
    if not len(t):
        return []
    dsr = t["days_since_rain"].shift(1)
    return [{"label": lab.replace("-", "\u2013"), "days": int(k.sum()), "fire": int(t.loc[k, "fire"].sum())}
            for lo, hi, lab in DRY_BINS for k in [dsr.between(lo, hi)]]


def downloads() -> list[dict]:
    out = []
    (DOCS / "data").mkdir(exist_ok=True)
    for name, per, cols in DOWNLOADS:
        if (DATA / name).exists():
            shutil.copyfile(DATA / name, DOCS / "data" / name)
            out.append({"file": name, "per": per, "cols": list(cols.items()), "rows": len(_read(name))})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true", help="mark the bundle as sample data")
    args = ap.parse_args()

    fires = _read("fires.csv", dtype={"acq_time": str})
    recent, monthly = [], []
    if len(fires):
        fires["acq_date"] = pd.to_datetime(fires["acq_date"])
        cut = fires["acq_date"].max() - pd.Timedelta(days=365)
        r = fires[fires["acq_date"] >= cut]
        recent = [{"lat": round(a.latitude, 5), "lon": round(a.longitude, 5),
                   "date": a.acq_date.strftime("%Y-%m-%d"), "time": a.acq_time,
                   "frp": round(float(a.frp), 1) if pd.notna(a.frp) else None,
                   "conf": a.confidence, "sat": a.satellite, "site": bool(a.at_site)}
                  for a in r.itertuples()]
        site = fires[fires["at_site"].astype(bool)].copy()
        site["m"] = site["acq_date"].dt.strftime("%Y-%m")
        days = site.groupby("m")["acq_date"].nunique()
        rng = pd.period_range(HISTORY_START, pd.Timestamp.now(), freq="M").astype(str)
        monthly = [{"m": m, "days": int(days.get(m, 0))} for m in rng]

    site_points, near = [], []
    if len(fires):
        sp = fires[fires["at_site"].astype(bool)]
        site_points = [[round(a, 5), round(b, 5), d.strftime("%Y-%m-%d"), s]
                       for a, b, d, s in zip(sp["latitude"], sp["longitude"], sp["acq_date"], sp["satellite"])]

        k = fires[fires["dist_m"] <= 3500]                   # lets the settings page recount as the fence is moved
        near = [[round(a, 5), round(b, 5), d.strftime("%Y-%m-%d")]
                for a, b, d in zip(k["latitude"], k["longitude"], k["acq_date"])]

    ev = _read("evidence_register.csv")
    evidence = []
    if len(ev):
        ev = ev.astype(object).where(ev.notna(), None)
        for r in ev.to_dict("records"):
            if r.get("after_bounds"):
                r["after_bounds"] = json.loads(r["after_bounds"])
            if r.get("hot_px") is not None:
                r["hot_px"] = int(r["hot_px"])          # CSV gaps turn counts into floats
            if r.get("max_frp") is not None:
                r["max_frp"] = round(float(r["max_frp"]), 1)
            evidence.append(r)

    # Every 20 m pixel where Sentinel-2 saw flames: the only data that shows where inside the fence it burns
    scenes_p = DATA / "evidence_scenes.json"
    scenes = json.loads(scenes_p.read_text())["scenes"].values() if scenes_p.exists() else []
    flames = [{"date": m["date"], "px": m["flames"]} for m in scenes if m.get("flames")]
    flames.sort(key=lambda f: f["date"])

    smoke = _read("smoke_days.csv")
    if len(smoke):
        smoke["downwind"] = smoke["downwind"].map(json.loads)
    known = _read("known_fires.csv").fillna("")
    # Reviews downloaded from docs/review.html and saved as data/validation.csv
    reviews = _read("validation.csv", dtype=str).fillna("")

    last_fire = None
    if len(fires) and fires["at_site"].astype(bool).any():
        last_fire = fires.loc[fires["at_site"].astype(bool), "acq_date"].max().strftime("%Y-%m-%d")

    risk = _read("risk_forecast.csv")
    if len(risk):
        risk["drivers"] = risk["drivers"].map(lambda s: ast.literal_eval(s) if isinstance(s, str) else s)
    metrics_p = DATA / "risk_metrics.json"
    scar_p = DATA / "burn_scar_latest.geojson"
    s2 = _read("s2_timeseries.csv")
    fc = _read("forecast_hourly.csv")
    hourly = []
    if len(fc):   # fallback for the dashboard when it can't reach Open-Meteo live
        hourly = [{"t": str(r.time)[:16].replace(" ", "T"), "ws": r.wind_speed_10m,
                   "wd": r.wind_direction_10m, "sw": r.shortwave_radiation, "cc": r.cloud_cover,
                   "temp": r.temperature_2m, "rh": r.relative_humidity_2m}
                  for r in fc.itertuples()]

    met = None
    if meteosat.STATE.exists() and not args.sample:
        met = {**json.loads(meteosat.STATE.read_text()), "events": meteosat.events(meteosat.load())}
        for e in met["events"]:                              # only pictures that were saved
            e["frames"] = [f for f in e["frames"] if (DOCS / f["src"]).exists()]

    bundle = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "sample": args.sample,
        "site": {**SITE, "fence": FENCE}, "match_m": SITE_MATCH_M,
        "settings": json.loads((DATA / "site.json").read_text(encoding="utf-8")), "flames": flames, "meteosat": met,
        "neighbourhoods": NEIGHBOURHOODS,
        "smoke": {"ef_g_per_kg": PM25_EF_G_PER_KG, "burn_rates": BURN_RATES,
                  "height_m": SOURCE_HEIGHT_M, "radius_m": SOURCE_RADIUS_M,
                  "bands": [[t if t != float("inf") else 1e9, n] for t, n in PM25_BANDS]},
        "fires": recent,
        "monthly": monthly,
        "history_start": HISTORY_START, "last_fire": last_fire,
        "dry_spell": dry_spell(),
        "downloads": [] if args.sample else downloads(),
        "rules": {"hot_b12": HOT_B12_MIN, "hot_ratio": HOT_RATIO, "dnbr": DNBR_BURN, "pop_year": POP_YEAR,
                  "heavy_passes": HEAVY_PASSES, "heavy_frp": HEAVY_FRP_MW},
        "risk": risk.to_dict("records") if len(risk) else [],
        "model": json.loads(metrics_p.read_text()) if metrics_p.exists() else None,
        "burn_scar": json.loads(scar_p.read_text()) if scar_p.exists() else None,
        "s2": s2.tail(40).to_dict("records") if len(s2) else [],
        "hourly": hourly,
        "site_points": site_points, "near": near, "bbox": FIRMS_BBOX,
        "evidence": evidence,
        "heavy_rule": {"passes": HEAVY_PASSES, "frp": HEAVY_FRP_MW},
        "smoke_days": smoke.to_dict("records"),
        "known_fires": known.to_dict("records"),
        "reviews": reviews.to_dict("records"),
    }
    DOCS.mkdir(exist_ok=True)
    (DOCS / "data.js").write_text("window.BAKOTEH = " + json.dumps(bundle, default=str) + ";\n")
    print(f"docs/data.js: {len(recent)} fires, {len(bundle['risk'])} risk days")


if __name__ == "__main__":
    main()
