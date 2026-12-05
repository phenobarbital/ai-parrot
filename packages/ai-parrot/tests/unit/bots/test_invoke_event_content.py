"""FEAT-971 — AfterInvokeEvent / InvokeFailedEvent carry the turn's question, response and turn id.

TASK-6117 adds the helper tests; TASK-6118 (success paths) and TASK-6119 (failure paths) extend this
module with the bot-path tests driven by the ``make_bot`` fixture (tests/unit/bots/conftest.py:318).
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from navigator_eventbus.lifecycle.registry import EventRegistry
from navigator_eventbus.lifecycle.trace import TraceContext
from parrot.bots.base import _TERMINAL_DISPATCHES, _emit_terminal, _invoke_content
from parrot.core.events.lifecycle.events import AfterInvokeEvent
from parrot.models import AIMessage, CompletionUsage

_ASK_KWARGS = {"use_conversation_history": False, "use_tools": False, "use_vector_context": False}


def _msg(**kwargs: Any) -> AIMessage:
    """An AIMessage with the stub defaults the bot fixtures use."""
    base = {"input": "q", "output": "a", "model": "stub", "provider": "stub", "usage": CompletionUsage()}
    base.update(kwargs)
    return AIMessage(**base)


class _Exploding:
    """A message whose attribute reads raise."""

    @property
    def response(self) -> str:
        raise RuntimeError("boom")

    @property
    def output(self) -> str:
        raise RuntimeError("boom")

    @property
    def turn_id(self) -> str:
        raise RuntimeError("boom")


def test_invoke_content_never_raises() -> None:
    """AC6: unreadable attributes yield None; a None message keeps question; text wins over response."""
    assert _invoke_content("q", _Exploding())["response"] is None
    assert _invoke_content("q", _Exploding(), "t") == {"question": "q", "response": None, "turn_id": None}
    assert _invoke_content("q", None) == {"question": "q", "response": None, "turn_id": None}
    assert _invoke_content(None, None) == {"question": None, "response": None, "turn_id": None}
    assert _invoke_content("q", None, "x")["response"] == "x"
    assert _invoke_content("q", _msg(response="wrapper"), "persisted")["response"] == "persisted"
    assert _invoke_content("q", _msg(response="wrapper"))["response"] == "wrapper"
    assert _invoke_content("q", _msg(response=None, output="plain"))["response"] == "plain"

    class _BadStr:
        def __str__(self) -> str:
            raise ValueError("no")

    assert _invoke_content(_BadStr(), None)["question"] is None
    content = _invoke_content("q", _msg(turn_id="t"))
    event = AfterInvokeEvent(trace_context=TraceContext.new_root(), **content)
    assert event.question == "q" and event.turn_id == "t"


def test_invoke_content_structured_output_is_none() -> None:
    """AC21/AC25 (helper half of test_structured_output_never_on_event)."""
    assert _invoke_content("q", _msg(output={"secret": "s3cr3t"}, response=None), "x")["response"] is None
    assert _invoke_content("q", _msg(output={"secret": "s3cr3t"}, response=None))["response"] is None

    class _Frame:
        def to_string(self) -> str:
            return "s3cr3t"

    class _Holder:
        output = _Frame()
        response = None
        turn_id = None

    assert _invoke_content("q", _Holder(), "s3cr3t")["response"] is None
    assert _invoke_content("q", _msg(), "x", has_text=False)["response"] is None
    assert _invoke_content("q", None, "x", has_text=False)["response"] is None


def test_invoke_content_empty_text_is_authoritative() -> None:
    """AC28 (helper half of test_persisted_empty_text_is_authoritative)."""
    assert _invoke_content("q", _msg(response="wrapper"), "")["response"] == ""


@pytest.mark.asyncio
async def test_emit_terminal_completes_dispatch_when_caller_cancelled() -> None:
    """AC26 (helper level): cancelling the caller does not truncate the dispatch."""
    registry = EventRegistry(forward_to_global=False)
    gate = asyncio.Event()
    received: list[Any] = []

    async def blocker(event: Any) -> None:
        await gate.wait()

    async def recorder(event: Any) -> None:
        await gate.wait()
        received.append(event)

    registry.subscribe(AfterInvokeEvent, blocker)
    registry.subscribe(AfterInvokeEvent, recorder)
    event = AfterInvokeEvent(trace_context=TraceContext.new_root(), question="q")
    caller = asyncio.ensure_future(_emit_terminal(registry, event))
    await asyncio.sleep(0.05)
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    assert received == []
    assert len(_TERMINAL_DISPATCHES) == 1
    gate.set()
    await asyncio.gather(*list(_TERMINAL_DISPATCHES))
    assert received == [event]
    await asyncio.sleep(0)
    assert not _TERMINAL_DISPATCHES


# ---------------------------------------------------------------------------
# TASK-6118 — success-path bot tests
# ---------------------------------------------------------------------------

from parrot.bots.guardrails.base import (  # noqa: E402
    Guardrail,
    GuardrailAction,
    GuardrailResult,
    GuardrailStage,
)
from parrot.core.events.lifecycle.events import BeforeInvokeEvent, InvokeFailedEvent  # noqa: E402

_CONV_KWARGS = {"use_conversation_history": False, "use_tools": False, "use_vector_context": False}


def _record(bot: Any) -> list:
    """Subscribe a recorder to the invoke events of ``bot``; returns the live list."""
    events: list = []

    async def _capture(event: Any) -> None:
        events.append(event)

    for cls in (BeforeInvokeEvent, AfterInvokeEvent, InvokeFailedEvent):
        bot.events.subscribe(cls, _capture)
    return events


def _terminals(events: list) -> list:
    return [e for e in events if isinstance(e, (AfterInvokeEvent, InvokeFailedEvent))]


async def _run(bot: Any, method: str, question: str, **kwargs: Any) -> Any:
    """Drive ``method`` to completion; for ``ask_stream`` return the final AIMessage."""
    if method == "ask":
        return await bot.ask(question, **{**_CONV_KWARGS, **kwargs})
    if method == "conversation":
        return await bot.conversation(question, **{**_CONV_KWARGS, **kwargs})
    last = None
    async for item in bot.ask_stream(question, **{**_CONV_KWARGS, **kwargs}):
        last = item
    return last


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "ask_stream", "conversation"])
async def test_after_invoke_carries_question_and_response(make_bot: Any, method: str) -> None:
    """AC2–AC4: question, response text and turn id on AfterInvokeEvent."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)
    result = await _run(bot, method, "hello there", turn_id="T-1")
    after = [e for e in events if isinstance(e, AfterInvokeEvent)]
    assert len(after) == 1 and len(_terminals(events)) == 1
    assert after[0].question == "hello there"
    assert after[0].response == "ok"
    assert after[0].turn_id == str(result.turn_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "ask_stream", "conversation"])
