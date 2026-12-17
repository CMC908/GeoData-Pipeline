-- GeoData Pipeline - example spatial queries (read-only).
-- Run with: psql "$DATABASE_URL" -f sql/example_queries.sql
-- All metre distances use geography (ellipsoidal) - never raw degrees.
SET search_path = geodata, public;

-- 1. Copper occurrences inside the Mount Isa Province boundary.
SELECT o.source_site_id, o.name, o.main_commodity, o.deposit_size
FROM mineral_occurrences o
JOIN geographic_boundaries b ON ST_Intersects(o.geom, b.geom)
WHERE o.main_commodity = 'Cu' AND b.name ILIKE '%Mount Isa%'
ORDER BY o.source_site_id
LIMIT 20;

-- 2. Geochemical samples within 500 m of a mapped fault, with their Cu value.
SELECT s.sample_id, r.value AS cu_ppm,
       ROUND(MIN(ST_Distance(s.geom::geography, f.geom::geography))::numeric, 1) AS fault_distance_m
FROM geochemical_samples s
JOIN geochemical_results r ON r.sample_pk = s.sample_pk AND r.element = 'Cu'
JOIN geological_structures f ON ST_DWithin(s.geom::geography, f.geom::geography, 500)
GROUP BY s.sample_id, r.value
ORDER BY cu_ppm DESC NULLS LAST
LIMIT 20;

-- 3. Everything inside a bounding box (west, south, east, north).
SELECT 'occurrence' AS kind, COUNT(*) FROM mineral_occurrences
 WHERE geom && ST_MakeEnvelope(139.4, -21.0, 139.6, -20.6, 4326)
UNION ALL
SELECT 'geochem sample', COUNT(*) FROM geochemical_samples
 WHERE geom && ST_MakeEnvelope(139.4, -21.0, 139.6, -20.6, 4326)
UNION ALL
SELECT 'gravity station', COUNT(DISTINCT station_id) FROM geophysical_measurements
 WHERE geom && ST_MakeEnvelope(139.4, -21.0, 139.6, -20.6, 4326);

-- 4. Spatial coverage: area of each rock type (km2, projected GDA94 / MGA 54) and share of the region.
SELECT rock_type,
       ROUND(SUM(ST_Area(ST_Transform(geom, 28354)))::numeric / 1e6, 1) AS area_km2,
       ROUND(100 * SUM(ST_Area(ST_Transform(geom, 28354))) /
             SUM(SUM(ST_Area(ST_Transform(geom, 28354)))) OVER (), 1) AS pct
FROM geological_units
GROUP BY rock_type
ORDER BY area_km2 DESC;

-- 5. Overlapping datasets: pairs of dataset extents that intersect, with overlap share.
SELECT a.dataset_key AS dataset_a, b.dataset_key AS dataset_b,
       ROUND((100 * ST_Area(ST_Intersection(a.extent, b.extent)::geography) /
              NULLIF(ST_Area(a.extent::geography), 0))::numeric, 1) AS pct_of_a_overlapped
FROM datasets a JOIN datasets b
  ON a.dataset_id < b.dataset_id AND a.region_id = b.region_id AND ST_Intersects(a.extent, b.extent)
ORDER BY dataset_a, dataset_b;

-- 6. Gravity coverage: stations per 10 km grid cell (projected).
SELECT ST_SnapToGrid(ST_Transform(geom, 28354), 10000) AS cell, COUNT(DISTINCT station_id) AS stations
FROM geophysical_measurements
WHERE measurement_type = 'bouguer_anomaly_infinite_slab'
GROUP BY cell ORDER BY stations DESC LIMIT 10;
