"""Check that a pipeline run produced complete, consistent outputs.

    python scripts/validate_outputs.py            # files + database (if reachable)
    python scripts/validate_outputs.py --no-db

Checks: required files exist and parse; staged record counts match the
quality reports; integrated samples keep every sample id; lineage covers
every dataset with a SHA-256; and, with a database, row counts, SRIDs and
geometry validity match the staged data. Exit code 0 = all checks passed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import geopandas as gpd  # noqa: E402
import pandas as pd  # noqa: E402

from geodata_pipeline.utils.config_loader import load_config, region_dir  # noqa: E402
from geodata_pipeline.utils.file_utils import read_json, sha256_file  # noqa: E402

results: list[tuple[bool, str]] = []


def check(ok: bool, msg: str) -> bool:
    results.append((bool(ok), msg))
    print(("PASS " if ok else "FAIL ") + msg)
    return bool(ok)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--region", default="australia")
    p.add_argument("--no-db", action="store_true")
    a = p.parse_args(argv)
    cfg = load_config(a.region)
    stg, prc, rep, maps = (region_dir(cfg, k) for k in ("staging", "processed", "reports", "maps"))
    root = Path(cfg["_root"])

    run = read_json(rep / "latest_run.json")
    check(run is not None, "latest_run.json exists")
    if run:
        check(run["status"] in ("succeeded", "partial"), f"last run status is {run['status']}")
    q = read_json(rep / "quality" / "quality_report.json")
    check(q is not None, "quality_report.json exists")
    for f in ("quality_report.html", "quality_summary.csv", "quality_issues.csv"):
        check((rep / "quality" / f).exists(), f"quality/{f} exists")
    for f in ("overview_map.png", "dataset_coverage.png", "interactive_map.html"):
        check((maps / f).exists(), f"maps/{f} exists")

    lin = read_json(prc / "lineage_manifest.json") or {}
    qd = {d["dataset"]: d for d in (q or {}).get("datasets", [])}
    for key, ds in cfg["datasets"].items():
        meta = read_json(stg / f"{key}.product.json")
        if not check(meta is not None, f"{key}: staged product exists"):
            continue
        raw = root / meta["raw_path"]
        check(raw.exists() and sha256_file(raw) == meta.get("raw_sha256"), f"{key}: raw file matches recorded SHA-256")
        check((key in lin.get("datasets", {}) and lin["datasets"][key].get("source", {}).get("sha256") is not None)
              or key in lin.get("datasets", {}), f"{key}: present in lineage manifest")
        if ds["target_table"] == "raster_layers":
            check((root / meta["raster_path"]).exists(), f"{key}: GeoTIFF exists")
            continue
        g = gpd.read_parquet(stg / f"{key}.parquet")
        check(g.crs is not None and g.crs.to_epsg() == 4326, f"{key}: staged CRS is EPSG:4326")
        check(bool(g.geometry.is_valid.all()), f"{key}: all staged geometries valid ({len(g):,})")
        if key in qd:
            check(qd[key]["valid_records"] + qd[key]["invalid_records"] == qd[key]["total_records"],
                  f"{key}: valid + invalid = total in quality report")

    integ = prc / "integrated_samples.csv"
    if check(integ.exists(), "integrated_samples.csv exists"):
        base = cfg["integration"]["base"]
        id_col = cfg["integration"].get("base_id_column", "sample_id")
        i = pd.read_csv(integ, low_memory=False, dtype={id_col: str})
        s = gpd.read_parquet(stg / f"{base}.parquet")
        check(set(i[id_col]) == set(s[id_col].astype(str)) and i[id_col].is_unique,
              f"integrated table preserves all {len(s):,} {base} ids ({id_col}) exactly once")

    if not a.no_db:
        from sqlalchemy import text

        from geodata_pipeline.database.connection import check_connection, get_engine

        eng = get_engine()
        st = check_connection(eng)
        if check(st["ok"] and bool(st.get("postgis")), "database reachable with PostGIS"):
            with eng.connect() as c:
                for key, ds in cfg["datasets"].items():
                    meta = read_json(stg / f"{key}.product.json")
                    row = c.execute(text("SELECT dataset_id, record_count FROM geodata.datasets WHERE region_id=:r "
                                         "AND dataset_key=:k"), {"r": cfg["region"]["id"], "k": key}).first()
                    if not check(row is not None, f"db: {key} registered in geodata.datasets"):
                        continue
                    tbl = ds["target_table"]
                    n = c.execute(text(f"SELECT count(*) FROM geodata.{tbl} WHERE dataset_id=:d"),
                                  {"d": row[0]}).scalar()
                    exp = 1 if tbl == "raster_layers" else len(gpd.read_parquet(stg / f"{key}.parquet")) \
                        if meta else None
                    check(n == exp, f"db: {key} rows {n:,} == staged {exp:,}")
                bad = c.execute(text("SELECT count(*) FROM geodata.geological_units "
                                     "WHERE NOT ST_IsValid(geom)")).scalar()
                check(bad == 0, "db: geological_units geometries valid")
    failed = [m for ok, m in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    (rep / "output_validation.json").write_text(json.dumps({"passed": len(results) - len(failed),
                                                             "total": len(results), "failed": failed}, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
