"""Validation tests mirroring the backend's KV validation rules.

Client-side checks; the server remains the authority.
"""
from __future__ import annotations

import json

import pytest

from raftviz.http_clients import dump_request_body
from raftviz.validation import validate_key, validate_request_id, InputError


# ---- validate_key --------------------------------------------------------------------------------------------

def test_validate_key_valid():
    assert validate_key("my_key") == "my_key"
    assert validate_key("key with spaces") == "key with spaces"


def test_validate_key_empty():
    with pytest.raises(InputError, match="Key must be a non-empty string."):
        validate_key("")


def test_validate_key_not_string():
    with pytest.raises(InputError, match="Key must be a non-empty string."):
        validate_key(123)  # type: ignore


# ---- validate_request_id ---------------------------------------------------------------------------------

def test_validate_request_id_none():
    assert validate_request_id(None) is None


def test_validate_request_id_empty():
    assert validate_request_id("") is None


def test_validate_request_id_valid():
    rid = "my-request-123"
    assert validate_request_id(rid) == rid


def test_validate_request_id_too_long():
    long_id = "a" * 257
    with pytest.raises(InputError, match="requestId must be at most 256 characters"):
        validate_request_id(long_id)


def test_validate_request_id_not_string():
    with pytest.raises(InputError, match="requestId must be a string."):
        validate_request_id(123)  # type: ignore


# ---- dump_request_body -----------------------------------------------------------------------------------

def test_dump_request_body_set():
    body_dict = {"op": "set", "key": "k1", "value": "v1", "requestId": "req-1"}
    result = dump_request_body(body_dict)
    d = json.loads(result)
    assert d["op"] == "set"
    assert d["key"] == "k1"
    assert d["value"] == "v1"
    assert d["requestId"] == "req-1"


def test_dump_request_body_get():
    body_dict = {"op": "get", "key": "k1", "requestId": None}
    result = dump_request_body(body_dict)
    d = json.loads(result)
    assert d["op"] == "get"
    assert d["key"] == "k1"
    assert d["requestId"] is None


def test_dump_request_body_delete():
    body_dict = {"op": "delete", "key": "k1", "requestId": "req-1"}
    result = dump_request_body(body_dict)
    d = json.loads(result)
    assert d["op"] == "delete"
    assert d["key"] == "k1"
    assert d["requestId"] == "req-1"


def test_dump_request_body_set_with_null_value():
    body_dict = {"op": "set", "key": "k1", "value": None, "requestId": "req-1"}
    result = dump_request_body(body_dict)
    d = json.loads(result)
    assert d["op"] == "set"
    assert d["key"] == "k1"
    assert d["value"] is None


def test_dump_request_body_invalid_json_value():
    """Value with NaN/Infinity should be rejected at the Python level."""
    import math
    from raftviz.validation import validate_json_value

    with pytest.raises((ValueError, OverflowError)):
        validate_json_value(float("nan"))  # type: ignore

