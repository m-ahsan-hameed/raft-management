"""Deterministic sample telemetry for preview mode, tests, and the design sheet.

Everything in this module is synthetic fixture data. It tells one coherent
three-node story over a 9-minute window so every screen can be reviewed
without a running cluster:

    0s      nodes start, Node 1 wins term 1 and commits its no-op
    40-122s term-1 writes replicate (log index 12)
    150s    Node 3 unreachable for 29 s, then returns
    200s    Node 1 (leader) killed
    207s    Node 2 campaigns in term 2 and becomes leader
    216-266s term-2 writes (log index 20)
    276s    Node 3 stopped -> Node 2 isolated without quorum
    283-301s writes are appended to Node 2's log but never commit (tail 21-23)
    304s    Node 3 restarts (commit 0, applied 0) and rejoins
    305s    quorum restored; entries 21-23 commit; Node 3 catches up
    308s    Node 1 restarts with term 1, log 12, commit 0
    309s    Node 1 discovers term 2 but leader backtracks nextIndex (lag flagged)
    314s    Node 1 receives entries 13-23 and catches up
    350-374s writes 24-26; steady healthy state through 540s

The fixture snapshot files under ``fixtures/data`` are the persisted state at
the end of this story.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np

from .models import Attempt, NodeStatus, RequestResult

SCENARIO_TITLE = "Startup, failover, quorum loss, restarts and catch-up"
DURATION_S = 540
TICK_S = 1


def _rid(index: int) -> str:
    return f"{index:08x}-7c4e-4b2a-9f1d-{index:012x}"


# The canonical log: index 1..26 (sentinel at index 0 is added on disk).
LOG_COMMANDS: list[dict[str, Any]] = [
    {"term": 1, "command": {"op": "noop"}},
    {"term": 1, "command": {"op": "set", "key": "session:alpha", "value": {"user": "ada", "role": "admin"}, "requestId": _rid(2)}},
    {"term": 1, "command": {"op": "set", "key": "session:beta", "value": {"user": "lin", "role": "editor"}, "requestId": _rid(3)}},
    {"term": 1, "command": {"op": "set", "key": "config:mode", "value": "safe", "requestId": _rid(4)}},
    {"term": 1, "command": {"op": "set", "key": "counter", "value": 1, "requestId": _rid(5)}},
    {"term": 1, "command": {"op": "set", "key": "counter", "value": 2, "requestId": _rid(6)}},
    {"term": 1, "command": {"op": "set", "key": "feature:flags", "value": {"canary": True, "rollout": 0.25}, "requestId": _rid(7)}},
    {"term": 1, "command": {"op": "set", "key": "draft:note", "value": "rotate keys before friday", "requestId": _rid(8)}},
    {"term": 1, "command": {"op": "delete", "key": "draft:note", "requestId": _rid(9)}},
    {"term": 1, "command": {"op": "set", "key": "feature:flags", "value": {"canary": True, "rollout": 0.5}, "requestId": _rid(10)}},
    {"term": 1, "command": {"op": "set", "key": "config:mode", "value": "fast", "requestId": _rid(11)}},
    {"term": 1, "command": {"op": "set", "key": "queue:jobs", "value": ["job-101", "job-102", "job-103"], "requestId": _rid(12)}},
    {"term": 2, "command": {"op": "noop"}},
    {"term": 2, "command": {"op": "set", "key": "session:alpha", "value": {"user": "ada", "role": "admin", "renewed": True}, "requestId": _rid(14)}},
    {"term": 2, "command": {"op": "set", "key": "queue:jobs", "value": ["job-101", "job-102", "job-103", "job-104"], "requestId": _rid(15)}},
    {"term": 2, "command": {"op": "set", "key": "config:mode", "value": "drain", "requestId": _rid(16)}},
    {"term": 2, "command": {"op": "delete", "key": "session:beta", "requestId": _rid(17)}},
    {"term": 2, "command": {"op": "set", "key": "session:gamma", "value": {"user": "kai", "role": "viewer"}, "requestId": _rid(18)}},
    {"term": 2, "command": {"op": "set", "key": "feature:flags", "value": {"canary": True, "rollout": 1.0}, "requestId": _rid(19)}},
    {"term": 2, "command": {"op": "set", "key": "metrics:thresholds", "value": {"p95_ms": 250, "error_rate": 0.01}, "requestId": _rid(20)}},
    {"term": 2, "command": {"op": "set", "key": "audit:last_action", "value": "failover-drill", "requestId": _rid(21)}},
    {"term": 2, "command": {"op": "set", "key": "metrics:thresholds", "value": {"p95_ms": 200, "error_rate": 0.005}, "requestId": _rid(22)}},
    {"term": 2, "command": {"op": "delete", "key": "temp:lock", "requestId": _rid(23)}},
    {"term": 2, "command": {"op": "set", "key": "session:delta", "value": {"user": "mira", "role": "viewer"}, "requestId": _rid(24)}},
    {"term": 2, "command": {"op": "set", "key": "counter", "value": 3, "requestId": _rid(25)}},
    {"term": 2, "command": {"op": "set", "key": "config:mode", "value": "steady", "requestId": _rid(26)}},
]

# Commit ticks (elapsed seconds) on the leader that was serving each write.
WRITES_TERM1: list[tuple[int, int]] = [
    (40, 2),
    (46, 3),
    (52, 4),
    (58, 5),
    (64, 6),
    (72, 7),
    (80, 8),
    (88, 9),
    (98, 10),
    (110, 11),
    (122, 12),
]
WRITES_TERM2: list[tuple[int, int]] = [
    (216, 14),
    (224, 15),
    (232, 16),
    (240, 17),
    (248, 18),
    (256, 19),
    (266, 20),
]
# Writes appended to the isolated leader (Node 2) that cannot commit yet.
UNCOMMITTED_TERM2: list[tuple[int, int]] = [(283, 21), (292, 22), (301, 23)]
# Writes after quorum is restored and Node 1 has caught up.
WRITES_RECOVERY: list[tuple[int, int]] = [(350, 24), (362, 25), (374, 26)]

NODE3_OFFLINE_WINDOWS = ((150, 178), (276, 303))
NODE1_OFFLINE_WINDOWS = ((200, 307),)


def _highest_index(schedule: list[tuple[int, int]], tick: int, default: int) -> int:
    value = default
    for at, index in schedule:
        if tick >= at:
            value = index
    return value


def _in_windows(tick: int, windows: tuple[tuple[int, int], ...]) -> bool:
    return any(start <= tick <= end for start, end in windows)


def _offline_state(node_id: int, when: datetime) -> NodeStatus:
    return NodeStatus(
        node_id=node_id,
        sampled_at=when,
        reachable=False,
        latency_ms=round(3.0 + (node_id * 1.7) % 5.0, 2),
        error="connection refused",
    )


def _sample(
    node_id: int,
    when: datetime,
    *,
    role: str,
    term: int,
    voted_for: int | None,
    leader_id: int | None,
    commit: int,
    applied: int,
    log: int,
    ready: bool,
    latency_ms: float,
) -> NodeStatus:
    return NodeStatus(
        node_id=node_id,
        sampled_at=when,
        reachable=True,
        latency_ms=latency_ms,
        role=role,
        term=term,
        voted_for=voted_for,
        leader_id=leader_id,
        commit_index=commit,
        last_applied=applied,
        log_length=log,
        ready=ready,
    )


def _node1_state(tick: int) -> dict[str, Any]:
    """Node 1: follower in term 0 -> leader term 1 -> down -> restart -> catch-up."""
    if tick <= 3:
        return dict(role="follower", term=0, voted_for=None, leader_id=None, commit=0, applied=0, log=0, ready=False)
    if tick == 4:
        return dict(role="candidate", term=1, voted_for=1, leader_id=None, commit=0, applied=0, log=0, ready=False)
    if tick == 5:
        return dict(role="leader", term=1, voted_for=1, leader_id=1, commit=0, applied=0, log=1, ready=False)
    if tick <= 199:
        index = _highest_index(WRITES_TERM1, tick, 1)
        return dict(role="leader", term=1, voted_for=1, leader_id=1, commit=index, applied=index, log=index, ready=True)
    if 200 <= tick <= 307:
        return {}
    if tick == 308:
        # Restart: volatile commit/applied reset to 0, persisted term 1 and log 12.
        return dict(role="follower", term=1, voted_for=1, leader_id=None, commit=0, applied=0, log=12, ready=False)
    if tick <= 313:
        # Leader 2's nextIndex backtracks one entry per heartbeat from 24 to 12.
        return dict(role="follower", term=2, voted_for=None, leader_id=2, commit=0, applied=0, log=12, ready=False)
    if tick == 314:
        return dict(role="follower", term=2, voted_for=None, leader_id=2, commit=23, applied=23, log=23, ready=False)
    leader_idx = _highest_index(WRITES_RECOVERY, tick, 23)
    follower_idx = _highest_index(WRITES_RECOVERY, tick - 1, 23)
    return dict(role="follower", term=2, voted_for=None, leader_id=2, commit=follower_idx, applied=follower_idx, log=leader_idx, ready=False)


def _node2_state(tick: int) -> dict[str, Any]:
    """Node 2: follower in term 1 -> campaigns in term 2 -> isolated leader -> healthy leader."""
    if tick <= 3:
        return dict(role="follower", term=0, voted_for=None, leader_id=None, commit=0, applied=0, log=0, ready=False)
    if tick == 4:
        return dict(role="follower", term=0, voted_for=None, leader_id=None, commit=0, applied=0, log=0, ready=False)
    if tick == 5:
        # Granted its vote to Node 1; the first AppendEntries arrives during this tick.
        return dict(role="follower", term=1, voted_for=1, leader_id=None, commit=0, applied=0, log=0, ready=False)
    if tick == 6:
        return dict(role="follower", term=1, voted_for=1, leader_id=1, commit=0, applied=0, log=1, ready=False)
    if tick == 7:
        return dict(role="follower", term=1, voted_for=1, leader_id=1, commit=1, applied=1, log=1, ready=False)
    if tick <= 199:
        leader_idx = _highest_index(WRITES_TERM1, tick, 1)
        follower_idx = _highest_index(WRITES_TERM1, tick - 1, 1)
        return dict(role="follower", term=1, voted_for=1, leader_id=1, commit=follower_idx, applied=follower_idx, log=leader_idx, ready=False)
    if tick <= 206:
        return dict(role="follower", term=1, voted_for=1, leader_id=1, commit=12, applied=12, log=12, ready=False)
    if tick == 207:
        return dict(role="candidate", term=2, voted_for=2, leader_id=None, commit=12, applied=12, log=12, ready=False)
    if tick == 208:
        return dict(role="leader", term=2, voted_for=2, leader_id=2, commit=12, applied=12, log=13, ready=False)
    if tick == 209:
        return dict(role="leader", term=2, voted_for=2, leader_id=2, commit=13, applied=13, log=13, ready=True)
    if tick <= 275:
        index = _highest_index(WRITES_TERM2, tick, 13)
        return dict(role="leader", term=2, voted_for=2, leader_id=2, commit=index, applied=index, log=index, ready=True)
    if tick <= 304:
        index = _highest_index(UNCOMMITTED_TERM2, tick, 20)
        return dict(role="leader", term=2, voted_for=2, leader_id=2, commit=20, applied=20, log=index, ready=True)
    if tick == 305:
        return dict(role="leader", term=2, voted_for=2, leader_id=2, commit=23, applied=23, log=23, ready=True)
    index = _highest_index(WRITES_RECOVERY, tick, 23)
    return dict(role="leader", term=2, voted_for=2, leader_id=2, commit=index, applied=index, log=index, ready=True)


def _node3_state(tick: int) -> dict[str, Any]:
    """Node 3: follower; offline twice (stop + restart), rejoins and catches up."""
    if _in_windows(tick, NODE3_OFFLINE_WINDOWS):
        return {}
    if tick <= 3:
        return dict(role="follower", term=0, voted_for=None, leader_id=None, commit=0, applied=0, log=0, ready=False)
    if tick <= 5:
        # Node 3 never voted in term 1; Node 2's vote was enough for a majority.
        return dict(role="follower", term=0, voted_for=None, leader_id=None, commit=0, applied=0, log=0, ready=False)
    if tick == 6:
        return dict(role="follower", term=1, voted_for=None, leader_id=1, commit=0, applied=0, log=0, ready=False)
    if tick == 7:
        return dict(role="follower", term=1, voted_for=None, leader_id=1, commit=0, applied=0, log=1, ready=False)
    if tick == 8:
        return dict(role="follower", term=1, voted_for=None, leader_id=1, commit=1, applied=1, log=1, ready=False)
    if tick <= 149:
        leader_idx = _highest_index(WRITES_TERM1, tick, 1)
        follower_idx = _highest_index(WRITES_TERM1, tick - 1, 1)
        return dict(role="follower", term=1, voted_for=None, leader_id=1, commit=follower_idx, applied=follower_idx, log=leader_idx, ready=False)
    if tick <= 206:
        # Offline 150-178, then back online at 179 with everything it had persisted.
        return dict(role="follower", term=1, voted_for=None, leader_id=1, commit=12, applied=12, log=12, ready=False)
    if tick == 207:
        return dict(role="follower", term=2, voted_for=2, leader_id=None, commit=12, applied=12, log=12, ready=False)
    if tick == 208:
        return dict(role="follower", term=2, voted_for=2, leader_id=2, commit=12, applied=12, log=12, ready=False)
    if tick == 209:
        return dict(role="follower", term=2, voted_for=2, leader_id=2, commit=12, applied=12, log=13, ready=False)
    if tick <= 275:
        leader_idx = _highest_index(WRITES_TERM2, tick, 13)
        follower_idx = _highest_index(WRITES_TERM2, tick - 1, 13) if tick >= 211 else 13
        return dict(role="follower", term=2, voted_for=2, leader_id=2, commit=follower_idx, applied=follower_idx, log=leader_idx, ready=False)
    if tick <= 303:
        return {}
    if tick == 304:
        # Restart after stop: volatile commit/applied reset to 0; persisted term 2, vote 2, log 20.
        return dict(role="follower", term=2, voted_for=2, leader_id=None, commit=0, applied=0, log=20, ready=False)
    if tick == 305:
        return dict(role="follower", term=2, voted_for=2, leader_id=2, commit=20, applied=20, log=23, ready=False)
    if tick == 306:
        return dict(role="follower", term=2, voted_for=2, leader_id=2, commit=23, applied=23, log=23, ready=False)
    leader_idx = _highest_index(WRITES_RECOVERY, tick, 23)
    follower_idx = _highest_index(WRITES_RECOVERY, tick - 1, 23)
    return dict(role="follower", term=2, voted_for=2, leader_id=2, commit=follower_idx, applied=follower_idx, log=leader_idx, ready=False)


_NODE_BUILDERS = {1: _node1_state, 2: _node2_state, 3: _node3_state}


def build_preview_samples(
    now: datetime | None = None,
    node_ids: tuple[int, ...] = (1, 2, 3),
    *,
    duration_s: int = DURATION_S,
) -> list[NodeStatus]:
    """Return fixture samples for the trailing ``duration_s`` seconds ending at ``now``."""

    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    end = now.astimezone(timezone.utc).replace(microsecond=0)
    start = end - timedelta(seconds=duration_s)
    rng = np.random.default_rng(703)
    samples: list[NodeStatus] = []
    # Generate jitter first so node states stay deterministic regardless of offline windows.
    latency_jitter = {nid: rng.uniform(0.0, 2.4, size=duration_s + 1) for nid in (1, 2, 3)}

    for tick in range(duration_s + 1):
        when = start + timedelta(seconds=tick * TICK_S)
        for node_id in node_ids:
            builder = _NODE_BUILDERS.get(node_id)
            state = builder(tick) if builder is not None else _node1_state(tick)
            if not state:
                samples.append(_offline_state(node_id, when))
                continue
            latency = round(3.4 + node_id * 0.7 + float(latency_jitter.get(node_id, latency_jitter[1])[tick]), 2)
            samples.append(_sample(node_id, when, latency_ms=latency, **state))
    return samples


def final_log() -> list[dict[str, Any]]:
    """Log including the index-0 sentinel, matching the final live state."""
    return [{"term": 0, "command": None}, *LOG_COMMANDS]


def final_persisted_state(node_id: int) -> dict[str, Any]:
    """Persisted snapshot for each node at the end of the fixture story."""

    voted_for = {1: None, 2: 2, 3: 2}[node_id]
    return {
        "version": 1,
        "currentTerm": 2,
        "votedFor": voted_for,
        "log": final_log(),
    }


def _attempt(
    *,
    number: int,
    started: datetime,
    node_id: int,
    endpoint: str,
    latency_ms: float,
    outcome: str,
    http_status: int | None = None,
    error_code: str | None = None,
    message: str | None = None,
    leader_hint: int | None = None,
    note: str | None = None,
) -> Attempt:
    return Attempt(
        attempt_no=number,
        started_at=started,
        node_id=node_id,
        url=f"http://localhost:{5000 + node_id}",
        endpoint=endpoint,
        latency_ms=latency_ms,
        http_status=http_status,
        error_code=error_code,
        message=message,
        leader_hint=leader_hint,
        outcome=outcome,
        note=note,
    )


def build_preview_traces(now: datetime | None = None) -> list[RequestResult]:
    """Sample KV session traces shown (clearly badged) in preview mode."""

    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    end = now.astimezone(timezone.utc).replace(microsecond=0)
    traces: list[RequestResult] = []

    # 1. Auto-route set succeeds on the leader.
    t1 = end - timedelta(minutes=7, seconds=4)
    traces.append(
        RequestResult(
            operation="set",
            mode="auto",
            ok=True,
            started_at=t1,
            finished_at=t1 + timedelta(milliseconds=38),
            duration_ms=38.0,
            key="config:mode",
            request_id=_rid(11),
            http_status=200,
            node_used=1,
            index=11,
            attempts=[
                _attempt(number=1, started=t1, node_id=1, endpoint="/kv/set", latency_ms=38.0, outcome="success", http_status=200),
            ],
            raw_body={"ok": True, "index": 11},
            note="fixture",
        )
    )

    # 2. Raw probe against a follower exposes the 409 leader hint.
    t2 = end - timedelta(minutes=6, seconds=27)
    traces.append(
        RequestResult(
            operation="get",
            mode="raw",
            ok=False,
            started_at=t2,
            finished_at=t2 + timedelta(milliseconds=6),
            duration_ms=6.0,
            key="session:alpha",
            http_status=409,
            error_code="not_leader",
            message="this node is not the leader",
            leader_hint=1,
            node_used=3,
            attempts=[
                _attempt(
                    number=1,
                    started=t2,
                    node_id=3,
                    endpoint="/kv/get",
                    latency_ms=6.0,
                    outcome="not_leader",
                    http_status=409,
                    error_code="not_leader",
                    message="this node is not the leader",
                    leader_hint=1,
                )
            ],
            raw_body={"ok": False, "error": "not_leader", "leaderId": 1, "message": "this node is not the leader"},
            note="fixture",
        )
    )

    # 3. Auto-route set during failover: old leader times out, then discovery lands on Node 2.
    t3 = end - timedelta(minutes=5, seconds=22)
    traces.append(
        RequestResult(
            operation="set",
            mode="auto",
            ok=True,
            started_at=t3,
            finished_at=t3 + timedelta(milliseconds=2471),
            duration_ms=2471.0,
            key="session:gamma",
            request_id=_rid(18),
            http_status=200,
            node_used=2,
            index=18,
            attempts=[
                _attempt(
                    number=1,
                    started=t3,
                    node_id=1,
                    endpoint="/kv/set",
                    latency_ms=2001.0,
                    outcome="timeout",
                    error_code="timeout",
                    message="no response within 2.0 s",
                ),
                _attempt(
                    number=2,
                    started=t3 + timedelta(milliseconds=2001),
                    node_id=2,
                    endpoint="/kv/set",
                    latency_ms=5.0,
                    outcome="not_leader",
                    http_status=409,
                    error_code="not_leader",
                    message="this node is not the leader",
                    leader_hint=1,
                    note="leader hint still pointed at Node 1",
                ),
                _attempt(
                    number=3,
                    started=t3 + timedelta(milliseconds=2466),
                    node_id=2,
                    endpoint="/kv/set",
                    latency_ms=5.0,
                    outcome="success",
                    http_status=200,
                ),
            ],
            raw_body={"ok": True, "index": 18},
            note="fixture",
        )
    )

    # 4. Raw probe during quorum loss: waits out the backend 4 s waiter timeout and surfaces 503.
    t4 = end - timedelta(minutes=3, seconds=57)
    traces.append(
        RequestResult(
            operation="set",
            mode="raw",
            ok=False,
            started_at=t4,
            finished_at=t4 + timedelta(milliseconds=4008),
            duration_ms=4008.0,
            key="audit:last_action",
            request_id=_rid(21),
            http_status=503,
            error_code="unavailable",
            message="timed out waiting for the entry to commit",
            leader_hint=2,
            node_used=2,
            attempts=[
                _attempt(
                    number=1,
                    started=t4,
                    node_id=2,
                    endpoint="/kv/set",
                    latency_ms=4008.0,
                    outcome="unavailable",
                    http_status=503,
                    error_code="unavailable",
                    message="timed out waiting for the entry to commit",
                    leader_hint=2,
                )
            ],
            raw_body={
                "ok": False,
                "error": "unavailable",
                "leaderId": 2,
                "message": "timed out waiting for the entry to commit",
            },
            note="fixture",
        )
    )

    # 5. Auto-route delete replay with the same requestId after recovery.
    t5 = end - timedelta(minutes=2, seconds=44)
    traces.append(
        RequestResult(
            operation="delete",
            mode="auto",
            ok=True,
            started_at=t5,
            finished_at=t5 + timedelta(milliseconds=44),
            duration_ms=44.0,
            key="temp:lock",
            request_id=_rid(23),
            http_status=200,
            node_used=2,
            index=23,
            deleted=False,
            attempts=[
                _attempt(number=1, started=t5, node_id=2, endpoint="/kv/delete", latency_ms=44.0, outcome="success", http_status=200),
            ],
            raw_body={"ok": True, "index": 23, "deleted": False},
            note="fixture",
        )
    )
    return traces


def write_fixture_files(data_dir) -> None:
    """Dev/test helper: write the three persisted fixture snapshots."""

    import json
    from pathlib import Path

    root = Path(data_dir)
    for node_id in (1, 2, 3):
        target = root / f"node-{node_id}"
        target.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(final_persisted_state(node_id), ensure_ascii=False, indent=2) + "\n"
        (target / "raft-state.json").write_text(payload, encoding="utf-8")
