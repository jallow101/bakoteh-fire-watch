# Bakoteh Fire Watch

Satellite fire monitoring for the Bakoteh dumpsite (Kanifing, The Gambia):
where it is burning, where the smoke goes, who is breathing it, and how
likely the next burn is.

```
NASA FIRMS (VIIRS/MODIS hot spots) ─┐
Open-Meteo (hourly wind, RH, rain) ─┼─► daily feature table ─► burn-risk model ─► 7-day risk
Sentinel-2 (NBR burn scars) ────────┘                                │
                                    wind + stability + burn rate ──► Gaussian smoke plume ─► neighbourhood PM2.5
                                                                     │
                                                docs/ dashboard (Leaflet + Esri satellite imagery)
```

## What it does

| Part | File | Output |
|---|---|---|
| Fire detections | `pipeline/fetch_fires.py` | `data/fires.csv`, each tagged `at_site` (inside the fence or within 400 m of it) |
| Big fires every 10 minutes (Meteosat-12, no key) | `pipeline/meteosat.py` | `data/meteosat_frp.csv`, `docs/evidence/meteosat/` |
| Weather history + 7-day forecast | `pipeline/fetch_weather.py` | `data/weather_hourly.csv`, `data/forecast_hourly.csv` |
| Features (dryness, RH, heat, wind, Harmattan, fire memory) | `pipeline/features.py` | one row per day |
| Burn-risk model (gradient boosting, calibrated, time-split test) | `pipeline/risk_model.py` | `data/risk_forecast.csv`, `data/risk_metrics.json` |
| Smoke plume and exposure | `pipeline/plume.py`, `docs/plume.js` | `data/exposure_forecast.csv`, live map overlay |
| Burn scars and hot pixels (Sentinel-2) | `pipeline/burn_scars.py` | `data/s2_timeseries.csv`, `data/burn_scar_latest.geojson` |
| Fire-day evidence (Sentinel-2 + NASA daily images, grades) | `pipeline/evidence.py` | `docs/evidence/`, `data/evidence_register.csv` |
| People in the smoke (WorldPop 100 m) | `pipeline/population.py` | `data/people_forecast.csv`, `docs/population.js` |
| Likely heavy-smoke days, with who was downwind | `pipeline/smoke_days.py` | `data/smoke_days.csv` |
| Plots for checking the data | `pipeline/sanity_check.py` | `reports/*.png` (needs `pip install matplotlib`) |
| Dashboard bundle | `pipeline/export_dashboard.py` | `docs/data.js` |

## Satellite evidence for every fire day

`python -m pipeline.evidence` goes through every day FIRMS saw fire at the site
and saves, for each one:

| Image | Source | Shows |
|---|---|---|
| Before | Sentinel-2 true colour, 10 m, last clear pass up to 25 days earlier | the site before |
| After | Sentinel-2 true colour, first clear pass within 6 days | the site after |
| SWIR | Sentinel-2 bands 12-8A-4 of the after pass | flames in yellow, fresh burn scar dark |
| Daily | NASA VIIRS/MODIS true colour on the fire day (250 m, ~33 km wide) | the smoke plume, with FIRMS pixels boxed in red |
| Night heat | NASA VIIRS thermal band (375 m), clear nights with a night detection | how much warmer the dump was than land nearby |

Each day gets a grade: **A** flames seen by Sentinel-2, **B** new burn scar
(dNBR ≥ 0.10), **C** strong FIRMS detection, **D** single detection. The register
is `data/evidence_register.csv`; `docs/evidence.html` is a printable log with all
the images (open it from the dashboard: "Full evidence log").

The first full run (2015 onwards) can take an hour or more and a few hundred MB
of images. To start small: `python -m pipeline.evidence --since 2025-01-01`.
Sentinel-2 passes every ~5 days around 11:30, so most fires are graded on the
after-image, not caught in the act.

## Pages

