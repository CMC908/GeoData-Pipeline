"""Shared fixtures.

ALL DATA CREATED IN THIS FILE IS SYNTHETIC TEST DATA. It exists only to test
code paths (including deliberately broken records) and is never written to
data/ or used as a substitute for real datasets.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from rasterio.transform import from_origin
from shapely.geometry import LineString, Point, Polygon

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SYNTHETIC = "SYNTHETIC TEST DATA - not a real observation"


@pytest.fixture
def cfg():
    from geodata_pipeline.utils.config_loader import load_config

    return load_config("australia")


@pytest.fixture
def synthetic_points() -> gpd.GeoDataFrame:
    """SYNTHETIC: 6 lon/lat points incl. a duplicate id, a null-island and an out-of-range point."""
    return gpd.GeoDataFrame(
        {"sample_id": ["S1", "S2", "S3", "S3", "S5", "S6"],
         "cu_ppm": [10.0, 12.0, 11.0, 9.0, 5000.0, np.nan],
         "note": [SYNTHETIC] * 6},
        geometry=[Point(139.5, -20.5), Point(139.6, -20.6), Point(139.7, -20.7), Point(139.7, -20.7),
                  Point(0, 0), Point(200, -20)], crs="EPSG:4283")


@pytest.fixture
def synthetic_polygons() -> gpd.GeoDataFrame:
    """SYNTHETIC: two adjacent squares and one self-intersecting 'bow-tie' polygon."""
    bowtie = Polygon([(139.0, -21.0), (139.2, -20.8), (139.2, -21.0), (139.0, -20.8), (139.0, -21.0)])
    return gpd.GeoDataFrame(
        {"unit_name": ["A", "B", "C"], "rock_type": ["INTRUSIVE UNIT", "STRATIFIED UNIT", "X"],
         "note": [SYNTHETIC] * 3},
        geometry=[Polygon([(139.4, -20.8), (139.65, -20.8), (139.65, -20.4), (139.4, -20.4)]),
                  Polygon([(139.65, -20.8), (139.9, -20.8), (139.9, -20.4), (139.65, -20.4)]), bowtie],
        crs="EPSG:4326")


@pytest.fixture
def synthetic_lines() -> gpd.GeoDataFrame:
    """SYNTHETIC: one north-south line at lon 139.55."""
    return gpd.GeoDataFrame({"name": ["F1"], "note": [SYNTHETIC]},
                            geometry=[LineString([(139.55, -21.0), (139.55, -20.0)])], crs="EPSG:4326")


@pytest.fixture
def synthetic_raster(tmp_path) -> Path:
    """SYNTHETIC: 100 x 100 GeoTIFF (EPSG:4283, 0.01 deg cells) whose value = column index; one nodata cell."""
    from geodata_pipeline.ingestion.raster_ingestion import NODATA, write_geotiff

    arr = np.tile(np.arange(100, dtype="float32"), (100, 1))
    arr[0, 0] = NODATA
    return write_geotiff(tmp_path / "synthetic.tif", arr, from_origin(139.0, -20.0, 0.01, 0.01), "EPSG:4283")


@pytest.fixture
def synthetic_csv(tmp_path) -> Path:
    """SYNTHETIC: semicolon CSV with a below-detection value and an unparseable coordinate."""
    p = tmp_path / "synthetic.csv"
    pd.DataFrame({"SAMPLE_ID": ["A", "B", "C"], "LONGITUDE": ["139.5", "139.6", "bad"],
                  "LATITUDE": [-20.5, -20.6, -20.7], "CU_PPM": ["12", "<5", "-1"],
                  "NOTE": [SYNTHETIC] * 3}).to_csv(p, sep=";", index=False)
    return p


def postgis_engine():
    """Engine for the integration-test database, or None if PostGIS is not reachable."""
    from geodata_pipeline.database.connection import check_connection, create_database_if_missing, get_engine

    name = os.environ.get("GEODATA_TEST_DB", "geodata_test")
    try:
        create_database_if_missing(name)
        eng = get_engine(name)
        st = check_connection(eng)
        if not st["ok"]:
            return None
        with eng.begin() as c:
            from sqlalchemy import text

            c.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        return eng
    except Exception:  # noqa: BLE001
        return None
