# User guide

## Typical workflow

```bash
./run_linux.sh verify          # 1. check the installation
./run_linux.sh init-db         # 2. once: create the database and schema
./run_linux.sh pipeline        # 3. download, validate, clean, integrate, load, report
./run_linux.sh validate        # 4. check outputs are complete and consistent
./run_linux.sh dashboard       # 5. explore results
```
(Windows: `run_windows.bat <command>`.)

## Pipeline command options (`scripts/run_pipeline.py`)

| Option | Effect |
|---|---|
| `--region australia` | region configuration (`config/<name>.yaml`: `australia`, `zambia` = Copperbelt open data, `zambia_template` = national-data template) |
| `--pipeline geological\|geochemical\|geophysical` | restrict to one domain (DB, reports and maps still run for it) |
| `--datasets geology faults` | restrict to datasets |
| `--steps validate_raw_inputs quality_reports` | run only selected steps (others are recorded as skipped) |
| `--no-db` | skip steps 08–09 (status `partial`) |
| `--offline` | use cached raw files only |
| `--force-download` | download again even if cached |
| `--full` | reprocess every dataset instead of reusing unchanged staged products |
| `--force-load` | reload database tables even if unchanged |
| `--resume` | resume the last failed run (same run id) |
| `--every 24h` | repeat at an interval until stopped |

Exit code 0 = succeeded or partial; 1 = failed. The run summary table prints step status, seconds,
records and peak memory.

## Scheduling

- Built-in: `./run_linux.sh pipeline --every 24h` (keep the terminal open or use `nohup`/`tmux`).
- cron (Linux/macOS), daily at 02:00:
  `0 2 * * * cd /path/to/GeoData-Pipeline && .venv/bin/python scripts/run_pipeline.py >> outputs/logs/cron.log 2>&1`
- Windows Task Scheduler: *Create Basic Task* → action *Start a program* →
  program `C:\path\GeoData-Pipeline\run_windows.bat`, arguments `pipeline`, start in the project folder.

Scheduled runs are incremental: unchanged files are not downloaded or reprocessed and unchanged tables are
not reloaded.

## Dashboard pages

| Page | What it shows / does |
|---|---|
| Overview | KPIs, dataset table, coverage map, integration coverage and sampling bias, overview map |
| Dataset Explorer | provider, licence, URL, raw SHA-256, cleaning stats, records, field completeness, analyte histograms |
| Map Viewer | interactive Leaflet map: geology (sampled), boundaries, occurrences (commodity filter), samples, raster overlays |
| Pipeline Control Center | start a run (options as above), live log, last run steps and timings, history, log viewer |
| Data Quality | summary, valid/invalid chart, issues by severity, missing values, per-issue table, HTML report download |
| Database Explorer | read-only: table sizes, six named spatial queries with parameters, custom `SELECT` |
| Performance Analytics | benchmark charts and report, run-time history, memory per step |
| Data Export | integrated samples or any dataset as CSV / GeoJSON / GeoPackage; reports, lineage, config |
| Zambia Adaptation | the open-data Copperbelt run, its limitations, and the national-data template |

## Adding a dataset

1. Add an entry under `datasets:` in the region YAML: `title`, `data_type`, `kind`
   (`arcgis_feature`, `wfs`, `thredds_ncss`, `local_file`), `url` or `path`, `provider`, `licence`,
   `target_table`, `field_map` (standard name → source field), optional `required`, `declared_crs`,
   `simplify_deg`, `analytes` / `measurements`.
2. `python scripts/download_datasets.py --datasets <key>` and inspect the raw file.
3. `python scripts/run_pipeline.py --datasets <key> --no-db` and read the quality report.
4. Run the full pipeline.

## Adding a region

Copy `config/zambia_template.yaml`, set `region` (id, name, bbox, source and projected CRS) and the
datasets; run with `--region <file name without .yaml>`. Outputs are separated by region id.

## Ad-hoc ingestion of a folder

```python
from pathlib import Path
from geodata_pipeline.ingestion.batch_ingestion import ingest_directory
report = ingest_directory(Path("my_files"), state_path=Path("my_files/.ingest_state.json"))
print(report.counts())   # ingested / duplicate / unchanged / unsupported / failed
```

## Example SQL

See `sql/example_queries.sql` (occurrences in a boundary, samples within 500 m of faults, bbox counts,
rock-type areas, overlapping datasets, gravity per 10 km cell). Run with
`psql -d geodata -f sql/example_queries.sql` or paste into the Database Explorer.
