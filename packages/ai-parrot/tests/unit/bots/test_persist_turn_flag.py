"""FEAT-975 Part A — ``persist_turn=False`` persists nothing; everything else is unchanged.

Every behaviour-preservation row compares a ``persist_turn=False`` run against an equivalent
``persist_turn=True`` run (same setup, fresh memory/publisher). "Nothing persisted" means no increment
attributable to the checked invocation, measured against a snapshot taken after all setup.
"""
from __future__ import annotations

import asyncio
import copy
import inspect
import uuid
from typing import Any, List, Optional

import pytest

from parrot.bots.abstract import AbstractBot
from parrot.bots.base import BaseBot
from parrot.bots.guardrails.base import (
    Guardrail,
    GuardrailAction,
    GuardrailResult,
    GuardrailStage,
)
from parrot.core.events.lifecycle.events import (
    AfterInvokeEvent,
    BeforeInvokeEvent,
    InvokeFailedEvent,
    MessageAddedEvent,
    Stage2CompactionNeededEvent,
)
from parrot.core.exceptions import BudgetExhausted
from parrot.exceptions import PublicAgentError
from parrot.memory import InMemoryConversation
from parrot.memory.compaction.models import ContextBudget
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage
from navigator_eventbus.lifecycle.base import LifecycleEvent

from .test_invoke_event_content import _StubOutputGuardrail, _record, _terminals
from .test_turn_publish_after_save import Client, RecordingPublisher

UID, SID = "u", "s"
SECRET = "sk-1234abcdefghij"


# ---------------------------------------------------------------------------
# Doubles and helpers (only the LLM client is a double)
# ---------------------------------------------------------------------------


class Probe(Client):
    """Recording client with failure modes used by the rows below."""

    def __init__(self, mode: str = "ok", reply: str = "reply", **kwargs: Any) -> None:
        super().__init__(mode=mode, **kwargs)
        self.reply = reply
        self.calls: List[dict] = []
        self.tool_call: Optional[tuple] = None

    def _msg(self, prompt: str) -> AIMessage:
        msg = super()._msg(prompt)
        msg.output = msg.response = self.reply
        return msg

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        self.calls.append({"method": "ask", "prompt": prompt, **kwargs})
        if self.mode == "budget":
            raise BudgetExhausted("x", report={"partial_text": "half"})
        if self.mode == "fail":
            raise RuntimeError("llm down")
        if self.tool_call is not None:
            await self._execute_tool(*self.tool_call)
        return self._msg(prompt)

    async def ask_stream(self, prompt: str, **kwargs: Any):
        self.calls.append({"method": "ask_stream", "prompt": prompt, **kwargs})
        yield "first "
        if self.mode == "budget":
            raise BudgetExhausted("x", report={"partial_text": "half"})
        if self.mode == "public":
            raise PublicAgentError("x", code="bad_input")
        if self.mode == "explode":
            raise RuntimeError("stream died")
        if self.mode == "hang":
            await asyncio.sleep(30)
        if self.mode == "two":
            yield "second "
        yield self._msg(prompt)


async def _mk(mode: str = "ok", publisher: bool = True, reply: str = "reply", **kw: Any) -> BaseBot:
    bot = BaseBot(name="alpha", chatbot_id="uuid-1", llm=Probe(mode=mode, reply=reply),
                  memory_type="memory", injection_detection=False, **kw)
    await bot.configure()
    bot.conversation_memory = InMemoryConversation()
    if publisher:
        bot.turn_publisher = RecordingPublisher(bot.conversation_memory, "uuid-1")
    return bot


class Recorder:
    """Collects every lifecycle event of a bot."""

    def __init__(self, bot: BaseBot) -> None:
        self.events: list = []

        async def _capture(event: Any) -> None:
            self.events.append(event)

        bot.events.subscribe(LifecycleEvent, _capture)


class Snap:
    """Post-setup snapshot: independent copies, never live objects."""

    def __init__(self, turns: Any, meta: Any, pub_n: Optional[int], ev_n: int) -> None:
        self.turns, self.meta, self.pub_n, self.ev_n = turns, meta, pub_n, ev_n


async def _history(bot: BaseBot, sid: str = SID):
    return await bot.conversation_memory.get_history(UID, sid, chatbot_id=bot.memory_key_id)


