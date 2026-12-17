-- GeoData Pipeline - spatial database schema (migration 001).
-- PostgreSQL 14+ with PostGIS 3+. All geometries are stored in EPSG:4326
-- (WGS 84 lon/lat). Distances/areas are computed with geography casts or in
-- a projected CRS - never from raw degrees. Re-runnable (IF NOT EXISTS).

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS geodata;
SET search_path = geodata, public;

-- Provenance -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS data_sources (
    source_id    serial PRIMARY KEY,
    provider     text NOT NULL,
    url          text NOT NULL UNIQUE,
    licence      text NOT NULL,
    attribution  text,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS datasets (
    dataset_id    serial PRIMARY KEY,
    source_id     integer NOT NULL REFERENCES data_sources (source_id) ON DELETE RESTRICT,
    region_id     text NOT NULL,
    dataset_key   text NOT NULL,
    title         text NOT NULL,
    data_type     text NOT NULL CHECK (data_type IN ('geological', 'geochemical', 'geophysical',
                                                     'geographic', 'elevation', 'mineral_occurrence')),
    target_table  text NOT NULL,
    file_format   text,
    source_crs    text,
    storage_crs   text NOT NULL DEFAULT 'EPSG:4326',
    record_count  integer CHECK (record_count >= 0),
    raw_path      text,
    raw_sha256    char(64),
    downloaded_at timestamptz,
    loaded_at     timestamptz NOT NULL DEFAULT now(),
    version_info  jsonb NOT NULL DEFAULT '{}'::jsonb,
    extent        geometry(Polygon, 4326),
    UNIQUE (region_id, dataset_key)
);

-- Geology ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS geological_units (
    unit_id           bigserial PRIMARY KEY,
    dataset_id        integer NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    source_feature_id text NOT NULL,
    unit_name         text NOT NULL,
    rock_type         text,
    dominant_rock     text,
    lithology         text,
    age               text,
    map_symbol        text,
    area_km2          double precision CHECK (area_km2 >= 0),
    attributes        jsonb NOT NULL DEFAULT '{}'::jsonb,
    geom              geometry(MultiPolygon, 4326) NOT NULL,
    UNIQUE (dataset_id, source_feature_id)
);

CREATE TABLE IF NOT EXISTS geological_structures (
    structure_id      bigserial PRIMARY KEY,
    dataset_id        integer NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    source_feature_id text NOT NULL,
    name              text,
    structure_type    text,
    description       text,
    mapping_scale     text,
    length_km         double precision CHECK (length_km >= 0),
    attributes        jsonb NOT NULL DEFAULT '{}'::jsonb,
    geom              geometry(MultiLineString, 4326) NOT NULL,
    UNIQUE (dataset_id, source_feature_id)
);

-- Mineral occurrences ------------------------------------------------------
CREATE TABLE IF NOT EXISTS mineral_occurrences (
    occurrence_id     bigserial PRIMARY KEY,
    dataset_id        integer NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    source_site_id    text NOT NULL,
    name              text,
    main_commodity    text,
    commodities       text,
    site_type         text,
    mine_status       text,
    deposit_size      text,
    location_method   text,
    location_accuracy text,
    attributes        jsonb NOT NULL DEFAULT '{}'::jsonb,
    geom              geometry(Point, 4326) NOT NULL,
    UNIQUE (dataset_id, source_site_id)
);

-- Geochemistry (samples + long-format results; units preserved) -------------
CREATE TABLE IF NOT EXISTS geochemical_samples (
    sample_pk       bigserial PRIMARY KEY,
    dataset_id      integer NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    sample_id       text NOT NULL,
    site_id         text,
    sample_type     text,
    material_class  text,
    group_type      text,
    lithology       text,
    analysis_date   text,
    top_depth_m     double precision CHECK (top_depth_m >= 0),
    base_depth_m    double precision CHECK (base_depth_m >= 0),
    attributes      jsonb NOT NULL DEFAULT '{}'::jsonb,
    geom            geometry(Point, 4326) NOT NULL,
    UNIQUE (dataset_id, sample_id)
);

CREATE TABLE IF NOT EXISTS geochemical_results (
    result_id        bigserial PRIMARY KEY,
    sample_pk        bigint NOT NULL REFERENCES geochemical_samples (sample_pk) ON DELETE CASCADE,
    element          text NOT NULL,
    value            double precision,
    unit             text NOT NULL,
    source_column    text NOT NULL,
    method           text,
    technique        text,
    below_detection  boolean NOT NULL DEFAULT false,
    outlier_flag     boolean NOT NULL DEFAULT false,
    UNIQUE (sample_pk, element)
);

-- Geophysics -----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS geophysical_measurements (
    measurement_id   bigserial PRIMARY KEY,
    dataset_id       integer NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    station_id       text NOT NULL,
    measurement_type text NOT NULL,
    value            double precision,
    unit             text NOT NULL,
    elevation_m      double precision,
    reliability      double precision,
    outlier_flag     boolean NOT NULL DEFAULT false,
    geom             geometry(Point, 4326) NOT NULL,
    UNIQUE (dataset_id, station_id, measurement_type)
);

CREATE TABLE IF NOT EXISTS raster_layers (
    layer_id         serial PRIMARY KEY,
    dataset_id       integer NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    layer_key        text NOT NULL,
    unit             text,
    file_path        text NOT NULL,
    file_sha256      char(64) NOT NULL,
    crs              text NOT NULL,
    width            integer NOT NULL CHECK (width > 0),
    height           integer NOT NULL CHECK (height > 0),
    resolution_x     double precision NOT NULL,
    resolution_y     double precision NOT NULL,
    nodata_fraction  double precision CHECK (nodata_fraction BETWEEN 0 AND 1),
    stats            jsonb NOT NULL DEFAULT '{}'::jsonb,
    extent           geometry(Polygon, 4326) NOT NULL,
    UNIQUE (dataset_id, layer_key)
);

-- Geography ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS geographic_boundaries (
    boundary_id    bigserial PRIMARY KEY,
    dataset_id     integer NOT NULL REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    name           text NOT NULL,
    boundary_type  text,
    age            text,
    area_km2       double precision CHECK (area_km2 >= 0),
    attributes     jsonb NOT NULL DEFAULT '{}'::jsonb,
    geom           geometry(MultiPolygon, 4326) NOT NULL
);

-- Integrated analytical dataset ------------------------------------------------
CREATE TABLE IF NOT EXISTS integrated_samples (
    sample_pk                    bigint PRIMARY KEY REFERENCES geochemical_samples (sample_pk) ON DELETE CASCADE,
    region_id                    text NOT NULL,
    geology_unit_name            text,
    geology_rock_type            text,
    geology_n_matches            integer,
    fault_distance_m             double precision,
    nearest_occurrence_site_id   text,
    nearest_occurrence_commodity text,
    occurrence_distance_m        double precision,
    gravity_station_id           text,
    gravity_bouguer_um_s2        double precision,
    gravity_distance_m           double precision,
    magnetics_nt                 double precision,
    elevation_m                  double precision,
    run_id                       text
);

-- Pipeline execution history and data quality ----------------------------------
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id         text PRIMARY KEY,
    region_id      text NOT NULL,
    pipeline       text NOT NULL,
    status         text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'partial')),
    started_at     timestamptz NOT NULL,
    finished_at    timestamptz,
    config_sha256  char(64),
    software       jsonb NOT NULL DEFAULT '{}'::jsonb,
    metrics        jsonb NOT NULL DEFAULT '{}'::jsonb,
    error          text
);

