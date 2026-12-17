# Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `verify_installation.py` fails on `rasterio`/`pyogrio` import | wheel not available for your Python/OS | use Python 3.11–3.12 (64-bit); upgrade pip; on Linux ARM install GDAL from the OS and `pip install --no-binary` only as a last resort |
| `database "geodata" does not exist` | database not created | `./run_linux.sh init-db` |
| `connection refused` / `could not connect` | PostgreSQL not running or wrong host/port | start the service (`brew services start postgresql@18`, `sudo systemctl start postgresql`); check `.env` |
| `password authentication failed` | wrong `PGUSER`/`PGPASSWORD` | fix `.env`; the password is never printed |
| `extension "postgis" is not available` | PostGIS not installed on the server | install PostGIS (`brew install postgis`, `apt install postgis`, Stack Builder on Windows) and rerun `init-db` |
| `permission denied to create extension "postgis"` | user lacks rights | as superuser: `psql -d geodata -c "CREATE EXTENSION postgis;"`, then rerun |
| `Migration N changed after it was applied` | an applied SQL file was edited | add a new migration file instead; or `initialize_database.py --reset` (drops all data) on a dev database |
| Step 03 `DownloadError: HTTP 4xx ... not retried` | service URL/layer changed or bbox invalid | open the URL in a browser; update `config/<region>.yaml`; check the bbox order (W,S,E,N) |
| Step 03 `Failed after 6 attempts` | service down or network issue | rerun later (`--resume`); cached datasets are kept; use `--offline` with cached files |
| `--offline` → `not cached` | raw file never downloaded | run once online or copy `data/raw/<region>/` from another installation |
| Step 08 `Database not reachable` | as above | fix the DB or run with `--no-db` |
| Step 09 `Database validation failed: ... rows ... expected` | interrupted or concurrent load | `run_pipeline.py --force-load --steps load_database validate_database` |
| Dashboard pages say "No pipeline output found" | pipeline not run for the selected region | run the pipeline; check the region selector in the sidebar |
| Dashboard map is blank (offline) | basemap tiles need internet | layers still draw; connect for the OpenStreetMap background |
| Integration gives many unmatched samples | layer extent smaller than the sample bbox | see `integration_coverage.json` and the coverage map |
| Memory errors on large regions | everything is held in memory per dataset | reduce the bbox, increase raster `stride`, or process datasets separately (`--datasets`) |
| Windows: `running scripts is disabled` | PowerShell execution policy | `powershell -ExecutionPolicy Bypass -File setup_windows.ps1` |

Logs: `outputs/logs/<region>/pipeline.jsonl` (one JSON object per line with run id and step). Last run
record: `outputs/reports/<region>/latest_run.json`; checkpoint: `last_run_checkpoint.json`.
