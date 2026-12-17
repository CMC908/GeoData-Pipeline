"""Vector ingestion (GeoJSON, GeoPackage, Shapefile, GeoParquet) via pyogrio/GDAL."""

from __future__ import annotations

import logging
from pathlib import Path

import geopandas as gpd

from geodata_pipeline.utils.file_utils import detect_format

log = logging.getLogger("geodata.ingestion")


class IngestionError(RuntimeError):
    """Input file could not be read or is not a supported format."""


def list_layers(path: Path) -> list[str]:
    import pyogrio

    return [str(name) for name, _ in pyogrio.list_layers(path)]


def read_vector(path: Path, layer: str | None = None, bbox: tuple[float, float, float, float] | None = None,
                assume_crs: str | None = None) -> gpd.GeoDataFrame:
    """Read any supported vector file into a GeoDataFrame.

    ``assume_crs`` is applied only when the file carries no CRS (the fact is
    logged); an existing CRS is never overwritten.
    """
    path = Path(path)
    if not path.exists():
        raise IngestionError(f"File not found: {path}")
    fmt = detect_format(path)
    try:
        if fmt == "parquet":
            g = gpd.read_parquet(path)
        elif fmt == "zip_shapefile":
            g = gpd.read_file(f"zip://{path.as_posix()}", engine="pyogrio", bbox=bbox)
        elif fmt in ("geojson", "gpkg", "shapefile"):
            g = gpd.read_file(path, layer=layer, engine="pyogrio", bbox=bbox)
        else:
            raise IngestionError(f"Unsupported vector format '{fmt}' for {path.name}")
    except IngestionError:
        raise
    except Exception as exc:
        raise IngestionError(f"Could not read {path.name}: {exc}") from exc
    if g.crs is None and assume_crs:
        log.warning("%s has no CRS; assuming %s", path.name, assume_crs)
        g = g.set_crs(assume_crs)
    return g


def write_vector(gdf: gpd.GeoDataFrame, path: Path, layer: str | None = None) -> Path:
    """Write GeoJSON / GeoPackage / Shapefile / GeoParquet based on the extension."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower()
    if suffix in (".parquet", ".geoparquet"):
        gdf.to_parquet(path, index=False)
    elif suffix == ".gpkg":
        gdf.to_file(path, layer=layer or path.stem, driver="GPKG", engine="pyogrio")
    elif suffix == ".shp":
        gdf.to_file(path, driver="ESRI Shapefile", engine="pyogrio")
    elif suffix in (".geojson", ".json"):
        gdf.to_file(path, driver="GeoJSON", engine="pyogrio")
    else:
        raise IngestionError(f"Unsupported output format: {suffix}")
    return path
