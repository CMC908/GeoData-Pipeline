"""Raster operations: clip, reproject, sample at points, zonal statistics, terrain."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.mask import mask as rio_mask
from rasterio.warp import Resampling, calculate_default_transform, reproject
from rasterio.windows import from_bounds
from shapely.geometry import box, mapping

from geodata_pipeline.ingestion.raster_ingestion import NODATA, write_geotiff


def raster_footprint(path: Path) -> gpd.GeoDataFrame:
    with rasterio.open(path) as src:
        return gpd.GeoDataFrame(geometry=[box(*src.bounds)], crs=src.crs)


def clip_raster(path: Path, dst: Path, geometry: Any, geometry_crs: str, crop: bool = True) -> Path:
    """Clip to a polygon (or bbox list). Cells outside become nodata."""
    if isinstance(geometry, (list, tuple)):
        geometry = box(*geometry)
    with rasterio.open(path) as src:
        geom = gpd.GeoSeries([geometry], crs=geometry_crs).to_crs(src.crs).iloc[0]
        arr, transform = rio_mask(src, [mapping(geom)], crop=crop, filled=True, nodata=NODATA)
        data = arr[0].astype("float32")
        data[data == NODATA] = np.nan
        if src.nodata is not None:
            data[data == src.nodata] = np.nan
        return write_geotiff(dst, data, transform, src.crs)


def reproject_raster(path: Path, dst: Path, dst_crs: str, resolution: float | None = None,
                     resampling: str = "bilinear") -> Path:
    """Reproject to ``dst_crs``; use 'nearest' for categorical rasters, 'bilinear' for continuous fields."""
    with rasterio.open(path) as src:
        transform, width, height = calculate_default_transform(src.crs, dst_crs, src.width, src.height,
                                                               *src.bounds, resolution=resolution)
        out = np.full((height, width), np.nan, dtype="float32")
        reproject(source=rasterio.band(src, 1), destination=out, src_transform=src.transform, src_crs=src.crs,
                  src_nodata=src.nodata, dst_transform=transform, dst_crs=dst_crs, dst_nodata=np.nan,
                  resampling=Resampling[resampling])
    return write_geotiff(dst, out, transform, dst_crs)


def sample_raster(path: Path, points: gpd.GeoDataFrame) -> np.ndarray:
    """Values at point locations (nearest cell). Nodata and points outside the raster -> NaN.

    Reads only the window covering the points, not the whole raster.
    """
    with rasterio.open(path) as src:
        pts = points.geometry.to_crs(src.crs) if points.crs != src.crs else points.geometry
        has = pts.notna() & ~pts.is_empty
        xs, ys = pts[has].x.to_numpy(), pts[has].y.to_numpy()
        out = np.full(len(points), np.nan)
        if not len(xs):
            return out
        b = src.bounds
        inside = (xs >= b.left) & (xs <= b.right) & (ys >= b.bottom) & (ys <= b.top)
        if not inside.any():
            return out  # every point is outside the raster
        win = from_bounds(xs[inside].min(), ys[inside].min(), xs[inside].max(), ys[inside].max(), src.transform)
        win = rasterio.windows.Window(int(np.floor(win.col_off)), int(np.floor(win.row_off)),
                                      int(np.ceil(win.width)) + 2, int(np.ceil(win.height)) + 2)
        win = win.intersection(rasterio.windows.Window(0, 0, src.width, src.height))
        arr = src.read(1, window=win, boundless=False).astype("float64")
        wt = src.window_transform(win)
        rows, cols = rasterio.transform.rowcol(wt, xs, ys)
        rows, cols = np.asarray(rows), np.asarray(cols)
        ok = (rows >= 0) & (rows < arr.shape[0]) & (cols >= 0) & (cols < arr.shape[1])
        vals = np.full(len(xs), np.nan)
        vals[ok] = arr[rows[ok], cols[ok]]
        if src.nodata is not None:
            vals[vals == src.nodata] = np.nan
        out[np.flatnonzero(has.to_numpy())] = vals
        return out


def sample_raster_full_read(path: Path, points: gpd.GeoDataFrame) -> np.ndarray:
    """Reference implementation that reads the entire band (used in benchmarks/tests)."""
    with rasterio.open(path) as src:
        arr = src.read(1).astype("float64")
        pts = points.geometry.to_crs(src.crs)
        rows, cols = rasterio.transform.rowcol(src.transform, pts.x.to_numpy(), pts.y.to_numpy())
        rows, cols = np.asarray(rows), np.asarray(cols)
        ok = (rows >= 0) & (rows < src.height) & (cols >= 0) & (cols < src.width)
        vals = np.full(len(points), np.nan)
        vals[ok] = arr[rows[ok], cols[ok]]
        if src.nodata is not None:
            vals[vals == src.nodata] = np.nan
        return vals


def zonal_stats(path: Path, polygons: gpd.GeoDataFrame, id_col: str) -> list[dict[str, Any]]:
    """Mean/min/max/count of valid cells per polygon."""
    out = []
    with rasterio.open(path) as src:
        polys = polygons.to_crs(src.crs)
        for pid, geom in zip(polys[id_col], polys.geometry, strict=True):
            try:
                arr, _ = rio_mask(src, [mapping(geom)], crop=True, filled=True, nodata=NODATA)
            except ValueError:  # polygon outside raster
                out.append({id_col: pid, "count": 0, "mean": None, "min": None, "max": None})
                continue
            v = arr[0][(arr[0] != NODATA) & np.isfinite(arr[0])]
            if src.nodata is not None:
                v = v[v != src.nodata]
            out.append({id_col: pid, "count": int(v.size), "mean": float(v.mean()) if v.size else None,
                        "min": float(v.min()) if v.size else None, "max": float(v.max()) if v.size else None})
    return out


def slope_degrees(dem: np.ndarray, cell_x_m: float, cell_y_m: float) -> np.ndarray:
    gy, gx = np.gradient(dem.astype("float64"), cell_y_m, cell_x_m)
    return np.degrees(np.arctan(np.hypot(gx, gy))).astype("float32")


def raster_stats(path: Path) -> dict[str, Any]:
    with rasterio.open(path) as src:
        a = src.read(1, masked=True).compressed()
        return {"valid_cells": int(a.size), "min": float(a.min()) if a.size else None,
                "max": float(a.max()) if a.size else None, "mean": float(a.mean()) if a.size else None,
                "std": float(a.std()) if a.size else None}
