"""FEAT-1013: GoogleGenAIClient tool-loop guard behaviour (ask() path; TASK-6364 appends the stream tests)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, AsyncIterator, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import types

from parrot.clients.google import GoogleGenAIClient
from parrot.clients.tool_loop_guard import ToolEfficiencyPolicy, ToolLoopGuard, ToolLoopGuardConfig
from parrot.tools.abstract import ToolResult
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
    guard._attach_efficiency(ToolEfficiencyPolicy(), max_rounds=max_rounds, coverage=coverage)
    return guard


def _patch_dispatch(client: GoogleGenAIClient, *, sufficient: bool = True, status: str = "success") -> None:
    """Replace tool dispatch with a fake that records each result on the active guard."""

    async def _fake_execute(tool_name: str, parameters: Any, *args: Any, **kwargs: Any) -> Any:
        """Record a ToolResult of ``status`` on the bound guard and return a plain payload."""
        guard = client._current_tool_loop_guard()
        record = ToolResult(result={"hits": [{"id": 1}]}, success=status == "success", status=status)
        guard._record_round_result(SimpleNamespace(result_sufficient_for_answer=sufficient), record)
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
