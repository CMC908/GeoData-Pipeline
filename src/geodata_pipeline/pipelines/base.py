"""Shared building blocks for the domain pipelines.

A ``PipelineContext`` carries the configuration, run id, lineage manifest and
the intermediate products of one run. Each dataset goes through the same
stages: acquire -> read -> map fields -> validate -> clean/standardise ->
stage (GeoParquet) -> load (PostGIS). Intermediate products are written to
``data/staging/<region>/`` so an interrupted run can resume without
re-processing finished datasets.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from pyproj import CRS

from geodata_pipeline.ingestion.field_mapping import apply_field_map
from geodata_pipeline.ingestion.remote_download import Downloader, DownloadSettings
from geodata_pipeline.ingestion.remote_gdal import raster_window, remote_vector_subset
from geodata_pipeline.ingestion.vector_ingestion import read_vector
from geodata_pipeline.processing.coordinate_transformation import area_km2, length_km, to_crs
from geodata_pipeline.processing.data_cleaning import (
    clean_text,
    drop_exact_duplicates,
    repair_geometries,
    standardise_ids,
    to_multi,
)
from geodata_pipeline.utils.config_loader import config_hash, region_dir
from geodata_pipeline.utils.file_utils import read_json, relpath, sha256_file, write_json
from geodata_pipeline.utils.metadata import LineageManifest
from geodata_pipeline.validation.dataset_validator import validate_dataset
from geodata_pipeline.validation.quality_checks import QualityReport

log = logging.getLogger("geodata.pipeline")

TABLE_COLUMNS: dict[str, list[str]] = {
    "geological_units": ["source_feature_id", "unit_name", "rock_type", "dominant_rock", "lithology", "age",
                         "map_symbol", "area_km2", "attributes", "geom"],
    "geological_structures": ["source_feature_id", "name", "structure_type", "description", "mapping_scale",
                              "length_km", "attributes", "geom"],
    "mineral_occurrences": ["source_site_id", "name", "main_commodity", "commodities", "site_type", "mine_status",
                            "deposit_size", "location_method", "location_accuracy", "attributes", "geom"],
    "geochemical_samples": ["sample_id", "site_id", "sample_type", "material_class", "group_type", "lithology",
                            "analysis_date", "top_depth_m", "base_depth_m", "attributes", "geom"],
    "geophysical_measurements": ["station_id", "measurement_type", "value", "unit", "elevation_m", "reliability",
                                 "outlier_flag", "geom"],
    "geographic_boundaries": ["name", "boundary_type", "age", "area_km2", "attributes", "geom"],
}
ID_FIELDS = ["source_feature_id", "source_site_id", "sample_id", "site_id", "station_id"]


@dataclass
class DatasetProduct:
    key: str
    table: str
    raw_path: Path
    download: dict[str, Any]
    frame: gpd.GeoDataFrame | None = None           # cleaned, table-ready (EPSG:4326)
    extra: dict[str, pd.DataFrame] = field(default_factory=dict)  # e.g. geochemical results
    report: QualityReport | None = None
    staged_path: Path | None = None
    cleaning: dict[str, Any] = field(default_factory=dict)
    raster_path: Path | None = None
    raster_info: dict[str, Any] = field(default_factory=dict)

    @property
    def records(self) -> int:
        return len(self.frame) if self.frame is not None else 0


@dataclass
class PipelineContext:
    cfg: dict[str, Any]
    run_id: str
    lineage: LineageManifest
    force_download: bool = False
    offline: bool = False
    products: dict[str, DatasetProduct] = field(default_factory=dict)
    integrated: gpd.GeoDataFrame | None = None
    integration_coverage: dict[str, Any] = field(default_factory=dict)
    state: dict[str, Any] = field(default_factory=dict)
    engine: Any = None

    @property
    def region(self) -> str:
        return self.cfg["region"]["id"]

    @property
    def raw_dir(self) -> Path:
        return region_dir(self.cfg, "raw")

    @property
    def staging_dir(self) -> Path:
        return region_dir(self.cfg, "staging")

    @property
    def processed_dir(self) -> Path:
        return region_dir(self.cfg, "processed")

    @property
    def root(self) -> Path:
        return Path(self.cfg["_root"])

    def downloader(self) -> Downloader:
        return Downloader(DownloadSettings.from_config(self.cfg))


def new_context(cfg: dict[str, Any], run_id: str, force_download: bool = False,
                offline: bool = False) -> PipelineContext:
    lineage = LineageManifest(region_dir(cfg, "processed") / "lineage_manifest.json", Path(cfg["_root"]), run_id)
    lineage.start_run(config_hash(cfg), cfg["region"]["id"])
    return PipelineContext(cfg, run_id, lineage, force_download, offline)


# --------------------------------------------------------------------------- #
# Acquisition
# --------------------------------------------------------------------------- #
def raw_path_for(ctx: PipelineContext, key: str, ds: dict[str, Any]) -> Path:
    ext = {"arcgis_feature": ".geojson", "wfs": ".geojson", "thredds_ncss": ".nc", "remote_vector": ".geojson",
           "raster_window": ".tif"}.get(ds["kind"], "")
    return ctx.raw_dir / key / f"{key}{ext}"


def region_epsg(cfg: dict[str, Any]) -> int:
    """EPSG code of the region's source CRS (the CRS the bbox is given in)."""
    epsg = CRS.from_user_input(cfg["region"].get("source_crs", "EPSG:4326")).to_epsg()
    if epsg is None:
        raise ValueError("region.source_crs must be an EPSG code")
    return int(epsg)


