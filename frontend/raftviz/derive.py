"""Derived cluster state: verdicts, lag flags, observed events, and trace summaries.

Everything here is computed from /status samples and client-observed request
results. Events are explicitly observations, not backend-internal logs.
"""

from __future__ import annotations

from typing import Iterable

import numpy as np
import pandas as pd

from .models import NodeStatus, ObservedEvent, RequestResult, Verdict

DEFAULT_LAG_CONFIRM_S = 2.5


def _fmt_nodes(ids: Iterable[int]) -> str:
    values = sorted(set(ids))
    if not values:
        return "none"
    if len(values) == 1:
        return f"Node {values[0]}"
    return "Nodes " + ", ".join(str(v) for v in values)


def _fmt_term(term: int | None) -> str:
    return str(int(term)) if term is not None else "?"


def compute_persistent_lag(
    samples_df: pd.DataFrame,
    leader_id: int | None,
    *,
    min_duration_s: float = DEFAULT_LAG_CONFIRM_S,
) -> list[int]:
    """Return followers that have stayed behind the leader's commit for a sustained period.

    A single lagging sample is normal replication jitter and is never flagged.
    Unreachable / inconsistent samples break the trailing run.
    """

    if samples_df is None or samples_df.empty or leader_id is None:
        return []
    df = samples_df
    if "sampled_at" not in df.columns:
        return []
    global_latest = df["sampled_at"].max()
    leader_rows = df[(df["node_id"] == leader_id) & df["reachable"]].copy()
    if leader_rows.empty:
        return []
    leader_rows = leader_rows[["sampled_at", "term", "commit_index"]].rename(
        columns={"term": "_leader_term", "commit_index": "_leader_commit"}
    )
    leader_rows = leader_rows.sort_values("sampled_at").drop_duplicates("sampled_at", keep="last")

    flagged: list[int] = []
    for node_id in sorted(df["node_id"].unique().tolist()):
        if int(node_id) == int(leader_id):
            continue
        node_rows = df[(df["node_id"] == node_id) & df["reachable"]].copy()
        if node_rows.empty:
            continue
        node_rows = node_rows[
            ["sampled_at", "term", "leader_id", "last_applied", "commit_index"]
        ].sort_values("sampled_at")
        merged = pd.merge_asof(
            node_rows,
            leader_rows,
            on="sampled_at",
            direction="backward",
            tolerance=pd.Timedelta(seconds=3.0),
        )
        if merged.empty or pd.isna(merged.iloc[-1]["_leader_commit"]):
            continue
        latest_ts = merged.iloc[-1]["sampled_at"]
        if latest_ts < global_latest - pd.Timedelta(seconds=2.0):
            continue
        consistent = (
            (merged["term"] == merged["_leader_term"])
            & (merged["leader_id"] == leader_id)
            & merged["_leader_commit"].notna()
        )
        behind = consistent & (merged["last_applied"] < merged["_leader_commit"])
        if not bool(behind.iloc[-1]):
            continue
        run_start = len(merged) - 1
        while run_start - 1 >= 0 and bool(behind.iloc[run_start - 1]):
            run_start -= 1
        started_at = merged.iloc[run_start]["sampled_at"]
        if (latest_ts - started_at).total_seconds() >= min_duration_s:
            flagged.append(int(node_id))
    return flagged


