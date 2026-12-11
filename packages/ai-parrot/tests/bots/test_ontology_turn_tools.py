"""FEAT-1007 M5: ontology turn scope on a BaseBot double."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from parrot.auth.permission import PermissionContext, UserSession
from parrot.bots.base import BaseBot
from parrot.bots.mixins.ontology_tools import OntologyTurnState, OntologyTurnToolsMixin
from parrot.clients.base import AbstractClient
from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage
from parrot.tools.ambient_context import (
    AMBIENT_PERMISSION_CONTEXT,
    ambient_permission_context,
    bind_ambient_permission_context,
    scoped_permission_context,
)

_CALL_OPTIONS = {
    "use_vector_context": False,
    "use_conversation_history": False,
}


class _Bot(OntologyTurnToolsMixin, BaseBot):
    """BaseBot with the turn mixin; tests install a bundle inside the turn."""


class _CleanupManager:
    """Small ToolManager double recording when resource release completes."""

    def __init__(self, release_gate: asyncio.Event | None = None) -> None:
        self.calls = 0
        self.called = asyncio.Event()
        self.finished = asyncio.Event()
        self.release_gate = release_gate

    async def cleanup_toolkits(self) -> None:
        """Record one cleanup and optionally wait for the test to permit completion."""
        self.calls += 1
        self.called.set()
        if self.release_gate is not None:
            await self.release_gate.wait()
        self.finished.set()


class _RecordingClient(AbstractClient):
    """Offline client recording tools, ambient identity, and the shared-client marker."""

    client_type = "stub"
    supported_models = ["stub"]
    supports_enforced_request_tools = True

    def __init__(self) -> None:
        super().__init__(model="stub")
        self.calls: list[dict[str, Any]] = []
        self.on_ask: Callable[[str], Awaitable[None]] | None = None
        self.on_stream: Callable[[str], Awaitable[None]] | None = None

    async def get_client(self) -> "_RecordingClient":
        """Return this in-memory client."""
        return self

    async def _ensure_client(self) -> "_RecordingClient":
        """Return this already-initialized client."""
        return self

    def _record(self, prompt: str, kwargs: dict[str, Any]) -> None:
        """Snapshot one call before any test callback blocks or raises."""
        self.calls.append(
            {
                "prompt": prompt,
                "ambient": ambient_permission_context(),
                "marker": getattr(self, "_permission_context", None),
                **kwargs,
            }
        )

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        """Record an ordinary request and return a minimal response."""
        del model
        self._record(prompt, kwargs)
        if self.on_ask is not None:
            await self.on_ask(prompt)
        return AIMessage(
            input=prompt,
            output="ok",
            model="stub",
            provider="stub",
            usage=CompletionUsage(),
            turn_id=str(uuid.uuid4()),
        )

    async def ask_stream(self, prompt: str, **kwargs: Any):
        """Record a streaming request and yield one deterministic chunk."""
        self._record(prompt, kwargs)
        if self.on_stream is not None:
            await self.on_stream(prompt)
        yield "chunk"

    async def resume(self, session_id: str, user_input: str, state: dict[str, Any]) -> Any:
        """Declare the unsupported resume operation required by AbstractClient."""
        raise NotImplementedError

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        """Declare the unsupported invoke operation required by AbstractClient."""
        raise NotImplementedError


class _HookBot(_Bot):
    """Bot whose invoke hook exercises a genuine nested public turn."""

    outer_bundle: OntologyToolBundle
    nested_bundle: OntologyToolBundle
    outer_state: OntologyTurnState | None = None
    nested_state: OntologyTurnState | None = None

    async def _invoke_in_turn(self, *args: Any, **kwargs: Any) -> Any:
        """Install the outer bundle, run a nested ask, then delegate within the same state."""
        self.outer_state = self._current_turn_state()
        await self._set_turn_bundle(self.outer_bundle)
        await self.ask("nested", **_CALL_OPTIONS)
        assert self._current_turn_state() is self.outer_state
        return await super()._invoke_in_turn(*args, **kwargs)


class _BundleHookBot(_Bot):
    """Bot installing a prompt-specific bundle before BaseBot.invoke reaches the client."""

    bundles: dict[str, OntologyToolBundle]

    async def _invoke_in_turn(self, question: str, **kwargs: Any) -> Any:
        """Install this invocation's bundle, then continue through the default hook."""
        await self._set_turn_bundle(self.bundles[question])
        return await super()._invoke_in_turn(question, **kwargs)


