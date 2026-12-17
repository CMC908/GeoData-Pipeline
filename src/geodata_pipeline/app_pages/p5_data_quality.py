"""Data Quality: validation results per dataset and the database checks."""

import streamlit as st

from geodata_pipeline.visualization import dashboard_components as dc
from geodata_pipeline.visualization import quality_charts as qc

st.title("Data Quality")
q = dc.quality()
if not q:
    dc.no_data_notice()
    st.stop()
datasets = [d for d in q["datasets"] if d["dataset"] != "database"]
summary = qc.summary_frame(datasets)
issues = qc.issues_frame(q["datasets"])
st.caption(f"Report generated {q.get('generated_utc', '')} for run `{str(q.get('run_id', ''))[:8]}`. "
           "Invalid records are flagged, not deleted; outliers are flagged for review and kept.")
st.dataframe(summary, hide_index=True, width="stretch")
a, b = st.columns(2)
a.plotly_chart(qc.validity_bar(summary), width="stretch")
b.plotly_chart(qc.issues_by_severity(issues), width="stretch")

key = st.selectbox("Dataset detail", [d["dataset"] for d in q["datasets"]])
d = next(x for x in q["datasets"] if x["dataset"] == key)
if d.get("missing_values"):
    st.plotly_chart(qc.missing_values_bar(d), width="stretch")
sev = st.multiselect("Severity", ["error", "warning", "info"], default=["error", "warning", "info"])
sub = issues[(issues["dataset"] == key) & issues["severity"].isin(sev)]
st.dataframe(sub, hide_index=True, width="stretch")
if d.get("crs_problems"):
    st.warning("CRS: " + "; ".join(d["crs_problems"]))
if key == "database":
    st.json(d.get("extra", {}).get("checks", {}))

html = dc.paths()["reports"] / "quality" / "quality_report.html"
if html.exists():
    st.download_button("Download HTML quality report", html.read_bytes(), "quality_report.html", "text/html")