def compute_verdict(
    latest: dict[int, NodeStatus],
    node_ids: list[int],
    *,
    persistent_lag_ids: Iterable[int] = (),
    lag_confirm_s: float = DEFAULT_LAG_CONFIRM_S,
) -> Verdict:
    """Infer an honest cluster verdict from the latest local /status observations.

    The verdict separates "reports leader" from "majority confirms leader" and
    never treats a follower's ready=false as an error.
    """

    node_ids = sorted(node_ids)
    total = len(node_ids)
    majority = total // 2 + 1 if total else 1
    reachable = [
        latest[nid]
        for nid in node_ids
        if nid in latest and latest[nid].reachable and latest[nid].role is not None
    ]
    unreachable_ids = [
        nid for nid in node_ids if nid not in latest or not latest[nid].reachable or latest[nid].role is None
    ]
    reachable_ids = [s.node_id for s in reachable]

    def supporters_for(candidate: NodeStatus) -> list[int]:
        return sorted(
            s.node_id
            for s in reachable
            if s.node_id != candidate.node_id
            and s.term == candidate.term
            and s.leader_id == candidate.node_id
        )

    def base_verdict(code: str, title: str, detail: str, severity: str, **kwargs) -> Verdict:
        return Verdict(
            code=code,
            title=title,
            detail=detail,
            severity=severity,
            leader_id=kwargs.pop("leader_id", None),
            leader_term=kwargs.pop("leader_term", None),
            majority=majority,
            total_nodes=total,
            reachable_count=len(reachable),
            evidence_count=kwargs.pop("evidence_count", 0),
            support_ids=kwargs.pop("support_ids", []),
            consistent_ids=kwargs.pop("consistent_ids", []),
            unreachable_ids=kwargs.pop("unreachable_ids", unreachable_ids),
            stale_leader_ids=kwargs.pop("stale_leader_ids", []),
            candidate_ids=kwargs.pop("candidate_ids", []),
            divergent_ids=kwargs.pop("divergent_ids", []),
            persistent_lag_ids=kwargs.pop("persistent_lag_ids", []),
        )

    if not reachable:
        return base_verdict(
            "offline",
            "Cluster offline",
            f"No /status response from any of the {total} configured nodes. Start the cluster or check the configured node URLs.",
            "danger",
        )

    candidates = [s for s in reachable if s.role == "leader"]
    support_map = {s.node_id: supporters_for(s) for s in candidates}
    candidates.sort(
        key=lambda s: (1 + len(support_map[s.node_id]), s.term or 0, s.node_id),
        reverse=True,
    )
    candidate_ids = sorted(s.node_id for s in reachable if s.role == "candidate")
    all_candidate_nodes = [s for s in reachable if s.role == "candidate"]

    if not candidates:
        if all_candidate_nodes:
            names = ", ".join(
                f"Node {s.node_id} (term {_fmt_term(s.term)})" for s in all_candidate_nodes
            )
            return base_verdict(
                "electing",
                "Election in progress",
                f"{names} {'is' if len(all_candidate_nodes) == 1 else 'are'} campaigning for votes. No leader has been observed yet.",
                "info",
                candidate_ids=candidate_ids,
            )
        hinted = sorted({s.leader_id for s in reachable if s.leader_id is not None})
        if hinted:
            names = ", ".join(f"Node {h}" for h in hinted)
            return base_verdict(
                "leader_unreachable",
                "Leader unreachable",
                f"A reachable node names {names} as leader, but {names} is not responding as leader. A re-election is pending.",
                "warn",
                candidate_ids=[],
            )
        return base_verdict(
            "no_leader",
            "No leader observed",
            "Nodes respond to /status, but no leader has been observed. The cluster may still be starting up or waiting for an election.",
            "warn",
        )

    active = candidates[0]
    support_ids = support_map[active.node_id]
    evidence = 1 + len(support_ids)
    consistent_ids = sorted({active.node_id, *support_ids})
    stale_leader_ids = sorted(c.node_id for c in candidates[1:])
    divergent = [
        s
        for s in reachable
        if s.node_id != active.node_id and s.node_id not in support_ids
    ]
    divergent_ids = sorted(s.node_id for s in divergent)
    lag_ids = [
        nid
        for nid in sorted(set(persistent_lag_ids))
        if nid in consistent_ids and nid != active.node_id
    ]
    common = dict(
        leader_id=active.node_id,
        leader_term=active.term,
        evidence_count=evidence,
        support_ids=support_ids,
        consistent_ids=consistent_ids,
        stale_leader_ids=stale_leader_ids,
        candidate_ids=candidate_ids,
        divergent_ids=divergent_ids,
        persistent_lag_ids=lag_ids,
    )

    # 1. Split view / disagreement: multiple leaders, a higher term, or a conflicting leader id.
    multiple_leaders = len(candidates) > 1
    higher_term_nodes = [s for s in divergent if (s.term or 0) > (active.term or 0)]
    same_term_conflict = [
        s
        for s in divergent
        if s.term == active.term and s.leader_id is not None and s.leader_id != active.node_id
    ]
    if multiple_leaders or higher_term_nodes or same_term_conflict:
        if multiple_leaders:
            descriptions = []
            for candidate in candidates:
                sup = support_map[candidate.node_id]
                if 1 + len(sup) >= majority:
                    support_text = f"majority support from {_fmt_nodes([candidate.node_id, *sup])}"
                elif sup:
                    support_text = f"support from {_fmt_nodes([candidate.node_id, *sup])}"
                else:
                    support_text = "no same-term supporters"
                descriptions.append(
                    f"Node {candidate.node_id} reports leader in term {_fmt_term(candidate.term)} with {support_text}"
                )
            detail = "; ".join(descriptions) + "."
            if higher_term_nodes:
                detail += " " + _fmt_nodes(s.node_id for s in higher_term_nodes) + " also reports a higher term than the selected leader."
            detail += f" The selected view is Node {active.node_id} (term {_fmt_term(active.term)})."
        elif higher_term_nodes:
            detail = (
                f"Node {active.node_id} leads term {_fmt_term(active.term)} with support from "
                f"{_fmt_nodes(consistent_ids)}, but {_fmt_nodes(s.node_id for s in higher_term_nodes)} "
                "reports a higher term. The cluster view is changing."
            )
        else:
            detail = (
                f"Node {active.node_id} leads term {_fmt_term(active.term)}, but "
                + "; ".join(
                    f"Node {s.node_id} names Node {s.leader_id} in the same term" for s in same_term_conflict
                )
                + "."
            )
        return base_verdict("nodes_disagree", "Nodes disagree", detail, "warn", **common)

    # 2. Majority confirmation of the reported leader.
    if evidence < majority:
        return base_verdict(
            "quorum_unconfirmed",
            "Quorum unconfirmed",
            f"Node {active.node_id} reports leader in term {_fmt_term(active.term)}, but no other reachable node confirms it in the latest sample. "
            "Without a majority, reads and writes cannot be confirmed (503 unavailable).",
            "warn",
            **common,
        )

    # 3. Leader readiness (current-term entry committed and applied).
    if not active.ready:
        return base_verdict(
            "leader_not_ready",
            "Leader committing current-term entry",
            f"Node {active.node_id} is leader in term {_fmt_term(active.term)} with majority support, "
            "but has not yet committed and applied an entry from this term. Linearizable reads are not being confirmed yet.",
            "warn",
            **common,
        )

    # 4. Degraded: majority serving, but some node is missing, divergent, or persistently behind.
    reasons: list[str] = []
    if unreachable_ids:
        reasons.append(f"{_fmt_nodes(unreachable_ids)} unreachable")
    non_leader_divergent = [s for s in divergent if s.node_id not in stale_leader_ids]
    if non_leader_divergent:
        parts = []
        for s in non_leader_divergent:
            if s.role == "candidate":
                parts.append(f"Node {s.node_id} is campaigning in term {_fmt_term(s.term)}")
            elif s.term is not None and active.term is not None and s.term < active.term:
                parts.append(f"Node {s.node_id} is on older term {int(s.term)}")
            elif s.leader_id != active.node_id:
                hint = f"leader hint {s.leader_id}" if s.leader_id is not None else "no leader hint"
                parts.append(f"Node {s.node_id} has {hint}")
            else:
                parts.append(f"Node {s.node_id} has not confirmed the leader")
        reasons.append("; ".join(parts))
    if lag_ids:
        reasons.append(
            f"{_fmt_nodes(lag_ids)} behind the leader's applied commit for at least {lag_confirm_s:g} s"
        )
    if reasons:
        detail = (
            f"Node {active.node_id} leads term {_fmt_term(active.term)} with majority support from "
            f"{_fmt_nodes(consistent_ids)}. " + "; ".join(reasons) + "."
        )
        return base_verdict("degraded", "Degraded — majority serving", detail, "warn", **common)

    # 5. Healthy observation.
    detail = (
        f"All {total} nodes are reachable and agree on Node {active.node_id} as leader in term "
        f"{_fmt_term(active.term)}. The leader is ready and every node confirms the same leader."
    )
    return base_verdict("healthy", "Observed healthy", detail, "good", **common)


