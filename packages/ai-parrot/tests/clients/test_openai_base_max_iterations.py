"""Offline FEAT-1015 regressions for shared OpenAI and Mantle round limits."""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import AsyncMock, patch

import pytest

from parrot.clients.amazon.budget import FINALIZATION_INSTRUCTION, MantleBudgetAdapter
from parrot.clients.amazon.nova.mantle import BedrockMantleClient
from parrot.clients.budget_scope import BudgetRegistry
from parrot.clients.openai_base import ROUND_LIMIT_INSTRUCTION, OpenAIBaseClient
from parrot.core.exceptions import BudgetExhausted
from parrot.models.responses import AIMessage
from parrot.models.token_budget import TokenBudgetPolicy


def _tool_call(call_id: str) -> SimpleNamespace:
    """Build one OpenAI-shaped tool call."""
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name="lookup", arguments='{"query": "value"}'),
    )


def _response(
    number: int,
    *,
    tool_calls: bool,
    content: str | None = None,
) -> SimpleNamespace:
    """Build an OpenAI-shaped response with deterministic usage."""
    message = SimpleNamespace(
        content=content if content is not None else (f"tool-response-{number}" if tool_calls else f"answer-{number}"),
        tool_calls=[_tool_call(f"call-{number}")] if tool_calls else None,
        role="assistant",
    )
    usage = SimpleNamespace(
        prompt_tokens=number,
        completion_tokens=number,
        total_tokens=number * 2,
        model_dump=lambda: {
            "prompt_tokens": number,
            "completion_tokens": number,
            "total_tokens": number * 2,
        },
    )
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=message,
                finish_reason="tool_calls" if tool_calls else "stop",
                stop_reason=None,
            )
        ],
        usage=usage,
        model_dump=dict,
    )


