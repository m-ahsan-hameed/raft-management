"""Shared Streamlit runtime helpers: monitor lifecycle, time formatting, session seeds."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from ..config import FrontendConfig, load_config
from ..derive import (
    DEFAULT_LAG_CONFIRM_S,
    build_events,
    compute_persistent_lag,
    compute_verdict,
)
from ..fixtures import build_preview_traces
from ..models import NodeStatus, ObservedEvent, Verdict
from ..monitor import ClusterMonitor, PreviewMonitor

LOCAL_TZ = datetime.now().astimezone().tzinfo


@dataclass
class Runtime:
    """Everything a page needs to read telemetry for one script run."""

    config: FrontendConfig
    monitor: ClusterMonitor

    @property
    def preview(self) -> bool:
        return bool(self.monitor.is_preview)

    @property
    def node_ids(self) -> list[int]:
        return self.config.node_ids

    def samples(self) -> pd.DataFrame:
        return self.monitor.store.samples_frame()

    def latest(self) -> dict[int, NodeStatus]:
        return self.monitor.store.latest_samples()

    def last_known(self) -> dict[int, NodeStatus]:
        return self.monitor.store.last_known_samples()

    def traces(self):
        return self.monitor.store.traces()

    def verdict(
        self,
        latest: dict[int, NodeStatus] | None = None,
        samples: pd.DataFrame | None = None,
        *,
        lag_confirm_s: float = DEFAULT_LAG_CONFIRM_S,
    ) -> Verdict:
        if latest is None:
            latest = self.latest()
        if samples is None:
            samples = self.samples()
        leader_id = _select_leader_id(latest, self.node_ids)
        lag_ids = compute_persistent_lag(samples, leader_id, min_duration_s=lag_confirm_s) if leader_id else []
        return compute_verdict(latest, self.node_ids, persistent_lag_ids=lag_ids, lag_confirm_s=lag_confirm_s)

    def events(self, samples: pd.DataFrame | None = None) -> list[ObservedEvent]:
        if samples is None:
            samples = self.samples()
        return build_events(samples, self.node_ids)


def _select_leader_id(latest: dict[int, NodeStatus], node_ids: list[int]) -> int | None:
    """Cheap leader selection used only to find whom a follower should be compared against."""

    candidates = [
        nid
        for nid in node_ids
        if nid in latest and latest[nid].reachable and latest[nid].role == "leader"
    ]
    if not candidates:
        return None
    reachable = [latest[nid] for nid in node_ids if nid in latest and latest[nid].reachable]

    def score(nid: int) -> tuple[int, int, int]:
        leader = latest[nid]
        supporters = sum(
            1
            for other in reachable
            if other.node_id != nid and other.term == leader.term and other.leader_id == nid
        )
        return (1 + supporters, int(leader.term or 0), nid)

    return max(candidates, key=score)


@st.cache_resource(show_spinner=False)
def _create_monitor(preview: bool, nodes_json: str, data_dir: str) -> ClusterMonitor:
    config = load_config(preview=preview)
    if preview:
        return PreviewMonitor(config)
    monitor = ClusterMonitor(config)
    monitor.start()
    monitor.wait_for_first_sample(timeout=1.0)
    return monitor


def get_runtime() -> Runtime:
    config = load_config()
    nodes_json = json.dumps(config.nodes, sort_keys=True)
    monitor = _create_monitor(config.preview, nodes_json, str(config.data_dir))
    return Runtime(config=config, monitor=monitor)


def ensure_session_defaults(runtime: Runtime) -> None:
    """Initialize KV Workbench state once per browser session."""

    ss = st.session_state
    if "wb_keys" not in ss:
        ss["wb_keys"] = {}
    if "wb_op" not in ss:
        ss["wb_op"] = "Set"
    if "wb_mode" not in ss:
        ss["wb_mode"] = "auto"
    if "wb_value" not in ss:
        ss["wb_value"] = '{\n  "user": "ada",\n  "role": "admin"\n}'
    if "wb_key" not in ss:
        ss["wb_key"] = "session:demo" if not runtime.preview else "session:alpha"
    if "wb_request_id" not in ss:
        ss["wb_request_id"] = str(uuid.uuid4())
    if "wb_last_result" not in ss:
        ss["wb_last_result"] = None
    if "wb_last_write" not in ss:
        ss["wb_last_write"] = None
    if "wb_error" not in ss:
        ss["wb_error"] = None
    if "wb_run_meta" not in ss:
        ss["wb_run_meta"] = None
    if "wb_node" not in ss or ss["wb_node"] not in runtime.node_ids:
        ss["wb_node"] = runtime.node_ids[0]
    if runtime.preview and "wb_preview_seeded" not in ss:
        ss["wb_preview_seeded"] = True
        traces = build_preview_traces()
        trace = traces[3]
        ss["wb_op"] = "Set"
        ss["wb_mode"] = "raw"
        ss["wb_node"] = 2
        ss["wb_key"] = "audit:last_action"
        ss["wb_value"] = '"failover-drill"'
        ss["wb_request_id"] = trace.request_id
        ss["wb_last_result"] = trace
        ss["wb_run_meta"] = {
            "before": {
                2: {
                    "log_length": 20,
                    "commit_index": 20,
                    "last_applied": 20,
                    "term": 2,
                    "role": "leader",
                    "reachable": True,
                }
            },
            "after": {
                2: {
                    "log_length": 21,
                    "commit_index": 20,
                    "last_applied": 20,
                    "term": 2,
                    "role": "leader",
                    "reachable": True,
                }
            },
            "replayed": False,
            "preview": True,
        }
        ss["wb_last_write"] = {
            "operation": "set",
            "key": "audit:last_action",
            "value": "failover-drill",
            "request_id": trace.request_id,
            "mode": "raw",
            "node_id": 2,
            "original_index": None,
        }
        ss["wb_keys"] = {
            "config:mode": {
                "op": "set",
                "mode": "auto",
                "ok": True,
                "summary": '"steady" → index 11',
                "index": 11,
            },
            "session:alpha": {
                "op": "get",
                "mode": "raw",
                "node_id": 3,
                "ok": False,
                "summary": "409 not_leader · hint Node 1",
                "index": None,
            },
            "session:gamma": {
                "op": "set",
                "mode": "auto",
                "ok": True,
                "summary": "object · 2 keys → index 18",
                "index": 18,
            },
            "audit:last_action": {
                "op": "set",
                "mode": "raw",
                "node_id": 2,
                "ok": False,
                "summary": "503 unavailable · timed out waiting for the entry to commit",
                "index": None,
            },
            "temp:lock": {
                "op": "delete",
                "mode": "auto",
                "ok": True,
                "summary": "deleted: false → index 23",
                "index": 23,
            },
        }


def new_request_id() -> str:
    return str(uuid.uuid4())


def local_now() -> datetime:
    return datetime.now(timezone.utc)


def to_local(dt: datetime | pd.Timestamp | None) -> datetime | None:
    if dt is None:
        return None
    if isinstance(dt, pd.Timestamp):
        if pd.isna(dt):
            return None
        dt = dt.to_pydatetime()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ)


def fmt_clock(dt, *, with_date: bool = False) -> str:
    local = to_local(dt)
    if local is None:
        return "—"
    return local.strftime("%Y-%m-%d %H:%M:%S" if with_date else "%H:%M:%S")


def fmt_datetime(dt) -> str:
    return fmt_clock(dt, with_date=True)


def age_seconds(dt, now: datetime | None = None) -> float | None:
    local_dt = to_local(dt)
    if local_dt is None:
        return None
    now = now or local_now()
    return max(0.0, (now - local_dt).total_seconds())


def fmt_age(dt, now: datetime | None = None) -> str:
    seconds = age_seconds(dt, now)
    if seconds is None:
        return "never"
    if seconds < 1.0:
        return "<1 s"
    if seconds < 60:
        return f"{seconds:.0f} s"
    if seconds < 3600:
        minutes, secs = divmod(int(seconds), 60)
        return f"{minutes}m {secs:02d}s"
    hours, rem = divmod(int(seconds), 3600)
    return f"{hours}h {rem // 60:02d}m"