def _int_or_none(value: object) -> int | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return int(value)  # type: ignore[arg-type]


def build_events(samples_df: pd.DataFrame, node_ids: list[int] | None = None) -> list[ObservedEvent]:
    """Derive observed transitions from consecutive /status samples (newest first)."""

    if samples_df is None or samples_df.empty:
        return []
    events: list[ObservedEvent] = []
    ids = sorted(node_ids) if node_ids is not None else sorted(samples_df["node_id"].unique().tolist())
    for raw_id in ids:
        node_id = int(raw_id)
        rows = (
            samples_df[samples_df["node_id"] == node_id]
            .sort_values("sampled_at", kind="stable")
            .to_dict("records")
        )
        for prev, curr in zip(rows, rows[1:]):
            ts = pd.Timestamp(curr["sampled_at"]).to_pydatetime()
            was_reachable = bool(prev["reachable"])
            is_reachable = bool(curr["reachable"])
            if was_reachable and not is_reachable:
                events.append(
                    ObservedEvent(
                        timestamp=ts,
                        node_id=node_id,
                        kind="offline",
                        severity="danger",
                        title=f"Node {node_id} unreachable",
                        detail=str(curr.get("error") or "No /status response"),
                    )
                )
                continue
            if not was_reachable and is_reachable:
                events.append(
                    ObservedEvent(
                        timestamp=ts,
                        node_id=node_id,
                        kind="online",
                        severity="good",
                        title=f"Node {node_id} back online",
                        detail=(
                            f"Reports {curr['role']} in term {_int_or_none(curr['term'])}; "
                            f"commit {_int_or_none(curr['commit_index'])}, applied {_int_or_none(curr['last_applied'])}, "
                            f"log {_int_or_none(curr['log_length'])}"
                        ),
                    )
                )
                continue
            if not was_reachable and not is_reachable:
                continue

            prev_role, curr_role = prev.get("role"), curr.get("role")
            prev_term, curr_term = _int_or_none(prev.get("term")), _int_or_none(curr.get("term"))
            prev_leader, curr_leader = _int_or_none(prev.get("leader_id")), _int_or_none(curr.get("leader_id"))
            role_changed = prev_role != curr_role
            term_changed = prev_term != curr_term
            leader_changed = prev_leader != curr_leader

            if role_changed:
                if curr_role == "leader":
                    title = f"Node {node_id} became leader"
                    severity = "good"
                    detail = f"Leader for term {curr_term}"
                    if term_changed:
                        detail += f" (term advanced from {prev_term})"
                    if prev_role == "follower":
                        detail += "; candidate state was not sampled"
                elif curr_role == "candidate":
                    title = f"Node {node_id} started an election"
                    severity = "warn"
                    detail = f"Term {prev_term} → {curr_term}"
                elif curr_role == "follower":
                    if prev_role == "leader":
                        title = f"Node {node_id} stepped down to follower"
                        severity = "info"
                    elif prev_role == "candidate":
                        title = f"Node {node_id} returned to follower"
                        severity = "info"
                    else:
                        title = f"Node {node_id} is now follower"
                        severity = "info"
                    detail = f"Term {prev_term} → {curr_term}" if term_changed else f"Term {curr_term}"
                else:
                    title = f"Node {node_id}: {prev_role} → {curr_role}"
                    severity = "info"
                    detail = f"Term {prev_term} → {curr_term}" if term_changed else f"Term {curr_term}"
                events.append(
                    ObservedEvent(
                        timestamp=ts,
                        node_id=node_id,
                        kind="role",
                        severity=severity,
                        title=title,
                        detail=detail,
                    )
                )
                continue

            if term_changed:
                events.append(
                    ObservedEvent(
                        timestamp=ts,
                        node_id=node_id,
                        kind="term",
                        severity="info",
                        title=f"Node {node_id} advanced to term {curr_term}",
                        detail=f"Term {prev_term} → {curr_term} between samples",
                    )
                )

            if leader_changed and curr_role == "follower":
                if curr_leader is not None:
                    title = f"Node {node_id} now follows Node {curr_leader}"
                    detail = f"Leader hint in term {curr_term}"
                    severity = "info"
                else:
                    title = f"Node {node_id} has no leader hint"
                    detail = f"Term {curr_term}"
                    severity = "info"
                events.append(
                    ObservedEvent(
                        timestamp=ts,
                        node_id=node_id,
                        kind="leader_hint",
                        severity=severity,
                        title=title,
                        detail=detail,
                    )
                )

    events.sort(key=lambda event: (event.timestamp, event.node_id), reverse=True)
    return events


