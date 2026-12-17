"""Download (or refresh) the real source datasets for a region into data/raw/<region>/.

    python scripts/download_datasets.py                    # all datasets, skip unchanged
    python scripts/download_datasets.py --datasets geology faults
    python scripts/download_datasets.py --force            # re-download everything
    python scripts/download_datasets.py --list             # show sources and cache status

Downloads use retries with exponential backoff, timeouts and content checks;
each file gets a .meta.json sidecar (URL, time, SHA-256, size, HTTP validators).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from geodata_pipeline.monitoring.execution_logger import setup_logging  # noqa: E402
from geodata_pipeline.pipelines.base import acquire, new_context, raw_path_for  # noqa: E402
from geodata_pipeline.utils.config_loader import load_config, region_dir  # noqa: E402
from geodata_pipeline.utils.file_utils import human_bytes  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--region", default="australia")
    p.add_argument("--datasets", nargs="*")
    p.add_argument("--force", action="store_true")
    p.add_argument("--list", action="store_true")
    a = p.parse_args(argv)
    cfg = load_config(a.region)
    setup_logging(region_dir(cfg, "logs"), name="download")
    ctx = new_context(cfg, "download", force_download=a.force)
    keys = a.datasets or list(cfg["datasets"])
    failed = []
    for key in keys:
        ds = cfg["datasets"][key]
        raw = raw_path_for(ctx, key, ds)
        if a.list:
            state = f"cached {human_bytes(raw.stat().st_size)}" if raw.exists() else "not downloaded"
            print(f"{key:24s} {ds['kind']:15s} {state:22s} {ds['provider']} | {ds['licence']}\n{'':24s} {ds['url']}")
            continue
        try:
            path, meta = acquire(ctx, key)
            print(f"{key:24s} {'cached' if meta.get('cached') else 'downloaded':10s} "
                  f"{human_bytes(path.stat().st_size):>10s}  {path.relative_to(ROOT)}")
        except Exception as exc:  # noqa: BLE001 - report and continue with the other datasets
            failed.append(key)
            print(f"{key:24s} FAILED     {type(exc).__name__}: {exc}")
    if not a.list:
        ctx.lineage.save()
    if failed:
        print(f"\n{len(failed)} dataset(s) failed: {', '.join(failed)}. Re-run to retry; cached files are kept.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
