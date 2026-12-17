"""Shared, cached data access and small UI helpers for the Streamlit app.

Everything is read from the pipeline's own outputs (staged GeoParquet,
reports, lineage, benchmark results) and - optionally - the PostGIS database
through read-only transactions. Nothing here writes data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import streamlit as st

from geodata_pipeline.utils.config_loader import available_regions, load_config, region_dir, resolve_path
from geodata_pipeline.utils.file_utils import human_bytes, read_json

STATUS_ICON = {"succeeded": "✅", "failed": "❌", "skipped": "⏭️", "partial": "🟡", "running": "⏳", "pending": "…"}


@st.cache_data(show_spinner=False)
def config(region: str = "australia") -> dict[str, Any]:
    return load_config(region)


def region_key() -> str:
    return st.session_state.get("region", "australia")


def cfg() -> dict[str, Any]:
    return config(region_key())


def paths() -> dict[str, Path]:
    c = cfg()
    return {"staging": region_dir(c, "staging"), "processed": region_dir(c, "processed"),
            "reports": region_dir(c, "reports"), "maps": region_dir(c, "maps"), "logs": region_dir(c, "logs"),
            "benchmarks": resolve_path(c, "benchmarks"), "raw": region_dir(c, "raw"), "root": Path(c["_root"])}


def _mtime(p: Path) -> float:
    return p.stat().st_mtime if p.exists() else 0.0


@st.cache_data(show_spinner="Loading staged data ...")
def _read_parquet(path: str, mtime: float) -> gpd.GeoDataFrame | pd.DataFrame:
    try:
        return gpd.read_parquet(path)
    except ValueError:  # plain (non-geo) parquet
        return pd.read_parquet(path)


def staged(key: str, suffix: str = "") -> gpd.GeoDataFrame | pd.DataFrame | None:
    p = paths()["staging"] / f"{key}{suffix}.parquet"
    return _read_parquet(str(p), _mtime(p)) if p.exists() else None


def product_meta(key: str) -> dict[str, Any] | None:
    return read_json(paths()["staging"] / f"{key}.product.json")


def integrated() -> gpd.GeoDataFrame | None:
    p = paths()["processed"] / "integrated_samples.parquet"
    return _read_parquet(str(p), _mtime(p)) if p.exists() else None  # type: ignore[return-value]


def latest_run() -> dict[str, Any] | None:
    return read_json(paths()["reports"] / "latest_run.json")


def run_history() -> pd.DataFrame:
    p = paths()["reports"] / "run_history.jsonl"
    if not p.exists():
        return pd.DataFrame()
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    return pd.DataFrame(rows)


def quality() -> dict[str, Any] | None:
    return read_json(paths()["reports"] / "quality" / "quality_report.json")


def lineage() -> dict[str, Any] | None:
    return read_json(paths()["processed"] / "lineage_manifest.json")


def coverage() -> dict[str, Any] | None:
    return read_json(paths()["processed"] / "integration_coverage.json")


def dataset_table() -> pd.DataFrame:
    """One row per configured dataset with staging status."""
    rows = []
    for key, ds in cfg()["datasets"].items():
        meta = product_meta(key) or {}
        rep = (meta.get("report") or {})
        raw = paths()["root"] / meta["raw_path"] if meta.get("raw_path") else None
        rows.append({"dataset": key, "title": ds.get("title"), "type": ds.get("data_type"),
                     "provider": ds.get("provider"), "licence": ds.get("licence"),
                     "target table": ds.get("target_table"), "records": rep.get("total_records"),
                     "invalid": rep.get("invalid_records"),
                     "raw size": human_bytes(raw.stat().st_size) if raw and raw.exists() else None,
                     "status": "staged" if meta else "not run"})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------- database
@st.cache_resource(show_spinner=False)
def _engine() -> Any:
    from geodata_pipeline.database.connection import get_engine

    return get_engine(statement_timeout_ms=15000)


@st.cache_data(ttl=30, show_spinner=False)
def db_status() -> dict[str, Any]:
    from geodata_pipeline.database.connection import check_connection

    st_ = check_connection(_engine())
    return {k: v for k, v in st_.items() if k != "engine"}


def engine_or_none() -> Any:
    return _engine() if db_status().get("ok") else None


# ----------------------------------------------------------------------- UI
def sidebar() -> None:
    known = {"australia": "Mount Isa, Queensland", "zambia": "Zambia Copperbelt (open data, limited)",
             "zambia_template": "Zambia Copperbelt (national-data template, no data)"}
    regions = [r for r in known if r in available_regions()] or ["australia"]
    st.sidebar.selectbox("Region configuration", regions, key="region", format_func=lambda r: known.get(r, r))
    run = latest_run()
    if run:
        st.sidebar.caption(f"Last run {STATUS_ICON.get(run['status'], '')} {run['status']} · "
                           f"{run.get('finished_utc', '')[:16].replace('T', ' ')} UTC")
    s = db_status()
    st.sidebar.caption("🟢 PostGIS connected" if s.get("ok") and s.get("postgis") else
                        "🟠 database reachable, PostGIS missing" if s.get("ok") else "⚪ database not connected")
    st.sidebar.caption("Data: " + " ".join(str(cfg().get("attribution", "")).split()))


def base_label() -> str:
    """Name of the integration base layer ("Geochemical samples", "MRDS sites", ...)."""
    c = cfg()
    base = c.get("integration", {}).get("base", "")
    ds = c["datasets"].get(base, {})
    return str(ds.get("map_label") or ds.get("title") or base)


def no_data_notice() -> None:
    st.info("No pipeline output found for this region yet. Run the pipeline from **Pipeline Control Center** "
            "or `python scripts/run_pipeline.py`.", icon="ℹ️")


def kpi(col: Any, label: str, value: Any, help: str | None = None) -> None:  # noqa: A002
    col.metric(label, value if value is not None else "–", help=help)
