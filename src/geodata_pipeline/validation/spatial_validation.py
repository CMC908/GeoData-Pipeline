"""Geometry and spatial-extent validation."""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import shapely
from shapely.geometry import box

from geodata_pipeline.validation.quality_checks import Issue, QualityReport

EXPECTED_TYPES = {
    "point": {"Point", "MultiPoint"},
    "line": {"LineString", "MultiLineString"},
    "polygon": {"Polygon", "MultiPolygon"},
}


def invalid_geometry_mask(gdf: gpd.GeoDataFrame) -> pd.Series:
    g = gdf.geometry
    has = g.notna() & ~g.is_empty
    out = pd.Series(False, index=gdf.index)
    out[has] = ~g[has].is_valid
    return out


def invalid_reasons(gdf: gpd.GeoDataFrame, limit: int = 10) -> list[str]:
    bad = gdf.geometry[invalid_geometry_mask(gdf)]
    return [str(r) for r in shapely.is_valid_reason(bad.head(limit).to_numpy())]


def wrong_type_mask(gdf: gpd.GeoDataFrame, expected: str) -> pd.Series:
    allowed = EXPECTED_TYPES[expected]
    g = gdf.geometry
    has = g.notna() & ~g.is_empty
    return has & ~gdf.geom_type.isin(allowed)


def extent_overlap_fraction(gdf: gpd.GeoDataFrame, bbox: list[float]) -> float:
    """Fraction of the dataset's bounding box that lies inside the study bbox (same CRS)."""
    g = gdf.geometry[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    if not len(g):
        return 0.0
    ext = box(*g.total_bounds)
    if ext.area == 0:  # single point / degenerate
        return 1.0 if box(*bbox).covers(ext) else 0.0
    return float(ext.intersection(box(*bbox)).area / ext.area)


def validate_geometry(gdf: gpd.GeoDataFrame, report: QualityReport, expected: str | None = None,
                      bbox: list[float] | None = None) -> None:
    g = gdf.geometry
    null = g.isna() | g.is_empty
    report.add(Issue("empty_geometry", "error", int(null.sum()), "null or empty geometry"),
               index=gdf.index[null], invalid=True)
    inv = invalid_geometry_mask(gdf)
    report.geometry_errors += int(inv.sum())
    # Invalid polygons are repairable (make_valid) - a warning, not a rejection.
    report.add(Issue("invalid_geometry", "warning", int(inv.sum()),
                     "geometry is not OGC-valid (will be repaired with make_valid)",
                     examples=invalid_reasons(gdf)), index=gdf.index[inv])
    if expected:
        wt = wrong_type_mask(gdf, expected)
        report.geometry_errors += int(wt.sum())
        report.add(Issue("geometry_type", "error", int(wt.sum()), f"geometry type is not {expected}",
                         examples=sorted(set(gdf.geom_type[wt]))), index=gdf.index[wt], invalid=True)
    if bbox and gdf.crs is not None and gdf.crs.is_geographic:
        frac = extent_overlap_fraction(gdf, bbox)
        report.extra["extent_overlap_fraction"] = round(frac, 4)
        report.extra["extent"] = [round(v, 5) for v in g[~null].total_bounds] if (~null).any() else None
        if frac < 0.5:
            report.add(Issue("extent", "warning", len(gdf),
                             f"only {frac:.0%} of the dataset extent overlaps the study area"))
