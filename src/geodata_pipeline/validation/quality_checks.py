"""Data-quality checks and the per-dataset quality report.

Principles
----------
* Raw data are never modified here: checks return *flags* and *issues*.
* Scientific outliers (e.g. geochemical anomalies) are flagged for review,
  never removed - an anomalous Cu value may be the most important record.
* Every report states total, valid and invalid records, missing values,
  duplicates, geometry errors, CRS problems and warnings.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd


@dataclass
class Issue:
    check: str
    severity: str  # error | warning | info
    count: int
    message: str
    column: str | None = None
    examples: list[Any] = field(default_factory=list)


@dataclass
class QualityReport:
    dataset: str
    total_records: int
    issues: list[Issue] = field(default_factory=list)
    missing_values: dict[str, int] = field(default_factory=dict)
    duplicate_records: int = 0
    geometry_errors: int = 0
    crs_problems: list[str] = field(default_factory=list)
    flagged_outliers: int = 0
    invalid_index: set[int] = field(default_factory=set)
    flags: dict[int, list[str]] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    # -------------------------------------------------------------- helpers
    def add(self, issue: Issue, index: Any = None, invalid: bool = False) -> None:
        if issue.count <= 0:
            return
        self.issues.append(issue)
        if index is not None:
            for i in index:
                self.flags.setdefault(int(i), []).append(issue.check)
                if invalid:
                    self.invalid_index.add(int(i))

    @property
    def invalid_records(self) -> int:
        return len(self.invalid_index)

    @property
    def valid_records(self) -> int:
        return self.total_records - self.invalid_records

    @property
    def warnings(self) -> list[str]:
        return [f"{i.check}: {i.message}" for i in self.issues if i.severity == "warning"]

    @property
    def errors(self) -> list[str]:
        return [f"{i.check}: {i.message}" for i in self.issues if i.severity == "error"]

    def summary(self) -> dict[str, Any]:
        return {"dataset": self.dataset, "total_records": self.total_records, "valid_records": self.valid_records,
                "invalid_records": self.invalid_records,
                "missing_values_total": int(sum(self.missing_values.values())),
                "duplicate_records": self.duplicate_records, "geometry_errors": self.geometry_errors,
                "crs_problems": len(self.crs_problems), "flagged_outliers": self.flagged_outliers,
                "warnings": len(self.warnings), "errors": len(self.errors)}

    def to_dict(self) -> dict[str, Any]:
        return {**self.summary(), "missing_values": self.missing_values, "crs_problem_details": self.crs_problems,
                "warning_messages": self.warnings, "error_messages": self.errors,
                "issues": [asdict(i) for i in self.issues], "extra": self.extra}

    def flags_frame(self, ids: pd.Series | None = None) -> pd.DataFrame:
        rows = [{"record_index": i, "flags": ";".join(sorted(set(f))), "invalid": i in self.invalid_index}
                for i, f in sorted(self.flags.items())]
        df = pd.DataFrame(rows, columns=["record_index", "flags", "invalid"])
        if ids is not None and len(df):
            df.insert(1, "record_id", ids.reindex(df["record_index"]).to_numpy())
        return df


# --------------------------------------------------------------------------- #
# Individual checks
# --------------------------------------------------------------------------- #
def missing_values(df: pd.DataFrame, columns: list[str] | None = None) -> dict[str, int]:
    cols = [c for c in (columns or df.columns) if c in df.columns and c not in ("geometry", "attributes")]
    out = {}
    for c in cols:
        s = df[c]
        n = int(s.isna().sum() + (s.astype(str).str.strip() == "").sum() if s.dtype == object else s.isna().sum())
        out[c] = n
    return out


def check_required(df: pd.DataFrame, required: list[str], report: QualityReport) -> None:
    for c in required:
        if c not in df.columns:
            report.add(Issue("required_field", "error", len(df), f"required field '{c}' is absent", c),
                       index=df.index, invalid=True)
            continue
        s = df[c]
        bad = s.isna() | (s.astype(str).str.strip() == "")
        report.add(Issue("required_field", "error", int(bad.sum()), f"'{c}' is null or empty in {int(bad.sum())} "
                         "records", c), index=df.index[bad], invalid=True)


def duplicate_ids(df: pd.DataFrame, id_col: str) -> pd.Series:
    """Boolean mask of records whose identifier occurs more than once (all copies after the first)."""
    if id_col not in df.columns:
        return pd.Series(False, index=df.index)
    s = df[id_col]
    return s.notna() & s.duplicated(keep="first")


def duplicate_rows(df: pd.DataFrame) -> pd.Series:
    """Exact duplicates across every attribute and the geometry (WKB)."""
    cols = [c for c in df.columns if c not in ("attributes",)]
    key = pd.DataFrame({c: df[c] for c in cols if c != "geometry"}, index=df.index)
    if "geometry" in df.columns:
        key["_geom_wkb"] = df.geometry.to_wkb(hex=True)
    return key.astype(str).duplicated(keep="first")


def mad_outliers(values: pd.Series, threshold: float = 3.5, log: bool = True) -> pd.Series:
    """Robust outlier flags (modified z-score, Iglewicz & Hoaglin 1993).

    Geochemical concentrations are positively skewed, so the score is computed
    on log10 values by default (non-positive values are ignored). Returns a
    boolean mask; nothing is removed.
    """
    v = pd.to_numeric(values, errors="coerce")
    if log:
        v = v.where(v > 0)
        v = np.log10(v)
    med = v.median()
    mad = (v - med).abs().median()
    if not np.isfinite(mad) or mad == 0:
        return pd.Series(False, index=values.index)
    z = 0.6745 * (v - med) / mad
    return (z.abs() > threshold).fillna(False)


def referential_integrity(child: pd.Series, parent_keys: set[Any]) -> pd.Series:
    """Mask of non-null child keys that do not exist in the parent key set."""
    return child.notna() & ~child.isin(parent_keys)


def numeric_parse_errors(s: pd.Series) -> pd.Series:
    """Values present but not parseable as numbers (e.g. '<5', 'n.d.')."""
    num = pd.to_numeric(s, errors="coerce")
    return s.notna() & (s.astype(str).str.strip() != "") & num.isna()


# --------------------------------------------------------------------------- #
# Report export
# --------------------------------------------------------------------------- #
HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Data quality report - {{ title }}</title>
<style>
body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:2rem;color:#1f2933;max-width:1100px}
h1{font-size:1.5rem} h2{font-size:1.15rem;margin-top:2rem;border-bottom:1px solid #d9e2ec;padding-bottom:.3rem}
table{border-collapse:collapse;width:100%;font-size:.88rem;margin:.5rem 0}
th,td{border:1px solid #d9e2ec;padding:.35rem .5rem;text-align:left;vertical-align:top}
th{background:#f0f4f8} td.n{text-align:right;font-variant-numeric:tabular-nums}
.error{color:#b42318;font-weight:600}.warning{color:#b54708}.info{color:#475467}
.note{background:#f0f4f8;padding:.6rem .8rem;border-left:3px solid #627d98;font-size:.9rem}
</style></head><body>
<h1>Data quality report - {{ title }}</h1>
<p>Generated {{ generated }} · run {{ run_id }}</p>
<p class="note">Records are never deleted by validation. Outliers are <b>flagged for review</b>: geochemical
anomalies can be scientifically important. "Invalid" records fail a required-field, coordinate or geometry check.</p>
<h2>Summary</h2>
<table><tr><th>Dataset</th><th>Total</th><th>Valid</th><th>Invalid</th><th>Missing values</th><th>Duplicates</th>
<th>Geometry errors</th><th>CRS problems</th><th>Flagged outliers</th><th>Warnings</th></tr>
{% for r in reports %}<tr><td>{{ r.dataset }}</td><td class="n">{{ r.total_records }}</td>
<td class="n">{{ r.valid_records }}</td><td class="n">{{ r.invalid_records }}</td>
<td class="n">{{ r.missing_values_total }}</td><td class="n">{{ r.duplicate_records }}</td>
<td class="n">{{ r.geometry_errors }}</td><td class="n">{{ r.crs_problems }}</td>
<td class="n">{{ r.flagged_outliers }}</td><td class="n">{{ r.warnings }}</td></tr>{% endfor %}
</table>
{% for d in details %}
<h2>{{ d.dataset }}</h2>
{% if d.crs_problem_details %}<p class="warning">CRS: {{ d.crs_problem_details|join('; ') }}</p>{% endif %}
<table><tr><th>Check</th><th>Severity</th><th>Column</th><th>Count</th><th>Message</th><th>Examples</th></tr>
{% for i in d.issues %}<tr><td>{{ i.check }}</td><td class="{{ i.severity }}">{{ i.severity }}</td>
<td>{{ i.column or '' }}</td><td class="n">{{ i.count }}</td><td>{{ i.message }}</td>
<td>{{ i.examples[:5]|join(', ') }}</td></tr>{% else %}<tr><td colspan="6">No issues found.</td></tr>{% endfor %}
</table>
<details><summary>Missing values per field</summary><table><tr><th>Field</th><th>Missing</th></tr>
{% for k, v in d.missing_values.items() %}<tr><td>{{ k }}</td><td class="n">{{ v }}</td></tr>{% endfor %}
</table></details>
{% endfor %}
</body></html>"""


def render_html(reports: list[QualityReport], title: str, generated: str, run_id: str) -> str:
    from jinja2 import Environment, select_autoescape

    env = Environment(autoescape=select_autoescape(default=True))
    return env.from_string(HTML_TEMPLATE).render(
        title=title, generated=generated, run_id=run_id, reports=[r.summary() for r in reports],
        details=[r.to_dict() for r in reports])