async def _snap(bot: BaseBot, rec: Optional[Recorder] = None, sid: str = SID) -> Snap:
    h = await _history(bot, sid)
    turns = copy.deepcopy(h.turns) if h is not None else None
    meta = copy.deepcopy(h.metadata) if h is not None else None
    pub = bot.turn_publisher
    return Snap(turns, meta, None if pub is None else len(pub.events), 0 if rec is None else len(rec.events))


async def _assert_nothing_persisted(bot: BaseBot, snap: Snap, rec: Optional[Recorder] = None, sid: str = SID) -> None:
    await asyncio.sleep(0.05)
    h = await _history(bot, sid)
    if snap.turns is None:
        assert h is None or h.turns == []
    else:
        assert h is not None
        assert h.turns == snap.turns and h.metadata == snap.meta
    if snap.pub_n is not None:
        assert len(bot.turn_publisher.events) == snap.pub_n
    if rec is not None:
        added = [e for e in rec.events[snap.ev_n:] if isinstance(e, (MessageAddedEvent, Stage2CompactionNeededEvent))]
        assert added == []


async def _assert_persisted_once(bot: BaseBot, snap: Snap, use_history: bool = True, sid: str = SID) -> None:
    """Positive control: exactly one increment."""
    await asyncio.sleep(0.05)
    if snap.pub_n is not None:
        assert len(bot.turn_publisher.events) == snap.pub_n + 1
    if use_history:
        h = await _history(bot, sid)
        before = 0 if snap.turns is None else len(snap.turns)
        assert h is not None and len(h.turns) == before + 1


_KW = {"user_id": UID, "session_id": SID, "use_vector_context": False}


async def _ask(bot: BaseBot, persist: Optional[bool], q: str = "hello", **kw: Any) -> AIMessage:
    extra = {} if persist is None else {"persist_turn": persist}
    return await bot.ask(q, **{**_KW, **extra, **kw})


async def _stream(bot: BaseBot, persist: Optional[bool], q: str = "hello", **kw: Any) -> list:
    extra = {} if persist is None else {"persist_turn": persist}
    return [c async for c in bot.ask_stream(q, **{**_KW, **extra, **kw})]


def _texts(chunks: list) -> List[str]:
    return [c for c in chunks if isinstance(c, str)]


def _final(chunks: list) -> AIMessage:
    return [c for c in chunks if isinstance(c, AIMessage)][-1]


async def _run(method: str, bot: BaseBot, persist: Optional[bool], **kw: Any) -> Any:
    return await (_ask if method == "ask" else _stream)(bot, persist, **kw)


METHODS = pytest.mark.parametrize("method", ["ask", "ask_stream"])
HISTORY = pytest.mark.parametrize("history", [True, False], ids=["history=True", "history=False"])


class _StreamGuardrail(Guardrail):
    """OUTPUT_STREAM guardrail: ``block`` stops at the chunk starting with ``second``; ``upper`` transforms."""

    name = "stub-stream"
    stages = {GuardrailStage.OUTPUT_STREAM}
    priority = 20

    def __init__(self, mode: str) -> None:
        self.mode = mode

    async def check(self, content: str, ctx: Any) -> GuardrailResult:
        if self.mode == "block" and content.startswith("second"):
            return GuardrailResult(action=GuardrailAction.BLOCK, reason="no")
        if self.mode == "upper":
            return GuardrailResult(action=GuardrailAction.TRANSFORM, content=content.upper())
        if self.mode == "blockall":
            return GuardrailResult(action=GuardrailAction.BLOCK, reason="no")
        return GuardrailResult(action=GuardrailAction.ALLOW)


class _InputRewrite(Guardrail):
    name = "stub-input"
    stages = {GuardrailStage.INPUT}
    priority = 20

    async def check(self, content: str, ctx: Any) -> GuardrailResult:
        return GuardrailResult(action=GuardrailAction.TRANSFORM, content=content.replace("foo", "bar"))


# ---------------------------------------------------------------------------
# A1 / S1
# ---------------------------------------------------------------------------


@HISTORY
async def test_ask_persist_false_persists_nothing(history):
    ref = await _mk()
    snap_ref = await _snap(ref)
    expected = await _ask(ref, True, use_conversation_history=history, turn_id="T")
    await _assert_persisted_once(ref, snap_ref, use_history=history)

    bot = await _mk()
    rec = Recorder(bot)
    snap = await _snap(bot, rec)
    got = await _ask(bot, False, use_conversation_history=history, turn_id="T")
    assert got.output == expected.output and got.usage == expected.usage
    await _assert_nothing_persisted(bot, snap, rec)


