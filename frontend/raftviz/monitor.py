"""Background telemetry polling and thread-safe stores shared by the Streamlit UI."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import replace
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from .config import FrontendConfig
from .http_clients import LeaderAwareKVClient, StatusPoller, utc_now
from .models import NodeStatus, RequestResult

SAMPLE_COLUMNS = [
    "sampled_at",
    "node_id",
    "reachable",
    "latency_ms",
    "error",
    "role",
    "term",
    "voted_for",
    "leader_id",
    "commit_index",
    "last_applied",
    "log_length",
    "ready",
]

NUMERIC_SAMPLE_COLUMNS = [
    "latency_ms",
    "term",
    "voted_for",
    "leader_id",
    "commit_index",
    "last_applied",
    "log_length",
]


def normalize_samples_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Return a clean copy with dashboard-wide dtypes; missing values are NaN/None, never 0."""

    if frame is None or frame.empty:
        empty = pd.DataFrame(columns=SAMPLE_COLUMNS)
        empty["sampled_at"] = pd.to_datetime(empty["sampled_at"], utc=True)
        empty["node_id"] = empty["node_id"].astype("int64")
        empty["reachable"] = empty["reachable"].astype("bool")
        for column in NUMERIC_SAMPLE_COLUMNS:
            empty[column] = empty[column].astype("float64")
        return empty

    df = frame.copy()
    for column in SAMPLE_COLUMNS:
        if column not in df.columns:
            df[column] = np.nan
    df = df[SAMPLE_COLUMNS]
    df["sampled_at"] = pd.to_datetime(df["sampled_at"], utc=True)
    df["node_id"] = df["node_id"].astype("int64")
    df["reachable"] = df["reachable"].fillna(False).astype("bool")
    for column in NUMERIC_SAMPLE_COLUMNS:
        df[column] = pd.to_numeric(df[column], errors="coerce").astype("float64")
    df["ready"] = df["ready"].map(lambda v: bool(v) if v is not None and v == v else None)
    df["error"] = df["error"].map(lambda v: None if v is None or (isinstance(v, float) and np.isnan(v)) else str(v))
    df = df.sort_values(["sampled_at", "node_id"], kind="stable").reset_index(drop=True)
    return df


class TelemetryStore:
    """In-memory ring buffers for status samples and KV request history."""

    def __init__(self, node_ids: list[int], max_samples: int = 1800, max_traces: int = 500) -> None:
        self.node_ids = sorted(node_ids)
        self.max_samples = max(1, int(max_samples))
        self.max_traces = max(1, int(max_traces))
        self._lock = threading.RLock()
        self._samples: deque[dict[str, Any]] = deque(maxlen=self.max_samples * max(1, len(self.node_ids)))
        self._traces: deque[RequestResult] = deque(maxlen=self.max_traces)
        self._latest: dict[int, NodeStatus] = {}
        self._last_known: dict[int, NodeStatus] = {}

    def append_samples(self, samples: list[NodeStatus]) -> None:
        with self._lock:
            for sample in samples:
                self._samples.append(sample.to_record())
                self._latest[sample.node_id] = sample
                if sample.reachable:
                    self._last_known[sample.node_id] = sample

    def samples_frame(self) -> pd.DataFrame:
        with self._lock:
            records = list(self._samples)
        return normalize_samples_frame(pd.DataFrame.from_records(records, columns=SAMPLE_COLUMNS))

    def latest_samples(self) -> dict[int, NodeStatus]:
        with self._lock:
            return {node_id: replace(status) for node_id, status in self._latest.items()}

    def last_known_samples(self) -> dict[int, NodeStatus]:
        with self._lock:
            return {node_id: replace(status) for node_id, status in self._last_known.items()}

    def last_sample_time(self) -> datetime | None:
        with self._lock:
            times = [status.sampled_at for status in self._latest.values()]
        return max(times) if times else None

    def add_trace(self, result: RequestResult) -> None:
        with self._lock:
            self._traces.append(result)

    def traces(self) -> list[RequestResult]:
        with self._lock:
            return list(self._traces)

    def clear_traces(self) -> None:
        with self._lock:
            self._traces.clear()


class ClusterMonitor:
    """Polls all nodes on a background thread and owns the KV client for the dashboard."""

    def __init__(
        self,
        config: FrontendConfig,
        *,
        store: TelemetryStore | None = None,
        poller: StatusPoller | None = None,
        kv_client: LeaderAwareKVClient | None = None,
    ) -> None:
        self.config = config
        self.is_preview = False
        self.store = store or TelemetryStore(
            config.node_ids, max_samples=config.max_samples, max_traces=config.max_traces
        )
        self.poller = poller or StatusPoller(config.nodes, timeout_s=config.status_timeout)
        self.kv_client = kv_client or LeaderAwareKVClient(
            config.nodes,
            overall_timeout_s=config.overall_timeout,
            attempt_timeout_s=config.attempt_timeout,
            raw_timeout_s=config.raw_probe_timeout,
        )
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._interval = float(config.poll_interval)
        self._paused = False
        self.last_poll_at: datetime | None = None

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def interval(self) -> float:
        with self._lock:
            return self._interval

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="raftviz-monitor", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

    def pause(self) -> None:
        with self._lock:
            self._paused = True
        self._wake.set()

    def resume(self) -> None:
        with self._lock:
            self._paused = False
        self._wake.set()

    def set_interval(self, seconds: float) -> None:
        with self._lock:
            self._interval = max(0.25, float(seconds))
        self._wake.set()

    def poll_once(self) -> list[NodeStatus]:
        samples = self.poller.poll_all()
        self.store.append_samples(samples)
        tick = max((sample.sampled_at for sample in samples), default=utc_now())
        self.last_poll_at = tick
        return samples

    def wait_for_first_sample(self, timeout: float = 1.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.store.latest_samples():
                return True
            time.sleep(0.02)
        return bool(self.store.latest_samples())

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            with self._lock:
                paused = self._paused
                interval = self._interval
            if paused:
                # Wake on resume/stop/interval changes; idle until then.
                self._wake.wait(0.5)
                continue
            try:
                self.poll_once()
            except Exception:  # noqa: BLE001 - polling must never kill the monitor thread
                pass
            with self._lock:
                paused = self._paused
            if paused:
                continue
            self._wake.wait(interval)

    def close(self) -> None:
        self.stop()
        self.poller.close()
        self.kv_client.close()


class PreviewMonitor(ClusterMonitor):
    """Fixture-backed monitor used when ``RAFTVIZ_PREVIEW=1``.

    It never opens a socket and never starts a thread. Telemetry and traces
    are generated once, relative to creation time, and remain frozen.
    """

    def __init__(self, config: FrontendConfig) -> None:
        from .fixtures import build_preview_traces, build_preview_samples

        self.config = config
        self.is_preview = True
        self.store = TelemetryStore(
            config.node_ids, max_samples=max(config.max_samples, 2000), max_traces=config.max_traces
        )
        self.poller = None  # type: ignore[assignment]
        self.kv_client = None  # type: ignore[assignment]
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._interval = float(config.poll_interval)
        self._paused = False
        now = utc_now()
        samples = build_preview_samples(now)
        self.store.append_samples(samples)
        self.last_poll_at = max((sample.sampled_at for sample in samples), default=now)
        for trace in build_preview_traces(now):
            self.store.add_trace(trace)

    def start(self) -> None:
        return None

    def stop(self, timeout: float = 2.0) -> None:
        return None

    def pause(self) -> None:
        return None

    def resume(self) -> None:
        return None

    def set_interval(self, seconds: float) -> None:
        return None

    def close(self) -> None:
        return None
