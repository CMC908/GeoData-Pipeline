"""Configurable field mappings: source schema -> standard schema.

Datasets from different providers name the same attribute differently. A
mapping ``{standard_name: source_name}`` (from the region config) renames
columns; source columns that are not mapped are kept, unchanged, in an
``attributes`` dictionary per record so no source information is lost.
"""

from __future__ import annotations

import logging
from typing import Any

import pandas as pd

log = logging.getLogger("geodata.ingestion")


def apply_field_map(df: pd.DataFrame, field_map: dict[str, str] | None, keep_unmapped: bool = True,
                    case_insensitive: bool = True) -> tuple[pd.DataFrame, list[str]]:
    """Return (mapped frame, missing source fields).

    Missing source fields become all-null standard columns (and are reported),
    so downstream schemas are stable even when providers drop a column.
    """
    field_map = field_map or {}
    lookup = {c.lower(): c for c in df.columns} if case_insensitive else {c: c for c in df.columns}
    out = pd.DataFrame(index=df.index)
    used: set[str] = set()
    missing: list[str] = []
    for std, src in field_map.items():
        col = lookup.get(src.lower() if case_insensitive else src)
        if col is None:
            missing.append(src)
            out[std] = pd.NA
        else:
            out[std] = df[col]
            used.add(col)
    if missing:
        log.warning("Source fields not found (set to null): %s", ", ".join(missing))
    geom_col = df.geometry.name if hasattr(df, "geometry") and "geometry" in df.columns else None
    if keep_unmapped:
        rest = [c for c in df.columns if c not in used and c != geom_col]
        out["attributes"] = df[rest].astype(object).where(df[rest].notna(), None).to_dict("records") \
            if rest else [{} for _ in range(len(df))]
    if geom_col:
        import geopandas as gpd

        return gpd.GeoDataFrame(out, geometry=df.geometry, crs=df.crs), missing
    return out, missing


def normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Lower-case, strip and snake_case column names (original order kept)."""
    out = df.copy()
    out.columns = [str(c).strip().lower().replace(" ", "_").replace("-", "_") for c in out.columns]
    return out


def describe_mapping(field_map: dict[str, Any]) -> list[dict[str, str]]:
    return [{"standard_field": k, "source_field": str(v)} for k, v in (field_map or {}).items()]