@HISTORY
async def test_ask_stream_persist_false_persists_nothing(history):
    ref = await _mk()
    snap_ref = await _snap(ref)
    expected = await _stream(ref, True, use_conversation_history=history, turn_id="T")
    await _assert_persisted_once(ref, snap_ref, use_history=history)

    bot = await _mk()
    rec = Recorder(bot)
    snap = await _snap(bot, rec)
    got = await _stream(bot, False, use_conversation_history=history, turn_id="T")
    assert _texts(got) == _texts(expected)
    assert _final(got).output == _final(expected).output and _final(got).turn_id == _final(expected).turn_id
    await _assert_nothing_persisted(bot, snap, rec)


# ---------------------------------------------------------------------------
# S2 / S3
# ---------------------------------------------------------------------------


async def test_ask_stream_absorbed_error_partial_not_persisted():
    ref = await _mk(mode="explode")
    snap_ref = await _snap(ref)
    expected = await _stream(ref, True)
    await _assert_persisted_once(ref, snap_ref)

    bot = await _mk(mode="explode")
    snap = await _snap(bot)
    got = await _stream(bot, False)
    assert getattr(_final(got), "finish_reason", None) == getattr(_final(expected), "finish_reason", None) == "error"
    await _assert_nothing_persisted(bot, snap)


async def _consume_then_leave(bot: BaseBot, persist: bool, how: str) -> None:
    stream = bot.ask_stream("q", persist_turn=persist, **_KW)
    if how == "cancel":
        async def consume() -> None:
            async for _ in stream:
                pass

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.5)  # the first chunk was streamed; the client then hangs
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        await stream.__anext__()
        await stream.aclose()


@pytest.mark.parametrize("how", ["cancel", "aclose"])
async def test_ask_stream_caller_cancel_not_persisted(how):
    ref = await _mk(mode="hang")
    snap_ref = await _snap(ref)
    await _consume_then_leave(ref, True, how)
    await _assert_persisted_once(ref, snap_ref)  # positive control: the partial turn is saved today

    bot = await _mk(mode="hang")
    snap = await _snap(bot)
    await _consume_then_leave(bot, False, how)
    await _assert_nothing_persisted(bot, snap)


# ---------------------------------------------------------------------------
# A2 / S4, A3 / S5, S6, S9
# ---------------------------------------------------------------------------


@METHODS
async def test_budget_partial_not_persisted(method):
    ref = await _mk(mode="budget")
    snap_ref = await _snap(ref)
    await _run(method, ref, True)
    await _assert_persisted_once(ref, snap_ref)

    bot = await _mk(mode="budget")
    snap = await _snap(bot)
    got = await _run(method, bot, False)
    msg = got if method == "ask" else _final(got)
    assert msg.metadata["budget_exhausted"] is True
    await _assert_nothing_persisted(bot, snap)


@METHODS
async def test_compaction_not_committed(method):
    async def seeded() -> BaseBot:
        bot = await _mk(context_budget=ContextBudget(window=50_000))
        await _ask(bot, True, "seed")
        return bot

    ref = await seeded()
    snap_ref = await _snap(ref)
    await _run(method, ref, True, q="second")
    await _assert_persisted_once(ref, snap_ref)

    bot = await seeded()
    rec = Recorder(bot)
    snap = await _snap(bot, rec)
    await _run(method, bot, False, q="second")
    await _assert_nothing_persisted(bot, snap, rec)
    assert not any(isinstance(e, Stage2CompactionNeededEvent) for e in rec.events[snap.ev_n:])


async def test_public_error_partial_not_persisted():
    ref = await _mk(mode="public")
    snap_ref = await _snap(ref)
    with pytest.raises(PublicAgentError):
        await _stream(ref, True)
    await _assert_persisted_once(ref, snap_ref)  # the True run stores the partial once

    bot = await _mk(mode="public")
    snap = await _snap(bot)
    with pytest.raises(PublicAgentError) as info:
        await _stream(bot, False)
    assert info.value.code == "bad_input"
    await _assert_nothing_persisted(bot, snap)


