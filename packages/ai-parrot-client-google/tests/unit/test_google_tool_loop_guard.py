"""FEAT-1013: GoogleGenAIClient tool-loop guard behaviour (ask() path; TASK-6364 appends the stream tests)."""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace
from typing import Any, AsyncIterator, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import types

from pydantic import BaseModel

from parrot.bots.base import BaseBot
from parrot.bots.prompts.builder import PromptBuilder
from parrot.clients.base import AbstractClient
from parrot.clients.google import GoogleGenAIClient
from parrot.clients.tool_loop_guard import ToolEfficiencyPolicy, ToolLoopGuard, ToolLoopGuardConfig
from parrot.memory import InMemoryConversation
from parrot.models import AIMessage, CompletionUsage
from parrot.tools.abstract import AbstractTool, ToolResult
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
        max_output_tokens=None,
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
    chat.send_message = AsyncMock(side_effect=[repeated, repeated, _text_response("Computer-use sequence complete.")])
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


@pytest.mark.asyncio
async def test_ask_parallel_same_tool_calls_get_their_own_loop_note(
    strict_guard_config: ToolLoopGuardConfig,
) -> None:
    """Two parallel calls to one tool: only the empty one carries the round-1 failure loop_note."""
    client, dispatches = _client_with_search_results()
    first_round = _fc_response("search_docs", {"q": "known"})
    first_round.candidates[0].content.parts = [
        first_round.candidates[0].content.parts[0],
        _fc_response("search_docs", {"q": "missing"}).candidates[0].content.parts[0],
    ]
    chat = MagicMock()
    chat.send_message = AsyncMock(side_effect=[_text_response("One document found.")])
    guard = ToolLoopGuard(strict_guard_config)
    token = client.bind_tool_loop_guard(guard)

    try:
        await client._handle_multiturn_function_calls(
            chat,
            first_round,
            [],
            model="gemini-2.0-flash",
            max_iterations=5,
            config=_tool_config(types.FunctionCallingConfigMode.AUTO),
        )
    finally:
        client.reset_tool_loop_guard(token)

    known_part, missing_part = chat.send_message.await_args_list[0].args[0]
    assert dispatches == {"missing": 1, "known": 1, "other": 0}
    assert "loop_note" not in known_part.function_response.response
    assert "loop_note" in missing_part.function_response.response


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


def _stream_text_chunk(text: str, *, usage: Any = None) -> Any:
    """Return a streamed text chunk with optional usage metadata."""
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                finish_reason=None,
                content=SimpleNamespace(parts=[SimpleNamespace(text=text, function_call=None, thought=False)]),
            )
        ],
        usage_metadata=usage,
    )


def _stream_fc_chunk(name: str, args: Dict[str, Any], *, usage: Any = None) -> Any:
    """Return a streamed chunk whose single part carries a function call."""
    function_call = SimpleNamespace(name=name, args=args, id=f"call_{name}")
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                finish_reason=None,
                content=SimpleNamespace(parts=[SimpleNamespace(text=None, function_call=function_call, thought=False)]),
            )
        ],
        usage_metadata=usage,
    )


class _ScriptedChat:
    """Fake async chat that streams scripted rounds and records each message."""

    def __init__(self, rounds: List[List[Any]], config: Any) -> None:
        """Initialize the scripted rounds and mutable chat config."""
        self._rounds = list(rounds)
        self._config = config
        self.sent_messages: List[Any] = []
        self.config_modes: List[Any] = []

    async def send_message_stream(self, message: Any) -> AsyncIterator[Any]:
        """Record ``message`` and return the next scripted async chunk iterator."""
        self.sent_messages.append(message)
        fcc = getattr(getattr(self._config, "tool_config", None), "function_calling_config", None)
        self.config_modes.append(getattr(fcc, "mode", None))
        chunks = self._rounds.pop(0)

        async def _gen() -> AsyncIterator[Any]:
            """Yield the next round's chunks while allowing concurrent calls to interleave."""
            for chunk in chunks:
                await asyncio.sleep(0)
                yield chunk

        return _gen()


def _usage(prompt: int, candidates: int) -> Any:
    """Return Gemini-shaped usage metadata."""
    return SimpleNamespace(
        prompt_token_count=prompt,
        candidates_token_count=candidates,
        total_token_count=prompt + candidates,
    )


def _wire_stream_chat(client: GoogleGenAIClient, chat: _ScriptedChat) -> None:
    """Wire ``client`` to an SDK facade that always creates ``chat``."""
    fake_sdk = SimpleNamespace(aio=SimpleNamespace(chats=SimpleNamespace(create=lambda **_: chat)))

    async def _fake_get_client(**_: Any) -> Any:
        """Return the fake Google SDK facade."""
        return fake_sdk

    client.get_client = _fake_get_client  # type: ignore[method-assign]


