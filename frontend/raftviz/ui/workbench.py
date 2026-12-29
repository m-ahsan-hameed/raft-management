"""KV Workbench — run and understand KV operations through the real leader-only protocol."""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import streamlit as st

from ..charts import session_latency_figure
from ..derive import attempts_frame, session_stats
from ..models import RequestResult
from ..theme import plt
from ..validation import (
    InputError,
    parse_json_value,
    summarize_value,
    validate_key,
    validate_request_id,
)
from . import ensure_session_defaults, fmt_clock, get_runtime, local_now, new_request_id
from .components import chip, dot, empty_state, esc, html_table, kpi_grid, live_pill, notice, page_header
from .runtime import Runtime

DESCRIPTION = (
    "Perform <code>set</code>, <code>get</code>, and <code>delete</code> against the real leader-only KV API. "
    "Auto-route mirrors <code>client.js</code> (cached leader, 409 redirects, backoff, one requestId per write); "
    "raw probe sends one diagnostic request to one node and never retries."
)

_OP_OPTIONS = ["Set", "Get", "Delete"]
_MODE_OPTIONS = ["auto", "raw"]

_OUTCOME_KIND = {
    "success": "good",
    "redirect": "warn",
    "not_leader": "warn",
    "unavailable": "danger",
    "timeout": "danger",
    "network_error": "danger",
    "client_error": "candidate",
    "server_error": "danger",
    "http_error": "danger",
    "unknown": "neutral",
}


def render() -> None:
    runtime = get_runtime()
    ensure_session_defaults(runtime)
    _apply_pending()

    st.markdown(
        page_header("KV Workbench", "Run & trace KV operations", DESCRIPTION, right_html=live_pill(runtime)),
        unsafe_allow_html=True,
    )
    if runtime.preview:
        st.markdown(
            notice(
                "<b>Preview mode — KV calls are disabled.</b> The form, result card, trace table, latency chart and "
                "session keys below are populated from synthetic fixture traces in <span class='mono'>raftviz/fixtures.py</span>. "
                "Editing fields only changes local form state; no request is sent. Run without "
                "<span class='mono'>RAFTVIZ_PREVIEW</span> to call a real cluster.",
                kind="warn",
            ),
            unsafe_allow_html=True,
        )

    _render_context_strip(runtime)

    left, right = st.columns([6.9, 5.1], gap="medium")
    with left:
        _render_form(runtime)
    with right:
        _render_result_column(runtime)

    _render_trace_section(runtime)
    _render_explainers()


# --------------------------------------------------------------------------- state helpers


def _apply_pending() -> None:
    pending = st.session_state.pop("_wb_pending", None)
    if isinstance(pending, dict):
        for key, value in pending.items():
            st.session_state[key] = value


def _set_pending(**values: Any) -> None:
    st.session_state["_wb_pending"] = dict(values)


def _snapshot(latest: dict) -> dict[int, dict[str, Any]]:
    snap: dict[int, dict[str, Any]] = {}
    for node_id, sample in latest.items():
        snap[int(node_id)] = {
            "reachable": bool(sample.reachable),
            "role": sample.role,
            "term": sample.term,
            "log_length": sample.log_length,
            "commit_index": sample.commit_index,
            "last_applied": sample.last_applied,
        }
    return snap


def _refresh_after(runtime: Runtime) -> None:
    """Poll /status once after a KV call so before/after indices come from fresh samples."""

    try:
        runtime.monitor.poll_once()
    except Exception:  # noqa: BLE001 - the operation result matters more than this snapshot
        pass


def _truncate(text: str, limit: int = 72) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _watch_summary(result: RequestResult, value: Any) -> str:
    if result.ok:
        if result.operation == "set":
            index = result.index if result.index is not None else "?"
            return _truncate(f"{summarize_value(value)} → index {index}", 64)
        if result.operation == "delete":
            deleted = "true" if result.deleted else "false"
            index = result.index if result.index is not None else "?"
            return f"deleted: {deleted} → index {index}"
        if result.operation == "get":
            if result.found:
                return _truncate(f"found · {summarize_value(result.value)}", 64)
            return "not found"
        return "ok"
    code = result.error_code or "error"
    prefix = f"{result.http_status} {code}" if result.http_status is not None else code
    message = result.message or result.note or ""
    return _truncate(f"{prefix} · {message}" if message else prefix, 78)


# --------------------------------------------------------------------------- context strip