def attempts_frame(traces: list[RequestResult]) -> pd.DataFrame:
    """Flatten every HTTP attempt from this session's KV operations."""

    records: list[dict] = []
    sequence = 0
    for result in traces:
        for attempt in result.attempts:
            sequence += 1
            records.append(
                {
                    "sequence": sequence,
                    "started_at": attempt.started_at,
                    "operation": result.operation,
                    "mode": result.mode,
                    "key": result.key,
                    "request_id": result.request_id,
                    "node_id": attempt.node_id,
                    "endpoint": attempt.endpoint,
                    "http_status": attempt.http_status,
                    "error_code": attempt.error_code or "",
                    "leader_hint": attempt.leader_hint,
                    "latency_ms": attempt.latency_ms,
                    "outcome": attempt.outcome,
                    "message": attempt.message or "",
                    "note": attempt.note or "",
                    "final_ok": result.ok,
                    "final_duration_ms": result.duration_ms,
                }
            )
    columns = [
        "sequence",
        "started_at",
        "operation",
        "mode",
        "key",
        "request_id",
        "node_id",
        "endpoint",
        "http_status",
        "error_code",
        "leader_hint",
        "latency_ms",
        "outcome",
        "message",
        "note",
        "final_ok",
        "final_duration_ms",
    ]
    return pd.DataFrame.from_records(records, columns=columns)


