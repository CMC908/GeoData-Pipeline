"""A small, tested orchestration layer (chosen over Prefect - see docs/architecture.md).

* Ordered steps; each step is retried with exponential backoff.
* Per-step wall time, CPU time, peak memory (RSS) and record counts.
* A checkpoint file records completed steps so a failed run can be resumed
  (``resume=True`` skips steps that already succeeded for that run).
* A failure stops the run; later steps are recorded as ``skipped``.
"""

from __future__ import annotations

import logging
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from geodata_pipeline.monitoring.execution_logger import set_context
from geodata_pipeline.monitoring.pipeline_metrics import measure
from geodata_pipeline.utils.file_utils import read_json, write_json
from geodata_pipeline.utils.metadata import utc_now

log = logging.getLogger("geodata.orchestrator")


class StepSkipped(Exception):  # noqa: N818 - control-flow signal, not an error
    """Raised by a step that decides it does not apply (e.g. database disabled)."""


@dataclass
class Step:
    order: int
    name: str
    func: Callable[[Any], int | None]
    description: str = ""
    retries: int | None = None  # None -> orchestrator default


@dataclass
class StepResult:
    order: int
    name: str
    status: str = "pending"  # succeeded | failed | skipped
    attempts: int = 0
    started_utc: str | None = None
    finished_utc: str | None = None
    duration_s: float | None = None
    cpu_s: float | None = None
    peak_memory_mb: float | None = None
    records: int | None = None
    message: str | None = None


@dataclass
class RunResult:
    run_id: str
    pipeline: str
    region_id: str
    status: str
    started_utc: str
    finished_utc: str | None = None
    steps: list[StepResult] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {**{k: v for k, v in asdict(self).items() if k != "steps"},
                "steps": [asdict(s) for s in self.steps]}


class Orchestrator:
    def __init__(self, steps: list[Step], checkpoint_path: Path, max_retries: int = 2, backoff_s: float = 2.0,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.steps = sorted(steps, key=lambda s: s.order)
        self.checkpoint_path = Path(checkpoint_path)
        self.max_retries = max_retries
        self.backoff_s = backoff_s
        self._sleep = sleep

    def _checkpoint(self, result: RunResult) -> None:
        write_json(self.checkpoint_path, result.to_dict())

    def last_checkpoint(self) -> dict[str, Any] | None:
        return read_json(self.checkpoint_path)

    def run(self, ctx: Any, pipeline: str, region_id: str, run_id: str | None = None, resume: bool = False,
            only: list[str] | None = None) -> RunResult:
        done: set[str] = set()
        if resume:
            prev = self.last_checkpoint()
            if prev and prev.get("status") in ("failed", "running"):
                run_id = prev["run_id"]
                done = {s["name"] for s in prev["steps"] if s["status"] == "succeeded"}
                log.info("Resuming run %s; skipping %d completed steps", run_id, len(done))
        run_id = run_id or uuid.uuid4().hex
        if hasattr(ctx, "run_id"):
            ctx.run_id = run_id
        if hasattr(getattr(ctx, "lineage", None), "set_run_id"):
            ctx.lineage.set_run_id(run_id)
        result = RunResult(run_id, pipeline, region_id, "running", utc_now())
        set_context(run_id=run_id)
        failed = False
        for step in self.steps:
            sr = StepResult(step.order, step.name)
            result.steps.append(sr)
            if failed or (only and step.name not in only):
                sr.status, sr.message = "skipped", ("previous step failed" if failed else "not selected")
                continue
            if step.name in done and getattr(ctx, "can_skip", lambda _n: True)(step.name):
                sr.status, sr.message, sr.attempts = "succeeded", "completed in the resumed run", 1
                continue
            set_context(step=step.name)
            sr.started_utc = utc_now()
            retries = self.max_retries if step.retries is None else step.retries
            for attempt in range(retries + 1):
                sr.attempts = attempt + 1
                try:
                    with measure(step.name) as m:
                        records = step.func(ctx)
                    sr.status, sr.records = "succeeded", records
                    sr.duration_s, sr.cpu_s, sr.peak_memory_mb = m.wall_s, m.cpu_s, m.peak_rss_mb
                    log.info("Step %02d %s succeeded in %.1fs (records=%s)", step.order, step.name, m.wall_s, records)
                    break
                except StepSkipped as exc:
                    sr.status, sr.message = "skipped", str(exc)
                    log.info("Step %02d %s skipped: %s", step.order, step.name, exc)
                    break
                except Exception as exc:  # noqa: BLE001 - recorded, retried, then reported
                    sr.message = f"{type(exc).__name__}: {exc}"
                    log.error("Step %02d %s failed (attempt %d/%d): %s", step.order, step.name, attempt + 1,
                              retries + 1, sr.message)
                    if attempt < retries:
                        self._sleep(self.backoff_s * (2 ** attempt))
                    else:
                        sr.status = "failed"
                        log.debug(traceback.format_exc())
            sr.finished_utc = utc_now()
            if sr.status == "failed":
                failed = True
                result.error = f"step {step.name}: {sr.message}"
            self._checkpoint(result)
        set_context(step=None)
        statuses = {s.status for s in result.steps}
        result.status = "failed" if failed else ("partial" if "skipped" in statuses else "succeeded")
        result.finished_utc = utc_now()
        self._checkpoint(result)
        return result