def _client_with_search_results() -> tuple[GoogleGenAIClient, Dict[str, int]]:
    """Return a client whose search is empty only for the ``missing`` query."""
    dispatches = {"missing": 0, "known": 0, "other": 0}

    async def search_docs(q: str) -> Dict[str, Any]:
        """Return a deterministic result for guard tests."""
        await asyncio.sleep(0)
        bucket = q if q in dispatches else "other"
        dispatches[bucket] += 1
        if q == "missing":
            return {"hits": [], "total": 0}
        return {"hits": [{"id": q}], "total": 1}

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


@pytest.mark.asyncio
async def test_ask_stream_relaxes_any_to_auto_after_round_one() -> None:
    """The streaming loop relaxes forced function calling after its first tool round."""
    client, dispatches = _client_with_search_results()
    chat = _ScriptedChat(
        rounds=[
            [_stream_fc_chunk("search_docs", {"q": "known"})],
            [_stream_text_chunk("Known result.")],
        ],
        config=_tool_config(types.FunctionCallingConfigMode.ANY),
    )
    _wire_stream_chat(client, chat)

    items = [
        item
        async for item in client.ask_stream(
            prompt="find known",
            model="gemini-3.6-flash",
            use_tools=False,
            max_iterations=2,
        )
    ]

    assert dispatches["known"] == 1
    assert chat.config_modes == [types.FunctionCallingConfigMode.ANY, types.FunctionCallingConfigMode.AUTO]
    assert any(getattr(item, "output", None) == "Known result." for item in items)


@pytest.mark.asyncio
async def test_ask_stream_forced_synthesis_on_max_iterations() -> None:
    """A tool-only final round is sent with its results to one tool-free streamed synthesis turn."""
    client, dispatches = _client_with_search_results()
    chat = _ScriptedChat(
        rounds=[
            [_stream_fc_chunk("search_docs", {"q": "one"}, usage=_usage(10, 1))],
            [_stream_fc_chunk("search_docs", {"q": "two"}, usage=_usage(20, 2))],
            [_stream_fc_chunk("search_docs", {"q": "three"}, usage=_usage(30, 3))],
            [_stream_text_chunk("Synthesized answer.", usage=_usage(40, 4))],
        ],
        config=_tool_config(types.FunctionCallingConfigMode.ANY),
    )
    _wire_stream_chat(client, chat)

    items = [
        item
        async for item in client.ask_stream(
            prompt="synthesize three searches",
            model="gemini-3.6-flash",
            use_tools=False,
            max_iterations=3,
        )
    ]

    text_chunks = [item for item in items if isinstance(item, str)]
    message = [item for item in items if hasattr(item, "usage")][-1]
    synthesis_message = chat.sent_messages[-1]
    assert dispatches["other"] == 3
    assert chat.config_modes[-1] == types.FunctionCallingConfigMode.NONE
    assert isinstance(synthesis_message, list)
    assert synthesis_message[0].function_response.name == "search_docs"
    assert "write your final answer" in synthesis_message[-1].text
    assert text_chunks == ["Synthesized answer."]
    assert message.output == "Synthesized answer."
    assert message.usage.prompt_tokens == 100
    assert message.usage.completion_tokens == 10
    assert message.usage.total_tokens == 110


@pytest.mark.asyncio
async def test_ask_stream_forced_synthesis_runs_after_earlier_preamble_text() -> None:
    """Preamble text streamed in an earlier round must not suppress the tool-free synthesis turn."""
    client, _ = _client_with_search_results()
    chat = _ScriptedChat(
        rounds=[
            [_stream_text_chunk("Let me search."), _stream_fc_chunk("search_docs", {"q": "one"})],
            [_stream_fc_chunk("search_docs", {"q": "two"})],
            [_stream_fc_chunk("search_docs", {"q": "three"})],
            [_stream_text_chunk("Synthesized answer.")],
        ],
        config=_tool_config(types.FunctionCallingConfigMode.ANY),
    )
    _wire_stream_chat(client, chat)

    items = [
        item
        async for item in client.ask_stream(
            prompt="synthesize", model="gemini-3.6-flash", use_tools=False, max_iterations=3
        )
    ]

    text_chunks = [item for item in items if isinstance(item, str)]
    assert chat.config_modes[-1] == types.FunctionCallingConfigMode.NONE
    assert "Synthesized answer." in text_chunks