def _render_context_strip(runtime: Runtime) -> None:
    samples = runtime.samples()
    latest = runtime.latest()
    verdict = runtime.verdict(latest, samples)
    last_poll = runtime.monitor.last_poll_at or runtime.monitor.store.last_sample_time()
    part_verdict = f"<b>{esc(verdict.title)}</b> — {esc(_short_verdict(verdict))}"
    bits = [
        f"<span>{dot(verdict.severity)} <b>Snapshot {esc(fmt_clock(last_poll))} local</b></span>",
        f"<span>{part_verdict}</span>",
    ]
    if not runtime.preview and runtime.monitor.kv_client is not None:
        cached = runtime.monitor.kv_client.cached_leader_id
        cache_text = f"Node {cached}" if cached in runtime.node_ids else "none yet"
        bits.append(f"<span>Auto-route cache: <span class='mono'>{esc(cache_text)}</span></span>")
    else:
        bits.append("<span>Fixture snapshot</span>")
    st.markdown('<div class="context-strip">' + '<span class="sep">/</span>'.join(bits) + "</div>", unsafe_allow_html=True)


def _short_verdict(verdict) -> str:
    if verdict.leader_id is not None:
        return (
            f"Node {verdict.leader_id} reported leader in term {verdict.leader_term}; "
            f"quorum evidence {verdict.evidence_count} of {verdict.majority}; reachable {verdict.reachable_count} of {verdict.total_nodes}."
        )
    return (
        f"No active leader observed; reachable {verdict.reachable_count} of {verdict.total_nodes}; "
        f"quorum needs {verdict.majority}."
    )


# --------------------------------------------------------------------------- form


def _render_form(runtime: Runtime) -> None:
    ss = st.session_state
    with st.container(border=True):
        st.markdown(
            '<div class="form-panel-title">Operation</div>'
            '<div class="form-panel-sub">Client-side checks mirror the backend; the server always remains the authority.</div>',
            unsafe_allow_html=True,
        )

        st.segmented_control(
            "Operation",
            _OP_OPTIONS,
            key="wb_op",
            required=True,
            label_visibility="collapsed",
            width="stretch",
        )
        op = str(ss.get("wb_op") or "Set").lower()

        st.segmented_control(
            "Mode",
            _MODE_OPTIONS,
            key="wb_mode",
            required=True,
            format_func=lambda v: "Auto-route · mirrors client.js" if v == "auto" else "Raw single-node probe",
            label_visibility="collapsed",
            width="stretch",
        )
        mode = str(ss.get("wb_mode") or "auto")

        if mode == "raw":
            st.selectbox(
                "Target node",
                options=runtime.node_ids,
                key="wb_node",
                format_func=lambda nid: f"Node {nid} · {runtime.config.nodes.get(nid, '')}",
            )
            st.markdown(
                '<div class="form-caption"><b>Diagnostic only.</b> Exactly one request to the selected node — no redirects, '
                "no retries. Timeout "
                f"<b>{runtime.config.raw_probe_timeout:g} s</b> (longer than the backend "
                f"{runtime.config.backend_request_timeout_s:g} s waiter timeout) so real "
                "<span class='mono'>409</span>/<span class='mono'>503</span> response bodies are visible.</div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="form-caption"><b>Mirrors client.js.</b> Cached leader first, then nodes in config order. '
                "On <span class='mono'>409</span> jump to the hinted leader (≤20 ms). Retry with backoff 50→300 ms "
                f"within a <b>{runtime.config.overall_timeout:g} s</b> deadline; each attempt gets "
                f"<b>{runtime.config.attempt_timeout:g} s</b>. Reads retry freely; writes reuse one requestId.</div>",
                unsafe_allow_html=True,
            )

        st.text_input("Key", key="wb_key", placeholder="e.g. session:alpha")
        key_text = str(ss.get("wb_key") or "")
        try:
            validate_key(key_text)
            key_error = None
        except InputError as exc:
            key_error = str(exc)
        if key_error:
            st.markdown(f'<div class="field-msg err">{esc(key_error)}</div>', unsafe_allow_html=True)
        elif key_text:
            st.markdown(
                f'<div class="field-msg ok">Valid key · <span class="mono">{len(key_text)}</span> chars · exact, case-sensitive</div>',
                unsafe_allow_html=True,
            )

        if op == "set":
            st.text_area("Value (JSON)", key="wb_value", height=132, placeholder='{"user": "ada"}')
            value_text = str(ss.get("wb_value") or "")
            value_error: str | None = None
            value_summary: str | None = None
            try:
                parsed_value = parse_json_value(value_text)
                value_summary = summarize_value(parsed_value)
            except InputError as exc:
                value_error = str(exc)
            vcols = st.columns([8.3, 2.7], vertical_alignment="center")
            with vcols[0]:
                if value_error:
                    st.markdown(f'<div class="field-msg err">{esc(value_error)}</div>', unsafe_allow_html=True)
                else:
                    st.markdown(
                        f'<div class="field-msg ok">Valid JSON · {esc(value_summary or "")} · finite numbers only, depth ≤ 100</div>',
                        unsafe_allow_html=True,
                    )
            with vcols[1]:
                if st.button("Format JSON", key="wb_format", width="stretch", disabled=bool(value_error), help="Pretty-print the value editor"):
                    try:
                        parsed = parse_json_value(value_text)
                        formatted = json.dumps(parsed, indent=2, ensure_ascii=False, allow_nan=False)
                    except InputError:
                        pass
                    else:
                        _set_pending(wb_value=formatted)
                    st.rerun()

        if op in {"set", "delete"}:
            rid_text = str(ss.get("wb_request_id") or "")
            try:
                validate_request_id(rid_text)
                rid_error = None
            except InputError as exc:
                rid_error = str(exc)
            st.text_input("requestId", key="wb_request_id", placeholder="auto-generated UUID if left empty")
            if rid_error:
                st.markdown(f'<div class="field-msg err">{esc(rid_error)}</div>', unsafe_allow_html=True)
            else:
                st.markdown(
                    '<div class="field-msg ok">Generated once per write and reused on every retry. A fresh UUID is issued '
                    "after each run; paste a custom id (≤256 chars) to test replay semantics.</div>",
                    unsafe_allow_html=True,
                )
        elif op == "get":
            st.markdown(
                '<div class="field-msg ok"><span class="mono">get</span> sends only <span class="mono">{key}</span> — no requestId '
                "is involved and reads are safe to retry on any node.</div>",
                unsafe_allow_html=True,
            )

        form_error = ss.get("wb_error")
        if form_error:
            st.markdown(
                notice(f"<b>Not sent.</b> {esc(form_error)}", kind="danger"),
                unsafe_allow_html=True,
            )

        run_label = f"Run {op} · auto-route" if mode == "auto" else f"Run raw probe · Node {ss.get('wb_node', '?')}"
        clicked = st.button(
            run_label,
            key="wb_run",
            type="primary",
            width="stretch",
            disabled=runtime.preview,
            help=(
                "KV calls are disabled in preview mode"
                if runtime.preview
                else "Sends the operation and records every HTTP attempt in the trace below"
            ),
        )
        if runtime.preview:
            st.markdown(
                '<div class="form-caption">Run is disabled in preview mode. Switch off '
                "<span class='mono'>RAFTVIZ_PREVIEW</span> to enable real requests.</div>",
                unsafe_allow_html=True,
            )
        if clicked:
            _run_operation(runtime, replay=False)