def _bot(client: _RecordingClient | None = None, bot_type: type[_Bot] = _Bot) -> tuple[_Bot, _RecordingClient]:
    """Build a real BaseBot path with an offline client and in-memory conversation storage."""
    recording_client = client or _RecordingClient()
    bot = bot_type(
        name="ontology-turn-probe",
        llm=recording_client,
        memory_type="memory",
        injection_detection=False,
        model="stub",
    )
    bot.llm = recording_client
    bot.configure_conversation_memory()
    return bot, recording_client


def _bundle(*tools: Any, release_gate: asyncio.Event | None = None) -> tuple[OntologyToolBundle, _CleanupManager]:
    """Create a concrete ontology bundle with one observable owning manager."""
    manager = _CleanupManager(release_gate)
    return OntologyToolBundle(tools=list(tools), local_managers=[manager]), manager


@pytest.mark.asyncio
async def test_turn_scope_releases_on_success_error_cancel() -> None:
    """Release bundles after successful, failed, timed-out, and cancelled ask turns."""
    bot, client = _bot()
    managers: dict[str, _CleanupManager] = {}
    cancellation_started = asyncio.Event()

    async def install_and_control(prompt: str) -> None:
        release_gate = asyncio.Event() if prompt == "cancel" else None
        bundle, manager = _bundle(release_gate=release_gate)
        managers[prompt] = manager
        await bot._set_turn_bundle(bundle)
        if prompt == "error":
            raise RuntimeError("turn failed")
        if prompt in {"timeout", "cancel"}:
            cancellation_started.set()
            await asyncio.Event().wait()

    client.on_ask = install_and_control

    await bot.ask("success", **_CALL_OPTIONS)
    assert managers["success"].finished.is_set()

    with pytest.raises(RuntimeError, match="turn failed"):
        await bot.ask("error", **_CALL_OPTIONS)
    assert managers["error"].finished.is_set()

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(bot.ask("timeout", **_CALL_OPTIONS), timeout=0.1)
    assert managers["timeout"].finished.is_set()

    cancellation_started.clear()
    task = asyncio.create_task(bot.ask("cancel", **_CALL_OPTIONS))
    await cancellation_started.wait()
    task.cancel()
    await managers["cancel"].called.wait()
    await asyncio.sleep(0)
    assert not task.done()
    assert managers["cancel"].release_gate is not None
    managers["cancel"].release_gate.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert managers["cancel"].finished.is_set()
    assert bot._current_turn_state() is None


@pytest.mark.asyncio
async def test_turn_scope_releases_when_closed_from_another_task() -> None:
    """Release the bundle when a stream holding the scope is closed from a different task."""
    bot, _ = _bot()
    bundle, manager = _bundle()

    async def stream():
        async with bot._ontology_turn_scope():
            await bot._set_turn_bundle(bundle)
            yield "first"
            yield "second"

    generator = stream()
    await generator.__anext__()
    await asyncio.create_task(generator.aclose())

    assert manager.finished.is_set()


@pytest.mark.asyncio
async def test_turn_tools_refused_by_client_without_request_scoped_tools() -> None:
    """A client that would register tools in the shared manager never receives ontology tools."""
    bot, client = _bot(bot_type=_BundleHookBot)
    client.supports_enforced_request_tools = False
    bundle, manager = _bundle(object())
    bot.bundles = {"question": bundle}

    with pytest.raises(Exception, match="enforced request tools"):
        await bot.invoke("question", **_CALL_OPTIONS)

    assert client.calls == []
    assert manager.finished.is_set()


@pytest.mark.asyncio
async def test_failover_withheld_from_client_without_request_scoped_tools() -> None:
    """A turn holding tools never fails over to a client that would register them globally."""
    bot, _ = _bot()
    unsafe, safe = _RecordingClient(), _RecordingClient()
    unsafe.supports_enforced_request_tools = False
    bundle, _manager = _bundle(object())

    bot._secondary_client = unsafe
    assert bot._fallback_client() is unsafe
    async with bot._ontology_turn_scope():
        await bot._set_turn_bundle(bundle)
        assert bot._fallback_client() is None
        bot._secondary_client = safe
        assert bot._fallback_client() is safe


