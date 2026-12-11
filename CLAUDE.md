# Bakoteh Fire Watch: notes for Claude Code

Satellite fire monitoring for the Bakoteh dumpsite (Kanifing, The Gambia):
NASA FIRMS fire detections, Open-Meteo weather, Sentinel-2 evidence images,
a burn-risk model and a Gaussian smoke-plume model, shown on a Leaflet
dashboard in `docs/` (served by GitHub Pages).

## Layout
- `pipeline/` Python, run as modules from the repo root: `python -m pipeline.run_all`
  - `config.py` reads `data/site.json` (fence, neighbourhoods, match distance, thresholds, smoke
    assumptions); centre and area come from the fence. `fence.py` distance to the fence and pixel mask
  - `fetch_fires.py` FIRMS (needs env FIRMS_MAP_KEY), `fetch_weather.py` Open-Meteo
  - `meteosat.py` EUMETSAT View WFS/WMS (no key): 10-minute fire alerts since 2026-07-23, shown on
    history.html; not counted in the fire days. Ask one day at a time, longer requests time out
  - `features.py` + `risk_model.py` daily table and calibrated HistGradientBoosting, time-split test
  - `plume.py` smoke model. MUST stay identical in maths to `docs/plume.js`
  - `evidence.py` per-fire-day Sentinel-2 (Planetary Computer STAC) + NASA GIBS daily and night images, grades A-D
  - `burn_scars.py` Sentinel-2 dNBR time series, `export_dashboard.py` writes `docs/data.js`
  - `make_sample_data.py` synthetic data for offline testing (`--sample`); never mix into real data
  - `population.py` people above 35 ug/m3 (WorldPop), `smoke_days.py` likely heavy-smoke days
  - `sanity_check.py` plots for `reports/` (needs matplotlib)
- `docs/` pages: index (live map), history, evidence, review, methods, settings (edits `data/site.json`;
  drafts stay in localStorage and preview on index); shared `site.css` and
  `site.js` (bump the `?v=` in the pages when either changes)
- `data/known_fires.csv` fires reported by people, `data/validation.csv` reviewers' answers
- `.github/workflows/daily.yml` daily run + commit

## Commands
- Try offline: `python -m pipeline.run_all --sample` then `python -m http.server -d docs 8000`
- Real first run: `python -m pipeline.run_all --history --scars --evidence`
- Evidence for a range: `python -m pipeline.evidence --since 2025-01-01`

## Status
Runs against the live services (first real run December 2026): 60 fire days at the
site since 2015, none in 2023 and one each in 2024 and 2025, then the November
2026 outbreak (satellites first saw it on 5 November).

Things that are easy to get wrong:
- FIRMS allows 5 days per area call, and says "Invalid MAP_KEY" when the
  5000 transactions / 10 min quota is used up. A full `--history` takes ~50 min.
- Suomi NPP's FIRMS and GIBS feeds stopped on 2026-11-02; daily images fall back
  to other satellites.
- A push to main that changes `data/site.json` starts the workflow; a changed fence or threshold redoes
  every fire day, not just the last 30 days.
- Night heat images use the thermal band I5, where small fires barely show; cloudy nights are dropped.
- Flame and scar thresholds live in `data/site.json`. Raw Sentinel-2 chips are cached in
  `data/s2_chips/` (not committed), so changing them does not mean downloading again.
- The risk model's test year has only 6 fire days, all in one outbreak.

## Next steps
1. Correct neighbourhood coordinates on `docs/settings.html` -> save `data/site.json`
2. Collect answers from `docs/review.html` (data/validation.csv) and tune the heavy-smoke rule
3. Ideas: near-real-time Meteosat alarm, Landsat thermal, PM2.5 sensor, SMS alerts