def session_stats(traces: list[RequestResult]) -> dict[str, float | int]:
    """Summary numbers for the current session's KV operations."""

    operations = len(traces)
    attempts = sum(len(result.attempts) for result in traces)
    ok_count = sum(1 for result in traces if result.ok)
    durations = [result.duration_ms for result in traces]
    redirects = sum(
        1 for result in traces for attempt in result.attempts if attempt.outcome == "redirect"
    )
    conflicts = sum(
        1
        for result in traces
        for attempt in result.attempts
        if attempt.outcome in {"redirect", "not_leader"}
    )
    unavailable = sum(
        1 for result in traces for attempt in result.attempts if attempt.outcome == "unavailable"
    )
    timeouts = sum(1 for result in traces for attempt in result.attempts if attempt.outcome == "timeout")
    return {
        "operations": operations,
        "attempts": attempts,
        "successes": ok_count,
        "failures": operations - ok_count,
        "success_rate": (ok_count / operations) if operations else 0.0,
        "redirects": redirects,
        "conflicts": conflicts,
        "unavailable": unavailable,
        "timeouts": timeouts,
        "p50_duration_ms": round(float(np.percentile(durations, 50)), 1) if durations else 0.0,
        "p95_duration_ms": round(float(np.percentile(durations, 95)), 1) if durations else 0.0,
        "max_duration_ms": round(float(max(durations)), 1) if durations else 0.0,
    }
