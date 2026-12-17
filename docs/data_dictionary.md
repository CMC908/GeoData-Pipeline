# Data dictionary

Schema `geodata` (PostgreSQL + PostGIS). All geometries are EPSG:4326. Source of truth:
`sql/schema.sql`, `sql/indexes.sql`, `sql/migrations/003_views.sql`; ORM mirror:
`src/geodata_pipeline/database/models.py`.

Conventions: `attributes` (jsonb) holds every source field that is not mapped to a column, with its
original name and value. `*_id` text columns hold the provider's identifier unchanged.

## Provenance

### data_sources
| Column | Type | Description |
|---|---|---|
| source_id | serial PK | |
| provider | text | Organisation that publishes the data |
| url | text UNIQUE | Service endpoint used for download |
| licence | text | e.g. `CC BY 4.0` |
| attribution | text | Required attribution statement |
| created_at | timestamptz | |

### datasets
| Column | Type | Description |
|---|---|---|
| dataset_id | serial PK | |
| source_id | int FK → data_sources | RESTRICT on delete |
| region_id | text | e.g. `mount_isa` |
| dataset_key | text | key in the region YAML; UNIQUE with region_id |
| title | text | |
| data_type | text CHECK | geological · geochemical · geophysical · geographic · elevation · mineral_occurrence |
| target_table | text | table holding the records |
| file_format | text | detected raw format (geojson, netcdf, …) |
| source_crs / storage_crs | text | e.g. EPSG:4283 / EPSG:4326 |
| record_count | int ≥ 0 | rows loaded (1 for rasters) |
| raw_path, raw_sha256 | text, char(64) | raw file (project-relative) and checksum |
| downloaded_at, loaded_at | timestamptz | |
| version_info | jsonb | ETag/Last-Modified/feature count and cleaning statistics |
| extent | geometry(Polygon) | bounding box of the loaded data (GiST) |

## Thematic tables

### geological_units (polygons)
| Column | Type | Description / source field (Mount Isa) |
|---|---|---|
| unit_id | bigserial PK | |
| dataset_id | FK → datasets | CASCADE |
| source_feature_id | text | `objectid`; UNIQUE per dataset |
| unit_name | text NOT NULL | `ru_name` |
| rock_type | text | `rock_type` – GSQ unit class (STRATIFIED / INTRUSIVE / …) |
| dominant_rock | text | `dom_rock` |
| lithology | text | `lith_summ` |
| age | text | `age` |
| map_symbol | text | `map_symbol` |
| area_km2 | float ≥ 0 | computed in EPSG:28354 |
| attributes | jsonb | other source fields |
| geom | MultiPolygon | GiST |

### geological_structures (lines)
`structure_id` PK · `dataset_id` FK · `source_feature_id` (`objectid`) · `name` · `structure_type` (`type`) ·
`description` (`id_desc`) · `mapping_scale` (`scale`) · `length_km` (EPSG:28354) · `attributes` ·
`geom` MultiLineString (GiST on geometry and on `geom::geography`).

### mineral_occurrences (points)
| Column | Source field | Description |
|---|---|---|
| source_site_id | `site_no` | MINOCC site number; UNIQUE per dataset |
| name | `occur_name` | |
| main_commodity | `main_commodity_code` | e.g. `Cu`, `Au`, `Pb` |
| commodities | `all_commodities` | |
| site_type, mine_status, deposit_size | `site_type`, `mine_status`, `deposit_size` | |
| location_method, location_accuracy | `loc_method`, `loc_accuracy` | positional quality |
| geom | | Point (GiST + geography GiST) |

### geochemical_samples (points)
| Column | Source field (GA OreElements) | Description |
|---|---|---|
| sample_pk | bigserial PK | internal key used by results and integration |
| sample_id | `FINALISED_GEOCHEMISTRY_ID` | GA sample identifier; UNIQUE per dataset |
| site_id | `SITE_ID` | |
| sample_type, material_class, group_type, lithology | corresponding fields | |
| analysis_date | | as delivered (text) |
| top_depth_m, base_depth_m | | ≥ 0 when present |
| attributes | | all other fields incl. original wide analyte values and datum fields |
| geom | | Point |

### geochemical_results (long format)
| Column | Type | Description |
|---|---|---|
| result_id | bigserial PK | |
| sample_pk | FK → geochemical_samples | CASCADE |
| element | text | `Cu`, `Pb`, `Zn`, `Ag`, `Au`, `Co`, `Mo`, `Fe2O3T` |
| value | float | as reported (detection limit for `<x`; negatives kept) |
| unit | text NOT NULL | `ppm`, `ppb`, `wt%` – from the source column; never converted |
| source_column | text | e.g. `CU_PPM` |
| method, technique | text | from `*_METHOD`, `*_TECHNIQUE` |
| below_detection | bool | `<x` or negative value |
| outlier_flag | bool | robust z > 3.5 on log₁₀ |
UNIQUE (sample_pk, element).

