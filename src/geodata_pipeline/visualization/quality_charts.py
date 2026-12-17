"""Charts for data quality and performance (Plotly for the dashboard, Matplotlib PNG for reports)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

SEVERITY_COLOURS = {"error": "#b42318", "warning": "#dc6803", "info": "#667085"}


def summary_frame(datasets: list[dict[str, Any]]) -> pd.DataFrame:
    cols = ["dataset", "total_records", "valid_records", "invalid_records", "missing_values_total",
            "duplicate_records", "geometry_errors", "crs_problems", "flagged_outliers", "warnings"]
    return pd.DataFrame([{c: d.get(c) for c in cols} for d in datasets])


def issues_frame(datasets: list[dict[str, Any]]) -> pd.DataFrame:
    rows = [{"dataset": d["dataset"], **{k: i.get(k) for k in ("check", "severity", "count", "column", "message")}}
            for d in datasets for i in d.get("issues", [])]
    return pd.DataFrame(rows, columns=["dataset", "check", "severity", "count", "column", "message"])


def validity_bar(summary: pd.DataFrame) -> go.Figure:
    df = summary.melt(id_vars="dataset", value_vars=["valid_records", "invalid_records"], var_name="status",
                      value_name="records")
    fig = px.bar(df, x="dataset", y="records", color="status", barmode="stack",
                 color_discrete_map={"valid_records": "#3b82f6", "invalid_records": "#b42318"},
                 title="Valid vs invalid records per dataset")
    fig.update_layout(height=380, legend_title_text="", margin={"t": 50, "b": 10})
    return fig


def missing_values_bar(dataset: dict[str, Any], top: int = 15) -> go.Figure:
    mv = pd.Series(dataset.get("missing_values", {})).sort_values(ascending=False).head(top)
    total = max(dataset.get("total_records", 1), 1)
    fig = px.bar(x=mv.index, y=(mv / total * 100).round(1), labels={"x": "Field", "y": "% missing"},
                 title=f"Missing values - {dataset['dataset']}")
    fig.update_traces(marker_color="#3b82f6")
    fig.update_layout(height=340, margin={"t": 50, "b": 10})
    return fig


def issues_by_severity(issues: pd.DataFrame) -> go.Figure:
    if issues.empty:
        return go.Figure().update_layout(title="No issues recorded", height=300)
    agg = issues.groupby(["dataset", "severity"], as_index=False)["count"].sum()
    fig = px.bar(agg, x="dataset", y="count", color="severity", barmode="group", log_y=True,
                 color_discrete_map=SEVERITY_COLOURS, title="Issue counts by severity (log scale)")
    fig.update_layout(height=360, margin={"t": 50, "b": 10})
    return fig


def step_duration_bar(steps: list[dict[str, Any]]) -> go.Figure:
    df = pd.DataFrame(steps)
    if df.empty:
        return go.Figure()
    df["label"] = df["order"].astype(str).str.zfill(2) + " " + df["name"]
    fig = px.bar(df, y="label", x="duration_s", color="status", orientation="h",
                 color_discrete_map={"succeeded": "#3b82f6", "failed": "#b42318", "skipped": "#98a2b3"},
                 hover_data=["records", "peak_memory_mb", "attempts"], title="Step durations (s)")
    fig.update_layout(height=420, yaxis={"autorange": "reversed"}, margin={"t": 50, "b": 10})
    return fig


def benchmark_bar(df: pd.DataFrame, benchmark: str) -> go.Figure:
    d = df[df["benchmark"] == benchmark]
    fig = go.Figure(go.Bar(x=d["variant"], y=d["median_s"], marker_color="#3b82f6",
                           error_y={"type": "data", "symmetric": False,
                                    "array": (d["max_s"] - d["median_s"]).tolist(),
                                    "arrayminus": (d["median_s"] - d["min_s"]).tolist()}))
    fig.update_layout(title=f"{benchmark}: median time (whiskers = min/max)", yaxis_title="seconds", height=340,
                      margin={"t": 50, "b": 10})
    return fig


def quality_png(summary: pd.DataFrame, path: Path) -> Path:
    """Static summary chart for the HTML/Markdown reports."""
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    s = summary.set_index("dataset")
    (s["invalid_records"] / s["total_records"].clip(lower=1) * 100).plot.barh(ax=axes[0], color="#b42318")
    axes[0].set_xlabel("% invalid records")
    axes[0].set_title("Invalid records", fontsize=10)
    s[["duplicate_records", "geometry_errors", "flagged_outliers"]].plot.barh(ax=axes[1], logx=True)
    axes[1].set_title("Duplicates, geometry errors, flagged outliers (log)", fontsize=10)
    for a in axes:
        a.tick_params(labelsize=8)
    fig.tight_layout()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=140)
    plt.close(fig)
    return path
