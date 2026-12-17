"""SQLAlchemy / GeoAlchemy2 models mirroring ``sql/schema.sql``.

The SQL files are the source of truth for DDL (applied by ``migrations.py``);
these models give typed ORM access for the dashboard and tests. An
integration test checks that every model column exists in the live database.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "geodata"


class Base(DeclarativeBase):
    __table_args__ = {"schema": SCHEMA}


class DataSource(Base):
    __tablename__ = "data_sources"
    source_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text, unique=True)
    licence: Mapped[str] = mapped_column(Text)
    attribution: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Dataset(Base):
    __tablename__ = "datasets"
    dataset_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.data_sources.source_id"))
    region_id: Mapped[str] = mapped_column(Text)
    dataset_key: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    data_type: Mapped[str] = mapped_column(Text)
    target_table: Mapped[str] = mapped_column(Text)
    file_format: Mapped[str | None] = mapped_column(Text)
    source_crs: Mapped[str | None] = mapped_column(Text)
    storage_crs: Mapped[str] = mapped_column(Text)
    record_count: Mapped[int | None] = mapped_column(Integer)
    raw_path: Mapped[str | None] = mapped_column(Text)
    raw_sha256: Mapped[str | None] = mapped_column(String(64))
    downloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    version_info: Mapped[dict[str, Any]] = mapped_column(JSONB)
    extent: Mapped[Any] = mapped_column(Geometry("POLYGON", srid=4326))


class GeologicalUnit(Base):
    __tablename__ = "geological_units"
    unit_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.datasets.dataset_id"))
    source_feature_id: Mapped[str] = mapped_column(Text)
    unit_name: Mapped[str] = mapped_column(Text)
    rock_type: Mapped[str | None] = mapped_column(Text)
    dominant_rock: Mapped[str | None] = mapped_column(Text)
    lithology: Mapped[str | None] = mapped_column(Text)
    age: Mapped[str | None] = mapped_column(Text)
    map_symbol: Mapped[str | None] = mapped_column(Text)
    area_km2: Mapped[float | None] = mapped_column(Float)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    geom: Mapped[Any] = mapped_column(Geometry("MULTIPOLYGON", srid=4326))


class GeologicalStructure(Base):
    __tablename__ = "geological_structures"
    structure_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.datasets.dataset_id"))
    source_feature_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    structure_type: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    mapping_scale: Mapped[str | None] = mapped_column(Text)
    length_km: Mapped[float | None] = mapped_column(Float)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    geom: Mapped[Any] = mapped_column(Geometry("MULTILINESTRING", srid=4326))


class MineralOccurrence(Base):
    __tablename__ = "mineral_occurrences"
    occurrence_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.datasets.dataset_id"))
    source_site_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    main_commodity: Mapped[str | None] = mapped_column(Text)
    commodities: Mapped[str | None] = mapped_column(Text)
    site_type: Mapped[str | None] = mapped_column(Text)
    mine_status: Mapped[str | None] = mapped_column(Text)
    deposit_size: Mapped[str | None] = mapped_column(Text)
    location_method: Mapped[str | None] = mapped_column(Text)
    location_accuracy: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    geom: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326))


class GeochemicalSample(Base):
    __tablename__ = "geochemical_samples"
    sample_pk: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.datasets.dataset_id"))
    sample_id: Mapped[str] = mapped_column(Text)
    site_id: Mapped[str | None] = mapped_column(Text)
    sample_type: Mapped[str | None] = mapped_column(Text)
    material_class: Mapped[str | None] = mapped_column(Text)
    group_type: Mapped[str | None] = mapped_column(Text)
    lithology: Mapped[str | None] = mapped_column(Text)
    analysis_date: Mapped[str | None] = mapped_column(Text)
    top_depth_m: Mapped[float | None] = mapped_column(Float)
    base_depth_m: Mapped[float | None] = mapped_column(Float)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    geom: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326))


class GeochemicalResult(Base):
    __tablename__ = "geochemical_results"
    result_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    sample_pk: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.geochemical_samples.sample_pk"))
    element: Mapped[str] = mapped_column(Text)
    value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(Text)
    source_column: Mapped[str] = mapped_column(Text)
    method: Mapped[str | None] = mapped_column(Text)
    technique: Mapped[str | None] = mapped_column(Text)
    below_detection: Mapped[bool] = mapped_column(Boolean)
    outlier_flag: Mapped[bool] = mapped_column(Boolean)


class GeophysicalMeasurement(Base):
    __tablename__ = "geophysical_measurements"
    measurement_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.datasets.dataset_id"))
    station_id: Mapped[str] = mapped_column(Text)
    measurement_type: Mapped[str] = mapped_column(Text)
    value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(Text)
    elevation_m: Mapped[float | None] = mapped_column(Float)
    reliability: Mapped[float | None] = mapped_column(Float)
    outlier_flag: Mapped[bool] = mapped_column(Boolean)
    geom: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326))


class RasterLayer(Base):
    __tablename__ = "raster_layers"
    layer_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.datasets.dataset_id"))
    layer_key: Mapped[str] = mapped_column(Text)
    unit: Mapped[str | None] = mapped_column(Text)
    file_path: Mapped[str] = mapped_column(Text)
    file_sha256: Mapped[str] = mapped_column(String(64))
    crs: Mapped[str] = mapped_column(Text)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    resolution_x: Mapped[float] = mapped_column(Float)
    resolution_y: Mapped[float] = mapped_column(Float)
    nodata_fraction: Mapped[float | None] = mapped_column(Float)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB)
    extent: Mapped[Any] = mapped_column(Geometry("POLYGON", srid=4326))


class GeographicBoundary(Base):
    __tablename__ = "geographic_boundaries"
    boundary_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    dataset_id: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.datasets.dataset_id"))
    name: Mapped[str] = mapped_column(Text)
    boundary_type: Mapped[str | None] = mapped_column(Text)
    age: Mapped[str | None] = mapped_column(Text)
    area_km2: Mapped[float | None] = mapped_column(Float)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB)
    geom: Mapped[Any] = mapped_column(Geometry("MULTIPOLYGON", srid=4326))


class IntegratedSample(Base):
    __tablename__ = "integrated_samples"
    sample_pk: Mapped[int] = mapped_column(ForeignKey(f"{SCHEMA}.geochemical_samples.sample_pk"), primary_key=True)
    region_id: Mapped[str] = mapped_column(Text)
    geology_unit_name: Mapped[str | None] = mapped_column(Text)
    geology_rock_type: Mapped[str | None] = mapped_column(Text)
    geology_n_matches: Mapped[int | None] = mapped_column(Integer)
    fault_distance_m: Mapped[float | None] = mapped_column(Float)
    nearest_occurrence_site_id: Mapped[str | None] = mapped_column(Text)
    nearest_occurrence_commodity: Mapped[str | None] = mapped_column(Text)
    occurrence_distance_m: Mapped[float | None] = mapped_column(Float)
    gravity_station_id: Mapped[str | None] = mapped_column(Text)
    gravity_bouguer_um_s2: Mapped[float | None] = mapped_column(Float)
    gravity_distance_m: Mapped[float | None] = mapped_column(Float)
    magnetics_nt: Mapped[float | None] = mapped_column(Float)
    elevation_m: Mapped[float | None] = mapped_column(Float)
    run_id: Mapped[str | None] = mapped_column(Text)


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    run_id: Mapped[str] = mapped_column(Text, primary_key=True)
    region_id: Mapped[str] = mapped_column(Text)
    pipeline: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    config_sha256: Mapped[str | None] = mapped_column(String(64))
    software: Mapped[dict[str, Any]] = mapped_column(JSONB)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)


class PipelineStepRun(Base):
    __tablename__ = "pipeline_step_runs"
    step_run_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey(f"{SCHEMA}.pipeline_runs.run_id"))
    step_order: Mapped[int] = mapped_column(Integer)
    step_name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_s: Mapped[float | None] = mapped_column(Float)
    records_out: Mapped[int | None] = mapped_column(BigInteger)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float)
    message: Mapped[str | None] = mapped_column(Text)


class DataQualityReport(Base):
    __tablename__ = "data_quality_reports"
    report_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey(f"{SCHEMA}.pipeline_runs.run_id"))
    dataset_id: Mapped[int | None] = mapped_column(ForeignKey(f"{SCHEMA}.datasets.dataset_id"))
    dataset_key: Mapped[str] = mapped_column(Text)
    total_records: Mapped[int] = mapped_column(Integer)
    valid_records: Mapped[int] = mapped_column(Integer)
    invalid_records: Mapped[int] = mapped_column(Integer)
    missing_values: Mapped[int] = mapped_column(Integer)
    duplicate_records: Mapped[int] = mapped_column(Integer)
    geometry_errors: Mapped[int] = mapped_column(Integer)
    crs_problems: Mapped[int] = mapped_column(Integer)
    flagged_outliers: Mapped[int] = mapped_column(Integer)
    warnings: Mapped[int] = mapped_column(Integer)
    report: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


ALL_MODELS = [DataSource, Dataset, GeologicalUnit, GeologicalStructure, MineralOccurrence, GeochemicalSample,
              GeochemicalResult, GeophysicalMeasurement, RasterLayer, GeographicBoundary, IntegratedSample,
              PipelineRun, PipelineStepRun, DataQualityReport]
