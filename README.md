# GeoData Pipeline

**Automated geospatial data engineering and scientific data integration.**

GeoData Pipeline downloads public geoscience datasets for a region and checks every record. It then
cleans, standardises and integrates the data, loads it into PostgreSQL/PostGIS and reports quality,
lineage and performance. A Streamlit dashboard shows the results.

The configured and tested region is the **Mount Isa–Cloncurry copper district, Queensland, Australia**.
It draws on nine real datasets from the Geological Survey of Queensland, the Queensland Department of
Resources and Geoscience Australia, all licensed CC BY 4.0.

A second region, the **Copperbelt, Zambia**, runs on seven real open datasets (USGS, NOAA,
Copernicus, geoBoundaries). These are much coarser and less complete than the Queensland data: there
is no open geochemistry or fault data, and the geology is 1:5,000,000. See
[Limitations of the open Zambian data](docs/zambia_adaptation.md#limitations-of-the-open-zambian-data).

> New here? Read [START_HERE.md](START_HERE.md). For what was tested and what was not, see
> [COMPLETION_REPORT.md](COMPLETION_REPORT.md).

![Overview map](outputs/maps/mount_isa/overview_map.png)

## What it does

| Stage | Implementation |
|---|---|
| Acquire | ArcGIS REST (paged), OGC WFS 2.0 (paged), THREDDS subsets, local files. Includes retries with exponential backoff, timeouts, content checks, ETag/sidecar caching, SHA-256 checksums and offline mode |
| Ingest | CSV (delimiter and coordinate detection, chunked reading), GeoJSON, Shapefile (with sidecar checks), GeoPackage, GeoParquet, NetCDF/GeoTIFF. Also batch folder ingestion with duplicate detection and recoverable failures |
| Validate | Pandera schemas, required fields, missing values, duplicates, coordinate checks (range, null island, lat/lon swap, outside extent), CRS, geometry validity and type, plausible ranges, robust outliers, below-detection values, referential integrity. Reports in JSON, CSV, HTML and PNG; records are flagged, never deleted |
| Clean and transform | Text and ID normalisation, `make_valid` repair, removal of degenerate geometries and exact duplicates, reprojection (storage EPSG:4326, measurement EPSG:28354), metric areas, lengths and distances, raster to GeoTIFF |
| Integrate | For each geochemical sample: the containing geology unit, nearest fault, nearest Cu occurrence and nearest gravity station (with distances in metres), plus magnetics and elevation at the sample. Coverage and sampling bias are reported |
| Store | PostGIS schema of 14 tables plus 3 views, with primary and foreign keys, CHECK and UNIQUE constraints, GiST indexes (geometry and geography), checksummed migrations, COPY bulk loading, one transaction per dataset, and incremental reloads |
| Orchestrate | 12-step master pipeline with per-step retries, checkpoints, resume, metrics, run history (JSON and DB), and an `--every` scheduler or cron/Task Scheduler |
| Trace | Lineage manifest: source, licence, raw SHA-256, every transformation step with run ID, outputs with checksums, software versions, configuration hash |
| Measure | Benchmarks on real data (5 repeats, median and IQR, hardware listed), covering CSV reading, vector formats, raster windowing, INSERT vs COPY, and GiST vs no index |
| Present | Streamlit app with 9 pages: Overview, Dataset Explorer, Map Viewer, Pipeline Control Center, Data Quality, Database Explorer (read-only), Performance Analytics, Data Export, and Zambia Adaptation |

## Quick start

```bash
./setup_linux.sh                    # Windows: powershell -ExecutionPolicy Bypass -File setup_windows.ps1
./run_linux.sh pipeline --no-db     # works without a database
./run_linux.sh dashboard            # http://localhost:8501
```

With PostgreSQL and PostGIS: set the connection in `.env`, then run `./run_linux.sh init-db && ./run_linux.sh pipeline`.
Full instructions: [Linux/macOS](docs/installation_linux.md) · [Windows](docs/installation_windows.md) · [Docker](docker-compose.yml).

## Results (Mount Isa run, 2026-12-17)

| Dataset | Table | Records validated (rasters: valid cells) | Invalid (flagged) | Outliers flagged |
|---|---|---|---|---|
| dem | raster_layers | 186,913 | 0 | 0 |
| faults | geological_structures | 56,529 | 0 | 0 |
| geochemistry | geochemical_samples | 3,493 | 0 | 161 |
| geology | geological_units | 44,489 | 0 | 0 |
| gravity_stations | geophysical_measurements | 27,679 | 0 | 889 |
| local_government_areas | geographic_boundaries | 4 | 0 | 0 |
| magnetics | raster_layers | 518,241 | 0 | 0 |
| mineral_occurrences | mineral_occurrences | 2,520 | 0 | 0 |
| province | geographic_boundaries | 4 | 0 | 0 |

- Geochemistry also holds 23,221 per-element results. Gravity also holds 83,037 measurements.
- Integration of the 3,493 geochemical samples:
  - geology unit matched 3,477;
  - Cu occurrence within 20 km 3,416;
  - gravity station within 5 km 3,493;
  - magnetics and DEM values sampled for 3,493.
- CRS round trip (EPSG:4326 → EPSG:28354 → EPSG:4326): the maximum error is below 1 mm.
- Full reprocessing without the database: about 12 s, with the network blocked (`--offline --full`). Peak memory was 1.19 GB.
- Benchmarks (5 repeats, median), from `outputs/benchmarks/performance_report.md`:
  - GeoParquet reads 3.5× faster than GeoPackage and 14× faster than GeoJSON.
  - A windowed raster read is 2.8× faster for a local area, but no faster when the samples cover the whole grid.
- PostGIS load (PostgreSQL 18.7 + PostGIS 3.7.0):
  - 216,766 rows in 3.9 s with COPY. An unchanged rerun takes 0.2 s.
  - `validate_outputs.py`: 81/81 checks passed.
  - COPY is 5.8× faster than row-by-row INSERT.
  - The GiST index makes the "samples within 500 m of a fault" query 2,199× faster (0.066 s vs 145 s).
- Tests: 101 passed (unit, integration with PostGIS, performance). ruff and mypy are clean.

## Results (Zambia Copperbelt run, open data, 2026-12-17)

`python scripts/run_pipeline.py --region zambia` completes all 12 steps; `validate_outputs.py --region
zambia`: 65/65 checks passed.

| Dataset | Source | Records |
|---|---|---|
| geology | USGS surficial geology of Africa, 1:5M | 5 polygons |
| mineral_occurrences | USGS MRDS | 47 sites (42 Cu) |
| mining_areas | USGS Copperbelt mining extent, 1 km grid | 329 cells (247 large-scale, 82 artisanal/small-scale) |
| magnetics | NOAA EMAG2v3 | 66 × 48 cells (~3.6 km) |
| dem | Copernicus GLO-90 (6 tiles) | 2,640 × 1,920 cells |
| provinces / districts | geoBoundaries ZMB | 4 / 15 |

With no open geochemistry, the integrated table is built on the 47 MRDS sites: geology matched 47/47,
a mining cell within 10 km for 42/47 (median 814 m), and magnetics and elevation for all 47.
**The results show that the pipeline works on Zambian data, not that open data support exploration
analysis.** For example, 97 % of the study area is a single "Precambrian" geology polygon.


## Project structure

```
GeoData-Pipeline/
├── app.py                         Streamlit dashboard (9 pages in src/geodata_pipeline/app_pages)
├── config/                        default.yaml · australia.yaml · zambia.yaml · zambia_template.yaml · database.yaml.example
├── data/                          raw/ (downloads + .meta.json) · staging/ (GeoParquet) · processed/ · exports/ · samples/
├── docs/                          architecture · methodology · data_dictionary · installation · user_guide ·
│                                  zambia_adaptation · troubleshooting · research/ · datasets/
├── notebooks/                     01 dataset exploration · 02 spatial processing · 03 database analysis (executed)
├── outputs/                       reports/ · maps/ · logs/ · benchmarks/ · screenshots/
├── scripts/                       download_datasets · initialize_database · run_pipeline · validate_outputs ·
│                                  benchmark_pipeline · verify_installation · package_project
├── sql/                           schema.sql · indexes.sql · migrations/ · example_queries.sql
├── src/geodata_pipeline/          ingestion · validation · processing · database · pipelines · monitoring ·
│                                  visualization · utils · app_pages
├── tests/                         unit · integration (PostGIS) · performance
├── Dockerfile · docker-compose.yml · .github/workflows/tests.yml
└── setup_linux.sh · run_linux.sh · setup_windows.ps1 · run_windows.bat
```

## Documentation

- [Architecture](docs/architecture.md) – Mermaid diagrams of the system, the 12 steps and the database
- [Methodology](docs/methodology.md) – validation rules, CRS handling, integration and limitations
- [Data dictionary](docs/data_dictionary.md) · [Dataset catalog](docs/datasets/dataset_catalog.md)
- [Comparative analysis](docs/research/comparative_analysis.md) of 7 related systems, and the orchestration decision
- [User guide](docs/user_guide.md) · [Troubleshooting](docs/troubleshooting.md) · [Zambia adaptation](docs/zambia_adaptation.md)
- [Performance report](outputs/benchmarks/performance_report.md)

## Screenshots

These are real screenshots of the running dashboard (headless Chrome, 2026-12-17), stored in `outputs/screenshots/`.

| Overview | Data Quality | Database Explorer |
|---|---|---|
| ![](outputs/screenshots/p1_overview.png) | ![](outputs/screenshots/p5_data_quality.png) | ![](outputs/screenshots/p6_database_explorer.png) |

## Data and licences

The software is licensed under MIT (see [LICENSE](LICENSE)). The data are third-party and licensed
CC BY 4.0. Required attribution: *Contains data from the Geological Survey of Queensland and the
Department of Resources (State of Queensland, CC BY 4.0) and Geoscience Australia (Commonwealth of
Australia, CC BY 4.0).*

## Security

The repository contains no credentials. The database connection comes from environment variables (`.env`,
which git ignores and which is excluded from the release ZIP). Displayed connection details hide the
password. Dashboard SQL runs read-only: one SELECT statement, inside a READ ONLY transaction, with a
timeout and a row limit. In Docker the database has no published port.
