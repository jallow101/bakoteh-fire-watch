"""Daily run: fetch -> model -> exposure -> dashboard bundle.

    python -m pipeline.run_all              # daily update (needs FIRMS_MAP_KEY)
    python -m pipeline.run_all --history    # first run: pull the full archive
    python -m pipeline.run_all --sample     # synthetic data, no keys needed
    python -m pipeline.run_all --scars      # also run Sentinel-2 burn scars
    python -m pipeline.run_all --evidence   # also build satellite evidence for fire days
"""
import argparse
import sys

from . import export_dashboard, fetch_fires, fetch_weather, make_sample_data, meteosat, plume, population, risk_model, smoke_days


def _run(mod, *argv):
    old = sys.argv
    sys.argv = [mod.__name__, *argv]
    try:
        mod.main()
    finally:
        sys.argv = old


def _recent():
    from datetime import date, timedelta
    return (date.today() - timedelta(days=30)).isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", action="store_true")
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--scars", action="store_true")
    ap.add_argument("--evidence", action="store_true")
    a = ap.parse_args()
    if a.sample:
        _run(make_sample_data)
    else:
        _run(fetch_weather, *(["--history"] if a.history else []))
        _run(fetch_fires, *(["--history"] if a.history else []))
        try:
            _run(meteosat, *(["--history"] if a.history else []))
        except Exception as e:                  # an extra: never let it stop the daily run
            print("Meteosat step failed:", type(e).__name__, e)
    if a.scars:
        from . import burn_scars
        _run(burn_scars)
    if a.evidence and not a.sample:
        from . import evidence
        everything = a.history or evidence.settings_changed()      # new fence or thresholds: redo every day
        _run(evidence, *([] if everything else ["--since", _recent()]))
    _run(risk_model)
    _run(plume)
    if not a.sample:
        _run(population)
        _run(smoke_days)
    _run(export_dashboard, *(["--sample"] if a.sample else []))


if __name__ == "__main__":
    main()
