"""Master pipeline: the 12 steps from configuration to execution metrics.

01 load_configuration      07 integrate_datasets
02 identify_datasets       08 load_database
03 acquire_datasets        09 validate_database
04 validate_raw_inputs     10 quality_reports
05 clean_standardise       11 visualisations
06 transform_coordinates   12 record_metrics

Incremental behaviour: unchanged raw files are not downloaded again; datasets
whose raw file and configuration are unchanged are reused from staging; and
database tables are reloaded only when their content changed.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import shapely
import yaml
from sqlalchemy import text

from geodata_pipeline.database import bulk_loader
from geodata_pipeline.database.connection import check_connection, get_engine
from geodata_pipeline.database.migrations import migrate
from geodata_pipeline.monitoring.quality_reporting import export_reports
from geodata_pipeline.pipelines import geochemical_pipeline, geological_pipeline, geophysical_pipeline
from geodata_pipeline.pipelines.base import (
    DatasetProduct,
    Handler,
    PipelineContext,
    acquire,
    load_staged,
    new_context,
    staged_is_current,
)
from geodata_pipeline.pipelines.orchestrator import Orchestrator, RunResult, Step, StepSkipped
from geodata_pipeline.processing.coordinate_transformation import round_trip_error_m
from geodata_pipeline.processing.feature_extraction import analyte_wide, integrate_samples, sampling_bias_summary
from geodata_pipeline.utils.config_loader import config_hash, region_dir
from geodata_pipeline.utils.file_utils import detect_format, relpath, sha256_file, write_json
from geodata_pipeline.utils.metadata import software_versions, utc_now
from geodata_pipeline.validation.quality_checks import Issue, QualityReport

log = logging.getLogger("geodata.master")

PIPELINES = {"geological": geological_pipeline, "geochemical": geochemical_pipeline,
             "geophysical": geophysical_pipeline}


def handler_for(table: str) -> Handler:
    if table == "geochemical_samples":
        return geochemical_pipeline.HANDLER
    if table in ("geophysical_measurements", "raster_layers"):
        return geophysical_pipeline.handler_for(table)
    return geological_pipeline.HANDLER


class MasterContext(PipelineContext):
    """PipelineContext plus run options."""

    use_db: bool = True
    force_load: bool = False
    only_datasets: list[str] | None = None
    work: dict[str, dict[str, Any]]
    db_report: QualityReport | None = None


def make_context(cfg: dict[str, Any], run_id: str = "pending", use_db: bool = True, force_download: bool = False,
                 force_load: bool = False, offline: bool = False,
                 only_datasets: list[str] | None = None) -> MasterContext:
    base = new_context(cfg, run_id, force_download, offline)
    ctx = MasterContext(**{k: getattr(base, k) for k in base.__dataclass_fields__})
    ctx.use_db, ctx.force_load, ctx.only_datasets, ctx.work = use_db, force_load, only_datasets, {}
    return ctx


# --------------------------------------------------------------------------- #
# Steps
# --------------------------------------------------------------------------- #
def step_load_configuration(ctx: MasterContext) -> int:
    snapshot = ctx.processed_dir / "config_used.yaml"
    clean = {k: v for k, v in ctx.cfg.items() if not k.startswith("_")}
    snapshot.write_text(yaml.safe_dump(clean, sort_keys=False), encoding="utf-8")
    ctx.state["config_sha256"] = config_hash(ctx.cfg)
    ctx.lineage.data["config_snapshot"] = relpath(snapshot, ctx.root)
    return len(ctx.cfg["datasets"])


def step_identify_datasets(ctx: MasterContext) -> int:
    from geodata_pipeline.pipelines.base import raw_path_for

    plan = []
    for key, ds in ctx.cfg["datasets"].items():
        if ctx.only_datasets and key not in ctx.only_datasets:
            continue
        raw = raw_path_for(ctx, key, ds)
        plan.append({"key": key, "kind": ds["kind"], "target_table": ds["target_table"],
                     "data_type": ds["data_type"], "cached": raw.exists(), "raw_path": relpath(raw, ctx.root)})
    if not plan:
        raise ValueError("No datasets selected")
    ctx.state["plan"] = plan
    write_json(ctx.processed_dir / "dataset_plan.json", plan)
    log.info("Datasets: %s", ", ".join(f"{p['key']}{' (cached)' if p['cached'] else ''}" for p in plan))
    return len(plan)


def step_acquire(ctx: MasterContext) -> int:
    downloaded = 0
    for p in ctx.state["plan"]:
        raw, meta = acquire(ctx, p["key"])
        ctx.work[p["key"]] = {"raw_path": raw, "download": meta}
        downloaded += 0 if meta.get("cached") else 1
    ctx.state["downloaded"] = downloaded
    log.info("Acquired %d datasets (%d downloaded, %d from cache)", len(ctx.work), downloaded,
             len(ctx.work) - downloaded)
    return len(ctx.work)


def _reuse(ctx: MasterContext, key: str) -> bool:
    """Incremental: reuse the staged product when raw file and dataset config are unchanged."""
    w = ctx.work[key]
    if "reused" in w:
        return bool(w["reused"])
    ok = ctx.cfg["pipeline"].get("incremental", True) and staged_is_current(ctx, key, w["raw_path"])
    product = load_staged(ctx, key) if ok else None
    w["reused"] = product is not None
    if product is not None:
        ctx.products[key] = product
        ctx.lineage.restore_previous_steps(key)
        ctx.lineage.add_step(key, "reuse_staged", "raw file, configuration and processing code unchanged; "
                             "staged product from the earlier run reused (steps above)")
    return bool(w["reused"])


def step_validate_raw(ctx: MasterContext) -> int:
    n = 0
    for key, w in ctx.work.items():
        if _reuse(ctx, key):
            continue
        h = handler_for(ctx.cfg["datasets"][key]["target_table"])
        h.read(ctx, key, w["raw_path"], w)
        w["report"] = h.validate(ctx, key, w)
        n += w["report"].total_records
    return n


def step_clean(ctx: MasterContext) -> int:
    n = 0
    for key, w in ctx.work.items():
        if w.get("reused"):
            continue
        handler_for(ctx.cfg["datasets"][key]["target_table"]).clean(ctx, key, w)
        n += int(w["stats"].get("output_records", 0))
    return n


def step_transform(ctx: MasterContext) -> int:
    n = 0
    for key, w in ctx.work.items():
        if not w.get("reused"):
            ctx.products[key] = handler_for(ctx.cfg["datasets"][key]["target_table"]).finish(ctx, key, w)
        n += ctx.products[key].records
    # Transformation accuracy check: source -> projected -> source -> projected round trip.
    pts = [p.frame for p in ctx.products.values() if p.frame is not None and len(p.frame)
           and p.frame.geom_type.iloc[0] == "Point"]
    if pts:
        sample = pd.concat([f.geometry.head(500) for f in pts])
        err = round_trip_error_m(sample.x.to_numpy(), sample.y.to_numpy(), "EPSG:4326",
                                 ctx.cfg["region"]["projected_crs"])
        ctx.state["round_trip_error_m"] = err
        log.info("CRS round-trip check on %d points: max error %.2e m", len(sample), err)
    return n


def _layers(ctx: MasterContext) -> dict[str, gpd.GeoDataFrame]:
    layers: dict[str, gpd.GeoDataFrame] = {}
    for key, p in ctx.products.items():
        if p.frame is not None and p.table != "geophysical_measurements":
            layers[key] = p.frame
        if "stations" in p.extra:
            st = p.extra["stations"]
            layers[key] = gpd.GeoDataFrame(st, geometry=gpd.points_from_xy(st["lon"], st["lat"]), crs="EPSG:4326")
    return layers


def _geochem(ctx: MasterContext) -> tuple[str | None, gpd.GeoDataFrame | None]:
    base_key = ctx.cfg.get("integration", {}).get("base")
    p = ctx.products.get(base_key) if base_key else None
    if p is None or p.frame is None:
        return None, None
    if "results" not in p.extra:  # base layer without analyses (e.g. mineral occurrences)
        return base_key, gpd.GeoDataFrame(p.frame.copy(), geometry="geometry", crs=p.frame.crs)
    wide = analyte_wide(p.extra.get("results", pd.DataFrame()))
    g = p.frame.merge(wide, left_on="sample_id", right_index=True, how="left")
    g.columns = [c.lower() if c not in ("geometry",) else c for c in g.columns]
    return base_key, gpd.GeoDataFrame(g, geometry="geometry", crs=p.frame.crs)


def step_integrate(ctx: MasterContext) -> int:
    base_key, samples = _geochem(ctx)
    if samples is None or base_key is None:
        raise StepSkipped("no base dataset for integration in this run")
    layers = _layers(ctx)
    rasters = {k: p.raster_path for k, p in ctx.products.items() if p.raster_path}
    analytes = [c for c in samples.columns if c.endswith(("_ppm", "_ppb", "_wtpct", "_wt%", "_wt"))]
    id_col = ctx.cfg["integration"].get("base_id_column", "sample_id")
    keep = [c for c in dict.fromkeys([id_col, "site_id", "material_class", "group_type", "name", "main_commodity",
                                      "commodities", "mine_status", "site_type", *analytes]) if c in samples.columns]
    integrated, coverage = integrate_samples(samples, {k: v for k, v in layers.items() if k != base_key}, rasters,
                                             ctx.cfg, keep)
    coverage["base"] = {"dataset": base_key, "table": ctx.products[base_key].table, "id_column": id_col}
    coverage["sampling_bias"] = sampling_bias_summary(samples, ctx.cfg["region"]["projected_crs"])
    coverage["analyte_columns"] = analytes
    ctx.integrated, ctx.integration_coverage = integrated, coverage
    out = ctx.processed_dir
    integrated.to_parquet(out / "integrated_samples.parquet", index=False)
    flat = pd.DataFrame(integrated.drop(columns="geometry")).assign(lon=integrated.geometry.x.round(6),
                                                                     lat=integrated.geometry.y.round(6))
    flat.to_csv(out / "integrated_samples.csv", index=False, float_format="%.6g")
    write_json(out / "integration_coverage.json", coverage)
    ctx.lineage.add_step(base_key, "integrate", "spatial context joined to each sample (point-in-polygon geology, "
                         "nearest fault/occurrence/gravity station with distances, raster values at the sample)",
                         joins=coverage["joins"])
    ctx.lineage.record_output(base_key, "integrated_samples_csv", out / "integrated_samples.csv",
                              records=len(integrated))
    return len(integrated)


# ------------------------------------------------------------------ database
def _extent_wkb(p: DatasetProduct) -> str | None:
    if p.frame is not None and len(p.frame):
        geom = shapely.box(*p.frame.to_crs(4326).total_bounds)
    elif p.raster_path:
        from geodata_pipeline.processing.raster_processing import raster_footprint

        geom = raster_footprint(p.raster_path).to_crs(4326).geometry.iloc[0]
    else:
        return None
    if geom.area == 0:
        geom = geom.buffer(1e-6).envelope
    return shapely.to_wkb(shapely.set_srid(geom, 4326), hex=True, include_srid=True)


def _load_product(ctx: MasterContext, engine: Any, key: str, p: DatasetProduct) -> dict[str, Any]:
    from geodata_pipeline.pipelines.base import TABLE_COLUMNS

    ds = ctx.cfg["datasets"][key]
    raw_sha = sha256_file(p.raw_path)
    state = bulk_loader.dataset_state(engine, ctx.region, key)
    expected = p.records if p.table != "raster_layers" else 1
    if state and not ctx.force_load and state["raw_sha256"] == raw_sha and state["record_count"] == expected:
        with engine.connect() as c:
            if bulk_loader.table_count(c, p.table, state["dataset_id"]) == expected:
                return {"key": key, "status": "unchanged", "rows": expected, "dataset_id": state["dataset_id"]}
    url = ds.get("url") or ds["urls"][0]
    info = {"file_format": detect_format(p.raw_path),
            "source_crs": ds.get("declared_crs") or p.download.get("source_crs") or ctx.cfg["region"].get("source_crs"),
            "record_count": expected, "raw_path": relpath(p.raw_path, ctx.root),
            "raw_sha256": raw_sha, "downloaded_at": p.download.get("downloaded_utc"),
            "version_info": {k: p.download.get(k) for k in ("etag", "last_modified", "feature_count",
                                                             "source_feature_count", "archive_sha256")
                             if p.download.get(k)} | {"cleaning": p.cleaning}
            | ({"source_urls": ds["urls"]} if ds.get("urls") else {}),
            "extent_wkb": _extent_wkb(p)}
    with engine.begin() as c:
        sid = bulk_loader.upsert_source(c, ds.get("provider", "unknown"), url, ds.get("licence", "unknown"),
                                        ctx.cfg.get("attribution"))
        did = bulk_loader.upsert_dataset(c, sid, ctx.region, key, ds, info)
        rows = 0
        if p.table == "raster_layers":
            assert p.raster_path is not None
            ri = p.raster_info
            c.execute(text("DELETE FROM geodata.raster_layers WHERE dataset_id = :d"), {"d": did})
            c.execute(text(
                "INSERT INTO geodata.raster_layers (dataset_id, layer_key, unit, file_path, file_sha256, crs, width, "
                "height, resolution_x, resolution_y, nodata_fraction, stats, extent) VALUES (:d, :k, :u, :fp, :sha, "
                ":crs, :w, :h, :rx, :ry, :nf, CAST(:st AS jsonb), ST_GeomFromEWKB(decode(:ex, 'hex')))"),
                {"d": did, "k": key, "u": ri.get("unit"), "fp": relpath(p.raster_path, ctx.root),
                 "sha": sha256_file(p.raster_path), "crs": ri["crs"], "w": ri["width"], "h": ri["height"],
                 "rx": ri["resolution"][0], "ry": ri["resolution"][1], "nf": ri["nodata_fraction"],
                 "st": json.dumps({k: ri.get(k) for k in ("min", "max", "mean", "valid_cells")}),
                 "ex": info["extent_wkb"]})
            rows = 1
        else:
            cols = [c_ for c_ in TABLE_COLUMNS[p.table]]
            assert p.frame is not None
            rows = bulk_loader.replace_dataset_rows(c, p.table, did, p.frame, cols)
            if "results" in p.extra:
                rows += bulk_loader.load_geochem_results(c, did, p.extra["results"])
    return {"key": key, "status": "loaded", "rows": rows, "dataset_id": did}


INTEGRATED_MAP = {"geology_unit_name": "geology_unit_name", "geology_rock_type": "geology_rock_type",
                  "geology_n_matches": "geology_n_matches", "faults_distance_m": "fault_distance_m",
                  "mineral_occurrences_source_site_id": "nearest_occurrence_site_id",
                  "mineral_occurrences_main_commodity": "nearest_occurrence_commodity",
                  "mineral_occurrences_distance_m": "occurrence_distance_m",
                  "gravity_stations_station_id": "gravity_station_id",
                  "gravity_stations_bouguer": "gravity_bouguer_um_s2",
                  "gravity_stations_distance_m": "gravity_distance_m", "magnetics_nT": "magnetics_nt",
                  "dem_m": "elevation_m"}


def _load_integrated(ctx: MasterContext, engine: Any, dataset_id: int) -> int:
    if ctx.integrated is None:
        return 0
    base = ctx.cfg.get("integration", {}).get("base")
    if base not in ctx.products or ctx.products[base].table != "geochemical_samples":
        # geodata.integrated_samples is keyed on geochemical samples; other base layers are kept as files
        log.info("Integrated table for base '%s' kept in files only (database table is for geochemical samples)",
                 base)
        return 0
    df = pd.DataFrame(ctx.integrated.drop(columns="geometry"))
    with engine.begin() as c:
        keys = pd.DataFrame(c.execute(text("SELECT sample_id, sample_pk FROM geodata.geochemical_samples "
                                           "WHERE dataset_id = :d"), {"d": dataset_id}).all(),
                            columns=["sample_id", "sample_pk"])
        m = df.merge(keys, on="sample_id", how="inner")
        out = pd.DataFrame({"sample_pk": m["sample_pk"], "region_id": ctx.region, "run_id": ctx.run_id})
        for src, dst in INTEGRATED_MAP.items():
            out[dst] = m[src] if src in m.columns else None
        c.execute(text("DELETE FROM geodata.integrated_samples WHERE region_id = :r"), {"r": ctx.region})
        cols = list(out.columns)
        return bulk_loader.copy_rows(c, "integrated_samples", cols, bulk_loader.frame_rows(out, cols))


def step_load_database(ctx: MasterContext) -> int:
    if not ctx.use_db:
        raise StepSkipped("database disabled (--no-db)")
    status = check_connection(get_engine())
    if not status["ok"]:
        raise RuntimeError(f"Database not reachable at {status['url']}: {status['error']}")
    if not status.get("postgis"):
        log.info("PostGIS extension not yet enabled; migration 001 will create it")
    engine = ctx.engine = ctx.engine or get_engine(statement_timeout_ms=600000)
    applied = migrate(engine)
    results = [_load_product(ctx, engine, k, p) for k, p in ctx.products.items()]
    base = ctx.cfg.get("integration", {}).get("base")
    geo = next((r for r in results if r["key"] == base), None)
    n_int = _load_integrated(ctx, engine, geo["dataset_id"]) if geo else 0
    # refresh planner statistics for tables whose rows changed, so spatial indexes are chosen correctly
    changed = sorted({ctx.products[r["key"]].table for r in results if r["status"] != "unchanged"}
                     | ({"geochemical_results"} if any(r["status"] != "unchanged" and ctx.products[r["key"]].extra
                                                       for r in results) else set())
                     | ({"integrated_samples", "datasets"} if n_int else set()))
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        for table in changed:
            c.execute(text(f"ANALYZE geodata.{table}"))
    ctx.state["db_load"] = {"migrations_applied": applied, "datasets": results, "integrated_rows": n_int,
                            "analyzed_tables": changed}
    for r in results:
        log.info("DB %-24s %-9s rows=%s", r["key"], r["status"], r["rows"])
    return sum(r["rows"] for r in results) + n_int


def step_validate_database(ctx: MasterContext) -> int:
    if not ctx.use_db or ctx.engine is None:
        raise StepSkipped("database disabled (--no-db)")
    engine = ctx.engine
    rep = QualityReport(dataset="database", total_records=0)
    checks: dict[str, Any] = {}
    w, s, e, n = ctx.cfg["region"]["bbox"]
    with engine.connect() as c:
        for key, p in ctx.products.items():
            did = bulk_loader.dataset_state(engine, ctx.region, key)
            if not did:
                rep.add(Issue("missing_dataset", "error", 1, f"{key} not in geodata.datasets"))
                continue
            got = bulk_loader.table_count(c, p.table, did["dataset_id"])
            exp = p.records if p.table != "raster_layers" else 1
            checks[f"{key}.rows"] = {"expected": exp, "in_database": got}
            rep.total_records += got
            rep.add(Issue("row_count", "error", abs(got - exp), f"{key}: {got} rows in {p.table}, expected {exp}"))
            if "results" in p.extra:
                gr = bulk_loader.table_count(c, "geochemical_results", did["dataset_id"])
                checks[f"{key}.results"] = {"expected": len(p.extra["results"]), "in_database": gr}
                rep.add(Issue("row_count", "error", abs(gr - len(p.extra["results"])),
                              f"{key}: geochemical_results count mismatch"))
        for table in ("geological_units", "geological_structures", "mineral_occurrences", "geochemical_samples",
                      "geophysical_measurements", "geographic_boundaries"):
            invalid = c.execute(text(f"SELECT count(*) FROM geodata.{table} WHERE NOT ST_IsValid(geom)")).scalar()
            srids = [r[0] for r in c.execute(text(f"SELECT DISTINCT ST_SRID(geom) FROM geodata.{table}")).all()]
            outside = c.execute(text(
                f"SELECT count(*) FROM geodata.{table} t JOIN geodata.datasets d USING (dataset_id) "
                f"WHERE d.region_id = :r AND NOT ST_Intersects(t.geom, ST_Expand(ST_MakeEnvelope(:w,:s,:e,:n,4326), "
                f"0.05))"), {"r": ctx.region, "w": w, "s": s, "e": e, "n": n}).scalar()
            checks[table] = {"invalid_geometries": invalid, "srids": srids, "outside_bbox": outside}
            rep.geometry_errors += int(invalid or 0)
            rep.add(Issue("invalid_geometry", "error", int(invalid or 0), f"{table}: invalid geometries in database"))
            if srids and srids != [4326]:
                rep.crs_problems.append(f"{table}: SRIDs {srids}")
            rep.add(Issue("outside_bbox", "warning", int(outside or 0),
                          f"{table}: features entirely outside the study bbox (features crossing it are expected)"))
        gist = {r[0] for r in c.execute(text("SELECT tablename FROM pg_indexes WHERE schemaname = 'geodata' "
                                             "AND indexdef ILIKE '%USING gist%'")).all()}
        checks["tables_with_gist_index"] = sorted(gist)
        orphans = c.execute(text("SELECT count(*) FROM geodata.datasets d WHERE d.target_table <> 'raster_layers' "
                                 "AND d.record_count > 0 AND NOT EXISTS (SELECT 1 FROM geodata.data_sources s "
                                 "WHERE s.source_id = d.source_id)")).scalar()
        rep.add(Issue("referential_integrity", "error", int(orphans or 0), "datasets without a data source"))
        checks["integrated_samples"] = c.execute(text("SELECT count(*) FROM geodata.integrated_samples "
                                                      "WHERE region_id = :r"), {"r": ctx.region}).scalar()
    rep.extra["checks"] = checks
    ctx.db_report = rep
    write_json(region_dir(ctx.cfg, "reports") / "database_validation.json", {"run_id": ctx.run_id,
                                                                              **rep.to_dict()})
    if rep.errors:
        raise RuntimeError("Database validation failed: " + "; ".join(rep.errors[:5]))
    return rep.total_records


def step_quality_reports(ctx: MasterContext) -> int:
    reports = [p.report for p in ctx.products.values() if p.report is not None]
    if ctx.db_report is not None:
        reports.append(ctx.db_report)
    out = region_dir(ctx.cfg, "reports") / "quality"
    paths = export_reports(reports, out, ctx.cfg["region"]["name"], ctx.run_id)
    from geodata_pipeline.visualization.quality_charts import quality_png, summary_frame

    quality_png(summary_frame([r.to_dict() for r in reports if r.dataset != "database"]), out / "quality_summary.png")
    ctx.state["quality_paths"] = {k: relpath(Path(v), ctx.root) for k, v in paths.items()}
    if ctx.use_db and ctx.engine is not None:
        with ctx.engine.begin() as c:
            for r in reports:
                st = bulk_loader.dataset_state(ctx.engine, ctx.region, r.dataset)
                bulk_loader.save_quality_report(c, None, st["dataset_id"] if st else None, r.dataset, r.summary(),
                                                r.to_dict())
        ctx.state["quality_reports_in_db"] = len(reports)
    return len(reports)


def step_visualisations(ctx: MasterContext) -> int:
    from geodata_pipeline.visualization import map_generator, quality_charts  # noqa: F401

    maps = region_dir(ctx.cfg, "maps")
    att = " ".join(str(ctx.cfg.get("attribution", "")).split())
    prj = ctx.cfg["region"]["projected_crs"]
    layers = _layers(ctx)
    _, samples = _geochem(ctx)
    if samples is not None:
        layers[ctx.cfg["integration"]["base"]] = samples
    ds_cfg = ctx.cfg["datasets"]
    by_table = {t: [k for k, p in ctx.products.items() if p.table == t] for t in
                ("geographic_boundaries", "geological_structures")}
    fills = [k for k in by_table["geographic_boundaries"] if ds_cfg[k].get("map_style") == "fill"]
    outlines = [k for k in by_table["geographic_boundaries"] if k not in fills]
    base_key = ctx.cfg["integration"]["base"]
    made = [map_generator.overview_map(layers, prj, att, maps / "overview_map.png",
                                       f"{ctx.cfg['region']['name']} - integrated datasets",
                                       bbox=ctx.cfg["region"]["bbox"], outlines=outlines, fills=fills,
                                       lines=by_table["geological_structures"], base_key=base_key,
                                       labels={k: ds_cfg[k].get("map_label", k.replace("_", " ")) for k in ds_cfg})]
    base_label = ds_cfg[base_key].get("map_label", ds_cfg[base_key]["title"]) if base_key in ds_cfg else "Samples"
    for key, p in ctx.products.items():
        if p.raster_path:
            unit = ctx.cfg["datasets"][key].get("unit", "")
            made.append(map_generator.raster_map(p.raster_path, ctx.cfg["datasets"][key]["title"], unit, att,
                                                 maps / f"raster_{key}.png", "terrain" if key == "dem" else "turbo",
                                                 samples, points_label=base_label))
    extents = {}
    for key, p in ctx.products.items():
        wkb = _extent_wkb(p)
        extents[key] = list(shapely.from_wkb(bytes.fromhex(wkb)).bounds) if wkb else []
    made.append(map_generator.coverage_map(extents, ctx.cfg["region"]["bbox"], maps / "dataset_coverage.png", att))
    lab = {k: ds_cfg[k].get("map_label", k.replace("_", " ")) for k in ds_cfg}
    fm = map_generator.folium_map(layers, ctx.cfg["region"]["bbox"], att,
                                  {k: p.raster_path for k, p in ctx.products.items() if p.raster_path},
                                  outlines={k: lab[k] for k in outlines}, fills={k: lab[k] for k in fills})
    fm.save(str(maps / "interactive_map.html"))
    made.append(maps / "interactive_map.html")
    ctx.state["maps"] = [relpath(Path(m), ctx.root) for m in made]
    return len(made)


def step_record_metrics(ctx: MasterContext) -> int:
    per_dataset: dict[str, dict[str, Any]] = {k: {
                       "table": p.table, "records": p.records, "extra": {n: len(d) for n, d in p.extra.items()},
                       "reused_from_staging": bool(ctx.work.get(k, {}).get("reused")),
                       "download_cached": bool(ctx.work.get(k, {}).get("download", {}).get("cached"))}
                   for k, p in ctx.products.items()}
    ctx.state["metrics"] = {"datasets": per_dataset,
                            "total_records": int(sum(v["records"] + sum(v["extra"].values())
                                                     for v in per_dataset.values())),
                            "downloaded": ctx.state.get("downloaded"),
                            "round_trip_error_m": ctx.state.get("round_trip_error_m"),
                            "db_load": ctx.state.get("db_load"), "integration": ctx.integration_coverage,
                            "quality_reports": ctx.state.get("quality_paths"), "maps": ctx.state.get("maps")}
    ctx.lineage.save()
    return ctx.state["metrics"]["total_records"]


STEPS = [
    Step(1, "load_configuration", step_load_configuration, "Load and snapshot the configuration"),
    Step(2, "identify_datasets", step_identify_datasets, "Resolve the datasets required for the region"),
    Step(3, "acquire_datasets", step_acquire, "Download (with retry/backoff) or locate datasets", retries=3),
    Step(4, "validate_raw_inputs", step_validate_raw, "Schema, coordinate, CRS, geometry and duplicate checks"),
    Step(5, "clean_standardise", step_clean, "Clean text/ids, repair geometry, remove exact duplicates"),
    Step(6, "transform_coordinates", step_transform, "Reproject to EPSG:4326, metric measures, stage"),
    Step(7, "integrate_datasets", step_integrate, "Join spatial context to each geochemical sample"),
    Step(8, "load_database", step_load_database, "Migrate schema and bulk-load PostGIS (COPY)", retries=1),
    Step(9, "validate_database", step_validate_database, "Row counts, geometry validity, SRIDs, indexes", retries=0),
    Step(10, "quality_reports", step_quality_reports, "Export JSON/CSV/HTML quality reports"),
    Step(11, "visualisations", step_visualisations, "Static and interactive maps"),
    Step(12, "record_metrics", step_record_metrics, "Execution metrics and lineage manifest"),
]


def run_master(cfg: dict[str, Any], use_db: bool = True, resume: bool = False, force_download: bool = False,
               force_load: bool = False, offline: bool = False, only_datasets: list[str] | None = None,
               only_steps: list[str] | None = None, pipeline: str = "master") -> RunResult:
    ctx = make_context(cfg, use_db=use_db, force_download=force_download, force_load=force_load, offline=offline,
                       only_datasets=only_datasets)
    ctx.can_skip = lambda name: False  # type: ignore[attr-defined]  # in-memory state is rebuilt on resume
    if only_datasets is None and pipeline in PIPELINES:
        ctx.only_datasets = PIPELINES[pipeline].keys(ctx)
    reports = region_dir(cfg, "reports")
    orch = Orchestrator(STEPS, reports / "last_run_checkpoint.json", cfg["pipeline"].get("max_step_retries", 2),
                        cfg["pipeline"].get("retry_backoff_s", 2.0))
    result = orch.run(ctx, pipeline, ctx.region, resume=resume, only=only_steps)
    ctx.lineage.save()
    run = {**result.to_dict(), "region_id": ctx.region, "config_sha256": ctx.state.get("config_sha256"),
           "software": software_versions(), "metrics": ctx.state.get("metrics", {}), "recorded_utc": utc_now()}
    write_json(reports / f"run_{result.run_id[:8]}.json", run)
    write_json(reports / "latest_run.json", run)
    with open(reports / "run_history.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({k: run[k] for k in ("run_id", "pipeline", "status", "started_utc", "finished_utc")}
                           | {"total_s": round(sum((s.get("duration_s") or 0) for s in run["steps"]), 2),
                              "total_records": run["metrics"].get("total_records")}) + "\n")
    if use_db:
        try:
            eng = ctx.engine or get_engine()
            if check_connection(eng)["ok"]:
                migrate(eng)
                steps = [{**st, "started_utc": st.get("started_utc") or result.started_utc}
                         for st in run["steps"] if st["status"] != "pending"]
                bulk_loader.record_run(eng, run, steps)
        except Exception as exc:  # noqa: BLE001 - run history in the DB is best-effort; JSON is authoritative
            log.warning("Could not record the run in the database: %s", exc)
    log.info("Run %s finished: %s", result.run_id[:8], result.status)
    return result


def summary_table(result: RunResult) -> str:
    lines = [f"{'#':>2}  {'step':<22} {'status':<10} {'s':>7} {'records':>10} {'MB':>7}"]
    for s in result.steps:
        lines.append(f"{s.order:>2}  {s.name:<22} {s.status:<10} {s.duration_s or 0:>7.1f} "
                     f"{s.records if s.records is not None else '':>10} {s.peak_memory_mb or 0:>7.0f}")
    return "\n".join(lines)


