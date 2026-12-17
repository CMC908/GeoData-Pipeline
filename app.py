"""GeoData Pipeline - Streamlit dashboard.

    streamlit run app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import streamlit as st  # noqa: E402

from geodata_pipeline.visualization.dashboard_components import sidebar  # noqa: E402

st.set_page_config(page_title="GeoData Pipeline", page_icon="🗺️", layout="wide")

PAGES = ROOT / "src" / "geodata_pipeline" / "app_pages"
nav = st.navigation({
    "Data": [
        st.Page(PAGES / "p1_overview.py", title="Overview", icon="🏠", default=True),
        st.Page(PAGES / "p2_dataset_explorer.py", title="Dataset Explorer", icon="🗂️"),
        st.Page(PAGES / "p3_map_viewer.py", title="Map Viewer", icon="🗺️"),
    ],
    "Operations": [
        st.Page(PAGES / "p4_pipeline_control.py", title="Pipeline Control Center", icon="⚙️"),
        st.Page(PAGES / "p5_data_quality.py", title="Data Quality", icon="✅"),
        st.Page(PAGES / "p6_database_explorer.py", title="Database Explorer", icon="🛢️"),
        st.Page(PAGES / "p7_performance.py", title="Performance Analytics", icon="⏱️"),
    ],
    "Outputs": [
        st.Page(PAGES / "p8_data_export.py", title="Data Export", icon="⬇️"),
        st.Page(PAGES / "p9_zambia.py", title="Zambia Adaptation", icon="🌍"),
    ],
})
sidebar()
nav.run()
