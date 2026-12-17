"""Scientific data integration: one analytical record per geochemical sample.

For each sample (base dataset) the integration adds spatial context from the
other datasets, always keeping the source identifier and the match quality:

* geology polygon containing the sample (unit name, rock type) + number of matches;
* distance (m) to the nearest mapped fault;
* nearest recorded mineral occurrence (site id, commodity, distance) within a limit;
* nearest gravity station (station id, Bouguer anomaly, distance) within a limit -
  the station value is NOT interpolated, and the distance is kept so users can
  decide what separation is acceptable;
* magnetic-anomaly and elevation values sampled from the rasters at the sample.

Measurements keep their original units (column suffixes such as ``_ppm``).
Nothing here averages or merges measurements of different kinds.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd

from geodata_pipeline.processing.raster_processing import sample_raster
from geodata_pipeline.processing.spatial_joining import nearest, overlap_fraction, point_in_polygon

log = logging.getLogger("geodata.integration")


def integrate_samples(base: gpd.GeoDataFrame, layers: dict[str, gpd.GeoDataFrame], rasters: dict[str, Path],
                      cfg: dict[str, Any], base_columns: list[str]) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    icfg = cfg["integration"]
    prj = cfg["region"]["projected_crs"]
    out = base[base_columns + ["geometry"]].copy()
    coverage: dict[str, Any] = {"n_samples": len(base), "n_base_records": len(base), "joins": {}}

    for key in icfg.get("point_in_polygon", []):
        if key not in layers:
            continue
        poly = layers[key]
        cols = [c for c in ("unit_name", "rock_type", "dominant_rock", "age") if c in poly.columns]
        j = point_in_polygon(out, poly, cols, key)
        out = out.join(j)
        matched = int((j[f"{key}_n_matches"] > 0).sum())
        coverage["joins"][key] = {"method": "point in polygon", "matched": matched,
                                  "unmatched": len(out) - matched,
                                  "multiple_matches": int((j[f"{key}_n_matches"] > 1).sum()),
                                  "extent_overlap": round(overlap_fraction(base, poly, prj), 3)}

    for key in icfg.get("nearest_line", []):
        if key not in layers:
            continue
        j = nearest(out, layers[key], prj, ["source_feature_id"], key)
        out = out.join(j)
        d = j[f"{key}_distance_m"]
        coverage["joins"][key] = {"method": "nearest line (projected)", "median_distance_m": float(d.median()),
                                  "matched": int(d.notna().sum())}

    for key, opts in (icfg.get("nearest_point") or {}).items():
        if key not in layers:
            continue
        tgt = layers[key]
        for col, val in (opts.get("where") or {}).items():
            tgt = tgt[tgt[col].astype(str) == str(val)]
        id_col = opts.get("id_column") or next(c for c in ("source_site_id", "station_id", "source_feature_id",
                                                             "name") if c in tgt.columns)
        cols = [id_col] + [c for c in dict.fromkeys(("main_commodity", "boundary_type", opts.get("value_column")))
                           if c and c in tgt.columns and c != id_col]
        j = nearest(out, tgt, prj, cols, key, max_distance_m=opts.get("max_distance_m"))
        out = out.join(j)
        d = j[f"{key}_distance_m"]
        coverage["joins"][key] = {"method": f"nearest point within {opts.get('max_distance_m')} m"
                                            + (f" where {opts['where']}" if opts.get("where") else ""),
                                  "matched": int(d.notna().sum()), "unmatched": int(d.isna().sum()),
                                  "median_distance_m": float(d.median()) if d.notna().any() else None}

    for key in icfg.get("raster_sample", []):
        path = rasters.get(key)
        if path is None or not Path(path).exists():
            continue
        vals = sample_raster(path, out)
        unit = cfg["datasets"][key].get("unit", "")
        col = f"{key}_{unit.replace('/', '_per_').replace('%', 'pct')}" if unit else key
        out[col] = vals
        coverage["joins"][key] = {"method": "raster sample (nearest cell)", "column": col,
                                  "matched": int(np.isfinite(vals).sum()),
                                  "nodata_or_outside": int((~np.isfinite(vals)).sum())}
    return out, coverage


def analyte_wide(results: pd.DataFrame, id_col: str = "sample_id") -> pd.DataFrame:
    """Long (sample, element, unit, value) -> wide columns named ``<element>_<unit>``."""
    if results.empty:
        return pd.DataFrame()
    r = results.copy()
    r["col"] = r["element"] + "_" + r["unit"].str.replace("%", "pct").str.replace("/", "_per_")
    return r.pivot_table(index=id_col, columns="col", values="value", aggfunc="first")


def sampling_bias_summary(samples: gpd.GeoDataFrame, projected_crs: str, cell_km: float = 10.0) -> dict[str, Any]:
    """Describe how unevenly samples cover the area (fraction of empty grid cells, clustering)."""
    p = samples.to_crs(projected_crs)
    if not len(p):
        return {}
    minx, miny, maxx, maxy = p.total_bounds
    c = cell_km * 1000
    nx, ny = max(int(np.ceil((maxx - minx) / c)), 1), max(int(np.ceil((maxy - miny) / c)), 1)
    ix = np.clip(((p.geometry.x - minx) // c).astype(int), 0, nx - 1)
    iy = np.clip(((p.geometry.y - miny) // c).astype(int), 0, ny - 1)
    counts = pd.Series(1, index=pd.MultiIndex.from_arrays([ix, iy])).groupby(level=[0, 1]).sum()
    total_cells = nx * ny
    top10 = counts.sort_values(ascending=False).head(max(int(len(counts) * 0.1), 1)).sum()
    return {"grid_cell_km": cell_km, "cells_total": total_cells, "cells_with_samples": len(counts),
            "fraction_cells_empty": round(1 - len(counts) / total_cells, 3),
            "share_of_samples_in_busiest_10pct_cells": round(float(top10 / len(p)), 3)}
