"""Data Export: download processed data, quality reports and metadata."""

import io
import json
import tempfile
from pathlib import Path

import geopandas as gpd
import pandas as pd
import streamlit as st

from geodata_pipeline.visualization import dashboard_components as dc

c = dc.cfg()
st.title("Data Export")
if not dc.latest_run():
    dc.no_data_notice()
    st.stop()
st.caption("Exports are the cleaned, standardised data in EPSG:4326. Attribution is required under CC BY 4.0: "
           + " ".join(str(c.get("attribution", "")).split()))

vector_keys = [k for k, d in c["datasets"].items() if d["target_table"] != "raster_layers"]
choice = st.selectbox("Dataset", ["integrated_samples"] + vector_keys,
                      format_func=lambda k: f"integrated table ({dc.base_label()})" if k == "integrated_samples" else k)
fmt = st.radio("Format", ["CSV", "GeoJSON", "GeoPackage"], horizontal=True)
g = dc.integrated() if choice == "integrated_samples" else dc.staged(choice)
if g is None:
    st.warning("Not available - run the pipeline first.")
    st.stop()
st.write(f"{len(g):,} records · {len(g.columns)} columns")
bbox_only = st.checkbox("Clip to the study-area bounding box", value=False)
if bbox_only:
    w, s, e, n = c["region"]["bbox"]
    g = g.cx[w:e, s:n]
if st.button("Prepare file", type="primary"):
    out = g.copy()
    if "attributes" in out.columns:
        out["attributes"] = out["attributes"].map(lambda a: json.dumps(a, default=str) if a is not None else None)
    with st.spinner("Writing ..."):
        if fmt == "CSV":
            flat = pd.DataFrame(out.drop(columns="geometry"))
            if out.geom_type.eq("Point").all():
                flat["lon"], flat["lat"] = out.geometry.x.round(7), out.geometry.y.round(7)
            else:
                flat["wkt"] = out.geometry.to_wkt()
            data, mime, ext = flat.to_csv(index=False).encode(), "text/csv", "csv"
        else:
            with tempfile.TemporaryDirectory() as td:
                ext = "geojson" if fmt == "GeoJSON" else "gpkg"
                p = Path(td) / f"{choice}.{ext}"
                gpd.GeoDataFrame(out, geometry="geometry", crs=g.crs).to_file(
                    p, driver="GeoJSON" if fmt == "GeoJSON" else "GPKG")
                data = p.read_bytes()
            mime = "application/geo+json" if ext == "geojson" else "application/geopackage+sqlite3"
    st.download_button(f"Download {choice}.{ext} ({len(data) / 1e6:.1f} MB)", data, f"{choice}.{ext}", mime)

st.subheader("Reports and metadata")
paths = dc.paths()
files = {"Quality report (HTML)": paths["reports"] / "quality" / "quality_report.html",
         "Quality report (JSON)": paths["reports"] / "quality" / "quality_report.json",
         "Quality summary (CSV)": paths["reports"] / "quality" / "quality_summary.csv",
         "Quality issues (CSV)": paths["reports"] / "quality" / "quality_issues.csv",
         "Lineage manifest (JSON)": paths["processed"] / "lineage_manifest.json",
         "Integration coverage (JSON)": paths["processed"] / "integration_coverage.json",
         "Configuration used (YAML)": paths["processed"] / "config_used.yaml",
         "Latest run (JSON)": paths["reports"] / "latest_run.json",
         "Performance report (Markdown)": paths["benchmarks"] / "performance_report.md"}
cols = st.columns(3)
for i, (label, f) in enumerate(files.items()):
    if f.exists():
        cols[i % 3].download_button(label, f.read_bytes(), f.name, key=label)
buf = io.StringIO()
dc.dataset_table().to_csv(buf, index=False)
st.download_button("Dataset metadata table (CSV)", buf.getvalue(), "dataset_metadata.csv")
