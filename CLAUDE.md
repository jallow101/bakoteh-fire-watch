# Bakoteh Fire Watch: notes for Claude Code

Satellite fire monitoring for the Bakoteh dumpsite (Kanifing, The Gambia):
NASA FIRMS fire detections, Open-Meteo weather, Sentinel-2 evidence images,
a burn-risk model and a Gaussian smoke-plume model, shown on a Leaflet
dashboard in `docs/` (served by GitHub Pages).

## Layout
- `pipeline/` Python, run as modules from the repo root: `python -m pipeline.run_all`
  - `config.py` site/neighbourhood coordinates (APPROXIMATE, fix first) and model assumptions
  - `fetch_fires.py` FIRMS (needs env FIRMS_MAP_KEY), `fetch_weather.py` Open-Meteo
  - `features.py` + `risk_model.py` daily table and calibrated HistGradientBoosting, time-split test
  - `plume.py` smoke model. MUST stay identical in maths to `docs/plume.js`
  - `evidence.py` per-fire-day Sentinel-2 (Planetary Computer STAC) + NASA GIBS daily images, grades A-D
  - `burn_scars.py` Sentinel-2 dNBR time series, `export_dashboard.py` writes `docs/data.js`
  - `make_sample_data.py` synthetic data for offline testing (`--sample`); never mix into real data
- `docs/index.html` dashboard, `docs/evidence.html` printable evidence log
- `.github/workflows/daily.yml` daily run + commit

## Commands
- Try offline: `python -m pipeline.run_all --sample` then `python -m http.server -d docs 8000`
- Real first run: `python -m pipeline.run_all --history --scars --evidence`
- Evidence for a range: `python -m pipeline.evidence --since 2025-01-01`

## Status
Only tested on synthetic data so far; FIRMS, Open-Meteo, Planetary Computer and
GIBS calls have not yet been run against the live services. First real run
will likely need small fixes (column names, STAC properties).

## Next steps
1. Correct coordinates via dashboard "Move site & places" -> paste into config.py
2. Run with real FIRMS key, check fetch_fires output and at_site matching
3. Run evidence on a recent month, inspect images, tune hot-pixel / dNBR thresholds
4. Ideas: Meteosat SEVIRI hourly fire, Landsat thermal, WorldPop exposure, SMS alerts
