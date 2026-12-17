"""Benchmark alternative implementations on the project's real (staged) data.

    python scripts/benchmark_pipeline.py              # all benchmarks, 5 repeats
    python scripts/benchmark_pipeline.py --no-db      # file/raster benchmarks only
    python scripts/benchmark_pipeline.py --repeats 3

Requires a completed pipeline run (staged data in data/staging/<region>/).
Writes outputs/benchmarks/benchmark_results.{csv,json} and performance_report.md.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import warnings  # noqa: E402

import geopandas as gpd  # noqa: E402

# Shapefile field names are limited to 10 characters; the truncation warnings are expected.
warnings.filterwarnings("ignore", message=".*(truncated|laundered).*")
import pandas as pd  # noqa: E402

from geodata_pipeline.monitoring import benchmarking as bm  # noqa: E402
from geodata_pipeline.utils.config_loader import load_config, region_dir, resolve_path  # noqa: E402
from geodata_pipeline.utils.file_utils import write_json  # noqa: E402
from geodata_pipeline.utils.metadata import hardware_info, software_versions, utc_now  # noqa: E402


def speedup(df: pd.DataFrame, bench: str, fast: str, slow: str) -> str:
    d = df[df["benchmark"] == bench].set_index("variant")["median_s"]
    if fast in d and slow in d and d[fast] > 0:
        return f"{d[slow] / d[fast]:.1f}x"
    return "n/a"


def md_table(df: pd.DataFrame, cols: list[str]) -> str:
    cols = [c for c in cols if c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df[cols].iterrows():
        lines.append("| " + " | ".join("" if pd.isna(v) else (f"{v:,}" if isinstance(v, int) else str(v))
                                       for v in r) + " |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--region", default="australia")
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--no-db", action="store_true")
    a = p.parse_args(argv)
    cfg = load_config(a.region)
    staging = region_dir(cfg, "staging")
    processed = region_dir(cfg, "processed")
    out_dir = resolve_path(cfg, "benchmarks")
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    results: list[bm.VariantResult] = []
    notes: list[str] = []

    gravity = gpd.read_parquet(staging / "gravity_stations.parquet")
    geology = gpd.read_parquet(staging / "geology.parquet")
    samples = gpd.read_parquet(processed / "integrated_samples.parquet")

    # 1. CSV: full vs chunked. Input: the real magnetics grid exported once as x,y,value rows.
    import numpy as np
    import rasterio

    mag = processed / "rasters" / "magnetics.tif"
    with rasterio.open(mag) as src:
        arr = src.read(1, masked=True)
        rows, cols = np.nonzero(~np.ma.getmaskarray(arr))
        xs, ys = rasterio.transform.xy(src.transform, rows, cols)
    csv_path = out_dir / "_magnetics_cells.csv"
    pd.DataFrame({"lon": np.round(xs, 6), "lat": np.round(ys, 6), "tmi_rtp_nT": arr.compressed()}) \
        .to_csv(csv_path, index=False)
    print("CSV reading ...", flush=True)
    results += bm.bench_csv_reading(csv_path, a.repeats, chunksize=50_000)
    csv_mb = csv_path.stat().st_size / 1e6
    csv_path.unlink()

    # 2. Vector formats (real geology polygons)
    print(f"Vector formats on {len(geology):,} geology polygons ...", flush=True)
    results += bm.bench_vector_formats(geology, a.repeats)

    # 3. Raster sampling (real magnetics grid, real sample locations)
    print("Raster sampling ...", flush=True)
    results += bm.bench_raster_sampling(mag, samples, a.repeats, "raster_sampling_all_samples")
    local = samples.cx[139.4:139.6, -20.9:-20.7]
    results += bm.bench_raster_sampling(mag, local, a.repeats, "raster_sampling_local_area")

    plans: dict[str, str] = {}
    if not a.no_db:
        from geodata_pipeline.database.connection import check_connection, get_engine

        eng = get_engine(statement_timeout_ms=0)
        st = check_connection(eng)
        if st["ok"] and st.get("postgis"):
            print("Database loading ...", flush=True)
            results += bm.bench_bulk_loading(eng, gravity, {"5k_rows": 5000, f"{len(gravity)//1000}k_rows":
                                                            len(gravity)}, a.repeats)
            print("Spatial index ...", flush=True)
            results += bm.bench_spatial_index(eng, a.repeats)
            plans = bm.explain_plans(eng)
        else:
            notes.append(f"Database benchmarks not run: {st.get('error') or 'PostGIS not available'}")
    else:
        notes.append("Database benchmarks not run (--no-db).")

    df = bm.results_frame(results)
    hw, sw = hardware_info(), software_versions()
    df.to_csv(out_dir / "benchmark_results.csv", index=False)
    write_json(out_dir / "benchmark_results.json", {"generated_utc": utc_now(), "hardware": hw, "software": sw,
                                                    "repeats": a.repeats, "results": df.to_dict("records"),
                                                    "query_plans": plans, "notes": notes,
                                                    "csv_benchmark_file_mb": round(csv_mb, 1)})
    cols = ["variant", "records", "median_s", "iqr_s", "min_s", "max_s", "cv_pct", "records_per_s",
            "peak_mem_increase_mb"]
    sections = []
    for bench, g in df.groupby("benchmark", sort=False):
        extra = [c for c in ("file_mb", "identical_results") if c in g.columns and g[c].notna().any()]
        sections.append(f"### {bench}\n\n{md_table(g, cols + extra)}\n")
    findings = []
    for bench in [b for b in df["benchmark"].unique() if b.startswith("db_loading")]:
        g = df[df["benchmark"] == bench].set_index("variant")
        if set(g.index) == {"COPY"}:
            r = g.loc["COPY"]
            findings.append(f"- **{bench}**: COPY only, {int(r['records']):,} rows in {r['median_s']:.2f} s median "
                            f"({r['records_per_s']:,.0f} rows/s); the row-by-row baselines are skipped above "
                            "20,000 rows to keep the run bounded.")
            continue
        findings.append(f"- **{bench}**: COPY vs row-by-row INSERT {speedup(df, bench, 'COPY', 'row-by-row INSERT')}"
                        f"; COPY vs executemany {speedup(df, bench, 'COPY', 'executemany')} faster (median).")
    for bench in ("query_samples_within_500m_of_faults", "query_geology_in_bbox"):
        if bench in set(df["benchmark"]):
            findings.append(f"- **{bench}**: GiST index "
                            f"{speedup(df, bench, 'GiST index', 'no index (sequential scan)')} faster than a "
                            "sequential scan; both return the same count.")
    for rb in ("raster_sampling_all_samples", "raster_sampling_local_area"):
        n = int(df[df.benchmark == rb]["records"].iloc[0])
        findings.append(f"- **{rb}** ({n:,} points): windowed read is "
                        f"{speedup(df, rb, 'windowed read', 'full-band read')} the speed of a full-band read "
                        f"(values above 1x mean faster); results identical: "
                        f"{bool(df[df.benchmark == rb]['identical_results'].all())}.")
    rd = df[df.benchmark == "vector_read"].sort_values("median_s")
    findings.append("- **vector formats** (read, fastest first): " + ", ".join(
        f"{r.variant} {r.median_s:.3f} s / {r.file_mb} MB" for r in rd.itertuples()))
    cr = df[df.benchmark == "csv_reading"].set_index("variant")
    findings.append(f"- **csv_reading** ({csv_mb:.1f} MB file): "
                    + ", ".join(f"{v} {r.median_s:.3f} s (memory increase {r.peak_mem_increase_mb} MB)"
                                for v, r in cr.iterrows()))
    report = f"""# Performance report

