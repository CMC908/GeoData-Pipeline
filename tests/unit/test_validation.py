import numpy as np
import pandas as pd

from geodata_pipeline.monitoring.quality_reporting import export_reports
from geodata_pipeline.validation.coordinate_validation import lonlat_masks, outside_extent, validate_coordinates
from geodata_pipeline.validation.dataset_validator import validate_dataset
from geodata_pipeline.validation.quality_checks import (
    Issue,
    QualityReport,
    duplicate_ids,
    duplicate_rows,
    mad_outliers,
    missing_values,
    referential_integrity,
)
from geodata_pipeline.validation.schema_validation import validate_schema
from geodata_pipeline.validation.spatial_validation import invalid_geometry_mask, validate_geometry


def test_missing_values():
    df = pd.DataFrame({"a": [1, None, 3], "b": ["x", "", None]})
    mv = missing_values(df)
    assert mv["a"] == 1 and mv["b"] >= 1


def test_duplicates(synthetic_points):
    assert duplicate_ids(synthetic_points, "sample_id").tolist() == [False, False, False, True, False, False]
    assert duplicate_rows(synthetic_points).sum() == 0  # values differ (9 vs 11)
    twice = pd.concat([synthetic_points.iloc[:1], synthetic_points.iloc[:1]])
    assert duplicate_rows(twice).tolist() == [False, True]


def test_mad_outliers_log_scale_flags_not_removes():
    v = pd.Series([10, 11, 12, 9, 10, 11, 5000, -1, np.nan], dtype=float)
    flags = mad_outliers(v, 3.5, log=True)
    assert len(flags) == len(v) and flags.tolist()[6] is True
    assert not flags.iloc[7] and not flags.iloc[8]  # non-positive and NaN are not scored


def test_mad_outliers_constant_series():
    assert not mad_outliers(pd.Series([5.0] * 10)).any()


def test_referential_integrity():
    assert referential_integrity(pd.Series(["a", "b", None]), {"a"}).tolist() == [False, True, False]


def test_lonlat_masks(synthetic_points):
    m = lonlat_masks(synthetic_points)
    assert m["null_island"].tolist()[4] and m["out_of_range"].tolist()[5]
    assert not m["missing_coordinates"].any()


def test_outside_extent(synthetic_points):
    assert outside_extent(synthetic_points, [139.0, -21.5, 140.9, -19.8]).tolist() == \
        [False, False, False, False, True, True]


def test_validate_coordinates_records_invalid(synthetic_points):
    rep = QualityReport("pts", len(synthetic_points))
    validate_coordinates(synthetic_points, rep, bbox=[139.0, -21.5, 140.9, -19.8], expected_crs="EPSG:4283")
    assert rep.invalid_records >= 2
    assert not rep.crs_problems


def test_crs_mismatch_reported(synthetic_points):
    rep = QualityReport("pts", len(synthetic_points))
    validate_coordinates(synthetic_points.set_crs(4326, allow_override=True), rep, expected_crs="EPSG:4283")
    assert rep.crs_problems


def test_invalid_geometry_detected(synthetic_polygons):
    assert invalid_geometry_mask(synthetic_polygons).tolist() == [False, False, True]
    rep = QualityReport("poly", 3)
    validate_geometry(synthetic_polygons, rep, expected="polygon")
    assert rep.geometry_errors == 1


def test_validate_dataset_end_to_end(cfg, synthetic_points):
    gdf = synthetic_points.rename(columns={"cu_ppm": "CU_PPM"})
    rep = validate_dataset("geochemistry", gdf, cfg["datasets"]["geochemistry"], cfg, measurement_columns=["CU_PPM"])
    s = rep.summary()
    assert s["total_records"] == 6
    assert s["valid_records"] + s["invalid_records"] == 6
    assert s["invalid_records"] >= 2  # null island + out of range
    assert any(i.check == "duplicate_id" for i in rep.issues)


def test_schema_validation_records_type_problems():
    df = pd.DataFrame({"sample_id": [None, "x"], "top_depth_m": ["a", 1.0]})
    rep = QualityReport("geochemistry", 2)
    out = validate_schema(df, "geochemical_samples", rep)
    assert out is df
    assert rep.issues


def test_report_export(tmp_path):
    rep = QualityReport("demo", 10)
    rep.add(Issue("missing_values", "warning", 3, "3 missing", column="a"))
    rep.add(Issue("invalid_coordinates", "error", 2, "2 bad"), index=[1, 2], invalid=True)
    paths = export_reports([rep], tmp_path, "Test", "run1")
    for k in ("json", "csv", "html"):
        assert any(k in str(p) for p in paths.values())
    html = (tmp_path / "quality_report.html").read_text()
    assert "demo" in html and "invalid_coordinates" in html
    assert rep.valid_records == 8