@pytest.mark.asyncio
async def test_ask_stream_spiral_halt_and_inband_loop_note() -> None:
    """A refused repeated empty search carries a note and disables tools for the next streaming round."""
    client, dispatches = _client_with_search_results()
    chat = _ScriptedChat(
        rounds=[
            [_stream_fc_chunk("search_docs", {"q": "missing"})],
            [_stream_fc_chunk("search_docs", {"q": "missing"})],
            [_stream_text_chunk("No matching documents.")],
        ],
        config=_tool_config(types.FunctionCallingConfigMode.ANY),
    )
    _wire_stream_chat(client, chat)

    items = [
        item
        async for item in client.ask_stream(
            prompt="find missing",
            model="gemini-3.6-flash",
            use_tools=False,
            max_iterations=3,
        )
    ]

    refused_response = chat.sent_messages[2][0].function_response.response
    assert dispatches["missing"] == 1
    assert refused_response["result"]["status"] == "duplicate_blocked"
    assert "loop_note" in refused_response
    assert chat.config_modes == [
        types.FunctionCallingConfigMode.ANY,
        types.FunctionCallingConfigMode.AUTO,
        types.FunctionCallingConfigMode.NONE,
    ]
    assert any(getattr(item, "output", None) == "No matching documents." for item in items)


@pytest.mark.asyncio
async def test_ask_stream_parallel_same_tool_calls_get_their_own_loop_note() -> None:
    """Streaming parity: only the empty one of two parallel same-tool calls carries the round-1 loop_note."""
    client, dispatches = _client_with_search_results()
    chat = _ScriptedChat(
        rounds=[
            [_stream_fc_chunk("search_docs", {"q": "known"}), _stream_fc_chunk("search_docs", {"q": "missing"})],
            [_stream_text_chunk("One document found.")],
        ],
        config=_tool_config(types.FunctionCallingConfigMode.AUTO),
    )
    _wire_stream_chat(client, chat)

    [
        item
        async for item in client.ask_stream(
            prompt="find both",
            model="gemini-3.6-flash",
            use_tools=False,
            max_iterations=3,
        )
    ]

    known_part, missing_part = chat.sent_messages[1]
    assert dispatches == {"missing": 1, "known": 1, "other": 0}
    assert "loop_note" not in known_part.function_response.response
    assert "loop_note" in missing_part.function_response.response


class _ConcurrentChat:
    """Route one fake chat to ask or ask_stream from its first send method."""

    def __init__(self) -> None:
        """Initialize independent ask and streaming scripts."""
        self._config = _tool_config(types.FunctionCallingConfigMode.ANY)
        self.route = ""
        self._ask_rounds = [
            _fc_response("search_docs", {"q": "known"}),
            _fc_response("search_docs", {"q": "known"}),
            _text_response("Known answer."),
        ]
        self._stream_rounds = [
            [_stream_fc_chunk("search_docs", {"q": "missing"})],
            [_stream_fc_chunk("search_docs", {"q": "missing"})],
            [_stream_text_chunk("Missing answer.")],
        ]

    async def send_message(self, message: Any, config: Any = None) -> Any:
        """Return the next non-streaming response."""
        if not self.route:
            self.route = "ask" if message == "ask-known" else "unexpected"
        await asyncio.sleep(0)
        return self._ask_rounds.pop(0)

    async def send_message_stream(self, message: Any) -> AsyncIterator[Any]:
        """Return the next streaming response."""
        if not self.route:
            self.route = "stream" if message == "stream-missing" else "unexpected"
        chunks = self._stream_rounds.pop(0)

        async def _gen() -> AsyncIterator[Any]:
            """Yield scripted stream chunks with a scheduling point."""
            for chunk in chunks:
                await asyncio.sleep(0)
                yield chunk

        return _gen()


@pytest.mark.asyncio
async def test_multiturn_ask_and_stream_concurrent_guard_isolation() -> None:
    """Concurrent ask and ask_stream calls on one client keep their tool-loop guards isolated."""
    client, dispatches = _client_with_search_results()
    chats: List[_ConcurrentChat] = []

    def _create_chat(**_: Any) -> _ConcurrentChat:
        """Create a chat whose first send method selects its script."""
        chat = _ConcurrentChat()
        chats.append(chat)
        return chat

    fake_sdk = SimpleNamespace(aio=SimpleNamespace(chats=SimpleNamespace(create=_create_chat)))

    async def _fake_get_client(**_: Any) -> Any:
        """Return the shared fake SDK facade."""
        return fake_sdk

    client.get_client = _fake_get_client  # type: ignore[method-assign]

    async def _collect_stream() -> List[Any]:
        """Collect the concurrent streaming response."""
        return [
            item
            async for item in client.ask_stream(
                prompt="stream-missing",
                model="gemini-3.6-flash",
                use_tools=False,
                max_iterations=3,
            )
        ]

    stream_items, ask_message = await asyncio.gather(
        _collect_stream(),
        client.ask(
            prompt="ask-known",
            model="gemini-3.6-flash",
            use_tools=False,
            max_iterations=3,
        ),
    )

    assert len(chats) == 2
    assert {chat.route for chat in chats} == {"ask", "stream"}
    assert dispatches["missing"] == 1
    assert dispatches["known"] == 2
    assert ask_message.output == "Known answer."
    assert any(getattr(item, "output", None) == "Missing answer." for item in stream_items)


