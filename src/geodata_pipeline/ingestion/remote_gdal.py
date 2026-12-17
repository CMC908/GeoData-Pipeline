"""Acquisition of remote files that are read through GDAL instead of a web API.

Two cases occur for sources that do not offer a query service:

* ``remote_vector`` - a vector file (or a shapefile inside a zip archive) on a
  plain HTTP server. Only the features intersecting the region bbox (and an
  optional attribute filter) are kept and written as GeoJSON. When the server
  supports HTTP range requests (``access: range``) GDAL reads only the bytes it
  needs (``/vsizip//vsicurl/``); otherwise (``access: download``) the archive is
  downloaded to a temporary file, read, and deleted - its SHA-256 is recorded.
* ``raster_window`` - one or more remote GeoTIFFs / COG tiles. The region bbox is
  read through ``/vsicurl/`` (range requests) and the tiles are mosaicked into one
  GeoTIFF. Cell values and the source grid are not changed.

Both write a ``.meta.json`` sidecar like the other downloaders, so cached copies
are reused, ``--force-download`` refreshes them and lineage records the source.
"""

from __future__ import annotations

import logging
import tempfile
import time
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pyogrio
import rasterio
from pyproj import CRS
from pyproj.transformer import Transformer
from rasterio.merge import merge
from rasterio.windows import from_bounds

from geodata_pipeline.ingestion.remote_download import Downloader, DownloadError, backoff_delay, sidecar
from geodata_pipeline.utils.file_utils import read_json, sha256_bytes, sha256_file, write_json
from geodata_pipeline.utils.metadata import utc_now

log = logging.getLogger("geodata.download")

GDAL_HTTP = {"GDAL_HTTP_MAX_RETRY": "3", "GDAL_HTTP_RETRY_DELAY": "2", "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
             "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.TIF,.zip,.ZIP,.shp,.SHP,.geojson,.json,.gpkg",
             "GDAL_HTTP_TIMEOUT": "120"}


def _retry(fn: Any, dl: Downloader, what: str) -> Any:
    last: Exception | None = None
    for attempt in range(dl.s.max_retries + 1):
        try:
            return fn()
        except (rasterio.errors.RasterioIOError, pyogrio.errors.DataSourceError, OSError) as exc:
            last = exc
            if attempt >= dl.s.max_retries:
                break
            delay = backoff_delay(attempt, dl.s.backoff_base_s, dl.s.backoff_max_s)
            dl.retries_made += 1
            log.warning("%s failed (%s); retry %d/%d in %.1fs", what, exc, attempt + 1, dl.s.max_retries, delay)
            dl._sleep(delay)
    raise DownloadError(f"Failed after {dl.s.max_retries + 1} attempts: {what} ({last})")


def transform_bounds(src: CRS, dst: CRS, w: float, s: float, e: float, n: float,
                     densify_pts: int = 21) -> tuple[float, float, float, float]:
    return Transformer.from_crs(src, dst, always_xy=True).transform_bounds(w, s, e, n, densify_pts=densify_pts)


def gdal_path(url: str, member: str | None = None) -> str:
    """GDAL virtual path for a remote file, or a member of a remote zip archive."""
    remote = url.startswith(("http://", "https://"))
    src = f"/vsicurl/{url}" if remote else url
    if member:
        return f"/vsizip/{{{src}}}/{member}"
    return src


