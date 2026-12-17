"""Zambia Adaptation: what is implemented versus proposed."""

import pandas as pd
import streamlit as st

from geodata_pipeline.visualization import dashboard_components as dc

st.title("Zambia Adaptation")
z = dc.config("zambia_template")
st.warning("**No Zambian data has been acquired, processed or shown by this project.** "
           "`config/zambia_template.yaml` describes how the pipeline would be configured; every source in it "
           "is an unverified candidate.", icon="⚠️")

st.subheader("Implemented vs proposed")
st.dataframe(pd.DataFrame([
    {"component": "Region-agnostic pipeline (config-driven bbox, CRS, field maps)", "status": "Implemented",
     "evidence": "Same code runs any YAML region; tested with the Mount Isa configuration"},
    {"component": "Local-file ingestion (GPKG, SHP, GeoJSON, CSV, GeoTIFF)", "status": "Implemented",
     "evidence": "kind: local_file; unit tests on each format"},
    {"component": "UTM 35S projected calculations", "status": "Implemented (not run on Zambian data)",
     "evidence": "projected_crs: EPSG:32735 in the template"},
    {"component": "Arc 1950 datum handling", "status": "Proposed",
     "evidence": "Needs a verified transformation (e.g. EPSG:1121-type parameters) chosen per dataset"},
    {"component": "Zambian geology / faults / geochemistry", "status": "Proposed - data access needed",
     "evidence": "Geological Survey Department holdings; licence not confirmed"},
    {"component": "Mineral occurrences (USGS MRDS)", "status": "Proposed - candidate open source",
     "evidence": "Not downloaded or checked"},
    {"component": "Elevation, magnetics (Copernicus DEM, EMAG2v3)", "status": "Proposed - candidate open sources",
     "evidence": "Global datasets; EMAG2 is far coarser than Australian national grids"},
]), hide_index=True, width="stretch")

st.subheader("Template region")
r = z["region"]
st.markdown(f"**{r['name']}** · bbox {r['bbox']} · source CRS {r['source_crs']} · projected {r['projected_crs']}")
rows = [{"dataset": k, "title": d.get("title"), "provider": d.get("provider"), "licence": d.get("licence"),
         "verified": d.get("verified"), "expected file": d.get("path"), "url": d.get("url")}
        for k, d in z["datasets"].items()]
df = pd.DataFrame(rows)
root = dc.paths()["root"]
df["file present"] = [(root / p).exists() for p in df["expected file"]]
st.dataframe(df, hide_index=True, width="stretch")
st.markdown("Steps to adapt: obtain each dataset under its licence → place it at the expected path → edit "
            "`field_map` to the real column names → set `verified: true` with notes → run "
            "`python scripts/run_pipeline.py --region zambia`. Full guide: `docs/zambia_adaptation.md`.")