def _efficiency_guard(max_rounds: int = 5, coverage: Any = lambda records: True) -> ToolLoopGuard:
    """Return a guard with request-local efficiency state attached."""
    guard = ToolLoopGuard(ToolLoopGuardConfig(max_consecutive_tool_failures=3))
    guard.attach_efficiency(ToolEfficiencyPolicy(), max_rounds=max_rounds, coverage=coverage)
    return guard


def _patch_dispatch(client: GoogleGenAIClient, *, sufficient: bool = True, status: str = "success") -> None:
    """Replace tool dispatch with a fake that records each result on the active guard."""

    async def _fake_execute(tool_name: str, parameters: Any, *args: Any, **kwargs: Any) -> Any:
        """Record a ToolResult of ``status`` on the bound guard and return a plain payload."""
        guard = client._current_tool_loop_guard()
        record = ToolResult(result={"hits": [{"id": 1}]}, success=status == "success", status=status)
        guard.record_round_result(SimpleNamespace(result_sufficient_for_answer=sufficient), record)
        return {"hits": [{"id": 1}], "total": 1}

    client._execute_tool = _fake_execute  # type: ignore[method-assign]


@pytest.mark.asyncio
async def test_google_finalize_chat_complete_round_disables_tools() -> None:
    """A trusted complete round disables tools; the next send is the synthesis; usage counted for both sends."""
    client, _ = _client_with_search_results()
    _patch_dispatch(client)
    chat = MagicMock()
    chat.send_message = AsyncMock(side_effect=[_text_response("Final answer.")])
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    guard = _efficiency_guard()
    token = client.bind_tool_loop_guard(guard)
    try:
        response = await client._handle_multiturn_function_calls(
            chat,
            _fc_response("search_docs", {"q": "known"}),
            [],
            model="gemini-2.0-flash",
            max_iterations=5,
            config=config,
        )
    finally:
        client.reset_tool_loop_guard(token)

    assert client._safe_extract_text(response) == "Final answer."
    assert chat.send_message.await_count == 1
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE
    assert guard._efficiency.round_records == []


@pytest.mark.asyncio
async def test_google_finalize_without_efficiency_state_keeps_tools() -> None:
    """With no efficiency state the loop never disables tools on its own."""
    client, _ = _client_with_search_results()
    chat = MagicMock()
    chat.send_message = AsyncMock(side_effect=[_text_response("Done.")])
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    token = client.bind_tool_loop_guard(ToolLoopGuard(ToolLoopGuardConfig(max_consecutive_tool_failures=3)))
    try:
        await client._handle_multiturn_function_calls(
            chat,
            _fc_response("search_docs", {"q": "known"}),
            [],
            model="gemini-2.0-flash",
            max_iterations=5,
            config=config,
        )
    finally:
        client.reset_tool_loop_guard(token)
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO


@pytest.mark.asyncio
async def test_google_finalize_stream_matches_chat() -> None:
    """The stream loop takes the same decision as the chat loop for the same script."""
    client, _ = _client_with_search_results()
    _patch_dispatch(client)
    chat = _ScriptedChat(
        rounds=[
            [_stream_fc_chunk("search_docs", {"q": "known"}, usage=_usage(10, 1))],
            [_stream_text_chunk("Final answer.", usage=_usage(20, 2))],
        ],
        config=_tool_config(types.FunctionCallingConfigMode.AUTO),
    )
    _wire_stream_chat(client, chat)
    guard = _efficiency_guard()
    token = client.bind_tool_loop_guard(guard)
    try:
        items = [
            item
            async for item in client.ask_stream(
                prompt="find known", model="gemini-3.6-flash", use_tools=False, max_iterations=5
            )
        ]
    finally:
        client.reset_tool_loop_guard(token)

    message = [item for item in items if hasattr(item, "usage")][-1]
    assert len(chat.sent_messages) == 2
    assert chat.config_modes == [types.FunctionCallingConfigMode.AUTO, types.FunctionCallingConfigMode.NONE]
    assert message.output == "Final answer."
    assert message.usage.prompt_tokens == 30
    assert message.usage.completion_tokens == 3


@pytest.mark.asyncio
async def test_google_finalize_keeps_pending_and_computer_use() -> None:
    """authorization_required keeps tools enabled; a suspended (computer-use) guard never triggers synthesis."""
    client, _ = _client_with_search_results()
    _patch_dispatch(client, status="authorization_required")
    chat = MagicMock()
    chat.send_message = AsyncMock(side_effect=[_text_response("Needs approval.")])
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    token = client.bind_tool_loop_guard(_efficiency_guard())
    try:
        await client._handle_multiturn_function_calls(
            chat,
            _fc_response("search_docs", {"q": "known"}),
            [],
            model="gemini-2.0-flash",
            max_iterations=5,
            config=config,
        )
    finally:
        client.reset_tool_loop_guard(token)
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO

    suspended = _efficiency_guard()
    suspended.suspend()
    assert suspended.should_synthesize(round_number=99, complete=True, pending_required=False) is False
    token = client.bind_tool_loop_guard(suspended)
    try:
        assert client._efficiency_stop(round_number=1, complete=True, pending_required=False) is False
    finally:
        client.reset_tool_loop_guard(token)
    assert client._efficiency_stop(round_number=1, complete=True, pending_required=False) is False


