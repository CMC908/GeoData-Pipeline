"""Shapefile-specific checks: sidecar files, encodings and zipped shapefiles."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import geopandas as gpd

from geodata_pipeline.ingestion.vector_ingestion import IngestionError, read_vector

REQUIRED_SIDECARS = (".shx", ".dbf")
RECOMMENDED_SIDECARS = (".prj", ".cpg")


def check_shapefile(path: Path) -> dict[str, Any]:
    """Report missing sidecar files. A shapefile without .shx/.dbf is unreadable;
    without .prj its CRS is unknown (a data-quality problem, not an error)."""
    path = Path(path)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            names = [n.lower() for n in z.namelist()]
        shp = [n for n in names if n.endswith(".shp")]
        if not shp:
            raise IngestionError(f"No .shp inside {path.name}")
        stem = shp[0][:-4]
        present = {ext for ext in REQUIRED_SIDECARS + RECOMMENDED_SIDECARS if f"{stem}{ext}" in names}
    else:
        present = {ext for ext in REQUIRED_SIDECARS + RECOMMENDED_SIDECARS
                   if path.with_suffix(ext).exists() or path.with_suffix(ext.upper()).exists()}
    missing_required = [e for e in REQUIRED_SIDECARS if e not in present]
    missing_recommended = [e for e in RECOMMENDED_SIDECARS if e not in present]
    return {"valid": not missing_required, "missing_required": missing_required,
            "missing_recommended": missing_recommended}


def read_shapefile(path: Path, assume_crs: str | None = None) -> gpd.GeoDataFrame:
    report = check_shapefile(path)
    if not report["valid"]:
        raise IngestionError(f"{Path(path).name}: missing required sidecar files {report['missing_required']}")
    return read_vector(path, assume_crs=assume_crs)
