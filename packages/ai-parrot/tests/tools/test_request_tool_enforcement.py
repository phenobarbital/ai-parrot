"""Request-only tools use the standard ToolManager enforcement path (FEAT-931)."""

from __future__ import annotations

import asyncio
import contextvars
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from parrot.auth.confirmation import ConfirmationGuard, InMemoryConfirmationWindowStore
from parrot.auth.resolver import AbstractPermissionResolver
from parrot.bots.guardrails.base import (
    Guardrail,
    GuardrailAction,
    GuardrailContext,
    GuardrailResult,
    GuardrailStage,
)
from parrot.bots.guardrails.pipeline import GuardrailPipeline
from parrot.clients.base import AbstractClient
from parrot.tools.abstract import AbstractTool, ToolOutputGuards, ToolResult, current_tool_output_guards
from parrot.tools.manager import ToolDefinition, ToolManager

class _RecordingTool(AbstractTool):
    """Small AbstractTool that records body executions."""

    name = "request_enforcement_tool"
    description = "Records request-local ToolManager dispatches."

    def __init__(self, result: str = "executed", *, requires_confirmation: bool = False) -> None:
        super().__init__(routing_meta={"requires_confirmation": requires_confirmation})
        self.calls = 0
        self.result = result
        self.seen_guards: list[ToolOutputGuards | None] = []

    async def _execute(self, **kwargs: Any) -> ToolResult:
        self.calls += 1
        self.seen_guards.append(current_tool_output_guards())
        return ToolResult(success=True, status="success", result=self.result)


class _BlockToolCallGuardrail(Guardrail):
    """Block every TOOL_CALL before dispatch."""

    name = "request_tool_blocker"
    stages: ClassVar[set] = {GuardrailStage.TOOL_CALL}
    priority = 10
    on_error = "fail_closed"

    async def check(self, content: str, ctx: GuardrailContext) -> GuardrailResult:
        return GuardrailResult(
            action=GuardrailAction.BLOCK,
            reason="blocked",
            report={"message": "Request tool denied."},
        )


class _DenyResolver(AbstractPermissionResolver):
    """Deny every permission check."""

    async def can_execute(self, context: Any, tool_name: str, required_permissions: set[str]) -> bool:
        return False


class _RecordingObserver:
    """Observer stub that captures dispatches which never execute."""

    def __init__(self) -> None:
        self.not_executed_calls: list[tuple[str, Any]] = []

    async def not_executed(self, tool_name: str, *, value: Any = None, exception: BaseException = None) -> None:
        self.not_executed_calls.append((tool_name, value if exception is None else exception))


def _pipeline_with(*guardrails: Guardrail) -> GuardrailPipeline:
    """Build a TOOL_CALL pipeline containing ``guardrails``."""
    pipeline = GuardrailPipeline()
    for guardrail in guardrails:
        pipeline.add(guardrail)
    return pipeline


def _placement(
    placement: str, *, requires_confirmation: bool = False
) -> tuple[ToolManager, _RecordingTool, dict[str, Any]]:
    """Return a manager, tool, and execution kwargs for one storage placement."""
    manager = ToolManager()
    tool = _RecordingTool(requires_confirmation=requires_confirmation)
    if placement == "persistent":
        manager.add_tool(tool)
        return manager, tool, {}
    if placement == "request_only":
        return manager, tool, {"request_tools": {tool.name: tool}}
    raise ValueError(f"Unsupported placement: {placement}")


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", ["persistent", "request_only"])
async def test_tool_call_guardrail_denial_prevents_execution(placement: str) -> None:
    """A blocking TOOL_CALL pipeline returns forbidden and skips the body."""
    manager, tool, kwargs = _placement(placement)
    manager._tool_call_pipeline = _pipeline_with(_BlockToolCallGuardrail())

    result = await manager.execute_tool(tool.name, {}, **kwargs)

    assert isinstance(result, ToolResult)
    assert result.status == "forbidden"
    assert result.error == "Request tool denied."
    assert tool.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", ["persistent", "request_only"])
async def test_confirmation_denial_prevents_execution(placement: str) -> None:
    """A denied confirmation guard prevents execution for both placements."""
    manager, tool, kwargs = _placement(placement, requires_confirmation=True)
    manager.set_confirmation_guard(ConfirmationGuard(store=InMemoryConfirmationWindowStore()))

    result = await manager.execute_tool(tool.name, {}, **kwargs)

    assert isinstance(result, ToolResult)
    assert result.status == "cancelled"
    assert tool.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("placement", ["persistent", "request_only"])
async def test_approved_call_executes_once_with_same_envelope(placement: str) -> None:
    """The normal path executes once and preserves the full result envelope."""
    manager, tool, kwargs = _placement(placement)

    result = await manager.execute_tool(tool.name, {}, return_tool_result=True, **kwargs)

    assert isinstance(result, ToolResult)
    assert result.success is True
    assert result.status == "success"
    assert result.result == "executed"
    assert tool.calls == 1


