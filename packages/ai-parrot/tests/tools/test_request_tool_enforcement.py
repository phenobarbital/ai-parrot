"""Request-only tools use the standard ToolManager enforcement path (FEAT-931)."""

from __future__ import annotations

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
from parrot.tools.abstract import AbstractTool, ToolResult
from parrot.tools.manager import ToolManager


class _RecordingTool(AbstractTool):
    """Small AbstractTool that records body executions."""

    name = "request_enforcement_tool"
    description = "Records request-local ToolManager dispatches."

    def __init__(self, result: str = "executed", *, requires_confirmation: bool = False) -> None:
        super().__init__(routing_meta={"requires_confirmation": requires_confirmation})
        self.calls = 0
        self.result = result

    async def _execute(self, **kwargs: Any) -> ToolResult:
        self.calls += 1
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
    """Request dispatch stamps policy without registering the tool."""
    manager = ToolManager()
    manager.enable_redaction = True
    pipeline = object()
    manager._tool_output_pipeline = pipeline
    tool = _RecordingTool()
    registry_before = dict(manager._tools)

    result = await manager.execute_tool(tool.name, {}, request_tools={tool.name: tool})

    assert result == "executed"
    assert dict(manager._tools) == registry_before
    assert tool.enable_redaction is True
    assert tool._tool_output_pipeline is pipeline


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
async def test_mismatched_request_tool_key_is_rejected() -> None:
    """Every overlay key must equal the supplied tool's name."""
    manager = ToolManager()
    tool = _RecordingTool()

    with pytest.raises(ValueError, match="does not match tool name"):
        await manager.execute_tool(tool.name, {}, request_tools={"wrong_name": tool})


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
