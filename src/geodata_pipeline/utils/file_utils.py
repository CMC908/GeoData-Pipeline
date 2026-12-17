"""File helpers: checksums, format detection, atomic writes, JSON I/O."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

CHUNK = 1 << 20

# Extension -> canonical format name.
EXTENSIONS = {
    ".csv": "csv", ".txt": "csv", ".tsv": "csv",
    ".geojson": "geojson", ".json": "geojson",
    ".gpkg": "gpkg", ".shp": "shapefile", ".zip": "zip",
    ".parquet": "parquet", ".geoparquet": "parquet",
    ".tif": "geotiff", ".tiff": "geotiff", ".nc": "netcdf", ".img": "raster", ".vrt": "raster",
    ".asc": "raster",
}
RASTER_FORMATS = {"geotiff", "netcdf", "raster"}
VECTOR_FORMATS = {"geojson", "gpkg", "shapefile", "parquet"}

# Magic bytes for content sniffing (extension can lie).
MAGIC = [
    (b"II*\x00", "geotiff"), (b"MM\x00*", "geotiff"), (b"II+\x00", "geotiff"),
    (b"\x89HDF", "netcdf"), (b"CDF\x01", "netcdf"), (b"CDF\x02", "netcdf"),
    (b"SQLite format 3\x00", "gpkg"), (b"PK\x03\x04", "zip"), (b"PAR1", "parquet"),
    (b"\x00\x00\x27\x0a", "shapefile"),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def detect_format(path: Path) -> str:
    """Detect a file's format from its content first, then its extension."""
    path = Path(path)
    with open(path, "rb") as f:
        head = f.read(64)
    for magic, fmt in MAGIC:
        if head.startswith(magic):
            if fmt == "zip":
                return "zip_shapefile" if zip_contains_shapefile(path) else "zip"
            return fmt
    stripped = head.lstrip()
    if stripped.startswith(b"{"):
        return "geojson"
    ext = EXTENSIONS.get(path.suffix.lower())
    if ext:
        return ext
    if b"," in head or b";" in head or b"\t" in head:
        return "csv"
    return "unknown"


def zip_contains_shapefile(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.lower().endswith(".shp") for n in z.namelist())
    except zipfile.BadZipFile:
        return False


def ensure_dir(path: Path) -> Path:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path = Path(path)
    ensure_dir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


class _Encoder(json.JSONEncoder):
    def default(self, o: Any) -> Any:
        if isinstance(o, np.integer):
            return int(o)
        if isinstance(o, np.floating):
            return None if np.isnan(o) else float(o)
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, Path):
            return o.as_posix()
        if hasattr(o, "isoformat"):
            return o.isoformat()
        return super().default(o)


def write_json(path: Path, obj: Any) -> Path:
    atomic_write_bytes(Path(path), json.dumps(obj, indent=2, cls=_Encoder, sort_keys=False).encode("utf-8"))
    return Path(path)


def read_json(path: Path, default: Any = None) -> Any:
    path = Path(path)
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def relpath(path: Path, root: Path) -> str:
    """Portable (POSIX, root-relative) path for manifests and the database."""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"
