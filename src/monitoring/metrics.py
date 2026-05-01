"""
metrics.py — Runtime Metrics Collector
========================================
Thread-safe in-process metrics. Exposes a snapshot endpoint so
Prometheus (or any scraper) can pull current values.

Three instrument types:
  Counter   — monotonically increasing (requests, errors)
  Gauge     — point-in-time value (active connections, queue depth)
  Histogram — latency distribution with percentile calculation
"""

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Optional


@dataclass
class Counter:
    name: str
    _value: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def inc(self, amount: float = 1.0) -> None:
        with self._lock:
            self._value += amount

    def get(self) -> float:
        return self._value


@dataclass
class Gauge:
    name: str
    _value: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def set(self, v: float) -> None:
        with self._lock:
            self._value = v

    def inc(self, amount: float = 1.0) -> None:
        with self._lock:
            self._value += amount

    def dec(self, amount: float = 1.0) -> None:
        with self._lock:
            self._value -= amount

    def get(self) -> float:
        return self._value


class Histogram:
    """Sliding-window histogram (last *window* observations)."""

    def __init__(self, name: str, window: int = 1000) -> None:
        self.name = name
        self._data: Deque[float] = deque(maxlen=window)
        self._total = 0
        self._lock = threading.Lock()

    def observe(self, value: float) -> None:
        with self._lock:
            self._data.append(value)
            self._total += 1

    def _pct(self, p: float) -> Optional[float]:
        if not self._data:
            return None
        s = sorted(self._data)
        idx = min(int(len(s) * p / 100), len(s) - 1)
        return s[idx]

    def summary(self) -> dict:
        return {
            "count": self._total,
            "mean": round(sum(self._data) / len(self._data), 2) if self._data else 0,
            "p50": round(self._pct(50) or 0, 2),
            "p95": round(self._pct(95) or 0, 2),
            "p99": round(self._pct(99) or 0, 2),
        }


class MetricsRegistry:
    """Process-wide singleton registry for all metrics."""

    _instance: Optional["MetricsRegistry"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._counters: Dict[str, Counter] = {}
        self._gauges: Dict[str, Gauge] = {}
        self._histograms: Dict[str, Histogram] = {}
        self._mu = threading.Lock()

    @classmethod
    def instance(cls) -> "MetricsRegistry":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def counter(self, name: str) -> Counter:
        with self._mu:
            return self._counters.setdefault(name, Counter(name=name))

    def gauge(self, name: str) -> Gauge:
        with self._mu:
            return self._gauges.setdefault(name, Gauge(name=name))

    def histogram(self, name: str) -> Histogram:
        with self._mu:
            return self._histograms.setdefault(name, Histogram(name=name))

    def snapshot(self) -> dict:
        return {
            "counters": {n: c.get() for n, c in self._counters.items()},
            "gauges": {n: g.get() for n, g in self._gauges.items()},
            "histograms": {n: h.summary() for n, h in self._histograms.items()},
        }


class timed:  # noqa: N801
    """Context manager: record duration into a named histogram."""

    def __init__(self, metric: str) -> None:
        self._hist = MetricsRegistry.instance().histogram(metric)
        self._start = 0.0

    def __enter__(self) -> "timed":
        self._start = time.perf_counter()
        return self

    def __exit__(self, *_) -> None:
        self._hist.observe((time.perf_counter() - self._start) * 1000)