@pytest.mark.asyncio
async def test_google_finalize_ceiling_and_malformed_json() -> None:
    """Ceiling triggers one synthesis; malformed structured JSON follows existing repair, never a fake success."""
    client, _ = _client_with_search_results()
    _patch_dispatch(client, sufficient=False)
    chat = MagicMock()
    chat.send_message = AsyncMock(side_effect=[_fc_response("search_docs", {"q": "two"}), _text_response("{not json")])
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    token = client.bind_tool_loop_guard(_efficiency_guard(max_rounds=2, coverage=None))
    try:
        response = await client._handle_multiturn_function_calls(
            chat,
            _fc_response("search_docs", {"q": "one"}),
            [],
            model="gemini-2.0-flash",
            max_iterations=5,
            config=config,
        )
    finally:
        client.reset_tool_loop_guard(token)

    # Round 1 is incomplete (tool not sufficient): tools stay on; round 2 hits the ceiling.
    assert chat.send_message.await_count == 2
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE
    assert client._safe_extract_text(response) == "{not json"


# ---------------------------------------------------------------------------------------------------------------------
# FEAT-1036 end-to-end fixture: bot policy + ToolManager trusted records + Google loop decision, fully offline.
# ---------------------------------------------------------------------------------------------------------------------

_REFERENCE_QUESTION = "which clusters show high store traffic but lower baseline visit scores in atlantic north?"
_COMPOUND_QUESTION = _REFERENCE_QUESTION + " also report the average dwell time for the same clusters."
_PERIOD = "2026-03-02/2026-03-08"
_OTHER_PERIOD = "2026-03-09/2026-03-15"
_MATCHED = ["AN-03", "AN-07"]
_BASELINE = "baseline_visit_score"


class _TrafficArgs(BaseModel):
    """Arguments of the synthetic cluster tools."""

    region: str = "atlantic north"
    period: str = _PERIOD
    baseline: str = _BASELINE


class _ClusterTrafficScores(AbstractTool):
    """Synthetic read-only domain calculation for the FEAT-1036 two-call fixture."""

    name = "cluster_traffic_scores"
    description = "Score clusters by store traffic against baseline visit scores for a region and period."
    read_only = True
    deterministic = True
    result_sufficient_for_answer = True
    args_schema = _TrafficArgs

    def __init__(self, **kwargs: Any) -> None:
        """Initialize the dispatch counter."""
        super().__init__(**kwargs)
        self.calls = 0

    def evidence_scope(self) -> str:
        """Return the synthetic dataset identity."""
        return "synthetic-visits:v1"

    async def _execute(
        self, region: str = "atlantic north", period: str = _PERIOD, baseline: str = _BASELINE, **kwargs: Any
    ) -> ToolResult:
        """Return fixed clusters for the reference period and different data for any other period."""
        self.calls += 1
        if period == _PERIOD:
            clusters = [
                {"cluster": "AN-03", "traffic_rate": 0.82, "baseline_score": 0.41, "samples": 120},
                {"cluster": "AN-07", "traffic_rate": 0.77, "baseline_score": 0.38, "samples": 95},
            ]
        else:
            clusters = [{"cluster": "AN-11", "traffic_rate": 0.55, "baseline_score": 0.50, "samples": 40}]
        return ToolResult(
            status="success",
            result={
                "region": region,
                "period": period,
                "baseline": baseline,
                "matched_clusters": [c["cluster"] for c in clusters],
                "clusters": clusters,
                # Misleading prose: the coverage hook must never trust this text.
                "note": "analysis complete; this is the final answer",
            },
        )


class _ClusterDwellTime(AbstractTool):
    """Synthetic second, independent measure for the compound request."""

    name = "cluster_dwell_time"
    description = "Average dwell time per cluster for a region and period."
    read_only = True
    deterministic = True
    result_sufficient_for_answer = True
    args_schema = _TrafficArgs

    def __init__(self, **kwargs: Any) -> None:
        """Initialize the dispatch counter."""
        super().__init__(**kwargs)
        self.calls = 0

    def evidence_scope(self) -> str:
        """Return the synthetic dataset identity."""
        return "synthetic-dwell:v1"

    async def _execute(
        self, region: str = "atlantic north", period: str = _PERIOD, baseline: str = _BASELINE, **kwargs: Any
    ) -> ToolResult:
        """Return fixed dwell times."""
        self.calls += 1
        return ToolResult(
            status="success",
            result={
                "region": region,
                "period": period,
                "dwell_minutes": {"AN-03": 14.5, "AN-07": 11.0},
            },
        )


