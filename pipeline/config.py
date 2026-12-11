"""Project settings for Bakoteh Fire Watch.

The fence, neighbourhoods and thresholds live in data/site.json, which
docs/settings.html can edit. Everything else is here.
"""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env(path: Path) -> None:
    """Read KEY=VALUE lines from .env into os.environ (real env vars win)."""
    import os
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env(ROOT / ".env")
DATA = ROOT / "data"
DOCS = ROOT / "docs"
DATA.mkdir(exist_ok=True)

# --- Settings people change (docs/settings.html writes this file) -----------
def _load_site(path: Path) -> dict:
    """Read data/site.json and stop with a plain message if a value is impossible."""
    s = json.loads(path.read_text(encoding="utf-8"))
    bad = []
    if len(s["fence"]) < 3:
        bad.append("the fence needs at least 3 corners")
    for lat, lon in [*s["fence"], *((p["lat"], p["lon"]) for p in s["neighbourhoods"])]:
        if not (FIRMS_BBOX[1] < lat < FIRMS_BBOX[3] and FIRMS_BBOX[0] < lon < FIRMS_BBOX[2]):
            bad.append(f"{lat}, {lon} is outside the area this project covers")
    numbers = {"match_m": s["match_m"], **s["images"], **s["heavy_smoke"], **s["smoke"]}
    bad += [f"{k} must be a positive number" for k, v in numbers.items()
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or (v == 0 and k != "match_m")]
    if bad:
        raise SystemExit("data/site.json: " + "; ".join(bad))
    return s


def _centre_and_area(fence) -> tuple[float, float, float]:
    """Centre of area (lat, lon) and size in hectares."""
    la, lo = fence[0]
    kx, ky = 111320 * math.cos(math.radians(la)), 110640
    p = [((b - lo) * kx, (a - la) * ky) for a, b in fence]
    cr = [(x0 * y1 - x1 * y0, x0 + x1, y0 + y1) for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1])]
    area = sum(k for k, _, _ in cr) / 2
    return (la + sum(k * y for k, _, y in cr) / 6 / area / ky,
            lo + sum(k * x for k, x, _ in cr) / 6 / area / kx, abs(area) / 1e4)


# Box used to pull satellite fire detections (west, south, east, north).
# A little wider than the site so regional fires give context.
FIRMS_BBOX = (-16.80, 13.38, -16.60, 13.50)

_S = _load_site(DATA / "site.json")
FENCE = [tuple(p) for p in _S["fence"]]            # corners (lat, lon), traced on satellite imagery
_lat, _lon, _ha = _centre_and_area(FENCE)
SITE = {"name": _S["name"], "lat": round(_lat, 5), "lon": round(_lon, 5), "area_ha": round(_ha, 1)}
# A fire pixel counts as "at the dumpsite" if its centre is within this distance
# of the fence. VIIRS pixels are 375 m wide below the satellite and 800 m at the
# edge of its view, so a fire at the fence can be reported up to 400 m away.
SITE_MATCH_M = _S["match_m"]
NEIGHBOURHOODS = _S["neighbourhoods"]              # label points; most are still approximate

# --- Fire sources (NASA FIRMS) ---------------------------------------------
# *_SP = quality-controlled archive (history, lags ~2-3 months)
# *_NRT = near-real-time (within ~3 h of overpass)
FIRMS_ARCHIVE_SOURCES = ["VIIRS_SNPP_SP", "VIIRS_NOAA20_SP", "VIIRS_NOAA21_SP", "MODIS_SP"]
FIRMS_NRT_SOURCES = ["VIIRS_SNPP_NRT", "VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT", "MODIS_NRT"]
HISTORY_START = "2015-01-01"

# --- Sentinel-2 thresholds --------------------------------------------------
# Flames / glowing waste: reflectance at 2.2 um (B12) above HOT_B12_MIN and
# more than HOT_RATIO times that at 1.6 um (B11).
HOT_B12_MIN, HOT_RATIO = _S["images"]["hot_b12_min"], _S["images"]["hot_ratio"]
DNBR_BURN = _S["images"]["dnbr_burn"]              # drop in burn ratio (NBR) that counts as a new scar

# --- Heavy-smoke days (estimate, see smoke_days.py) --------------------------
HEAVY_PASSES = _S["heavy_smoke"]["passes"]         # seen burning on at least this many overpasses
HEAVY_FRP_MW = _S["heavy_smoke"]["frp_mw"]         # and at least this peak fire radiative power

# --- Smoke model assumptions -----------------------------------------------
# PM2.5 emission factor for open burning of mixed municipal waste (g per kg
# burned). Published values span roughly 5-10 g/kg; 9.8 is a common
# inventory value. This is an assumption - change it if you have local data.
PM25_EF_G_PER_KG = _S["smoke"]["pm25_g_per_kg"]
# Burn-rate presets (kg of waste burning per hour) for the scenarios.
BURN_RATES = {k: _S["smoke"][k + "_kg_h"] for k in ("smoulder", "surface", "major")}
SOURCE_HEIGHT_M = _S["smoke"]["height_m"]          # effective release height of a dump fire
SOURCE_RADIUS_M = _S["smoke"]["radius_m"]          # burning area treated as a spread source

# --- Population (WorldPop 100 m) --------------------------------------------
POP_YEAR = 2026
POP_HALF_M = 10_000        # half-width of the area counted around the site

# US EPA PM2.5 AQI breakpoints (ug/m3, 2024 revision). The plume model gives
# 1-hour concentrations; comparing them with these 24-hour bands is a rough
# guide to severity, not a regulatory AQI.
PM25_BANDS = [
    (9.0, "Good"),
    (35.4, "Moderate"),
    (55.4, "Unhealthy for sensitive groups"),
    (125.4, "Unhealthy"),
    (225.4, "Very unhealthy"),
    (float("inf"), "Hazardous"),
]