class _OfflineClient(OpenAIBaseClient):
    """OpenAI-wire client double that never opens an SDK client."""

    client_name = "offline-openai"
    _default_model = "offline-model"

    def __init__(
        self,
        response_factory: Callable[[int, dict[str, Any]], SimpleNamespace | BaseException],
        *,
        max_iterations: int | None = None,
    ) -> None:
        super().__init__(model="offline-model", use_tools=True, max_iterations=max_iterations)
        self.response_factory = response_factory
        self.requests: list[dict[str, Any]] = []
        self.executed_tools: list[tuple[str, dict[str, Any]]] = []

    async def _ensure_client(self, **hints: Any) -> None:
        """Avoid opening a real SDK client."""
        return None

    def _prepare_tools(self, filter_names: list[str] | None = None) -> list[dict[str, Any]]:
        """Return one stable tool schema."""
        return [
            {
                "type": "function",
                "function": {
                    "name": "lookup",
                    "description": "Look up a value.",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ]

    async def _execute_tool(self, tool_name: str, tool_args: dict[str, Any]) -> str:
        """Record an offline tool execution."""
        self.executed_tools.append((tool_name, tool_args))
        return "tool-result"

    async def _chat_completion(
        self,
        model: str,
        messages: Any,
        use_tools: bool = False,
        stream: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Capture immutable request snapshots and return the configured response."""
        self.requests.append(
            {
                "model": model,
                "messages": copy.deepcopy(messages),
                "use_tools": use_tools,
                "stream": stream,
                "kwargs": copy.deepcopy(kwargs),
            }
        )
        response = self.response_factory(len(self.requests), kwargs)
        if isinstance(response, BaseException):
            raise response
        return response


class _LedgerDouble:
    """Minimal ledger used to verify public-method budget metadata."""

    def __init__(self) -> None:
        self.answer_complete = True

    async def set_answer_complete(self, complete: bool) -> None:
        """Record terminal answer completeness."""
        self.answer_complete = complete

    async def report(self) -> SimpleNamespace:
        """Return an SDK-shaped report object."""
        return SimpleNamespace(model_dump=lambda: {"answer_complete": self.answer_complete})


class _CallContextDouble:
    """Record budget call-context updates without importing private state."""

    def __init__(self, initial: dict[str, Any]) -> None:
        self.value = initial
        self.updates: list[dict[str, Any]] = []

    def get(self) -> dict[str, Any]:
        """Return the current call context."""
        return self.value

    def set(self, value: dict[str, Any]) -> object:
        """Store and record a call context."""
        self.value = value
        self.updates.append(copy.deepcopy(value))
        return object()

    def reset(self, token: object) -> None:
        """Satisfy the ContextVar protocol used by finalization."""
        return None


@pytest.mark.asyncio
async def test_loop_synthesis_after_max_iterations() -> None:
    """The fifth completion synthesizes after exactly three executed tool rounds."""
    client = _OfflineClient(
        lambda number, kwargs: _response(number + 1, tool_calls=kwargs.get("tool_choice") != "none")
    )
    initial = _response(1, tool_calls=True)
    messages = [{"role": "user", "content": "question"}]
    args = {"tools": client._prepare_tools(), "tool_choice": "auto", "temperature": 0.2}

    result, _, tool_calls, _, round_number = await client._run_tool_call_loop(
        result=initial.choices[0].message,
        response=initial,
        messages=messages,
        model_str="offline-model",
        use_tools=True,
        args=args,
        call_completion=client._chat_completion,
        max_iterations=3,
    )

    assert result.content == "answer-5"
    assert round_number == 5
    assert len(tool_calls) == 3
    assert len(client.executed_tools) == 3
    assert len(client.requests) == 4
    assert client.requests[2]["kwargs"]["tool_choice"] == "auto"
    assert client.requests[3]["kwargs"]["tool_choice"] == "none"
    assert client.requests[3]["kwargs"]["tools"] == args["tools"]
    assert client.requests[3]["messages"][-1] == {"role": "user", "content": ROUND_LIMIT_INSTRUCTION}
    assert not any(message.get("content") == "tool-response-4" for message in client.requests[3]["messages"])
    assert args["tool_choice"] == "auto"


@pytest.mark.asyncio
async def test_loop_answer_on_request_after_last_round() -> None:
    """An answer on request N+1 does not trigger synthesis or a marker condition."""
    client = _OfflineClient(lambda number, kwargs: _response(number + 1, tool_calls=number < 3))
    initial = _response(1, tool_calls=True)
    messages = [{"role": "user", "content": "question"}]

    result, _, _, _, round_number = await client._run_tool_call_loop(
        result=initial.choices[0].message,
        response=initial,
        messages=messages,
        model_str="offline-model",
        use_tools=True,
        args={"tools": client._prepare_tools(), "tool_choice": "auto"},
        call_completion=client._chat_completion,
        max_iterations=3,
    )

    assert result.content == "answer-4"
    assert round_number == 4
    assert len(client.executed_tools) == 3
    assert all(request["kwargs"]["tool_choice"] == "auto" for request in client.requests)
    assert all(message.get("content") != ROUND_LIMIT_INSTRUCTION for message in messages)


@pytest.mark.asyncio
async def test_loop_without_limit_is_unchanged() -> None:
    """The base default remains unbounded across twenty executed tool rounds."""
    client = _OfflineClient(lambda number, kwargs: _response(number + 1, tool_calls=number < 20))
    initial = _response(1, tool_calls=True)
    messages = [{"role": "user", "content": "question"}]

    result, _, _, _, round_number = await client._run_tool_call_loop(
        result=initial.choices[0].message,
        response=initial,
        messages=messages,
        model_str="offline-model",
        use_tools=True,
        args={"tools": client._prepare_tools(), "tool_choice": "auto"},
        call_completion=client._chat_completion,
    )

    assert result.content == "answer-21"
    assert round_number == 21
    assert len(client.executed_tools) == 20
    assert len(client.requests) == 20
    assert all(request["kwargs"]["tool_choice"] == "auto" for request in client.requests)
    assert all(message.get("content") != ROUND_LIMIT_INSTRUCTION for message in messages)


def test_round_limit_request_without_tools() -> None:
    """A tool-free request only gains the instruction and leaves args untouched."""
    messages = [{"role": "user", "content": "question"}]
    args = {"temperature": 0.1}
    original_args = copy.deepcopy(args)

    selected_args = OpenAIBaseClient._round_limit_request(messages, args)

    assert selected_args == original_args
    assert selected_args is not args
    assert "tool_choice" not in selected_args
    assert args == original_args
    assert messages[-1] == {"role": "user", "content": ROUND_LIMIT_INSTRUCTION}


@pytest.mark.asyncio
async def test_loop_synthesis_accumulates_usage_and_advances_budget_round() -> None:
    """Discarded and synthesis usage count once under one call id and work phase."""
    context = _CallContextDouble({"call_id": "original-call", "round_number": 1, "phase": "work"})
    client = _OfflineClient(
        lambda number, kwargs: _response(number + 1, tool_calls=kwargs.get("tool_choice") != "none")
    )
    initial = _response(1, tool_calls=True)

    with patch("parrot.clients.openai_base._BUDGET_CALL_CTX", context):
        _, _, _, usage, round_number = await client._run_tool_call_loop(
            result=initial.choices[0].message,
            response=initial,
            messages=[{"role": "user", "content": "question"}],
            model_str="offline-model",
            use_tools=True,
            args={"tools": client._prepare_tools(), "tool_choice": "auto"},
            call_completion=client._chat_completion,
            track_usage=True,
            max_iterations=1,
        )

    assert round_number == 3
    assert usage is not None
    assert usage.prompt_tokens == 6
    assert usage.completion_tokens == 6
    assert usage.total_tokens == 12
    assert context.updates[-1] == {"call_id": "original-call", "round_number": 3, "phase": "work"}

    no_tracking_client = _OfflineClient(lambda number, kwargs: _response(number + 1, tool_calls=False))
    _, _, _, untracked_usage, _ = await no_tracking_client._run_tool_call_loop(
        result=initial.choices[0].message,
        response=initial,
        messages=[{"role": "user", "content": "question"}],
        model_str="offline-model",
        use_tools=True,
        args={},
        call_completion=no_tracking_client._chat_completion,
        track_usage=False,
    )
    assert untracked_usage is None

    ask_client = _OfflineClient(
        lambda number, kwargs: _response(number, tool_calls=kwargs.get("tool_choice") != "none"),
        max_iterations=1,
    )
    answer = await ask_client.ask("question", use_tools=True)
    assert answer.usage.prompt_tokens == 6
    assert answer.usage.completion_tokens == 6
    assert answer.usage.total_tokens == 12
    assert answer.usage.extra_usage["rounds"] == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("method_name", ["ask", "resume"])
@pytest.mark.parametrize("budgeted", [False, True])
async def test_loop_synthesis_tool_calls_not_executed(method_name: str, budgeted: bool) -> None:
    """Terminal tool calls are not executed and active ledgers become incomplete."""
    client = _OfflineClient(
        lambda number, kwargs: _response(number, tool_calls=True, content="terminal text"),
        max_iterations=1,
    )
    ledger = _LedgerDouble()
    scope = SimpleNamespace(ledger=ledger)
    scope_patch = patch("parrot.clients.openai_base.current_budget_scope", return_value=scope if budgeted else None)

    with scope_patch:
        if method_name == "ask":
            answer = await client.ask("question", use_tools=True)
        else:
            answer = await client.resume(
                "session",
                "continue",
                {
                    "messages": [{"role": "assistant", "content": None, "tool_calls": []}],
                    "tool_call_id": "handoff",
                    "agent_name": "offline-model",
                },
            )

    assert answer.output == "terminal text"
    assert len(client.executed_tools) == 1
    assert answer.metadata["max_iterations_reached"] is True
    if budgeted:
        assert answer.metadata["token_budget"]["answer_complete"] is False
        assert ledger.answer_complete is False
    else:
        assert "token_budget" not in answer.metadata


@pytest.mark.asyncio
async def test_active_budget_loop_marks_terminal_tool_response_incomplete() -> None:
    """A real active budget ledger records an incomplete synthesis answer."""
    registry = BudgetRegistry()
    scope = await registry.create(TokenBudgetPolicy(token_budget=10_000))
    client = _OfflineClient(lambda number, kwargs: _response(number + 1, tool_calls=True), max_iterations=1)
    initial = _response(1, tool_calls=True)

    async with scope:
        await client._run_tool_call_loop(
            result=initial.choices[0].message,
            response=initial,
            messages=[{"role": "user", "content": "question"}],
            model_str="offline-model",
            use_tools=True,
            args={"tools": client._prepare_tools(), "tool_choice": "auto"},
            call_completion=client._chat_completion,
            max_iterations=1,
        )
        report = await scope.ledger.report()

    assert report.answer_complete is False


@pytest.mark.asyncio
async def test_ask_sets_marker_only_for_synthesis() -> None:
    """Ask marks synthesis but not an ordinary answer on request N+1."""
    synthesis_client = _OfflineClient(
        lambda number, kwargs: _response(number, tool_calls=kwargs.get("tool_choice") != "none"),
        max_iterations=1,
    )
    synthesis = await synthesis_client.ask("question", use_tools=True)
    assert synthesis.metadata["max_iterations_reached"] is True

    ordinary_client = _OfflineClient(lambda number, kwargs: _response(number, tool_calls=number == 1), max_iterations=1)
    ordinary = await ordinary_client.ask("question", use_tools=True)
    assert "max_iterations_reached" not in ordinary.metadata


@pytest.mark.asyncio
async def test_resume_sets_marker() -> None:
    """Resume uses the client default and marks a successful synthesis response."""
    client = _OfflineClient(lambda number, kwargs: _response(number, tool_calls=number < 3), max_iterations=1)
    answer = await client.resume(
        "session",
        "continue",
        {
            "messages": [{"role": "assistant", "content": None, "tool_calls": []}],
            "tool_call_id": "handoff",
            "agent_name": "offline-model",
        },
    )
    assert answer.metadata["max_iterations_reached"] is True
    assert len(client.executed_tools) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("method_name", ["ask", "resume"])
async def test_mantle_synthesis_budget_denial_finalizes(method_name: str) -> None:
    """Denied synthesis finalizes once, preserves forced state, and omits the marker."""
    client = _OfflineClient(
        lambda number, kwargs: (
            BudgetExhausted("synthesis denied") if number == 3 else _response(number, tool_calls=True)
        ),
        max_iterations=1,
    )
    final_response = _response(4, tool_calls=False, content="budget final")
    finalize = AsyncMock(return_value=final_response)
    ledger = _LedgerDouble()
    scope = SimpleNamespace(ledger=ledger)

    with (
        patch.object(client, "_finalize_budgeted_chat", finalize),
        patch("parrot.clients.openai_base.current_budget_scope", return_value=scope),
    ):
        if method_name == "ask":
            answer = await client.ask("question", use_tools=True)
        else:
            answer = await client.resume(
                "session",
                "continue",
                {
                    "messages": [{"role": "assistant", "content": None, "tool_calls": []}],
                    "tool_call_id": "handoff",
                    "agent_name": "offline-model",
                },
            )

    finalize.assert_awaited_once()
    assert answer.output == "budget final"
    assert answer.stop_reason == "budget_exhausted"
    assert "max_iterations_reached" not in answer.metadata
    assert len(client.executed_tools) == 1


def _instruction_count(messages: list[dict[str, Any]]) -> int:
    """Count FINALIZATION_INSTRUCTION across string and text-block contents."""
    total = 0
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            total += content.count(FINALIZATION_INSTRUCTION)
        elif isinstance(content, list):
            total += sum(
                str(block.get("text", "")).count(FINALIZATION_INSTRUCTION)
                for block in content
                if isinstance(block, dict)
            )
    return total


@pytest.mark.asyncio
@pytest.mark.parametrize("method_name", ["ask", "resume"])
async def test_mantle_round_limit_denial_finalizes_with_one_instruction(method_name: str) -> None:
    """A denied round-limit request hands finalization no round-limit message; the final request says it once."""
    client = _OfflineClient(
        lambda number, kwargs: (
            BudgetExhausted("synthesis denied") if number == 3 else _response(number, tool_calls=True)
        ),
        max_iterations=1,
    )
    final_response = _response(4, tool_calls=False, content="budget final")
    captured: list[list[dict[str, Any]]] = []

    async def _capture(messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        captured.append(copy.deepcopy(messages))
        return final_response

    scope = SimpleNamespace(ledger=_LedgerDouble())
    with (
        patch.object(client, "_finalize_budgeted_chat", _capture),
        patch("parrot.clients.openai_base.current_budget_scope", return_value=scope),
    ):
        if method_name == "ask":
            await client.ask("question", use_tools=True)
        else:
            await client.resume(
                "session",
                "continue",
                {
                    "messages": [{"role": "assistant", "content": None, "tool_calls": []}],
                    "tool_call_id": "handoff",
                    "agent_name": "offline-model",
                },
            )

    assert len(captured) == 1
    assert all(message.get("content") != ROUND_LIMIT_INSTRUCTION for message in captured[0])
    frame = {
        "payload": {"model": "offline-model", "messages": captured[0]},
        "completed_tool_calls": [],
        "pending_tool_calls": [],
        "answer_text": "",
    }
    final_payload = MantleBudgetAdapter().prepare_finalization(frame)
    assert _instruction_count(final_payload["messages"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "final_error",
    [
        BudgetExhausted("child scope exhausted", report={"partial_text": "partial"}),
        BudgetExhausted("finalization already claimed", report={"partial_text": "partial"}),
        BudgetExhausted("final allowance exhausted", report={"partial_text": "partial"}),
        BudgetExhausted("finalization failed", report={"partial_text": "partial"}),
    ],
)
async def test_mantle_synthesis_budget_denial_propagates(final_error: BudgetExhausted) -> None:
    """Unavailable or failed finalization propagates with partial evidence."""
    client = _OfflineClient(
        lambda number, kwargs: (
            BudgetExhausted("synthesis denied") if number == 3 else _response(number, tool_calls=True)
        ),
        max_iterations=1,
    )

    with patch.object(client, "_finalize_budgeted_chat", AsyncMock(side_effect=final_error)):
        with pytest.raises(BudgetExhausted) as exc_info:
            await client.ask("question", use_tools=True)

    assert exc_info.value.report["partial_text"] == "partial"
    assert len(client.executed_tools) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [0, -1, True, "3"])
async def test_invalid_max_iterations_raises_before_request(value: Any) -> None:
    """Invalid per-call and client defaults fail before any model request."""
    client = _OfflineClient(lambda number, kwargs: _response(number, tool_calls=False))
    with pytest.raises(ValueError):
        await client.ask("question", max_iterations=value)
    assert client.requests == []

    client.max_iterations = value
    with pytest.raises(ValueError):
        await client.resume(
            "session",
            "continue",
            {"messages": [], "tool_call_id": "handoff", "agent_name": "offline-model"},
        )
    assert client.requests == []


def test_constructor_rejects_invalid_max_iterations() -> None:
    """Constructor overrides are validated eagerly."""
    with pytest.raises(ValueError):
        _OfflineClient(lambda number, kwargs: _response(number, tool_calls=False), max_iterations=0)


@pytest.mark.asyncio
async def test_per_client_defaults() -> None:
    """Only Mantle opts into 15 rounds, and an instance override bounds ask."""
    assert OpenAIBaseClient.max_iterations is None
    assert BedrockMantleClient.max_iterations == 15

    client = BedrockMantleClient(api_key="test-key", region="us-east-1", max_iterations=2, model="offline-model")
    requests: list[dict[str, Any]] = []

    async def completion(model: str, messages: Any, use_tools: bool = False, **kwargs: Any) -> SimpleNamespace:
        requests.append({"messages": copy.deepcopy(messages), "kwargs": copy.deepcopy(kwargs)})
        return _response(len(requests), tool_calls=kwargs.get("tool_choice") != "none")

    with (
        patch.object(client, "_chat_completion", AsyncMock(side_effect=completion)),
        patch.object(client, "_execute_tool", AsyncMock(return_value="tool-result")) as execute_tool,
        patch.object(
            client,
            "_prepare_tools",
            return_value=_OfflineClient(lambda n, k: _response(n, tool_calls=False))._prepare_tools(),
        ),
    ):
        answer = await client.ask("question", use_tools=True)

    assert client.max_iterations == 2
    assert len(requests) == 4
    assert execute_tool.await_count == 2
    assert answer.metadata["max_iterations_reached"] is True


def test_ask_stream_is_untouched() -> None:
    """Streaming exposes no round-limit argument and retains its 25-round cap."""
    function = OpenAIBaseClient.ask_stream
    while hasattr(function, "__wrapped__"):
        function = function.__wrapped__
    positional = function.__code__.co_argcount + function.__code__.co_kwonlyargcount
    parameters = function.__code__.co_varnames[:positional]
    assert "max_iterations" not in parameters
    assert 25 in function.__code__.co_consts


def test_ai_message_contract_remains_stable() -> None:
    """The public methods still return the established AIMessage type."""
    assert AIMessage.model_fields["metadata"].default_factory is dict
