"""Dataset Explorer: metadata, provenance, attributes and validation summary per dataset."""

import pandas as pd
import plotly.express as px
import streamlit as st

from geodata_pipeline.visualization import dashboard_components as dc

c = dc.cfg()
st.title("Dataset Explorer")
keys = list(c["datasets"])
key = st.selectbox("Dataset", keys, format_func=lambda k: f"{k} - {c['datasets'][k].get('title', '')}")
ds = c["datasets"][key]
meta = dc.product_meta(key)

a, b = st.columns(2)
with a:
    st.markdown(f"**Provider:** {ds.get('provider')}  \n**Licence:** {ds.get('licence')}  \n"
                f"**Source:** [{ds['url']}]({ds['url']})  \n**Access method:** `{ds['kind']}`  \n"
                f"**Target table:** `{ds['target_table']}`")
with b:
    if meta:
        dl = meta.get("download") or {}
        st.markdown(f"**Raw file:** `{meta.get('raw_path')}`  \n"
                    f"**SHA-256:** `{(meta.get('raw_sha256') or '')[:16]}…`  \n"
                    f"**Downloaded:** {dl.get('downloaded_utc') or 'cached / local'}  \n"
                    f"**Cleaning:** {meta.get('cleaning')}")
if ds.get("verified") is False:
    st.warning("Candidate source - not verified by this project.")
if not meta:
    dc.no_data_notice()
    st.stop()

if meta["table"] == "raster_layers":
    ri = meta.get("raster_info", {})
    st.subheader("Raster")
    st.json({k: ri.get(k) for k in ("width", "height", "crs", "resolution", "nodata_fraction", "min", "max",
                                    "mean", "valid_cells", "unit")})
    img = dc.paths()["maps"] / f"raster_{key}.png"
    if img.exists():
        st.image(str(img))
    st.stop()

gdf = dc.staged(key)
if gdf is None:
    dc.no_data_notice()
    st.stop()
assert gdf is not None
st.subheader(f"Records ({len(gdf):,})")
show = pd.DataFrame(gdf.drop(columns=[x for x in ("geometry", "attributes") if x in gdf.columns]))
st.dataframe(show.head(500), width="stretch", hide_index=True)
st.caption("First 500 rows. Original source attributes are kept in the `attributes` column / database JSONB.")

extra = {"results": "__results", "stations": "__stations"}
for name, suf in extra.items():
    e = dc.staged(key, suf)
    if e is not None:
        st.subheader(f"{name.title()} table ({len(e):,} rows)")
        st.dataframe(pd.DataFrame(e).head(300), width="stretch", hide_index=True)
        if name == "results":
            el = st.selectbox("Element", sorted(e["element"].unique()))
            sub = e[(e["element"] == el) & (e["value"] > 0)]
            fig = px.histogram(sub, x="value", log_x=True, nbins=60, color="below_detection",
                               title=f"{el} ({sub['unit'].iloc[0] if len(sub) else ''}) - log scale; "
                                     "below-detection values coloured")
            st.plotly_chart(fig, width="stretch")

st.subheader("Field completeness")
miss = show.isna().mean().sort_values(ascending=False).mul(100).round(1)
st.plotly_chart(px.bar(x=miss.index, y=miss.values, labels={"x": "field", "y": "% missing"}), width="stretch")
rep = meta.get("report", {})
st.subheader("Validation summary")
st.json({k: rep.get(k) for k in ("total_records", "valid_records", "invalid_records", "duplicate_records",
                                 "geometry_errors", "crs_problems", "flagged_outliers")})