def acquire(ctx: PipelineContext, key: str) -> tuple[Path, dict[str, Any]]:
    """Download (or reuse the cached copy of) dataset ``key``. Raw files are never modified afterwards."""
    ds = ctx.cfg["datasets"][key]
    dest = raw_path_for(ctx, key, ds)
    bbox = ctx.cfg["region"]["bbox"]
    if ctx.offline:
        meta = read_json(dest.with_name(dest.name + ".meta.json"), None)
        if not dest.exists() or meta is None:
            raise FileNotFoundError(f"Offline mode: raw file for '{key}' not found at {dest}")
        meta = {**meta, "cached": True}
    else:
        dl = ctx.downloader()
        kind = ds["kind"]
        epsg = region_epsg(ctx.cfg)
        if kind == "arcgis_feature":
            meta = dl.arcgis_features(ds["url"], bbox, dest, in_sr=epsg, out_sr=epsg,
                                      max_allowable_offset=ds.get("simplify_deg"), force=ctx.force_download,
                                      where=ds.get("where", "1=1"))
        elif kind == "wfs":
            meta = dl.wfs_features(ds["url"], ds["type_name"], bbox, dest, srs=epsg, force=ctx.force_download)
        elif kind == "remote_vector":
            meta = remote_vector_subset(dl, ds["url"], bbox, dest, member=ds.get("member"), where=ds.get("where"),
                                        access=ds.get("access", "range"), force=ctx.force_download,
                                        bbox_crs=f"EPSG:{epsg}")
        elif kind == "raster_window":
            urls = ds["urls"] if "urls" in ds else [ds["url"]]
            meta = raster_window(dl, urls, bbox, dest, force=ctx.force_download)
        elif kind == "thredds_ncss":
            meta = dl.thredds_subset(ds["url"], ds.get("variable", "Band1"), bbox, dest, ds.get("stride", 1),
                                     force=ctx.force_download)
        elif kind == "local_file":
            dest = Path(ds["path"]) if Path(ds["path"]).is_absolute() else ctx.root / ds["path"]
            if not dest.exists():
                raise FileNotFoundError(f"Local dataset '{key}' not found: {dest}")
            meta = {"local": True, "sha256": sha256_file(dest), "cached": True}
        else:
            raise ValueError(f"Unknown dataset kind '{kind}' for {key}")
    ctx.lineage.record_source(key, ds, dest, {k: meta.get(k) for k in ("downloaded_utc", "feature_count", "etag",
                                                                        "last_modified", "cached", "final_url")
                                             if meta.get(k) is not None})
    return dest, meta


