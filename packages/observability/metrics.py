"""Thread-safe in-memory observability metrics registry."""

from __future__ import annotations

import threading
from collections import defaultdict
from typing import Any


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._durations_ms: dict[str, list[float]] = defaultdict(list)

    def inc(self, name: str, value: float = 1.0, **labels: str) -> None:
        key = (name, tuple(sorted(labels.items())))
        with self._lock:
            self._counters[key] += value

    def observe_ms(self, name: str, duration_ms: float) -> None:
        with self._lock:
            bucket = self._durations_ms[name]
            bucket.append(duration_ms)
            if len(bucket) > 1000:
                del bucket[:-1000]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counters: dict[str, Any] = {}
            for (name, labels), val in self._counters.items():
                label_str = ",".join(f"{k}={v}" for k, v in labels)
                full = f"{name}{{{label_str}}}" if label_str else name
                counters[full] = val
            durations: dict[str, dict[str, float]] = {}
            for name, vals in self._durations_ms.items():
                if vals:
                    s = sorted(vals)
                    durations[name] = {
                        "count": float(len(s)),
                        "p50_ms": s[len(s) // 2],
                        "p95_ms": s[min(len(s) - 1, int(len(s) * 0.95))],
                        "max_ms": s[-1],
                    }
            return {"counters": counters, "durations": durations}

    def render_prometheus(self) -> str:
        lines: list[str] = []
        with self._lock:
            for (name, labels), val in sorted(self._counters.items()):
                metric_name = f"impacttrace_{name}"
                if labels:
                    lstr = ",".join(f'{k}="{v}"' for k, v in labels)
                    lines.append(f"{metric_name}{{{lstr}}} {val}")
                else:
                    lines.append(f"{metric_name} {val}")
            for name, vals in sorted(self._durations_ms.items()):
                if vals:
                    avg = sum(vals) / len(vals)
                    lines.append(f"impacttrace_{name}_count {len(vals)}")
                    lines.append(f"impacttrace_{name}_avg_ms {avg:.2f}")
        return "\n".join(lines) + ("\n" if lines else "")


metrics = MetricsRegistry()
