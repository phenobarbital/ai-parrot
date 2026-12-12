"""Offline regressions for FEAT-1015 Converse round limits."""

from __future__ import annotations

import copy
import inspect
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch

import pytest

from parrot.clients.amazon.bedrock import BedrockConverseClient
from parrot.clients.amazon.nova import NovaClient
from parrot.clients.budget_scope import BudgetRegistry
from parrot.core.exceptions import BudgetExhausted
from parrot.models.token_budget import TokenBudgetPolicy


def _tool_round(tool_use_id: str, usage: dict, tool_name: str = "t") -> dict:
    return {
        "stopReason": "tool_use",
        "output": {
            "message": {
                "role": "assistant",
                "content": [{"toolUse": {"toolUseId": tool_use_id, "name": tool_name, "input": {}}}],
            }
        },
        "usage": usage,
    }


def _final_round(usage: dict, text: str = "done") -> dict:
    return {
        "stopReason": "end_turn",
        "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
        "usage": usage,
    }


def _block_only_tool_round(tool_use_id: str, usage: dict, text: str = "partial", tool_name: str = "t") -> dict:
    """A toolUse block under a non-tool_use stop reason (terminal-tools detection)."""
    return {
        "stopReason": "end_turn",
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {"text": text},
                    {"toolUse": {"toolUseId": tool_use_id, "name": tool_name, "input": {}}},
                ],
            }
        },
        "usage": usage,
    }


def _resume_state() -> dict:
    return {
        "messages": [{"role": "user", "content": [{"text": "What's the weather?"}]}],
        "tool_call_id": "tu_0",
    }


def _capture_payloads(client: Any, responses: List[Any]) -> List[Dict[str, Any]]:
    """Patch ``_sdk_create`` to snapshot a deep copy of every dispatched payload."""
    snapshots: List[Dict[str, Any]] = []

    async def _fake_sdk_create(payload, handle=None):
        snapshots.append(copy.deepcopy(payload))
        return responses[len(snapshots) - 1]

    return snapshots, _fake_sdk_create


_TOOL_SPECS = [
    {
        "toolSpec": {
            "name": "t",
            "description": "test tool",
            "inputSchema": {"json": {"type": "object", "properties": {}}},
        }
    }
]


def _patch_tools(client: Any) -> Any:
    """Give the offline client one tool spec so payloads carry ``toolConfig``."""
    return patch.object(client, "_prepare_tools", return_value=list(_TOOL_SPECS))


@pytest.mark.asyncio
async def test_ask_synthesis_after_max_iterations() -> None:
    """Three executed rounds yield five requests and a rewritten synthesis payload."""
    usage = {"inputTokens": 10, "outputTokens": 5}
    responses = [
        _tool_round("tu_1", usage),
        _tool_round("tu_2", usage),
        _tool_round("tu_3", usage),
        _tool_round("tu_4", usage),  # discarded: over the limit
        _final_round(usage, text="synthesized answer"),
    ]
    client = BedrockConverseClient(model="claude-sonnet-4-5")
    snapshots, fake = _capture_payloads(client, responses)
    execute_tool = AsyncMock(return_value="ok")

    with (
        patch.object(client, "_sdk_create", side_effect=fake),
        patch.object(client, "_execute_tool", execute_tool),
        _patch_tools(client),
    ):
        msg = await client.ask("q", use_tools=True, max_iterations=3)

    # AC1: exactly 3 tool rounds and 5 requests.
    assert len(snapshots) == 5
    assert execute_tool.await_count == 3
    # AC1: the 4th request is still ordinary (tools enabled).
    assert "toolConfig" in snapshots[3]
    # AC5: the 5th (synthesis) request has no toolConfig and no tool blocks.
    synthesis_payload = snapshots[4]
    assert "toolConfig" not in synthesis_payload
    for message in synthesis_payload["messages"]:
        for block in message.get("content", []):
            assert "toolUse" not in block
            assert "toolResult" not in block
    # AC1/AC4: the synthesis answer is returned and the marker is set.
    assert msg.output == "synthesized answer"
    assert msg.metadata["max_iterations_reached"] is True
    # AC1: usage totals include the discarded response (5 x 10 in / 5 x 5 out).
    assert msg.usage.prompt_tokens == 50
    assert msg.usage.completion_tokens == 25
    assert msg.usage.extra_usage["rounds"] == 5


@pytest.mark.asyncio
async def test_ask_answer_on_request_after_last_round() -> None:
    """3 tool rounds then a text answer: 4 requests, all ordinary, no marker."""
    usage = {"inputTokens": 10, "outputTokens": 5}
    responses = [
        _tool_round("tu_1", usage),
        _tool_round("tu_2", usage),
        _tool_round("tu_3", usage),
        _final_round(usage, text="ordinary answer"),
    ]
    client = BedrockConverseClient(model="claude-sonnet-4-5")
    snapshots, fake = _capture_payloads(client, responses)
    execute_tool = AsyncMock(return_value="ok")

    with (
        patch.object(client, "_sdk_create", side_effect=fake),
        patch.object(client, "_execute_tool", execute_tool),
        _patch_tools(client),
    ):
        msg = await client.ask("q", use_tools=True, max_iterations=3)

    assert len(snapshots) == 4
    assert execute_tool.await_count == 3
    # AC4/8: every payload keeps toolConfig; no synthesis instruction, no marker.
    for snapshot in snapshots:
        assert "toolConfig" in snapshot
    assert msg.output == "ordinary answer"
    assert "max_iterations_reached" not in msg.metadata