@pytest.mark.asyncio
@scoped_permission_context
async def test_conversation_runs_as_the_passed_permission_context() -> None:
    """conversation() binds its permission_context over whatever identity is ambient."""
    bot, client = _bot()
    ambient, caller = (
        PermissionContext(session=UserSession(user_id=user_id, tenant_id="tenant", roles=frozenset()), channel="test")
        for user_id in ("ambient-user", "caller")
    )
    bind_ambient_permission_context(ambient)

    await bot.conversation("question", permission_context=caller, **_CALL_OPTIONS)

    assert client.calls[0]["ambient"] is caller
    assert ambient_permission_context() is ambient


@pytest.mark.asyncio
async def test_turn_scopes_isolated_between_concurrent_asks() -> None:
    """Keep bundles and states isolated between concurrent turns on one bot."""
    bot, client = _bot()
    bundles = {name: _bundle(object()) for name in ("one", "two")}
    states: dict[str, OntologyTurnState] = {}
    both_ready = asyncio.Event()
    release = asyncio.Event()

    async def install_bundle(prompt: str) -> None:
        bundle, _ = bundles[prompt]
        await bot._set_turn_bundle(bundle)
        state = bot._current_turn_state()
        assert state is not None
        states[prompt] = state
        if len(states) == 2:
            both_ready.set()
        await both_ready.wait()
        assert bot._current_turn_state() is state
        assert state.bundle is bundle
        await release.wait()

    client.on_ask = install_bundle
    turns = [asyncio.create_task(bot.ask(name, **_CALL_OPTIONS)) for name in bundles]
    await both_ready.wait()
    assert states["one"] is not states["two"]
    assert bot._current_turn_state() is None
    release.set()
    await asyncio.gather(*turns)
    assert all(manager.calls == 1 for _, manager in bundles.values())


@pytest.mark.asyncio
async def test_execute_llm_call_passes_only_bundle_tools() -> None:
    """Overlay only bundle tools in a turn, disable empty bundles, and preserve outside calls."""
    bot, client = _bot()
    turn_tool = object()

    async with bot._ontology_turn_scope():
        bundle, _ = _bundle(turn_tool)
        await bot._set_turn_bundle(bundle)
        await bot.execute_llm_call(client, "ask", prompt="with-tools", use_tools=True, tools=[object()])
    assert client.calls[-1]["tools"] == [turn_tool]
    assert client.calls[-1]["use_tools"] is True
    assert client.calls[-1]["marker"] is AMBIENT_PERMISSION_CONTEXT

    async with bot._ontology_turn_scope():
        await bot.execute_llm_call(client, "ask", prompt="without-tools", use_tools=True)
    assert client.calls[-1]["tools"] == []
    assert client.calls[-1]["use_tools"] is False

    outside_tool = object()
    client._permission_context = "unchanged"
    await bot.execute_llm_call(client, "ask", prompt="outside", tools=[outside_tool], use_tools=True)
    assert client.calls[-1]["tools"] == [outside_tool]
    assert client.calls[-1]["use_tools"] is True
    assert client.calls[-1]["marker"] == "unchanged"
    assert turn_tool not in bot.tool_manager.get_all_tools()


@pytest.mark.asyncio
async def test_stream_request_uses_request_tools_overlay() -> None:
    """Return request-local stream tools under the same effective-tool rule."""
    bot, client = _bot()
    tool = object()
    structured_output = object()
    options = {
        "llm": client,
        "rendered_history": [],
        "output_mode": object(),
        "use_tools": True,
        "structured_output": structured_output,
    }

    async with bot._ontology_turn_scope() as state:
        bundle, _ = _bundle(tool)
        await bot._set_turn_bundle(bundle)
        prepared = await bot._prepare_stream_request("question", **options)
        assert prepared.request_tools == [tool]
        assert prepared.use_tools is True
        assert prepared.structured_output is structured_output

        state.use_tools = False
        disabled = await bot._prepare_stream_request("question", **options)
        assert disabled.request_tools == []
        assert disabled.use_tools is False

    outside = await bot._prepare_stream_request("question", **options)
    assert outside.request_tools is None
    assert outside.use_tools is True


@pytest.mark.asyncio
async def test_ask_stream_scope_open_until_exhausted() -> None:
    """Keep a streamed turn's bundle alive until the consumer explicitly closes it."""
    bot, client = _bot()
    bundle, manager = _bundle(object())

    async def install_bundle(prompt: str) -> None:
        assert prompt == "stream"
        await bot._set_turn_bundle(bundle)

    client.on_stream = install_bundle
    stream = bot.ask_stream("stream", **_CALL_OPTIONS)
    assert await anext(stream) == "chunk"
    assert manager.calls == 0
    assert bot._current_turn_state() is not None
    await stream.aclose()
    assert manager.calls == 1
    assert bot._current_turn_state() is None


