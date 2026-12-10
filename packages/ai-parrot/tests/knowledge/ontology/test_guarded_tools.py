"""FEAT-1007 M4: guarded tools (wrapper and bundle; the builder tests are added by TASK-6323)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle, PolicyGuardedTool, SourceUnavailable
from parrot.tools.abstract import AbstractTool
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit


class _RecordingToolkit(AbstractToolkit):
    """Read-only toolkit double that records calls and lazy-resource lifecycle events."""

    auto_open = True
    confirming_tools = frozenset({"lookup"})
    credential_provider = "ontology-test"

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, Any]] = []
        self.open_count = 0
        self.close_count = 0
        self.permission_context: Any = None

    async def _open(self) -> None:
        """Record lazy resource acquisition."""
        self.open_count += 1

    async def _close(self) -> None:
        """Record lazy resource release."""
        self.close_count += 1
        await super()._close()

    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
        """Capture the permission context forwarded by the guarded wrapper."""
        self.permission_context = kwargs.get("_permission_context")

    async def lookup(self, name: str) -> str:
        """Look up one name."""
        self.calls.append(("lookup", name))
        return name.upper()

    async def rows(self, max_results: int | None = None) -> list[int]:
        """Return a bounded row sequence."""
        self.calls.append(("rows", max_results))
        return list(range(max_results or 0))


class _DenyResolver:
    """Permission resolver that records the permissions checked by the manager path."""

    def __init__(self) -> None:
        self.required_permissions: set[str] | frozenset[str] | None = None

    async def can_execute(
        self, permission_context: Any, tool_name: str, required_permissions: set[str] | frozenset[str]
    ) -> bool:
        """Deny after recording the wrapper's copied permission metadata."""
        self.required_permissions = required_permissions
        return False


class _BlockingManager(ToolManager):
    """ToolManager whose cleanup can be held open to exercise cancellation."""

    def __init__(self) -> None:
        super().__init__()
        self.cleanup_calls = 0
        self.cleanup_started = asyncio.Event()
        self.release_cleanup = asyncio.Event()

    async def cleanup_toolkits(self) -> None:
        """Wait until the test permits cleanup to finish."""
        self.cleanup_calls += 1
        self.cleanup_started.set()
        await self.release_cleanup.wait()


class _FailingManager(ToolManager):
    """ToolManager that reports a cleanup failure."""

    def __init__(self) -> None:
        super().__init__()
        self.cleanup_calls = 0

    async def cleanup_toolkits(self) -> None:
        """Raise an ordinary cleanup error for isolation coverage."""
        self.cleanup_calls += 1
        raise RuntimeError("provider detail must not escape")


def _tool(toolkit: AbstractToolkit, name: str) -> AbstractTool:
    """Return one generated toolkit tool by its method name."""
    return next(tool for tool in toolkit.get_tools() if tool.name == name)


def test_guarded_tool_keeps_name_and_schema() -> None:
    """The wrapper keeps the inner identity while annotating its description."""
    inner = _tool(_RecordingToolkit(), "lookup")
    wrapper = PolicyGuardedTool(inner, policy_note="self records only")

    schema = wrapper.get_schema()

    assert wrapper.name == inner.name == "lookup"
    assert wrapper.args_schema is inner.args_schema
    assert schema["name"] == "lookup"
    assert schema["description"].endswith("Ontology policy: self records only")
    assert "name" in schema["parameters"]["properties"]
    assert str(SourceUnavailable("safe reason")) == "safe reason"


async def test_guarded_tool_preserves_execution_gates() -> None:
    """Permission, credential, confirmation, ownership and output metadata survive wrapping."""
    toolkit = _RecordingToolkit()
    inner = _tool(toolkit, "lookup")
    inner._required_permissions = frozenset({"ontology.read"})
    inner.input_schema = {"type": "object"}
    inner.enable_redaction = True
    output_pipeline = SimpleNamespace(has_guardrails=False)
    inner._tool_output_pipeline = output_pipeline
    inner.routing_meta["nested"] = {"values": []}
    wrapper = PolicyGuardedTool(inner)

    assert wrapper.bound_method is inner.bound_method
    assert wrapper._method_name == inner._method_name
    assert wrapper._from_prefixed_toolkit is inner._from_prefixed_toolkit
    assert wrapper._required_permissions == frozenset({"ontology.read"})
    assert wrapper.credential_provider == "ontology-test"
    assert wrapper.routing_meta == inner.routing_meta
    assert wrapper.routing_meta is not inner.routing_meta
    assert wrapper.routing_meta["requires_confirmation"] is True
    wrapper.routing_meta["nested"]["values"].append("wrapper-only")
    assert inner.routing_meta["nested"] == {"values": []}
    assert wrapper.input_schema is inner.input_schema
    assert wrapper.enable_redaction is True
    assert wrapper._tool_output_pipeline is output_pipeline

    permission_context = SimpleNamespace(user_id="reader", trace_context=None, channel=None)
    allowed = await wrapper.execute(name="alice", _permission_context=permission_context)
    assert allowed.status == "success"
    assert allowed.result == "ALICE"
    assert toolkit.permission_context is permission_context
    assert inner._current_pctx is None

    resolver = _DenyResolver()
    manager = ToolManager(resolver=resolver)
    manager.add_tool(wrapper)
    denied = await manager.execute_tool(
        "lookup", {"name": "bob"}, permission_context=permission_context, return_tool_result=True
    )
    assert denied.status == "forbidden"
    assert resolver.required_permissions == frozenset({"ontology.read"})
    assert toolkit.calls == [("lookup", "alice")]


