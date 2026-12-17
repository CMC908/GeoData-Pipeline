"""Coordinate transformations and metric measurements.

Distances and areas are always computed in a projected CRS (the region's
``projected_crs``, or the UTM zone of the data) or geodesically on the
ellipsoid - never from raw latitude/longitude degrees.
"""

from __future__ import annotations

import math

import geopandas as gpd
import numpy as np
from pyproj import CRS, Geod, Transformer

WGS84 = "EPSG:4326"
_GEOD = Geod(ellps="WGS84")


def utm_crs_for(lon: float, lat: float) -> str:
    """WGS 84 / UTM zone EPSG code for a lon/lat location."""
    zone = int(math.floor((lon + 180) / 6) % 60) + 1
    return f"EPSG:{32600 + zone if lat >= 0 else 32700 + zone}"


def suitable_projected_crs(gdf: gpd.GeoDataFrame, preferred: str | None = None) -> str:
    if preferred:
        return preferred
    g = gdf.to_crs(WGS84) if gdf.crs and not CRS.from_user_input(gdf.crs).is_geographic else gdf
    minx, miny, maxx, maxy = g.total_bounds
    return utm_crs_for((minx + maxx) / 2, (miny + maxy) / 2)


def to_crs(gdf: gpd.GeoDataFrame, crs: str) -> gpd.GeoDataFrame:
    if gdf.crs is None:
        raise ValueError("Input has no CRS; refusing to guess before transforming")
    return gdf if CRS.from_user_input(gdf.crs).equals(CRS.from_user_input(crs)) else gdf.to_crs(crs)


def transform_points(x: np.ndarray, y: np.ndarray, src: str, dst: str) -> tuple[np.ndarray, np.ndarray]:
    t = Transformer.from_crs(src, dst, always_xy=True)
    xx, yy = t.transform(np.asarray(x, dtype=float), np.asarray(y, dtype=float))
    return np.asarray(xx), np.asarray(yy)


def area_km2(gdf: gpd.GeoDataFrame, projected_crs: str) -> np.ndarray:
    return to_crs(gdf, projected_crs).geometry.area.to_numpy() / 1e6


def length_km(gdf: gpd.GeoDataFrame, projected_crs: str) -> np.ndarray:
    return to_crs(gdf, projected_crs).geometry.length.to_numpy() / 1e3


def geodesic_distance_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Ellipsoidal (WGS 84) distance in metres - for checks across zones."""
    return float(_GEOD.inv(lon1, lat1, lon2, lat2)[2])


def round_trip_error_m(x: np.ndarray, y: np.ndarray, src: str, via: str) -> float:
    """Maximum position error (m, in ``via``) of src -> via -> src -> via; used as a transformation check."""
    a, b = transform_points(x, y, src, via)
    c, d = transform_points(a, b, via, src)
    e, f = transform_points(c, d, src, via)
    return float(np.max(np.hypot(a - e, b - f))) if len(a) else 0.0
