# Methodology

This document explains *how* data are acquired, checked, transformed and integrated, and the
reasoning behind each rule. Numbers quoted are from the Mount Isa run of 2026-12-17
(`outputs/reports/mount_isa/`).

## 1. Principles

1. **Real data only.** Every record comes from a public service listed in
   `docs/datasets/dataset_catalog.md`. Synthetic data exist only inside `tests/` and are labelled
   `SYNTHETIC TEST DATA`.
2. **Flag, don't delete.** Validation never changes records. Problems become issues in the quality
   report and per-record flags. The only removals are (a) empty geometries, (b) geometries that collapse
   to a lower dimension when repaired (cannot be stored in a polygon/line column) and (c) byte-identical
   duplicates – each counted, and the IDs of (b) are listed in the lineage manifest.
3. **Keep units and identifiers.** Measurements keep their source unit; source IDs are kept as text;
   unmapped source fields are kept in a JSON `attributes` column.
4. **Metric operations in a projected CRS.** Distances, buffers, areas and lengths are computed in
   EPSG:28354 (GDA94 / MGA zone 54) or with PostGIS `geography`; never from degrees.
5. **Reproducibility.** The configuration snapshot, its hash, input SHA-256s, software versions and
   every transformation step are recorded per run.

## 2. Acquisition

| Service type | Method | Robustness |
|---|---|---|
| ArcGIS REST (GSQ, QLD Resources) | POST `query` with bbox envelope, `outSR=4283`, paged by `objectid` (1,000/page) after an ID-only request | Retries on 429/5xx/connection errors with exponential backoff (2 s → 60 s cap, `Retry-After` honoured); 400/401/403/404/410 fail immediately; per-request timeouts; feature count checked against the ID list |
| OGC WFS 2.0 (GA geochemistry) | `GetFeature` GeoJSON, bbox in the CRS's lat/lon axis order, `count`/`startIndex` paging with `sortBy` for stable pages | Same retry policy; HTML/XML error pages rejected by a content check |
| THREDDS NCSS (GA grids) | Subset by bbox with `horizStride`, NetCDF-4 | Same; NetCDF magic bytes checked |

Each raw file is written atomically with a `.meta.json` sidecar (request, final URL, time, SHA-256, size,
ETag/Last-Modified). A later run with the same request reuses the file (or sends a conditional request
when the server provided validators). `--offline` uses only cached files and fails clearly if one is missing.

## 3. Validation (step 04)

For each vector dataset, after field mapping:

| Check | Rule | Outcome |
|---|---|---|
| Required fields | configured `required` columns present and non-null | error, record invalid |
| Missing values | null/empty per field | count per field; warning when > 50 % missing |
| Schema / types | Pandera schema per target table (`lazy=True`, all failures collected); numeric parse errors | error/warning with examples |
| Duplicate IDs | repeated natural key (first kept, repeats flagged) | warning |
| Duplicate records | identical attributes **and** geometry (WKB) | warning; removed at step 05 |
| CRS | missing CRS; CRS differs from the expected source CRS | error / warning |
| Coordinates | missing, out of range (|lon|>180, |lat|>90), null island (0,0), likely lat/lon swap, outside the study bbox | record invalid (outside-bbox: warning, since polygons crossing the edge are legitimate) |
| Geometry | invalid (OGC), wrong type for the table, extent overlap with the bbox | warning (repairable) |
| Plausible ranges | e.g. gravity values within physical limits; depths ≥ 0 | warning |
| Outliers | robust modified z-score (Iglewicz & Hoaglin 1993): `0.6745·(x − median)/MAD`, threshold 3.5, on log₁₀ for concentrations (positively skewed), on raw values for gravity | `outlier_flag`, never removed |
| Below detection | `<x` strings → value x, flag; negative numbers (GA convention for "below detection limit") → value kept, flag | `below_detection` |
| Referential integrity | every geochemical result's `sample_id` exists among samples; every dataset has a source | error |

Rasters: grid structure, CRS presence (the GA NetCDF subsets carry no grid mapping, so GDAL reports a
placeholder sphere; the provider-documented GDA94 is assigned and reported as a CRS issue) and nodata share.

Reports are exported as `quality_report.json`, `quality_summary.csv`, `quality_issues.csv`,
`quality_report.html` (+ PNG chart and per-dataset `flags_*.csv`) and stored in
`geodata.data_quality_reports`. The database row enforces `valid + invalid = total`.

**Results (Mount Isa):** 0 invalid records in any dataset; 108 geology and 13 fault geometries repaired;
13 + 13 degenerate features removed; geochemistry: 3,339 below-detection results and 199 outlier flags
across 23,221 results; gravity: 889 outlier flags; fault names missing for most features; gravity
reliability empty for all stations.

## 4. Cleaning and standardisation (step 05)

