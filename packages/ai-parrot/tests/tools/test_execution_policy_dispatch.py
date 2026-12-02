"""FEAT-933 (TASK-5857) — execution-policy routing on shared tool instances.

``ExecutionPolicy.apply_to_tool()`` used to stamp ``executor`` (plus the rule's
timeout / webhook overrides) onto the tool *instance* at registration, so the
first manager whose policy matched a shared instance decided its routing for
every manager. ``ToolManager.clone()`` dropped the policy (FEAT-593 override
toolkits ran in-process despite the bot's sandbox rules), and the policy path
never applied the tenant-bound gate the constructor path enforces.

These tests pin the per-dispatch contract: a dispatch through a manager whose
policy matches uses that manager's route, a manager with no policy or no
matching rule keeps the tool's registration route (fail-safe: never moved
in-process), nothing is written onto the instance's public routing attributes,
clones share the bot's policy without closing it, a constructor ``executor=``
wins, a direct ``execute()`` — also from a task that outlived its dispatch —
keeps the registration route, session clones carry it, and tenant-bound tools
are never routed. New names are imported inside the tests that need them, so
the module still collects against the pre-FEAT-933 code.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

import pytest
from pydantic import Field

from parrot.tools.abstract import AbstractTool, AbstractToolArgsSchema, ToolResult
from parrot.tools.executors.abstract import AbstractToolExecutor
from parrot.tools.executors.policy import ExecutionPolicy
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit


class _EchoArgs(AbstractToolArgsSchema):
    """Arguments of :class:`_EchoTool`."""

    msg: str = Field(default="", description="Message to echo back")


class _EchoTool(AbstractTool):
    """Echo tool: the in-process result is ``echo:<msg>``."""

    name = "echo_tool"
    description = "Echo back a message."
    args_schema = _EchoArgs

    async def _execute(self, **kwargs) -> ToolResult:
        return ToolResult(success=True, status="success", result=f"echo:{kwargs.get('msg', '')}")


class _TenantEchoTool(_EchoTool):
    """Tenant-bound variant (never executed here: it would need a tool scope)."""

    name = "tenant_echo"
    tenant_bound = True


class _ExplodingTool(_EchoTool):
    """A tool whose ``execute()`` itself raises."""

    name = "exploding_tool"

    async def execute(self, *args, **kwargs) -> ToolResult:
        raise RuntimeError("boom")


class _GreetToolkit(AbstractToolkit):
    """Greeting toolkit."""

    tool_prefix = "greet"

    async def hello(self, name: str) -> str:
        """Return a greeting for *name*."""
        return f"hello,{name}"


class _TenantGreetToolkit(_GreetToolkit):
    """Tenant-bound greeting toolkit."""

    tool_prefix = "tgreet"
    tenant_bound = True


class _Recorder(AbstractToolExecutor):
    """Executor that records envelopes and answers with its tag."""

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.envelopes: list = []
        self.closed = False

    async def execute(self, envelope) -> ToolResult:
        self.envelopes.append(envelope)
        return ToolResult(status="success", result=self.tag)

    async def close(self) -> None:
        self.closed = True


def _policy(rules: dict) -> ExecutionPolicy:
    return ExecutionPolicy.model_validate({"rules": rules})


def _manager(policy: ExecutionPolicy | None = None) -> ToolManager:
    return ToolManager(include_search_tool=False, execution_policy=policy)


# ── clone() ───────────────────────────────────────────────────────────


def test_clone_carries_execution_policy():
    tm = _manager(_policy({"*": _Recorder("X")}))
    clone = tm.clone()
    assert clone.execution_policy is tm.execution_policy


@pytest.mark.asyncio
async def test_override_toolkit_in_clone_is_routed():
    """The FEAT-593 path: a toolkit registered only into the session clone."""
    recorder = _Recorder("routed")
    tm = _manager(_policy({"_GreetToolkit": recorder}))
    clone = tm.clone()
    clone.register_toolkit(_GreetToolkit())

    assert await clone.execute_tool("greet_hello", {"name": "ada"}) == "routed"
    assert recorder.envelopes[0].method_name == "hello"


@pytest.mark.asyncio
async def test_clone_close_executors_leaves_shared_policy_open(monkeypatch):
    closed: list = []

    async def _close(self) -> None:
        closed.append(self)

    monkeypatch.setattr(ExecutionPolicy, "close", _close)
    tm = _manager(_policy({"*": _Recorder("X")}))
    clone = tm.clone()
    assert clone.execution_policy is tm.execution_policy

    await clone.close_executors()
    assert closed == []
    await tm.close_executors()
    assert closed == [tm.execution_policy]


# ── per-dispatch routing ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_dispatch_uses_dispatching_managers_policy():
    x, y = _Recorder("X"), _Recorder("Y")
    tool = _EchoTool()
    manager_a = _manager(_policy({"echo_tool": x}))
    manager_b = _manager(_policy({"echo_tool": y}))
    manager_a.register_tool(tool)
    manager_b.register_tool(tool)

    assert await manager_a.execute_tool("echo_tool", {"msg": "a"}) == "X"
    assert await manager_b.execute_tool("echo_tool", {"msg": "b"}) == "Y"
    assert len(x.envelopes) == 1
    assert len(y.envelopes) == 1


@pytest.mark.asyncio
async def test_dispatch_through_manager_without_matching_rule_keeps_registration_route():
    """A manager with no policy, or no rule for the tool, never moves a sandboxed tool in-process."""
    x, y = _Recorder("X"), _Recorder("Y")
    tool = _EchoTool()
    manager_a = _manager(_policy({"echo_tool": x}))
    manager_b = _manager()
    manager_c = _manager(_policy({"other_tool": y}))
    for manager in (manager_a, manager_b, manager_c):
        manager.register_tool(tool)

    assert await manager_b.execute_tool("echo_tool", {"msg": "b"}) == "X"
    assert await manager_c.execute_tool("echo_tool", {"msg": "c"}) == "X"
    assert len(x.envelopes) == 2
    assert y.envelopes == []


@pytest.mark.asyncio
async def test_unregistered_tool_through_policyless_manager_runs_in_process():
    tool = _EchoTool()
    tm = _manager()
    tm.register_tool(tool)

    assert await tm.execute_tool("echo_tool", {"msg": "a"}) == "echo:a"


@pytest.mark.asyncio
async def test_policy_never_writes_public_routing_attributes():
    x = _Recorder("X")
    rule = {"instance": x, "remote_timeout_seconds": 42, "webhook_callback_url": "https://cb.example/hook"}
    tool = _EchoTool()
    tm = _manager(_policy({"echo_tool": rule}))
    tm.register_tool(tool)

    assert await tm.execute_tool("echo_tool", {"msg": "a"}) == "X"
    assert tool.executor is None
    assert tool.remote_timeout_seconds == 300
    assert tool.webhook_callback_url is None
    envelope = x.envelopes[0]
    assert envelope.timeout_seconds == 42
    assert envelope.webhook_callback_url == "https://cb.example/hook"


@pytest.mark.asyncio
async def test_constructor_executor_wins_over_dispatch_policy():
    mine, other = _Recorder("mine"), _Recorder("other")
    tool = _EchoTool(executor=mine)
    tm = _manager(_policy({"*": other}))
    tm.register_tool(tool)

    assert await tm.execute_tool("echo_tool", {"msg": "a"}) == "mine"
    assert other.envelopes == []


@pytest.mark.asyncio
async def test_direct_execute_uses_registration_fallback():
    x = _Recorder("X")
    tool = _EchoTool()
    tm = _manager(_policy({"echo_tool": x}))
    tm.register_tool(tool)

    result = await tool.execute(msg="direct")
    assert result.result == "X"
    assert len(x.envelopes) == 1


@pytest.mark.asyncio
async def test_route_scope_is_bound_to_the_dispatched_instance():
    from parrot.tools.abstract import ToolExecutionRoute, tool_execution_route_scope

    x = _Recorder("X")
    tool, other = _EchoTool(), _EchoTool()
    with tool_execution_route_scope(other, ToolExecutionRoute(x, 300, None)):
        nested = await tool.execute(msg="nested")
        bound = await other.execute(msg="bound")

    assert nested.result == "echo:nested"
    assert bound.result == "X"
    assert len(x.envelopes) == 1


@pytest.mark.asyncio
async def test_route_scope_is_reset_after_dispatch():
    from parrot.tools.abstract import _TOOL_EXECUTION_ROUTE_VAR

    x, y = _Recorder("X"), _Recorder("Y")
    tool = _EchoTool()
    manager_a = _manager(_policy({"echo_tool": x}))
    manager_b = _manager(_policy({"*": y}))
    manager_a.register_tool(tool)
    manager_b.register_tool(tool)

    assert await manager_b.execute_tool("echo_tool", {"msg": "b"}) == "Y"
    assert _TOOL_EXECUTION_ROUTE_VAR.get() is None
    # B's decision is gone: a direct call uses A's registration route again.
    direct = await tool.execute(msg="direct")
    assert direct.result == "X"

    exploding = _ExplodingTool()
    manager_b.register_tool(exploding)
    with contextlib.suppress(Exception):
        await manager_b.execute_tool("exploding_tool", {"msg": "x"})
    assert _TOOL_EXECUTION_ROUTE_VAR.get() is None


class _SpawningEchoTool(_EchoTool):
    """Echo tool whose in-process body spawns a task that calls the same instance after a gate opens."""

    name = "spawning_tool"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.gate = asyncio.Event()
        self.children: list = []

    async def _execute(self, **kwargs) -> ToolResult:
        if kwargs.get("msg") == "parent":
            self.children.append(asyncio.create_task(self._later()))
        return await super()._execute(**kwargs)

    async def _later(self) -> ToolResult:
        await self.gate.wait()
        return await self.execute(msg="child")


@pytest.mark.asyncio
async def test_spawned_task_after_dispatch_uses_registration_route():
    """A task copies the dispatch's context; once the dispatch returned it must not keep using that decision."""
    x, local = _Recorder("X"), _Recorder("local")
    tool = _SpawningEchoTool()
    manager_a = _manager(_policy({"spawning_tool": x}))
    manager_a.register_tool(tool)
    # B's rule routes this tool to an executor that runs the body in-process, so the spawned task starts here.
    manager_b = _manager(_policy({"spawning_tool": local}))
    manager_b.register_tool(tool)

    async def _run_in_process(envelope) -> ToolResult:
        local.envelopes.append(envelope)
        return await tool._execute(**envelope.arguments)

    local.execute = _run_in_process

    assert await manager_b.execute_tool("spawning_tool", {"msg": "parent"}) == "echo:parent"
    tool.gate.set()
    child = await tool.children[0]

    assert child.result == "X"
    assert len(x.envelopes) == 1
    assert len(local.envelopes) == 1


