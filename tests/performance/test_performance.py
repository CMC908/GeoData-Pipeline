"""Performance regression tests on SYNTHETIC TEST DATA (fast, deterministic sizes).
Thresholds are generous; they catch order-of-magnitude regressions, not noise."""

from __future__ import annotations

import time

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest

from geodata_pipeline.monitoring.pipeline_metrics import measure
from geodata_pipeline.processing.spatial_joining import nearest, point_in_polygon
from geodata_pipeline.validation.quality_checks import mad_outliers

pytestmark = pytest.mark.performance
RNG = np.random.default_rng(42)


def _points(n):  # SYNTHETIC
    return gpd.GeoDataFrame({"id": np.arange(n)}, geometry=gpd.points_from_xy(RNG.uniform(139, 140.9, n),
                                                                              RNG.uniform(-21.5, -19.8, n)), crs=4326)


def test_nearest_join_scales(synthetic_lines):
    pts = _points(20_000)
    with measure("nearest") as m:
        out = nearest(pts, _points(5_000), "EPSG:28354", ["id"], "n")
    assert out["n_distance_m"].notna().all()
    assert m.wall_s < 10, f"nearest join of 20k x 5k took {m.wall_s:.1f}s"


def test_point_in_polygon_scales(synthetic_polygons):
    polys = synthetic_polygons.iloc[:2]
    with measure("pip") as m:
        point_in_polygon(_points(50_000), polys, ["unit_name"], "g")
    assert m.wall_s < 10


def test_mad_outliers_vectorised():
    v = pd.Series(RNG.lognormal(2, 1, 1_000_000))
    t0 = time.perf_counter()
    flags = mad_outliers(v)
    assert time.perf_counter() - t0 < 2 and 0 < flags.mean() < 0.05


def test_windowed_raster_sampling_faster_for_local_points(tmp_path):
    """SYNTHETIC 4000 x 4000 grid; points in a small corner -> the windowed read must win."""
    from rasterio.transform import from_origin

    from geodata_pipeline.ingestion.raster_ingestion import write_geotiff
    from geodata_pipeline.processing.raster_processing import sample_raster, sample_raster_full_read

    grid = write_geotiff(tmp_path / "big.tif", RNG.random((4000, 4000), dtype="float32"),
                         from_origin(139.0, -19.8, 0.0005, 0.0005), "EPSG:4283")
    pts = _points(5_000).cx[139.0:139.1, -20.0:-19.9]
    t = {}
    for name, f in (("window", sample_raster), ("full", sample_raster_full_read)):
        t0 = time.perf_counter()
        for _ in range(3):
            f(grid, pts)
        t[name] = time.perf_counter() - t0
    np.testing.assert_allclose(sample_raster(grid, pts), sample_raster_full_read(grid, pts))
    assert t["window"] < t["full"], t


def test_measure_reports_memory():
    with measure("alloc") as m:
        x = np.ones(20_000_000)  # ~160 MB, touched so it is resident
        x.sum()
    assert m.peak_rss_mb >= x.nbytes / 1e6
    assert m.wall_s > 0 and m.cpu_s >= 0