# --------------------------------------------------------------------------- execution


def _run_operation(runtime: Runtime, *, replay: bool) -> None:
    ss = st.session_state
    if runtime.preview:
        return
    last_write = ss.get("wb_last_write")
    if replay and not last_write:
        return

    try:
        if replay:
            op = str(last_write["operation"])
            key = str(last_write["key"])
            value = last_write.get("value") if op == "set" else None
            resolved_rid = last_write.get("request_id")
            mode = str(last_write.get("mode") or "auto")
            node = int(last_write.get("node_id") or runtime.node_ids[0])
            if mode == "raw" and node not in runtime.node_ids:
                node = runtime.node_ids[0]
        else:
            op = str(ss.get("wb_op") or "Set").lower()
            mode = str(ss.get("wb_mode") or "auto")
            key = validate_key(ss.get("wb_key", ""))
            value = parse_json_value(ss.get("wb_value", "")) if op == "set" else None
            resolved_rid = (
                validate_request_id(ss.get("wb_request_id", "")) if op in {"set", "delete"} else None
            )
            node = int(ss.get("wb_node") or runtime.node_ids[0])
            if mode == "raw" and node not in runtime.node_ids:
                node = runtime.node_ids[0]
            if op in {"set", "delete"} and resolved_rid is None:
                resolved_rid = new_request_id()
    except InputError as exc:
        ss["wb_error"] = str(exc)
        st.rerun()
        return

    before = _snapshot(runtime.latest())
    client = runtime.monitor.kv_client
    try:
        if mode == "raw":
            spinner_text = f"Raw probe → Node {node} · single attempt, no retries…"
            with st.spinner(spinner_text):
                result = client.probe_once(
                    node,
                    op,
                    key=key,
                    value=value if op == "set" else None,
                    request_id=resolved_rid if op in {"set", "delete"} else None,
                )
        else:
            spinner_text = "Auto-routing the operation · following leader hints, reusing requestId…"
            with st.spinner(spinner_text):
                result = client.execute(
                    op,
                    key=key,
                    value=value if op == "set" else None,
                    request_id=resolved_rid if op in {"set", "delete"} else None,
                )
    except Exception as exc:  # noqa: BLE001 - unexpected client failure should not crash the page
        ss["wb_error"] = f"Operation could not be executed: {_truncate(str(exc), 200)}"
        st.rerun()
        return

    _refresh_after(runtime)
    after = _snapshot(runtime.latest())

    try:
        runtime.monitor.store.add_trace(result)
    except Exception:  # noqa: BLE001
        pass

    ss["wb_error"] = None
    ss["wb_last_result"] = result
    ss["wb_run_meta"] = {
        "before": before,
        "after": after,
        "replayed": bool(replay),
        "preview": False,
    }

    if op in {"set", "delete"}:
        if replay and last_write:
            original_index = last_write.get("original_index")
            ss["wb_run_meta"]["original_index"] = original_index
        else:
            original_index = result.index
        ss["wb_last_write"] = {
            "operation": op,
            "key": key,
            "value": value if op == "set" else None,
            "request_id": result.request_id or resolved_rid,
            "mode": mode,
            "node_id": result.node_used if result.node_used is not None else node,
            "original_index": original_index,
        }
    else:
        # A get is not a write; keep the previous write available for replay, but remember its index.
        pass

    keys = dict(ss.get("wb_keys") or {})
    entry: dict[str, Any] = {
        "op": op,
        "ok": bool(result.ok),
        "summary": _watch_summary(result, value),
        "index": result.index,
        "mode": mode,
        "node_id": result.node_used if result.node_used is not None else node,
    }
    if op in {"set", "delete"} and result.request_id:
        entry["request_id"] = result.request_id
    keys[key] = entry
    ss["wb_keys"] = keys

    if op in {"set", "delete"} and not replay:
        _set_pending(wb_request_id=new_request_id())
    st.rerun()


