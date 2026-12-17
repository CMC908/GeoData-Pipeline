"""Schema and data-type validation with Pandera.

One schema per standard target table. Schemas run on the *mapped* records
(after ``apply_field_map``) with ``lazy=True`` so every failure is collected
rather than stopping at the first. Range checks on physical measurements are
reported as warnings: an implausible value is flagged, not rejected.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

try:  # pandera >= 0.24 namespaces the pandas API
    import pandera.pandas as pa
except ImportError:  # pragma: no cover
    import pandera as pa  # type: ignore[no-redef]

from geodata_pipeline.validation.quality_checks import Issue, QualityReport

_str = pa.Column(object, nullable=True, required=False)


def _schema(columns: dict[str, pa.Column]) -> pa.DataFrameSchema:
    return pa.DataFrameSchema(columns, strict=False, coerce=False)


SCHEMAS: dict[str, pa.DataFrameSchema] = {
    "geological_units": _schema({
        "source_feature_id": pa.Column(nullable=False),
        "unit_name": pa.Column(object, nullable=False),
    }),
    "geological_structures": _schema({
        "source_feature_id": pa.Column(nullable=False),
    }),
    "mineral_occurrences": _schema({
        "source_site_id": pa.Column(nullable=False),
        "main_commodity": pa.Column(object, nullable=True, required=False,
                                    checks=pa.Check.str_length(max_value=10, ignore_na=True)),
    }),
    "geochemical_samples": _schema({
        "sample_id": pa.Column(object, nullable=False),
        "top_depth_m": pa.Column(float, nullable=True, required=False, coerce=True,
                                 checks=pa.Check.ge(0, ignore_na=True)),
        "base_depth_m": pa.Column(float, nullable=True, required=False, coerce=True,
                                  checks=pa.Check.ge(0, ignore_na=True)),
    }),
    "geophysical_measurements": _schema({
        "station_id": pa.Column(nullable=False),
        "elevation_m": pa.Column(float, nullable=True, required=False, coerce=True,
                                 checks=pa.Check.in_range(-500, 9000, ignore_na=True)),
    }),
    "geographic_boundaries": _schema({
        "name": pa.Column(object, nullable=False),
    }),
}

# Plausible physical ranges: values outside are flagged (warning), never removed.
PLAUSIBLE_RANGES: dict[str, tuple[float, float]] = {
    "bouguer": (-3000.0, 3000.0),          # um/s2 (= 0.1 mGal)
    "geoid_free_air": (-3000.0, 3000.0),   # um/s2
    "observed_g": (9.76e6, 9.84e6),        # um/s2 (~ 976-984 Gal)
}


def validate_schema(df: pd.DataFrame, table: str, report: QualityReport) -> pd.DataFrame:
    """Run the Pandera schema for ``table``; record failures as issues. Returns ``df`` unchanged."""
    schema = SCHEMAS.get(table)
    if schema is None:
        return df
    frame = df.drop(columns=[c for c in ("geometry", "attributes") if c in df.columns])
    try:
        schema.validate(frame, lazy=True)
    except pa.errors.SchemaErrors as err:
        fc = err.failure_cases
        for (col, check), grp in fc.groupby(["column", "check"], dropna=False):
            idx = pd.to_numeric(grp["index"], errors="coerce").dropna().astype(int)
            severity = "error" if ("nullable" in str(check) or "not_nullable" in str(check)) else "warning"
            report.add(Issue("schema", severity, len(grp), f"{col}: failed {check}",
                             None if pd.isna(col) else str(col),
                             [str(v) for v in grp["failure_case"].head(5)]),
                       index=idx, invalid=severity == "error")
    return df


def validate_ranges(df: pd.DataFrame, report: QualityReport, ranges: dict[str, tuple[float, float]] | None = None,
                    ) -> None:
    for col, (lo, hi) in (ranges or PLAUSIBLE_RANGES).items():
        if col not in df.columns:
            continue
        v = pd.to_numeric(df[col], errors="coerce")
        bad = v.notna() & ((v < lo) | (v > hi))
        report.add(Issue("implausible_value", "warning", int(bad.sum()),
                         f"{col} outside plausible range [{lo}, {hi}] (flagged for review)", col,
                         v[bad].head(5).tolist()), index=df.index[bad])


def describe_schemas() -> dict[str, Any]:
    return {t: list(s.columns) for t, s in SCHEMAS.items()}