def remote_vector_subset(dl: Downloader, url: str, bbox: list[float], dest: Path, member: str | None = None,
                         where: str | None = None, access: str = "range", force: bool = False,
                         bbox_crs: str = "EPSG:4326") -> dict[str, Any]:
    """``bbox`` is given in ``bbox_crs``; it is transformed to the layer's CRS for filtering, and the
    subset is written in the layer's own CRS (coordinates are not changed)."""
    dest = Path(dest)
    req = {"url": url, "member": member, "bbox": bbox, "where": where, "access": access}
    meta = read_json(sidecar(dest), {})
    if dest.exists() and meta.get("request") == req and not force:
        return {**meta, "cached": True}
    extra: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as tmp:
        if access == "download":
            r = dl.request(url)
            content = r.content
            if not content:
                raise DownloadError(f"Empty response from {url}")
            local = Path(tmp) / ("archive.zip" if member else Path(url.split("?")[0]).name or "data")
            local.write_bytes(content)
            extra = {"archive_sha256": sha256_bytes(content), "archive_size_bytes": len(content),
                     "final_url": r.url, "etag": r.headers.get("ETag"), "last_modified": r.headers.get("Last-Modified")}
            path = f"/vsizip/{local.as_posix()}/{member}" if member else local.as_posix()
        elif access == "range":
            path = gdal_path(url, member)
        else:
            raise ValueError(f"access must be 'range' or 'download', not {access!r}")

        def read() -> Any:
            with rasterio.Env(**GDAL_HTTP):
                info = pyogrio.read_info(path)
                layer_bbox = tuple(bbox)
                if info.get("crs") and not CRS.from_user_input(info["crs"]).equals(CRS.from_user_input(bbox_crs)):
                    w, s, e, n = bbox
                    layer_bbox = transform_bounds(CRS.from_user_input(bbox_crs), CRS.from_user_input(info["crs"]),
                                                  w, s, e, n, densify_pts=21)
                gdf = pyogrio.read_dataframe(path, bbox=layer_bbox, where=where)
            return info, gdf

        t0 = time.perf_counter()
        info, gdf = _retry(read, dl, f"read {url}")
    if gdf.empty:
        raise DownloadError(f"No features of {url} ({member or ''}) intersect {bbox}" + (f" where {where}" if where
                                                                                         else ""))
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_name(dest.name + ".part")
    with warnings.catch_warnings():  # a source without CRS is written without one; the config declares it
        warnings.filterwarnings("ignore", message=".*'crs' was not provided.*")
        pyogrio.write_dataframe(gdf, tmp_dest, driver="GeoJSON")
    tmp_dest.replace(dest)
    meta = {"request": req, "downloaded_utc": utc_now(), "sha256": sha256_file(dest),
            "size_bytes": dest.stat().st_size, "feature_count": len(gdf),
            "source_feature_count": int(info.get("features") or -1),
            "source_crs": info.get("crs"), "source_fields": list(info.get("fields", [])),
            "seconds": round(time.perf_counter() - t0, 1), **extra}
    write_json(sidecar(dest), meta)
    log.info("%s: %d of %s source features kept (bbox%s)", dest.stem, len(gdf), meta["source_feature_count"],
             " + filter" if where else "")
    return {**meta, "cached": False}


def raster_window(dl: Downloader, urls: list[str], bbox: list[float], dest: Path,
                  force: bool = False) -> dict[str, Any]:
    """Read ``bbox`` from one or more remote rasters (same CRS and resolution) into one GeoTIFF."""
    dest = Path(dest)
    req = {"urls": list(urls), "bbox": bbox}
    meta = read_json(sidecar(dest), {})
    if dest.exists() and meta.get("request") == req and not force:
        return {**meta, "cached": True}
    w, s, e, n = bbox
    t0 = time.perf_counter()

    def read() -> tuple[np.ndarray, Any, Any, Any, list[dict[str, Any]]]:
        with rasterio.Env(**GDAL_HTTP):
            srcs = [rasterio.open(gdal_path(u)) for u in urls]
            try:
                info = [{"url": u, "width": d.width, "height": d.height, "crs": d.crs.to_string() if d.crs else None,
                         "res": list(d.res), "nodata": d.nodata} for u, d in zip(urls, srcs, strict=True)]
                if len(srcs) == 1:
                    d = srcs[0]
                    win = from_bounds(w, s, e, n, d.transform).round_offsets().round_lengths()
                    arr = d.read(1, window=win, boundless=False)
                    return arr, d.window_transform(win), d.crs, d.nodata, info
                arr3, transform = merge(srcs, bounds=(w, s, e, n), nodata=srcs[0].nodata if srcs[0].nodata
                                        is not None else -32767.0)
                return arr3[0], transform, srcs[0].crs, srcs[0].nodata if srcs[0].nodata is not None else -32767.0, info
            finally:
                for d in srcs:
                    d.close()

    arr, transform, crs, nodata, info = _retry(read, dl, f"read {len(urls)} raster(s)")
    if arr.size == 0:
        raise DownloadError(f"The bbox {bbox} does not overlap the rasters {urls}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_name(dest.name + ".part")
    profile = {"driver": "GTiff", "width": arr.shape[1], "height": arr.shape[0], "count": 1, "dtype": arr.dtype,
               "crs": crs, "transform": transform, "nodata": nodata, "compress": "deflate", "tiled": True,
               "blockxsize": 256, "blockysize": 256}
    with rasterio.open(tmp_dest, "w", **profile) as out:
        out.write(arr, 1)
    tmp_dest.replace(dest)
    meta = {"request": req, "downloaded_utc": utc_now(), "sha256": sha256_file(dest),
            "size_bytes": dest.stat().st_size, "width": int(arr.shape[1]), "height": int(arr.shape[0]),
            "source_rasters": info, "crs_in_source": crs.to_string() if crs else None,
            "seconds": round(time.perf_counter() - t0, 1)}
    write_json(sidecar(dest), meta)
    log.info("%s: %dx%d cells read from %d remote raster(s)", dest.stem, arr.shape[1], arr.shape[0], len(urls))
    return {**meta, "cached": False}
