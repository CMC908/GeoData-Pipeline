"""Raster ingestion: GeoTIFF / NetCDF / other GDAL rasters -> validated GeoTIFF."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.transform import from_origin

from geodata_pipeline.ingestion.vector_ingestion import IngestionError
from geodata_pipeline.utils.file_utils import detect_format

log = logging.getLogger("geodata.ingestion")
NODATA = -99999.0


def open_raster_info(path: Path) -> dict[str, Any]:
    with rasterio.open(path) as src:
        arr = src.read(1, masked=True)
        valid = arr.compressed()
        return {"crs": src.crs.to_string() if src.crs else None, "width": src.width, "height": src.height,
                "bounds": list(src.bounds), "resolution": [abs(src.transform.a), abs(src.transform.e)],
                "nodata": src.nodata, "dtype": src.dtypes[0], "valid_cells": int(valid.size),
                "nodata_fraction": float(1 - valid.size / max(arr.size, 1)),
                "min": float(valid.min()) if valid.size else None, "max": float(valid.max()) if valid.size else None,
                "mean": float(valid.mean()) if valid.size else None}


def netcdf_to_geotiff(src_path: Path, dst_path: Path, variable: str | None = None,
                      assume_crs: str = "EPSG:4283") -> Path:
    """Convert a CF NetCDF grid to a north-up GeoTIFF using GDAL (through rasterio).

    THREDDS subsets of GA grids are lat/lon arrays (often south-up) without an
    embedded CRS; the grid's documented CRS (GDA94) is then assigned explicitly.
    """
    src_path, dst_path = Path(src_path), Path(dst_path)
    name = f'NETCDF:"{src_path.as_posix()}":{variable}' if variable else src_path.as_posix()
    try:
        with rasterio.open(name) as src:
            arr = src.read(1).astype("float32")
            nod = src.nodata
            t = src.transform
            crs = src.crs
    except rasterio.errors.RasterioIOError as exc:
        raise IngestionError(f"Cannot open NetCDF {src_path.name}: {exc}") from exc
    if nod is not None:
        arr[arr == nod] = np.nan
    arr[~np.isfinite(arr)] = np.nan
    if t.e > 0:  # south-up grid -> flip to north-up
        arr = arr[::-1]
        top = t.f + t.e * arr.shape[0]
        t = from_origin(t.c, top, t.a, t.e)
    if crs is None or is_placeholder_crs(crs):
        log.info("%s: no CRS in file (GDAL default: %s), assigning the documented %s", src_path.name,
                 "none" if crs is None else "unnamed sphere", assume_crs)
        crs = rasterio.crs.CRS.from_user_input(assume_crs)
    return write_geotiff(dst_path, arr, t, crs)


def is_placeholder_crs(crs: Any) -> bool:
    """True for the CRS GDAL invents for CF NetCDF grids that have no grid_mapping:
    an unnamed datum on a 6,371,229 m sphere. It is not the data's real CRS."""
    try:
        from pyproj import CRS

        c = CRS.from_user_input(crs.to_wkt() if hasattr(crs, "to_wkt") else crs)
        return c.to_epsg() is None and c.datum is not None and c.datum.name.lower() in ("unnamed", "unknown")
    except Exception:  # noqa: BLE001
        return False


def write_geotiff(path: Path, arr: np.ndarray, transform: Any, crs: Any, nodata: float = NODATA) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.where(np.isfinite(arr), arr, nodata).astype("float32")
    with rasterio.open(path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1], count=1,
                       dtype="float32", crs=crs, transform=transform, nodata=nodata, compress="deflate",
                       tiled=True, blockxsize=256, blockysize=256) as dst:
        dst.write(data, 1)
    return path


def ingest_raster(src_path: Path, dst_path: Path, variable: str | None = None,
                  assume_crs: str = "EPSG:4283") -> tuple[Path, dict[str, Any]]:
    """Any supported raster -> standard tiled, compressed GeoTIFF + summary statistics."""
    fmt = detect_format(Path(src_path))
    if fmt == "netcdf":
        out = netcdf_to_geotiff(src_path, dst_path, variable, assume_crs)
    elif fmt in ("geotiff", "raster"):
        with rasterio.open(src_path) as src:
            arr = src.read(1).astype("float32")
            if src.nodata is not None:
                arr[arr == src.nodata] = np.nan
            crs = src.crs or rasterio.crs.CRS.from_user_input(assume_crs)
            out = write_geotiff(dst_path, arr, src.transform, crs)
    else:
        raise IngestionError(f"Unsupported raster format '{fmt}' for {Path(src_path).name}")
    return out, open_raster_info(out)