@pytest.mark.asyncio
async def test_invoke_runs_inside_turn_scope() -> None:
    """Keep invoke inside a scope and release its bundle on success and client failure."""
    bot, client = _bot()
    managers: dict[str, _CleanupManager] = {}

    async def install_bundle(prompt: str) -> None:
        assert bot._current_turn_state() is not None
        bundle, manager = _bundle()
        managers[prompt] = manager
        await bot._set_turn_bundle(bundle)
        if prompt == "failure":
            raise RuntimeError("invoke failed")

    client.on_ask = install_bundle
    await bot.invoke("success", use_conversation_history=False)
    assert managers["success"].finished.is_set()

    with pytest.raises(RuntimeError, match="invoke failed"):
        await bot.invoke("failure", use_conversation_history=False)
    assert managers["failure"].finished.is_set()
    assert bot._current_turn_state() is None


@pytest.mark.asyncio
async def test_invoke_hook_uses_one_scope() -> None:
    """Preserve one invoke state through BaseBot while isolating a nested public ask."""
    raw_bot, client = _bot(bot_type=_HookBot)
    bot = raw_bot
    assert isinstance(bot, _HookBot)
    outer_tool = object()
    bot.outer_bundle, outer_manager = _bundle(outer_tool)
    bot.nested_bundle, nested_manager = _bundle(object())

    async def inspect_states(prompt: str) -> None:
        state = bot._current_turn_state()
        assert state is not None
        if prompt == "nested":
            bot.nested_state = state
            assert state is not bot.outer_state
            await bot._set_turn_bundle(bot.nested_bundle)
        else:
            assert prompt == "outer"
            assert state is bot.outer_state
            assert state.bundle is bot.outer_bundle

    client.on_ask = inspect_states
    await bot.invoke("outer", use_conversation_history=False)

    assert bot.outer_state is not None
    assert bot.nested_state is not None
    assert bot.outer_state is not bot.nested_state
    assert next(call for call in client.calls if call["prompt"] == "outer")["tools"] == [outer_tool]
    assert outer_manager.calls == 1
    assert nested_manager.calls == 1


@pytest.mark.asyncio
async def test_invoke_disabled_tools_and_ambient_client_marker() -> None:
    """Preserve disabled tools and concurrent ambient identities through shared-client invoke calls."""
    raw_bot, client = _bot(bot_type=_BundleHookBot)
    bot = raw_bot
    assert isinstance(bot, _BundleHookBot)
    bot.bundles = {name: _bundle(object())[0] for name in ("one", "two")}
    both_entered = asyncio.Event()
    release = asyncio.Event()
    entered = 0

    async def overlap_calls(prompt: str) -> None:
        nonlocal entered
        del prompt
        entered += 1
        if entered == 2:
            both_entered.set()
        await both_entered.wait()
        await release.wait()

    client.on_ask = overlap_calls

    async def invoke_as(prompt: str, identity: object) -> None:
        bind_ambient_permission_context(identity)
        await bot.invoke(prompt, use_conversation_history=False, use_tools=False)

    identities = {"one": object(), "two": object()}
    turns = [asyncio.create_task(invoke_as(prompt, identity)) for prompt, identity in identities.items()]
    await both_entered.wait()
    release.set()
    await asyncio.gather(*turns)

    calls = {call["prompt"]: call for call in client.calls}
    for prompt, identity in identities.items():
        assert calls[prompt]["tools"] == []
        assert calls[prompt]["use_tools"] is False
        assert calls[prompt]["marker"] is AMBIENT_PERMISSION_CONTEXT
        assert calls[prompt]["ambient"] is identity


async def test_cancelling_a_bundle_swap_keeps_the_new_bundle_for_the_scope() -> None:
    """Cancellation while the previous bundle is cleaned must not orphan the new one."""
    entered = asyncio.Event()

    class _Bundle:
        def __init__(self, block: bool = False) -> None:
            self.block = block

        async def cleanup(self) -> None:
            if self.block:
                entered.set()
                await asyncio.Event().wait()

    state = SimpleNamespace(bundle=_Bundle(block=True))
    agent = SimpleNamespace(_current_turn_state=lambda: state)
    replacement = _Bundle()

    swap = asyncio.create_task(OntologyTurnToolsMixin._set_turn_bundle(agent, replacement))
    await entered.wait()
    swap.cancel()
    with pytest.raises(asyncio.CancelledError):
        await swap

    assert state.bundle is replacement
