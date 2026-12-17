"""Named spatial queries and a safe, read-only query runner for the dashboard.

Named queries use bound parameters. Free-form queries are restricted to a
single SELECT/WITH statement, run inside a READ ONLY transaction with a
statement timeout and a row limit; the database itself rejects writes even if
the keyword filter were bypassed.
"""

from __future__ import annotations

import re
from typing import Any

import pandas as pd
from sqlalchemy import Engine, text

from geodata_pipeline.database.connection import readonly

NAMED_QUERIES: dict[str, dict[str, Any]] = {
    "occurrences_in_boundary": {
        "title": "Mineral occurrences inside a named boundary",
        "sql": """SELECT o.source_site_id, o.name, o.main_commodity, o.deposit_size,
                         ST_X(o.geom) AS lon, ST_Y(o.geom) AS lat
                  FROM geodata.mineral_occurrences o
                  JOIN geodata.geographic_boundaries b ON ST_Intersects(o.geom, b.geom)
                  WHERE b.name ILIKE :boundary AND (:commodity = '' OR o.main_commodity = :commodity)
                  ORDER BY o.source_site_id""",
        "params": {"boundary": "%Mount Isa%", "commodity": "Cu"},
    },
    "samples_near_faults": {
        "title": "Geochemical samples within a distance (m) of a mapped fault",
        "sql": """SELECT s.sample_id, r.value AS cu_ppm, ST_X(s.geom) AS lon, ST_Y(s.geom) AS lat,
                         ROUND(MIN(ST_Distance(s.geom::geography, f.geom::geography))::numeric, 1) AS fault_distance_m
                  FROM geodata.geochemical_samples s
                  LEFT JOIN geodata.geochemical_results r ON r.sample_pk = s.sample_pk AND r.element = 'Cu'
                  JOIN geodata.geological_structures f
                    ON ST_DWithin(s.geom::geography, f.geom::geography, :distance_m)
                  GROUP BY s.sample_id, r.value, s.geom
                  ORDER BY cu_ppm DESC NULLS LAST""",
        "params": {"distance_m": 500},
    },
    "data_in_bbox": {
        "title": "Record counts inside a bounding box",
        "sql": """WITH env AS (SELECT ST_MakeEnvelope(:west, :south, :east, :north, 4326) AS g)
                  SELECT 'mineral_occurrences' AS table_name, count(*) AS n FROM geodata.mineral_occurrences, env
                   WHERE geom && env.g AND ST_Intersects(geom, env.g)
                  UNION ALL SELECT 'geochemical_samples', count(*) FROM geodata.geochemical_samples, env
                   WHERE geom && env.g AND ST_Intersects(geom, env.g)
                  UNION ALL SELECT 'gravity_stations', count(DISTINCT station_id)
                            FROM geodata.geophysical_measurements, env
                   WHERE geom && env.g AND ST_Intersects(geom, env.g)
                  UNION ALL SELECT 'geological_units', count(*) FROM geodata.geological_units, env
                   WHERE geom && env.g AND ST_Intersects(geom, env.g)""",
        "params": {"west": 139.4, "south": -21.0, "east": 139.6, "north": -20.6},
    },
    "rock_type_coverage": {
        "title": "Area and share of each rock type (km², projected)",
        "sql": """SELECT rock_type, ROUND(SUM(ST_Area(ST_Transform(geom, :srid)))::numeric / 1e6, 1) AS area_km2,
                         ROUND((100 * SUM(ST_Area(ST_Transform(geom, :srid))) /
                                SUM(SUM(ST_Area(ST_Transform(geom, :srid)))) OVER ())::numeric, 1) AS pct
                  FROM geodata.geological_units GROUP BY rock_type ORDER BY area_km2 DESC""",
        "params": {"srid": 28354},
    },
    "overlapping_datasets": {
        "title": "Pairs of datasets whose extents overlap",
        "sql": """SELECT a.dataset_key AS dataset_a, b.dataset_key AS dataset_b,
                         ROUND((100 * ST_Area(ST_Intersection(a.extent, b.extent)::geography) /
                                NULLIF(ST_Area(a.extent::geography), 0))::numeric, 1) AS pct_of_a_overlapped
                  FROM geodata.datasets a JOIN geodata.datasets b
                    ON a.dataset_id < b.dataset_id AND a.region_id = b.region_id
                   AND ST_Intersects(a.extent, b.extent)
                  ORDER BY 1, 2""",
        "params": {},
    },
    "cu_anomalies_by_rock_type": {
        "title": "Median Cu (ppm) and flagged outliers by host rock type (integrated dataset)",
        "sql": """SELECT i.geology_rock_type, count(*) AS n_samples,
                         percentile_cont(0.5) WITHIN GROUP (ORDER BY r.value) AS median_cu_ppm,
                         sum(CASE WHEN r.outlier_flag THEN 1 ELSE 0 END) AS flagged_outliers
                  FROM geodata.integrated_samples i
                  JOIN geodata.geochemical_results r ON r.sample_pk = i.sample_pk AND r.element = 'Cu'
                  GROUP BY 1 ORDER BY n_samples DESC""",
        "params": {},
    },
}