async def test_event_question_not_truncated(make_bot: Any, method: str) -> None:
    """AC5: a long question arrives whole on AfterInvokeEvent; BeforeInvokeEvent stays cut."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)
    long_q = "x" * 2000
    await _run(bot, method, long_q)
    after = next(e for e in events if isinstance(e, AfterInvokeEvent))
    before = next(e for e in events if isinstance(e, BeforeInvokeEvent))
    assert after.question == long_q
    assert len(before.question) == 512


class _StubOutputGuardrail(Guardrail):
    """OUTPUT guardrail: ``transform`` redacts the secret, ``block`` blocks, ``empty`` transforms to ``""``."""

    name = "stub-output"
    stages = {GuardrailStage.OUTPUT}
    priority = 20

    def __init__(self, mode: str) -> None:
        self.mode = mode

    async def check(self, content: str, ctx: Any) -> GuardrailResult:
        if self.mode == "block":
            return GuardrailResult(action=GuardrailAction.BLOCK, reason="no")
        if self.mode == "empty":
            return GuardrailResult(action=GuardrailAction.TRANSFORM, content="")
        return GuardrailResult(action=GuardrailAction.TRANSFORM, content=content.replace("S3CR3T", "[REDACTED]"))


def _spy_persist(bot: Any) -> list:
    """Record the ``assistant_text`` handed to ``_persist_finalized_turn``."""
    persisted: list = []
    original = bot._persist_finalized_turn

    async def spy(*args: Any, **kwargs: Any) -> Any:
        persisted.append(kwargs.get("assistant_text"))
        return await original(*args, **kwargs)

    bot._persist_finalized_turn = spy
    return persisted


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "conversation"])
@pytest.mark.parametrize("mode", ["transform", "block"])
async def test_event_response_is_post_guardrail(make_bot: Any, method: str, mode: str) -> None:
    """The event response is the post-OUTPUT-guardrail text, equal to the persisted text."""
    bot = make_bot()
    await bot.configure()
    bot._llm.reply = "the secret is S3CR3T"
    bot._guardrail_pipelines[GuardrailStage.OUTPUT].add(_StubOutputGuardrail(mode))
    events = _record(bot)
    persisted = _spy_persist(bot)
    await _run(bot, method, "tell me")
    after = next(e for e in events if isinstance(e, AfterInvokeEvent))
    assert "S3CR3T" not in (after.response or "")
    assert after.response == persisted[0]
    assert after.response == ("the secret is [REDACTED]" if mode == "transform" else after.response)
    assert after.response


@pytest.mark.asyncio
async def test_stream_event_response_equals_persisted_turn(make_bot: Any) -> None:
    """Q8: the stream event response is the streamed text the turn persists."""
    bot = make_bot()
    await bot.configure()
    bot._llm.reply = "streamed text"
    events = _record(bot)
    saved: list = []
    original = bot._persist_turn_unit

    async def spy(*args: Any, **kwargs: Any) -> Any:
        saved.append((args, kwargs))
        return await original(*args, **kwargs)

    bot._persist_turn_unit = spy
    await _run(bot, "ask_stream", "q", use_conversation_history=True, user_id="u", session_id="s")
    after = next(e for e in events if isinstance(e, AfterInvokeEvent))
    assert after.response == "streamed text"
    assert saved, "the stream turn was persisted"
    turn = saved[0][0][2]
    assert getattr(turn, "assistant_response", None) == after.response


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "conversation"])
async def test_structured_output_never_on_event(make_bot: Any, method: str) -> None:
    """AC21/AC25: structured-only client output never reaches the event."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    async def structured_ask(prompt: str, **kwargs: Any) -> AIMessage:
        return _msg(input=prompt, output={"secret": "s3cr3t"}, response=None, turn_id="T-s")

    bot._llm.ask = structured_ask
    await _run(bot, method, "q")
    after = next(e for e in events if isinstance(e, AfterInvokeEvent))
    assert after.response is None
    assert "s3cr3t" not in str(after.to_dict())


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "conversation"])
async def test_persisted_empty_text_is_authoritative(make_bot: Any, method: str) -> None:
    """AC28: a TRANSFORM to "" is persisted as "" and is the event response (no fallback)."""
    bot = make_bot()
    await bot.configure()
    bot._guardrail_pipelines[GuardrailStage.OUTPUT].add(_StubOutputGuardrail("empty"))
    events = _record(bot)
    persisted = _spy_persist(bot)
    await _run(bot, method, "q")
    after = next(e for e in events if isinstance(e, AfterInvokeEvent))
    assert persisted == [""]
    assert after.response == ""