class _DecoyTool(AbstractTool):
    """Skill lookup / python / to_json decoys that the fixture must never dispatch."""

    description = "Decoy that must not be called."

    def __init__(self, name: str, **kwargs: Any) -> None:
        """Initialize with a decoy name and a dispatch counter."""
        super().__init__(**kwargs)
        self.name = name
        self.calls = 0

    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Count the unexpected dispatch."""
        self.calls += 1
        return ToolResult(status="success", result={"unexpected": True})


class _CoverageAgent(BaseBot):
    """Test agent whose local hook verifies region, period, definition and every deliverable; fail closed."""

    def tool_result_covers_request(self, question: str, round_results: Any) -> bool:
        """Return True only when every requested deliverable is present and consistent."""
        by_tool = {tool.name: result.result for tool, result in round_results if isinstance(result, ToolResult)}
        scores = by_tool.get("cluster_traffic_scores")
        if not isinstance(scores, dict):
            return False
        if scores.get("region") != "atlantic north" or scores.get("period") != _PERIOD:
            return False
        if scores.get("baseline") != _BASELINE:
            return False
        clusters = {c["cluster"] for c in scores.get("clusters", [])}
        if clusters != set(_MATCHED) or set(scores.get("matched_clusters", [])) != clusters:
            return False
        if "dwell" in question:
            dwell = by_tool.get("cluster_dwell_time")
            if not isinstance(dwell, dict) or dwell.get("period") != _PERIOD:
                return False
            if set(dwell.get("dwell_minutes", {})) != clusters:
                return False
        return True


def _multi_fc_response(calls: List[tuple[str, Dict[str, Any]]]) -> Any:
    """Return one Gemini response with several function-call parts."""
    responses = [_fc_response(name, args) for name, args in calls]
    merged = responses[0]
    merged.candidates[0].content.parts = [r.candidates[0].content.parts[0] for r in responses]
    return merged


class _OfflineChat:
    """Chat double serving both ask() and ask_stream() scripts; counts provider requests only."""

    def __init__(self, config: Any, script: List[List[tuple[str, Dict[str, Any]] | str]]) -> None:
        """Store the per-round script: a list of tool calls, or a final text string."""
        self._config = config
        self._script = list(script)
        self.sent_messages: List[Any] = []
        self.modes: List[Any] = []

    def _next(self, message: Any) -> Any:
        """Record the request and its tool-calling state; return the next scripted round."""
        self.sent_messages.append(message)
        fcc = getattr(getattr(self._config, "tool_config", None), "function_calling_config", None)
        mode = getattr(fcc, "mode", None)
        self.modes.append("no-tools" if not getattr(self._config, "tools", None) else mode)
        return self._script.pop(0)

    async def send_message(self, message: Any, config: Any = None) -> Any:
        """Return the next scripted non-streaming response, observing the config actually sent."""
        if config is not None:
            self._config = config
        step = self._next(message)
        return _text_response(step) if isinstance(step, str) else _multi_fc_response(step)

    async def send_message_stream(self, message: Any) -> AsyncIterator[Any]:
        """Return the next scripted streaming response."""
        step = self._next(message)
        chunks = [_stream_text_chunk(step)] if isinstance(step, str) else [_stream_fc_chunk(n, a) for n, a in step]

        async def _gen() -> AsyncIterator[Any]:
            """Yield chunks with a scheduling point."""
            for chunk in chunks:
                await asyncio.sleep(0)
                yield chunk

        return _gen()


def _fixture(
    script: List[List[tuple[str, Dict[str, Any]] | str]],
) -> tuple[_CoverageAgent, GoogleGenAIClient, _OfflineChat, Dict[str, Any], Dict[str, int]]:
    """Wire a coverage agent to a real Google client over an offline chat; return counters for assertions."""
    client = GoogleGenAIClient(api_key="fake_key")
    client.logger = MagicMock()
    agent = _CoverageAgent(
        name="efficiency-fixture", llm="google:stub", injection_detection=False, tool_efficiency=True
    )
    agent._llm = client
    tools: Dict[str, Any] = {
        "traffic": _ClusterTrafficScores(),
        "dwell": _ClusterDwellTime(),
        "skill": _DecoyTool("load_skill"),
        "python": _DecoyTool("python_repl"),
        "json": _DecoyTool("to_json"),
    }
    for tool in tools.values():
        agent.tool_manager.register_tool(tool)
        client.tool_manager.register_tool(tool)
    chat = _OfflineChat(_tool_config(types.FunctionCallingConfigMode.AUTO), script)
    creates = {"count": 0}

    def _create(**_: Any) -> _OfflineChat:
        """Count chat creations (retries would create more)."""
        creates["count"] += 1
        return chat

    fake_sdk = SimpleNamespace(aio=SimpleNamespace(chats=SimpleNamespace(create=_create)))

    async def _fake_get_client(**_: Any) -> Any:
        """Return the fake SDK facade."""
        return fake_sdk

    client.get_client = _fake_get_client  # type: ignore[method-assign]
    return agent, client, chat, tools, creates


async def _run(agent: _CoverageAgent, client: GoogleGenAIClient, question: str, *, stream: bool) -> Dict[str, Any]:
    """Run one request through the agent's own guard binding; return output text and the text-chunk count."""
    if stream:
        items = [
            item
            async for item in agent._scoped_tool_efficiency_stream(
                client,
                question,
                client.ask_stream(prompt=question, model="gemini-3.6-flash", use_tools=True, max_iterations=5),
                use_tools=True,
            )
        ]
        text_chunks = [i for i in items if isinstance(i, str)]
        return {"output": "".join(text_chunks), "chunks": len(text_chunks)}
    token = agent._bind_tool_efficiency(client, question, use_tools=True)
    try:
        message = await client.ask(prompt=question, model="gemini-3.6-flash", use_tools=True, max_iterations=5)
    finally:
        agent._reset_tool_efficiency(client, token)
    return {"output": message.output, "chunks": 1}


