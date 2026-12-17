"""Performance Analytics: benchmarks and pipeline step timings."""

import pandas as pd
import plotly.express as px
import streamlit as st

from geodata_pipeline.utils.file_utils import read_json
from geodata_pipeline.visualization import dashboard_components as dc
from geodata_pipeline.visualization.quality_charts import benchmark_bar

st.title("Performance Analytics")
b = read_json(dc.paths()["benchmarks"] / "benchmark_results.json")
if b:
    hw = b["hardware"]
    st.caption(f"Benchmarks generated {b['generated_utc']} · {hw['processor']} · {hw['cpu_count_logical']} cores · "
               f"{hw['memory_total_gb']} GB · {b['repeats']} repeats after a warm-up · median shown, whiskers min/max")
    df = pd.DataFrame(b["results"])
    for n in b.get("notes", []):
        st.warning(n)
    benches = list(dict.fromkeys(df["benchmark"]))
    for i in range(0, len(benches), 2):
        cols = st.columns(2)
        for col, bench in zip(cols, benches[i:i + 2], strict=False):
            col.plotly_chart(benchmark_bar(df, bench), width="stretch")
    st.dataframe(df, hide_index=True, width="stretch")
    rep = dc.paths()["benchmarks"] / "performance_report.md"
    if rep.exists():
        with st.expander("Full performance report"):
            st.markdown(rep.read_text(encoding="utf-8"))
else:
    st.info("No benchmark results yet: run `python scripts/benchmark_pipeline.py`.")

st.subheader("Pipeline run times")
h = dc.run_history()
if not h.empty:
    h["started_utc"] = pd.to_datetime(h["started_utc"])
    st.plotly_chart(px.scatter(h, x="started_utc", y="total_s", color="status", symbol="pipeline",
                               hover_data=["run_id", "total_records"], title="Total step time per run (s)"),
                    width="stretch")
run = dc.latest_run()
if run:
    steps = pd.DataFrame(run["steps"])
    steps = steps[steps["status"] == "succeeded"]
    st.plotly_chart(px.bar(steps, x="name", y="peak_memory_mb", title="Peak process memory by step, last run (MB)"),
                    width="stretch")