# --------------------------------------------------------------------------- result card


def _status_badge(result: RequestResult) -> tuple[str, str]:
    code = result.error_code or ""
    if result.ok:
        return f"{result.http_status or 200} OK", "good"
    if code == "invalid_request" or result.http_status == 400:
        return "400 invalid_request", "candidate"
    if code == "not_leader" or result.http_status == 409:
        return "409 not_leader", "warn"
    if code == "unavailable" or result.http_status == 503:
        return "503 unavailable", "danger"
    if result.http_status is None:
        if code == "timeout":
            return "client timeout", "danger"
        if code == "network_error":
            return "network error", "danger"
        return code or "no response", "danger"
    if result.http_status == 404:
        return f"404 {code or 'not_found'}", "warn"
    if result.http_status >= 500:
        return f"{result.http_status} {code or 'server_error'}", "danger"
    return f"{result.http_status} {code or 'error'}", "warn"


def _result_tone(result: RequestResult) -> str:
    if result.ok:
        return "ok"
    if result.mode == "auto":
        return "err"
    if result.http_status == 409 or result.http_status == 404 or result.error_code == "not_leader":
        return "warn"
    return "err"


def _pretty_json(value: Any) -> str:
    try:
        return json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        return str(value)


def _delta_text(result: RequestResult, meta: dict[str, Any]) -> str | None:
    node = result.node_used
    if node is None:
        return None
    before = (meta.get("before") or {}).get(int(node))
    after = (meta.get("after") or {}).get(int(node))
    if not before or not after:
        return None
    if not before.get("reachable") or not after.get("reachable"):
        return None

    def fmt(value: Any) -> str:
        return "—" if value is None else str(int(value))

    return (
        f"Observed on Node {node} · logLength {fmt(before.get('log_length'))} → {fmt(after.get('log_length'))} · "
        f"commitIndex {fmt(before.get('commit_index'))} → {fmt(after.get('commit_index'))} · "
        f"lastApplied {fmt(before.get('last_applied'))} → {fmt(after.get('last_applied'))} · "
        f"term {fmt(before.get('term'))} → {fmt(after.get('term'))} "
        "(GET /status before and after, sampled by this frontend)"
    )


