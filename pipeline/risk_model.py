"""Burn-risk model: probability that satellites detect a fire at the dumpsite
on a given day.

    python -m pipeline.risk_model          # train + score the 7-day forecast

Trains a gradient-boosted classifier with a strictly time-ordered
validation (train on earlier years, test on the most recent year), so the
reported skill is what you would have got forecasting unseen days.
If there are too few fire days to learn from, it falls back to a
transparent weather heuristic and says so in the output.
"""
from __future__ import annotations

import json

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import TimeSeriesSplit

from .config import DATA
from .features import FEATURES, build_forecast_table, build_training_table

MODEL = DATA / "risk_model.joblib"
METRICS = DATA / "risk_metrics.json"
FORECAST = DATA / "risk_forecast.csv"
MIN_POSITIVES = 25


def heuristic(df: pd.DataFrame) -> np.ndarray:
    """Dryness + heat + wind + recent activity, squashed to 0-1.

    Weights are hand-set from fire-weather reasoning, not fitted."""
    z = (-3.2
         + 0.035 * np.clip(df["days_since_rain"], 0, 120)
         + 0.030 * np.clip(45 - df["rh_min"], 0, 45)
         + 0.050 * np.clip(df["tmax"] - 30, 0, 12)
         + 0.180 * np.clip(df["wind_max"] - 3, 0, 8)
         + 0.500 * df["harmattan"]
         + 1.200 * df["fire_lag1"]
         + 0.080 * np.clip(df["fires_7d"], 0, 7)
         - 0.020 * np.clip(df["rain_7d"], 0, 60))
    return 1 / (1 + np.exp(-z))


def drivers(row: pd.Series) -> list[str]:
    out = []
    if row["days_since_rain"] >= 30:
        out.append(f"{int(row['days_since_rain'])} days since rain")
    if row["rh_min"] < 30:
        out.append(f"very dry air (RH {row['rh_min']:.0f}%)")
    if row["harmattan"]:
        out.append("Harmattan wind")
    if row["wind_max"] >= 6:
        out.append(f"strong wind {row['wind_max']:.0f} m/s")
    if row["tmax"] >= 34:
        out.append(f"hot ({row['tmax']:.0f}°C)")
    if row["fire_lag1"]:
        out.append("fire detected yesterday")
    elif row["fires_7d"] >= 2:
        out.append(f"{int(row['fires_7d'])} fire days this week")
    if row["rain"] >= 5:
        out.append(f"rain forecast ({row['rain']:.0f} mm)")
    return out[:3]


def train(table: pd.DataFrame) -> dict:
    t = table.dropna(subset=FEATURES)
    pos = int(t["fire"].sum())
    info = {"days": len(t), "fire_days": pos, "base_rate": round(t["fire"].mean(), 4)}
    if pos < MIN_POSITIVES:
        info.update(kind="heuristic", reason=f"only {pos} fire days in history (need {MIN_POSITIVES})")
        return info

    last_year = t.index.max().year
    tr, te = t[t.index.year < last_year], t[t.index.year == last_year]
    if tr["fire"].sum() < MIN_POSITIVES // 2 or te["fire"].sum() < 3:
        tr, te = t.iloc[: int(len(t) * 0.8)], t.iloc[int(len(t) * 0.8):]

    def make():
        base = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=300,
                                              l2_regularization=1.0, class_weight="balanced",
                                              random_state=0)
        return CalibratedClassifierCV(base, method="isotonic", cv=TimeSeriesSplit(3))

    m = make().fit(tr[FEATURES], tr["fire"])
    p = m.predict_proba(te[FEATURES])[:, 1]
    hp = heuristic(te)
    y = te["fire"]
    info.update(
        kind="model",
        test_period=f"{te.index.min():%Y-%m-%d} to {te.index.max():%Y-%m-%d}",
        test_fire_days=int(y.sum()),
        roc_auc=round(roc_auc_score(y, p), 3) if y.nunique() > 1 else None,
        pr_auc=round(average_precision_score(y, p), 3) if y.nunique() > 1 else None,
        brier=round(brier_score_loss(y, p), 4),
        heuristic_roc_auc=round(roc_auc_score(y, hp), 3) if y.nunique() > 1 else None,
        test_base_rate=round(y.mean(), 4),
    )
    final = make().fit(t[FEATURES], t["fire"])     # refit on everything for live use
    joblib.dump(final, MODEL)
    return info


def score(fc: pd.DataFrame, info: dict) -> pd.DataFrame:
    if info.get("kind") == "model" and MODEL.exists():
        p = joblib.load(MODEL).predict_proba(fc[FEATURES])[:, 1]
    else:
        p = heuristic(fc)
    out = pd.DataFrame({"date": fc.index.strftime("%Y-%m-%d"), "p": np.round(p, 3)})
    out["drivers"] = [drivers(r) for _, r in fc.iterrows()]
    out["wind_from"] = fc["wind_from"].round().values
    out["wind_max"] = fc["wind_max"].round(1).values
    out["rh_min"] = fc["rh_min"].round().values
    out["tmax"] = fc["tmax"].round(1).values
    out["rain"] = fc["rain"].round(1).values
    return out


def main():
    hourly = pd.read_csv(DATA / "weather_hourly.csv", parse_dates=["time"])
    fc_h = pd.read_csv(DATA / "forecast_hourly.csv", parse_dates=["time"])
    fires_path = DATA / "fires.csv"
    fires = pd.read_csv(fires_path, dtype={"acq_time": str}) if fires_path.exists() else pd.DataFrame()

    table = build_training_table(hourly, fires)
    table.to_csv(DATA / "daily_table.csv")
    info = train(table)
    fc = build_forecast_table(hourly, fc_h, fires)
    out = score(fc, info)
    out.to_csv(FORECAST, index=False)
    METRICS.write_text(json.dumps(info, indent=2, default=str))
    print(json.dumps(info, indent=2, default=str))
    print(out[["date", "p", "drivers"]].to_string(index=False))


if __name__ == "__main__":
    main()
