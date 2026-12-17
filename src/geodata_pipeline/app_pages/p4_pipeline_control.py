"""Pipeline Control Center: run, resume and monitor the pipeline."""

import io
import subprocess
import sys

import pandas as pd
import streamlit as st

from geodata_pipeline.pipelines.master_pipeline import STEPS
from geodata_pipeline.visualization import dashboard_components as dc
from geodata_pipeline.visualization.quality_charts import step_duration_bar

st.title("Pipeline Control Center")
root = dc.paths()["root"]

with st.form("run"):
    st.markdown("Runs `scripts/run_pipeline.py` as a separate process (the dashboard stays responsive "
                "and the run is logged like any command-line run).")
    a, b, c_ = st.columns(3)
    pipeline = a.selectbox("Pipeline", ["master", "geological", "geochemical", "geophysical"])
    use_db = b.checkbox("Load PostGIS", value=bool(dc.db_status().get("postgis")))
    offline = c_.checkbox("Offline (cached files only)", value=False)
    resume = a.checkbox("Resume last failed run")
    force_dl = b.checkbox("Force re-download")
    force_load = c_.checkbox("Force database reload")
    go = st.form_submit_button("Run pipeline", type="primary")

if go:
    if dc.config(dc.region_key())["region"].get("status") == "template":
        st.error("The selected region is a template with no data; nothing to run.")
        st.stop()
    cmd = [sys.executable, str(root / "scripts" / "run_pipeline.py"), "--region", dc.region_key(),
           "--pipeline", pipeline]
    cmd += [] if use_db else ["--no-db"]
    cmd += ["--offline"] if offline else []
    cmd += ["--resume"] if resume else []
    cmd += ["--force-download"] if force_dl else []
    cmd += ["--force-load"] if force_load else []
    st.code(" ".join(cmd[1:]), language="bash")
    box = st.empty()
    lines: list[str] = []
    with st.spinner("Running ..."):
        proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.append(line.rstrip())
            box.code("\n".join(lines[-25:]))
        proc.wait()
    (st.success if proc.returncode == 0 else st.error)(f"Finished with exit code {proc.returncode}")
    st.cache_data.clear()

run = dc.latest_run()
st.subheader("Last run")
if not run:
    dc.no_data_notice()
    st.stop()
st.markdown(f"Run `{run['run_id'][:8]}` · pipeline **{run['pipeline']}** · "
            f"{dc.STATUS_ICON.get(run['status'], '')} **{run['status']}** · started {run['started_utc']}")
if run.get("error"):
    st.error(run["error"])
steps = pd.DataFrame(run["steps"])
desc = {s.name: s.description for s in STEPS}
steps["description"] = steps["name"].map(desc)
steps["status"] = steps["status"].map(lambda s: f"{dc.STATUS_ICON.get(s, '')} {s}")
st.dataframe(steps[["order", "name", "status", "attempts", "duration_s", "cpu_s", "peak_memory_mb", "records",
                    "message", "description"]], hide_index=True, width="stretch")
st.plotly_chart(step_duration_bar(run["steps"]), width="stretch")

st.subheader("Run history")
h = dc.run_history()
if not h.empty:
    st.dataframe(h.iloc[::-1], hide_index=True, width="stretch")

st.subheader("Recent log entries")
log = dc.paths()["logs"] / "pipeline.jsonl"
if log.exists():
    tail = log.read_text(encoding="utf-8").splitlines()[-200:]
    rows = pd.read_json(io.StringIO("\n".join(tail)), lines=True) if tail else pd.DataFrame()
    level = st.multiselect("Levels", ["INFO", "WARNING", "ERROR"], default=["WARNING", "ERROR"])
    if not rows.empty:
        st.dataframe(rows[rows["level"].isin(level)].iloc[::-1], hide_index=True, width="stretch")

st.subheader("Scheduling")
st.markdown("Run on a schedule with `python scripts/run_pipeline.py --every 24h`, or with cron "
            "(Linux/macOS) / Task Scheduler (Windows) - see `docs/user_guide.md`. Each run is incremental: "
            "unchanged downloads, staged products and database tables are reused.")