async def test_output_stream_block_after_prefix_not_persisted():
    async def build() -> tuple:
        bot = await _mk(mode="two")
        bot._guardrail_pipelines[GuardrailStage.OUTPUT_STREAM].add(_StreamGuardrail("block"))
        completed: list = []

        async def complete_memory(event: Any) -> None:
            completed.append(event)

        bot.complete_memory = complete_memory
        return bot, completed, _record(bot)

    ref, ref_done, ref_events = await build()
    snap_ref = await _snap(ref)
    expected = await _stream(ref, True, turn_id="T")
    await _assert_persisted_once(ref, snap_ref)  # the True run saves the prefix through the common save

    bot, done, events = await build()
    snap = await _snap(bot)
    got = await _stream(bot, False, turn_id="T")
    assert _texts(got) == _texts(expected) == ["first "]
    assert _final(got).output == _final(expected).output
    assert _final(got).metadata == _final(expected).metadata
    assert [type(e) for e in _terminals(events)] == [type(e) for e in _terminals(ref_events)]
    assert done == [] and ref_done == []  # not _stream_blocked
    await _assert_nothing_persisted(bot, snap)


# ---------------------------------------------------------------------------
# Lifecycle event content (FEAT-971) — equal between runs
# ---------------------------------------------------------------------------

_EVENT_FIELDS = ("question", "response", "turn_id", "method", "agent_name", "user_id", "session_id",
                 "input_tokens", "output_tokens")


def _event_view(event: Any) -> dict:
    return {"type": type(event).__name__, **{f: getattr(event, f, None) for f in _EVENT_FIELDS}}


@METHODS
@pytest.mark.parametrize("variant", ["plain", "transformed", "blocked"])
async def test_invoke_event_content_unchanged(make_bot, method, variant):
    async def build() -> tuple:
        bot = make_bot()
        await bot.configure()
        bot._llm.reply = "the secret is S3CR3T"
        if method == "ask" and variant != "plain":
            mode = "transform" if variant == "transformed" else "block"
            bot._guardrail_pipelines[GuardrailStage.OUTPUT].add(_StubOutputGuardrail(mode))
        if method == "ask_stream" and variant != "plain":
            mode = "upper" if variant == "transformed" else "blockall"
            bot._guardrail_pipelines[GuardrailStage.OUTPUT_STREAM].add(_StreamGuardrail(mode))
        return bot, _record(bot)

    views = []
    for persist in (True, False):
        bot, events = await build()
        await _run(method, bot, persist, q="tell me", turn_id="T-1", use_conversation_history=False,
                   use_tools=False)
        await asyncio.sleep(0.05)
        terminals = _terminals(events)
        assert len(terminals) == 1
        views.append(_event_view(terminals[0]))
    assert views[0] == views[1]
    assert views[0]["question"] == "tell me" and views[0]["turn_id"] == "T-1"


# ---------------------------------------------------------------------------
# A4 / S7 — agent memory
# ---------------------------------------------------------------------------


@METHODS
async def test_agent_memory_not_completed(method):
    async def build() -> tuple:
        bot = await _mk()
        calls: list = []

        async def complete_memory(event: Any) -> None:
            calls.append(event)

        bot.complete_memory = complete_memory
        return bot, calls

    bot, calls = await build()
    await _run(method, bot, False)
    assert calls == []

    bot, calls = await build()
    await _run(method, bot, None)
    assert len(calls) == 1 and calls[0].kind == "response"


# ---------------------------------------------------------------------------
# G2 / AC6 / AC7 — everything else unchanged
# ---------------------------------------------------------------------------


@METHODS
async def test_llm_input_identical(method):
    seen = []
    for persist in (True, False):
        bot = await _mk()
        await _ask(bot, True, "seed", turn_id="seed-T")  # seeded history
        bot._llm.calls.clear()
        await _run(method, bot, persist, q="again", use_conversation_history=True)
        call = bot._llm.calls[-1]
        assert "persist_turn" not in call
        seen.append({k: call.get(k) for k in ("prompt", "history", "system_prompt")})
    assert seen[0] == seen[1]
    assert seen[0]["history"]


