"""Geophysical pipeline: gravity stations (point measurements) and gridded rasters
(magnetics, elevation). Rasters keep their native grid and CRS - resampling
would alter the measured values - and only their extent is stored in EPSG:4326."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import rasterio

from geodata_pipeline.ingestion.field_mapping import apply_field_map
from geodata_pipeline.ingestion.raster_ingestion import ingest_raster, is_placeholder_crs
from geodata_pipeline.pipelines.base import (
    DatasetProduct,
    Handler,
    PipelineContext,
    clean_records,
    dataset_config_hash,
    read_raw,
    run_dataset,
    stage,
    transform_records,
    validate,
)
from geodata_pipeline.utils.file_utils import relpath, sha256_file, write_json
from geodata_pipeline.validation.quality_checks import Issue, QualityReport, mad_outliers

log = logging.getLogger("geodata.pipeline.geophysical")


# ----------------------------------------------------------- point stations
def _read_stations(ctx: PipelineContext, key: str, raw_path: Path, work: dict[str, Any]) -> None:
    ds = ctx.cfg["datasets"][key]
    raw = read_raw(ctx, key, raw_path)
    mapped, missing = apply_field_map(raw, ds.get("field_map"))
    low = {c.lower(): c for c in raw.columns}
    present = {m: low[m.lower()] for m in ds.get("measurements", {}) if m.lower() in low}
    for c in present.values():
        mapped[c] = pd.to_numeric(raw[c], errors="coerce").to_numpy()
    work.update(mapped=mapped, present=present)
    ctx.lineage.add_step(key, "map_fields", "station fields mapped; measurement columns kept with configured units",
                         missing_source_fields=missing, measurements=list(present.values()))


def _validate_stations(ctx: PipelineContext, key: str, work: dict[str, Any]) -> QualityReport:
    return validate(ctx, key, work["mapped"], measurement_columns=list(work["present"].values()), log_scale=False)


def _clean_stations(ctx: PipelineContext, key: str, work: dict[str, Any]) -> None:
    work["clean"], work["stats"] = clean_records(ctx, key, work["mapped"])


def _finish_stations(ctx: PipelineContext, key: str, work: dict[str, Any]) -> DatasetProduct:
    ds = ctx.cfg["datasets"][key]
    clean = transform_records(ctx, key, work["clean"])
    stats = work["stats"]
    threshold = ctx.cfg["validation"].get("outlier_mad_threshold", 3.5)
    rows = []
    for src, spec in ds.get("measurements", {}).items():
        col = work["present"].get(src)
        if col is None:
            continue
        v = pd.to_numeric(clean[col], errors="coerce")
        rows.append(gpd.GeoDataFrame({
            "station_id": clean["station_id"], "measurement_type": spec["measurement_type"], "value": v,
            "unit": spec["unit"], "elevation_m": pd.to_numeric(clean.get("elevation_m"), errors="coerce"),
            "reliability": pd.to_numeric(clean.get("reliability"), errors="coerce"),
            "outlier_flag": mad_outliers(v, threshold, log=False)}, geometry=clean.geometry, crs=clean.crs))
    long = gpd.GeoDataFrame(pd.concat(rows, ignore_index=True), geometry="geometry", crs=clean.crs)
    long = long[long["value"].notna()]
    dup = long.duplicated(["station_id", "measurement_type"])
    stats.update({"stations": len(clean), "measurements": int((~dup).sum()), "duplicate_measurements": int(dup.sum())})
    long = long[~dup].copy()
    ctx.lineage.add_step(key, "reshape_measurements", "station x measurement-type rows; values unchanged, units from "
                         "config; robust outliers flagged", measurements=len(long))
    product = DatasetProduct(key, ds["target_table"], work["raw_path"], work["download"], long,
                             report=work["report"], cleaning=stats)
    station_cols = [c for c in clean.columns if c not in ("geometry", "attributes")]
    product.extra["stations"] = pd.DataFrame(clean[station_cols]).assign(lon=clean.geometry.x, lat=clean.geometry.y)
    stage(ctx, product)
    log.info("%s: %d stations, %d measurements", key, len(clean), len(long))
    return product


STATIONS = Handler(_read_stations, _validate_stations, _clean_stations, _finish_stations)


# ------------------------------------------------------------------ rasters
def _read_raster(ctx: PipelineContext, key: str, raw_path: Path, work: dict[str, Any]) -> None:
    ds = ctx.cfg["datasets"][key]
    var = ds.get("variable")
    name = f'NETCDF:"{raw_path.as_posix()}":{var}' if var and raw_path.suffix == ".nc" else raw_path.as_posix()
    with rasterio.open(name) as src:
        work["raw_info"] = {"width": src.width, "height": src.height, "crs": src.crs.to_string() if src.crs else None,
                            "placeholder_crs": bool(src.crs) and is_placeholder_crs(src.crs),
                            "dtype": src.dtypes[0], "nodata": src.nodata}


def _validate_raster(ctx: PipelineContext, key: str, work: dict[str, Any]) -> QualityReport:
    info = work["raw_info"]
    rep = QualityReport(dataset=key, total_records=info["width"] * info["height"])
    if info["crs"] is None or info.get("placeholder_crs"):
        ds = ctx.cfg["datasets"][key]
        assumed = ds.get("declared_crs") or ctx.cfg["region"].get("source_crs", "EPSG:4283")
        why = "GDAL placeholder sphere" if info["crs"] else "no CRS in the file"
        rep.crs_problems.append(f"raster file has no usable CRS ({why}); the provider's "
                                f"documented CRS {assumed} is assigned")
        rep.add(Issue("crs", "warning", 1, rep.crs_problems[-1]))
    rep.extra["raw_raster"] = info
    ctx.lineage.add_step(key, "validate", "raster structure and CRS check", **rep.summary())
    return rep


def _clean_raster(ctx: PipelineContext, key: str, work: dict[str, Any]) -> None:
    work["stats"] = {"input_records": 1, "output_records": 1, "note": "raster values are not cleaned or altered"}


def _finish_raster(ctx: PipelineContext, key: str, work: dict[str, Any]) -> DatasetProduct:
    ds = ctx.cfg["datasets"][key]
    out = ctx.processed_dir / "rasters" / f"{key}.tif"
    path, info = ingest_raster(work["raw_path"], out, ds.get("variable"),
                               ds.get("declared_crs") or ctx.cfg["region"].get("source_crs", "EPSG:4283"))
    info["unit"] = ds.get("unit")
    rep = work["report"]
    rep.extra["raster"] = info
    rep.add(Issue("raster_nodata", "info" if info["nodata_fraction"] < 0.2 else "warning",
                  int(round(info["nodata_fraction"] * rep.total_records)),
                  f"{info['nodata_fraction']:.1%} of cells are nodata"))
    ctx.lineage.add_step(key, "raster_to_geotiff", "raster subset -> north-up, tiled, compressed GeoTIFF in the "
                         "native grid (values unchanged; nodata = -99999)",
                         **{k: info[k] for k in ("width", "height", "crs", "nodata_fraction")})
    ctx.lineage.record_output(key, "geotiff", path, unit=ds.get("unit"))
    product = DatasetProduct(key, "raster_layers", work["raw_path"], work["download"], raster_path=path,
                             raster_info=info, report=rep, cleaning=work["stats"])
    write_json(ctx.staging_dir / f"{key}.product.json", {
        "key": key, "table": "raster_layers", "raw_path": relpath(work["raw_path"], ctx.root),
        "raw_sha256": sha256_file(work["raw_path"]), "dataset_config_sha256": dataset_config_hash(ctx, key),
        "download": work["download"], "cleaning": product.cleaning, "extra": [],
        "raster_path": relpath(path, ctx.root), "raster_info": info, "report": rep.to_dict()})
    log.info("%s: raster %dx%d, %.1f%% nodata", key, info["width"], info["height"], 100 * info["nodata_fraction"])
    return product


RASTERS = Handler(_read_raster, _validate_raster, _clean_raster, _finish_raster)


def handler_for(table: str) -> Handler:
    return STATIONS if table == "geophysical_measurements" else RASTERS


def keys(ctx: PipelineContext) -> list[str]:
    return [k for k, d in ctx.cfg["datasets"].items()
            if d["target_table"] in ("geophysical_measurements", "raster_layers")]


def run(ctx: PipelineContext, only: list[str] | None = None) -> list[DatasetProduct]:
    return [run_dataset(ctx, k, handler_for(ctx.cfg["datasets"][k]["target_table"]))
            for k in keys(ctx) if not only or k in only]
