"""Map Viewer: interactive map of the integrated layers."""

import streamlit as st
from streamlit_folium import st_folium

from geodata_pipeline.visualization import dashboard_components as dc
from geodata_pipeline.visualization.map_generator import folium_map

c = dc.cfg()
st.title("Map Viewer")
if not dc.latest_run():
    dc.no_data_notice()
    st.stop()

options = {"geology": "Geology polygons (sampled, simplified)", "province": "Geological province",
           "local_government_areas": "Local government areas", "mineral_occurrences": "Mineral occurrences",
           "geochemistry": "Geochemical samples"}
chosen = st.multiselect("Layers", list(options), default=["province", "mineral_occurrences", "geochemistry"],
                        format_func=lambda k: options[k])
rasters = st.multiselect("Raster overlays", [k for k, d in c["datasets"].items() if d["target_table"] ==
                                             "raster_layers"], default=[])
commodity = st.text_input("Occurrence commodity filter (e.g. Cu; empty = all)", "")

layers = {}
for k in chosen:
    g = dc.integrated() if k == "geochemistry" else dc.staged(k)
    if g is None:
        continue
    if k == "mineral_occurrences" and commodity:
        g = g[g["main_commodity"].astype(str).str.upper() == commodity.strip().upper()]
    layers[k] = g
rp = {k: dc.paths()["processed"] / "rasters" / f"{k}.tif" for k in rasters}
att = " ".join(str(c.get("attribution", "")).split())
with st.spinner("Building map ..."):
    m = folium_map(layers, c["region"]["bbox"], att, rp)
st_folium(m, height=650, width=None, returned_objects=[])
st.caption("Browser map: geology is a random sample of at most 4,000 polygons, simplified for display only; "
           "analysis uses the full-resolution data. Distances in the pipeline are computed in "
           f"{c['region']['projected_crs']}.")
