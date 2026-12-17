-- GeoData Pipeline - analytical views (migration 003).
SET search_path = geodata, public;

-- Geochemical results joined to their sample location (units preserved).
CREATE OR REPLACE VIEW v_geochem_results AS
SELECT s.sample_pk, s.sample_id, d.region_id, s.material_class, s.group_type,
       r.element, r.value, r.unit, r.below_detection, r.outlier_flag, s.geom
FROM geochemical_results r
JOIN geochemical_samples s USING (sample_pk)
JOIN datasets d USING (dataset_id);

-- Record counts and extents per dataset (coverage overview).
CREATE OR REPLACE VIEW v_dataset_coverage AS
SELECT d.region_id, d.dataset_key, d.title, d.data_type, d.target_table, d.record_count,
       ROUND((ST_Area(d.extent::geography) / 1e6)::numeric, 1) AS extent_km2,
       s.provider, s.licence, d.loaded_at
FROM datasets d JOIN data_sources s USING (source_id);

-- Latest quality report per dataset.
CREATE OR REPLACE VIEW v_latest_quality AS
SELECT DISTINCT ON (dataset_key) *
FROM data_quality_reports
ORDER BY dataset_key, created_at DESC;
