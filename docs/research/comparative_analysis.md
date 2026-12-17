# Comparative analysis of geospatial data-integration systems

Purpose: position GeoData Pipeline against established systems that ingest, validate,
store and serve geoscience/geospatial data, and justify its design choices.

**Method and limits.** The comparison summarises each project's public documentation
and source repositories as known to the authors in December 2026. It is a design
review, not a benchmark: no system below was installed or measured for this project,
and version-specific details (supported formats, CI set-up) should be re-checked
against the linked documentation before relying on them.

## Summary table

| System | Organisation | Primary purpose | Storage | Processing model | Scales by |
|---|---|---|---|---|---|
| [Open Data Cube](https://www.opendatacube.org/) ([code](https://github.com/opendatacube/datacube-core)) | Open Data Cube community (founded by Geoscience Australia, CSIRO, NCI, CEOS) | Index and analyse large Earth-observation raster archives | PostgreSQL (or PostGIS) index of metadata; rasters stay as files/COGs in object storage | Python library + xarray/Dask; lazy loading of raster tiles | Dask clusters, cloud object storage |
| [GeoServer](https://geoserver.org/) | Open Source Geospatial Foundation (OSGeo) | Publish vector/raster data as OGC web services (WMS/WFS/WCS) | Reads PostGIS, Shapefile, GeoPackage, GeoTIFF, many others | Java servlet; on-request rendering and feature serving | Clustering, tile caching (GeoWebCache) |
| [pygeoapi](https://pygeoapi.io/) | OSGeo project | Python server for OGC API standards (Features, Coverages, Processes) | Pluggable providers: PostgreSQL/PostGIS, files via OGR/rasterio, Elasticsearch, etc. | Python (Flask/Starlette); processes via OGC API - Processes | Horizontal scaling behind a web server |
| [GeoNode](https://geonode.org/) | OSGeo community project | Spatial data infrastructure: catalogue, upload, metadata, maps, permissions | PostgreSQL/PostGIS + GeoServer | Django web application orchestrating GeoServer | Docker deployments, separate services |
| [Apache Airflow](https://airflow.apache.org/) | Apache Software Foundation | General workflow orchestration (DAGs) | Metadata DB (PostgreSQL/MySQL); data wherever tasks put it | Scheduler + workers executing Python/operator tasks | Celery/Kubernetes executors |
| [Prefect](https://www.prefect.io/) ([code](https://github.com/PrefectHQ/prefect)) | Prefect Technologies | Python-native workflow orchestration | Orchestration state in a server DB (SQLite/PostgreSQL) | Decorated Python flows/tasks with retries, caching, scheduling | Work pools / workers, cloud service |
| [Pangeo](https://pangeo.io/) | Community (NSF-funded origins) | Scalable analysis of large gridded geoscience data | Cloud-optimised formats (Zarr, NetCDF, COG) in object storage | Jupyter + xarray + Dask | Dask on HPC/cloud |

## System details

### 1. Open Data Cube (ODC)
- **Architecture.** A metadata index (PostgreSQL; PostGIS in newer index drivers) records
  datasets, products and measurements; pixel data stay in files (GeoTIFF/COG, NetCDF) on disk
  or object storage. Users query by product, time and extent and receive xarray objects.
- **Processing approach.** Lazy, chunked loading (Dask); reprojection/resampling on load; the
  "Digital Earth Australia" deployment by Geoscience Australia runs continental Landsat/Sentinel
  processing on it.
- **Formats.** Raster-centric (anything GDAL reads); vector data are not a first-class product.
- **Database.** PostgreSQL for the index only.
- **Scalability.** Proven at continental scale with Dask on HPC/cloud.
- **Testing.** pytest unit and integration tests; integration tests run against a real
  PostgreSQL database in CI (GitHub Actions).
- **Strengths.** Mature raster indexing; time-series analysis; strong Australian adoption.
- **Limitations for this project.** Heavy for a vector-dominated, multi-domain geology task;
  no built-in tabular QA of geochemistry; requires product/dataset YAML definitions per source.

### 2. GeoServer
- **Architecture.** Java web application; data stores (PostGIS, files) → layers → OGC services.
- **Processing approach.** Serving and rendering, not ETL. Limited server-side processing (WPS).
- **Formats.** Very broad via GeoTools/GDAL plug-ins.
- **Database.** Commonly PostGIS as the backing store.
- **Scalability.** Clustering and tile caching.
- **Testing.** JUnit test suites built with Maven, plus OGC CITE conformance tests.
- **Strengths.** Standards-compliant publishing; the de facto open-source map server.
- **Limitations.** Does not download, validate, clean or integrate data; it presumes a curated
  store such as the one this pipeline produces. A natural *downstream* consumer of our PostGIS schema.

### 3. pygeoapi
- **Architecture.** Lightweight Python server implementing OGC API standards; data access via
  provider plug-ins configured in YAML.
- **Processing approach.** On-request queries; custom processes exposed via OGC API - Processes.
- **Formats.** PostGIS, GeoJSON, CSV, GeoPackage/OGR, rasterio, xarray and others through providers.
- **Database.** Optional; PostgreSQL/PostGIS provider.
- **Scalability.** Stateless; scales behind a web server/load balancer.
- **Testing.** pytest suites in CI, including tests against a PostGIS service container.
- **Strengths.** Small, Python, standards-based; easy to put in front of this project's database.
- **Limitations.** Serving layer only; no acquisition, lineage or quality reporting.

### 4. GeoNode
- **Architecture.** Django application with PostgreSQL/PostGIS, GeoServer and a catalogue;
  deployed with Docker Compose.
- **Processing approach.** Upload → import into PostGIS/GeoServer → publish with metadata and
  permissions.
- **Formats.** Shapefile, GeoPackage, GeoTIFF, CSV and others accepted by its importer.
- **Database.** PostgreSQL (application) + PostGIS (data).
- **Scalability.** Service-oriented Docker deployments.
- **Testing.** Django test suites and Docker-based integration tests in CI.
- **Strengths.** Complete SDI with users, permissions and metadata editing.
- **Limitations.** Not an automated scientific ETL: no scheduled multi-source acquisition, no
  domain validation (e.g. geochemical detection limits), no integrated per-sample feature tables.

### 5. Apache Airflow
- **Architecture.** Scheduler, metadata database, workers and a web UI; pipelines are Python DAGs.
- **Processing approach.** Generic task orchestration with retries, SLAs, backfills; geospatial work
  is done by user code or provider operators.
- **Formats/DB.** Agnostic.
- **Scalability.** Celery/Kubernetes executors.
- **Testing.** Very large pytest suite; DAG integrity tests are a common user practice.
- **Strengths.** Industry standard for scheduled data pipelines.
- **Limitations.** Operationally heavy (scheduler + DB + workers) for a single-region scientific
  pipeline run on one workstation.

### 6. Prefect
- **Architecture.** Python flows/tasks with decorators; optional server/cloud for state and UI.
- **Processing approach.** Retries, caching, concurrency and schedules declared in Python.
- **Testing.** pytest-based; flows are unit-testable as functions.
- **Strengths.** Least ceremony of the orchestrators; good developer experience.
- **Limitations for this project.** Adds a dependency and (for the UI/scheduling) a server process,
  for features this project needs only in small part (ordered steps, retries, checkpoints).

### 7. Pangeo
- **Architecture.** A community stack (Jupyter, xarray, Dask, Zarr, intake) rather than one product.
- **Strengths.** Scales gridded analysis to petabytes on cloud/HPC.
- **Limitations.** Analysis environment, not a curated relational store with QA and lineage.

## What GeoData Pipeline takes from each

| Design choice in GeoData Pipeline | Inspired by / contrast with |
|---|---|
| Raster files stay as tiled GeoTIFFs; only their extent/metadata goes into PostGIS (`raster_layers`) | ODC's index-plus-files model |
| Relational, typed PostGIS schema with GiST indexes, ready to be published by GeoServer/pygeoapi | GeoServer/pygeoapi consume such stores |
| Source registration (`data_sources`, `datasets`) with licence, SHA-256 and extent | GeoNode/ODC metadata catalogues |
| Lightweight in-process orchestrator: ordered steps, retries with backoff, checkpoints, resume, per-step metrics | Prefect/Airflow concepts without their services |
| Config-driven regions (YAML) so the same code runs for Queensland or Zambia | ODC product definitions / pygeoapi YAML |
| Domain-specific validation (below-detection codes, MAD outliers on log10, coordinate swaps) | Not offered by any of the systems above |

## Orchestration decision: why not Prefect or Airflow

The pipeline has 12 sequential steps, runs on one machine, and needs per-step retries, resumable
checkpoints, timing/memory metrics and a run history. `pipelines/orchestrator.py` provides exactly
that in about 150 lines with unit tests (`tests/unit/test_orchestrator.py`), adds no service to
install, and works offline. Moving to Prefect later is straightforward because each step is already
a plain function `step(ctx) -> records`: each would become a `@task` and `run_master` a `@flow`.
Airflow would be justified only for many regions/pipelines on a shared scheduler.

## Gaps this project addresses

1. **End-to-end automation for multi-domain geoscience data** (geology, structure, occurrences,
   geochemistry, gravity, magnetics, elevation, boundaries) from public services to an integrated,
   validated per-sample table - the systems above cover either serving, orchestration or raster
   analysis, but not this chain.
2. **Scientific data-quality rules** that keep, rather than silently delete, problematic values
   (detection limits, outliers, invalid coordinates) and report them in JSON/CSV/HTML.
3. **Lineage** (SHA-256 of every input, transformation steps, software versions, configuration) in
   one manifest per run.
4. **Portability to data-poor regions** through a template configuration that separates what is
   implemented from what still needs data access (see `docs/zambia_adaptation.md`).