_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|grant|revoke|truncate|copy|vacuum|analyze|"
                        r"call|do|execute|prepare|lock|listen|notify|set|reset|comment|security|refresh|cluster|"
                        r"reindex|pg_sleep|pg_read_file|pg_ls_dir|lo_import|lo_export|dblink)\b", re.IGNORECASE)


class UnsafeQueryError(ValueError):
    pass


def check_select_only(sql: str) -> str:
    s = re.sub(r"--[^\n]*", " ", sql)
    s = re.sub(r"/\*.*?\*/", " ", s, flags=re.S).strip().rstrip(";").strip()
    if ";" in s:
        raise UnsafeQueryError("Only a single statement is allowed")
    if not re.match(r"^(select|with)\b", s, re.IGNORECASE):
        raise UnsafeQueryError("Only SELECT / WITH queries are allowed")
    m = _FORBIDDEN.search(s)
    if m:
        raise UnsafeQueryError(f"Keyword not allowed in read-only queries: {m.group(0)}")
    return s


def run_readonly(engine: Engine, sql: str, params: dict[str, Any] | None = None, limit: int = 1000,
                 timeout_ms: int = 10000) -> pd.DataFrame:
    body = check_select_only(sql)
    wrapped = f"SELECT * FROM ({body}) AS q LIMIT {int(limit)}"
    with readonly(engine, timeout_ms) as c:
        res = c.execute(text(wrapped), params or {})
        return pd.DataFrame(res.fetchall(), columns=list(res.keys()))


def run_named(engine: Engine, name: str, params: dict[str, Any] | None = None, limit: int = 1000) -> pd.DataFrame:
    q = NAMED_QUERIES[name]
    return run_readonly(engine, q["sql"], {**q["params"], **(params or {})}, limit)


def table_summaries(engine: Engine) -> pd.DataFrame:
    sql = """SELECT c.relname AS table_name, NULLIF(c.reltuples, -1)::bigint AS estimated_rows,
                    pg_size_pretty(pg_total_relation_size(c.oid)) AS total_size,
                    (SELECT count(*) FROM pg_index i WHERE i.indrelid = c.oid) AS n_indexes
             FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'geodata' AND c.relkind = 'r' ORDER BY c.relname"""
    with readonly(engine) as c:
        res = c.execute(text(sql))
        return pd.DataFrame(res.fetchall(), columns=list(res.keys()))


def exact_counts(engine: Engine) -> dict[str, int]:
    tables = ["data_sources", "datasets", "geological_units", "geological_structures", "mineral_occurrences",
              "geochemical_samples", "geochemical_results", "geophysical_measurements", "raster_layers",
              "geographic_boundaries", "integrated_samples", "pipeline_runs", "pipeline_step_runs",
              "data_quality_reports"]
    with readonly(engine, 60000) as c:
        return {t: int(c.execute(text(f"SELECT count(*) FROM geodata.{t}")).scalar_one()) for t in tables}


def explain(engine: Engine, sql: str, params: dict[str, Any] | None = None) -> str:
    """EXPLAIN (no ANALYZE) of a read-only query - shows whether spatial indexes are used."""
    body = check_select_only(sql)
    with readonly(engine) as c:
        rows = c.execute(text(f"EXPLAIN {body}"), params or {}).all()
    return "\n".join(r[0] for r in rows)