@pytest.mark.asyncio
async def test_request_tools_do_not_mutate_registry() -> None:
    """Request dispatch applies the manager's guards without registering or stamping the tool (FEAT-932)."""
    manager = ToolManager()
    manager.enable_redaction = True
    pipeline = object()
    manager._tool_output_pipeline = pipeline
    tool = _RecordingTool()
    registry_before = dict(manager._tools)

    result = await manager.execute_tool(tool.name, {}, request_tools={tool.name: tool})

    assert result == "executed"
    assert dict(manager._tools) == registry_before
    assert tool.seen_guards == [ToolOutputGuards(True, pipeline)]
    assert tool.enable_redaction is False
    assert tool._tool_output_pipeline is None


@pytest.mark.asyncio
async def test_request_tool_wins_name_collision_and_empty_overlay_falls_through() -> None:
    """Overlay wins over a registration; empty overlays use the registration."""
    manager = ToolManager()
    persistent_tool = _RecordingTool(result="persistent")
    request_tool = _RecordingTool(result="request")
    manager.add_tool(persistent_tool)

    assert (
        await manager.execute_tool(request_tool.name, {}, request_tools={request_tool.name: request_tool}) == "request"
    )
    assert await manager.execute_tool(persistent_tool.name, {}, request_tools={}) == "persistent"
    assert await manager.execute_tool(persistent_tool.name, {}, request_tools=None) == "persistent"
    assert request_tool.calls == 1
    assert persistent_tool.calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("return_tool_result", [False, True])
async def test_mismatched_request_tool_key_is_rejected(return_tool_result: bool) -> None:
    """A key that is not its tool's name is an error ToolResult, never an exception; the tool never runs."""
    manager = ToolManager()
    tool = _RecordingTool()

    result = await manager.execute_tool(
        tool.name, {}, request_tools={"wrong_name": tool}, return_tool_result=return_tool_result
    )

    assert isinstance(result, ToolResult)
    assert result.success is False
    assert result.status == "error"
    assert "does not match tool name" in result.error
    assert tool.calls == 0


@pytest.mark.asyncio
async def test_request_tool_resolution_does_not_stamp_the_instance() -> None:
    """Resolving or executing a request tool leaves it untouched; the call applies the manager's guards (FEAT-932)."""
    manager = ToolManager()
    manager.enable_redaction = True
    pipeline = object()
    manager._tool_output_pipeline = pipeline
    tool = _RecordingTool()
    overlay = {tool.name: tool}

    assert manager._resolve_execution_tool(tool.name, overlay) is tool
    assert tool.enable_redaction is False
    assert tool._tool_output_pipeline is None

    assert await manager.execute_tool(tool.name, {}, request_tools=overlay) == "executed"
    assert tool.seen_guards == [ToolOutputGuards(True, pipeline)]
    assert tool.enable_redaction is False
    assert tool._tool_output_pipeline is None


@pytest.mark.asyncio
async def test_request_tool_resolver_denial_prevents_execution() -> None:
    """Request-only resolver denial prevents the tool body from executing."""
    manager = ToolManager(resolver=_DenyResolver())
    tool = _RecordingTool()

    result = await manager.execute_tool(
        tool.name,
        {},
        permission_context=SimpleNamespace(user_id="test-user"),
        request_tools={tool.name: tool},
    )

    assert isinstance(result, ToolResult)
    assert result.status == "forbidden"
    assert tool.calls == 0


@pytest.mark.asyncio
async def test_request_tool_guardrail_denial_is_observed_as_not_executed() -> None:
    """An observer receives request-only guardrail denial as not executed."""
    manager = ToolManager()
    manager._tool_call_pipeline = _pipeline_with(_BlockToolCallGuardrail())
    tool = _RecordingTool()
    observer = _RecordingObserver()
    manager.set_invocation_observer(observer)

    result = await manager.execute_tool(tool.name, {}, request_tools={tool.name: tool})

    assert isinstance(result, ToolResult)
    assert result.status == "forbidden"
    assert tool.calls == 0
    assert observer.not_executed_calls == [(tool.name, result)]


class _Client(AbstractClient):
    """Concrete client shell used to exercise shared tool dispatch behaviour."""

    async def get_client(self) -> Any:
        """Return no provider client because these tests perform no provider calls."""
        return None

    async def ask(self, *args: Any, **kwargs: Any) -> Any:
        """Reject provider calls that are outside this test helper's scope."""
        raise NotImplementedError

    async def ask_stream(self, *args: Any, **kwargs: Any) -> Any:
        """Reject provider calls that are outside this test helper's scope."""
        raise NotImplementedError

    async def resume(self, *args: Any, **kwargs: Any) -> Any:
        """Reject provider calls that are outside this test helper's scope."""
        raise NotImplementedError

    async def invoke(self, *args: Any, **kwargs: Any) -> Any:
        """Reject provider calls that are outside this test helper's scope."""
        raise NotImplementedError