| Page | For |
|---|---|
| `index.html` | Live map: smoke by hour, next 72 hours, where it burns, people affected |
| `history.html` | Fire days by month, season and dry spell, with reported fires |
| `evidence.html` | Images and measurements for every fire day, printable |
| `review.html` | Confirm or reject each day. "Download reviews" gives `validation.csv`: save it in `data/` and re-run `python -m pipeline.export_dashboard` to share the answers |
| `methods.html` | Downloads, methods, limits, sources |
| `settings.html` | Move the fence and neighbourhoods, change thresholds and smoke assumptions |

Fires reported by people go in `data/known_fires.csv`, one row per date. They are
shown next to the satellite record, including the ones satellites missed.

## Map zones

The dashboard has three overlay modes on the satellite map:
- **Smoke by hour**: PM2.5 plume coloured by EPA band (green → maroon).
- **Next 72 hours**: hours each spot would spend above 35 µg/m³ if the dump
  burned through the forecast (yellow 1–2 h, orange 3–6 h, red 7–12 h, purple 13 h+).
- **Where it burns**: the 20 m squares inside the fence where Sentinel-2 saw flames, by number of dates.

Click a fire day in "Past fire days" (or a fire dot → "Show the images") to fly to it and lay that day's Sentinel-2 photo or SWIR
image onto the map.

## Quick start

```bash
pip install -r requirements.txt -r requirements-geo.txt

# 1. Try it with synthetic data (no keys)
python -m pipeline.run_all --sample
python -m http.server -d docs 8000      # open http://localhost:8000

# 2. Real data: get a free FIRMS key at https://firms.modaps.eosdis.nasa.gov/api/map_key/
# put your key in .env (see .env.example), it is loaded automatically
python -m pipeline.run_all --history --scars --evidence   # first run, 2015 onwards
python -m pipeline.run_all --scars --evidence             # daily after that
```

## Changing the settings

Everything people adjust is in `data/site.json`: the fence, the neighbourhoods,
how close to the fence a detection must be to count, the image thresholds and
the smoke assumptions. Use the **Settings** page to change it on a map, preview
the result, then save the file on GitHub. Saving starts a run that reworks every
fire day. The neighbourhood points are still approximate and need correcting there.

## Run it every day for free (GitHub Actions + Pages)

1. Push this folder to a GitHub repo.
2. Settings → Secrets → Actions → add `FIRMS_MAP_KEY`.
3. Settings → Pages → deploy from branch, folder `/docs`.
4. `.github/workflows/daily.yml` runs at 06:17 GMT and whenever `data/site.json` changes, commits new data, and the page updates.

## How to read the outputs, and their limits

- **Satellite fires undercount.** VIIRS sees fires of roughly a few hundred m² and
  passes ~4 times a day (around 01:30 and 13:30, plus the other satellites).
  Smouldering and short fires between passes are missed. The model predicts
  *detected* burns, so its probabilities are lower than the real chance of
  any burning.
- **Smoke numbers are a screening estimate.** The plume assumes a steady wind
  for the hour, flat ground, and a burn rate you choose (smoulder 150 kg/h,
  surface 600 kg/h, major 2,500 kg/h) times a PM2.5 emission factor of
  9.8 g/kg. Direction and relative severity are reliable; absolute µg/m³ are
  order-of-magnitude. Calibrate with a low-cost PM2.5 sensor near the site
  if you want real numbers.
- **The model needs fire days to learn.** With fewer than 25 detected fire
  days in history it falls back to a transparent weather rule and says so.
  `risk_metrics.json` reports skill on the most recent year, compared with
  that rule, so you can see whether the ML actually adds anything.

## Ideas for next steps

- Hourly ignition timing from the geostationary satellite (Meteosat SEVIRI FRP)
  to catch fires between VIIRS passes.
- Landsat 8/9 thermal band for surface temperature hot spots inside the
  waste mass (subsurface smouldering).
- SMS/WhatsApp alert to KMC and residents when risk > threshold and the
  forecast wind points at the SOS Village.
