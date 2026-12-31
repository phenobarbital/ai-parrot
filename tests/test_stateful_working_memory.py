"""Offline driver contract checks."""

from __future__ import annotations

import json
from types import ModuleType
from unittest.mock import AsyncMock, MagicMock

import pytest


@pytest.mark.asyncio
async def test_http_driver_outcomes(stateful_working_memory: ModuleType) -> None:
    """Exercise all driver methods with controlled response envelopes."""
    wm = stateful_working_memory
    base_url = "http://127.0.0.1:8080"
    session = MagicMock()
    response = MagicMock(status=200, json=AsyncMock())
    session.post.return_value.__aenter__.return_value = response
    driver = wm.HttpDriver(session, base_url)
    key = "wm_run_12_a"
    other_key = "wm_run_13_b"
    value = {"v": 17}

    def envelope(**fields: object) -> dict[str, object]:
        """Build an envelope correlated to the next POST by default."""
        return {"jsonrpc": "2.0", "id": session.post.call_count + 2, **fields}

    def tool_result(text: str, *, is_error: bool = False) -> dict[str, object]:
        """Build a result with its text in the first block."""
        return {"isError": is_error, "content": [{"type": "text", "text": text}]}

    def assert_request(request_id: int, name: str, arguments: dict[str, object]) -> None:
        """Check the complete request for the previous operation."""
        session.post.assert_called_with(
            f"{base_url}/mcp",
            json={
                "id": request_id,
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
        )

    response.json.return_value = envelope(
        result={
            "isError": False,
            "content": [
                {"type": "text", "text": '{"status": "stored"}'},
                {"type": "text", "text": 'Metadata: {"timestamp": "fixture"}'},
            ],
        },
    )
    await driver.store(key, value)
    assert_request(2, "wm_store_result", {"key": key, "data": value})

    for request_id, status, dropped in ((3, "dropped", True), (4, "not_found", False)):
        response.json.return_value = envelope(result=tool_result(json.dumps({"status": status, "key": key})))
        assert await driver.drop(key) is dropped
        assert_request(request_id, "wm_drop_stored", {"key": key})

    raw_result = tool_result(json.dumps({"raw_data": value}))
    response.json.return_value = envelope(result=raw_result)
    assert await driver.get(key) == value
    assert_request(5, "wm_get_result", {"key": key, "include_raw": True})

    entries = {"entries": [{"key": key}, {"key": other_key}]}
    response.json.return_value = envelope(result=tool_result(json.dumps(entries)))
    assert await driver.keys() == {key, other_key}
    assert_request(6, "wm_list_stored", {})

    for available in ([], [other_key], [other_key, "wm_run_13_c"]):
        missing = f'''Error: Error in wm_get_result: "'{key}' not found. Available: {available}"'''
        response.json.return_value = envelope(result=tool_result(missing, is_error=True))
        assert await driver.get(key) is wm.MISSING

    missing = f'''Error: Error in wm_get_result: "'{key}' not found. Available: []"'''
    for text in (
        missing.replace(key, other_key),
        missing + " unexpected suffix",
        missing.replace("[]", "[invalid]"),
        missing.replace("[]", "['not-ASCII-key']"),
        missing.replace('"', ""),
        "Error: unexpected arguments for 'wm_get_result': unknown",
        "Error: Error in wm_get_result: catalog unavailable",
    ):
        response.json.return_value = envelope(result=tool_result(text, is_error=True))
        with pytest.raises(AssertionError, match=rf"wm_get_result\('{key}'\): MCP tool error"):
            await driver.get(key)

    response.json.return_value = envelope(result=tool_result(missing, is_error=True))
    with pytest.raises(AssertionError, match=rf"wm_drop_stored\('{key}'\): MCP tool error"):
        await driver.drop(key)

    response.json.return_value = envelope(result=tool_result(missing, is_error=True))
    with pytest.raises(AssertionError, match="MCP tool error"):
        await driver.get("wm_run_12.a")

    session.post.side_effect = TimeoutError("fixture timeout")
    with pytest.raises(AssertionError, match=rf"wm_get_result\('{key}'\): HTTP request failed: fixture timeout"):
        await driver.get(key)
    session.post.side_effect = None

    response.status = 503
    with pytest.raises(AssertionError, match=rf"wm_get_result\('{key}'\): HTTP status 503"):
        await driver.get(key)
    response.status = 200

    response.json.side_effect = json.JSONDecodeError("expected JSON", "<html>", 0)
    with pytest.raises(AssertionError, match=rf"wm_get_result\('{key}'\): invalid HTTP response JSON"):
        await driver.get(key)
    response.json.side_effect = None

    for fields, detail in (
        ({"jsonrpc": "1.0", "result": raw_result}, "expected JSON-RPC"),
        ({"id": 0, "result": raw_result}, "response ID"),
        ({"error": {"code": -32603}, "result": raw_result}, "JSON-RPC error"),
        ({"error": None, "result": raw_result}, "JSON-RPC error"),
        ({}, "result object"),
        ({"result": []}, "result object"),
        ({"result": {**raw_result, "isError": 0}}, "boolean isError"),
        ({"result": {"isError": False}}, "content list"),
        ({"result": {**raw_result, "content": {}}}, "content list"),
        ({"result": {**raw_result, "content": []}}, "content list"),
        ({"result": {**raw_result, "content": [None]}}, "first text block"),
        ({"result": {**raw_result, "content": [{"type": "image", "text": "{}"}]}}, "first text block"),
        ({"result": {**raw_result, "content": [{"type": "text", "text": 5}]}}, "string text"),
        ({"result": tool_result("invalid JSON")}, "tool result JSON"),
        ({"result": tool_result("[]")}, "tool result object"),
        ({"result": tool_result("{}")}, "missing raw_data"),
    ):
        response.json.return_value = envelope(**fields)
        with pytest.raises(AssertionError, match=rf"wm_get_result\('{key}'\): .*{detail}"):
            await driver.get(key)

    response.json.return_value = []
    with pytest.raises(AssertionError, match="expected a JSON-RPC object"):
        await driver.get(key)

    response.json.return_value = envelope(id=float(session.post.call_count + 2), result=raw_result)
    with pytest.raises(AssertionError, match="response ID"):
        await driver.get(key)

    response.json.return_value = envelope(result=tool_result('{"status": "not_found"}'))
    with pytest.raises(AssertionError, match=rf"wm_store_result\('{key}'\): expected stored status"):
        await driver.store(key, value)

    for outcome, detail in (
        ({"status": "stored", "key": key}, "invalid status"),
        ({"status": "dropped", "key": other_key}, "wrong key"),
    ):
        response.json.return_value = envelope(result=tool_result(json.dumps(outcome)))
        with pytest.raises(AssertionError, match=rf"wm_drop_stored\('{key}'\): {detail}"):
            await driver.drop(key)

    for outcome in ({}, {"entries": "invalid"}, {"entries": [None]}, {"entries": [{}]}, {"entries": [{"key": 5}]}):
        response.json.return_value = envelope(result=tool_result(json.dumps(outcome)))
        with pytest.raises(AssertionError, match=r"wm_list_stored\(\): .* (entries list|listing entry)"):
            await driver.keys()


@pytest.mark.asyncio
async def test_in_process_driver_outcomes(stateful_working_memory: ModuleType) -> None:
    """Check store, drop, get and key listing without a server."""
    wm = stateful_working_memory
    toolkit = AsyncMock()
    driver = wm.InProcessDriver(toolkit)
    key = "wm_run_12_a"
    other_key = "wm_run_13_b"
    value = {"v": 17}

    toolkit.store_result.return_value = {"status": "stored"}
    await driver.store(key, value)
    toolkit.store_result.assert_awaited_once_with(key=key, data=value)
    toolkit.store_result.return_value = {"status": "not_found"}
    with pytest.raises(AssertionError, match="store_result"):
        await driver.store(key, value)

    toolkit.drop_stored.return_value = {"status": "dropped", "key": key}
    assert await driver.drop(key) is True
    toolkit.drop_stored.assert_awaited_once_with(key=key)
    toolkit.drop_stored.return_value = {"status": "not_found", "key": key}
    assert await driver.drop(key) is False
    toolkit.drop_stored.return_value = {"status": "dropped", "key": other_key}
    with pytest.raises(AssertionError, match="wrong key"):
        await driver.drop(key)
    toolkit.drop_stored.return_value = {"status": "stored", "key": key}
    with pytest.raises(AssertionError, match="invalid status"):
        await driver.drop(key)

    toolkit.get_result.return_value = {"raw_data": value}
    assert await driver.get(key) == value
    toolkit.get_result.assert_awaited_once_with(key=key, include_raw=True)
    toolkit.get_result.return_value = {}
    with pytest.raises(KeyError, match="raw_data"):
        await driver.get(key)

    for available in ([], [other_key], [other_key, "wm_run_13_c"]):
        toolkit.get_result.side_effect = KeyError(f"'{key}' not found. Available: {available}")
        assert await driver.get(key) is wm.MISSING

    for error in (
        KeyError(f"'{other_key}' not found. Available: []"),
        KeyError("catalog unavailable"),
        KeyError(f"'{key}' not found. Available: [invalid]"),
        KeyError(f"'{key}' not found. Available: []", "extra argument"),
    ):
        toolkit.get_result.side_effect = error
        with pytest.raises(KeyError) as raised:
            await driver.get(key)
        assert raised.value is error

    toolkit.list_stored.return_value = {"entries": [{"key": key}, {"key": other_key}]}
    assert await driver.keys() == {key, other_key}
    toolkit.list_stored.assert_awaited_once_with()
    for malformed in ({}, {"entries": "invalid"}, {"entries": [{}]}, {"entries": [{"key": 5}]}):
        toolkit.list_stored.return_value = malformed
        with pytest.raises(AssertionError, match="entries|listing entry"):
            await driver.keys()
