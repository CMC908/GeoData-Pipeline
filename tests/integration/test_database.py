"""PostGIS integration tests. They use a separate database (default ``geodata_test``,
override with GEODATA_TEST_DB) and are skipped when PostgreSQL/PostGIS is unavailable.
Rows inserted here are SYNTHETIC TEST DATA and the schema is dropped afterwards."""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import psycopg
import pytest
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from geodata_pipeline.database import bulk_loader as bl
from geodata_pipeline.database.connection import readonly
from geodata_pipeline.database.migrations import MIGRATIONS, applied_migrations, drop_schema, migrate
from geodata_pipeline.database.spatial_queries import NAMED_QUERIES, UnsafeQueryError, run_named, run_readonly
from tests.conftest import SYNTHETIC, postgis_engine

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engine():
    eng = postgis_engine()
    if eng is None:
        pytest.skip("PostgreSQL with PostGIS not available")
    drop_schema(eng)
    migrate(eng)
    yield eng
    drop_schema(eng)
    eng.dispose()


@pytest.fixture
def dataset(engine):
    with engine.begin() as c:
        sid = bl.upsert_source(c, "synthetic", "about:synthetic-test", "n/a", SYNTHETIC)
        did = bl.upsert_dataset(c, sid, "test_region", "synthetic_points", {"title": SYNTHETIC,
                                "data_type": "geochemical", "target_table": "geochemical_samples"},
                                {"record_count": 3, "raw_sha256": "x"})
    yield did
    with engine.begin() as c:
        c.execute(text("DELETE FROM geodata.datasets WHERE dataset_id = :d"), {"d": did})


def test_migrations_idempotent(engine):
    assert migrate(engine) == []
    assert sorted(applied_migrations(engine)) == [m[0] for m in MIGRATIONS]


def test_gist_indexes_exist(engine):
    with engine.connect() as c:
        tables = {r[0] for r in c.execute(text(
            "SELECT tablename FROM pg_indexes WHERE schemaname='geodata' AND indexdef ILIKE '%gist%'"))}
    assert {"geological_units", "geological_structures", "mineral_occurrences", "geochemical_samples",
            "geophysical_measurements", "geographic_boundaries"} <= tables


def _samples(n=3):
    return gpd.GeoDataFrame({"sample_id": [f"T{i}" for i in range(n)], "sample_type": "synthetic",
                             "attributes": [{"note": SYNTHETIC}] * n},
                            geometry=[Point(139.5 + i / 100, -20.5) for i in range(n)], crs="EPSG:4326")


def test_copy_load_and_srid(engine, dataset):
    with engine.begin() as c:
        n = bl.replace_dataset_rows(c, "geochemical_samples", dataset, _samples(), ["sample_id", "sample_type",
                                                                                   "attributes", "geom"])
    assert n == 3
    with engine.connect() as c:
        srid, valid = c.execute(text("SELECT DISTINCT ST_SRID(geom), bool_and(ST_IsValid(geom)) FROM "
                                     "geodata.geochemical_samples WHERE dataset_id=:d GROUP BY 1"),
                                {"d": dataset}).one()
        note = c.execute(text("SELECT attributes->>'note' FROM geodata.geochemical_samples WHERE dataset_id=:d "
                              "LIMIT 1"), {"d": dataset}).scalar()
    assert srid == 4326 and valid and note == SYNTHETIC


def test_reload_replaces_not_duplicates(engine, dataset):
    cols = ["sample_id", "sample_type", "attributes", "geom"]
    for _ in range(2):
        with engine.begin() as c:
            bl.replace_dataset_rows(c, "geochemical_samples", dataset, _samples(), cols)
    with engine.connect() as c:
        assert bl.table_count(c, "geochemical_samples", dataset) == 3


def test_transaction_rolls_back_on_error(engine, dataset):
    cols = ["sample_id", "sample_type", "attributes", "geom"]
    with engine.begin() as c:
        bl.replace_dataset_rows(c, "geochemical_samples", dataset, _samples(), cols)
    bad = _samples().assign(sample_id=["A", "A", "B"])  # violates UNIQUE (dataset_id, sample_id)
    # COPY runs on the raw psycopg connection, so the driver's own error type is raised
    with pytest.raises((IntegrityError, DBAPIError, psycopg.Error)), engine.begin() as c:
        bl.replace_dataset_rows(c, "geochemical_samples", dataset, bad, cols)
    with engine.connect() as c:  # the original rows survive
        assert bl.table_count(c, "geochemical_samples", dataset) == 3


def test_geochem_results_referential_integrity(engine, dataset):
    cols = ["sample_id", "sample_type", "attributes", "geom"]
    with engine.begin() as c:
        bl.replace_dataset_rows(c, "geochemical_samples", dataset, _samples(), cols)
        res = pd.DataFrame({"sample_id": ["T0", "T1"], "element": "Cu", "value": [1.0, 2.0], "unit": "ppm",
                            "source_column": "CU_PPM", "method": None, "technique": None,
                            "below_detection": False, "outlier_flag": False})
        assert bl.load_geochem_results(c, dataset, res) == 2
    with pytest.raises(ValueError, match="referential integrity"), engine.begin() as c:
        bl.load_geochem_results(c, dataset, res.assign(sample_id=["T0", "NOPE"]))