@pytest.mark.asyncio
async def test_stream_turn_id_is_bot_turn_id(make_bot: Any) -> None:
    """The final stream message, the event and the bot's turn id agree even if the client minted another."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    async def client_stream(prompt: str, **kwargs: Any):
        yield "ok"
        yield _msg(input=prompt, turn_id="client-minted")

    bot._llm.ask_stream = client_stream
    final = await _run(bot, "ask_stream", "q", turn_id="T-1")
    after = next(e for e in events if isinstance(e, AfterInvokeEvent))
    assert final.turn_id == after.turn_id == "T-1"


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "ask_stream", "conversation"])
async def test_context_exit_failure_emits_only_failed(make_bot: Any, monkeypatch: Any, method: str) -> None:
    """AC22/AC23: a failure on LLM context exit / close yields one InvokeFailedEvent, no success event."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    async def bad_exit(self: Any, *args: Any) -> bool:
        raise RuntimeError("exit boom")

    if method == "conversation":
        async def bad_close() -> None:
            raise RuntimeError("exit boom")

        monkeypatch.setattr(bot._llm, "close", bad_close, raising=False)
        monkeypatch.setattr(type(bot._llm), "__aexit__", bad_exit)
    else:
        monkeypatch.setattr(type(bot._llm), "__aexit__", bad_exit)
    with pytest.raises(RuntimeError, match="exit boom"):
        await _run(bot, method, "q")
    terminals = _terminals(events)
    assert [type(e) for e in terminals] == [InvokeFailedEvent]


