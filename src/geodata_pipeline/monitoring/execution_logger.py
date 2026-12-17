"""Structured execution logging.

Console: human-readable lines. File: JSON Lines (one object per event) with
timestamp, level, logger, run id, step and message - machine-parsable for
the dashboard and for auditing.
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_run_id: ContextVar[str | None] = ContextVar("run_id", default=None)
_step: ContextVar[str | None] = ContextVar("step", default=None)


def set_context(run_id: str | None = None, step: str | None = None) -> None:
    if run_id is not None:
        _run_id.set(run_id)
    _step.set(step)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        obj: dict[str, Any] = {"ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
                               "level": record.levelname, "logger": record.name, "run_id": _run_id.get(),
                               "step": _step.get(), "message": record.getMessage()}
        if record.exc_info:
            obj["exception"] = self.formatException(record.exc_info)
        extra = getattr(record, "data", None)
        if extra:
            obj["data"] = extra
        return json.dumps(obj, default=str)


class _ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = (_run_id.get() or "-")[:8]
        record.step = _step.get() or "-"
        return True


def setup_logging(log_dir: Path | None = None, level: int = logging.INFO, name: str = "pipeline") -> Path | None:
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        if getattr(h, "_geodata", False):
            root.removeHandler(h)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s [%(run_id)s|%(step)s] %(name)s: %(message)s",
                                           "%H:%M:%S"))
    console.addFilter(_ContextFilter())
    console._geodata = True  # type: ignore[attr-defined]
    root.addHandler(console)
    path = None
    if log_dir:
        log_dir.mkdir(parents=True, exist_ok=True)
        path = log_dir / f"{name}.jsonl"
        fh = logging.FileHandler(path, encoding="utf-8")
        fh.setFormatter(JsonFormatter())
        fh._geodata = True  # type: ignore[attr-defined]
        root.addHandler(fh)
    for noisy in ("urllib3", "fiona", "rasterio", "pyogrio", "matplotlib", "PIL", "numexpr"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return path


def read_jsonl(path: Path, run_id: str | None = None, limit: int | None = None) -> list[dict[str, Any]]:
    if not Path(path).exists():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if run_id is None or obj.get("run_id") == run_id:
                out.append(obj)
    return out[-limit:] if limit else out