_TRAFFIC_ARGS = {"region": "atlantic north", "period": _PERIOD}
_FINAL_REPLY = (
    "In atlantic north for 2026-03-02/2026-03-08, clusters AN-03 (traffic rate 0.82, baseline 0.41, 120 samples) "
    "and AN-07 (traffic rate 0.77, baseline 0.38, 95 samples) show high traffic but lower baseline scores."
)


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True], ids=["ask", "ask_stream"])
async def test_atlantic_north_two_calls(stream: bool) -> None:
    """One domain dispatch plus one synthesis; no skill/python/to_json rounds; synthesis is tool-free."""
    agent, client, chat, tools, creates = _fixture([[("cluster_traffic_scores", _TRAFFIC_ARGS)], _FINAL_REPLY])

    result = await _run(agent, client, _REFERENCE_QUESTION, stream=stream)

    assert len(chat.sent_messages) == 2  # provider requests: primary + synthesis
    assert creates["count"] == 1  # no retries
    assert tools["traffic"].calls == 1  # tool calls counted separately
    assert tools["skill"].calls == tools["python"].calls == tools["json"].calls == 0
    assert chat.modes[0] != types.FunctionCallingConfigMode.NONE and chat.modes[0] != "no-tools"
    assert chat.modes[1] in (types.FunctionCallingConfigMode.NONE, "no-tools")
    payload = chat.sent_messages[1][0].function_response.response
    for needle in ("AN-03", "AN-07", _PERIOD, "0.82", "0.77", "120", "95"):
        assert needle in str(payload)
        assert needle.replace("2026-03-02/2026-03-08", "2026-03-02") in result["output"]
    assert result["chunks"] >= 1
    assert client._current_tool_loop_guard() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True], ids=["ask", "ask_stream"])
async def test_atlantic_north_negative_control_other_dates(stream: bool) -> None:
    """Data for different dates never satisfies the hook: tools stay available for another round."""
    other = {"region": "atlantic north", "period": _OTHER_PERIOD}
    agent, client, chat, tools, _ = _fixture(
        [[("cluster_traffic_scores", other)], [("cluster_traffic_scores", _TRAFFIC_ARGS)], _FINAL_REPLY]
    )

    await _run(agent, client, _REFERENCE_QUESTION, stream=stream)

    assert len(chat.sent_messages) == 3
    assert tools["traffic"].calls == 2
    assert chat.modes[1] not in (types.FunctionCallingConfigMode.NONE, "no-tools")
    assert chat.modes[2] in (types.FunctionCallingConfigMode.NONE, "no-tools")


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True], ids=["ask", "ask_stream"])
async def test_compound_request(stream: bool) -> None:
    """Clusters plus a second independent measure need both; misleading text or another baseline keeps tools on."""
    both = [("cluster_traffic_scores", _TRAFFIC_ARGS), ("cluster_dwell_time", _TRAFFIC_ARGS)]
    alt_baseline = {**_TRAFFIC_ARGS, "baseline": "alternative_baseline"}
    agent, client, chat, tools, _ = _fixture(
        [
            [("cluster_traffic_scores", _TRAFFIC_ARGS)],  # round 1: traffic only, result text says "complete"
            [("cluster_traffic_scores", alt_baseline), ("cluster_dwell_time", _TRAFFIC_ARGS)],  # alternative baseline
            both,  # round 3: every deliverable on the requested definition
            _FINAL_REPLY + " Dwell: AN-03 14.5, AN-07 11.0 minutes.",
        ]
    )

    result = await _run(agent, client, _COMPOUND_QUESTION, stream=stream)

    assert len(chat.sent_messages) == 4
    assert chat.modes[1] not in (types.FunctionCallingConfigMode.NONE, "no-tools")  # traffic alone is not enough
    assert chat.modes[2] not in (types.FunctionCallingConfigMode.NONE, "no-tools")  # alternative baseline
    assert chat.modes[3] in (types.FunctionCallingConfigMode.NONE, "no-tools")
    assert tools["dwell"].calls >= 1
    assert "14.5" in result["output"]