@pytest.mark.asyncio
async def test_conversation_finalization_failure_emits_only_failed(make_bot: Any) -> None:
    """conversation: a failing get_response yields only InvokeFailedEvent."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    async def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("finalize boom")

    bot.get_response = boom
    with pytest.raises(RuntimeError, match="finalize boom"):
        await _run(bot, "conversation", "q")
    assert [type(e) for e in _terminals(events)] == [InvokeFailedEvent]


@pytest.mark.asyncio
async def test_stream_cancel_during_suggestions_emits_only_failed(make_bot: Any) -> None:
    """ask_stream: cancellation while attaching inline suggestions yields no AfterInvokeEvent."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)
    gate = asyncio.Event()

    async def slow_attach(*args: Any, **kwargs: Any) -> Any:
        await gate.wait()

    bot._attach_suggestions = slow_attach

    async def consume() -> None:
        async for _ in bot.ask_stream("q", **_CONV_KWARGS):
            pass

    task = asyncio.ensure_future(consume())
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.gather(*list(_TERMINAL_DISPATCHES))
    terminals = _terminals(events)
    assert [type(e) for e in terminals] == [InvokeFailedEvent]
    assert terminals[0].error_type == "CancelledError"


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "ask_stream"])
async def test_direct_skill_reply_emits_no_invoke_event(make_bot: Any, method: str) -> None:
    """Q3: a deterministic /skills direct reply emits no invoke event."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    class _Turn:
        question = "/skills"
        routed_context = ""
        direct_response = "skills listing"

    async def resolve(question: str) -> Any:
        return _Turn()

    bot._resolve_skill_turn = resolve
    await _run(bot, method, "/skills")
    assert events == []


@pytest.mark.asyncio
async def test_stream_client_error_emits_after_invoke_fallback(make_bot: Any) -> None:
    """Q4: a client error mid-stream is absorbed into a fallback message and still emits AfterInvokeEvent."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    async def dying_stream(prompt: str, **kwargs: Any):
        yield "partial"
        raise RuntimeError("stream died")

    bot._llm.ask_stream = dying_stream
    final = await _run(bot, "ask_stream", "q")
    assert final.finish_reason == "error"
    terminals = _terminals(events)
    assert [type(e) for e in terminals] == [AfterInvokeEvent]
    assert terminals[0].response == "partial"
    assert terminals[0].turn_id == str(final.turn_id)


# ---------------------------------------------------------------------------
# TASK-6119 — failure-path bot tests
# ---------------------------------------------------------------------------


async def _drain() -> None:
    """Let retained terminal dispatches finish."""
    if _TERMINAL_DISPATCHES:
        await asyncio.gather(*list(_TERMINAL_DISPATCHES))


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "conversation", "ask_stream"])
async def test_invoke_failed_carries_question_and_turn_id(make_bot: Any, method: str) -> None:
    """Failure: full question and the bot's turn id on InvokeFailedEvent, no AfterInvokeEvent."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    async def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("late boom")

    if method == "ask_stream":
        bot._run_output_pipeline = boom  # client-loop errors are absorbed; a later step must fail
    else:
        async def failing_ask(prompt: str, **kwargs: Any) -> Any:
            raise RuntimeError("late boom")

        bot._llm.ask = failing_ask
    question = "why " * 300
    with pytest.raises(RuntimeError, match="late boom"):
        await _run(bot, method, question, turn_id="T-9")
    terminals = _terminals(events)
    assert [type(e) for e in terminals] == [InvokeFailedEvent]
    assert terminals[0].question == question
    assert terminals[0].turn_id == "T-9"


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "ask_stream"])
async def test_invoke_cancelled_carries_question(make_bot: Any, method: str) -> None:
    """Cancellation: one InvokeFailedEvent(CancelledError) with question and turn id."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)
    gate = asyncio.Event()

    if method == "ask":
        async def hang(prompt: str, **kwargs: Any) -> Any:
            await gate.wait()

        bot._llm.ask = hang
    else:
        async def hang_stream(prompt: str, **kwargs: Any):
            yield "first"
            await gate.wait()

        bot._llm.ask_stream = hang_stream

    task = asyncio.ensure_future(_run(bot, method, "cancel me", turn_id="T-c"))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await _drain()
    terminals = _terminals(events)
    assert [type(e) for e in terminals] == [InvokeFailedEvent]
    assert terminals[0].error_type == "CancelledError"
    assert terminals[0].question == "cancel me" and terminals[0].turn_id == "T-c"


