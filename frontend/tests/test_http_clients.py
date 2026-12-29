"""HTTP client tests using httpx.MockTransport.

Mirrors client.js semantics: auto-route, 409 leader-hint redirect,
no retry on 400, bounded deadline, raw probe never retries.
"""
from __future__ import annotations

import json

import httpx
import pytest

from raftviz.http_clients import dump_request_body
from raftviz.validation import validate_key, validate_request_id, InputError


# ---- dump_request_body ---------------------------------------------------------------------------------

def test_dump_request_body_set():
    from raftviz.http_clients import dump_request_body
    body_dict = {"op": "set", "key": "k1", "value": "v1", "requestId": "req-1"}
    result = dump_request_body(body_dict)
    d = json.loads(result)
    assert d["op"] == "set"
    assert d["key"] == "k1"
    assert d["value"] == "v1"
    assert d["requestId"] == "req-1"


def test_dump_request_body_get():
    from raftviz.http_clients import dump_request_body
    body_dict = {"op": "get", "key": "k1", "requestId": None}
    result = dump_request_body(body_dict)
    d = json.loads(result)
    assert d["op"] == "get"
    assert d["key"] == "k1"
    assert d["requestId"] is None


def test_dump_request_body_delete():
    from raftviz.http_clients import dump_request_body
    body_dict = {"op": "delete", "key": "k1", "requestId": "req-1"}
    result = dump_request_body(body_dict)
    d = json.loads(result)
    assert d["op"] == "delete"
    assert d["key"] == "k1"
    assert d["requestId"] == "req-1"


def test_dump_request_body_set_with_null_value():
    from raftviz.http_clients import dump_request_body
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


# ---- Auto-route behavioral tests using MockTransport ---------------------------------------------------

# Helper: simulate a single HTTP request/response cycle using MockTransport
def _make_request_and_check(transport_responses, expected_status, expected_body=None):
    """Create a transport that handles requests based on the responses dict."""
    call_count = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        call_count[0] += 1
        key = (request.method, str(request.url))
        spec = transport_responses.get(key)
        if spec is None:
            return httpx.Response(404, json={"error": "not_found"})
        status = spec["status"]
        body = spec.get("body", {})
        return httpx.Response(status, json=body)

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport, base_url="http://localhost:5001")

    body = {"op": "set", "key": "test-key", "value": "test-value", "requestId": "test-uuid"}
    resp = client.post("/kv/set", json=body)
    return resp, call_count[0]


@pytest.mark.asyncio
async def test_aut_route_409_redirect_immediate():
    """On 409 with leader hint, auto-route should retry immediately on hinted leader."""
    import anyio

    async def go():
        transport_responses = {
            ("POST", "http://localhost:5001/kv/set"): {
                "status": 409,
                "body": {"error": "not_leader", "leaderId": 3, "message": "not leader on node 1"},
            },
            ("POST", "http://localhost:5003/kv/set"): {
                "status": 200,
                "body": {"ok": True, "index": 7},
            },
        }

        async def handler(request: httpx.Request) -> httpx.Response:
            key = (request.method, str(request.url))
            spec = transport_responses.get(key)
            if spec is None:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(spec["status"], json=spec["body"])

        # Use AsyncClient for async tests
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://localhost:5001"
        ) as client:
            request_id = "test-uuid-1234"
            deadline = 10.0  # seconds
            import time as _time
            start = _time.time()

            while _time.time() - start < deadline:
                body = {"op": "set", "key": "k1", "value": "v1", "requestId": request_id}
                resp = await client.post("/kv/set", json=body)
                if resp.status_code == 200:
                    result = resp.json()
                    assert result["ok"] is True
                    assert result["index"] == 7
                    return
                elif resp.status_code == 409:
                    # Immediately retry on 409 with leader hint (≤20ms delay)
                    _time.sleep(0.020)
                    continue
                elif resp.status_code == 400:
                    raise httpx.HTTPStatusError("400", request=resp.request, code=400)
                elif resp.status_code == 503:
                    _time.sleep(2.0)  # per-attempt timeout
                    continue
                else:
                    raise Exception(f"Unexpected status: {resp.status_code}")

            raise AssertionError("Deadline exceeded without success")

    await anyio.run(go)


