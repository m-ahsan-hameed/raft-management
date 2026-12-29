"""Plain data models shared by the HTTP clients, monitor, charts, and UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

ROLES = ("follower", "candidate", "leader")


@dataclass
class NodeStatus:
    """One observation of one node's local ``GET /status`` endpoint."""

    node_id: int
    sampled_at: datetime
    reachable: bool
    latency_ms: float | None = None
    error: str | None = None
    role: str | None = None
    term: int | None = None
    voted_for: int | None = None
    leader_id: int | None = None
    commit_index: int | None = None
    last_applied: int | None = None
    log_length: int | None = None
    ready: bool | None = None

    def to_record(self) -> dict[str, Any]:
        return {
            "sampled_at": self.sampled_at,
            "node_id": self.node_id,
            "reachable": self.reachable,
            "latency_ms": self.latency_ms,
            "error": self.error,
            "role": self.role,
            "term": self.term,
            "voted_for": self.voted_for,
            "leader_id": self.leader_id,
            "commit_index": self.commit_index,
            "last_applied": self.last_applied,
            "log_length": self.log_length,
            "ready": self.ready,
        }

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "NodeStatus":
        sampled_at = record["sampled_at"]
        if not isinstance(sampled_at, datetime):
            sampled_at = datetime.fromisoformat(str(sampled_at))
        return cls(
            node_id=int(record["node_id"]),
            sampled_at=sampled_at,
            reachable=bool(record["reachable"]),
            latency_ms=_optional_float(record.get("latency_ms")),
            error=record.get("error"),
            role=record.get("role"),
            term=_optional_int(record.get("term")),
            voted_for=_optional_int(record.get("voted_for")),
            leader_id=_optional_int(record.get("leader_id")),
            commit_index=_optional_int(record.get("commit_index")),
            last_applied=_optional_int(record.get("last_applied")),
            log_length=_optional_int(record.get("log_length")),
            ready=bool(record["ready"]) if record.get("ready") is not None else None,
        )


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        if value != value:  # NaN
            return None
    except Exception:
        pass
    return int(value)


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if value != value:  # NaN
            return None
    except Exception:
        pass
    return float(value)


@dataclass
class Attempt:
    """One HTTP attempt made by the leader-aware client or a raw probe."""

    attempt_no: int
    started_at: datetime
    node_id: int
    url: str
    endpoint: str
    latency_ms: float
    http_status: int | None = None
    error_code: str | None = None
    message: str | None = None
    leader_hint: int | None = None
    outcome: str = "unknown"
    note: str | None = None


@dataclass
class RequestResult:
    """Final result of one KV operation (auto-routed or raw probe)."""

    operation: str
    mode: str
    ok: bool
    started_at: datetime
    finished_at: datetime
    duration_ms: float
    key: str | None = None
    request_id: str | None = None
    http_status: int | None = None
    error_code: str | None = None
    message: str | None = None
    leader_hint: int | None = None
    node_used: int | None = None
    found: bool | None = None
    has_value: bool = False
    value: Any = None
    index: int | None = None
    deleted: bool | None = None
    attempts: list[Attempt] = field(default_factory=list)
    raw_body: dict[str, Any] | None = None
    note: str | None = None

    @property
    def is_write(self) -> bool:
        return self.operation in {"set", "delete"}


@dataclass
class ObservedEvent:
    """A transition observed between consecutive /status samples."""

    timestamp: datetime
    node_id: int
    kind: str
    severity: str
    title: str
    detail: str = ""


@dataclass
class Verdict:
    """Derived cluster state from the latest status samples."""

    code: str
    title: str
    detail: str
    severity: str
    leader_id: int | None
    leader_term: int | None
    majority: int
    total_nodes: int
    reachable_count: int
    evidence_count: int
    support_ids: list[int] = field(default_factory=list)
    consistent_ids: list[int] = field(default_factory=list)
    unreachable_ids: list[int] = field(default_factory=list)
    stale_leader_ids: list[int] = field(default_factory=list)
    candidate_ids: list[int] = field(default_factory=list)
    divergent_ids: list[int] = field(default_factory=list)
    persistent_lag_ids: list[int] = field(default_factory=list)

    @property
    def quorum_confirmed(self) -> bool:
        return self.evidence_count >= self.majority
