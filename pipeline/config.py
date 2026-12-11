"""Project settings for Bakoteh Fire Watch.

The site centre is measured from Sentinel-2. The neighbourhood points are still
APPROXIMATE: open the dashboard, drag each label to its place, and paste the
printed coordinates back here.
"""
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

# --- The dumpsite -----------------------------------------------------------
SITE = {
    "name": "Bakoteh dumpsite",
    "lat": 13.43910,         # centre of the 19.4 ha burn scar mapped by Sentinel-2
    "lon": -16.69721,        # between 2026-10-28 and 2026-11-12
    "area_ha": 18,           # reported footprint (~45 acres)
}
# A fire pixel counts as "at the dumpsite" if its centre is within this
# distance. VIIRS pixels are ~375 m, so the radius must exceed the site's
# own ~240 m radius plus geolocation error.
SITE_MATCH_RADIUS_M = 750

# Box used to pull satellite fire detections (west, south, east, north).
# A little wider than the site so regional fires give context.
FIRMS_BBOX = (-16.80, 13.38, -16.60, 13.50)

# Neighbourhood points used for exposure estimates. APPROXIMATE centroids:
# correct them from the dashboard (drag + copy) before publishing numbers.
NEIGHBOURHOODS = [
    {"name": "SOS Village Bakoteh", "lat": 13.4362, "lon": -16.7010, "sensitive": True},
    {"name": "Bakoteh",            "lat": 13.4300, "lon": -16.6990, "sensitive": False},
    {"name": "Manjai Kunda",       "lat": 13.4470, "lon": -16.6900, "sensitive": False},
    {"name": "Dippa Kunda",        "lat": 13.4410, "lon": -16.7080, "sensitive": False},
    {"name": "Serrekunda",         "lat": 13.4380, "lon": -16.6780, "sensitive": False},
    {"name": "Kotu",               "lat": 13.4560, "lon": -16.7050, "sensitive": False},
    {"name": "Kololi",             "lat": 13.4450, "lon": -16.7230, "sensitive": False},
]

# --- Fire sources (NASA FIRMS) ---------------------------------------------
# *_SP = quality-controlled archive (history, lags ~2-3 months)
# *_NRT = near-real-time (within ~3 h of overpass)
FIRMS_ARCHIVE_SOURCES = ["VIIRS_SNPP_SP", "VIIRS_NOAA20_SP", "VIIRS_NOAA21_SP", "MODIS_SP"]
FIRMS_NRT_SOURCES = ["VIIRS_SNPP_NRT", "VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT", "MODIS_NRT"]
HISTORY_START = "2015-01-01"

# --- Sentinel-2 thresholds --------------------------------------------------
# Flames / glowing waste: reflectance at 2.2 um (B12) above HOT_B12_MIN and
# more than HOT_RATIO times that at 1.6 um (B11).
HOT_B12_MIN = 0.30
HOT_RATIO = 1.5
DNBR_BURN = 0.10           # drop in burn ratio (NBR) that counts as a new scar

# --- Heavy-smoke days (estimate, see smoke_days.py) --------------------------
HEAVY_PASSES = 2           # seen burning on at least this many separate overpasses
HEAVY_FRP_MW = 5.0         # and at least this peak fire radiative power

# --- Smoke model assumptions -----------------------------------------------
# PM2.5 emission factor for open burning of mixed municipal waste (g per kg
# burned). Published values span roughly 5-10 g/kg; 9.8 is a common
# inventory value. This is an assumption - change it if you have local data.
PM25_EF_G_PER_KG = 9.8
# Burn-rate presets (kg of waste burning per hour) for the scenarios.
BURN_RATES = {"smoulder": 150, "surface": 600, "major": 2500}
SOURCE_HEIGHT_M = 8        # effective release height of a dump fire
SOURCE_RADIUS_M = 120      # burning area treated as a spread source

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