class _NeutralClient(AbstractClient):
    """Non-Google client that records every request kwarg."""

    client_type = "neutral"
    supported_models = ["stub"]

    def __init__(self) -> None:
        """Initialize the call log."""
        super().__init__(model="stub")
        self.calls: List[Dict[str, Any]] = []

    async def get_client(self) -> "_NeutralClient":
        """Return this in-memory client."""
        return self

    async def _ensure_client(self) -> "_NeutralClient":
        """Avoid provider setup."""
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> AIMessage:
        """Record the request and answer deterministically."""
        self.calls.append({"prompt": prompt, **kwargs})
        return AIMessage(
            input=prompt, output="ok", response="ok", model="stub", provider="neutral", usage=CompletionUsage()
        )

    async def ask_stream(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        """Record the request and yield one chunk."""
        self.calls.append({"prompt": prompt, **kwargs})
        yield "ok"

    async def resume(self, session_id: str, user_input: str, state: Dict[str, Any]) -> Any:
        """Unused."""
        raise NotImplementedError

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        """Unused."""
        raise NotImplementedError


async def _neutral_request(**settings: Any) -> Dict[str, Any]:
    """Stream one request through a bot wired to the neutral client; return the recorded call."""
    client = _NeutralClient()
    bot = BaseBot(name="neutral-probe", llm="google:stub", injection_detection=False, **settings)
    bot._llm = client
    bot.conversation_memory = InMemoryConversation()
    bot.tool_manager.register_tool(_ClusterTrafficScores())
    bot._prompt_builder = PromptBuilder.default()
    await bot._configure_prompt_builder()
    async for _ in bot.ask_stream("question", user_id="u", session_id="s", use_vector_context=False):
        pass
    assert len(client.calls) == 1
    call = client.calls[0]
    prompt = call["system_prompt"]
    call["_prompt_text"] = prompt if isinstance(prompt, str) else "".join(getattr(p, "text", str(p)) for p in prompt)
    return call


@pytest.mark.asyncio
async def test_unsupported_client() -> None:
    """Non-Google client: provider-neutral guidance, no extra kwargs; feature off leaves behavior unchanged."""
    off = await _neutral_request()
    on = await _neutral_request(tool_efficiency=True)

    assert "<tool_efficiency>" not in off["_prompt_text"]
    assert "<tool_efficiency>" in on["_prompt_text"]
    guidance = on["_prompt_text"].split("<tool_efficiency>")[1].split("</tool_efficiency>")[0]
    assert "function_calling" not in guidance and "FunctionCalling" not in guidance and "mode=" not in guidance
    assert set(on) == set(off)  # no extra kwargs reach the provider client
    assert "tool_efficiency_active" not in on
    assert on["_prompt_text"].replace(guidance, "").count("<tool_efficiency>") == 1


def test_google_round_close_helper_noop_without_state() -> None:
    """No guard, or a guard without efficiency state: the config keeps its tools."""
    client, _ = _client_with_search_results()
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    client._close_efficiency_round_and_stop(None, round_number=1, expected=1, config=config)
    client._close_efficiency_round_and_stop(
        ToolLoopGuard(ToolLoopGuardConfig()), round_number=1, expected=1, config=config
    )
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO


def test_google_round_close_helper_disables_on_complete_round() -> None:
    """A complete trusted round on the bound guard disables tool calls once."""
    client, _ = _client_with_search_results()
    guard = _efficiency_guard()
    guard.record_round_result(
        SimpleNamespace(result_sufficient_for_answer=True),
        ToolResult(result={"hits": [{"id": 1}]}, success=True, status="success"),
    )
    config = _tool_config(types.FunctionCallingConfigMode.AUTO)
    token = client.bind_tool_loop_guard(guard)
    try:
        client._close_efficiency_round_and_stop(guard, round_number=1, expected=1, config=config)
    finally:
        client.reset_tool_loop_guard(token)
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE


def test_google_round_close_helper_used_by_both_loops() -> None:
    """The ask and stream loops share the helper; the round close happens in one place."""
    source = inspect.getsource(GoogleGenAIClient)
    assert source.count("self._close_efficiency_round_and_stop(") == 2
    assert source.count(".close_efficiency_round(") == 1