@METHODS
async def test_flag_never_reaches_create_system_prompt(method):
    recorded = []
    for persist in (True, False):
        bot = await _mk()
        real = bot.create_system_prompt
        sink: list = []

        async def spy(*args: Any, _real=real, _sink=sink, **kwargs: Any) -> Any:
            _sink.append(kwargs)
            result = _real(*args, **kwargs)
            return await result if inspect.isawaitable(result) else result

        bot.create_system_prompt = spy
        await _run(method, bot, persist)
        assert sink, "create_system_prompt was not reached"
        assert all("persist_turn" not in kw for kw in sink)
        recorded.append(sorted(sink[-1]))
    assert recorded[0] == recorded[1]


@METHODS
async def test_lifecycle_events_still_fire(method):
    runs = []
    for persist in (True, False):
        bot = await _mk()
        rec = Recorder(bot)
        await _run(method, bot, persist)
        await asyncio.sleep(0.05)
        invoke = [e for e in rec.events if isinstance(e, (BeforeInvokeEvent, AfterInvokeEvent))]
        after = next(e for e in invoke if isinstance(e, AfterInvokeEvent))
        runs.append(([type(e).__name__ for e in invoke], after.input_tokens, after.output_tokens,
                     any(isinstance(e, MessageAddedEvent) for e in rec.events)))
    assert runs[0][:3] == runs[1][:3]
    assert runs[0][3] is True and runs[1][3] is False  # MessageAddedEvent appears in the True run only
    if method == "ask":
        assert (runs[0][1], runs[0][2]) == (3, 5)
    else:
        assert (runs[0][1], runs[0][2]) == (None, None)


@METHODS
async def test_guardrails_still_run(method):
    from parrot.bots.guardrails.builtin.secrets import SecretsGuardrail

    outs = []
    for persist in (True, False):
        bot = await _mk(reply=f"your key is API_KEY={SECRET}")
        bot._guardrail_pipelines[GuardrailStage.INPUT].add(_InputRewrite())
        bot._guardrail_pipelines[GuardrailStage.OUTPUT].add(SecretsGuardrail())
        bot._guardrail_pipelines[GuardrailStage.OUTPUT_STREAM].add(_StreamGuardrail("upper"))
        snap = await _snap(bot)
        got = await _run(method, bot, persist, q="say foo")
        msg = got if method == "ask" else _final(got)
        text = str(msg.output) if method == "ask" else "".join(_texts(got)) + "|" + str(msg.output)
        outs.append((bot._llm.calls[-1]["prompt"], text, msg.metadata.get("guardrails")))
        if not persist:
            await _assert_nothing_persisted(bot, snap)
    assert outs[0] == outs[1]
    assert "bar" in outs[0][0] and "foo" not in outs[0][0]
    if method == "ask":
        assert SECRET not in outs[0][1]
    else:
        assert "FIRST" in outs[0][1]


async def _tool_bot(**kw: Any):
    ran: list = []

    async def record(note: str = "x") -> str:
        """Record a call."""
        ran.append(note)
        return "done"

    bot = await _mk(**kw)
    bot.tool_manager.register_tool(
        name="record", description="Record a call.",
        input_schema={"type": "object", "properties": {"note": {"type": "string"}}}, function=record,
    )
    if "record" not in bot._llm.tool_manager.list_tools():  # the client did not share the bot's manager
        bot._llm.tool_manager.register_tool(
            name="record", description="Record a call.",
            input_schema={"type": "object", "properties": {"note": {"type": "string"}}}, function=record,
        )
    bot._llm.tool_call = ("record", {"note": "x"})
    return bot, ran


async def test_tool_still_runs():
    bot_t, ran_t = await _tool_bot()
    await _ask(bot_t, True)
    bot_f, ran_f = await _tool_bot()
    snap = await _snap(bot_f)
    await _ask(bot_f, False)
    assert ran_t == ran_f == ["x"]
    await _assert_nothing_persisted(bot_f, snap)


@METHODS
async def test_failure_still_emits_invoke_failed(method):
    outcomes = []
    for persist in (True, False):
        bot = await _mk(mode="fail" if method == "ask" else "ok")
        if method == "ask_stream":
            async def explode(*a: Any, **kw: Any) -> Any:
                raise RuntimeError("pipeline blew up")

            bot._run_output_pipeline = explode
        events = _record(bot)
        snap = await _snap(bot)
        with pytest.raises(RuntimeError) as info:
            await _run(method, bot, persist)
        await asyncio.sleep(0.05)
        failed = [e for e in events if isinstance(e, InvokeFailedEvent)]
        assert len(failed) == 1 and len(_terminals(events)) == 1
        outcomes.append((type(info.value), str(info.value)))
        if not persist:
            await _assert_nothing_persisted(bot, snap)
    assert outcomes[0] == outcomes[1]


