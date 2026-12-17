"""Bulk loading into PostGIS with PostgreSQL ``COPY`` inside transactions.

* Geometries are sent as hex EWKB (SRID 4326), JSON attributes as JSONB text.
* A dataset reload is one transaction: delete that dataset's rows, COPY the
  new rows, update the dataset record. A failure rolls everything back, so a
  table never holds a half-loaded dataset.
* ``insert_row_by_row`` and ``insert_executemany`` exist for the benchmark
  (row-by-row INSERT versus COPY) and for small administrative writes.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from sqlalchemy import Connection, Engine, text

log = logging.getLogger("geodata.database")
GEOM_COLUMNS = {"geom", "extent"}


def _clean(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (np.floating,)):
        return None if np.isnan(v) else float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, (dict, list)):
        return json.dumps(v, default=_json_default)
    if isinstance(v, shapely.Geometry):
        return shapely.to_wkb(shapely.set_srid(v, 4326), hex=True, include_srid=True)
    return v


def _json_default(o: Any) -> Any:
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (datetime, date, pd.Timestamp)):
        return o.isoformat()
    return str(o)


def frame_rows(df: pd.DataFrame, columns: Sequence[str]) -> Iterable[tuple[Any, ...]]:
    """Rows ready for COPY/INSERT. A ``geometry`` column feeds the ``geom`` target."""
    src_cols = ["geometry" if c == "geom" and "geom" not in df.columns else c for c in columns]
    if "geometry" in src_cols and isinstance(df, gpd.GeoDataFrame) and df.crs is not None \
            and df.crs.to_epsg() != 4326:
        df = df.to_crs(4326)
    for row in df[src_cols].itertuples(index=False, name=None):
        yield tuple(_clean(v) for v in row)


def copy_rows(conn: Connection, table: str, columns: Sequence[str], rows: Iterable[tuple[Any, ...]]) -> int:
    """COPY rows into ``geodata.<table>`` using the psycopg 3 copy protocol."""
    raw: Any = conn.connection.driver_connection  # psycopg.Connection
    cols = ", ".join(columns)
    n = 0
    with raw.cursor() as cur, cur.copy(f"COPY geodata.{table} ({cols}) FROM STDIN") as cp:
        for r in rows:
            cp.write_row(r)
            n += 1
    return n


def insert_row_by_row(conn: Connection, table: str, columns: Sequence[str], rows: Iterable[tuple[Any, ...]]) -> int:
    """One INSERT statement per row (baseline for the benchmark)."""
    raw: Any = conn.connection.driver_connection
    ph = ", ".join(["%s"] * len(columns))
    sql = f"INSERT INTO geodata.{table} ({', '.join(columns)}) VALUES ({ph})"
    n = 0
    with raw.cursor() as cur:
        for r in rows:
            cur.execute(sql, r)
            n += 1
    return n


def insert_executemany(conn: Connection, table: str, columns: Sequence[str], rows: Iterable[tuple[Any, ...]]) -> int:
    raw: Any = conn.connection.driver_connection
    ph = ", ".join(["%s"] * len(columns))
    data = list(rows)
    with raw.cursor() as cur:
        cur.executemany(f"INSERT INTO geodata.{table} ({', '.join(columns)}) VALUES ({ph})", data)
    return len(data)


# --------------------------------------------------------------------------- #
# Provenance records
# --------------------------------------------------------------------------- #
def upsert_source(conn: Connection, provider: str, url: str, licence: str, attribution: str | None) -> int:
    return int(conn.execute(text(
        "INSERT INTO geodata.data_sources (provider, url, licence, attribution) VALUES (:p, :u, :l, :a) "
        "ON CONFLICT (url) DO UPDATE SET provider = EXCLUDED.provider, licence = EXCLUDED.licence, "
        "attribution = EXCLUDED.attribution RETURNING source_id"),
        {"p": provider, "u": url, "l": licence, "a": attribution}).scalar_one())


def upsert_dataset(conn: Connection, source_id: int, region_id: str, key: str, ds_cfg: dict[str, Any],
                   info: dict[str, Any]) -> int:
    params = {"s": source_id, "r": region_id, "k": key, "t": ds_cfg.get("title", key),
              "dt": ds_cfg["data_type"], "tt": ds_cfg["target_table"], "ff": info.get("file_format"),
              "sc": info.get("source_crs"), "rc": info.get("record_count"), "rp": info.get("raw_path"),
              "rs": info.get("raw_sha256"), "da": info.get("downloaded_at"),
              "vi": json.dumps(info.get("version_info", {}), default=_json_default), "ex": info.get("extent_wkb")}
    return int(conn.execute(text(
        "INSERT INTO geodata.datasets (source_id, region_id, dataset_key, title, data_type, target_table, "
        "file_format, source_crs, record_count, raw_path, raw_sha256, downloaded_at, version_info, extent) "
        "VALUES (:s, :r, :k, :t, :dt, :tt, :ff, :sc, :rc, :rp, :rs, CAST(:da AS timestamptz), CAST(:vi AS jsonb), "
        "CASE WHEN CAST(:ex AS text) IS NULL THEN NULL ELSE ST_GeomFromEWKB(decode(CAST(:ex AS text), 'hex')) END) "
        "ON CONFLICT (region_id, dataset_key) DO UPDATE SET source_id = EXCLUDED.source_id, title = EXCLUDED.title, "
        "data_type = EXCLUDED.data_type, target_table = EXCLUDED.target_table, file_format = EXCLUDED.file_format, "
        "source_crs = EXCLUDED.source_crs, record_count = EXCLUDED.record_count, raw_path = EXCLUDED.raw_path, "
        "raw_sha256 = EXCLUDED.raw_sha256, downloaded_at = EXCLUDED.downloaded_at, "
        "version_info = EXCLUDED.version_info, extent = EXCLUDED.extent, loaded_at = now() RETURNING dataset_id"),
        params).scalar_one())


def dataset_state(engine: Engine, region_id: str, key: str) -> dict[str, Any] | None:
    with engine.connect() as c:
        row = c.execute(text("SELECT dataset_id, raw_sha256, record_count, target_table FROM geodata.datasets "
                             "WHERE region_id = :r AND dataset_key = :k"),
                        {"r": region_id, "k": key}).mappings().first()
    return dict(row) if row else None


def table_count(conn: Connection, table: str, dataset_id: int) -> int:
    if table == "geochemical_results":
        return int(conn.execute(text("SELECT count(*) FROM geodata.geochemical_results r JOIN "
                                     "geodata.geochemical_samples s USING (sample_pk) WHERE s.dataset_id = :d"),
                                {"d": dataset_id}).scalar_one())
    return int(conn.execute(text(f"SELECT count(*) FROM geodata.{table} WHERE dataset_id = :d"),
                            {"d": dataset_id}).scalar_one())


def replace_dataset_rows(conn: Connection, table: str, dataset_id: int, df: pd.DataFrame,
                         columns: Sequence[str]) -> int:
    """Delete the dataset's existing rows in ``table`` and COPY ``df`` (same transaction)."""
    conn.execute(text(f"DELETE FROM geodata.{table} WHERE dataset_id = :d"), {"d": dataset_id})
    frame = df.assign(dataset_id=dataset_id)
    n = copy_rows(conn, table, ["dataset_id", *columns], frame_rows(frame, ["dataset_id", *columns]))
    log.info("Loaded %d rows into %s (dataset %d)", n, table, dataset_id)
    return n


