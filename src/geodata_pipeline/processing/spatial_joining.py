"""Spatial joins, filters, buffers, distances and aggregation (projected CRS)."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box

from geodata_pipeline.processing.coordinate_transformation import to_crs


def filter_bbox(gdf: gpd.GeoDataFrame, bbox: list[float], bbox_crs: str = "EPSG:4326") -> gpd.GeoDataFrame:
    """Features intersecting ``bbox`` (west, south, east, north in ``bbox_crs``)."""
    area = gpd.GeoSeries([box(*bbox)], crs=bbox_crs).to_crs(gdf.crs).iloc[0]
    return gdf[gdf.intersects(area)].copy()


def filter_within(gdf: gpd.GeoDataFrame, polygons: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Features intersecting any polygon of ``polygons`` (CRS aligned automatically)."""
    poly = to_crs(polygons, gdf.crs).union_all()
    return gdf[gdf.intersects(poly)].copy()


def point_in_polygon(points: gpd.GeoDataFrame, polygons: gpd.GeoDataFrame, columns: list[str],
                     prefix: str) -> pd.DataFrame:
    """Attributes of the polygon containing each point.

    Points on shared boundaries can match several polygons; the first match
    (smallest polygon id) is kept and the number of matches reported, so the
    choice is transparent. Points outside every polygon get nulls.
    """
    polys = to_crs(polygons, points.crs)[columns + ["geometry"]].reset_index(names="_poly")
    j = gpd.sjoin(points[["geometry"]], polys, how="left", predicate="intersects")
    n_match = j.groupby(level=0)["_poly"].count()
    j = j[~j.index.duplicated(keep="first")]
    out = j[columns].add_prefix(f"{prefix}_")
    out[f"{prefix}_n_matches"] = n_match.reindex(out.index).fillna(0).astype(int)
    return out.reindex(points.index)


def nearest(points: gpd.GeoDataFrame, targets: gpd.GeoDataFrame, projected_crs: str, columns: list[str],
            prefix: str, max_distance_m: float | None = None) -> pd.DataFrame:
    """Nearest target feature and its distance in metres (computed in ``projected_crs``)."""
    p = to_crs(points[["geometry"]], projected_crs)
    t = to_crs(targets[columns + ["geometry"]], projected_crs)
    j = gpd.sjoin_nearest(p, t, how="left", max_distance=max_distance_m, distance_col="_dist_m")
    j = j[~j.index.duplicated(keep="first")]
    out = j[columns].add_prefix(f"{prefix}_")
    out[f"{prefix}_distance_m"] = j["_dist_m"].round(1)
    return out.reindex(points.index)


def buffer_m(gdf: gpd.GeoDataFrame, distance_m: float, projected_crs: str) -> gpd.GeoDataFrame:
    """Buffer by a distance in metres; result returned in the input CRS."""
    out = to_crs(gdf, projected_crs).copy()
    out["geometry"] = out.buffer(distance_m)
    return out.to_crs(gdf.crs)


def count_within_distance(points: gpd.GeoDataFrame, targets: gpd.GeoDataFrame, distance_m: float,
                          projected_crs: str) -> np.ndarray:
    """Number of ``targets`` within ``distance_m`` of each point."""
    p = to_crs(points[["geometry"]], projected_crs)
    t = to_crs(targets[["geometry"]], projected_crs)
    j = gpd.sjoin(p, t, how="left", predicate="dwithin", distance=distance_m)
    return j.groupby(level=0)["index_right"].count().reindex(points.index).fillna(0).astype(int).to_numpy()


def aggregate_by_polygon(points: gpd.GeoDataFrame, polygons: gpd.GeoDataFrame, id_col: str,
                         value_col: str | None = None) -> pd.DataFrame:
    """Count (and median of ``value_col``) of points per polygon."""
    j = gpd.sjoin(to_crs(points, polygons.crs), polygons[[id_col, "geometry"]], predicate="within")
    agg = j.groupby(id_col).size().rename("n_points").to_frame()
    if value_col:
        agg["median_" + value_col] = j.groupby(id_col)[value_col].median()
    return agg.reset_index()


def aggregate_grid(points: gpd.GeoDataFrame, cell_m: float, projected_crs: str,
                   value_col: str | None = None) -> gpd.GeoDataFrame:
    """Square-grid aggregation (count, median) in the projected CRS."""
    p = to_crs(points, projected_crs)
    ix = np.floor(p.geometry.x / cell_m).astype(int)
    iy = np.floor(p.geometry.y / cell_m).astype(int)
    df = pd.DataFrame({"ix": ix, "iy": iy})
    if value_col:
        df[value_col] = pd.to_numeric(points[value_col], errors="coerce").to_numpy()
    g = df.groupby(["ix", "iy"])
    out = g.size().rename("n_points").to_frame()
    if value_col:
        out[f"median_{value_col}"] = g[value_col].median()
    out = out.reset_index()
    geoms = [box(i * cell_m, j * cell_m, (i + 1) * cell_m, (j + 1) * cell_m) for i, j in zip(out.ix, out.iy,
                                                                                               strict=True)]
    return gpd.GeoDataFrame(out, geometry=geoms, crs=projected_crs)


def extent(gdf: gpd.GeoDataFrame, crs: str = "EPSG:4326") -> list[float]:
    g = to_crs(gdf, crs).geometry
    g = g[g.notna() & ~g.is_empty]
    return [float(v) for v in g.total_bounds] if len(g) else []


def extent_polygon(gdf: gpd.GeoDataFrame, crs: str = "EPSG:4326"):  # type: ignore[no-untyped-def]
    e = extent(gdf, crs)
    return box(*e) if e else None


def overlap_fraction(a: gpd.GeoDataFrame, b: gpd.GeoDataFrame, crs: str) -> float:
    """Area of the intersection of the two extents divided by the area of ``a``'s extent (projected)."""
    ea, eb = extent_polygon(to_crs(a, crs), crs), extent_polygon(to_crs(b, crs), crs)
    if ea is None or eb is None or ea.area == 0:
        return 0.0
    return float(ea.intersection(eb).area / ea.area)
