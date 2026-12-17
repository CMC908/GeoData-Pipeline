# Architecture

GeoData Pipeline is a Python package (`src/geodata_pipeline`) driven by YAML configuration,
an in-process orchestrator, a PostGIS database and a Streamlit dashboard. The diagrams are
Mermaid (render on GitHub, in VS Code, or at <https://mermaid.live>), so they are edited as text.

## System overview

```mermaid
flowchart LR
    subgraph Sources["Public data services (CC BY 4.0)"]
        GSQ["GSQ ArcGIS REST<br/>geology · faults · MINOCC · gravity · province"]
        QLD["QLD Resources ArcGIS REST<br/>LGA boundaries"]
        WFS["GA WFS 2.0<br/>inorganic geochemistry"]
        THREDDS["NCI THREDDS NCSS<br/>magnetics · DEM grids"]
    end

    subgraph Pipeline["geodata_pipeline (Python)"]
        CFG["config/*.yaml<br/>region · datasets · field maps"]
        ING["ingestion/<br/>download · format detection · readers"]
        VAL["validation/<br/>schema · coordinates · geometry · outliers"]
        PRO["processing/<br/>cleaning · CRS · joins · rasters · integration"]
        ORC["pipelines/<br/>orchestrator + 12-step master pipeline"]
        MON["monitoring/<br/>logs · metrics · quality reports · benchmarks"]
        DBM["database/<br/>migrations · COPY loader · read-only queries"]
    end

    subgraph Storage
        RAW[("data/raw<br/>+ .meta.json sidecars")]
        STG[("data/staging<br/>GeoParquet + product.json")]
        PRC[("data/processed<br/>GeoTIFF · integrated samples · lineage")]
        PG[("PostgreSQL + PostGIS<br/>schema geodata")]
        OUT[("outputs/<br/>reports · maps · logs · benchmarks")]
    end

    UI["Streamlit app<br/>9 pages"]

    GSQ & QLD & WFS & THREDDS -->|HTTP with retry/backoff| ING
    CFG --> ORC
    ORC --> ING --> RAW
    ORC --> VAL & PRO & DBM & MON
    RAW --> VAL --> PRO --> STG --> PRC
    STG --> DBM --> PG
    MON --> OUT
    PRC & STG & PG & OUT --> UI
```

## The 12-step master pipeline

```mermaid
flowchart TD
    S1["01 load_configuration<br/>merge default + region YAML, snapshot, hash"] --> S2
    S2["02 identify_datasets<br/>plan: kind, target table, cache state"] --> S3
    S3["03 acquire_datasets<br/>download or reuse (ETag / sidecar), SHA-256"] --> S4
    S4["04 validate_raw_inputs<br/>schema, required fields, coordinates, CRS, geometry, duplicates, outliers"] --> S5
    S5["05 clean_standardise<br/>trim text, ids, repair geometry, drop degenerate/duplicates"] --> S6
    S6["06 transform_coordinates<br/>to EPSG:4326, metric area/length, stage GeoParquet, rasters to GeoTIFF"] --> S7
    S7["07 integrate_datasets<br/>per-sample geology, nearest fault/occurrence/gravity, raster values"] --> S8
    S8["08 load_database<br/>migrate, COPY per dataset in one transaction, skip unchanged"] --> S9
    S9["09 validate_database<br/>row counts, ST_IsValid, SRID, bbox, indexes, FKs"] --> S10
    S10["10 quality_reports<br/>JSON · CSV · HTML · PNG, stored in DB"] --> S11
    S11["11 visualisations<br/>overview, raster and coverage maps, Leaflet map"] --> S12
    S12["12 record_metrics<br/>run metrics, lineage manifest, run history"]
```

Each step is a plain function `step(ctx) -> records`. The orchestrator
(`pipelines/orchestrator.py`) runs them in order and for each step:
- retries with exponential backoff (`pipeline.max_step_retries`, `retry_backoff_s`; downloads use their own
  HTTP-level retries as well);
- records attempts, wall time, CPU time, peak resident memory and record count;
- writes a checkpoint (`outputs/reports/<region>/last_run_checkpoint.json`) after every step;
- stops at the first failure and marks the remaining steps `skipped`; `--resume` re-runs the failed run id;
- treats `StepSkipped` (e.g. `--no-db`) as a clean skip, giving run status `partial`.

**Incremental behaviour** (three levels):
1. *Download* – a file is not downloaded again when its sidecar matches the request; conditional
   requests (`If-None-Match`/`If-Modified-Since`) are used when the server sent validators.
2. *Processing* – a staged product is reused when the raw file's SHA-256, the dataset's configuration and
   the fingerprint of the processing code are all unchanged (`--full` forces reprocessing).
3. *Database* – a table is reloaded only when the raw SHA-256 or record count differs from
   `geodata.datasets` (`--force-load` overrides). Each reload is one transaction: delete the dataset's rows,
   then COPY – a failure leaves the previous rows intact.

Domain pipelines (`geological_pipeline`, `geochemical_pipeline`, `geophysical_pipeline`) expose the same
four phase functions (read, validate, clean, finish) through a `Handler`; the master pipeline calls the
phases across all datasets step by step, and each domain module can also run stand-alone
(`run_pipeline.py --pipeline geochemical`).

## Package layout

| Module | Responsibility |
|---|---|
| `utils/config_loader.py` | Merge `default.yaml` + region YAML, `${ENV:-default}` expansion, validation (data types match DB constraints) |
| `utils/file_utils.py` | SHA-256, content-based format detection, atomic writes, JSON with NumPy types |
| `utils/metadata.py` | Vector/raster/CSV metadata, software and hardware info, `LineageManifest` |
| `ingestion/remote_download.py` | `Downloader`: retries (429/5xx/connection), fatal 4xx, timeouts, content checks, ArcGIS paging, WFS paging, THREDDS subsets |
| `ingestion/*_ingestion.py` | CSV (delimiter sniffing, coordinate columns, chunks), vector (GeoJSON/SHP/GPKG/Parquet/zipped SHP), shapefile sidecar checks, NetCDF→GeoTIFF, batch folder ingestion with duplicate detection |
| `ingestion/field_mapping.py` | Source → standard field names; unmapped fields kept in `attributes` |
| `validation/` | Pandera schemas, coordinate masks (range, null island, lat/lon swap, outside extent), geometry validity/type, duplicates, MAD outliers, referential integrity, HTML report template |
| `processing/` | Cleaning, CRS transforms and round-trip checks, spatial joins (point-in-polygon, nearest with metres), buffers, aggregation, raster clip/reproject/sample/zonal stats, per-sample integration |
| `pipelines/` | Phase handlers, domain pipelines, orchestrator, master pipeline |
| `database/` | Connection from environment, migrations with checksums, ORM models, COPY bulk loader, read-only query runner, named spatial queries |
| `monitoring/` | JSON-lines logging with run/step context, metrics (RSS sampler), report export, benchmarks |
| `visualization/` | Matplotlib maps (scale bar, north arrow, CRS, attribution), Folium map, Plotly charts, dashboard helpers |
| `app_pages/` | The nine Streamlit pages |

## Database design

```mermaid
erDiagram
    data_sources ||--o{ datasets : provides
    datasets ||--o{ geological_units : contains
    datasets ||--o{ geological_structures : contains
    datasets ||--o{ mineral_occurrences : contains
    datasets ||--o{ geochemical_samples : contains
    geochemical_samples ||--o{ geochemical_results : "has (sample_pk)"
    geochemical_samples ||--o| integrated_samples : "context for"
    datasets ||--o{ geophysical_measurements : contains
    datasets ||--o{ raster_layers : describes
    datasets ||--o{ geographic_boundaries : contains
    datasets ||--o{ data_quality_reports : "assessed by"
    pipeline_runs ||--o{ pipeline_step_runs : has
    pipeline_runs ||--o{ data_quality_reports : produced
```

- All geometries are `geometry(<type>, 4326)` with GiST indexes; tables queried by distance also have a
  GiST index on `geom::geography` so `ST_DWithin(..., metres)` is index-assisted.
- Natural keys are unique per dataset (`UNIQUE (dataset_id, source_feature_id)` etc.) – re-loads cannot
  duplicate rows.
- Measurements keep the source unit (`unit NOT NULL`); geochemical results are long-format with
  `below_detection` and `outlier_flag`; nothing is converted or deleted.
- Rasters are files (tiled, compressed GeoTIFF); the database stores path, checksum, grid and extent.
- Migrations: `sql/schema.sql` (001), `sql/indexes.sql` (002), `sql/migrations/003_views.sql` (003),
  recorded with checksums in `geodata.schema_migrations`; an edited applied migration is refused.

## Security

- No credentials in code or configuration files; connection from `GEODATA_DATABASE_URL` or `PG*`
  environment variables (`.env`, ignored by git and excluded from the ZIP).
- Displayed URLs hide the password; the dashboard shows host/port/database only.
- Dashboard SQL: single `SELECT`/`WITH` statement, keyword blocklist, executed in a `READ ONLY`
  transaction with a statement timeout and row limit – the database rejects writes even if the
  filter were bypassed. For production, use a read-only role (`config/database.yaml.example`).
- Docker Compose keeps PostGIS on an internal network without a published port; the dashboard is bound
  to `127.0.0.1`.

## Technology choices

| Need | Choice | Reason |
|---|---|---|
| Vector I/O | GeoPandas + pyogrio | Fast GDAL-based I/O, GeoParquet staging |
| Raster I/O | rasterio | Windowed reads, GDAL formats, NetCDF subdatasets |
| CRS | pyproj | Authority-based transforms; round-trip checks |
| Validation | Pandera + custom checks | Declarative schemas; domain rules (BDL, MAD) in code |
| DB access | SQLAlchemy 2 + psycopg 3 | COPY protocol for bulk loads; GeoAlchemy2 models document the schema |
| Orchestration | in-house (see `docs/research/comparative_analysis.md`) | 12 sequential steps on one machine; no extra service |
| Dashboard | Streamlit + Plotly + Folium | Python-only, quick to extend |
