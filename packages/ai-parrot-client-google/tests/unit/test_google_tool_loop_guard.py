"""FEAT-1013: GoogleGenAIClient tool-loop guard behaviour (ask() path; TASK-6364 appends the stream tests)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import types

from parrot.clients.google import GoogleGenAIClient
from parrot.clients.tool_loop_guard import ToolLoopGuard, ToolLoopGuardConfig
from parrot.tools.manager import ToolDefinition


@pytest.fixture
def strict_guard_config() -> ToolLoopGuardConfig:
    """Return threshold 3, as in spec section 4 Test Data."""
    return ToolLoopGuardConfig(max_consecutive_tool_failures=3)


def _fc_response(name: str, args: Dict[str, Any]) -> Any:
    """Return a Gemini response requesting one function call."""
    function_call = MagicMock()
    function_call.name = name
    function_call.args = args
    function_call.id = f"call_{name}"

    part = MagicMock()
    part.function_call = function_call
    part.text = None
    part.executable_code = None
    part.code_execution_result = None
    part.thought = False

    candidate = MagicMock()
    candidate.content.parts = [part]
    candidate.finish_reason = None

    response = MagicMock()
    response.candidates = [candidate]
    response.usage_metadata = None
    return response


def _text_response(text: str) -> Any:
    """Return a Gemini response carrying only text."""
    part = MagicMock()
    part.function_call = None
    part.text = text
    part.executable_code = None
    part.code_execution_result = None
    part.thought = False

    candidate = MagicMock()
    candidate.content.parts = [part]
    candidate.finish_reason = None

    response = MagicMock()
    response.candidates = [candidate]
    response.usage_metadata = None
    return response


def _client_with_empty_search() -> tuple[GoogleGenAIClient, Dict[str, int]]:
    """Return a client whose registered ``search_docs`` tool always returns an empty result."""
    dispatches = {"search_docs": 0}

    async def search_docs(**kwargs: Any) -> Dict[str, Any]:
        dispatches["search_docs"] += 1
        return {"hits": [], "total": 0}

    client = GoogleGenAIClient(api_key="fake_key")
    client.logger = MagicMock()
    client.tool_manager.register_tool(
        ToolDefinition(
            name="search_docs",
            description="Search documents.",
            input_schema={"type": "object", "properties": {"q": {"type": "string"}}},
            function=search_docs,
        )
    )
    return client, dispatches


def _tool_config(mode: Any) -> Any:
    """Return a config with the requested function-calling mode and a non-empty tools list."""
    return SimpleNamespace(
        tools=["placeholder"],
        tool_config=SimpleNamespace(function_calling_config=SimpleNamespace(mode=mode)),
    )


@pytest.mark.asyncio
async def test_ask_spiral_halt_disables_tools_before_max_iterations(
    strict_guard_config: ToolLoopGuardConfig,
) -> None:
    """A refused repeated empty search disables tools before the normal iteration cap."""
    client, dispatches = _client_with_empty_search()
    repeated = _fc_response("search_docs", {"q": "missing"})
    chat = MagicMock()
    chat.send_message = AsyncMock(side_effect=[repeated, _text_response("Nothing was found.")])
    config = _tool_config(types.FunctionCallingConfigMode.ANY)
    guard = ToolLoopGuard(strict_guard_config)
    token = client.bind_tool_loop_guard(guard)

    try:
        response = await client._handle_multiturn_function_calls(
            chat,
            _fc_response("search_docs", {"q": "missing"}),
            [],
            model="gemini-2.0-flash",
            max_iterations=10,
            config=config,
        )
    finally:
        client.reset_tool_loop_guard(token)

    assert client._safe_extract_text(response) == "Nothing was found."
    assert dispatches["search_docs"] == 1
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE
    assert chat.send_message.await_count == 2


@pytest.mark.asyncio
async def test_ask_computer_use_bypasses_guard(strict_guard_config: ToolLoopGuardConfig) -> None:
    """Computer-use requests suspend the guard and dispatch legitimate repeated calls."""
    client, dispatches = _client_with_empty_search()
    client.computer_use = True

    async def execute_computer_use(tool_name: str, args: Dict[str, Any], model: str | None = None) -> Any:
        return await client._execute_tool(tool_name, args)

    client._execute_computer_use_call = AsyncMock(side_effect=execute_computer_use)
    client._build_computer_use_function_response_part = MagicMock(return_value=MagicMock())
    repeated = _fc_response("search_docs", {"q": "missing"})
    chat = MagicMock()
    chat.send_message = AsyncMock(
        side_effect=[repeated, repeated, _text_response("Computer-use sequence complete.")]
    )
    config = _tool_config(types.FunctionCallingConfigMode.ANY)
    guard = ToolLoopGuard(strict_guard_config)
    token = client.bind_tool_loop_guard(guard)

    try:
        await client._handle_multiturn_function_calls(
            chat,
            _fc_response("search_docs", {"q": "missing"}),
            [],
            model="gemini-3.8-flash",
            max_iterations=5,
            config=config,
        )
    finally:
        client.reset_tool_loop_guard(token)

    assert guard.enabled is False
    assert dispatches["search_docs"] == 3
    assert chat.send_message.await_count == 3


@pytest.mark.asyncio
async def test_ask_loop_note_omits_data_variable_without_pandas_tool(
    strict_guard_config: ToolLoopGuardConfig,
) -> None:
    """Neutral loop notes and forced synthesis prompts omit pandas-specific guidance."""
    client, _ = _client_with_empty_search()
    chat = MagicMock()
    chat.send_message = AsyncMock(
        side_effect=[
            _fc_response("search_docs", {"q": "different"}),
            _text_response("No matching documents."),
        ]
    )
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    guard = ToolLoopGuard(strict_guard_config)
    token = client.bind_tool_loop_guard(guard)

    try:
        await client._handle_multiturn_function_calls(
            chat,
            _fc_response("search_docs", {"q": "missing"}),
            [],
            model="gemini-2.0-flash",
            max_iterations=1,
            config=config,
        )
    finally:
        client.reset_tool_loop_guard(token)

    first_message: List[Any] = chat.send_message.await_args_list[0].args[0]
    loop_note = first_message[0].function_response.response["loop_note"]
    synthesis_prompt = chat.send_message.await_args_list[1].args[0]
    assert "data_variable" not in loop_note
    assert "data_variable" not in synthesis_prompt


def test_tool_config_helpers_relax_and_disable() -> None:
    """Tool-config helpers handle ANY, AUTO, missing tool config, and None."""
    any_config = _tool_config(types.FunctionCallingConfigMode.ANY)
    GoogleGenAIClient._relax_any_tool_mode(any_config)
    assert any_config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO
    GoogleGenAIClient._disable_tool_calling_on_config(any_config)
    assert any_config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE

    auto_config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    GoogleGenAIClient._relax_any_tool_mode(auto_config)
    assert auto_config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO
    GoogleGenAIClient._disable_tool_calling_on_config(auto_config)
    assert auto_config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE

    config_without_tool_config = SimpleNamespace(tools=["placeholder"])
    GoogleGenAIClient._relax_any_tool_mode(config_without_tool_config)
    GoogleGenAIClient._disable_tool_calling_on_config(config_without_tool_config)
    assert config_without_tool_config.tools is None

    GoogleGenAIClient._relax_any_tool_mode(None)
    GoogleGenAIClient._disable_tool_calling_on_config(None)
