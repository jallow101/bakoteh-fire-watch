@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
set PIPOPT=--timeout 120 --retries 10 --disable-pip-version-check
echo Started %date% %time% > run_log.txt
set PY=python
where py >nul 2>&1 && set PY=py -3
%PY% --version >> run_log.txt 2>&1
if errorlevel 1 (echo PYTHON NOT FOUND >> run_log.txt & goto end)

echo === checking internet >> run_log.txt
%PY% -c "import urllib.request;urllib.request.urlopen('https://pypi.org',timeout=20)" >> run_log.txt 2>&1
if errorlevel 1 (echo NO INTERNET - connect and run again >> run_log.txt & goto end)

echo === installing core packages >> run_log.txt
%PY% -m pip install %PIPOPT% -r requirements.txt >> run_log.txt 2>&1
%PY% -c "import requests, pandas, sklearn, PIL" >> run_log.txt 2>&1
if errorlevel 1 (echo CORE INSTALL FAILED - run again, it resumes >> run_log.txt & goto end)

echo === installing satellite packages >> run_log.txt
%PY% -m pip install %PIPOPT% -r requirements-geo.txt >> run_log.txt 2>&1
set GEO=1
%PY% -c "import rasterio, pyproj, pystac_client, planetary_computer" >> run_log.txt 2>&1
if errorlevel 1 (set GEO=0 & echo SATELLITE PACKAGES MISSING - evidence step skipped >> run_log.txt)

echo === pipeline: weather + fires history, model, plume >> run_log.txt
%PY% -m pipeline.run_all --history >> run_log.txt 2>&1
if errorlevel 1 (echo PIPELINE FAILED >> run_log.txt & goto end)
echo PIPELINE OK >> run_log.txt

if "%GEO%"=="1" (
  echo === evidence since 2025-01-01 >> run_log.txt
  %PY% -m pipeline.evidence --since 2025-01-01 >> run_log.txt 2>&1
  echo EVIDENCE EXIT %errorlevel% >> run_log.txt
  %PY% -m pipeline.export_dashboard >> run_log.txt 2>&1
)
:end
echo Finished %date% %time% >> run_log.txt
echo Done. See run_log.txt
pause
