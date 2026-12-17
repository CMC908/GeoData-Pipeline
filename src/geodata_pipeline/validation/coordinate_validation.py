"""Coordinate and CRS checks."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import CRS

from geodata_pipeline.validation.quality_checks import Issue, QualityReport


def crs_problems(gdf: gpd.GeoDataFrame, expected: str | None = None) -> list[str]:
    """Describe CRS problems: missing CRS, unexpected CRS, or coordinates implausible for the CRS."""
    problems: list[str] = []
    if gdf.crs is None:
        problems.append("no CRS defined")
        return problems
    crs = CRS.from_user_input(gdf.crs)
    if expected and not crs.equals(CRS.from_user_input(expected), ignore_axis_order=True):
        problems.append(f"CRS is {crs.to_string()}, expected {expected}")
    pts = gdf.geometry[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    if len(pts):
        minx, miny, maxx, maxy = pts.total_bounds
        if crs.is_geographic and (abs(minx) > 360 or abs(maxx) > 360 or abs(miny) > 90 or abs(maxy) > 90):
            problems.append("geographic CRS but coordinates look projected (metres)")
        if crs.is_projected and max(abs(minx), abs(maxx), abs(miny), abs(maxy)) <= 360:
            problems.append("projected CRS but coordinates look like degrees")
    return problems


def lonlat_masks(gdf: gpd.GeoDataFrame) -> dict[str, pd.Series]:
    """Masks for invalid lon/lat point coordinates (input must be geographic)."""
    pts = gdf.geometry
    has = pts.notna() & ~pts.is_empty
    x = pd.Series(np.nan, index=gdf.index)
    y = pd.Series(np.nan, index=gdf.index)
    rp = pts[has].representative_point() if (gdf.geom_type[has] != "Point").any() else pts[has]
    x[has], y[has] = rp.x, rp.y
    out_of_range = has & ((x.abs() > 180) | (y.abs() > 90))
    null_island = has & (x.abs() < 1e-9) & (y.abs() < 1e-9)
    # A likely lat/lon swap: |x| <= 90 while |y| > 90 is impossible -> swapped.
    swapped = has & (y.abs() > 90) & (x.abs() <= 90)
    return {"missing_coordinates": ~has, "out_of_range": out_of_range & ~swapped,
            "null_island": null_island, "lat_lon_swapped": swapped}


def outside_extent(gdf: gpd.GeoDataFrame, bbox: list[float], tolerance_deg: float = 0.01) -> pd.Series:
    w, s, e, n = bbox
    g = gdf.geometry
    has = g.notna() & ~g.is_empty
    b = g[has].bounds
    mask = pd.Series(False, index=gdf.index)
    mask[has] = ((b["maxx"] < w - tolerance_deg) | (b["minx"] > e + tolerance_deg)
                 | (b["maxy"] < s - tolerance_deg) | (b["miny"] > n + tolerance_deg)).to_numpy()
    return mask


def validate_coordinates(gdf: gpd.GeoDataFrame, report: QualityReport, bbox: list[float] | None = None,
                         expected_crs: str | None = None) -> None:
    probs = crs_problems(gdf, expected_crs)
    report.crs_problems.extend(probs)
    for p in probs:
        report.add(Issue("crs", "error" if "no CRS" in p else "warning", len(gdf), p))
    if gdf.crs is None or not CRS.from_user_input(gdf.crs).is_geographic:
        return
    masks = lonlat_masks(gdf)
    messages = {"missing_coordinates": "record has no coordinates / empty geometry",
                "out_of_range": "longitude outside ±180 or latitude outside ±90",
                "null_island": "coordinates are exactly (0, 0) - usually a missing-value placeholder",
                "lat_lon_swapped": "latitude and longitude appear swapped"}
    for name, m in masks.items():
        report.add(Issue(name, "error", int(m.sum()), messages[name]), index=gdf.index[m], invalid=True)
    if bbox:
        m = outside_extent(gdf, bbox) & ~masks["missing_coordinates"]
        report.add(Issue("outside_extent", "warning", int(m.sum()),
                         f"{int(m.sum())} records fall outside the study-area bbox {bbox}"), index=gdf.index[m])