# ── session clones ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_pandas_session_clone_carries_policy_route():
    from parrot.tools.pythonpandas import PythonPandasTool

    x = _Recorder("X")
    base = PythonPandasTool(dataframes={})
    owner = _manager(_policy({base.name: x}))
    owner.register_tool(base)
    clone = base.create_session_clone()

    assert clone is not base
    assert clone._policy_route is base._policy_route
    assert clone._policy_route is not None
    # The handler swaps the clone into a session manager without registering it there.
    session = _manager()
    session._tools[clone.name] = clone
    assert await session.execute_tool(clone.name, {"code": "1 + 1"}) == "X"
    assert len(x.envelopes) == 1


# ── tenant-bound tools ───────────────────────────────────────────────


def test_tenant_bound_tool_is_never_routed(caplog):
    policy = _policy({"*": _Recorder("X")})
    tool = _TenantEchoTool()

    assert policy.route_for(tool) is None
    with caplog.at_level(logging.WARNING, logger="parrot.tools.executors.policy"):
        assert policy.apply_to_tool(tool) is False
    assert "tenant-bound" in caplog.text

    tm = _manager(policy)
    tm.register_tool(tool)
    assert tool._policy_route is None
    assert tool.executor is None
    assert tm._execution_route_for(tool) is None


def test_tenant_bound_toolkit_tools_are_never_routed():
    policy = _policy({"_TenantGreetToolkit": _Recorder("X")})
    tools = _TenantGreetToolkit().get_tools()

    assert tools
    assert all(policy.match(t) is not None for t in tools)
    assert all(policy.route_for(t) is None for t in tools)