def load_geochem_results(conn: Connection, dataset_id: int, results: pd.DataFrame) -> int:
    """Map sample_id -> sample_pk for this dataset, then COPY the long-format results."""
    keys = pd.DataFrame(conn.execute(text("SELECT sample_id, sample_pk FROM geodata.geochemical_samples "
                                          "WHERE dataset_id = :d"), {"d": dataset_id}).all(),
                        columns=["sample_id", "sample_pk"])
    r = results.merge(keys, on="sample_id", how="inner", validate="many_to_one")
    missing = len(results) - len(r)
    if missing:
        raise ValueError(f"{missing} geochemical results reference unknown samples (referential integrity)")
    cols = ["sample_pk", "element", "value", "unit", "source_column", "method", "technique", "below_detection",
            "outlier_flag"]
    return copy_rows(conn, "geochemical_results", cols, frame_rows(r, cols))


def save_quality_report(conn: Connection, run_id: str | None, dataset_id: int | None, key: str,
                        summary: dict[str, Any], full: dict[str, Any]) -> None:
    conn.execute(text(
        "INSERT INTO geodata.data_quality_reports (run_id, dataset_id, dataset_key, total_records, valid_records, "
        "invalid_records, missing_values, duplicate_records, geometry_errors, crs_problems, flagged_outliers, "
        "warnings, "
        "report) VALUES (:run, :ds, :k, :t, :v, :i, :m, :d, :g, :c, :o, :w, CAST(:rep AS jsonb))"),
        {"run": run_id, "ds": dataset_id, "k": key, "t": summary["total_records"], "v": summary["valid_records"],
         "i": summary["invalid_records"], "m": summary["missing_values_total"], "d": summary["duplicate_records"],
         "g": summary["geometry_errors"], "c": summary["crs_problems"], "o": summary["flagged_outliers"],
         "w": summary["warnings"], "rep": json.dumps(full, default=_json_default)})


def record_run(engine: Engine, run: dict[str, Any], steps: list[dict[str, Any]]) -> None:
    """Upsert a pipeline run and replace its step records (one transaction)."""
    with engine.begin() as c:
        c.execute(text(
            "INSERT INTO geodata.pipeline_runs (run_id, region_id, pipeline, status, started_at, finished_at, "
            "config_sha256, software, metrics, error) VALUES (:id, :r, :p, :s, :st, :fi, :ch, CAST(:sw AS jsonb), "
            "CAST(:m AS jsonb), :e) ON CONFLICT (run_id) DO UPDATE SET status = EXCLUDED.status, "
            "finished_at = EXCLUDED.finished_at, metrics = EXCLUDED.metrics, error = EXCLUDED.error"),
            {"id": run["run_id"], "r": run["region_id"], "p": run["pipeline"], "s": run["status"],
             "st": run["started_utc"], "fi": run.get("finished_utc"), "ch": run.get("config_sha256"),
             "sw": json.dumps(run.get("software", {})), "m": json.dumps(run.get("metrics", {}), default=_json_default),
             "e": run.get("error")})
        c.execute(text("DELETE FROM geodata.pipeline_step_runs WHERE run_id = :id"), {"id": run["run_id"]})
        for s in steps:
            c.execute(text(
                "INSERT INTO geodata.pipeline_step_runs (run_id, step_order, step_name, status, attempts, started_at, "
                "finished_at, duration_s, records_out, peak_memory_mb, message) VALUES (:id, :o, :n, :s, :a, :st, "
                ":fi, :d, :r, :pm, :msg)"),
                {"id": run["run_id"], "o": s["order"], "n": s["name"], "s": s["status"], "a": max(s["attempts"], 1),
                 "st": s["started_utc"], "fi": s.get("finished_utc"), "d": s.get("duration_s"),
                 "r": s.get("records"), "pm": s.get("peak_memory_mb"), "msg": (s.get("message") or "")[:2000]})