# --------------------------------------------------------------------------- #
# Vector standardisation
# --------------------------------------------------------------------------- #
def read_raw(ctx: PipelineContext, key: str, raw: Path) -> gpd.GeoDataFrame:
    """Read a raw vector file; apply a CRS declared in the config when the file's own CRS
    metadata is known to be wrong or missing (recorded in the lineage)."""
    ds = ctx.cfg["datasets"][key]
    g = read_vector(raw, assume_crs=ctx.cfg["region"].get("source_crs"))
    declared = ds.get("declared_crs")
    if declared and (g.crs is None or g.crs.to_string() != declared):
        ctx.lineage.add_step(key, "declare_crs", f"file CRS {g.crs.to_string() if g.crs else None} replaced by "
                             f"declared {declared} (coordinates unchanged); see dataset config for the evidence")
        g = g.set_crs(declared, allow_override=True)
    return g


def read_and_map(ctx: PipelineContext, key: str, raw: Path) -> gpd.GeoDataFrame:
    ds = ctx.cfg["datasets"][key]
    g = read_raw(ctx, key, raw)
    mapped, missing = apply_field_map(g, ds.get("field_map"))
    ctx.lineage.add_step(key, "map_fields", "renamed source fields to the standard schema; unmapped source fields "
                         "kept verbatim in 'attributes'", missing_source_fields=missing, records=len(mapped))
    if ds.get("derive"):
        mapped = derive_fields(mapped, ds["derive"])
        ctx.lineage.add_step(key, "derive_fields", "standard fields derived from mapped fields as configured "
                             "(lookup tables, first token, constants)", rules=ds["derive"])
    return mapped


def derive_fields(gdf: gpd.GeoDataFrame, rules: dict[str, dict[str, Any]]) -> gpd.GeoDataFrame:
    """Fill standard fields from other columns. Supported rules (one per field):

    * ``{lookup: <column>, values: {code: label}}`` - documented code list (unknown codes kept as the code)
    * ``{first_token_of: <column>, title_case: true}`` - e.g. MRDS commodity list "CU CO" -> "Cu"
    * ``{template: "{scale} mining area"}`` - built from other columns
    * ``{constant: <value>}``
    * ``{sequence: "cell-{:04d}"}`` - identifier for sources that have none (source order)
    """
    out = gdf.copy()
    for col, rule in rules.items():
        if "lookup" in rule:
            src = out[rule["lookup"]].astype("string")
            out[col] = src.map(lambda v, m=rule["values"]: m.get(v, v) if v is not pd.NA else None)
        elif "first_token_of" in rule:
            tok = out[rule["first_token_of"]].astype("string").str.strip().str.split(r"[\s,;]+", regex=True).str[0]
            out[col] = tok.str.title() if rule.get("title_case") else tok
        elif "template" in rule:
            out[col] = out.apply(lambda r, t=rule["template"]: t.format(**{k: ("" if pd.isna(v) else v)
                                                                             for k, v in r.items()}), axis=1)
        elif "constant" in rule:
            out[col] = rule["constant"]
        elif "sequence" in rule:  # identifier for sources without one, in source order (stable for a given file)
            out[col] = [rule["sequence"].format(i) for i in range(1, len(out) + 1)]
        else:
            raise ValueError(f"Unknown derive rule for {col}: {rule}")
    return out


def validate(ctx: PipelineContext, key: str, gdf: gpd.GeoDataFrame,
             measurement_columns: list[str] | None = None, log_scale: bool = True) -> QualityReport:
    report = validate_dataset(key, gdf, ctx.cfg["datasets"][key], ctx.cfg, measurement_columns, log_scale)
    ctx.lineage.add_step(key, "validate", "schema, coordinate, CRS, geometry, duplicate and outlier checks "
                         "(no records modified)", **report.summary())
    return report


TABLE_GEOMETRY = {
    "geological_units": ["Polygon", "MultiPolygon"], "geographic_boundaries": ["Polygon", "MultiPolygon"],
    "geological_structures": ["LineString", "MultiLineString"], "mineral_occurrences": ["Point"],
    "geochemical_samples": ["Point"], "geophysical_measurements": ["Point"],
}


