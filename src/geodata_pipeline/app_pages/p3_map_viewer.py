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

base = c["integration"]["base"]
vector = {k: d for k, d in c["datasets"].items() if d["target_table"] not in ("raster_layers",
                                                                             "geophysical_measurements")}
options = {k: d.get("map_label", d.get("title", k)) for k, d in vector.items()}
if "geology" in options:
    options["geology"] = "Geology polygons (sampled, simplified)"
options[base] = f"{options.get(base, base)} (integrated)"
boundary = [k for k, d in vector.items() if d["target_table"] == "geographic_boundaries"]
default = [k for k in (*boundary[:1], "mineral_occurrences", base) if k in options]
chosen = st.multiselect("Layers", list(options), default=list(dict.fromkeys(default)),
                        format_func=lambda k: options[k])
rasters = st.multiselect("Raster overlays", [k for k, d in c["datasets"].items() if d["target_table"] ==
                                             "raster_layers"], default=[])
commodity = st.text_input("Occurrence commodity filter (e.g. Cu; empty = all)", "")

layers = {}
for k in chosen:
    g = dc.integrated() if k == base else dc.staged(k)
    if g is None:
        continue
    if k == "mineral_occurrences" and commodity:
        g = g[g["main_commodity"].astype(str).str.upper() == commodity.strip().upper()]
    layers[k] = g
rp = {k: dc.paths()["processed"] / "rasters" / f"{k}.tif" for k in rasters}
att = " ".join(str(c.get("attribution", "")).split())
fills = {k: options[k] for k in boundary if vector[k].get("map_style") == "fill" and k in layers}
outlines = {k: options[k] for k in boundary if k not in fills and k in layers}
if base in layers and base != "mineral_occurrences":
    layers["geochemistry"] = layers.pop(base)
with st.spinner("Building map ..."):
    m = folium_map(layers, c["region"]["bbox"], att, rp, outlines=outlines, fills=fills)
st_folium(m, height=650, width=None, returned_objects=[])
st.caption("Browser map: geology is a random sample of at most 4,000 polygons, simplified for display only; "
           "analysis uses the full-resolution data. Distances in the pipeline are computed in "
           f"{c['region']['projected_crs']}.")
