"""Export data-quality reports as JSON, CSV and HTML."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from geodata_pipeline.utils.file_utils import ensure_dir, write_json
from geodata_pipeline.utils.metadata import utc_now
from geodata_pipeline.validation.quality_checks import QualityReport, render_html


def export_reports(reports: list[QualityReport], out_dir: Path, title: str, run_id: str,
                   flags: dict[str, pd.DataFrame] | None = None) -> dict[str, Path]:
    """Write ``quality_report.json``, ``quality_summary.csv``, ``quality_issues.csv``,
    ``quality_report.html`` and per-dataset record flags (``flags_<dataset>.csv``)."""
    out_dir = ensure_dir(out_dir)
    generated = utc_now()
    paths = {
        "json": write_json(out_dir / "quality_report.json", {"title": title, "generated_utc": generated,
                                                              "run_id": run_id,
                                                              "datasets": [r.to_dict() for r in reports]}),
        "csv": out_dir / "quality_summary.csv",
        "issues_csv": out_dir / "quality_issues.csv",
        "html": out_dir / "quality_report.html",
    }
    pd.DataFrame([r.summary() for r in reports]).to_csv(paths["csv"], index=False)
    issues = [{"dataset": r.dataset, **{k: v for k, v in i.__dict__.items() if k != "examples"},
               "examples": "; ".join(map(str, i.examples[:5]))} for r in reports for i in r.issues]
    pd.DataFrame(issues, columns=["dataset", "check", "severity", "count", "message", "column", "examples"]).to_csv(
        paths["issues_csv"], index=False)
    paths["html"].write_text(render_html(reports, title, generated, run_id), encoding="utf-8")
    for key, df in (flags or {}).items():
        p = out_dir / f"flags_{key}.csv"
        df.to_csv(p, index=False)
        paths[f"flags_{key}"] = p
    return paths
