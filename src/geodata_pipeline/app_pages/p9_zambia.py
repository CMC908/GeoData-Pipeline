"""Zambia Adaptation: the open-data Copperbelt run, its limitations, and the national-data template."""

import pandas as pd
import streamlit as st

from geodata_pipeline.utils.config_loader import region_dir
from geodata_pipeline.utils.file_utils import read_json
from geodata_pipeline.visualization import dashboard_components as dc

st.title("Zambia Adaptation")
z = dc.config("zambia")
st.info("The pipeline has been run for the **Copperbelt, Zambia** on real, openly available data "
        "(`config/zambia.yaml`). Select *Zambia Copperbelt (open data, limited)* in the sidebar to browse it "
        "on every page.", icon="🇿🇲")
st.warning(" ".join(str(z["region"].get("notice", "")).split()), icon="⚠️")

st.subheader("Open datasets used")
rows = []
for k, d in z["datasets"].items():
    rows.append({"dataset": k, "title": d.get("title"), "provider": d.get("provider"), "licence": d.get("licence"),
                 "kind": d.get("kind"), "target table": d.get("target_table")})
st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

last = read_json(region_dir(z, "reports") / "latest_run.json")
if last:
    st.caption(f"Last Zambia run: {last.get('status')} · "
               f"{str(last.get('finished_utc', ''))[:16].replace('T', ' ')} UTC")
ov = region_dir(z, "maps") / "overview_map.png"
if ov.exists():
    st.image(str(ov), caption="Copperbelt overview (open data)", width="stretch")

st.subheader("Limitations of the open Zambian data")
st.dataframe(pd.DataFrame([
    {"limitation": "No open geochemistry", "effect": "Integration is built on 47 MRDS sites, not samples"},
    {"limitation": "Geology 1:5,000,000, age-only", "effect": "97% of the area is one 'Precambrian' polygon; "
                                                             "the geology join carries no exploration value"},
    {"limitation": "No open faults or gravity", "effect": "No structural or gravity integration"},
    {"limitation": "MRDS: 47 sites, updates stopped 2011", "effect": "10 are plants; positions approximate; "
                                                                    "'Kabwe Mine' misplaced by ~120 km"},
    {"limitation": "Mining extent is a 1 km grid", "effect": "Distances accurate to about ±0.7 km"},
    {"limitation": "EMAG2v3 magnetics ~3.6 km cells", "effect": "Regional trends only; error estimate 116 nT"},
    {"limitation": "Copernicus DEM is a 90 m surface model", "effect": "Includes canopy and open pits"},
    {"limitation": "Study rectangle is 77% Zambia", "effect": "Includes part of the DRC and other provinces"},
]), hide_index=True, width="stretch")
st.markdown("Full table with figures: `docs/zambia_adaptation.md`. Nothing has been invented or interpolated to "
            "fill the gaps.")

st.subheader("Adding national data (template)")
t = dc.config("zambia_template")
trows = [{"dataset": k, "title": d.get("title"), "provider": d.get("provider"), "licence": d.get("licence"),
          "verified": d.get("verified"), "expected file": d.get("path")} for k, d in t["datasets"].items()]
df = pd.DataFrame(trows)
root = dc.paths()["root"]
df["file present"] = [bool(p) and (root / p).exists() for p in df["expected file"]]
st.dataframe(df, hide_index=True, width="stretch")
st.markdown("`config/zambia_template.yaml` lists Geological Survey Department data that are **not openly "
            "available**. Obtain each under its licence → place it at the expected path → set `field_map` → "
            "handle Arc 1950 explicitly → run `python scripts/run_pipeline.py --region zambia_template`.")
