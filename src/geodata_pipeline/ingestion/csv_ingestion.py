"""CSV ingestion: delimiter sniffing, coordinate columns -> points, chunked reading."""

from __future__ import annotations

import csv
import logging
from collections.abc import Iterator
from pathlib import Path

import geopandas as gpd
import pandas as pd

log = logging.getLogger("geodata.ingestion")

LON_NAMES = ("longitude", "lon", "long", "x", "long_gda94", "lon_gda94", "sample_long", "easting")
LAT_NAMES = ("latitude", "lat", "y", "lat_gda94", "sample_lat", "northing")


def sniff_delimiter(path: Path, default: str = ",") -> str:
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        sample = f.read(65536)
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return default


def find_coordinate_columns(columns: list[str]) -> tuple[str | None, str | None]:
    low = {c.lower(): c for c in columns}
    lon = next((low[n] for n in LON_NAMES if n in low), None)
    lat = next((low[n] for n in LAT_NAMES if n in low), None)
    return lon, lat


def read_csv(path: Path, sep: str | None = None, **kwargs) -> pd.DataFrame:
    sep = sep or sniff_delimiter(Path(path))
    return pd.read_csv(path, sep=sep, low_memory=False, **kwargs)


def iter_csv_chunks(path: Path, chunksize: int = 50_000, sep: str | None = None) -> Iterator[pd.DataFrame]:
    """Stream a large CSV in chunks (bounded memory)."""
    sep = sep or sniff_delimiter(Path(path))
    yield from pd.read_csv(path, sep=sep, chunksize=chunksize, low_memory=False)


def to_points(df: pd.DataFrame, x: str | None = None, y: str | None = None, crs: str = "EPSG:4326",
              drop_invalid: bool = False) -> gpd.GeoDataFrame:
    """Build point geometries from coordinate columns.

    Rows with missing / non-numeric coordinates get an empty geometry and are
    flagged in ``_coord_parse_error`` (they are NOT dropped unless asked), so
    the validation report can count them.
    """
    if x is None or y is None:
        fx, fy = find_coordinate_columns(list(df.columns))
        x, y = x or fx, y or fy
    if x is None or y is None:
        raise ValueError(f"Could not find coordinate columns in {list(df.columns)[:20]}")
    xs = pd.to_numeric(df[x], errors="coerce")
    ys = pd.to_numeric(df[y], errors="coerce")
    bad = xs.isna() | ys.isna()
    geom = gpd.points_from_xy(xs.fillna(0), ys.fillna(0))
    g = gpd.GeoDataFrame(df.copy(), geometry=geom, crs=crs)
    g.loc[bad, "geometry"] = None
    g["_coord_parse_error"] = bad.to_numpy()
    if drop_invalid:
        g = g[~bad].copy()
    if bad.any():
        log.warning("%d rows have missing or non-numeric coordinates", int(bad.sum()))
    return g


def ingest_csv(path: Path, x: str | None = None, y: str | None = None, crs: str = "EPSG:4326",
               sep: str | None = None) -> gpd.GeoDataFrame:
    return to_points(read_csv(path, sep=sep), x, y, crs)
