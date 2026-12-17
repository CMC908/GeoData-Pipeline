# Completion report – GeoData Pipeline

Date: 2026-12-17. Machine: macOS 26, Apple M5, Python 3.12.16. This report states what was **run and
verified**, what was **written but not executed**, and what is **not done**.

## Verified (run on this machine)

| Item | Evidence |
|---|---|
| Download of 9 real datasets (ArcGIS REST, WFS, THREDDS) with checksums | `data/raw/mount_isa/*.meta.json`, lineage manifest |
| Validation, cleaning and integration of all datasets | `outputs/reports/mount_isa/quality/` (JSON, CSV, HTML, PNG), `integration_coverage.json` |
| 12-step master pipeline, with and without (`--no-db`, status `partial`) the database | `outputs/reports/mount_isa/run_history.jsonl`, `geodata.pipeline_runs` |
| Offline mode: full reprocess with all network traffic blocked (dead proxy), `--offline --full` | 11.9 s, peak RSS 1.19 GB, no DB |
| Incremental reruns (cached downloads, reused staged products) and resume | unit tests + run history |
| Benchmarks on real data, 5 repeats, median/IQR | `outputs/benchmarks/performance_report.md` |
| Test suite | 92 passed, 0 skipped (with PostGIS) |
| Static checks | ruff: all checks pass; mypy: no issues in 57 files |
| Streamlit dashboard, 9 pages | all pages render with no exceptions (Streamlit AppTest); real screenshots taken with headless Chrome → `outputs/screenshots/` |
| Notebooks 01–03 | executed with no errors; notebook 02 recomputes the nearest-fault distances independently and matches the pipeline exactly (max difference 0.0 m) |
| Release ZIP `../GeoData_Pipeline_Complete.zip` | 45.1 MB, 210 files. Extracted to a clean folder: every file matches the SHA-256 manifest, no absolute paths (code, notebooks, JSON, HTML), no `.env`/`.git`/`.venv`. Unit tests pass from the extracted copy. A full `--offline --no-db --full` run from the extracted copy reproduced 240,950 records |
| Local git repository | commits on `main`, **no remote configured, nothing pushed** |

## Database (PostgreSQL 18.7 + PostGIS 3.7.0, Homebrew, verified)

| Item | Result |
|---|---|
| `scripts/initialize_database.py` | created `geodata`; applied migrations 1–3; PostGIS 3.7.0 |
| Full 12-step run with the database | **succeeded**. Step 08 loaded 216,766 rows in 3.9 s (COPY, one transaction per dataset). The tables are then ANALYZEd |
| Rerun with no changes | step 08 took 0.2 s: every table was reported `unchanged` and skipped |
| `--resume` after a failed step | resumed the same run ID from step 08 and completed |
| `scripts/validate_outputs.py` | 81/81 checks passed: row counts in the DB match the staged files, geometries are valid, SRID is 4326 |
| Integration tests against PostGIS | included in **92 passed, 0 skipped** |
| Notebook 03 (database analysis) | executed with no errors. EXPLAIN shows the 500 m fault query using the `geological_structures_geog_gix` GiST index |
| DB benchmarks (5 repeats, median) | 5,000 rows: COPY 0.044 s vs executemany 0.084 s vs row-by-row INSERT 0.255 s (5.8×). 83,037 rows: COPY 0.81 s. "Samples within 500 m of a fault": 0.066 s with the GiST index vs 145 s without (2,199×). Geology in a bbox: 0.0017 s vs 0.016 s (9.5×) |

Bugs found only by the real database, now fixed:
1. Dataset upsert: psycopg3 could not infer the type of a parameter used only in `IS NULL`. Fixed with explicit `CAST(... AS text)`.
2. Two integration tests made wrong assumptions:
   - COPY raises the driver's own `psycopg` error type, which SQLAlchemy does not wrap.
   - A synthetic fault row lacked the required `source_feature_id`.
3. Dashboard: the PostGIS version was parsed wrongly. Table row estimates showed −1 before ANALYZE; the load step now runs ANALYZE.


## Written but not executed

- **Docker** (`Dockerfile`, `docker-compose.yml`): Docker is not installed on this machine, so the images were never built or run.
- **Windows scripts** (`setup_windows.ps1`, `run_windows.bat`): not run, because no Windows machine was available.
- **GitHub Actions workflow**: never run, because the repository was not pushed (per your instruction).

## Not done / limitations

- Zambia: the Copperbelt runs end to end on open data (7 datasets, 65/65 output checks, loaded to PostGIS). The data are limited: no open geochemistry, faults or gravity; geology is 1:5M and age-only; MRDS has 47 sites with approximate positions; magnetics are about 3.6 km cells. National Geological Survey Department data were not obtained. Details: `docs/zambia_adaptation.md`.
- Rasters come from GA national grids subset by THREDDS at about 90 m resolution (DEM: the Gravmap 2019 support grid, not a high-resolution DEM).
- Geochemical samples are clustered (38 % of 10 km cells are empty), so statistics are not area-representative.
- Memory figures cover a single region of about 240 k records. Larger regions have not been tested.
