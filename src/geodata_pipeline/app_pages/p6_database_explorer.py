"""Database Explorer: read-only access to PostGIS (no credentials shown)."""

import re

import pandas as pd
import streamlit as st

from geodata_pipeline.database.spatial_queries import (
    NAMED_QUERIES,
    UnsafeQueryError,
    run_named,
    run_readonly,
    table_summaries,
)
from geodata_pipeline.visualization import dashboard_components as dc

st.title("Database Explorer")
s = dc.db_status()
eng = dc.engine_or_none()
if not s.get("ok"):
    st.warning("The database is not reachable. Start PostgreSQL/PostGIS and set the connection in `.env` "
               "(see docs/installation_*.md). Everything else in the dashboard works from files.")
    st.caption(f"Error: {s.get('error', '').split('@')[-1]}")
    st.stop()
host = s["url"].split("@")[-1]
_pg = re.search(r'POSTGIS="([^" ]+)', str(s.get("postgis") or ""))
st.caption(f"Connected to `{host}` (credentials hidden) · {str(s.get('postgres', '')).split(' on ')[0]} · "
           f"PostGIS {_pg.group(1) if _pg else 'not installed'}")
st.info("All queries run in a READ ONLY transaction with a 10 s timeout and a row limit.", icon="🔒")

try:
    st.subheader("Tables")
    st.dataframe(table_summaries(eng), hide_index=True, width="stretch")
except Exception as exc:  # noqa: BLE001
    st.error(f"Schema not initialised: {exc}")
    st.stop()

st.subheader("Example spatial queries")
name = st.selectbox("Query", list(NAMED_QUERIES), format_func=lambda n: NAMED_QUERIES[n]["title"])
q = NAMED_QUERIES[name]
params = {}
cols = st.columns(max(1, len(q["params"])))
for (k, v), col in zip(q["params"].items(), cols, strict=False):
    params[k] = col.text_input(k, str(v)) if isinstance(v, str) else col.number_input(k, value=float(v))
with st.expander("SQL"):
    st.code(q["sql"], language="sql")
if st.button("Run query", type="primary"):
    try:
        df = run_named(eng, name, params, limit=dc.cfg()["database"].get("readonly_row_limit", 1000))
        st.success(f"{len(df):,} rows")
        st.dataframe(df, hide_index=True, width="stretch")
        if {"lon", "lat"} <= set(df.columns) and len(df):
            st.map(df.rename(columns={"lat": "latitude", "lon": "longitude"}), size=20)
    except Exception as exc:  # noqa: BLE001
        st.error(str(exc).splitlines()[0])

st.subheader("Custom read-only SQL")
sql = st.text_area("SELECT / WITH only", "SELECT rock_type, count(*) AS n FROM geodata.geological_units "
                   "GROUP BY rock_type ORDER BY n DESC", height=120)
if st.button("Run SQL"):
    try:
        df = run_readonly(eng, sql, limit=dc.cfg()["database"].get("readonly_row_limit", 1000))
        st.dataframe(pd.DataFrame(df), hide_index=True, width="stretch")
    except UnsafeQueryError as exc:
        st.error(f"Rejected: {exc}")
    except Exception as exc:  # noqa: BLE001
        st.error(str(exc).splitlines()[0])
