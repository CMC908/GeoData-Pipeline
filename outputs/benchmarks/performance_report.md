# Performance report

Generated 2026-12-17T08:36:12+00:00 by `scripts/benchmark_pipeline.py` in 8 s.
Every variant was run **2 times after one untimed warm-up**; the tables give the
median, inter-quartile range (IQR), min, max and coefficient of variation (CV) of wall time.
"Memory increase" is the median rise in the process's resident memory (RSS, sampled every
50 ms) above its level when the run started - an approximation; short runs may be under-sampled.
All inputs are the project's real staged data for **Mount Isa - Cloncurry corridor, Queensland, Australia**.
Database benchmarks run inside transactions that are rolled back.

## Environment

| item | value |
|---|---|
| platform | macOS-26.6-arm64-arm-64bit |
| CPU | arm (10 physical / 10 logical cores) |
| memory | 17.2 GB |
| Python | 3.12.16 |
| GeoPandas / Shapely / pyogrio | 1.2.1 / 2.2.0 / 0.13.0 |
| rasterio / GDAL | 1.5.2 / 3.12.2 |
| pandas / NumPy | 2.3.3 / 2.5.5 |
| psycopg / SQLAlchemy | 3.3.10 / 2.1.10 |

## Findings

- **raster_sampling_all_samples** (3,493 points): windowed read is 0.9x the speed of a full-band read (values above 1x mean faster); results identical: True.
- **raster_sampling_local_area** (371 points): windowed read is 2.8x the speed of a full-band read (values above 1x mean faster); results identical: True.
- **vector formats** (read, fastest first): GeoParquet 0.035 s / 10.46 MB, GeoPackage 0.099 s / 31.74 MB, Shapefile 0.123 s / 49.05 MB, GeoJSON 0.486 s / 41.26 MB
- **csv_reading** (16.5 MB file): full read 0.049 s (memory increase 9.8 MB), chunked (50,000 rows) 0.048 s (memory increase 0.0 MB)

- Database benchmarks not run (--no-db).

## Results

### csv_reading

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb |
|---|---|---|---|---|---|---|---|---|
| full read | 518,241 | 0.0493 | 0.0017 | 0.0476 | 0.051 | 3.4 | 10511987.8 | 9.8 |
| chunked (50,000 rows) | 518,241 | 0.0478 | 0.0003 | 0.0474 | 0.0481 | 0.7 | 10853214.7 | 0.0 |

### vector_write

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb | file_mb |
|---|---|---|---|---|---|---|---|---|---|
| GeoJSON | 44,476 | 0.7583 | 0.0118 | 0.7465 | 0.7701 | 1.6 | 58652.2 | 2.8 | 41.26 |
| Shapefile | 44,476 | 0.246 | 0.0039 | 0.2421 | 0.2499 | 1.6 | 180796.7 | 0.0 | 49.05 |
| GeoPackage | 44,476 | 0.2252 | 0.0007 | 0.2245 | 0.2259 | 0.3 | 197495.6 | 0.1 | 31.74 |
| GeoParquet | 44,476 | 0.0601 | 0.0007 | 0.0594 | 0.0608 | 1.2 | 740033.3 | 16.9 | 10.46 |

### vector_read

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb | file_mb |
|---|---|---|---|---|---|---|---|---|---|
| GeoJSON | 44,476 | 0.4865 | 0.0013 | 0.4852 | 0.4878 | 0.3 | 91420.3 | 22.6 | 41.26 |
| Shapefile | 44,476 | 0.1227 | 0.0009 | 0.1218 | 0.1235 | 0.7 | 362625.4 | 19.8 | 49.05 |
| GeoPackage | 44,476 | 0.0988 | 0.0011 | 0.0976 | 0.0999 | 1.2 | 450389.9 | 17.6 | 31.74 |
| GeoParquet | 44,476 | 0.035 | 0.0013 | 0.0337 | 0.0364 | 3.9 | 1268930.1 | 13.7 | 10.46 |

### raster_sampling_all_samples

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb | identical_results |
|---|---|---|---|---|---|---|---|---|---|
| windowed read | 3,493 | 0.01 | 0.0001 | 0.01 | 0.0101 | 0.5 | 347562.2 | 0.1 | 1 |
| full-band read | 3,493 | 0.0095 | 0.0001 | 0.0094 | 0.0095 | 0.5 | 369629.6 | 0.1 | 1 |

### raster_sampling_local_area

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb | identical_results |
|---|---|---|---|---|---|---|---|---|---|
| windowed read | 371 | 0.003 | 0.0 | 0.003 | 0.003 | 0.0 | 123666.7 | 0.1 | 1 |
| full-band read | 371 | 0.0085 | 0.0 | 0.0085 | 0.0085 | 0.0 | 43647.1 | 0.0 | 1 |

## Query plan (indexed)

```
not run
```

## Limitations

- Single machine, single run of 2 repeats; timings vary with background load (see CV column).
- The no-index query variant uses fewer repeats (at most 3) because it is slow.
- Row-by-row and executemany baselines are limited to at most 20,000 rows to keep run time bounded.
- Results describe this dataset size; relative differences grow or shrink with data volume.