def _result_card_html(runtime: Runtime, result: RequestResult, meta: dict[str, Any] | None) -> str:
    meta = meta or {}
    badge_text, badge_kind = _status_badge(result)
    tone = _result_tone(result)
    op = result.operation
    mode_label = "AUTO-ROUTE" if result.mode == "auto" else f"RAW PROBE · NODE {result.node_used if result.node_used is not None else '?'}"
    op_line = f"{op.upper()} · {mode_label}"

    body = ""
    headline = ""
    sub = ""
    replay_note = ""
    note_html = ""

    if result.ok and op == "set":
        headline = "Committed & applied"
        index = result.index if result.index is not None else "?"
        sub = (
            f"Log index <b>{esc(index)}</b> was persisted by the leader, replicated to a majority, committed and "
            "applied to the KV map before this 200 returned."
        )
        body = f'<div class="result-big"><b>{esc(index)}</b><span>committed log index</span></div>'
    elif result.ok and op == "delete":
        headline = "Committed & applied"
        index = result.index if result.index is not None else "?"
        deleted = result.deleted
        sub = (
            f"Log index <b>{esc(index)}</b> was committed and applied. <b>deleted</b> reports whether the key existed "
            "when this requestId was first applied."
        )
        if deleted is True:
            deleted_html = chip("deleted: true · key existed and was removed", "good")
        elif deleted is False:
            deleted_html = chip("deleted: false · key was not present (no-op)", "neutral")
        else:
            deleted_html = chip("deleted: unknown", "neutral")
        body = (
            f'<div class="result-big"><b>{esc(index)}</b><span>committed log index</span></div>'
            f'<div class="key-chips">{deleted_html}</div>'
        )
    elif result.ok and op == "get":
        if result.found:
            headline = "Found"
            sub = "Quorum-confirmed read on the leader from applied KV state."
            body = f'<div class="result-value">{esc(_pretty_json(result.value))}</div>'
        else:
            headline = "Not found"
            sub = "The leader confirmed a majority and applied state; this key is absent. HTTP 200 with found:false is a valid answer, not an error."
            body = '<div class="result-value">{"found": false}</div>'
    else:
        code = result.error_code or "error"
        message = result.message or ""
        if code == "invalid_request" or result.http_status == 400:
            headline = "Rejected by the backend"
            sub = f"{esc(message)} — <b>400 responses are never retried</b>, in auto-route and raw mode alike."
        elif code == "not_leader":
            headline = "Not leader"
            hint = f"Node {result.leader_hint}" if result.leader_hint is not None else "null (no leader known yet)"
            if result.mode == "raw":
                sub = (
                    f"Node {result.node_used} refused the request. Its leader hint is <b>{esc(hint)}</b>. "
                    "The raw probe does not redirect or retry — switch to Auto-route to follow the hint, or probe the hinted node."
                )
            else:
                sub = (
                    f"Auto-route did not reach a leader before the deadline. Last hint: <b>{esc(hint)}</b>. "
                    f"{esc(message)}."
                )
        elif code == "unavailable" or result.http_status == 503:
            headline = "Unavailable — not confirmed"
            hint = f"Node {result.leader_hint}" if result.leader_hint is not None else "none"
            if result.mode == "raw":
                sub = (
                    f"Node {result.node_used} held the request for {result.duration_ms:,.0f} ms and answered 503 "
                    f"(<span class='mono'>{esc(message or 'unavailable')}</span>; leader hint {esc(hint)}). "
                    "A node can keep reporting <b>role: leader</b> locally while it cannot confirm a majority."
                )
            else:
                sub = (
                    f"Auto-route retried until its {runtime.config.overall_timeout:g} s deadline and ended with 503 "
                    f"(<span class='mono'>{esc(message or 'unavailable')}</span>; leader hint {esc(hint)}). "
                    "Writes reused the same requestId on every attempt. A leader can keep reporting <b>role: leader</b> "
                    "locally while it lacks quorum; check the uncommitted tail on Command Center."
                )
        elif code == "timeout":
            headline = "Client timed out"
            if result.mode == "raw":
                sub = (
                    f"No HTTP response arrived within the raw probe timeout ({runtime.config.raw_probe_timeout:g} s). "
                    "The node may be stopped or hung; the request may or may not have been processed."
                )
            else:
                sub = (
                    f"No HTTP response arrived within the per-attempt timeout ({runtime.config.attempt_timeout:g} s) before "
                    "the deadline. The node may be stopped or hung."
                )
        elif code == "network_error":
            headline = "Network error"
            sub = (
                f"The connection failed before an HTTP response ({esc(message or 'connection failed')}). "
                "The node is probably not listening on its configured URL."
            )
        elif code in {"server_error", "internal_error"} or (result.http_status or 0) >= 500:
            headline = "Backend error"
            sub = f"The backend answered HTTP {result.http_status} with {esc(code)}: {esc(message)}. This is unexpected for KV endpoints."
        elif code == "not_found" or result.http_status == 404:
            headline = "Unexpected 404"
            sub = (
                f"{esc(message or 'not found')} — a 404 usually means the configured URL is not a compatible Raft KV node "
                "(route mismatch)."
            )
        else:
            headline = "Request failed"
            sub = f"{esc(code)} · {esc(message or 'no further detail')}"

        if result.mode == "raw":
            note_html = (
                '<div class="result-note"><b>Raw probe.</b> One request, one node, no redirects and no retries. '
                "The HTTP status, JSON body and latency on this card are exactly what that node answered.</div>"
            )

    if result.is_write and result.request_id:
        replay_note = (
            '<div class="result-raw">Retries of this operation reuse <span class="mono">requestId '
            f"{esc(result.request_id)}</span>. Dedupe happens at apply time; the HTTP response carries no duplicate flag.</div>"
        )
    if meta.get("replayed"):
        extra = ""
        if result.ok and result.index is not None:
            extra = " The index shown is this replay's entry index, which is normally higher than the first run's index."
            original_index = meta.get("original_index")
            if original_index is not None:
                extra += f" First run returned index {original_index}; this replay returned index {result.index}."
        replay_note += (
            '<div class="result-note"><b>Same requestId replayed.</b> The KV state is not mutated a second time, but '
            "resubmission appends a new log entry and returns the cached result (for deletes, the original "
            "<span class='mono'>deleted</span> value)." + extra + "</div>"
        )
    if meta.get("preview"):
        replay_note += (
            '<div class="result-note"><b>Preview fixture.</b> This result was generated from fixture data, not from a live '
            "cluster. KV calls are disabled while preview mode is on.</div>"
        )

    # Meta grid.
    node_text = f"Node {result.node_used}" if result.node_used is not None else "—"
    duration = f"{result.duration_ms:,.1f} ms"
    if result.duration_ms >= 1000:
        duration += f" ({result.duration_ms / 1000:.2f} s)"
    hint_text = f"Node {result.leader_hint}" if result.leader_hint is not None else "—"
    status_text = str(result.http_status) if result.http_status is not None else "no HTTP response"
    rid_text = result.request_id if result.request_id else ("not sent (read)" if op == "get" else "—")
    meta_items = [
        ("Key", f'<span class="mono">{esc(result.key or "—")}</span>', True),
        ("Node used", node_text, False),
        ("Duration (client-observed)", duration, True),
        ("Attempts", str(len(result.attempts)), False),
        ("requestId", f'<span class="mono">{esc(rid_text)}</span>', True),
        ("Leader hint", hint_text, False),
        ("HTTP status", status_text, False),
        ("Mode", "Auto-route (client.js-like)" if result.mode == "auto" else "Raw single-node probe", False),
    ]
    meta_html = "".join(
        f'<div><span class="k">{esc(label)}</span><span class="v{" mono" if mono else ""}">{value}</span></div>'
        for label, value, mono in meta_items
    )
    delta = _delta_text(result, meta)
    delta_html = f'<div class="result-raw">{esc(delta)}</div>' if delta else ""

    return (
        f'<div class="result-card {tone}">'
        '<div class="result-head">'
        f'<div><div class="result-op">{esc(op_line)}</div><div class="result-status">{esc(headline)}</div>'
        f'<div class="result-sub">{sub}</div></div>'
        f'<div style="flex-shrink:0;">{chip(badge_text, badge_kind)}</div>'
        "</div>"
        f"{body}"
        f'<div class="result-meta">{meta_html}</div>'
        f"{delta_html}"
        f"{replay_note}"
        f"{note_html}"
        "</div>"
    )


