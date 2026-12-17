# Performance report

Generated 2026-12-17T09:49:21+00:00 by `scripts/benchmark_pipeline.py` in 602 s.
Every variant was run **5 times after one untimed warm-up**; the tables give the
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

- **db_loading_5k_rows**: COPY vs row-by-row INSERT 5.8x; COPY vs executemany 1.9x faster (median).
- **db_loading_83k_rows**: COPY only, 83,037 rows in 0.81 s median (102,313 rows/s); the row-by-row baselines are skipped above 20,000 rows to keep the run bounded.
- **query_samples_within_500m_of_faults**: GiST index 2199.4x faster than a sequential scan; both return the same count.
- **query_geology_in_bbox**: GiST index 9.5x faster than a sequential scan; both return the same count.
- **raster_sampling_all_samples** (3,493 points): windowed read is 1.0x the speed of a full-band read (values above 1x mean faster); results identical: True.
- **raster_sampling_local_area** (371 points): windowed read is 4.0x the speed of a full-band read (values above 1x mean faster); results identical: True.
- **vector formats** (read, fastest first): GeoParquet 0.035 s / 10.46 MB, GeoPackage 0.095 s / 31.74 MB, Shapefile 0.121 s / 49.05 MB, GeoJSON 0.484 s / 41.26 MB
- **csv_reading** (16.5 MB file): full read 0.046 s (memory increase 10.9 MB), chunked (50,000 rows) 0.045 s (memory increase 0.0 MB)



## Results

### csv_reading

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb |
|---|---|---|---|---|---|---|---|---|
| full read | 518,241 | 0.0462 | 0.0006 | 0.0457 | 0.0467 | 0.8 | 11217337.7 | 10.9 |
| chunked (50,000 rows) | 518,241 | 0.0446 | 0.0002 | 0.0446 | 0.045 | 0.4 | 11619753.4 | 0.0 |

### vector_write

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb | file_mb |
|---|---|---|---|---|---|---|---|---|---|
| GeoJSON | 44,476 | 0.7676 | 0.0055 | 0.7641 | 0.7734 | 0.4 | 57941.6 | 0.0 | 41.26 |
| Shapefile | 44,476 | 0.2358 | 0.0143 | 0.2219 | 0.2445 | 3.7 | 188617.5 | 0.0 | 49.05 |
| GeoPackage | 44,476 | 0.2268 | 0.0027 | 0.2251 | 0.2292 | 0.7 | 196102.3 | 0.0 | 31.74 |
| GeoParquet | 44,476 | 0.0577 | 0.0017 | 0.056 | 0.059 | 1.9 | 770814.6 | 17.2 | 10.46 |

### vector_read

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb | file_mb |
|---|---|---|---|---|---|---|---|---|---|
| GeoJSON | 44,476 | 0.4842 | 0.0041 | 0.4822 | 0.4878 | 0.5 | 91854.6 | 24.4 | 41.26 |
| Shapefile | 44,476 | 0.1209 | 0.0003 | 0.1207 | 0.1244 | 1.2 | 367874.3 | 20.2 | 49.05 |
| GeoPackage | 44,476 | 0.0947 | 0.0002 | 0.0945 | 0.0951 | 0.2 | 469651.5 | 18.1 | 31.74 |
| GeoParquet | 44,476 | 0.0349 | 0.0006 | 0.0337 | 0.0356 | 1.8 | 1274384.0 | 8.7 | 10.46 |

### raster_sampling_all_samples

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb | identical_results |
|---|---|---|---|---|---|---|---|---|---|
| windowed read | 3,493 | 0.0089 | 0.0001 | 0.0088 | 0.0089 | 0.6 | 392471.9 | 0.0 | 1 |
| full-band read | 3,493 | 0.0085 | 0.0001 | 0.0085 | 0.0086 | 0.6 | 410941.2 | 0.0 | 1 |

### raster_sampling_local_area

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb | identical_results |
|---|---|---|---|---|---|---|---|---|---|
| windowed read | 371 | 0.0019 | 0.0001 | 0.0018 | 0.002 | 3.9 | 195263.2 | 0.0 | 1 |
| full-band read | 371 | 0.0076 | 0.0001 | 0.0076 | 0.0077 | 0.6 | 48815.8 | 0.0 | 1 |

### db_loading_5k_rows

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb |
|---|---|---|---|---|---|---|---|---|
| row-by-row INSERT | 5,000 | 0.2554 | 0.0008 | 0.2543 | 0.2578 | 0.5 | 19577.1 | 0.0 |
| executemany | 5,000 | 0.0839 | 0.0062 | 0.079 | 0.0858 | 3.6 | 59594.8 | 0.0 |
| COPY | 5,000 | 0.0437 | 0.0037 | 0.0432 | 0.0482 | 4.7 | 114416.5 | 0.0 |

### db_loading_83k_rows

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb |
|---|---|---|---|---|---|---|---|---|
| COPY | 83,037 | 0.8116 | 0.0106 | 0.7652 | 0.8171 | 2.4 | 102312.7 | 0.0 |

### query_samples_within_500m_of_faults

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb |
|---|---|---|---|---|---|---|---|---|
| GiST index | 11,176 | 0.066 | 0.0002 | 0.0654 | 0.0667 | 0.6 | 169333.3 | 0.0 |
| no index (sequential scan) | 11,176 | 145.1612 | 1.6095 | 142.4096 | 145.6286 | 1.0 | 77.0 | 0.3 |

### query_geology_in_bbox

| variant | records | median_s | iqr_s | min_s | max_s | cv_pct | records_per_s | peak_mem_increase_mb |
|---|---|---|---|---|---|---|---|---|
| GiST index | 1,142 | 0.0017 | 0.0 | 0.0016 | 0.0018 | 3.7 | 671764.7 | 0.0 |
| no index (sequential scan) | 1,142 | 0.0161 | 0.0012 | 0.0154 | 0.0177 | 5.3 | 70931.7 | 0.0 |

## Query plan (indexed)

```
Aggregate  (cost=274534.26..274534.27 rows=1 width=8)
  ->  Nested Loop  (cost=0.41..274040.73 rows=197410 width=0)
        ->  Seq Scan on geochemical_samples s  (cost=0.00..121.93 rows=3493 width=32)
        ->  Index Scan using geological_structures_geog_gix on geological_structures f  (cost=0.41..78.36 rows=6 width=62)
              Index Cond: ((geom)::geography && _st_expand((s.geom)::geography, '500'::double precision))
              Filter: st_dwithin((s.geom)::geography, (geom)::geography, '500'::double precision, true)
```

## Limitations

- Single machine, single run of 5 repeats; timings vary with background load (see CV column).
- The no-index query variant uses fewer repeats (at most 3) because it is slow.
- Row-by-row and executemany baselines are limited to at most 20,000 rows to keep run time bounded.
- Results describe this dataset size; relative differences grow or shrink with data volume.
