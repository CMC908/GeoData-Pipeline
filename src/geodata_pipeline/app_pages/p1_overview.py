"""Overview: what the pipeline holds and how the last run went."""

import pandas as pd
import streamlit as st

from geodata_pipeline.visualization import dashboard_components as dc

c = dc.cfg()
st.title("GeoData Pipeline")
st.caption("Automated geospatial data engineering and scientific data integration · "
           f"{c['region']['name']}")

run = dc.latest_run()
if c["region"].get("status") == "template":
    st.warning("This region is a **template**: no data has been acquired or processed. "
               "See the Zambia Adaptation page.", icon="⚠️")
if c["region"].get("notice"):
    st.warning(" ".join(str(c["region"]["notice"]).split()), icon="⚠️")
if not run:
    dc.no_data_notice()
    st.stop()

m = run.get("metrics", {})
cols = st.columns(5)
dc.kpi(cols[0], "Datasets", len(m.get("datasets", {})))
dc.kpi(cols[1], "Records processed", f"{m.get('total_records', 0):,}",
       "Staged rows, including child tables (e.g. geochemical results, gravity measurements)")
dc.kpi(cols[2], "Last run", f"{dc.STATUS_ICON.get(run['status'], '')} {run['status']}")
dc.kpi(cols[3], "Run time", f"{sum((s.get('duration_s') or 0) for s in run['steps']):.0f} s")
db = dc.db_status()
dc.kpi(cols[4], "Database", "PostGIS ✓" if db.get("postgis") else ("reachable" if db.get("ok") else "offline"))

if run["status"] == "partial":
    skipped = [s["name"] for s in run["steps"] if s["status"] == "skipped"]
    st.info(f"The last run skipped: {', '.join(skipped)} (see Pipeline Control Center).")

left, right = st.columns([3, 2])
with left:
    st.subheader("Datasets")
    st.dataframe(dc.dataset_table(), hide_index=True, width="stretch")
with right:
    st.subheader("Coverage")
    cov = dc.paths()["maps"] / "dataset_coverage.png"
    if cov.exists():
        st.image(str(cov), caption="Dataset extents against the study area")

st.subheader(f"Integration of {dc.base_label().lower()}")
cv = dc.coverage()
if cv:
    j = pd.DataFrame([{"layer": k, **v} for k, v in cv["joins"].items()])
    st.dataframe(j, hide_index=True, width="stretch")
    b = cv.get("sampling_bias", {})
    st.caption(f"Sampling bias: {b.get('cells_with_samples')} of {b.get('cells_total')} "
               f"{b.get('grid_cell_km')} km grid cells contain {dc.base_label().lower()} "
               f"({b.get('fraction_cells_empty', 0):.0%} empty); the busiest 10% of cells hold "
               f"{b.get('share_of_samples_in_busiest_10pct_cells', 0):.0%} of them. "
               "Points cluster along roads, known prospects and mining districts, so statistics are not "
               "area-representative.")

ov = dc.paths()["maps"] / "overview_map.png"
if ov.exists():
    st.subheader("Overview map")
    st.image(str(ov), width="stretch")