def _client(manager: ToolManager) -> _Client:
    """Build a concrete client backed by ``manager`` without a provider call."""
    return _Client(tool_manager=manager)


def test_capability_defaults_to_false() -> None:
    """AbstractClient.supports_enforced_request_tools is False unless a provider opts in."""
    assert AbstractClient.supports_enforced_request_tools is False
    assert _Client.supports_enforced_request_tools is False


@pytest.mark.asyncio
async def test_client_forwards_overlay_to_manager_enforcement() -> None:
    """A scoped request tool uses manager dispatch, including guardrail denials."""
    manager = ToolManager()
    client = _client(manager)
    tool = _RecordingTool()

    with client.request_tools_scope([tool]):
        assert await client._execute_tool(tool.name, {}) == "executed"

    manager._tool_call_pipeline = _pipeline_with(_BlockToolCallGuardrail())
    with client.request_tools_scope([tool]):
        assert await client._execute_tool(tool.name, {}) is None

    assert tool.calls == 1


@pytest.mark.asyncio
async def test_scope_is_isolated_per_task_and_per_client() -> None:
    """Task-local, client-local scopes do not leak, and nested scopes restore."""
    client_one = _client(ToolManager())
    client_two = _client(ToolManager())
    outer = _RecordingTool(result="outer")
    inner = _RecordingTool(result="inner")
    other = _RecordingTool(result="other")

    async def visible_in_task(client: _Client, tool: _RecordingTool) -> _RecordingTool:
        """Yield once while a request-tool overlay is bound in this task."""
        with client.request_tools_scope([tool]):
            await asyncio.sleep(0)
            return client._current_request_tools()[tool.name]

    first, second = await asyncio.gather(
        visible_in_task(client_one, outer),
        visible_in_task(client_one, inner),
    )

    assert first is outer
    assert second is inner
    assert client_one._current_request_tools() == {}
    assert client_two._current_request_tools() == {}
    with client_one.request_tools_scope([outer]):
        with client_two.request_tools_scope([other]):
            assert client_one._current_request_tools()[outer.name] is outer
            assert client_two._current_request_tools()[other.name] is other
    with client_one.request_tools_scope([outer]):
        assert client_one._current_request_tools()[outer.name] is outer
        with client_one.request_tools_scope([inner]):
            assert client_one._current_request_tools()[inner.name] is inner
        assert client_one._current_request_tools()[outer.name] is outer


def test_empty_scope_does_not_inherit_legacy_dict() -> None:
    """An empty scope hides a legacy overlay while an unbound client preserves it."""
    client = _client(ToolManager())
    legacy = _RecordingTool()
    client._request_tools = {legacy.name: legacy}

    assert client._current_request_tools()[legacy.name] is legacy
    with client.request_tools_scope([]):
        assert client._current_request_tools() == {}
    assert client._current_request_tools()[legacy.name] is legacy


def test_reset_request_tools_cross_context_restores_previous_overlay() -> None:
    """A token reset from another Context restores the overlay it captured instead of clearing it."""
    client = _client(ToolManager())
    outer = _RecordingTool(result="outer")
    inner = _RecordingTool(result="inner")
    outer_token = client.bind_request_tools([outer])
    foreign_token = contextvars.copy_context().run(client.bind_request_tools, [inner])

    client.reset_request_tools(foreign_token)

    assert client._request_tools_bound()
    assert client._current_request_tools()[outer.name] is outer
    client.reset_request_tools(outer_token)
    assert not client._request_tools_bound()


def test_reset_request_tools_cross_context_without_previous_overlay() -> None:
    """With no overlay before the foreign token, the cross-context reset leaves the client unbound."""
    client = _client(ToolManager())
    foreign_token = contextvars.copy_context().run(client.bind_request_tools, [_RecordingTool()])
    assert foreign_token.old_value is contextvars.Token.MISSING

    client.reset_request_tools(foreign_token)

    assert not client._request_tools_bound()
    assert client._current_request_tools() == {}


def test_tool_param_names_prefers_overlay() -> None:
    """Request overlays take precedence over a persistent name collision."""
    manager = ToolManager()
    client = _client(manager)

    async def persistent_tool(persistent_parameter: str) -> str:
        """Return the persistent parameter."""
        return persistent_parameter

    async def request_tool(request_parameter: str) -> str:
        """Return the request-local parameter."""
        return request_parameter

    name = "shared_tool"
    persistent = ToolDefinition(name, "persistent", {}, persistent_tool)
    request = ToolDefinition(name, "request", {}, request_tool)
    manager.add_tool(persistent)

    with client.request_tools_scope([request]):
        assert client._tool_param_names(name) == {"request_parameter"}
    assert client._tool_param_names(name) == {"persistent_parameter"}
