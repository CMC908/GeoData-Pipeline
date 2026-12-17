"""Build GeoData_Pipeline_Complete.zip and verify it.

    python scripts/package_project.py                 # zip next to the project folder + verify
    python scripts/package_project.py --out dist/     # choose the output folder
    python scripts/package_project.py --no-raw       # leave out data/raw (users re-download)
    python scripts/package_project.py --run-tests     # also run the unit tests from the extracted copy

Excluded: virtual environments, caches, git metadata, .env and other
credential files, local launcher settings, and temporary files. A
PACKAGE_MANIFEST.json (path, size, SHA-256 of every file) is added; after
writing, the zip is extracted to a temporary folder and every file is checked
against the manifest.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "GeoData_Pipeline_Complete"
TOP = "GeoData-Pipeline"

EXCLUDE_DIRS = {".venv", "venv", "env", ".git", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
                ".ipynb_checkpoints", ".claude", ".idea", ".vscode", "node_modules", "dist", "build", ".tox",
                "htmlcov", ".eggs"}
EXCLUDE_FILES = [".env", ".env.*", "*.pyc", "*.pyo", ".DS_Store", "*.egg-info", "*.tmp", "*.part", ".coverage",
                 "coverage.xml", "database.yaml", "*.pem", "*.key", "credentials*", "secrets*", "*.zip"]
KEEP_FILES = {".env.example", "database.yaml.example"}


def excluded(rel: Path, no_raw: bool) -> bool:
    parts = rel.parts
    if any(p in EXCLUDE_DIRS or p.endswith(".egg-info") for p in parts[:-1]):
        return True
    if no_raw and parts[:2] == ("data", "raw") and rel.name != ".gitkeep":
        return True
    if rel.name in KEEP_FILES:
        return False
    return any(fnmatch.fnmatch(rel.name, pat) for pat in EXCLUDE_FILES)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(no_raw: bool) -> list[Path]:
    files = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        d = Path(dirpath)
        dirnames[:] = sorted(n for n in dirnames if n not in EXCLUDE_DIRS)
        for fn in sorted(filenames):
            rel = (d / fn).relative_to(ROOT)
            if not excluded(rel, no_raw):
                files.append(rel)
    return files


def build(out_dir: Path, no_raw: bool) -> tuple[Path, dict]:
    files = collect(no_raw)
    manifest = {"name": NAME, "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "includes_raw_data": not no_raw, "files": []}
    for rel in files:
        p = ROOT / rel
        manifest["files"].append({"path": rel.as_posix(), "bytes": p.stat().st_size, "sha256": sha256(p)})
    out_dir.mkdir(parents=True, exist_ok=True)
    zpath = out_dir / f"{NAME}.zip"
    tmp = zpath.with_suffix(".zip.part")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for rel in files:
            z.write(ROOT / rel, f"{TOP}/{rel.as_posix()}")
        z.writestr(f"{TOP}/PACKAGE_MANIFEST.json", json.dumps(manifest, indent=1))
    tmp.replace(zpath)
    return zpath, manifest


def verify(zpath: Path, manifest: dict, run_tests: bool) -> bool:
    ok = True
    with tempfile.TemporaryDirectory() as td:
        with zipfile.ZipFile(zpath) as z:
            bad = z.testzip()
            if bad:
                print(f"FAIL corrupt member: {bad}")
                return False
            names = z.namelist()
            for n in names:  # refuse unsafe paths
                if n.startswith("/") or ".." in Path(n).parts:
                    print(f"FAIL unsafe path in zip: {n}")
                    return False
            z.extractall(td)
        base = Path(td) / TOP
        for f in manifest["files"]:
            p = base / f["path"]
            if not p.exists() or p.stat().st_size != f["bytes"] or sha256(p) != f["sha256"]:
                print(f"FAIL {f['path']} missing or different after extraction")
                ok = False
        leaked = [n for n in names if any(f"/{d}/" in f"/{n}" for d in (".venv", "__pycache__", ".git"))
                  or Path(n).name == ".env"]
        if leaked:
            print(f"FAIL excluded content present: {leaked[:5]}")
            ok = False
        for req in ("README.md", "START_HERE.md", "app.py", "requirements.txt", "config/australia.yaml",
                    "sql/schema.sql", "scripts/run_pipeline.py"):
            if not (base / req).exists():
                print(f"FAIL required file missing: {req}")
                ok = False
        abs_hits = []
        for f in manifest["files"]:
            if f["path"].endswith((".py", ".yaml", ".md", ".sh", ".ps1", ".bat", ".toml", ".yml", ".ipynb",
                                   ".json", ".jsonl", ".html", ".txt", ".sql")):
                txt = (base / f["path"]).read_text(encoding="utf-8", errors="ignore")
                home_markers = ["/" + "Users" + "/", "/" + "home" + "/", "C:" + "\\" + "Users"]
                if str(ROOT.parent) in txt or any(m in txt for m in home_markers):
                    abs_hits.append(f["path"])
        if abs_hits:
            print(f"FAIL absolute local paths found in: {abs_hits}")
            ok = False
        if run_tests and ok:
            print("Running unit tests from the extracted copy ...")
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/unit"],
                               cwd=base, capture_output=True, text=True)
            print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-500:])
            ok &= r.returncode == 0
    print(f"{'PASS' if ok else 'FAIL'} verification of {len(manifest['files'])} files")
    return ok


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=ROOT.parent)
    p.add_argument("--no-raw", action="store_true")
    p.add_argument("--run-tests", action="store_true")
    a = p.parse_args(argv)
    zpath, manifest = build(a.out, a.no_raw)
    total = sum(f["bytes"] for f in manifest["files"])
    print(f"Wrote {zpath} ({zpath.stat().st_size / 1e6:.1f} MB compressed, {len(manifest['files'])} files, "
          f"{total / 1e6:.1f} MB uncompressed)")
    print(f"SHA-256 {sha256(zpath)}")
    return 0 if verify(zpath, manifest, a.run_tests) else 1


if __name__ == "__main__":
    sys.exit(main())
