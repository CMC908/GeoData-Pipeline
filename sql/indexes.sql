-- GeoData Pipeline - indexes (migration 002).
-- GiST indexes on every geometry column, plus geography expression indexes
-- for metre-based ST_DWithin queries on point tables, and B-tree indexes on
-- foreign keys and common filters.
SET search_path = geodata, public;

CREATE INDEX IF NOT EXISTS geological_units_geom_gix      ON geological_units      USING gist (geom);
CREATE INDEX IF NOT EXISTS geological_structures_geom_gix ON geological_structures USING gist (geom);
CREATE INDEX IF NOT EXISTS mineral_occurrences_geom_gix   ON mineral_occurrences   USING gist (geom);
CREATE INDEX IF NOT EXISTS geochemical_samples_geom_gix   ON geochemical_samples   USING gist (geom);
CREATE INDEX IF NOT EXISTS geophysical_meas_geom_gix      ON geophysical_measurements USING gist (geom);
CREATE INDEX IF NOT EXISTS geographic_boundaries_geom_gix ON geographic_boundaries USING gist (geom);
CREATE INDEX IF NOT EXISTS datasets_extent_gix            ON datasets              USING gist (extent);
CREATE INDEX IF NOT EXISTS raster_layers_extent_gix       ON raster_layers         USING gist (extent);

-- Geography expression indexes: ST_DWithin(geom::geography, ..., metres) can use them.
CREATE INDEX IF NOT EXISTS mineral_occurrences_geog_gix ON mineral_occurrences USING gist ((geom::geography));
CREATE INDEX IF NOT EXISTS geochemical_samples_geog_gix ON geochemical_samples USING gist ((geom::geography));
CREATE INDEX IF NOT EXISTS geological_structures_geog_gix ON geological_structures USING gist ((geom::geography));

-- Foreign keys and filters.
CREATE INDEX IF NOT EXISTS geological_units_dataset_idx      ON geological_units (dataset_id);
CREATE INDEX IF NOT EXISTS geological_structures_dataset_idx ON geological_structures (dataset_id);
CREATE INDEX IF NOT EXISTS mineral_occurrences_dataset_idx   ON mineral_occurrences (dataset_id);
CREATE INDEX IF NOT EXISTS mineral_occurrences_commodity_idx ON mineral_occurrences (main_commodity);
CREATE INDEX IF NOT EXISTS geochemical_samples_dataset_idx   ON geochemical_samples (dataset_id);
CREATE INDEX IF NOT EXISTS geochemical_results_element_idx   ON geochemical_results (element, value);
CREATE INDEX IF NOT EXISTS geophysical_meas_type_idx         ON geophysical_measurements (dataset_id, measurement_type);
CREATE INDEX IF NOT EXISTS pipeline_step_runs_run_idx        ON pipeline_step_runs (run_id);
CREATE INDEX IF NOT EXISTS data_quality_reports_dataset_idx  ON data_quality_reports (dataset_id);
