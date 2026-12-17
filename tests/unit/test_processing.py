import numpy as np
import pytest
from shapely.geometry import Point

from geodata_pipeline.processing import coordinate_transformation as ct
from geodata_pipeline.processing import spatial_joining as sj
from geodata_pipeline.processing.data_cleaning import (
    clean_text,
    drop_exact_duplicates,
    parse_measurement,
    repair_geometries,
    to_multi,
)
from geodata_pipeline.processing.feature_extraction import analyte_wide, sampling_bias_summary
from geodata_pipeline.processing.raster_processing import (
    clip_raster,
    raster_stats,
    reproject_raster,
    sample_raster,
    sample_raster_full_read,
    zonal_stats,
)

PRJ = "EPSG:28354"


def test_parse_measurement_keeps_values():
    import pandas as pd

    v, bdl = parse_measurement(pd.Series(["12", "<5", "-1", None, "abc"]))
    assert v.tolist()[:3] == [12.0, 5.0, -1.0]
    assert bdl.tolist() == [False, True, True, False, False]


def test_clean_text():
    import pandas as pd

    out = clean_text(pd.DataFrame({"a": ["  x  y ", "", None]}))
    assert out["a"].iloc[0] == "x y" and pd.isna(out["a"].iloc[1])


def test_repair_and_multi(synthetic_polygons):
    fixed, n = repair_geometries(synthetic_polygons)
    assert n == 1 and fixed.is_valid.all()
    multi = to_multi(fixed)
    assert set(multi.geom_type) == {"MultiPolygon"}


def test_drop_exact_duplicates(synthetic_points):
    import pandas as pd

    g = pd.concat([synthetic_points, synthetic_points.iloc[[0]]])
    out, n = drop_exact_duplicates(g)
    assert n == 1 and len(out) == 6


def test_crs_round_trip_and_utm():
    assert ct.utm_crs_for(139.5, -20.5) == "EPSG:32754"
    err = ct.round_trip_error_m(np.array([139.5, 140.0]), np.array([-20.5, -21.0]), "EPSG:4283", PRJ)
    assert err < 1e-3


def test_to_crs_refuses_missing_crs(synthetic_points):
    with pytest.raises(ValueError):
        ct.to_crs(synthetic_points.set_crs(None, allow_override=True), PRJ)


def test_area_in_projected_crs(synthetic_polygons):
    a = ct.area_km2(synthetic_polygons.iloc[:1], PRJ)[0]
    # 0.25 deg x 0.4 deg at ~20.6 S is about 26 km x 44 km
    assert 1000 < a < 1300


def test_geodesic_distance():
    d = ct.geodesic_distance_m(139.0, -20.0, 140.0, -20.0)
    assert 104_000 < d < 105_000


def test_point_in_polygon(synthetic_points, synthetic_polygons):
    pts = synthetic_points.iloc[:3].to_crs(4326)
    out = sj.point_in_polygon(pts, synthetic_polygons.iloc[:2], ["unit_name"], "geol")
    assert out["geol_unit_name"].tolist() == ["A", "A", "B"]


def test_nearest_distance_in_metres(synthetic_points, synthetic_lines):
    out = sj.nearest(synthetic_points.iloc[:1].to_crs(4326), synthetic_lines, PRJ, ["name"], "f")
    # 0.05 deg of longitude at 20.5 S ~ 5.2 km
    assert 5000 < out["f_distance_m"].iloc[0] < 5400


def test_nearest_max_distance(synthetic_points, synthetic_lines):
    out = sj.nearest(synthetic_points.iloc[2:3].to_crs(4326), synthetic_lines, PRJ, ["name"], "f",
                     max_distance_m=1000)
    assert out["f_name"].isna().all()


def test_buffer_and_count(synthetic_points, synthetic_lines):
    pts = synthetic_points.iloc[:3].to_crs(4326)
    counts = sj.count_within_distance(pts, pts, 20_000, PRJ)
    assert counts.tolist() == [2, 3, 2]
    buf = sj.buffer_m(synthetic_lines, 1000, PRJ)
    assert buf.geom_type.iloc[0] == "Polygon" and buf.crs == synthetic_lines.crs


def test_filter_and_extent(synthetic_points):
    inside = sj.filter_bbox(synthetic_points.to_crs(4326), [139.0, -21.5, 140.9, -19.8])
    assert len(inside) == 4
    w, s, e, n = sj.extent(inside)
    assert w == pytest.approx(139.5) and n == pytest.approx(-20.5)


def test_raster_sampling_windowed_equals_full(synthetic_raster, synthetic_points):
    import geopandas as gpd

    # cell centres (0.005 deg offset) so no point sits on a cell edge; last point is far away
    pts = gpd.GeoDataFrame(geometry=[Point(139.505, -20.505), Point(139.605, -20.305), Point(139.995, -20.995),
                                     Point(145.0, -30.0)], crs="EPSG:4283")
    a = sample_raster(synthetic_raster, pts)
    b = sample_raster_full_read(synthetic_raster, pts)
    np.testing.assert_allclose(a, b)
    assert a[:3].tolist() == [50.0, 60.0, 99.0] and np.isnan(a[3])  # value = column index


def test_raster_nodata_and_outside(synthetic_raster):
    import geopandas as gpd

    pts = gpd.GeoDataFrame(geometry=[Point(139.0005, -20.0005), Point(150, -20)], crs="EPSG:4283")
    assert np.isnan(sample_raster(synthetic_raster, pts)).all()


def test_raster_clip_reproject_stats(tmp_path, synthetic_raster, synthetic_polygons):
    clipped = clip_raster(synthetic_raster, tmp_path / "c.tif", synthetic_polygons.geometry.iloc[0], "EPSG:4326")
    st = raster_stats(clipped)
    assert st["min"] >= 39 and st["max"] <= 66
    rp = reproject_raster(synthetic_raster, tmp_path / "r.tif", PRJ, resolution=2000)
    import rasterio

    with rasterio.open(rp) as src:
        assert src.crs.to_epsg() == 28354 and src.res == (2000.0, 2000.0)
    zs = zonal_stats(synthetic_raster, synthetic_polygons.iloc[:2], "unit_name")
    assert zs[0]["mean"] < zs[1]["mean"]


def test_analyte_wide_and_bias(synthetic_points):
    import pandas as pd

    res = pd.DataFrame({"sample_id": ["S1", "S1", "S2"], "element": ["Cu", "Au", "Cu"], "unit": ["ppm", "ppb", "ppm"],
                        "value": [1.0, 2.0, 3.0]})
    w = analyte_wide(res)
    assert w.loc["S1"].notna().sum() == 2 and w.loc["S2"].notna().sum() == 1
    s = sampling_bias_summary(synthetic_points.iloc[:4], PRJ, cell_km=10)
    assert s["cells_with_samples"] >= 1
