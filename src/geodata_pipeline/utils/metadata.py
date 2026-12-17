"""Metadata extraction, environment capture and the data-lineage manifest."""

from __future__ import annotations

import platform
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any

from geodata_pipeline import __version__
from geodata_pipeline.utils.file_utils import detect_format, read_json, relpath, sha256_file, write_json

KEY_PACKAGES = ["numpy", "pandas", "geopandas", "shapely", "pyproj", "rasterio", "pyogrio", "pandera",
                "sqlalchemy", "geoalchemy2", "psycopg", "streamlit"]


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def software_versions() -> dict[str, str]:
    out = {"geodata_pipeline": __version__, "python": platform.python_version()}
    for p in KEY_PACKAGES:
        try:
            out[p] = importlib_metadata.version(p)
        except importlib_metadata.PackageNotFoundError:
            out[p] = "not installed"
    try:
        import rasterio

        out["gdal"] = rasterio.__gdal_version__
    except ImportError:  # pragma: no cover
        pass
    try:
        import pyproj

        out["proj"] = pyproj.proj_version_str
    except ImportError:  # pragma: no cover
        pass
    return out


def hardware_info() -> dict[str, Any]:
    import psutil

    return {
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or platform.machine(),
        "cpu_count_logical": psutil.cpu_count(logical=True),
        "cpu_count_physical": psutil.cpu_count(logical=False),
        "memory_total_gb": round(psutil.virtual_memory().total / 1e9, 1),
        "python_executable": Path(sys.executable).name,
    }


def vector_metadata(path: Path, layer: str | None = None) -> dict[str, Any]:
    import pyogrio

    info = pyogrio.read_info(path, layer=layer, force_feature_count=True, force_total_bounds=True)
    tb = info.get("total_bounds")
    bounds = [float(v) for v in tb] if tb is not None else None
    return {
        "kind": "vector",
        "driver": info.get("driver"),
        "crs": info.get("crs"),
        "geometry_type": info.get("geometry_type"),
        "feature_count": int(info.get("features", -1)),
        "fields": list(info.get("fields", [])),
        "dtypes": [str(d) for d in info.get("dtypes", [])],
        "bounds": bounds,
    }


def raster_metadata(path: Path) -> dict[str, Any]:
    import rasterio

    with rasterio.open(path) as src:
        return {
            "kind": "raster",
            "driver": src.driver,
            "crs": src.crs.to_string() if src.crs else None,
            "width": src.width,
            "height": src.height,
            "count": src.count,
            "dtype": src.dtypes[0],
            "nodata": src.nodata,
            "resolution": [abs(src.transform.a), abs(src.transform.e)],
            "bounds": list(src.bounds),
            "units": list(src.units) if src.units else None,
        }


def csv_metadata(path: Path, sep: str | None = None, sample_rows: int = 1000) -> dict[str, Any]:
    import pandas as pd

    df = pd.read_csv(path, sep=sep, engine="python" if sep is None else "c", nrows=sample_rows)
    with open(path, "rb") as f:
        n_lines = sum(1 for _ in f)
    return {"kind": "table", "columns": list(df.columns), "dtypes": [str(d) for d in df.dtypes],
            "row_count": max(n_lines - 1, 0)}


def extract_metadata(path: Path) -> dict[str, Any]:
    """Format-aware metadata for any supported file, plus size and SHA-256."""
    path = Path(path)
    fmt = detect_format(path)
    meta: dict[str, Any] = {"file": path.name, "format": fmt, "size_bytes": path.stat().st_size,
                            "sha256": sha256_file(path)}
    if fmt in ("geotiff", "netcdf", "raster"):
        meta.update(raster_metadata(path))
    elif fmt in ("geojson", "gpkg", "shapefile", "parquet"):
        if fmt == "parquet":
            import geopandas as gpd

            g = gpd.read_parquet(path)
            meta.update({"kind": "vector", "crs": g.crs.to_string() if g.crs else None,
                         "feature_count": len(g), "fields": [c for c in g.columns if c != "geometry"],
                         "bounds": list(g.total_bounds)})
        else:
            meta.update(vector_metadata(path))
    elif fmt == "zip_shapefile":
        meta.update(vector_metadata(Path(f"/vsizip/{path.as_posix()}")))
    elif fmt == "csv":
        meta.update(csv_metadata(path))
    return meta


# --------------------------------------------------------------------------- #
# Data lineage
# --------------------------------------------------------------------------- #
@dataclass
class LineageManifest:
    """Machine-readable lineage: source -> raw file -> transformation steps -> outputs.

    Every processed dataset records its original source URL, download time,
    SHA-256 checksums of inputs and outputs, the ordered transformation steps,
    the software versions and the hash of the configuration used.
    """

    path: Path
    root: Path
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        existing = read_json(self.path, {})
        self.data = existing or {"manifest_version": 1, "datasets": {}}

    def start_run(self, config_hash: str, region: str) -> None:
        self.data.update({"last_run_id": self.run_id, "region": region, "config_sha256": config_hash,
                          "software": software_versions(), "updated_utc": utc_now()})

    def record_source(self, key: str, source: dict[str, Any], raw_path: Path, download: dict[str, Any]) -> None:
        entry = self.data["datasets"].setdefault(key, {})
        entry["source"] = {k: source.get(k) for k in ("title", "provider", "url", "licence", "kind", "type_name")
                           if source.get(k) is not None}
        entry["raw"] = {"path": relpath(raw_path, self.root), "sha256": sha256_file(raw_path),
                        "size_bytes": raw_path.stat().st_size, **download}
        # Keep the previous run's steps aside: if the staged product is reused they are restored.
        entry["previous_steps"] = entry.get("steps", [])
        entry["steps"] = []

    def restore_previous_steps(self, key: str) -> None:
        entry = self.data["datasets"].get(key, {})
        prev = [st for st in entry.pop("previous_steps", []) if st.get("step") != "reuse_staged"]
        entry["steps"] = prev + entry.get("steps", [])

    def add_step(self, key: str, step: str, description: str, **details: Any) -> None:
        entry = self.data["datasets"].setdefault(key, {"steps": []})
        entry.setdefault("steps", []).append({"step": step, "description": description, "run_id": self.run_id,
                                              "timestamp_utc": utc_now(), **details})

    def record_output(self, key: str, name: str, path: Path, **details: Any) -> None:
        entry = self.data["datasets"].setdefault(key, {})
        entry.setdefault("outputs", {})[name] = {"path": relpath(path, self.root), "sha256": sha256_file(path),
                                                 "created_utc": utc_now(), "run_id": self.run_id, **details}

    def set_run_id(self, run_id: str) -> None:
        self.run_id = run_id
        self.data["last_run_id"] = run_id

    def save(self) -> Path:
        self.data["updated_utc"] = utc_now()
        for entry in self.data.get("datasets", {}).values():
            entry.pop("previous_steps", None)
        return write_json(self.path, self.data)