@pytest.mark.asyncio
async def test_ask_below_limit_is_unchanged() -> None:
    """2 tool rounds then an answer: 3 requests, all ordinary, no marker."""
    usage = {"inputTokens": 10, "outputTokens": 5}
    responses = [
        _tool_round("tu_1", usage),
        _tool_round("tu_2", usage),
        _final_round(usage),
    ]
    client = BedrockConverseClient(model="claude-sonnet-4-5")
    snapshots, fake = _capture_payloads(client, responses)
    execute_tool = AsyncMock(return_value="ok")

    with (
        patch.object(client, "_sdk_create", side_effect=fake),
        patch.object(client, "_execute_tool", execute_tool),
        _patch_tools(client),
    ):
        msg = await client.ask("q", use_tools=True, max_iterations=3)

    assert len(snapshots) == 3
    assert execute_tool.await_count == 2
    for snapshot in snapshots:
        assert "toolConfig" in snapshot
    assert "max_iterations_reached" not in msg.metadata


@pytest.mark.asyncio
@pytest.mark.parametrize("method_name", ["ask", "resume"])
@pytest.mark.parametrize("budgeted", [False, True])
@pytest.mark.parametrize("terminal_shape", ["stop_reason", "block_only"])
async def test_synthesis_tool_use_not_executed(method_name: str, budgeted: bool, terminal_shape: str) -> None:
    """Terminal tools are ignored and active budget reports remain incomplete."""
    usage = {"inputTokens": 10, "outputTokens": 5}
    if terminal_shape == "stop_reason":
        terminal = _tool_round("tu_terminal", usage)
    else:
        terminal = _block_only_tool_round("tu_terminal", usage, text="terminal text")
    # Round 1 executes a tool; request 2 still asks for tools and is discarded;
    # request 3 is the synthesis turn whose terminal tools must never run.
    responses = [_tool_round("tu_1", usage), _tool_round("tu_2", usage), terminal]
    client = BedrockConverseClient(model="claude-sonnet-4-5", max_iterations=1)
    snapshots, fake = _capture_payloads(client, responses)
    execute_tool = AsyncMock(return_value="ok")

    registry = BudgetRegistry() if budgeted else None
    scope = await registry.create(TokenBudgetPolicy(token_budget=100_000)) if budgeted else None

    async def _run() -> Any:
        with (
            patch.object(client, "_sdk_create", side_effect=fake),
            patch.object(client, "_execute_tool", execute_tool),
            _patch_tools(client),
        ):
            if method_name == "ask":
                return await client.ask("q", use_tools=True)
            return await client.resume("session-1", "Sunny", _resume_state())

    if budgeted:
        async with scope:
            msg = await _run()
    else:
        msg = await _run()

    # AC7: only the first round's tool executed; the terminal one never ran.
    assert execute_tool.await_count == 1
    assert len(snapshots) == 3
    assert "toolConfig" not in snapshots[2]
    assert msg.metadata["max_iterations_reached"] is True
    if budgeted:
        # AC21: an active budget report marks the answer incomplete even with text.
        assert msg.metadata["token_budget"]["answer_complete"] is False
    else:
        # AC21: unbudgeted calls gain no budget report.
        assert "token_budget" not in msg.metadata


@pytest.mark.asyncio
async def test_resume_uses_client_default() -> None:
    """A client built with max_iterations=2 bounds resume() and sets the marker."""
    usage = {"inputTokens": 10, "outputTokens": 5}
    responses = [
        _tool_round("tu_1", usage),
        _tool_round("tu_2", usage),
        _tool_round("tu_3", usage),  # discarded
        _final_round(usage, text="resumed synthesis"),
    ]
    client = BedrockConverseClient(model="claude-sonnet-4-5", max_iterations=2)
    snapshots, fake = _capture_payloads(client, responses)
    execute_tool = AsyncMock(return_value="ok")

    with (
        patch.object(client, "_sdk_create", side_effect=fake),
        patch.object(client, "_execute_tool", execute_tool),
        _patch_tools(client),
    ):
        msg = await client.resume("session-1", "Sunny", _resume_state())

    assert execute_tool.await_count == 2
    assert len(snapshots) == 4
    assert "toolConfig" not in snapshots[3]
    assert msg.output == "resumed synthesis"
    assert msg.metadata["max_iterations_reached"] is True