def _render_result_column(runtime: Runtime) -> None:
    ss = st.session_state
    result: RequestResult | None = ss.get("wb_last_result")
    meta: dict[str, Any] | None = ss.get("wb_run_meta")

    if result is None:
        st.markdown(
            empty_state(
                "No operation yet",
                "Fill in the form and run an operation. The result card, raw response, observed index changes and replay "
                "controls appear here, and every HTTP attempt is recorded in the request trace below.",
            ),
            unsafe_allow_html=True,
        )
    else:
        st.markdown(_result_card_html(runtime, result, meta), unsafe_allow_html=True)
        if result.raw_body is not None:
            with st.expander("Raw JSON response body", expanded=False):
                st.code(_pretty_json(result.raw_body), language="json")

    last_write = ss.get("wb_last_write")
    if last_write:
        if last_write.get("operation") == "set":
            write_desc = f"set <span class='mono'>{esc(last_write.get('key'))}</span> = <span class='mono'>{esc(_truncate(_pretty_json(last_write.get('value')), 48))}</span>"
        else:
            write_desc = f"delete <span class='mono'>{esc(last_write.get('key'))}</span>"
        rcols = st.columns([3.6, 6.4], vertical_alignment="center")
        with rcols[0]:
            replay_clicked = st.button(
                "Replay same requestId",
                key="wb_replay",
                width="stretch",
                disabled=runtime.preview,
                help="Re-run the last write with its existing requestId" + (" (disabled in preview)" if runtime.preview else ""),
            )
        with rcols[1]:
            st.markdown(
                f'<div class="table-caption">Replays the last write only: {write_desc} · '
                f'<span class="mono">{esc(last_write.get("mode"))}</span> · requestId '
                f'<span class="mono">{esc(last_write.get("request_id"))}</span></div>',
                unsafe_allow_html=True,
            )
        if replay_clicked:
            _run_operation(runtime, replay=True)

    _render_session_keys(runtime)