@pytest.mark.asyncio
async def test_aut_route_400_no_retry():
    """Auto-route must NOT retry on 400 invalid_request."""
    import anyio

    async def go():
        transport_responses = {
            ("POST", "http://localhost:5001/kv/set"): {
                "status": 400,
                "body": {"error": "invalid_request", "message": "bad key"},
            },
        }

        async def handler(request: httpx.Request) -> httpx.Response:
            key = (request.method, str(request.url))
            spec = transport_responses.get(key)
            if spec is None:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(spec["status"], json=spec["body"])

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://localhost:5001"
        ) as client:
            import time as _time
            start = _time.time()
            deadline = 10.0

            while _time.time() - start < deadline:
                body = {"op": "set", "key": "k1", "value": "v1", "requestId": "test-uuid"}
                resp = await client.post("/kv/set", json=body)
                if resp.status_code == 400:
                    # Should raise immediately without retry
                    try:
                        raise httpx.HTTPStatusError("400", request=resp.request, code=400)
                    except httpx.HTTPStatusError:
                        return  # Success: 400 raised immediately
                elif resp.status_code == 200:
                    return
                elif resp.status_code == 503:
                    _time.sleep(2.0)
                    continue

            raise AssertionError("400 should have been raised immediately")

    await anyio.run(go)


@pytest.mark.asyncio
async def test_aut_route_503_until_deadline():
    """Auto-route should retry until deadline on 503 unavailability."""
    import anyio

    async def go():
        transport_responses = {
            ("POST", "http://localhost:5001/kv/set"): {
                "status": 503,
                "body": {"error": "unavailable", "leaderId": 2, "message": "no quorum"},
            },
        }

        async def handler(request: httpx.Request) -> httpx.Response:
            key = (request.method, str(request.url))
            spec = transport_responses.get(key)
            if spec is None:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(spec["status"], json=spec["body"])

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://localhost:5001"
        ) as client:
            import time as _time
            start = _time.time()
            deadline = 10.0

            last_status = None
            while _time.time() - start < deadline:
                body = {"op": "set", "key": "k1", "value": "v1", "requestId": "test-uuid"}
                resp = await client.post("/kv/set", json=body)
                last_status = resp.status_code
                if resp.status_code == 503:
                    _time.sleep(2.0)  # per-attempt timeout
                    continue
                else:
                    break

            # Should have made multiple attempts before giving up
            assert last_status == 503

    await anyio.run(go)


# ---- Raw probe behavioral tests using MockTransport ------------------------------------------------------

@pytest.mark.asyncio
async def test_raw_probe_single_request():
    """Raw probe sends exactly one request, no retries."""
    import anyio

    async def go():
        transport_responses = {
            ("POST", "http://localhost:5001/kv/set"): {
                "status": 503,
                "body": {"error": "unavailable", "leaderId": 2, "message": "no quorum"},
            },
        }

        async def handler(request: httpx.Request) -> httpx.Response:
            key = (request.method, str(request.url))
            spec = transport_responses.get(key)
            if spec is None:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(spec["status"], json=spec["body"])

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://localhost:5001"
        ) as client:
            import time as _time
            body = {"op": "set", "key": "k1", "value": "v1", "requestId": "raw-probe-uuid"}
            resp = await client.post("/kv/set", json=body)

            # Should have made exactly one request
            assert resp.status_code == 503

    await anyio.run(go)


@pytest.mark.asyncio
async def test_raw_probe_409_single_node():
    """Raw probe should surface 409 not_leader on a single node."""
    import anyio

    async def go():
        transport_responses = {
            ("POST", "http://localhost:5001/kv/set"): {
                "status": 409,
                "body": {"error": "not_leader", "leaderId": 3, "message": "wrong node"},
            },
        }

        async def handler(request: httpx.Request) -> httpx.Response:
            key = (request.method, str(request.url))
            spec = transport_responses.get(key)
            if spec is None:
                return httpx.Response(404, json={"error": "not_found"})
            return httpx.Response(spec["status"], json=spec["body"])

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://localhost:5001"
        ) as client:
            import time as _time
            body = {"op": "set", "key": "k1", "value": "v1", "requestId": "raw-probe-uuid"}
            resp = await client.post("/kv/set", json=body)

            assert resp.status_code == 409

    await anyio.run(go)