def clean_records(ctx: PipelineContext, key: str, gdf: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """Trim text, normalise identifiers, drop empty geometries, repair invalid geometries
    (make_valid) and remove byte-identical duplicates. Measurements are not altered."""
    table = ctx.cfg["datasets"][key]["target_table"]
    stats: dict[str, Any] = {"input_records": len(gdf)}
    out = clean_text(gdf)
    out = standardise_ids(out, [c for c in ID_FIELDS if c in out.columns])
    out = out[out.geometry.notna() & ~out.geometry.is_empty].copy()
    stats["dropped_empty_geometry"] = stats["input_records"] - len(out)
    out, stats["repaired_geometries"] = repair_geometries(out)
    # Degenerate source features (zero-area polygons, zero-length lines) collapse to a lower
    # dimension when repaired; they cannot be represented in the target column and are removed.
    allowed = TABLE_GEOMETRY.get(table)
    if allowed:
        ok = out.geom_type.isin(allowed)
        stats["dropped_degenerate_geometry"] = int((~ok).sum())
        if stats["dropped_degenerate_geometry"]:
            ctx.lineage.add_step(key, "drop_degenerate", "removed features whose geometry collapsed to a lower "
                                 "dimension when repaired (zero-area polygons / zero-length lines)",
                                 removed=stats["dropped_degenerate_geometry"],
                                 ids=[str(v) for v in out.loc[~ok].iloc[:, 0].head(50)])
        out = out[ok].copy()
    out, stats["dropped_exact_duplicates"] = drop_exact_duplicates(out)
    if table in ("geological_units", "geographic_boundaries", "geological_structures"):
        out = to_multi(out)
    stats["output_records"] = len(out)
    ctx.lineage.add_step(key, "clean", "trimmed text, normalised identifiers, removed empty geometries, repaired "
                         "invalid geometries (make_valid), removed degenerate geometries and byte-identical "
                         "duplicates", **stats)
    return out, stats


def transform_records(ctx: PipelineContext, key: str, gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Reproject to the storage CRS and compute metric area/length in the projected CRS."""
    table = ctx.cfg["datasets"][key]["target_table"]
    prj = ctx.cfg["region"]["projected_crs"]
    storage = ctx.cfg.get("storage_crs", "EPSG:4326")
    src_crs = gdf.crs.to_string() if gdf.crs else None
    out = to_crs(gdf, storage)
    if table in ("geological_units", "geographic_boundaries"):
        out["area_km2"] = area_km2(out, prj).round(4)
    if table == "geological_structures":
        out["length_km"] = length_km(out, prj).round(4)
    # Mapped standard fields that have no dedicated column go into attributes.
    cols = TABLE_COLUMNS.get(table, [])
    extra = [c for c in out.columns if c not in cols and c not in ("geometry", "attributes", "_coord_parse_error")]
    if extra and "attributes" in out.columns:
        out["attributes"] = [{**(a or {}), **{c: r[c] for c in extra}} for a, (_, r)
                             in zip(out["attributes"], out[extra].iterrows(), strict=True)]
    ctx.lineage.add_step(key, "transform", f"reprojected {src_crs} -> {storage}; metric area/length computed in "
                         f"{prj}", records=len(out))
    return out


def standardise(ctx: PipelineContext, key: str, gdf: gpd.GeoDataFrame) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    """clean_records + transform_records (convenience for single-dataset use)."""
    out, stats = clean_records(ctx, key, gdf)
    return transform_records(ctx, key, out), stats


def stage(ctx: PipelineContext, product: DatasetProduct) -> Path:
    """Write the cleaned frame (and extra tables) to GeoParquet in data/staging/<region>/."""
    path = ctx.staging_dir / f"{product.key}.parquet"
    assert product.frame is not None
    frame = product.frame.copy()
    if "attributes" in frame.columns:  # nested dicts -> JSON text for Parquet
        import json

        frame["attributes"] = frame["attributes"].map(lambda d: json.dumps(d or {}, default=str))
    frame.to_parquet(path, index=False)
    ctx.lineage.record_output(product.key, "staged", path, records=len(frame))
    for name, df in product.extra.items():
        p = ctx.staging_dir / f"{product.key}__{name}.parquet"
        df.to_parquet(p, index=False)
        ctx.lineage.record_output(product.key, f"staged_{name}", p, records=len(df))
    product.staged_path = path
    write_json(ctx.staging_dir / f"{product.key}.product.json", {
        "key": product.key, "table": product.table, "raw_path": relpath(product.raw_path, ctx.root),
        "raw_sha256": sha256_file(product.raw_path), "dataset_config_sha256": dataset_config_hash(ctx, product.key),
        "download": product.download, "cleaning": product.cleaning, "extra": list(product.extra),
        "raster_path": relpath(product.raster_path, ctx.root) if product.raster_path else None,
        "raster_info": product.raster_info, "report": product.report.to_dict() if product.report else None})
    return path


def code_fingerprint() -> str:
    """SHA-256 over the source of the modules that transform data, so a code change
    invalidates staged products in incremental runs."""
    import hashlib

    pkg = Path(__file__).resolve().parents[1]
    h = hashlib.sha256()
    for sub in ("ingestion", "validation", "processing", "pipelines"):
        for f in sorted((pkg / sub).glob("*.py")):
            if f.name not in ("master_pipeline.py", "orchestrator.py"):
                h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()


def dataset_config_hash(ctx: PipelineContext, key: str) -> str:
    import hashlib
    import json

    relevant = {"dataset": ctx.cfg["datasets"][key], "region": ctx.cfg["region"],
                "validation": ctx.cfg.get("validation"), "storage_crs": ctx.cfg.get("storage_crs"),
                "code": code_fingerprint()}
    return hashlib.sha256(json.dumps(relevant, sort_keys=True, default=str).encode()).hexdigest()


def staged_is_current(ctx: PipelineContext, key: str, raw_path: Path) -> bool:
    """True when the staged product was built from the same raw file and dataset configuration."""
    meta = read_json(ctx.staging_dir / f"{key}.product.json")
    return bool(meta) and meta.get("raw_sha256") == sha256_file(raw_path) \
        and meta.get("dataset_config_sha256") == dataset_config_hash(ctx, key)


def load_staged(ctx: PipelineContext, key: str) -> DatasetProduct | None:
    """Rebuild a product from staging (used to resume an interrupted run)."""
    import json

    meta = read_json(ctx.staging_dir / f"{key}.product.json")
    if not meta:
        return None
    p = DatasetProduct(key, meta["table"], ctx.root / meta["raw_path"], meta["download"], cleaning=meta["cleaning"],
                       raster_info=meta.get("raster_info") or {})
    if meta.get("raster_path"):
        p.raster_path = ctx.root / meta["raster_path"]
    staged = ctx.staging_dir / f"{key}.parquet"
    if staged.exists():
        f = gpd.read_parquet(staged)
        if "attributes" in f.columns:
            f["attributes"] = f["attributes"].map(lambda s: json.loads(s) if isinstance(s, str) else (s or {}))
        p.frame, p.staged_path = f, staged
    for name in meta.get("extra", []):
        p.extra[name] = pd.read_parquet(ctx.staging_dir / f"{key}__{name}.parquet")
    if meta.get("report"):
        r = meta["report"]
        p.report = QualityReport(dataset=key, total_records=r["total_records"])
        p.report.extra = {"restored_summary": {k: r[k] for k in r if not isinstance(r[k], (list, dict))}}
        p.report.missing_values = r.get("missing_values", {})
        p.report.duplicate_records = r.get("duplicate_records", 0)
        p.report.geometry_errors = r.get("geometry_errors", 0)
        p.report.flagged_outliers = r.get("flagged_outliers", 0)
        p.report.crs_problems = r.get("crs_problem_details", [])
        from geodata_pipeline.validation.quality_checks import Issue

        p.report.issues = [Issue(**i) for i in r.get("issues", [])]
        p.report.invalid_index = set(range(r.get("invalid_records", 0)))
    return p


# --------------------------------------------------------------------------- #
# Phase handlers
# --------------------------------------------------------------------------- #
@dataclass
class Handler:
    """Per-dataset phase functions. ``work`` is a dict shared between phases of one dataset.

    read(ctx, key, raw_path, work)      -> fills work["mapped"] (+ domain extras)
    validate(ctx, key, work)            -> QualityReport (records are not modified)
    clean(ctx, key, work)               -> fills work["clean"], work["stats"]
    finish(ctx, key, work)              -> transform to storage CRS, build table frames, stage -> DatasetProduct
    """

    read: Any
    validate: Any
    clean: Any
    finish: Any


def run_dataset(ctx: PipelineContext, key: str, handler: Handler) -> DatasetProduct:
    raw, meta = acquire(ctx, key)
    work: dict[str, Any] = {"raw_path": raw, "download": meta}
    handler.read(ctx, key, raw, work)
    work["report"] = handler.validate(ctx, key, work)
    handler.clean(ctx, key, work)
    product = handler.finish(ctx, key, work)
    ctx.products[key] = product
    return product
