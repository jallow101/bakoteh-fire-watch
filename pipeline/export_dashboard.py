"""Bundle pipeline outputs into docs/data.js for the dashboard.

    python -m pipeline.export_dashboard [--sample]
"""
from __future__ import annotations

import argparse
import ast
import json
from datetime import datetime, timezone

import pandas as pd

from .config import (BURN_RATES, DATA, DOCS, NEIGHBOURHOODS, PM25_BANDS, PM25_EF_G_PER_KG,
                     SITE, SITE_MATCH_RADIUS_M, SOURCE_HEIGHT_M, SOURCE_RADIUS_M)


def _read(name, **kw):
    p = DATA / name
    return pd.read_csv(p, **kw) if p.exists() else pd.DataFrame()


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
        rng = pd.period_range(fires["acq_date"].min(), fires["acq_date"].max(), freq="M").astype(str)
        monthly = [{"m": m, "days": int(days.get(m, 0))} for m in rng]

    site_points = []
    if len(fires):
        sp = fires[fires["at_site"].astype(bool)]
        site_points = [[round(a, 5), round(b, 5), d.strftime("%Y-%m-%d")]
                       for a, b, d in zip(sp["latitude"], sp["longitude"], sp["acq_date"])]

    ev = _read("evidence_register.csv")
    evidence = []
    if len(ev):
        ev = ev.astype(object).where(ev.notna(), None)
        for r in ev.to_dict("records"):
            if r.get("after_bounds"):
                r["after_bounds"] = json.loads(r["after_bounds"])
            evidence.append(r)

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

    bundle = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "sample": args.sample,
        "site": SITE, "match_radius_m": SITE_MATCH_RADIUS_M,
        "neighbourhoods": NEIGHBOURHOODS,
        "smoke": {"ef_g_per_kg": PM25_EF_G_PER_KG, "burn_rates": BURN_RATES,
                  "height_m": SOURCE_HEIGHT_M, "radius_m": SOURCE_RADIUS_M,
                  "bands": [[t if t != float("inf") else 1e9, n] for t, n in PM25_BANDS]},
        "fires": recent,
        "monthly": monthly,
        "risk": risk.to_dict("records") if len(risk) else [],
        "model": json.loads(metrics_p.read_text()) if metrics_p.exists() else None,
        "burn_scar": json.loads(scar_p.read_text()) if scar_p.exists() else None,
        "s2": s2.tail(40).to_dict("records") if len(s2) else [],
        "hourly": hourly,
        "site_points": site_points,
        "evidence": evidence,
    }
    DOCS.mkdir(exist_ok=True)
    (DOCS / "data.js").write_text("window.BAKOTEH = " + json.dumps(bundle, default=str) + ";\n")
    print(f"docs/data.js: {len(recent)} fires, {len(bundle['risk'])} risk days")


if __name__ == "__main__":
    main()
