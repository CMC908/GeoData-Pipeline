"""Pipeline metrics: wall time, CPU time, peak resident memory, record counts, throughput."""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any

import psutil


class MemorySampler:
    """Samples this process's resident set size (RSS) in a background thread.

    RSS includes memory used by NumPy, GDAL and the database driver (which
    ``tracemalloc`` does not see), so it reflects real peak usage.
    """

    def __init__(self, interval_s: float = 0.05) -> None:
        self.interval_s = interval_s
        self.proc = psutil.Process(os.getpid())
        self.start_rss = self.peak_rss = self.proc.memory_info().rss
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.peak_rss = max(self.peak_rss, self.proc.memory_info().rss)
            self._stop.wait(self.interval_s)

    def __enter__(self) -> MemorySampler:
        self._t.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._stop.set()
        self._t.join()
        self.peak_rss = max(self.peak_rss, self.proc.memory_info().rss)

    @property
    def peak_mb(self) -> float:
        return self.peak_rss / 1e6

    @property
    def peak_increase_mb(self) -> float:
        return (self.peak_rss - self.start_rss) / 1e6


@dataclass
class Measurement:
    name: str
    wall_s: float = 0.0
    cpu_s: float = 0.0
    peak_rss_mb: float = 0.0
    peak_increase_mb: float = 0.0
    records: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def throughput(self) -> float | None:
        return self.records / self.wall_s if self.records and self.wall_s > 0 else None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["records_per_s"] = round(self.throughput, 1) if self.throughput else None
        return d


@contextmanager
def measure(name: str, sample_memory: bool = True):  # type: ignore[no-untyped-def]
    """``with measure("load") as m: ...; m.records = n``"""
    m = Measurement(name)
    proc = psutil.Process(os.getpid())
    cpu0 = proc.cpu_times()
    t0 = time.perf_counter()
    sampler = MemorySampler() if sample_memory else None
    if sampler:
        sampler.__enter__()
    try:
        yield m
    finally:
        m.wall_s = round(time.perf_counter() - t0, 4)
        cpu1 = proc.cpu_times()
        m.cpu_s = round((cpu1.user - cpu0.user) + (cpu1.system - cpu0.system), 4)
        if sampler:
            sampler.__exit__(None, None, None)
            m.peak_rss_mb = round(sampler.peak_mb, 1)
            m.peak_increase_mb = round(sampler.peak_increase_mb, 1)


class MetricsCollector:
    def __init__(self) -> None:
        self.items: list[Measurement] = []

    def add(self, m: Measurement) -> None:
        self.items.append(m)

    def summary(self) -> dict[str, Any]:
        return {"total_wall_s": round(sum(m.wall_s for m in self.items), 2),
                "peak_rss_mb": max((m.peak_rss_mb for m in self.items), default=0.0),
                "steps": [m.to_dict() for m in self.items]}