def _render_session_keys(runtime: Runtime) -> None:
    ss = st.session_state
    keys: dict[str, dict[str, Any]] = dict(ss.get("wb_keys") or {})
    with st.container(border=True):
        st.markdown(
            '<div class="panel-head" style="padding:0 0 4px 0;">'
            '<div class="panel-title">Session keys</div>'
            '<div class="panel-sub">local watchlist · not a cluster key list</div>'
            "</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="table-caption" style="margin-top:0;margin-bottom:8px;">Keys you have touched in this browser session '
            "only. The backend has no key-listing endpoint, so this is never a cluster inventory — values and existence can "
            "be stale if another client changes them. <b>Get</b> always refetches from the leader.</div>",
            unsafe_allow_html=True,
        )
        if not keys:
            st.markdown(
                empty_state(
                    "No keys watched yet",
                    "Run an operation and its key appears here with the last observed outcome. Click a watched key to prefill the form.",
                    small=True,
                ),
                unsafe_allow_html=True,
            )
            return

        chips = []
        for key, entry in keys.items():
            ok = bool(entry.get("ok"))
            summary = str(entry.get("summary") or "")
            chips.append(
                '<span class="key-chip">'
                f'{dot("good" if ok else "warn")}'
                f'<span class="kk">{esc(key)}</span>'
                f'<span class="km">{esc(str(entry.get("op", "")).upper())} · {esc(summary)}</span>'
                "</span>"
            )
        st.markdown('<div class="key-chips">' + "".join(chips) + "</div>", unsafe_allow_html=True)

        visible = list(reversed(list(keys.items())))[:8]
        st.markdown('<div class="form-caption" style="margin-top:8px;"><b>Prefill form</b> with a watched key (loads its last op, mode and node):</div>', unsafe_allow_html=True)
        grid = st.columns(2)
        op_caps = {"set": "Set", "get": "Get", "delete": "Delete"}
        for idx, (key, entry) in enumerate(visible):
            op_value = str(entry.get("op") or "get").lower()
            label = f"{op_caps.get(op_value, 'Get')} · {_truncate(key, 24)}"
            with grid[idx % 2]:
                if st.button(label, key=f"wb_prefill_{idx}", width="stretch"):
                    pending: dict[str, Any] = {
                        "wb_key": key,
                        "wb_op": op_caps.get(op_value, "Get"),
                        "wb_error": None,
                    }
                    if entry.get("mode") in {"auto", "raw"}:
                        pending["wb_mode"] = entry["mode"]
                    if entry.get("node_id") in runtime.node_ids:
                        pending["wb_node"] = entry["node_id"]
                    _set_pending(**pending)
                    st.rerun()
        if st.button("Clear watchlist", key="wb_clear_keys", width="stretch"):
            ss["wb_keys"] = {}
            ss["wb_error"] = None
            st.rerun()


# --------------------------------------------------------------------------- trace + chart


def _render_trace_section(runtime: Runtime) -> None:
    traces = runtime.traces()
    frame = attempts_frame(traces)

    st.markdown(
        '<div class="section-head"><div class="section-title">Request trace</div>'
        '<div class="section-sub">Every HTTP attempt made by this dashboard in this session — redirects, backoff retries, '
        "timeouts and final outcomes. Timings are <b>client-observed</b>, not server-side Raft RPC latency.</div></div>",
        unsafe_allow_html=True,
    )

    if frame.empty:
        st.markdown(
            empty_state(
                "No requests recorded yet",
                "Run an operation in auto-route or raw mode. Each HTTP attempt then appears here with node, endpoint, "
                "HTTP status or error class, leader hint, latency and outcome.",
            ),
            unsafe_allow_html=True,
        )
    else:
        records = frame.tail(40).to_dict("records")
        rows = []
        for rec in records:
            outcome = str(rec["outcome"])
            kind = _OUTCOME_KIND.get(outcome, "neutral")
            status = rec["http_status"]
            status_text = str(int(status)) if pd.notna(status) else "—"
            err_text = str(rec["error_code"] or "")
            http_cell = f'<span class="mono">{esc(status_text)}</span>'
            if err_text:
                http_cell += f'<span class="sub">{esc(err_text)}</span>'
            hint = rec["leader_hint"]
            hint_text = f"Node {int(hint)}" if pd.notna(hint) else "—"
            note_parts = []
            if rec["note"]:
                note_parts.append(str(rec["note"]))
            if rec["message"]:
                note_parts.append(str(rec["message"]))
            note = " · ".join(note_parts)
            rows.append(
                [
                    (f'<span class="mono">{int(rec["sequence"])}</span>', "num"),
                    (f'<span class="mono">{esc(fmt_clock(rec["started_at"]))}</span>', "mono"),
                    (
                        f'{esc(str(rec["operation"]).upper())}<span class="sub">{"auto" if rec["mode"] == "auto" else "raw"}</span>',
                        "strong",
                    ),
                    (f'<span class="mono">N{int(rec["node_id"])}</span>', ""),
                    (f'<span class="mono">{esc(rec["endpoint"])}</span>', "mono"),
                    (http_cell, ""),
                    (esc(hint_text), ""),
                    (f'{float(rec["latency_ms"]):,.1f}', "num"),
                    (chip(outcome.replace("_", " "), kind), ""),
                    (f'<span class="faint">{esc(_truncate(note, 90))}</span>' if note else '<span class="faint">—</span>', ""),
                ]
            )
        headers = [
            ("#", "num"),
            ("time (local)", ""),
            ("op · mode", ""),
            ("node", ""),
            ("endpoint", ""),
            ("HTTP / error", ""),
            ("hint", ""),
            ("ms", "num"),
            ("outcome", ""),
            ("note / message", ""),
        ]
        table = html_table(headers, rows, scroll_class="tall")
        shown = len(records)
        total_attempts = len(frame)
        cap = (
            f"<b>{total_attempts}</b> attempt{'s' if total_attempts != 1 else ''} across <b>{len(traces)}</b> "
            f"operation{'s' if len(traces) != 1 else ''} in this session · showing the latest {shown} · newest last. "
            "The trace lives in memory (ring buffer of "
            f"{runtime.config.max_traces} operations) and resets when the dashboard process restarts."
        )
        st.markdown(table + f'<div class="table-caption">{cap}</div>', unsafe_allow_html=True)

    chart_col, summary_col = st.columns([7.0, 5.0], gap="medium")
    with chart_col:
        chart_traces = traces[-24:]
        fig = session_latency_figure(chart_traces, figsize=(7.4, 3.85))
        st.pyplot(fig, width="stretch")
        plt.close(fig)
        if len(traces) > len(chart_traces):
            st.markdown(
                f'<div class="table-caption">Chart shows the most recent {len(chart_traces)} operations of {len(traces)} in this session.</div>',
                unsafe_allow_html=True,
            )
    with summary_col:
        stats = session_stats(traces)
        ops = int(stats["operations"])
        rate = float(stats["success_rate"]) * 100.0
        conflicts = int(stats["conflicts"])
        redirects = int(stats["redirects"])
        unavailable = int(stats["unavailable"])
        timeouts = int(stats["timeouts"])
        items = [
            {
                "label": "Operations",
                "value": str(ops),
                "sub": f"{int(stats['successes'])} succeeded · {int(stats['failures'])} failed",
                "tone": "",
                "mono": True,
            },
            {
                "label": "Success rate",
                "value": f"{rate:.0f}%" if ops else "—",
                "sub": "per operation, all modes",
                "tone": "good" if ops and rate == 100.0 else ("warn" if ops else ""),
                "mono": True,
            },
            {
                "label": "Attempts",
                "value": str(int(stats["attempts"])),
                "sub": (f"{int(stats['attempts']) / ops:.1f} HTTP requests per operation" if ops else "no requests yet"),
                "tone": "",
                "mono": True,
            },
            {
                "label": "409 conflicts",
                "value": str(conflicts),
                "sub": f"{redirects} followed a leader hint immediately",
                "tone": "warn" if conflicts else "",
                "mono": True,
            },
            {
                "label": "503 / timeouts",
                "value": f"{unavailable} / {timeouts}",
                "sub": "attempts answering 503 · attempts without a response",
                "tone": "danger" if (unavailable or timeouts) else "",
                "mono": True,
            },
            {
                "label": "Duration p50 / p95",
                "value": f"{float(stats['p50_duration_ms']):,.0f} / {float(stats['p95_duration_ms']):,.0f} ms" if ops else "—",
                "sub": f"max {float(stats['max_duration_ms']):,.0f} ms · whole operation, client-observed" if ops else "no operations yet",
                "tone": "",
                "mono": True,
            },
        ]
        st.markdown(kpi_grid(items), unsafe_allow_html=True)


