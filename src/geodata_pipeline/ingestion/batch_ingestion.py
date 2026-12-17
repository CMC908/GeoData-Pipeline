"""Batch ingestion of a folder of files.

* Detects each file's format from its content.
* Computes SHA-256 checksums and skips exact duplicate files (same bytes under
  different names) and files already ingested in a previous run (incremental).
* A failure on one file is recorded and the batch continues (recoverable).
* Writes an ingestion log (JSON) with per-file status, format, metadata and errors.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from geodata_pipeline.utils.file_utils import RASTER_FORMATS, detect_format, read_json, sha256_file, write_json
from geodata_pipeline.utils.metadata import extract_metadata, utc_now

log = logging.getLogger("geodata.ingestion")
SUPPORTED = {"csv", "geojson", "gpkg", "shapefile", "zip_shapefile", "parquet"} | RASTER_FORMATS
SKIP_SUFFIXES = (".meta.json", ".shx", ".dbf", ".prj", ".cpg", ".aux.xml", ".ovr")


@dataclass
class FileResult:
    path: str
    status: str  # ingested | duplicate | unchanged | unsupported | failed
    format: str = "unknown"
    sha256: str | None = None
    duplicate_of: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    seconds: float = 0.0


@dataclass
class BatchReport:
    started_utc: str
    files: list[FileResult] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for f in self.files:
            out[f.status] = out.get(f.status, 0) + 1
        return out

    def to_dict(self) -> dict[str, Any]:
        return {"started_utc": self.started_utc, "finished_utc": utc_now(), "counts": self.counts(),
                "files": [asdict(f) for f in self.files]}


def ingest_directory(folder: Path, log_path: Path | None = None, recursive: bool = True,
                     state_path: Path | None = None) -> BatchReport:
    """Inspect and register every supported file under ``folder``."""
    folder = Path(folder)
    report = BatchReport(started_utc=utc_now())
    state: dict[str, str] = read_json(state_path, {}) if state_path else {}
    seen: dict[str, str] = {}
    files = sorted(p for p in (folder.rglob("*") if recursive else folder.glob("*"))
                   if p.is_file() and not p.name.startswith(".") and not p.name.endswith(SKIP_SUFFIXES))
    for path in files:
        t0 = time.perf_counter()
        rel = path.relative_to(folder).as_posix()
        res = FileResult(path=rel, status="failed")
        try:
            res.format = detect_format(path)
            if res.format not in SUPPORTED:
                res.status = "unsupported"
                continue
            res.sha256 = sha256_file(path)
            if res.sha256 in seen:
                res.status, res.duplicate_of = "duplicate", seen[res.sha256]
                continue
            seen[res.sha256] = rel
            if state.get(rel) == res.sha256:
                res.status = "unchanged"
                continue
            res.metadata = extract_metadata(path)
            res.status = "ingested"
            state[rel] = res.sha256
        except Exception as exc:  # noqa: BLE001 - recoverable: record and continue
            res.status, res.error = "failed", f"{type(exc).__name__}: {exc}"
            log.error("Ingestion failed for %s: %s", rel, res.error)
        finally:
            res.seconds = round(time.perf_counter() - t0, 4)
            report.files.append(res)
    if log_path:
        write_json(log_path, report.to_dict())
    if state_path:
        write_json(state_path, state)
    log.info("Batch ingestion of %s: %s", folder, report.counts())
    return report
