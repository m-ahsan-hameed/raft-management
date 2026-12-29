"""HTTP clients for /status polling, client.js-style KV routing, and raw probes."""

from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from .models import ROLES, Attempt, NodeStatus, RequestResult
from .validation import dump_request_body

_DEFAULT_HEADERS = {"content-type": "application/json", "accept": "application/json"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _short_error(exc: BaseException, limit: int = 160) -> str:
    text = str(exc).strip() or exc.__class__.__name__
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _optional_id(value: Any) -> tuple[bool, int | None]:
    """Return (valid, normalized) for votedFor/leaderId fields."""

    if value is None:
        return True, None
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return True, value
    return False, None


def _network_failure(exc: BaseException, timeout_s: float) -> tuple[str, str]:
    if isinstance(exc, httpx.TimeoutException):
        return "timeout", f"no response within {timeout_s:.1f} s"
    if isinstance(exc, httpx.ConnectError):
        detail = _short_error(exc)
        if "refused" in detail.lower() or "connect" in detail.lower():
            return "network_error", "connection refused"
        return "network_error", f"connection failed: {detail}"
    if isinstance(exc, httpx.RemoteProtocolError):
        return "network_error", "connection closed before a complete response"
    return "network_error", _short_error(exc)


def _parse_status(payload: Any) -> dict[str, Any]:
    """Validate and normalize the fields the dashboard relies on."""

    if not isinstance(payload, dict):
        raise ValueError("response is not a JSON object")
    required = (
        "role",
        "term",
        "votedFor",
        "leaderId",
        "commitIndex",
        "lastApplied",
        "logLength",
        "ready",
    )
    missing = [key for key in required if key not in payload]
    if missing:
        raise ValueError(f"missing field(s): {', '.join(missing)}")
    role = payload["role"]
    if role not in ROLES:
        raise ValueError(f"unexpected role {role!r}")
    term = _as_int(payload["term"])
    commit_index = _as_int(payload["commitIndex"])
    last_applied = _as_int(payload["lastApplied"])
    log_length = _as_int(payload["logLength"])
    if term is None or term < 0:
        raise ValueError("term must be a non-negative integer")
    for name, value in (
        ("commitIndex", commit_index),
        ("lastApplied", last_applied),
        ("logLength", log_length),
    ):
        if value is None or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    voted_ok, voted_for = _optional_id(payload["votedFor"])
    leader_ok, leader_id = _optional_id(payload["leaderId"])
    if not voted_ok:
        raise ValueError("votedFor must be null or a positive integer")
    if not leader_ok:
        raise ValueError("leaderId must be null or a positive integer")
    if not isinstance(payload["ready"], bool):
        raise ValueError("ready must be a boolean")
    return {
        "role": role,
        "term": term,
        "voted_for": voted_for,
        "leader_id": leader_id,
        "commit_index": commit_index,
        "last_applied": last_applied,
        "log_length": log_length,
        "ready": payload["ready"],
    }


class StatusPoller:
    """Concurrently calls the local ``GET /status`` endpoint on every configured node."""

    def __init__(
        self,
        nodes: dict[int, str],
        timeout_s: float = 0.4,
        *,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.nodes = dict(nodes)
        self.timeout_s = timeout_s
        self._owns_client = client is None
        self._client = client or httpx.Client(trust_env=False, transport=transport)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def poll_one(self, node_id: int, url: str | None = None) -> NodeStatus:
        url = (url or self.nodes[node_id]).rstrip("/")
        sampled_at = utc_now()
        started = time.perf_counter()
        try:
            response = self._client.get(f"{url}/status", timeout=self.timeout_s)
            latency_ms = (time.perf_counter() - started) * 1000.0
            if response.status_code != 200:
                return NodeStatus(
                    node_id=node_id,
                    sampled_at=utc_now(),
                    reachable=False,
                    latency_ms=round(latency_ms, 2),
                    error=f"HTTP {response.status_code} from /status",
                )
            try:
                payload = response.json()
                fields = _parse_status(payload)
            except ValueError as exc:
                return NodeStatus(
                    node_id=node_id,
                    sampled_at=utc_now(),
                    reachable=False,
                    latency_ms=round(latency_ms, 2),
                    error=f"Invalid /status payload: {exc}",
                )
            return NodeStatus(
                node_id=node_id,
                sampled_at=sampled_at,
                reachable=True,
                latency_ms=round(latency_ms, 2),
                **fields,
            )
        except Exception as exc:  # noqa: BLE001 - every poll failure becomes an offline sample
            latency_ms = (time.perf_counter() - started) * 1000.0
            code, message = _network_failure(exc, self.timeout_s)
            return NodeStatus(
                node_id=node_id,
                sampled_at=utc_now(),
                reachable=False,
                latency_ms=round(latency_ms, 2),
                error=message,
            )

    def poll_all(self) -> list[NodeStatus]:
        node_ids = sorted(self.nodes)
        if not node_ids:
            return []
        workers = min(len(node_ids), 8)
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="status-poll") as pool:
            futures = [pool.submit(self.poll_one, node_id, self.nodes[node_id]) for node_id in node_ids]
            results = [future.result() for future in futures]
        # Share one tick timestamp so timeline lanes and derived intervals line up exactly.
        tick = utc_now()
        for result in results:
            result.sampled_at = tick
        return results


class LeaderAwareKVClient:
    """Python mirror of client.js retry/leader-discovery behavior.

    - Tries the cached leader first, then configured nodes in config order.
    - Follows 409 ``leaderId`` hints with a short redirect delay.
    - Reuses one ``requestId`` for all attempts of one write operation.
    - Never retries 400 ``invalid_request``.
    - Bounds each attempt and the overall operation.
    """

    def __init__(
        self,
        nodes: dict[int, str],
        *,
        overall_timeout_s: float = 10.0,
        attempt_timeout_s: float = 2.0,
        raw_timeout_s: float = 8.0,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        leader_id: int | None = None,
        initial_backoff_s: float = 0.05,
        max_backoff_s: float = 0.3,
        redirect_delay_s: float = 0.02,
    ) -> None:
        self.nodes = dict(sorted(nodes.items()))
        self.overall_timeout_s = overall_timeout_s
        self.attempt_timeout_s = attempt_timeout_s
        self.raw_timeout_s = raw_timeout_s
        self.sleep_fn = sleep_fn
        self.initial_backoff_s = initial_backoff_s
        self.max_backoff_s = max_backoff_s
        self.redirect_delay_s = redirect_delay_s
        self.cached_leader_id = leader_id
        self._owns_client = client is None
        self._client = client or httpx.Client(trust_env=False, transport=transport)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    # ---------- request preparation ----------

    def _prepare(
        self, operation: str, key: str | None, value: Any, request_id: str | None
    ) -> tuple[str, dict[str, Any], bool, str | None]:
        if operation == "get":
            payload: dict[str, Any] = {"key": key}
            return "/kv/get", payload, False, None
        if operation == "set":
            payload = {"key": key, "value": value}
        elif operation == "delete":
            payload = {"key": key}
        else:
            raise ValueError(f"unsupported operation: {operation!r}")
        resolved_id = request_id if request_id is not None else str(uuid.uuid4())
        payload["requestId"] = resolved_id
        return f"/kv/{operation}", payload, True, resolved_id

    def _ordered_nodes(self) -> list[int]:
        cached = self.cached_leader_id
        ordered: list[int] = []
        if cached in self.nodes:
            ordered.append(cached)
        ordered.extend(node_id for node_id in self.nodes if node_id != cached)
        return ordered

    @staticmethod
    def _success_result(
        *,
        operation: str,
        mode: str,
        key: str | None,
        request_id: str | None,
        reply: dict[str, Any],
        http_status: int,
        node_id: int,
        started_at: datetime,
        finished_at: datetime,
        duration_ms: float,
        attempts: list[Attempt],
        note: str | None = None,
    ) -> RequestResult:
        index = _as_int(reply.get("index"))
        found = reply.get("found")
        deleted = reply.get("deleted")
        return RequestResult(
            operation=operation,
            mode=mode,
            ok=True,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=round(duration_ms, 2),
            key=key,
            request_id=request_id,
            http_status=http_status,
            node_used=node_id,
            found=found if isinstance(found, bool) else None,
            has_value="value" in reply,
            value=reply.get("value"),
            index=index,
            deleted=deleted if isinstance(deleted, bool) else None,
            attempts=attempts,
            raw_body=reply,
            note=note,
        )

    @staticmethod
    def _failure_result(
        *,
        operation: str,
        mode: str,
        key: str | None,
        request_id: str | None,
        error_code: str,
        message: str,
        started_at: datetime,
        finished_at: datetime,
        duration_ms: float,
        attempts: list[Attempt],
        http_status: int | None = None,
        leader_hint: int | None = None,
        node_used: int | None = None,
        raw_body: dict[str, Any] | None = None,
        note: str | None = None,
    ) -> RequestResult:
        return RequestResult(
            operation=operation,
            mode=mode,
            ok=False,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=round(duration_ms, 2),
            key=key,
            request_id=request_id,
            http_status=http_status,
            error_code=error_code,
            message=message,
            leader_hint=leader_hint,
            node_used=node_used,
            attempts=attempts,
            raw_body=raw_body,
            note=note,
        )

    # ---------- single HTTP attempt ----------

    def _post(
        self,
        node_id: int,
        endpoint: str,
        raw_body: str,
        budget_s: float,
        attempt_no: int,
    ) -> tuple[Attempt, int | None, dict[str, Any] | None]:
        url = self.nodes[node_id]
        started_at = utc_now()
        started = time.perf_counter()
        try:
            response = self._client.post(
                url + endpoint,
                content=raw_body.encode("utf-8"),
                headers=_DEFAULT_HEADERS,
                timeout=budget_s,
            )
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            reply: dict[str, Any] | None = None
            try:
                parsed = response.json()
                if isinstance(parsed, dict):
                    reply = parsed
            except ValueError:
                reply = None
            attempt = Attempt(
                attempt_no=attempt_no,
                started_at=started_at,
                node_id=node_id,
                url=url,
                endpoint=endpoint,
                latency_ms=latency_ms,
                http_status=response.status_code,
            )
            return attempt, response.status_code, reply
        except Exception as exc:  # noqa: BLE001 - transport errors become trace rows
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            outcome, message = _network_failure(exc, budget_s)
            attempt = Attempt(
                attempt_no=attempt_no,
                started_at=started_at,
                node_id=node_id,
                url=url,
                endpoint=endpoint,
                latency_ms=latency_ms,
                http_status=None,
                error_code=outcome,
                message=message,
                outcome=outcome,
            )
            return attempt, None, None

    # ---------- leader-aware auto routing ----------

    def execute(
        self,
        operation: str,
        *,
        key: str | None = None,
        value: Any = None,
        request_id: str | None = None,
        note: str | None = None,
    ) -> RequestResult:
        endpoint, payload, is_write, resolved_request_id = self._prepare(
            operation, key, value, request_id
        )
        raw_body = dump_request_body(payload)
        started_at = utc_now()
        started = time.monotonic()
        deadline = started + self.overall_timeout_s
        attempts: list[Attempt] = []
        attempt_no = 0
        delay = self.initial_backoff_s
        last_error_code: str | None = None
        last_message: str | None = None
        last_status: int | None = None
        last_hint: int | None = None
        last_body: dict[str, Any] | None = None
        last_node: int | None = None

        while time.monotonic() < deadline:
            redirected = False
            for node_id in self._ordered_nodes():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                budget = max(0.001, min(self.attempt_timeout_s, remaining))
                attempt_no += 1
                attempt, status, reply = self._post(node_id, endpoint, raw_body, budget, attempt_no)
                attempts.append(attempt)
                last_node = node_id

                if status is None:
                    last_error_code = attempt.error_code or "unavailable"
                    last_message = attempt.message
                    last_status = None
                    last_hint = None
                    last_body = None
                    continue

                if reply is not None and reply.get("ok") is True:
                    self.cached_leader_id = node_id
                    attempt.outcome = "success"
                    attempt.message = None
                    finished_at = utc_now()
                    duration_ms = (time.monotonic() - started) * 1000.0
                    return self._success_result(
                        operation=operation,
                        mode="auto",
                        key=key,
                        request_id=resolved_request_id,
                        reply=reply,
                        http_status=status,
                        node_id=node_id,
                        started_at=started_at,
                        finished_at=finished_at,
                        duration_ms=duration_ms,
                        attempts=attempts,
                        note=note,
                    )

                reply_error = reply.get("error") if reply is not None else None
                reply_message = reply.get("message") if reply is not None else None
                if not isinstance(reply_message, str) or not reply_message:
                    reply_message = (
                        f"HTTP {status}" if reply is not None else f"HTTP {status} with invalid JSON body"
                    )

                if status == 400 or reply_error == "invalid_request":
                    attempt.outcome = "client_error"
                    attempt.error_code = "invalid_request"
                    attempt.message = reply_message
                    attempt.leader_hint = None
                    finished_at = utc_now()
                    duration_ms = (time.monotonic() - started) * 1000.0
                    return self._failure_result(
                        operation=operation,
                        mode="auto",
                        key=key,
                        request_id=resolved_request_id,
                        error_code="invalid_request",
                        message=reply_message,
                        started_at=started_at,
                        finished_at=finished_at,
                        duration_ms=duration_ms,
                        attempts=attempts,
                        http_status=status,
                        leader_hint=None,
                        node_used=node_id,
                        raw_body=reply,
                        note=note,
                    )

                if reply_error == "not_leader":
                    raw_hint = reply.get("leaderId") if reply is not None else None
                    hint = _as_int(raw_hint)
                    if hint is not None and hint <= 0:
                        hint = None
                    attempt.error_code = "not_leader"
                    attempt.message = reply_message
                    attempt.leader_hint = hint
                    last_error_code = "not_leader"
                    last_message = reply_message
                    last_status = status
                    last_hint = hint
                    last_body = reply
                    if hint is not None and hint != node_id and hint in self.nodes:
                        self.cached_leader_id = hint
                        attempt.outcome = "redirect"
                        attempt.note = f"leader hint → Node {hint}"
                        redirected = True
                        break
                    attempt.outcome = "not_leader"
                    if hint is None:
                        self.cached_leader_id = None
                        attempt.note = "no leader hint"
                    elif hint not in self.nodes:
                        attempt.note = f"leader hint {hint} is not configured"
                    else:
                        attempt.note = f"leader hint points at Node {hint} itself"
                    continue

                # Unavailable, other server error, or malformed success body.
                code = reply_error if isinstance(reply_error, str) and reply_error else "http_error"
                if status >= 500 and code == "http_error":
                    attempt.outcome = "server_error"
                elif code == "unavailable":
                    attempt.outcome = "unavailable"
                else:
                    attempt.outcome = "http_error"
                attempt.error_code = code
                attempt.message = reply_message
                attempt.leader_hint = _as_int(reply.get("leaderId")) if reply is not None else None
                if attempt.leader_hint is not None and attempt.leader_hint <= 0:
                    attempt.leader_hint = None
                last_error_code = code
                last_message = reply_message
                last_status = status
                last_hint = attempt.leader_hint
                last_body = reply
                continue

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if redirected:
                self.sleep_fn(min(self.redirect_delay_s, remaining))
                continue
            self.sleep_fn(min(delay, remaining))
            delay = min(delay * 2, self.max_backoff_s)

        finished_at = utc_now()
        duration_ms = (time.monotonic() - started) * 1000.0
        return self._failure_result(
            operation=operation,
            mode="auto",
            key=key,
            request_id=resolved_request_id,
            error_code=last_error_code or "unavailable",
            message=last_message or "no leader available within the operation deadline",
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
            attempts=attempts,
            http_status=last_status,
            leader_hint=last_hint if last_hint is not None else self.cached_leader_id,
            node_used=last_node,
            raw_body=last_body,
            note=note,
        )

    # ---------- raw single-node diagnostic probe ----------

    def probe_once(
        self,
        node_id: int,
        operation: str,
        *,
        key: str | None = None,
        value: Any = None,
        request_id: str | None = None,
        timeout_s: float | None = None,
    ) -> RequestResult:
        if node_id not in self.nodes:
            raise ValueError(f"node {node_id} is not configured")
        endpoint, payload, is_write, resolved_request_id = self._prepare(
            operation, key, value, request_id
        )
        raw_body = dump_request_body(payload)
        budget = timeout_s if timeout_s is not None else self.raw_timeout_s
        started_at = utc_now()
        started = time.monotonic()
        attempt, status, reply = self._post(node_id, endpoint, raw_body, budget, 1)
        attempts = [attempt]
        finished_at = utc_now()
        duration_ms = (time.monotonic() - started) * 1000.0

        if status is None:
            return self._failure_result(
                operation=operation,
                mode="raw",
                key=key,
                request_id=resolved_request_id,
                error_code=attempt.error_code or "timeout",
                message=attempt.message or "request failed",
                started_at=started_at,
                finished_at=finished_at,
                duration_ms=duration_ms,
                attempts=attempts,
                node_used=node_id,
            )

        if reply is not None and reply.get("ok") is True:
            attempt.outcome = "success"
            return self._success_result(
                operation=operation,
                mode="raw",
                key=key,
                request_id=resolved_request_id,
                reply=reply,
                http_status=status,
                node_id=node_id,
                started_at=started_at,
                finished_at=finished_at,
                duration_ms=duration_ms,
                attempts=attempts,
            )

        reply_error = reply.get("error") if reply is not None else None
        reply_message = reply.get("message") if reply is not None else None
        if not isinstance(reply_message, str) or not reply_message:
            reply_message = f"HTTP {status}" if reply is not None else f"HTTP {status} with invalid JSON body"
        hint = _as_int(reply.get("leaderId")) if reply is not None else None
        if hint is not None and hint <= 0:
            hint = None

        if status == 400 or reply_error == "invalid_request":
            attempt.outcome = "client_error"
            code = "invalid_request"
        elif reply_error == "not_leader":
            attempt.outcome = "not_leader"
            code = "not_leader"
        elif reply_error == "unavailable" or status == 503:
            attempt.outcome = "unavailable"
            code = reply_error or "unavailable"
        elif status >= 500:
            attempt.outcome = "server_error"
            code = reply_error or "internal_error"
        else:
            attempt.outcome = "http_error"
            code = reply_error or "not_found" if status == 404 else (reply_error or "http_error")

        attempt.error_code = code
        attempt.message = reply_message
        attempt.leader_hint = hint
        return self._failure_result(
            operation=operation,
            mode="raw",
            key=key,
            request_id=resolved_request_id,
            error_code=code,
            message=reply_message,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
            attempts=attempts,
            http_status=status,
            leader_hint=hint,
            node_used=node_id,
            raw_body=reply,
        )