def test_guarded_tool_rejects_write_and_remote_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    """Known writes and both construction-time and later remote routes fail closed."""
    attribute_write = _tool(_RecordingToolkit(), "rows")
    attribute_write.access = "write"
    with pytest.raises(ValueError, match="write tool"):
        PolicyGuardedTool(attribute_write)

    write_inner = _tool(_RecordingToolkit(), "rows")
    write_inner.routing_meta["access"] = "write"
    with pytest.raises(ValueError, match="write tool"):
        PolicyGuardedTool(write_inner)

    with monkeypatch.context() as patch:
        patch.setattr("parrot.knowledge.ontology.guarded_tools.effective_access", lambda owner, method: "write")
        with pytest.raises(ValueError, match="write tool"):
            PolicyGuardedTool(_tool(_RecordingToolkit(), "rows"))

    remote_inner = _tool(_RecordingToolkit(), "rows")
    remote_inner.executor = object()
    with pytest.raises(ValueError, match="remote execution route"):
        PolicyGuardedTool(remote_inner)

    wrapper = PolicyGuardedTool(_tool(_RecordingToolkit(), "rows"))
    wrapper._policy_route = object()
    with pytest.raises(ValueError, match="must execute in-process"):
        wrapper._execution_route()


async def test_guard_denial_happens_before_inner_tool() -> None:
    """Every configured guard runs before the inner toolkit method."""
    toolkit = _RecordingToolkit()
    order: list[str] = []

    def allowed_guard(kwargs: dict[str, Any]) -> None:
        order.append(f"allowed:{kwargs['name']}")

    def denying_guard(kwargs: dict[str, Any]) -> None:
        order.append(f"denied:{kwargs['name']}")
        raise PermissionError("outside authorized scope")

    wrapper = PolicyGuardedTool(_tool(toolkit, "lookup"), guards=(allowed_guard, denying_guard))
    result = await wrapper.execute(name="private")

    assert result.status == "error"
    assert order == ["allowed:private", "denied:private"]
    assert toolkit.calls == []
    assert toolkit.open_count == 0


async def test_bundle_cleanup_survives_errors_and_cancel(caplog: pytest.LogCaptureFixture) -> None:
    """Manager failures are isolated and caller cancellation waits for later managers."""
    failing = _FailingManager()
    blocking = _BlockingManager()
    bundle = OntologyToolBundle(local_managers=[failing, failing, blocking])

    caller = asyncio.create_task(bundle.cleanup())
    await blocking.cleanup_started.wait()
    caller.cancel()
    await asyncio.sleep(0)
    assert not caller.done()

    blocking.release_cleanup.set()
    with pytest.raises(asyncio.CancelledError):
        await caller

    assert failing.cleanup_calls == 1
    assert blocking.cleanup_calls == 1
    assert bundle.local_managers == []
    assert "RuntimeError" in caplog.text
    assert "provider detail must not escape" not in caplog.text


async def test_bundle_cleanup_uses_original_toolkit_tools() -> None:
    """The owning manager closes the original ToolkitTool's lazy-open toolkit."""
    toolkit = _RecordingToolkit()
    inner = _tool(toolkit, "lookup")
    manager = ToolManager()
    manager.add_tool(inner)
    wrapper = PolicyGuardedTool(inner)
    bundle = OntologyToolBundle(tools=[wrapper], toolkits=[toolkit], local_managers=[manager])

    result = await wrapper.execute(name="alice")
    assert result.status == "success"
    assert toolkit._opened is True

    await bundle.cleanup()
    await bundle.cleanup()

    assert toolkit.close_count == 1
    assert toolkit._opened is False
    assert bundle.tools == []
    assert bundle.toolkits == []
    assert bundle.local_managers == []


async def test_bundle_cleanup_repeated_cancellation_and_idempotence() -> None:
    """Concurrent callers join one cleanup task despite repeated cancellation."""
    manager = _BlockingManager()
    bundle = OntologyToolBundle(local_managers=[manager])
    cancelled_caller = asyncio.create_task(bundle.cleanup())
    joining_caller = asyncio.create_task(bundle.cleanup())
    await manager.cleanup_started.wait()

    cancelled_caller.cancel()
    await asyncio.sleep(0)
    cancelled_caller.cancel()
    await asyncio.sleep(0)
    assert not cancelled_caller.done()

    manager.release_cleanup.set()
    with pytest.raises(asyncio.CancelledError):
        await cancelled_caller
    await joining_caller
    await bundle.cleanup()

    assert manager.cleanup_calls == 1
    assert bundle._cleanup_task is not None
    assert bundle._cleanup_task.done()