### geophysical_measurements (points, long format)
| Column | Description |
|---|---|
| station_id | gravity station id (`objectid`; `station_no` is the survey number, kept in staging) |
| measurement_type | `bouguer_anomaly_infinite_slab`, `free_air_anomaly`, `observed_gravity` |
| value, unit | as delivered; unit `um/s2` (µm/s², gravity units) |
| elevation_m | `rl_ahd_m` (metres, AHD) |
| reliability | `stn_reliab` (empty in the source) |
| outlier_flag | robust z > 3.5 on raw values |
| geom | Point |
UNIQUE (dataset_id, station_id, measurement_type).

### raster_layers
`layer_key`, `unit` (nT, m), `file_path` (project-relative GeoTIFF), `file_sha256`, `crs`, `width`,
`height`, `resolution_x/y` (CRS units), `nodata_fraction` (0–1), `stats` (min/max/mean/valid cells),
`extent` Polygon.

### geographic_boundaries
`name` (LGA name or structural province name), `boundary_type` (`admintypename` / structural `rank`), `age`,
`area_km2`, `attributes`, `geom` MultiPolygon.

### integrated_samples (one row per geochemical sample)
| Column | Description |
|---|---|
| sample_pk | PK, FK → geochemical_samples |
| region_id, run_id | provenance |
| geology_unit_name, geology_rock_type | containing geology polygon |
| geology_n_matches | polygons containing the point (0 = outside mapped geology, >1 = on a boundary) |
| fault_distance_m | distance to nearest fault (EPSG:28354) |
| nearest_occurrence_site_id, nearest_occurrence_commodity, occurrence_distance_m | nearest Cu MINOCC site within 20 km |
| gravity_station_id, gravity_bouguer_um_s2, gravity_distance_m | nearest gravity station within 5 km |
| magnetics_nt, elevation_m | raster cell value at the sample |

## Operations

### pipeline_runs / pipeline_step_runs
Run id, region, pipeline, status (`running|succeeded|failed|partial`), start/end, configuration hash,
software versions (jsonb), metrics (jsonb), error; per step: order, name, status
(`succeeded|failed|skipped`), attempts, start/end, duration (s), records out, peak memory (MB), message.

### data_quality_reports
Per dataset per run: total / valid / invalid (CHECK valid + invalid = total), missing values, duplicates,
geometry errors, CRS problems, flagged outliers, warnings, full report (jsonb).

### schema_migrations
`version`, `name`, `checksum` (SHA-256 of the SQL file), `applied_at`.

## Views
- `v_geochem_results` – results joined to sample location and region.
- `v_dataset_coverage` – record counts, extent area (km², geodesic), provider and licence per dataset.
- `v_latest_quality` – most recent quality report per dataset.

## File outputs

| Path | Content |
|---|---|
| `data/raw/<region>/<key>/<key>.(geojson\|nc)` + `.meta.json` | raw downloads and their provenance |
| `data/staging/<region>/<key>.parquet` | cleaned GeoParquet (EPSG:4326) in the target-table layout |
| `data/staging/<region>/<key>__results.parquet`, `gravity_stations__stations.parquet` | extra tables |
| `data/staging/<region>/<key>.product.json` | counts, cleaning statistics, quality report, raw SHA-256, config hash |
| `data/processed/<region>/rasters/<key>.tif` | north-up tiled GeoTIFF, nodata −99999, native grid |
| `data/processed/<region>/integrated_samples.(parquet\|csv)` | integrated table; CSV adds `lon`, `lat` |
| `data/processed/<region>/lineage_manifest.json`, `config_used.yaml`, `integration_coverage.json` | provenance |
| `outputs/reports/<region>/quality/*` | quality reports (JSON, CSV, HTML, PNG, flags) |
| `outputs/reports/<region>/run_*.json`, `latest_run.json`, `run_history.jsonl`, `database_validation.json` | run records |
| `outputs/maps/<region>/*` | PNG maps and `interactive_map.html` |
| `outputs/logs/<region>/pipeline.jsonl` | structured logs (timestamp, level, run id, step, message) |
| `outputs/benchmarks/*` | benchmark results and `performance_report.md` |

### Integrated CSV columns
`sample_id, site_id, material_class, group_type`, analytes (`ag_ppm, au_ppb, co_ppm, cu_ppm, fe2o3t_wtpct,
mo_ppm, pb_ppm, zn_ppm` – empty when not analysed), `geology_unit_name, geology_rock_type,
geology_dominant_rock, geology_age, geology_n_matches`, `faults_source_feature_id, faults_distance_m`,
`mineral_occurrences_source_site_id, mineral_occurrences_main_commodity, mineral_occurrences_distance_m`,
`gravity_stations_station_id, gravity_stations_bouguer, gravity_stations_distance_m`, `magnetics_nT`,
`dem_m`, `lon`, `lat` (EPSG:4326).
