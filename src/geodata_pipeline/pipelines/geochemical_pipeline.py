"""Geochemical pipeline: samples + long-format analytical results.

The source table is wide (one column per analyte, unit in the column name).
It is split into
* ``geochemical_samples`` - one row per sample (location, material, depth), and
* ``geochemical_results`` - one row per sample x analyte with ``value``,
  ``unit`` (from the source column; never converted), method/technique,
  ``below_detection`` and ``outlier_flag``.
Original wide values remain in the raw file and in each sample's attributes.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd

from geodata_pipeline.ingestion.field_mapping import apply_field_map
from geodata_pipeline.pipelines.base import (
    DatasetProduct,
    Handler,
    PipelineContext,
    clean_records,
    read_raw,
    run_dataset,
    stage,
    transform_records,
    validate,
)
from geodata_pipeline.pipelines.geological_pipeline import table_frame
from geodata_pipeline.processing.data_cleaning import parse_measurement
from geodata_pipeline.validation.quality_checks import Issue, QualityReport, mad_outliers, referential_integrity

log = logging.getLogger("geodata.pipeline.geochemical")
UNIT_SUFFIXES = ("_WEIGHT_PERCENT", "_PPM", "_PPB", "_PCT")
RESULT_COLUMNS = ["sample_id", "element", "value", "unit", "source_column", "method", "technique",
                  "below_detection", "outlier_flag"]


def analyte_prefix(column: str) -> str:
    for suf in UNIT_SUFFIXES:
        if column.upper().endswith(suf):
            return column[: -len(suf)]
    return column


def results_long(raw: pd.DataFrame, sample_ids: pd.Series, analytes: dict[str, dict[str, str]],
                 threshold: float) -> pd.DataFrame:
    """Wide analyte columns -> long results. Only measured (non-null) values become rows."""
    frames = []
    low = {c.lower(): c for c in raw.columns}
    for src, spec in analytes.items():
        col = low.get(src.lower())
        if col is None:
            continue
        value, bdl = parse_measurement(raw[col])
        prefix = analyte_prefix(col)
        method = raw[low[f"{prefix}_method".lower()]] if f"{prefix}_method".lower() in low else None
        tech = raw[low[f"{prefix}_technique".lower()]] if f"{prefix}_technique".lower() in low else None
        df = pd.DataFrame({"sample_id": sample_ids.to_numpy(), "element": spec["element"], "value": value.to_numpy(),
                           "unit": spec["unit"], "source_column": col,
                           "method": method.to_numpy() if method is not None else None,
                           "technique": tech.to_numpy() if tech is not None else None,
                           "below_detection": bdl.to_numpy(),
                           "outlier_flag": mad_outliers(value, threshold, log=True).to_numpy()})
        frames.append(df[df["value"].notna()])
    if not frames:
        return pd.DataFrame(columns=RESULT_COLUMNS)
    return pd.concat(frames, ignore_index=True)[RESULT_COLUMNS]


def _read(ctx: PipelineContext, key: str, raw_path: Path, work: dict[str, Any]) -> None:
    ds = ctx.cfg["datasets"][key]
    raw = read_raw(ctx, key, raw_path)
    mapped, missing = apply_field_map(raw, ds.get("field_map"))
    low = {c.lower(): c for c in raw.columns}
    analytes: dict[str, Any] = ds.get("analytes", {})
    present = [low[a.lower()] for a in analytes if a.lower() in low]
    absent = [a for a in analytes if a.lower() not in low]
    for c in present:  # validation needs the measurement columns alongside the standard fields
        mapped[c] = raw[c].to_numpy()
    work.update(raw=raw, mapped=mapped, present=present)
    ctx.lineage.add_step(key, "map_fields", "standard sample fields mapped; analyte columns kept for validation",
                         missing_source_fields=missing, analytes=present, configured_analytes_absent=absent)


def _validate(ctx: PipelineContext, key: str, work: dict[str, Any]) -> QualityReport:
    return validate(ctx, key, work["mapped"], measurement_columns=work["present"], log_scale=True)


def _clean(ctx: PipelineContext, key: str, work: dict[str, Any]) -> None:
    work["clean"], work["stats"] = clean_records(ctx, key, work["mapped"].drop(columns=work["present"]))


def _finish(ctx: PipelineContext, key: str, work: dict[str, Any]) -> DatasetProduct:
    ds = ctx.cfg["datasets"][key]
    clean, stats, report = work["clean"], work["stats"], work["report"]
    kept = work["raw"].loc[clean.index]  # raw values of the samples that survived cleaning
    threshold = ctx.cfg["validation"].get("outlier_mad_threshold", 3.5)
    results = results_long(kept, clean["sample_id"], ds.get("analytes", {}), threshold)
    orphans = referential_integrity(results["sample_id"], set(clean["sample_id"]))
    report.add(Issue("referential_integrity", "error", int(orphans.sum()),
                     "analytical results whose sample_id is not in the sample table"))
    dup = results.duplicated(["sample_id", "element"])
    report.add(Issue("duplicate_result", "warning", int(dup.sum()), "more than one result per sample and element"))
    results = results[~dup]
    stats.update({"results": len(results), "below_detection": int(results["below_detection"].sum()),
                  "outlier_flags": int(results["outlier_flag"].sum())})
    ctx.lineage.add_step(key, "split_results", "wide analyte columns -> long results; '<x' and negative values "
                         "flagged below_detection (values kept); robust outliers flagged, not removed",
                         results=len(results), below_detection=stats["below_detection"],
                         outlier_flags=stats["outlier_flags"])
    samples = table_frame(transform_records(ctx, key, clean), "geochemical_samples")
    product = DatasetProduct(key, ds["target_table"], work["raw_path"], work["download"], samples,
                             {"results": results}, report, cleaning=stats)
    stage(ctx, product)
    log.info("%s: %d samples, %d analytical results", key, len(samples), len(results))
    return product


HANDLER = Handler(_read, _validate, _clean, _finish)


def keys(ctx: PipelineContext) -> list[str]:
    return [k for k, d in ctx.cfg["datasets"].items() if d["target_table"] == "geochemical_samples"]


def run(ctx: PipelineContext, only: list[str] | None = None) -> list[DatasetProduct]:
    return [run_dataset(ctx, k, HANDLER) for k in keys(ctx) if not only or k in only]


def to_geodataframe(samples: pd.DataFrame) -> gpd.GeoDataFrame:
    return samples if isinstance(samples, gpd.GeoDataFrame) else gpd.GeoDataFrame(samples, geometry="geometry")
