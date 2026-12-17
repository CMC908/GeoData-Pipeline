"""Cleaning and standardisation that never alters scientific measurements.

* Text: whitespace trimmed, empty strings -> null, consistent case for codes.
* Identifiers: cast to string so '123' and 123 compare equal.
* Measurements: parsed to numbers; the *original* value is preserved in the
  raw file and in the record's ``attributes``. Below-detection-limit codes
  (negative values or '<x') are marked with a flag, never replaced.
* Geometries: repaired with ``make_valid`` (the repair is counted and logged).
* Exact duplicate records are marked; removal (keeping the first) happens only
  for byte-identical duplicates and is recorded in the lineage manifest.
"""

from __future__ import annotations

import logging
import re

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiLineString, MultiPolygon

log = logging.getLogger("geodata.processing")
_BDL = re.compile(r"^\s*<\s*([0-9.]+)\s*$")


def clean_text(df: pd.DataFrame, columns: list[str] | None = None) -> pd.DataFrame:
    out = df.copy()
    cols = columns or [c for c in out.columns if out[c].dtype == object and c not in ("geometry", "attributes")]
    for c in cols:
        if c not in out.columns:
            continue
        s = out[c]
        mask = s.notna() & s.map(lambda v: isinstance(v, str))
        s = s.where(~mask, s[mask].str.strip().str.replace(r"\s+", " ", regex=True))
        out[c] = s.where(~(mask & (s.astype(str) == "")), None)
    return out


def standardise_ids(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    out = df.copy()
    for c in columns:
        if c in out.columns:
            v = out[c]
            num = pd.to_numeric(v, errors="coerce")
            as_int = num.notna() & (num == np.floor(num))
            s = v.astype(object).where(v.notna(), None)
            s = s.where(~as_int, num[as_int].astype("int64").astype(str))
            out[c] = s.map(lambda x: str(x).strip() if x is not None else None)
    return out


def parse_measurement(s: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Return (numeric value, below-detection flag).

    '<5' -> value 5, flag True (the detection limit, reported as such);
    negative numbers -> value unchanged, flag True (common BDL convention);
    the value is not replaced by half the limit or any other substitute.
    """
    text = s.astype(str)
    m = text.str.extract(_BDL, expand=False)
    num = pd.to_numeric(s, errors="coerce")
    num = num.where(m.isna(), pd.to_numeric(m, errors="coerce"))
    bdl = m.notna() | (num < 0)
    return num.astype("float64"), bdl.fillna(False)


def repair_geometries(gdf: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, int]:
    g = gdf.geometry
    has = g.notna() & ~g.is_empty
    bad = has & ~g.is_valid
    n = int(bad.sum())
    if n:
        out = gdf.copy()
        fixed = shapely.make_valid(out.geometry[bad].to_numpy())
        out.loc[bad, out.geometry.name] = fixed
        # make_valid may return GeometryCollections; keep the polygonal/linear part.
        out[out.geometry.name] = out.geometry.apply(_dominant_part)
        log.info("Repaired %d invalid geometries", n)
        return out, n
    return gdf, 0


def _dominant_part(geom):  # type: ignore[no-untyped-def]
    if geom is None or geom.geom_type != "GeometryCollection":
        return geom
    parts = list(geom.geoms)
    for kind in ("Polygon", "LineString", "Point"):
        same = [p for p in parts if kind in p.geom_type]
        if same:
            return shapely.union_all(same)
    return geom


def drop_exact_duplicates(gdf: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, int]:
    from geodata_pipeline.validation.quality_checks import duplicate_rows

    dup = duplicate_rows(gdf)
    return gdf[~dup].copy(), int(dup.sum())


def to_multi(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Promote single-part polygons/lines to multi-part (uniform database column types)."""
    out = gdf.copy()
    gt = out.geom_type
    if gt.isin(["Polygon"]).any():
        out.loc[gt == "Polygon", out.geometry.name] = [MultiPolygon([g]) for g in out.geometry[gt == "Polygon"]]
    if gt.isin(["LineString"]).any():
        out.loc[gt == "LineString", out.geometry.name] = [MultiLineString([g])
                                                          for g in out.geometry[gt == "LineString"]]
    return out
