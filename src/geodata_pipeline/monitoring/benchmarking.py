"""Benchmarks comparing alternative implementations on the project's real data.

Each variant is run ``repeats`` times (after one untimed warm-up run unless
``warmup=0``) and summarised as median, inter-quartile range, min and max of
wall time, plus peak resident memory. Database benchmarks run inside a
transaction that is rolled back, so they leave the database unchanged.
"""

from __future__ import annotations

import gc
import statistics
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from geodata_pipeline.monitoring.pipeline_metrics import measure


@dataclass
class VariantResult:
    benchmark: str
    variant: str
    records: int
    times_s: list[float]
    peak_mb: list[float]
    extra: dict[str, Any] = field(default_factory=dict)

    def row(self) -> dict[str, Any]:
        t = np.array(self.times_s)
        q1, q3 = np.percentile(t, [25, 75])
        med = float(np.median(t))
        return {"benchmark": self.benchmark, "variant": self.variant, "records": self.records,
                "repeats": len(t), "median_s": round(med, 4), "iqr_s": round(float(q3 - q1), 4),
                "min_s": round(float(t.min()), 4), "max_s": round(float(t.max()), 4),
                "cv_pct": round(float(statistics.pstdev(t) / t.mean() * 100), 1) if t.mean() > 0 else None,
                "records_per_s": round(self.records / med, 1) if med > 0 and self.records else None,
                "peak_mem_increase_mb": round(float(np.median(self.peak_mb)), 1), **self.extra}


def run_variant(benchmark: str, variant: str, func: Callable[[], int], repeats: int = 5, warmup: int = 1,
                extra: dict[str, Any] | None = None) -> VariantResult:
    for _ in range(warmup):
        func()
    times, peaks, records = [], [], 0
    for _ in range(repeats):
        gc.collect()
        with measure(variant) as m:
            records = func()
        times.append(m.wall_s)
        peaks.append(m.peak_increase_mb)
    return VariantResult(benchmark, variant, int(records or 0), times, peaks, extra or {})


# --------------------------------------------------------------------- files
def bench_csv_reading(csv_path: Path, repeats: int = 5, chunksize: int = 5000) -> list[VariantResult]:
    """Whole-file read vs chunked read (bounded memory) of the same CSV."""
    def full() -> int:
        return len(pd.read_csv(csv_path, low_memory=False))

    def chunked() -> int:
        return sum(len(c) for c in pd.read_csv(csv_path, chunksize=chunksize, low_memory=False))

    return [run_variant("csv_reading", "full read", full, repeats),
            run_variant("csv_reading", f"chunked ({chunksize:,} rows)", chunked, repeats)]


def bench_vector_formats(gdf: gpd.GeoDataFrame, repeats: int = 5) -> list[VariantResult]:
    """Write + read time and file size for GeoJSON, Shapefile, GeoPackage and GeoParquet."""
    out: list[VariantResult] = []
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        g = gdf[[c for c in gdf.columns if c != "attributes"]].copy()
        formats = {"GeoJSON": ("a.geojson", "GeoJSON"), "Shapefile": ("a.shp", "ESRI Shapefile"),
                   "GeoPackage": ("a.gpkg", "GPKG"), "GeoParquet": ("a.parquet", None)}
        for name, (fn, driver) in formats.items():
            p = base / fn

            def write(p: Path = p, driver: str | None = driver) -> int:
                if driver is None:
                    g.to_parquet(p)
                else:
                    g.to_file(p, driver=driver, engine="pyogrio")
                return len(g)

            def read(p: Path = p) -> int:
                return len(gpd.read_parquet(p) if p.suffix == ".parquet" else gpd.read_file(p, engine="pyogrio"))

            w = run_variant("vector_write", name, write, repeats)
            size = sum(f.stat().st_size for f in base.glob(f"{Path(fn).stem}.*") if f.suffix != ".json"
                       or fn.endswith(".geojson"))
            r = run_variant("vector_read", name, read, repeats, extra={"file_mb": round(size / 1e6, 2)})
            w.extra["file_mb"] = r.extra["file_mb"]
            out += [w, r]
            for f in base.iterdir():
                f.unlink()
    return out


def bench_raster_sampling(raster: Path, points: gpd.GeoDataFrame, repeats: int = 5,
                          label: str = "raster_sampling") -> list[VariantResult]:
    from geodata_pipeline.processing.raster_processing import sample_raster, sample_raster_full_read

    a, b = sample_raster(raster, points), sample_raster_full_read(raster, points)
    same = bool(np.allclose(a, b, equal_nan=True))
    return [run_variant(label, "windowed read", lambda: len(sample_raster(raster, points)), repeats,
                        extra={"identical_results": same}),
            run_variant(label, "full-band read", lambda: len(sample_raster_full_read(raster, points)),
                        repeats, extra={"identical_results": same})]