@pytest.mark.asyncio
async def test_stream_aclose_emits_failed_once(make_bot: Any) -> None:
    """Closing the stream mid-turn emits one InvokeFailedEvent(GeneratorExit); a close after the end adds none."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    async def two_chunks(prompt: str, **kwargs: Any):
        yield "one "
        yield "two "
        yield _msg(input=prompt)

    bot._llm.ask_stream = two_chunks
    stream = bot.ask_stream("q", turn_id="T-g", **_CONV_KWARGS)
    assert await stream.__anext__() == "one "
    await stream.aclose()
    terminals = _terminals(events)
    assert [type(e) for e in terminals] == [InvokeFailedEvent]
    assert terminals[0].error_type == "GeneratorExit"
    assert terminals[0].error_message == "Closed by caller"
    assert terminals[0].question == "q" and terminals[0].turn_id == "T-g"

    events.clear()
    stream = bot.ask_stream("q2", **_CONV_KWARGS)
    last = None
    async for item in stream:
        last = item
        if isinstance(item, AIMessage):
            break
    assert isinstance(last, AIMessage)
    await stream.aclose()
    assert [type(e) for e in _terminals(events)] == [AfterInvokeEvent]


@pytest.mark.asyncio
@pytest.mark.parametrize("consume", ["exhaust", "aclose"])
async def test_stream_input_block_emits_no_invoke_event(make_bot: Any, consume: str) -> None:
    """A blocked INPUT guardrail emits neither Before, After nor Failed."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    class _Blocked:
        blocked = True
        content = ""
        flag_reports: dict = {}

    async def blocked(*args: Any, **kwargs: Any) -> Any:
        return _Blocked()

    bot._run_input_pipeline = blocked
    stream = bot.ask_stream("q", **_CONV_KWARGS)
    if consume == "exhaust":
        chunks = [c async for c in stream]
        assert chunks and "security concerns" in chunks[0]
    else:
        await stream.__anext__()
        await stream.aclose()
    assert events == []


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "ask_stream"])
async def test_invoke_failed_before_turn_id_is_none(make_bot: Any, method: str) -> None:
    """A failure before the turn id is assigned reports turn_id=None and the original error."""
    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("early boom")

    bot._bind_call_tenant = boom
    with pytest.raises(ValueError, match="early boom"):
        await _run(bot, method, "q")
    terminals = _terminals(events)
    assert [type(e) for e in terminals] == [InvokeFailedEvent]
    assert terminals[0].turn_id is None and terminals[0].question == "q"


@pytest.mark.asyncio
async def test_terminal_dispatch_survives_cancellation(make_bot: Any) -> None:
    """A cancelled caller still delivers its terminal event to every subscriber, once."""
    bot = make_bot()
    await bot.configure()
    gate = asyncio.Event()
    received: list = []

    async def blocker(event: Any) -> None:
        await gate.wait()

    async def recorder(event: Any) -> None:
        await gate.wait()
        received.append(event)

    for cls in (AfterInvokeEvent, InvokeFailedEvent):
        bot.events.subscribe(cls, blocker)
        bot.events.subscribe(cls, recorder)

    task = asyncio.ensure_future(_run(bot, "ask", "q"))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    gate.set()
    await _drain()
    assert [type(e) for e in received] == [AfterInvokeEvent]

    # A second cancellation inside a failure handler cannot truncate the Failed dispatch either.
    gate.clear()
    received.clear()

    async def failing_ask(prompt: str, **kwargs: Any) -> Any:
        raise RuntimeError("boom")

    bot._llm.ask = failing_ask
    task = asyncio.ensure_future(_run(bot, "ask", "q"))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    gate.set()
    await _drain()
    assert [type(e) for e in received] == [InvokeFailedEvent]


@pytest.mark.asyncio
async def test_exporters_drop_failed_question_end_to_end(make_bot: Any) -> None:
    """A real InvokeFailedEvent from the bot loses its question in the fan-out payload."""
    from parrot.observability.fanout import redact_usage_event

    bot = make_bot()
    await bot.configure()
    events = _record(bot)

    async def failing_ask(prompt: str, **kwargs: Any) -> Any:
        raise RuntimeError("boom")

    bot._llm.ask = failing_ask
    with pytest.raises(RuntimeError):
        await _run(bot, "ask", "secret question", turn_id="T-x")
    failed = _terminals(events)[0]
    payload = redact_usage_event(failed)
    assert payload is not None and "question" not in payload and payload["turn_id"] == "T-x"


_ROOT = next(p for p in Path(__file__).resolve().parents if (p / "wiki").is_dir())
_OBS_PAGE = _ROOT / "wiki/architecture/10-observability.md"


def test_observability_page_documents_invoke_content() -> None:
    """FEAT-971 AC11: §10.5 of the observability page names the shipped behaviour."""
    text = _OBS_PAGE.read_text()
    assert "## 10.5" in text
    for symbol in (
        "AfterInvokeEvent",
        "InvokeFailedEvent",
        "turn_id",
        "INVOKE_CONTENT_FIELDS",
        "WebhookSubscriber",
        "GeneratorExit",
        "TurnCompletedEvent",
        "BeforeInvokeEvent",
    ):
        assert symbol in text
