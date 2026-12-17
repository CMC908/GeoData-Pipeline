"""Run the GeoData Pipeline.

Examples
--------
    python scripts/run_pipeline.py                         # full master pipeline, Mount Isa
    python scripts/run_pipeline.py --no-db                 # everything except the database steps
    python scripts/run_pipeline.py --pipeline geochemical  # one domain pipeline (+ DB, reports, maps)
    python scripts/run_pipeline.py --resume                # continue a failed run
    python scripts/run_pipeline.py --offline               # use only cached raw files
    python scripts/run_pipeline.py --full                  # reprocess all datasets (no staged reuse)
    python scripts/run_pipeline.py --every 24h             # simple scheduler (Ctrl+C to stop)
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from geodata_pipeline.monitoring.execution_logger import setup_logging  # noqa: E402
from geodata_pipeline.pipelines.master_pipeline import PIPELINES, STEPS, run_master, summary_table  # noqa: E402
from geodata_pipeline.utils.config_loader import load_config, region_dir  # noqa: E402


def parse_interval(s: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd])", s.strip())
    if not m:
        raise argparse.ArgumentTypeError("interval like 30m, 6h or 1d")
    return float(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--region", default="australia")
    p.add_argument("--pipeline", default="master", choices=["master", *PIPELINES])
    p.add_argument("--datasets", nargs="*", help="limit to these dataset keys")
    p.add_argument("--steps", nargs="*", choices=[s.name for s in STEPS], help="run only these steps")
    p.add_argument("--no-db", action="store_true", help="skip the PostGIS steps")
    p.add_argument("--resume", action="store_true", help="resume the last failed run")
    p.add_argument("--force-download", action="store_true")
    p.add_argument("--force-load", action="store_true", help="reload database tables even if unchanged")
    p.add_argument("--offline", action="store_true", help="use cached raw files only (no network)")
    p.add_argument("--full", action="store_true", help="reprocess every dataset (ignore reusable staged products)")
    p.add_argument("--every", type=parse_interval, help="repeat at this interval (e.g. 24h)")
    a = p.parse_args(argv)
    cfg = load_config(a.region, {"pipeline": {"incremental": False}} if a.full else None)
    setup_logging(region_dir(cfg, "logs"))
    while True:
        result = run_master(cfg, use_db=not a.no_db, resume=a.resume, force_download=a.force_download,
                            force_load=a.force_load, offline=a.offline, only_datasets=a.datasets,
                            only_steps=a.steps, pipeline=a.pipeline)
        print("\n" + summary_table(result))
        print(f"\nRun {result.run_id} -> {result.status}" + (f" ({result.error})" if result.error else ""))
        if not a.every:
            return 0 if result.status in ("succeeded", "partial") else 1
        print(f"Next run in {a.every / 3600:.2f} h (Ctrl+C to stop)")
        time.sleep(a.every)
        a.resume = False


if __name__ == "__main__":
    sys.exit(main())