# --------------------------------------------------------------------------- explainers


def _render_explainers() -> None:
    st.markdown(
        '<div class="section-head"><div class="section-title">How to read this</div>'
        '<div class="section-sub">Three protocol facts behind the result card and trace.</div></div>',
        unsafe_allow_html=True,
    )
    cards = [
        (
            "What a 200 write means",
            "The leader appends the command to its log, persists its state, and replicates the entry with "
            "<code>appendEntries</code>. Once a majority stores it, <code>commitIndex</code> advances and the leader "
            "applies it to the KV map. Only then does <code>POST /kv/set</code> or <code>delete</code> return 200 — so a "
            "200 means <b>committed and applied</b>, not merely appended. If quorum is lost, the entry can sit in the "
            "uncommitted tail while the request ends in 503.",
        ),
        (
            "Why reads go through the leader",
            "<code>get</code> is not a local map lookup on any node. The leader first confirms leadership with a majority "
            "(ReadIndex-style barrier), waits until state is applied through <code>commitIndex</code>, then reads. Without "
            "quorum, reads fail with 503 after the backend waiter timeout. Followers answer 409 <code>not_leader</code> "
            "with a <code>leaderId</code> hint — that hint can be stale or point at a node that is itself isolated.",
        ),
        (
            "requestId, retries &amp; replay",
            "Every write carries one requestId, reused across every retry of that operation. Deduplication happens at "
            "<b>apply time</b>: replaying the same requestId does not mutate KV state again, but it can still append a new "
            "log entry. The response returns the cached result (deletes return the original <code>deleted</code> value) "
            "with the new entry's <code>index</code>. The HTTP response contains no <code>duplicate</code> flag, so this UI "
            "never claims to have observed one.",
        ),
    ]
    cols = st.columns(3, gap="medium")
    for col, (title, body) in zip(cols, cards):
        with col:
            st.markdown(f'<div class="ref-card"><h4>{title}</h4><p>{body}</p></div>', unsafe_allow_html=True)
