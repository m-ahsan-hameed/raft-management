"""Client-side helpers mirroring the backend's KV validation rules.

The server remains the authority. These helpers prevent obvious mistakes and
produce clear messages before a request is sent.
"""

from __future__ import annotations

import json
import math
import sys
from typing import Any

MAX_DEPTH = 100
MAX_REQUEST_ID_LENGTH = 256
_MAX_FINITE = sys.float_info.max


class InputError(ValueError):
    """Invalid form input, raised before any HTTP request is made."""


def validate_key(key: Any) -> str:
    if not isinstance(key, str) or key == "":
        raise InputError("Key must be a non-empty string.")
    return key


def validate_request_id(request_id: Any) -> str | None:
    if request_id is None or request_id == "":
        return None
    if not isinstance(request_id, str):
        raise InputError("requestId must be a string.")
    if len(request_id) > MAX_REQUEST_ID_LENGTH:
        raise InputError(f"requestId must be at most {MAX_REQUEST_ID_LENGTH} characters.")
    return request_id


def _reject_constant(token: str) -> Any:
    raise InputError(f"{token} is not valid JSON; values must contain only finite numbers.")


def parse_json_value(text: str) -> Any:
    """Parse the Set value editor. Empty input is an error (JSON ``null`` must be typed)."""

    if text is None or not str(text).strip():
        raise InputError('Value is required. Enter valid JSON such as "hello", 42, null, or {"count": 2}.')
    try:
        value = json.loads(text, parse_constant=_reject_constant)
    except InputError:
        raise
    except json.JSONDecodeError as exc:
        raise InputError(f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}.") from exc
    validate_json_value(value)
    return value


def validate_json_value(value: Any, *, _depth: int = 0, _seen: set[int] | None = None) -> None:
    """Mirror kv.js ``assertJsonValue`` for values built in Python."""

    if _depth > MAX_DEPTH:
        raise InputError(f"Value is nested too deeply (limit {MAX_DEPTH}).")
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        if abs(value) > _MAX_FINITE:
            raise InputError("Values must contain only finite numbers.")
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise InputError("Values must contain only finite numbers.")
        return
    if isinstance(value, (list, dict)):
        seen = _seen if _seen is not None else set()
        object_id = id(value)
        if object_id in seen:
            raise InputError("Value must not contain circular references.")
        seen.add(object_id)
        try:
            if isinstance(value, list):
                for item in value:
                    validate_json_value(item, _depth=_depth + 1, _seen=seen)
            else:
                for key, item in value.items():
                    if not isinstance(key, str):
                        raise InputError("JSON object keys must be strings.")
                    validate_json_value(item, _depth=_depth + 1, _seen=seen)
        finally:
            seen.discard(object_id)
        return
    raise InputError("Value must be a JSON-serializable value.")


def summarize_value(value: Any) -> str:
    """Short type summary shown beneath the JSON editor."""

    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return f"string · {len(value)} chars"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return f"array · {len(value)} items"
    if isinstance(value, dict):
        return f"object · {len(value)} keys"
    return type(value).__name__


def dump_request_body(body: dict[str, Any]) -> str:
    """Serialize a request body with the same restrictions as JSON.stringify."""

    try:
        return json.dumps(body, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise InputError(f"Request body is not valid JSON: {exc}") from exc
