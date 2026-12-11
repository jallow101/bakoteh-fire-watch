"""Plots for checking the real fire data by eye (needs matplotlib).

    pip install matplotlib
    python -m pipeline.sanity_check      # writes reports/*.png
"""
from __future__ import annotations

import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .config import DATA, FENCE, HISTORY_START, ROOT, SITE, SITE_MATCH_M
from .export_dashboard import dry_spell

OUT = ROOT / "reports"
INK, MUTE, FIRE, OTHER, TEAL = "#14252d", "#51636c", "#c93f1d", "#7d929b", "#0a5c66"
plt.rcParams.update({"font.family": "sans-serif", "font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": MUTE, "text.color": INK, "axes.labelcolor": INK, "xtick.color": MUTE,
                     "ytick.color": MUTE, "axes.titlelocation": "left", "axes.titleweight": "bold", "figure.dpi": 150})


def save(fig, name, note):
    fig.text(0.01, 0.01, note, fontsize=8.5, color=MUTE, va="bottom")
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(OUT / name)
    plt.close(fig)
    print("reports/" + name)


def main():
    OUT.mkdir(exist_ok=True)
    f = pd.read_csv(DATA / "fires.csv", dtype={"acq_time": str})
    f["at_site"] = f["at_site"].astype(bool)
    site = f[f["at_site"]]
    days = pd.to_datetime(pd.Series(sorted(site["acq_date"].unique())))

    # 1. fire days per month
    m = days.dt.to_period("M").value_counts()
    rng = pd.period_range(HISTORY_START, pd.Timestamp.now(), freq="M")
    fig, ax = plt.subplots(figsize=(10, 3.4))
    ax.bar(rng.to_timestamp(), m.reindex(rng, fill_value=0), width=25, color=FIRE)
    ax.axvline(pd.Timestamp("2018-04-01"), color=MUTE, lw=1, ls=":")
    ax.text(pd.Timestamp("2018-05-10"), ax.get_ylim()[1], "NOAA-20 added", fontsize=8.5, color=MUTE, va="top")
    ax.set(title=f"Fire days at the dumpsite per month ({len(days)} in total)", ylabel="Days with a detection")
    ax.yaxis.get_major_locator().set_params(integer=True)
    save(fig, "1_monthly_fire_days.png", f"A fire day has at least one FIRMS detection within {SITE_MATCH_M} m of the fence.")

    # 2. map of every detection
    k = math.cos(math.radians(SITE["lat"]))
    x, y = (f["longitude"] - SITE["lon"]) * 111.32 * k, (f["latitude"] - SITE["lat"]) * 111.32
    fig, ax = plt.subplots(1, 2, figsize=(10, 5.4), gridspec_kw={"width_ratios": [1.45, 1]})
    for a, r, s in ((ax[0], None, 10), (ax[1], 2.0, 26)):
        a.scatter(x[~f.at_site], y[~f.at_site], s=s, c=OTHER, alpha=.6, lw=0, label="Elsewhere")
        a.scatter(x[f.at_site], y[f.at_site], s=s, c=FIRE, alpha=.6, lw=0, label="Counted as dumpsite")
        edge = np.array([((lo - SITE["lon"]) * 111.32 * k, (la - SITE["lat"]) * 111.32) for la, lo in FENCE])
        a.fill(*edge.T, fill=False, color=INK, lw=1.2)
        a.set_aspect("equal")
        a.set(xlabel="km east of the dumpsite", ylabel="km north" if r is None else "")
        if r:
            a.set(xlim=(-r, r), ylim=(-r, r), title="Within 2 km")
    ax[0].set_title("All FIRMS detections since 2015")
    ax[0].legend(frameon=False, fontsize=8.5, loc="lower right")
    save(fig, "2_detection_map.png", f"Black line: the fence. A detection counts if its centre is within {SITE_MATCH_M} m of it. "
         "The tight cluster about 10.5 km away is a fixed heat source, not the dump.")

    # 3. distance distribution
    edges = np.arange(0, 3001, 125)
    h_site, _ = np.histogram(f["fence_m"], edges)
    per = sum(math.dist(p, q) for p, q in zip(edge, np.roll(edge, -1, 0))) * 1000       # fence length, m
    ring_km2 = (per * 125 + math.pi * (edges[1:] ** 2 - edges[:-1] ** 2)) / 1e6           # area of each band around it
    ring_km2[0] += SITE["area_ha"] / 100
    dens = h_site / ring_km2
    fig, ax = plt.subplots(1, 2, figsize=(10, 3.8))
    ax[0].hist(f["dist_m"] / 1000, np.arange(0, 12.1, .25), color=OTHER)
    ax[0].hist(site["dist_m"] / 1000, np.arange(0, 12.1, .25), color=FIRE)
    ax[0].set(title="Distance from the site centre", xlabel="km", ylabel="Detections")
    ax[1].bar(edges[:-1], dens, width=115, align="edge", color=[FIRE if e + 60 < SITE_MATCH_M else OTHER for e in edges[:-1]])
    ax[1].axvline(SITE_MATCH_M, color=TEAL, lw=1.5)
    ax[1].text(SITE_MATCH_M + 40, dens.max(), f"{SITE_MATCH_M} m", color=TEAL, va="top")
    ax[1].set(title="Detections per square km", xlabel="Metres outside the fence (first bar includes the dump)")
    ring = f[f["dist_m"].between(1000, 3000)]
    expect = len(ring) / (math.pi * 8) * (SITE["area_ha"] / 100 + per * SITE_MATCH_M / 1e6 + math.pi * (SITE_MATCH_M / 1000) ** 2)
    save(fig, "3_distance_distribution.png",
         f"Red: counted as dumpsite. From the 1 to 3 km ring, about {expect:.0f} of the {len(site)} would be unrelated fires by chance.")

    # 4. dry spells
    d = pd.DataFrame(dry_spell())
    p = d["fire"] / d["days"]
    z, n = 1.96, d["days"]                                  # Wilson 95% interval
    mid, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    fig, ax = plt.subplots(figsize=(10, 3.8))
    ax.bar(d["label"], p * 100, color=FIRE, width=.7)
    ax.errorbar(d["label"], p * 100, yerr=[(p - (mid - half)).clip(lower=0) * 100, ((mid + half) - p) * 100], fmt="none", ecolor=INK, lw=1, capsize=3)
    for i, r in d.iterrows():
        ax.text(i + .08, p[i] * 100 + .05, f" {r.fire}/{r.days}", fontsize=8.5, color=INK, va="bottom")
    ax.axhline(d["fire"].sum() / d["days"].sum() * 100, color=MUTE, lw=1, ls=":")
    ax.set(title="Share of days with fire, by days since rain", xlabel="Days since at least 1 mm of rain", ylabel="% of days")
    save(fig, "4_fire_days_vs_dry_spell.png", "Labels: fire days / all days. Whiskers: 95% interval. Dotted line: average over the whole record.")


if __name__ == "__main__":
    main()
