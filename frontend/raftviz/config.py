"""Frontend configuration, resolved from the same environment variables as the backend."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

FRONTEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = FRONTEND_ROOT.parent
FIXTURE_DATA_DIR = FRONTEND_ROOT / "fixtures" / "data"

DEFAULT_NODES: dict[int, str] = {
    1: "http://localhost:5001",
    2: "http://localhost:5002",
    3: "http://localhost:5003",
}


@dataclass(frozen=True)
class FrontendConfig:
    """Resolved, immutable frontend settings for one dashboard process."""

    nodes: dict[int, str]
    data_dir: Path
    poll_interval: float = 1.0
    status_timeout: float = 0.4
    overall_timeout: float = 10.0
    attempt_timeout: float = 2.0
    raw_probe_timeout: float = 8.0
    backend_request_timeout_s: float = 4.0
    max_samples: int = 1800
    max_traces: int = 500
    preview: bool = False

    @property
    def node_ids(self) -> list[int]:
        return sorted(self.nodes)

    @property
    def majority(self) -> int:
        return len(self.nodes) // 2 + 1

    def node_label(self, node_id: int) -> str:
        return f"Node {node_id}"


def _parse_nodes(raw: str | None) -> dict[int, str]:
    if not raw:
        return dict(DEFAULT_NODES)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"RAFT_CONFIG is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict) or not parsed:
        raise ValueError("RAFT_CONFIG must be a non-empty JSON object mapping node IDs to URLs")
    nodes: dict[int, str] = {}
    for raw_id, url in parsed.items():
        try:
            node_id = int(raw_id)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"RAFT_CONFIG node id {raw_id!r} is not an integer") from exc
        if node_id <= 0 or not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise ValueError(f"RAFT_CONFIG entry for node {raw_id!r} is invalid")
        nodes[node_id] = url.rstrip("/")
    return dict(sorted(nodes.items()))


def _resolve_data_dir(raw: str | None) -> Path:
    if not raw:
        return REPO_ROOT / "data"
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        # The README starts nodes from the project root; resolve relative paths the same way.
        candidate = REPO_ROOT / candidate
    return candidate.resolve()


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def load_config(*, preview: bool | None = None) -> FrontendConfig:
    """Load frontend settings from the environment.

    ``RAFT_CONFIG``, ``RAFT_DATA_DIR``, and ``RAFT_REQUEST_TIMEOUT_MS`` mirror the
    backend variables. Preview mode is selected with ``RAFTVIZ_PREVIEW=1``.
    """

    if preview is None:
        preview = os.environ.get("RAFTVIZ_PREVIEW", "").strip().lower() in {"1", "true", "yes", "on"}

    nodes = _parse_nodes(os.environ.get("RAFT_CONFIG"))
    request_timeout_s = _float_env("RAFT_REQUEST_TIMEOUT_MS", 4000.0) / 1000.0
    raw_probe_timeout = max(6.0, request_timeout_s + 2.0)

    return FrontendConfig(
        nodes=nodes,
        data_dir=FIXTURE_DATA_DIR if preview else _resolve_data_dir(os.environ.get("RAFT_DATA_DIR")),
        raw_probe_timeout=raw_probe_timeout,
        backend_request_timeout_s=request_timeout_s,
        preview=preview,
    )
