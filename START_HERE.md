# Start here

GeoData Pipeline downloads public geoscience data for a region, checks it, cleans and integrates it,
loads it into PostGIS and shows the results in a dashboard. Region configured and tested: the Mount Isa–
Cloncurry copper district, Queensland, Australia (real data from GSQ, Queensland Department of Resources
and Geoscience Australia).

## 5-minute path

**Linux / macOS**

```bash
./setup_linux.sh                 # 1. install into .venv (Python 3.11+ needed)
./run_linux.sh pipeline --no-db  # 2. run everything except the database (uses the bundled data offline-capable)
./run_linux.sh dashboard         # 3. open http://localhost:8501
```

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File setup_windows.ps1
run_windows.bat pipeline --no-db
run_windows.bat dashboard
```

## Add the database (recommended)

1. Install PostgreSQL with PostGIS (`docs/installation_linux.md` / `docs/installation_windows.md`).
2. Edit `.env` (created from `.env.example`) with your connection – never put passwords elsewhere.
3. `./run_linux.sh init-db` then `./run_linux.sh pipeline`.

## What to look at

| You want to… | Go to |
|---|---|
| See results | the dashboard, or `outputs/maps/mount_isa/overview_map.png` and `outputs/reports/mount_isa/quality/quality_report.html` |
| Understand the design | `docs/architecture.md` (diagrams), `docs/methodology.md` |
| Know the data and licences | `docs/datasets/dataset_catalog.md` |
| Query the database | `sql/example_queries.sql`, `notebooks/03_database_analysis.ipynb` |
| Check performance | `outputs/benchmarks/performance_report.md` |
| Zambia (open data, limitations) / another region | `docs/zambia_adaptation.md`, `config/zambia.yaml`, `config/zambia_template.yaml` |
| Fix a problem | `docs/troubleshooting.md` |
| Know what was and was not tested | `COMPLETION_REPORT.md` |

## Folder map

```
config/      region and default settings (YAML)          src/geodata_pipeline/  the package
data/        raw → staging → processed (+ samples)       scripts/   command-line entry points
sql/         schema, indexes, migrations, examples       tests/     unit · integration · performance
outputs/     reports, maps, logs, benchmarks, screenshots notebooks/ three executed notebooks
docs/        architecture, methods, data, install, guides app.py     Streamlit dashboard
```