# ------------------------------------------------------------------ database
def _bench_dataset(conn: Any) -> int:
    src = conn.execute(text("INSERT INTO geodata.data_sources (provider, url, licence) VALUES "
                            "('benchmark', 'about:benchmark', 'n/a') RETURNING source_id")).scalar()
    return int(conn.execute(text(
        "INSERT INTO geodata.datasets (source_id, region_id, dataset_key, title, data_type, target_table) "
        "VALUES (:s, 'benchmark', 'benchmark', 'benchmark (rolled back)', 'geophysical', "
        "'geophysical_measurements') RETURNING dataset_id"), {"s": src}).scalar())


def bench_bulk_loading(engine: Engine, measurements: gpd.GeoDataFrame, sizes: dict[str, int],
                       repeats: int = 5) -> list[VariantResult]:
    """Row-by-row INSERT vs executemany vs COPY into geophysical_measurements (rolled back)."""
    from geodata_pipeline.database import bulk_loader as bl

    cols = ["dataset_id", "station_id", "measurement_type", "value", "unit", "elevation_m", "reliability",
            "outlier_flag", "geom"]
    out = []
    methods = {"row-by-row INSERT": bl.insert_row_by_row, "executemany": bl.insert_executemany,
               "COPY": bl.copy_rows}
    for label, n in sizes.items():
        sub = measurements.head(n).copy()
        for name, fn in methods.items():
            if name != "COPY" and n > 20000:
                continue  # keep the slow baselines bounded

            def load(fn: Callable[..., int] = fn, sub: gpd.GeoDataFrame = sub) -> int:
                with engine.connect() as c:
                    tx = c.begin()
                    try:
                        did = _bench_dataset(c)
                        rows = bl.frame_rows(sub.assign(dataset_id=did), cols)
                        return fn(c, "geophysical_measurements", cols, rows)
                    finally:
                        tx.rollback()

            out.append(run_variant(f"db_loading_{label}", name, load, repeats))
    return out


INDEX_QUERY = """
SELECT count(*) FROM geodata.geochemical_samples s
JOIN geodata.geological_structures f
  ON ST_DWithin(s.geom::geography, f.geom::geography, :d)
"""
BBOX_QUERY = """
SELECT count(*) FROM geodata.geological_units u
WHERE u.geom && ST_MakeEnvelope(:w, :s, :e, :n, 4326) AND ST_Intersects(u.geom, ST_MakeEnvelope(:w, :s, :e, :n, 4326))
"""


def bench_spatial_index(engine: Engine, repeats: int = 5, distance_m: float = 500.0,
                        bbox: list[float] | None = None) -> list[VariantResult]:
    """The same spatial queries with and without GiST indexes (indexes dropped inside a rolled-back txn)."""
    bbox = bbox or [139.4, -20.9, 139.6, -20.7]
    params_d = {"d": distance_m}
    params_b = dict(zip("wsen", bbox, strict=True))
    out = []
    for indexed in (True, False):
        def q_dist(indexed: bool = indexed) -> int:
            with engine.connect() as c:
                tx = c.begin()
                try:
                    c.execute(text("SET LOCAL statement_timeout = 0"))
                    if not indexed:
                        c.execute(text("DROP INDEX geodata.geochemical_samples_geog_gix, "
                                       "geodata.geological_structures_geog_gix, geodata.geochemical_samples_geom_gix, "
                                       "geodata.geological_structures_geom_gix"))
                    return int(c.execute(text(INDEX_QUERY), params_d).scalar_one())
                finally:
                    tx.rollback()

        def q_bbox(indexed: bool = indexed) -> int:
            with engine.connect() as c:
                tx = c.begin()
                try:
                    if not indexed:
                        c.execute(text("DROP INDEX geodata.geological_units_geom_gix"))
                    return int(c.execute(text(BBOX_QUERY), params_b).scalar_one())
                finally:
                    tx.rollback()

        label = "GiST index" if indexed else "no index (sequential scan)"
        r1 = run_variant("query_samples_within_500m_of_faults", label, q_dist,
                         repeats if indexed else max(1, min(repeats, 3)))
        r2 = run_variant("query_geology_in_bbox", label, q_bbox, repeats)
        out += [r1, r2]
    return out


def explain_plans(engine: Engine, distance_m: float = 500.0) -> dict[str, str]:
    from geodata_pipeline.database.spatial_queries import explain

    return {"samples_within_faults": explain(engine, INDEX_QUERY, {"d": distance_m})}


def results_frame(results: list[VariantResult]) -> pd.DataFrame:
    return pd.DataFrame([r.row() for r in results])
