"""Remote dataset downloading.

* Retries with exponential backoff (and ``Retry-After`` for HTTP 429/503).
* Connect/read timeouts.
* Downloaded content is validated (non-empty, parseable, expected format).
* Unchanged files are not downloaded again: a ``.meta.json`` sidecar stores the
  request, ETag/Last-Modified and SHA-256; a cached file is reused unless
  ``force`` is set (or, for plain HTTP files, the server reports a change).
* Paged ArcGIS REST and OGC WFS downloads with a polite delay between pages.
* Provider restrictions: a descriptive User-Agent, sequential requests only,
  no credential or cookie handling, and HTTP 401/403 are never retried.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests

from geodata_pipeline.utils.file_utils import atomic_write_bytes, read_json, sha256_bytes, write_json
from geodata_pipeline.utils.metadata import utc_now

log = logging.getLogger("geodata.download")

RETRY_STATUS = {429, 500, 502, 503, 504}
FATAL_STATUS = {400, 401, 403, 404, 410}


class DownloadError(RuntimeError):
    """A download failed after all retries, or returned invalid content."""


@dataclass
class DownloadSettings:
    timeout_s: float = 120.0
    max_retries: int = 5
    backoff_base_s: float = 2.0
    backoff_max_s: float = 60.0
    page_delay_s: float = 0.25
    user_agent: str = "GeoDataPipeline/1.0"
    arcgis_page_size: int = 1000
    wfs_page_size: int = 2000

    @classmethod
    def from_config(cls, cfg: dict[str, Any]) -> DownloadSettings:
        d = cfg.get("download", {})
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


def backoff_delay(attempt: int, base: float, cap: float, retry_after: str | None = None) -> float:
    """Exponential backoff ``base * 2**attempt`` capped at ``cap``; honours Retry-After seconds."""
    if retry_after:
        try:
            return min(float(retry_after), cap)
        except ValueError:
            pass
    return min(base * (2 ** attempt), cap)


class Downloader:
    def __init__(self, settings: DownloadSettings | None = None, session: requests.Session | None = None,
                 sleep: Any = time.sleep) -> None:
        self.s = settings or DownloadSettings()
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = self.s.user_agent
        self._sleep = sleep
        self.requests_made = 0
        self.retries_made = 0

    # ------------------------------------------------------------------ core
    def request(self, url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
                method: str = "GET", data: dict[str, Any] | None = None) -> requests.Response:
        last: Exception | None = None
        for attempt in range(self.s.max_retries + 1):
            try:
                self.requests_made += 1
                r = self.session.request(method, url, params=params, data=data, headers=headers,
                                         timeout=(min(30.0, self.s.timeout_s), self.s.timeout_s))
                if r.status_code in FATAL_STATUS:
                    raise DownloadError(f"HTTP {r.status_code} for {r.url} (not retried)")
                if r.status_code in RETRY_STATUS:
                    raise requests.HTTPError(f"HTTP {r.status_code}", response=r)
                r.raise_for_status()
                return r
            except DownloadError:
                raise
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
                last = exc
                if attempt >= self.s.max_retries:
                    break
                resp = getattr(exc, "response", None)
                ra = resp.headers.get("Retry-After") if resp is not None else None
                delay = backoff_delay(attempt, self.s.backoff_base_s, self.s.backoff_max_s, ra)
                self.retries_made += 1
                log.warning("Request failed (%s); retry %d/%d in %.1fs", exc, attempt + 1, self.s.max_retries, delay)
                self._sleep(delay)
        raise DownloadError(f"Failed after {self.s.max_retries + 1} attempts: {url} ({last})")

    def fetch_file(self, url: str, dest: Path, force: bool = False, params: dict[str, Any] | None = None,
                   expect: str | None = None) -> dict[str, Any]:
        """Download ``url`` to ``dest`` unless an identical cached copy exists.

        Uses conditional requests (If-None-Match / If-Modified-Since) when the
        sidecar has validators, so unchanged files are not transferred again.
        """
        dest = Path(dest)
        meta_path = sidecar(dest)
        meta = read_json(meta_path, {})
        req = {"url": url, "params": params or {}}
        headers: dict[str, str] = {}
        if dest.exists() and meta.get("request") == req and not force:
            if meta.get("etag"):
                headers["If-None-Match"] = meta["etag"]
            elif meta.get("last_modified"):
                headers["If-Modified-Since"] = meta["last_modified"]
            else:
                return {**meta, "cached": True}
        r = self.request(url, params=params, headers=headers)
        if r.status_code == 304:
            log.info("Not modified, using cache: %s", dest.name)
            return {**meta, "cached": True}
        content = r.content
        validate_content(content, expect, url)
        atomic_write_bytes(dest, content)
        meta = {"request": req, "final_url": r.url, "downloaded_utc": utc_now(), "sha256": sha256_bytes(content),
                "size_bytes": len(content), "etag": r.headers.get("ETag"),
                "last_modified": r.headers.get("Last-Modified"), "content_type": r.headers.get("Content-Type")}
        write_json(meta_path, meta)
        return {**meta, "cached": False}

    # --------------------------------------------------------------- ArcGIS
    def arcgis_features(self, layer_url: str, bbox: list[float], dest: Path, in_sr: int = 4283,
                        out_sr: int = 4283, max_allowable_offset: float | None = None, force: bool = False,
                        where: str = "1=1") -> dict[str, Any]:
        """Download every feature of an ArcGIS MapServer/FeatureServer layer intersecting ``bbox``.

        Pages by object id (robust against servers that cap record counts) and
        writes a single GeoJSON FeatureCollection.
        """
        dest = Path(dest)
        req = {"url": layer_url, "bbox": bbox, "in_sr": in_sr, "out_sr": out_sr, "where": where,
               "max_allowable_offset": max_allowable_offset}
        meta = read_json(sidecar(dest), {})
        if dest.exists() and meta.get("request") == req and not force:
            return {**meta, "cached": True}
        geom = {"geometry": ",".join(map(str, bbox)), "geometryType": "esriGeometryEnvelope", "inSR": in_sr,
                "spatialRel": "esriSpatialRelIntersects", "where": where}
        ids = self.request(f"{layer_url}/query", params={**geom, "returnIdsOnly": "true", "f": "json"}).json()
        if "error" in ids:
            raise DownloadError(f"ArcGIS error: {ids['error']}")
        oids = sorted(ids.get("objectIds") or [])
        oid_field = ids.get("objectIdFieldName", "objectid")
        log.info("%s: %d features in bbox", layer_url.rsplit("/", 3)[-3], len(oids))
        features: list[dict[str, Any]] = []
        step = self.s.arcgis_page_size
        for i in range(0, len(oids), step):
            chunk = oids[i:i + step]
            page_where = f"{oid_field} >= {chunk[0]} AND {oid_field} <= {chunk[-1]}"
            if where.strip() not in ("", "1=1"):  # some firewalls reject a literal "AND (1=1)"
                page_where += f" AND ({where})"
            params = {"where": page_where,
                      "geometry": geom["geometry"], "geometryType": geom["geometryType"], "inSR": in_sr,
                      "spatialRel": geom["spatialRel"], "outFields": "*", "outSR": out_sr, "f": "geojson"}
            if max_allowable_offset:
                params["maxAllowableOffset"] = max_allowable_offset
            page = self.request(f"{layer_url}/query", method="POST", data=params).json()
            if "error" in page:
                raise DownloadError(f"ArcGIS error: {page['error']}")
            features.extend(page.get("features", []))
            self._sleep(self.s.page_delay_s)
        if len(features) != len(oids):
            raise DownloadError(f"Expected {len(oids)} features, received {len(features)} from {layer_url}")
        fc = {"type": "FeatureCollection", "features": features,
              "crs": {"type": "name", "properties": {"name": f"urn:ogc:def:crs:EPSG::{out_sr}"}}}
        content = json.dumps(fc).encode("utf-8")
        atomic_write_bytes(dest, content)
        meta = {"request": req, "downloaded_utc": utc_now(), "sha256": sha256_bytes(content),
                "size_bytes": len(content), "feature_count": len(features), "pages": -(-len(oids) // step)}
        write_json(sidecar(dest), meta)
        return {**meta, "cached": False}

    # ------------------------------------------------------------------ WFS
    def wfs_features(self, url: str, type_name: str, bbox: list[float], dest: Path, srs: int = 4283,
                     force: bool = False) -> dict[str, Any]:
        """Paged WFS 2.0 GetFeature (GeoJSON output) for ``bbox`` = west, south, east, north."""
        dest = Path(dest)
        req = {"url": url, "type_name": type_name, "bbox": bbox, "srs": srs}
        meta = read_json(sidecar(dest), {})
        if dest.exists() and meta.get("request") == req and not force:
            return {**meta, "cached": True}
        w, s, e, n = bbox
        # EPSG:4283 in WFS 2.0 uses latitude/longitude axis order.
        bbox_param = f"{s},{w},{n},{e},urn:ogc:def:crs:EPSG::{srs}"
        base = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": type_name,
                "outputFormat": "application/json", "bbox": bbox_param, "sortBy": "FINALISED_GEOCHEMISTRY_ID"
                if "geochemistry" in type_name.lower() else None}
        base = {k: v for k, v in base.items() if v is not None}
        features: list[dict[str, Any]] = []
        start = 0
        while True:
            page = self.request(url, params={**base, "count": self.s.wfs_page_size, "startIndex": start}).json()
            got = page.get("features", [])
            features.extend(got)
            log.info("%s: %d features (page at %d)", type_name, len(features), start)
            if len(got) < self.s.wfs_page_size:
                break
            start += self.s.wfs_page_size
            self._sleep(self.s.page_delay_s)
        ids = [f.get("id") for f in features]
        if len(set(ids)) != len(ids):
            raise DownloadError(f"WFS paging returned duplicate features for {type_name}")
        fc = {"type": "FeatureCollection", "features": features}
        content = json.dumps(fc).encode("utf-8")
        atomic_write_bytes(dest, content)
        meta = {"request": req, "downloaded_utc": utc_now(), "sha256": sha256_bytes(content),
                "size_bytes": len(content), "feature_count": len(features), "query": urlencode(base)}
        write_json(sidecar(dest), meta)
        return {**meta, "cached": False}

    # -------------------------------------------------------------- THREDDS
    def thredds_subset(self, url: str, variable: str, bbox: list[float], dest: Path, stride: int = 1,
                       force: bool = False) -> dict[str, Any]:
        """NetCDF Subset Service request (bbox in lon/lat) saved as NetCDF."""
        w, s, e, n = bbox
        params = {"var": variable, "north": n, "south": s, "east": e, "west": w, "horizStride": stride,
                  "accept": "netcdf"}
        return self.fetch_file(url, dest, force=force, params=params, expect="netcdf")


def sidecar(path: Path) -> Path:
    path = Path(path)
    return path.with_name(path.name + ".meta.json")


def validate_content(content: bytes, expect: str | None, url: str) -> None:
    if not content:
        raise DownloadError(f"Empty response from {url}")
    head = content[:16]
    if expect == "netcdf" and not (head.startswith(b"\x89HDF") or head.startswith(b"CDF")):
        raise DownloadError(f"Expected NetCDF from {url}, got {head!r}")
    if expect == "json":
        try:
            json.loads(content)
        except json.JSONDecodeError as exc:
            raise DownloadError(f"Invalid JSON from {url}: {exc}") from exc
    if expect == "zip" and not head.startswith(b"PK"):
        raise DownloadError(f"Expected ZIP from {url}")