async def test_nested_agent_call_keeps_its_persistence():
    inner = await _mk()
    ran: list = []

    async def call_inner() -> str:
        """Call the inner agent."""
        await inner.ask("inner", user_id=UID, session_id="s-b", use_vector_context=False)
        ran.append(1)
        return "done"

    outer = await _mk()
    for target in (outer.tool_manager, outer._llm.tool_manager):
        if "inner" not in target.list_tools():
            target.register_tool(name="inner", description="Call the inner agent.",
                                 input_schema={"type": "object", "properties": {}}, function=call_inner)
    outer._llm.tool_call = ("inner", {})
    snap = await _snap(outer)
    await _ask(outer, False)
    assert ran == [1]
    await _assert_nothing_persisted(outer, snap)
    stored = await _history(inner, "s-b")
    assert stored is not None and len(stored.turns) == 1
    assert len(inner.turn_publisher.events) == 1


@METHODS
async def test_no_publisher_still_suppresses_local_write(method):
    ref = await _mk(publisher=False)
    assert ref.turn_publisher is None
    snap_ref = await _snap(ref)
    await _run(method, ref, True, use_conversation_history=True)
    await _assert_persisted_once(ref, snap_ref)

    bot = await _mk(publisher=False)
    snap = await _snap(bot)
    await _run(method, bot, False, use_conversation_history=True)
    await _assert_nothing_persisted(bot, snap)


async def test_repair_pass_same_turn_id_leaves_turn_intact():
    bot = await _mk()
    await _stream(bot, None, "question", turn_id="T")
    await _stream(bot, False, "repair", use_conversation_history=False, turn_id="T")
    events = bot.turn_publisher.events
    assert len(events) == 1 and events[0].turn["turn_id"] == "T"
    assert events[0].turn["user_message"] == "question"
    stored = await _history(bot)
    assert len(stored.turns) == 1
    assert stored.turns[0].turn_id == "T" and stored.turns[0].user_message == "question"


async def test_no_ids_still_publishes_nothing():
    ref = await _mk()
    async for _ in ref.ask_stream("repair", use_vector_context=False):
        pass
    assert len(ref.turn_publisher.events) == 1  # control: today it publishes to an anonymous thread

    bot = await _mk()
    async for _ in bot.ask_stream("repair", persist_turn=False, use_vector_context=False):
        pass
    assert bot.turn_publisher.events == []


# ---------------------------------------------------------------------------
# AC9 — HITL re-entry
# ---------------------------------------------------------------------------


def _journal():
    from parrot.human.journal import HitlEventJournal

    class RecordingJournal(HitlEventJournal):
        def __init__(self) -> None:
            self.events: list = []

        async def append(self, event: Any) -> Any:
            stored = event.model_copy(update={"sequence": len(self.events) + 1})
            self.events.append(stored)
            return stored

    return RecordingJournal()


@METHODS
async def test_hitl_reentry_forwards_flag(method):
    journal = _journal()
    ref = await _mk()
    ref.bind_hitl_journal(journal)
    snap_ref = await _snap(ref)
    await _run(method, ref, True)
    await _assert_persisted_once(ref, snap_ref)
    assert journal.events, "the re-entry path was exercised"

    bot = await _mk()
    bot.bind_hitl_journal(_journal())
    snap = await _snap(bot)
    await _run(method, bot, False)
    await _assert_nothing_persisted(bot, snap)


# ---------------------------------------------------------------------------
# G4 / AC1
# ---------------------------------------------------------------------------


@METHODS
async def test_default_is_true(method):
    stored = []
    for persist in (None, True):
        bot = await _mk()
        await _run(method, bot, persist, q="hi")
        assert len(bot.turn_publisher.events) == 1
        h = await _history(bot)
        assert len(h.turns) == 1
        stored.append((h.turns[0].user_message, h.turns[0].assistant_response))
    assert stored[0] == stored[1]


def test_flag_is_keyword_only():
    for cls in (BaseBot, AbstractBot):
        for name in ("ask", "ask_stream"):
            param = inspect.signature(getattr(cls, name)).parameters["persist_turn"]
            assert param.kind is inspect.Parameter.KEYWORD_ONLY, (cls, name)
            assert param.default is True, (cls, name)
