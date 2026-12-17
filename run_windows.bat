@echo off
REM GeoData Pipeline launcher for Windows.
REM   run_windows.bat dashboard          Streamlit app on http://localhost:8501
REM   run_windows.bat pipeline [args]    run the master pipeline (e.g. --no-db)
REM   run_windows.bat init-db            create the database and apply migrations
REM   run_windows.bat download           download / refresh the source datasets
REM   run_windows.bat benchmark | validate | test | verify
setlocal
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist "%PY%" (
  echo Run setup_windows.ps1 first.
  exit /b 1
)
set CMD=%1
if "%CMD%"=="" set CMD=dashboard
shift
set ARGS=
:collect
if "%~1"=="" goto run
set ARGS=%ARGS% %1
shift
goto collect
:run
if /i "%CMD%"=="dashboard" "%PY%" -m streamlit run app.py --browser.gatherUsageStats false %ARGS% & goto end
if /i "%CMD%"=="pipeline"  "%PY%" scripts\run_pipeline.py %ARGS% & goto end
if /i "%CMD%"=="init-db"   "%PY%" scripts\initialize_database.py %ARGS% & goto end
if /i "%CMD%"=="download"  "%PY%" scripts\download_datasets.py %ARGS% & goto end
if /i "%CMD%"=="benchmark" "%PY%" scripts\benchmark_pipeline.py %ARGS% & goto end
if /i "%CMD%"=="validate"  "%PY%" scripts\validate_outputs.py %ARGS% & goto end
if /i "%CMD%"=="test"      "%PY%" -m pytest %ARGS% & goto end
if /i "%CMD%"=="verify"    "%PY%" scripts\verify_installation.py & goto end
echo Unknown command: %CMD%
exit /b 1
:end
exit /b %ERRORLEVEL%