Trim and collapse whitespace; empty strings → null; IDs as trimmed text; drop empty geometries;
`shapely.make_valid` for invalid geometries, keeping the dominant-dimension part of any resulting
collection; drop degenerate results; drop byte-identical duplicates; promote polygons/lines to Multi*
so each table has a single geometry type.

## 5. Coordinate transformation (step 06)

- Source CRS: EPSG:4283 (GDA94). The GA WFS GeoJSON omits its CRS; the declared EPSG:4283 is justified by
  comparing geometry with the records' own GDA94 latitude/longitude fields (max difference 5×10⁻⁷°).
- Storage CRS: EPSG:4326. PROJ's GDA94→WGS 84 transformation here is the null/ballpark transformation
  (difference < 2 m in 2026, below the accuracy of the source data); this is a deliberate, documented
  choice for interoperability.
- Projected CRS for measurement: EPSG:28354. Area (km²) and length (km) are stored for polygons and lines.
- **Accuracy check:** 1,500 staged points are transformed 4326 → 28354 → 4326 → 28354 each run; the maximum
  round-trip discrepancy is logged (2.8×10⁻⁹ m).
- Rasters are **not** reprojected for analysis (reprojection resamples and alters measured values);
  points are transformed into the raster's CRS for sampling. `raster_processing.reproject_raster` and
  `clip_raster` exist for export and are unit-tested.

## 6. Integration (step 07)

Base: every geochemical sample (3,493). For each sample, preserving `sample_id` and all analyte values
(wide, one column per analyte with the unit in the name, e.g. `cu_ppm`, `au_ppb`, `fe2o3t_wtpct`):

| Context | Method | Coverage (Mount Isa) |
|---|---|---|
| Geology unit, rock-type class | point-in-polygon (`intersects`); if a point is on a shared boundary the first polygon is kept and `geology_n_matches` records the count | 3,477 matched, 16 outside mapped polygons, 15 on boundaries |
| Distance to nearest fault | `sjoin_nearest` in EPSG:28354 | all; median 455 m |
| Nearest Cu occurrence | nearest Cu-main-commodity MINOCC site within 20 km | 3,416 matched; median 2.46 km |
| Nearest gravity station + Bouguer anomaly | nearest within 5 km | all; median 399 m |
| Magnetics (nT), elevation (m) | value of the raster cell containing the sample (no interpolation) | 3,493 / 3,493 (magnetics), 3,489 (DEM) |

**Sampling bias** is reported, not corrected: on a 10 km grid, 234 of 380 cells contain samples (38 %
empty) and the busiest 10 % of cells hold 42 % of samples – samples follow roads, outcrop and known
prospects. Any statistic over the integrated table describes *the sampled locations*, not the area.

Outputs: `data/processed/<region>/integrated_samples.{parquet,csv}`, `integration_coverage.json`, and
the `geodata.integrated_samples` table (one row per sample, keyed by `sample_pk`).

## 7. Database load and validation (steps 08–09)

Load: migrations → for each dataset, upsert `data_sources`/`datasets` (licence, raw SHA-256, extent,
version info), then in the same transaction delete that dataset's rows and COPY the new ones (psycopg 3
COPY protocol, hex EWKB geometries). Geochemical results are linked to `sample_pk` and refused if any
`sample_id` is unknown. Unchanged datasets (same raw SHA-256 and row count) are skipped.

Validation: row counts equal staged counts (results too); `ST_IsValid` and `ST_SRID = 4326` for every
geometry table; features entirely outside the bbox counted; GiST indexes present; datasets have sources;
integrated rows present. Any count or validity error fails the run.

## 8. Lineage

`data/processed/<region>/lineage_manifest.json` – per dataset: source (provider, URL, licence), raw file
(path, SHA-256, size, download time, HTTP validators), ordered steps with run id, timestamp and counts,
and outputs (path, SHA-256). Global: config snapshot path and hash, software versions, last run id.
`outputs/reports/<region>/run_<id>.json` holds each run's step metrics.

## 9. Performance evaluation

`scripts/benchmark_pipeline.py` compares alternatives on the real staged data, 5 repeats after a warm-up,
reporting median, IQR, min/max, CV and memory increase, with hardware and software versions:
CSV full vs chunked read; GeoJSON/Shapefile/GeoPackage/GeoParquet read/write; windowed vs full raster
sampling; row-by-row INSERT vs `executemany` vs COPY; GiST-indexed vs unindexed spatial queries.
Results: `outputs/benchmarks/performance_report.md`.

## 10. Known limitations

- Interpreted geology (beneath cover) and generalised geometries (~20 m) – not field observations.
- Magnetics downloaded at 3× stride (~270 m cells) to limit size.
- No levelling or datum harmonisation between geochemical surveys beyond what GA has applied.
- GDA94 → WGS 84 treated as a null transformation (metre-level); not suitable for survey-grade work.
- Outlier flags are statistical; they mark values for review and may include genuine mineralisation.