def test_default_is_15() -> None:
    """Converse and Nova inherit the same default."""
    assert BedrockConverseClient.max_iterations == 15
    assert NovaClient.max_iterations == 15


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [0, -1, True, "3"])
async def test_invalid_max_iterations_raises(value: Any) -> None:
    """0, -1, True and "3" raise ValueError before any request, per call and at
    use of a bad client default."""
    client = BedrockConverseClient(model="claude-sonnet-4-5")
    sdk_create = AsyncMock()

    with patch.object(client, "_sdk_create", sdk_create):
        with pytest.raises(ValueError):
            await client.ask("q", max_iterations=value)
    sdk_create.assert_not_called()

    # A bad client default fails at use, before any request.
    client2 = BedrockConverseClient(model="claude-sonnet-4-5")
    client2.max_iterations = value
    sdk_create2 = AsyncMock()
    with patch.object(client2, "_sdk_create", sdk_create2):
        with pytest.raises(ValueError):
            await client2.ask("q")
        with pytest.raises(ValueError):
            await client2.resume("session-1", "Sunny", _resume_state())
    sdk_create2.assert_not_called()

    # A bad constructor override fails at construction.
    with pytest.raises(ValueError):
        BedrockConverseClient(model="claude-sonnet-4-5", max_iterations=value)


@pytest.mark.asyncio
@pytest.mark.parametrize("method_name", ["ask", "resume"])
async def test_synthesis_budget_denial_uses_finalize_budgeted(method_name: str) -> None:
    """Denied synthesis preserves root finalization and child propagation."""
    usage = {"inputTokens": 10, "outputTokens": 5}
    responses = [_tool_round("tu_1", usage), _tool_round("tu_2", usage)]
    final_response = _final_round({"inputTokens": 5, "outputTokens": 2}, text="budget final")

    def _denying_attempt(*args: Any, **kwargs: Any) -> Any:
        raise BudgetExhausted("synthesis denied")

    # Root success: ordinary synthesis admission is denied; the owner finalizes once.
    client = BedrockConverseClient(model="claude-sonnet-4-5", max_iterations=1)
    execute_tool = AsyncMock(return_value="ok")
    finalize = AsyncMock(return_value=final_response)
    registry = BudgetRegistry()
    scope = await registry.create(TokenBudgetPolicy(token_budget=100_000))
    attempts: List[str] = []
    real_attempt = client._budgeted_attempt

    def _attempt_once(*args: Any, **kwargs: Any) -> Any:
        attempts.append("work")
        if len(attempts) == 1:
            return real_attempt(*args, **kwargs)
        return _denying_attempt(*args, **kwargs)

    async def _run(c: Any) -> Any:
        with (
            patch.object(c, "_sdk_create", side_effect=responses),
            patch.object(c, "_execute_tool", execute_tool),
            patch.object(c, "_finalize_budgeted", finalize),
            _patch_tools(c),
            patch.object(c, "_budgeted_attempt", side_effect=_attempt_once),
        ):
            if method_name == "ask":
                return await c.ask("q", use_tools=True)
            return await c.resume("session-1", "Sunny", _resume_state())

    async with scope:
        msg = await _run(client)

    # AC19: exactly one owner finalization; budget_exhausted; no iteration marker.
    finalize.assert_awaited_once()
    assert msg.output == "budget final"
    assert msg.stop_reason == "budget_exhausted"
    assert "max_iterations_reached" not in msg.metadata
    assert execute_tool.await_count == 1

    # Child scope: the denial propagates with partial evidence, no finalization.
    client_child = BedrockConverseClient(model="claude-sonnet-4-5", max_iterations=1)
    execute_tool_child = AsyncMock(return_value="ok")
    registry2 = BudgetRegistry()
    root_scope = await registry2.create(TokenBudgetPolicy(token_budget=100_000))
    child_scope = root_scope.child()
    attempts_child: List[str] = []
    real_attempt_child = client_child._budgeted_attempt

    def _attempt_once_child(*args: Any, **kwargs: Any) -> Any:
        attempts_child.append("work")
        if len(attempts_child) == 1:
            return real_attempt_child(*args, **kwargs)
        return _denying_attempt(*args, **kwargs)

    async with child_scope:
        with (
            patch.object(client_child, "_sdk_create", side_effect=list(responses)),
            patch.object(client_child, "_execute_tool", execute_tool_child),
            _patch_tools(client_child),
            patch.object(client_child, "_budgeted_attempt", side_effect=_attempt_once_child),
        ):
            with pytest.raises(BudgetExhausted) as excinfo:
                if method_name == "ask":
                    await client_child.ask("q", use_tools=True)
                else:
                    await client_child.resume("session-1", "Sunny", _resume_state())

    assert "child scope exhausted" in str(excinfo.value)
    assert excinfo.value.report is not None
    assert "partial_text" in excinfo.value.report
    assert execute_tool_child.await_count == 1


def test_ask_stream_is_untouched() -> None:
    """ask_stream has no max_iterations parameter and keeps its 25-round cap."""
    function = BedrockConverseClient.ask_stream
    while hasattr(function, "__wrapped__"):
        function = function.__wrapped__
    assert "max_iterations" not in inspect.signature(function).parameters
    assert 25 in function.__code__.co_consts
