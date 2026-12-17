"""Geological pipeline: geology polygons, faults, mineral occurrences and boundaries."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import geopandas as gpd

from geodata_pipeline.pipelines.base import (
    TABLE_COLUMNS,
    DatasetProduct,
    Handler,
    PipelineContext,
    clean_records,
    read_and_map,
    run_dataset,
    stage,
    transform_records,
    validate,
)
from geodata_pipeline.validation.quality_checks import QualityReport

log = logging.getLogger("geodata.pipeline.geological")
TABLES = ("geological_units", "geological_structures", "mineral_occurrences", "geographic_boundaries")


def table_frame(gdf: gpd.GeoDataFrame, table: str) -> gpd.GeoDataFrame:
    cols = [c for c in TABLE_COLUMNS[table] if c != "geom"]
    out = gdf.copy()
    for c in cols:
        if c not in out.columns:
            out[c] = None
    return gpd.GeoDataFrame(out[cols + ["geometry"]], geometry="geometry", crs=gdf.crs)


def _read(ctx: PipelineContext, key: str, raw: Path, work: dict[str, Any]) -> None:
    work["mapped"] = read_and_map(ctx, key, raw)


def _validate(ctx: PipelineContext, key: str, work: dict[str, Any]) -> QualityReport:
    return validate(ctx, key, work["mapped"])


def _clean(ctx: PipelineContext, key: str, work: dict[str, Any]) -> None:
    work["clean"], work["stats"] = clean_records(ctx, key, work["mapped"])


def _finish(ctx: PipelineContext, key: str, work: dict[str, Any]) -> DatasetProduct:
    table = ctx.cfg["datasets"][key]["target_table"]
    frame = table_frame(transform_records(ctx, key, work["clean"]), table)
    product = DatasetProduct(key, table, work["raw_path"], work["download"], frame, report=work["report"],
                             cleaning=work["stats"])
    stage(ctx, product)
    log.info("%s: %d records staged (%d flagged invalid, %d geometries repaired)", key, product.records,
             work["report"].invalid_records, work["stats"].get("repaired_geometries", 0))
    return product


HANDLER = Handler(_read, _validate, _clean, _finish)


def keys(ctx: PipelineContext) -> list[str]:
    return [k for k, d in ctx.cfg["datasets"].items() if d["target_table"] in TABLES]


def run(ctx: PipelineContext, only: list[str] | None = None) -> list[DatasetProduct]:
    """Run every phase for the geological datasets (stand-alone use)."""
    return [run_dataset(ctx, k, HANDLER) for k in keys(ctx) if not only or k in only]