Generated {utc_now()} by `scripts/benchmark_pipeline.py` in {time.perf_counter() - t0:.0f} s.
Every variant was run **{a.repeats} times after one untimed warm-up**; the tables give the
median, inter-quartile range (IQR), min, max and coefficient of variation (CV) of wall time.
"Memory increase" is the median rise in the process's resident memory (RSS, sampled every
50 ms) above its level when the run started - an approximation; short runs may be under-sampled.
All inputs are the project's real staged data for **{cfg['region']['name']}**.
Database benchmarks run inside transactions that are rolled back.

## Environment

| item | value |
|---|---|
| platform | {hw['platform']} |
| CPU | {hw['processor']} ({hw['cpu_count_physical']} physical / {hw['cpu_count_logical']} logical cores) |
| memory | {hw['memory_total_gb']} GB |
| Python | {sw.get('python')} |
| GeoPandas / Shapely / pyogrio | {sw.get('geopandas')} / {sw.get('shapely')} / {sw.get('pyogrio')} |
| rasterio / GDAL | {sw.get('rasterio')} / {sw.get('gdal')} |
| pandas / NumPy | {sw.get('pandas')} / {sw.get('numpy')} |
| psycopg / SQLAlchemy | {sw.get('psycopg')} / {sw.get('sqlalchemy')} |

## Findings

{chr(10).join(findings)}

{chr(10).join('- ' + n for n in notes)}

## Results

{chr(10).join(sections)}
## Query plan (indexed)

```
{plans.get('samples_within_faults', 'not run')}
```

## Limitations

- Single machine, single run of {a.repeats} repeats; timings vary with background load (see CV column).
- The no-index query variant uses fewer repeats (at most 3) because it is slow.
- Row-by-row and executemany baselines are limited to at most 20,000 rows to keep run time bounded.
- Results describe this dataset size; relative differences grow or shrink with data volume.
"""
    (out_dir / "performance_report.md").write_text(report, encoding="utf-8")
    print(df[["benchmark", "variant", "records", "median_s", "iqr_s", "peak_mem_increase_mb"]].to_string(index=False))
    print(f"\nWrote {out_dir / 'performance_report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
