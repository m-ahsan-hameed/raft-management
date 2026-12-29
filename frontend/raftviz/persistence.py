"""Read-only inspection of durable Raft snapshots (``raft-state.json``).

Nothing in this module writes, creates, or deletes files. The backend remains
the authority for validation; this mirror exists so the UI can show a useful
error when a snapshot is corrupt or unreadable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .validation import InputError, summarize_value, validate_json_value

STATE_VERSION = 1
STATE_FILE_NAME = "raft-state.json"


@dataclass
class DiskNodeState:
    node_id: int
    path: Path
    exists: bool = False
    readable: bool = False
    valid: bool = False
    error: str | None = None
    version: int | None = None
    current_term: int | None = None
    voted_for: int | None = None
    log_length: int = 0
    log: list[dict[str, Any]] = field(default_factory=list)
    size_bytes: int | None = None
    modified_at: datetime | None = None
    temp_exists: bool = False

    @property
    def display_name(self) -> str:
        return f"Node {self.node_id}"

    @property
    def entries(self) -> list[dict[str, Any]]:
        return self.log[1:] if self.log else []

    @property
    def op_counts(self) -> dict[str, int]:
        counts = {"set": 0, "delete": 0, "noop": 0}
        for entry in self.entries:
            command = entry.get("command") or {}
            op = command.get("op")
            if op in counts:
                counts[op] += 1
        return counts


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_command(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("command must be an object")
    op = raw.get("op")
    if op == "noop":
        return {"op": "noop"}
    if op not in {"set", "delete"}:
        raise ValueError(f"unknown command op: {raw.get('op')!r}")
    key = raw.get("key")
    if not isinstance(key, str) or key == "":
        raise ValueError("key must be a non-empty string")
    command: dict[str, Any] = {"op": op, "key": key}
    if "requestId" in raw and raw["requestId"] is not None:
        request_id = raw["requestId"]
        if not isinstance(request_id, str) or not (1 <= len(request_id) <= 256):
            raise ValueError("requestId must be a non-empty string of at most 256 characters")
        command["requestId"] = request_id
    if op == "set":
        if "value" not in raw:
            raise ValueError("set requires a value")
        try:
            validate_json_value(raw["value"])
        except InputError as exc:
            raise ValueError(str(exc)) from exc
        command["value"] = raw["value"]
    return command


def validate_persisted_state(raw: Any) -> dict[str, Any]:
    """Validate and normalize a persisted snapshot, mirroring storage.js."""

    if not isinstance(raw, dict):
        raise ValueError("top-level value must be an object")
    if not _is_int(raw.get("version")) or raw.get("version") != STATE_VERSION:
        raise ValueError(f"unsupported version {raw.get('version')!r}")
    current_term = raw.get("currentTerm")
    if not _is_int(current_term) or current_term < 0:
        raise ValueError("currentTerm must be a non-negative integer")
    voted_for = raw.get("votedFor")
    if voted_for is not None and (not _is_int(voted_for) or voted_for <= 0):
        raise ValueError("votedFor must be null or a positive integer")
    raw_log = raw.get("log")
    if not isinstance(raw_log, list) or not raw_log:
        raise ValueError("log must be a non-empty array")

    log: list[dict[str, Any]] = []
    previous_term = 0
    for index, entry in enumerate(raw_log):
        if not isinstance(entry, dict):
            raise ValueError(f"log[{index}] must be an object")
        term = entry.get("term")
        if not _is_int(term) or term < 0:
            raise ValueError(f"log[{index}].term must be a non-negative integer")
        if index == 0:
            if term != 0 or entry.get("command") is not None or "command" not in entry:
                raise ValueError("log[0] must be the sentinel {term: 0, command: null}")
            log.append({"term": 0, "command": None})
            continue
        if term < 1:
            raise ValueError(f"log[{index}].term must be positive")
        if term < previous_term:
            raise ValueError(f"log[{index}].term must not decrease")
        if "command" not in entry:
            raise ValueError(f"log[{index}].command is invalid: command is required")
        try:
            command = _validate_command(entry["command"])
        except ValueError as exc:
            raise ValueError(f"log[{index}].command is invalid: {exc}") from exc
        previous_term = term
        log.append({"term": term, "command": command})

    last_log_term = log[-1]["term"]
    if current_term < last_log_term:
        raise ValueError("currentTerm must be at least the last log term")
    return {
        "version": STATE_VERSION,
        "currentTerm": current_term,
        "votedFor": voted_for,
        "log": log,
    }


def _reject_constant(token: str) -> Any:
    raise ValueError(f"non-finite number {token} is not valid JSON")


class ReadOnlyStateInspector:
    """Reads snapshot files without ever modifying the data directory."""

    def __init__(self, data_dir: Path, node_ids: list[int]) -> None:
        self.data_dir = Path(data_dir)
        self.node_ids = sorted(node_ids)

    def path_for(self, node_id: int) -> Path:
        return self.data_dir / f"node-{node_id}" / STATE_FILE_NAME

    def read_node(self, node_id: int) -> DiskNodeState:
        path = self.path_for(node_id)
        state = DiskNodeState(node_id=node_id, path=path)
        state.temp_exists = path.with_name(path.name + ".tmp").exists()
        try:
            stat = path.stat()
        except FileNotFoundError:
            state.exists = False
            return state
        except OSError as exc:
            state.exists = True
            state.error = f"cannot stat {path.name}: {exc}"
            return state

        state.exists = True
        state.size_bytes = stat.st_size
        state.modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            state.error = f"cannot read {path}: {exc}"
            return state
        state.readable = True
        try:
            raw = json.loads(text, parse_constant=_reject_constant)
        except (json.JSONDecodeError, ValueError) as exc:
            state.error = f"corrupt Raft state: invalid JSON ({exc})"
            return state
        try:
            normalized = validate_persisted_state(raw)
        except ValueError as exc:
            state.error = f"corrupt Raft state: {exc}"
            return state

        state.valid = True
        state.version = normalized["version"]
        state.current_term = normalized["currentTerm"]
        state.voted_for = normalized["votedFor"]
        state.log = normalized["log"]
        state.log_length = len(normalized["log"]) - 1
        return state

    def read_all(self) -> dict[int, DiskNodeState]:
        return {node_id: self.read_node(node_id) for node_id in self.node_ids}


def log_composition_frame(snapshots: dict[int, DiskNodeState]) -> list[dict[str, Any]]:
    """Rows for the composition chart/table; invalid or missing snapshots are flagged."""

    rows: list[dict[str, Any]] = []
    for node_id in sorted(snapshots):
        snap = snapshots[node_id]
        row: dict[str, Any] = {
            "node_id": node_id,
            "valid": bool(snap.valid),
            "exists": bool(snap.exists),
            "noop": 0,
            "set": 0,
            "delete": 0,
            "entries": 0,
            "size_bytes": snap.size_bytes,
            "error": snap.error,
        }
        if snap.valid:
            counts = snap.op_counts
            row.update(
                noop=counts["noop"],
                set=counts["set"],
                delete=counts["delete"],
                entries=snap.log_length,
            )
        rows.append(row)
    return rows


def entry_preview(command: dict[str, Any], *, reveal_values: bool = False, max_chars: int = 64) -> str:
    """Short, safe summary of a log command for tables and tooltips."""

    if command.get("op") == "noop":
        return "—"
    key = str(command.get("key", ""))
    label = f"key {key}"
    if command.get("op") == "set" and "value" in command:
        if reveal_values:
            try:
                rendered = json.dumps(command["value"], ensure_ascii=False)
            except (TypeError, ValueError):
                rendered = summarize_value(command["value"])
        else:
            rendered = summarize_value(command["value"])
        if len(rendered) > max_chars:
            rendered = rendered[: max_chars - 1] + "…"
        return f"{label} = {rendered}"
    return label


def snapshot_entries_frame(
    snapshots: dict[int, DiskNodeState],
    *,
    per_node_limit: int = 50,
    reveal_values: bool = False,
) -> list[dict[str, Any]]:
    """Most recent persisted log entries per readable node (newest first)."""

    rows: list[dict[str, Any]] = []
    for node_id in sorted(snapshots):
        snap = snapshots[node_id]
        if not snap.valid:
            continue
        entries = snap.entries[-per_node_limit:]
        for offset in range(len(entries) - 1, -1, -1):
            index = len(snap.log) - len(entries) + offset
            entry = entries[offset]
            command = entry.get("command") or {}
            rows.append(
                {
                    "node_id": node_id,
                    "index": index,
                    "term": entry.get("term"),
                    "op": command.get("op", "?"),
                    "key": command.get("key", "—"),
                    "request_id": command.get("requestId", "—"),
                    "value": entry_preview(command, reveal_values=reveal_values)
                    if command.get("op") != "noop"
                    else "—",
                }
            )
    return rows


def format_bytes(size: int | None) -> str:
    if size is None:
        return "—"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"