def test_constraints_reject_bad_rows(engine, dataset):
    with pytest.raises((IntegrityError, DBAPIError)), engine.begin() as c:  # wrong geometry type for the column
        c.execute(text("INSERT INTO geodata.geochemical_samples (dataset_id, sample_id, geom) VALUES "
                       "(:d, 'X', ST_GeomFromText('LINESTRING(0 0, 1 1)', 4326))"), {"d": dataset})
    with pytest.raises((IntegrityError, DBAPIError)), engine.begin() as c:  # unknown dataset (foreign key)
        c.execute(text("INSERT INTO geodata.geochemical_samples (dataset_id, sample_id, geom) VALUES "
                       "(999999, 'X', ST_SetSRID(ST_MakePoint(139, -20), 4326))"))


def test_spatial_queries_use_metres(engine, dataset):
    """A synthetic sample ~111 m from a synthetic fault is found at 500 m and not at 50 m."""
    with engine.begin() as c:
        sid = bl.upsert_source(c, "synthetic", "about:synthetic-faults", "n/a", SYNTHETIC)
        fid = bl.upsert_dataset(c, sid, "test_region", "synthetic_faults",
                                {"title": SYNTHETIC, "data_type": "geological",
                                 "target_table": "geological_structures"}, {})
        bl.replace_dataset_rows(c, "geochemical_samples", dataset, _samples(1), ["sample_id", "sample_type",
                                                                                 "attributes", "geom"])
        f = gpd.GeoDataFrame({"source_feature_id": ["F1"], "name": ["F"]},
                             geometry=[LineString([(139.5, -20.499), (139.6, -20.499)])],
                             crs=4326)
        f["geometry"] = f.geometry.apply(lambda g: __import__("shapely").MultiLineString([g]))
        bl.replace_dataset_rows(c, "geological_structures", fid, f, ["source_feature_id", "name", "geom"])
    sql = ("SELECT count(*) AS n FROM geodata.geochemical_samples s JOIN geodata.geological_structures f "
           "ON ST_DWithin(s.geom::geography, f.geom::geography, :d) WHERE s.dataset_id = :sd")
    assert run_readonly(engine, sql, {"d": 500, "sd": dataset})["n"].iloc[0] == 1
    assert run_readonly(engine, sql, {"d": 50, "sd": dataset})["n"].iloc[0] == 0
    with engine.begin() as c:
        c.execute(text("DELETE FROM geodata.datasets WHERE dataset_id = :d"), {"d": fid})


def test_boundary_query(engine):
    with engine.begin() as c:
        sid = bl.upsert_source(c, "synthetic", "about:synthetic-boundary", "n/a", SYNTHETIC)
        bid = bl.upsert_dataset(c, sid, "test_region", "synthetic_boundary",
                                {"title": SYNTHETIC, "data_type": "geographic",
                                 "target_table": "geographic_boundaries"},
                                {})
        poly = MultiPolygon([Polygon([(139, -21), (140, -21), (140, -20), (139, -20)])])
        bl.replace_dataset_rows(c, "geographic_boundaries", bid,
                                gpd.GeoDataFrame({"name": ["Synthetic Shire"], "boundary_type": "test"},
                                                 geometry=[poly], crs=4326), ["name", "boundary_type", "geom"])
    df = run_named(engine, "occurrences_in_boundary", {"boundary": "Synthetic%", "commodity": ""})
    assert len(df) == 0  # query runs; no synthetic occurrences were loaded
    assert set(NAMED_QUERIES) >= {"occurrences_in_boundary", "samples_near_faults", "data_in_bbox"}
    with engine.begin() as c:
        c.execute(text("DELETE FROM geodata.datasets WHERE dataset_id = :d"), {"d": bid})


def test_readonly_transaction_blocks_writes(engine):
    with pytest.raises(DBAPIError), readonly(engine) as c:
        c.execute(text("CREATE TABLE geodata.should_not_exist (a int)"))
    with pytest.raises(UnsafeQueryError):
        run_readonly(engine, "DELETE FROM geodata.datasets")


def test_record_run_and_quality(engine):
    run = {"run_id": "test-run-0001", "region_id": "test_region", "pipeline": "test", "status": "succeeded",
           "started_utc": "2026-01-01T00:00:00Z", "finished_utc": "2026-01-01T00:01:00Z", "software": {},
           "metrics": {"x": 1}}
    steps = [{"order": 1, "name": "a", "status": "succeeded", "attempts": 1, "started_utc": run["started_utc"],
              "finished_utc": run["finished_utc"], "duration_s": 1.0, "cpu_s": 1.0, "peak_memory_mb": 10.0,
              "records": 5, "message": None}]
    bl.record_run(engine, run, steps)
    bl.record_run(engine, run, steps)  # idempotent
    with engine.begin() as c:
        bl.save_quality_report(c, run["run_id"], None, "synthetic", {
            "total_records": 3, "valid_records": 2, "invalid_records": 1, "missing_values_total": 0,
            "duplicate_records": 0, "geometry_errors": 0, "crs_problems": 0, "flagged_outliers": 0, "warnings": 0},
            {"note": SYNTHETIC})
        assert c.execute(text("SELECT count(*) FROM geodata.pipeline_step_runs WHERE run_id = :r"),
                         {"r": run["run_id"]}).scalar() == 1
    with pytest.raises((IntegrityError, DBAPIError)), engine.begin() as c:  # valid + invalid must equal total
        bl.save_quality_report(c, None, None, "bad", {
            "total_records": 3, "valid_records": 3, "invalid_records": 1, "missing_values_total": 0,
            "duplicate_records": 0, "geometry_errors": 0, "crs_problems": 0, "flagged_outliers": 0,
            "warnings": 0}, {})