CREATE TABLE IF NOT EXISTS pipeline_step_runs (
    step_run_id    bigserial PRIMARY KEY,
    run_id         text NOT NULL REFERENCES pipeline_runs (run_id) ON DELETE CASCADE,
    step_order     integer NOT NULL,
    step_name      text NOT NULL,
    status         text NOT NULL CHECK (status IN ('succeeded', 'failed', 'skipped')),
    attempts       integer NOT NULL DEFAULT 1 CHECK (attempts >= 1),
    started_at     timestamptz NOT NULL,
    finished_at    timestamptz,
    duration_s     double precision,
    records_out    bigint,
    peak_memory_mb double precision,
    message        text,
    UNIQUE (run_id, step_order)
);

CREATE TABLE IF NOT EXISTS data_quality_reports (
    report_id         bigserial PRIMARY KEY,
    run_id            text REFERENCES pipeline_runs (run_id) ON DELETE SET NULL,
    dataset_id        integer REFERENCES datasets (dataset_id) ON DELETE CASCADE,
    dataset_key       text NOT NULL,
    total_records     integer NOT NULL CHECK (total_records >= 0),
    valid_records     integer NOT NULL CHECK (valid_records >= 0),
    invalid_records   integer NOT NULL CHECK (invalid_records >= 0),
    missing_values    integer NOT NULL DEFAULT 0,
    duplicate_records integer NOT NULL DEFAULT 0,
    geometry_errors   integer NOT NULL DEFAULT 0,
    crs_problems      integer NOT NULL DEFAULT 0,
    flagged_outliers  integer NOT NULL DEFAULT 0,
    warnings          integer NOT NULL DEFAULT 0,
    report            jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at        timestamptz NOT NULL DEFAULT now(),
    CHECK (valid_records + invalid_records = total_records)
);
