"""Runs every applicable check for one dataset and produces a QualityReport."""

from __future__ import annotations

from typing import Any

import geopandas as gpd
import pandas as pd

from geodata_pipeline.validation.coordinate_validation import validate_coordinates
from geodata_pipeline.validation.quality_checks import (
    Issue,
    QualityReport,
    check_required,
    duplicate_ids,
    duplicate_rows,
    mad_outliers,
    missing_values,
    numeric_parse_errors,
)
from geodata_pipeline.validation.schema_validation import validate_ranges, validate_schema
from geodata_pipeline.validation.spatial_validation import validate_geometry

ID_COLUMNS = {"geological_units": "source_feature_id", "geological_structures": "source_feature_id",
              "mineral_occurrences": "source_site_id", "geochemical_samples": "sample_id",
              "geophysical_measurements": "station_id", "geographic_boundaries": "name"}
GEOMETRY_KIND = {"geological_units": "polygon", "geological_structures": "line", "mineral_occurrences": "point",
                 "geochemical_samples": "point", "geophysical_measurements": "point",
                 "geographic_boundaries": "polygon"}


def validate_dataset(key: str, gdf: gpd.GeoDataFrame, ds_cfg: dict[str, Any], cfg: dict[str, Any],
                     measurement_columns: list[str] | None = None, log_scale: bool = True) -> QualityReport:
    """Validate mapped records of dataset ``key``. Nothing is modified or removed."""
    table = ds_cfg["target_table"]
    report = QualityReport(dataset=key, total_records=len(gdf))
    vcfg = cfg.get("validation", {})

    report.missing_values = missing_values(gdf)
    for col, n in report.missing_values.items():
        if len(gdf) and n / len(gdf) >= vcfg.get("max_missing_fraction_warning", 0.5):
            report.add(Issue("missing_values", "warning", n, f"'{col}' is missing in {n / len(gdf):.0%} of records",
                             col))

    check_required(gdf, ds_cfg.get("required", []), report)
    validate_schema(gdf, table, report)

    id_col = ID_COLUMNS.get(table)
    if id_col and table != "geographic_boundaries":
        dup = duplicate_ids(gdf, id_col)
        report.duplicate_records += int(dup.sum())
        report.add(Issue("duplicate_id", "warning", int(dup.sum()), f"duplicate '{id_col}' values",
                         id_col, gdf.loc[dup, id_col].head(5).astype(str).tolist()), index=gdf.index[dup])
    exact = duplicate_rows(gdf)
    report.duplicate_records = max(report.duplicate_records, int(exact.sum()))
    report.add(Issue("duplicate_record", "warning", int(exact.sum()), "exact duplicate records (all fields)"),
               index=gdf.index[exact])

    validate_geometry(gdf, report, GEOMETRY_KIND.get(table), cfg["region"]["bbox"])
    validate_coordinates(gdf, report, cfg["region"]["bbox"], cfg["region"].get("source_crs"))

    measurement_columns = measurement_columns or []
    validate_ranges(gdf, report)
    threshold = vcfg.get("outlier_mad_threshold", 3.5)
    outlier_any = pd.Series(False, index=gdf.index)
    for col in measurement_columns:
        if col not in gdf.columns:
            continue
        parse = numeric_parse_errors(gdf[col])
        report.add(Issue("non_numeric_value", "warning", int(parse.sum()),
                         f"{col}: values present but not numeric", col, gdf.loc[parse, col].head(5).tolist()),
                   index=gdf.index[parse])
        v = pd.to_numeric(gdf[col], errors="coerce")
        neg = v < 0
        if log_scale and neg.any():
            report.add(Issue("non_positive_concentration", "info", int(neg.sum()),
                             f"{col}: negative values (commonly a below-detection-limit code)", col,
                             v[neg].head(5).tolist()), index=gdf.index[neg])
        out = mad_outliers(gdf[col], threshold, log=log_scale)
        outlier_any |= out
        report.add(Issue("outlier_flag", "info", int(out.sum()),
                         f"{col}: robust outliers (|modified z| > {threshold}{' on log10' if log_scale else ''}) "
                         "flagged for review", col,
                         v[out].sort_values(ascending=False).head(5).tolist()), index=gdf.index[out])
    report.flagged_outliers = int(outlier_any.sum())
    return report
