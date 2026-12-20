"""FEAT-1007 M4: guarded tools (wrapper and bundle; the builder tests are added by TASK-6323)."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.knowledge.ontology.guarded_tools import (
    NamedGuard,
    OntologyToolBuilder,
    OntologyToolBundle,
    PolicyGuardedTool,
    SourceUnavailable,
    ToolBuildRequest,
)
from parrot.knowledge.ontology.policy import GraphPolicy, PolicyCatalog
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import (
    AuthorizationRule,
    AuthorizationSpec,
    MergedOntology,
    OperationDef,
    ToolGrant,
)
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

    async def governed(self, name: str, employee_id: str, max_results: int | None = None) -> str:
        """Return the arguments of a fully guarded call."""
        self.calls.append(("governed", (name, employee_id, max_results)))
        return f"{name}:{employee_id}:{max_results}"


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


async def test_named_result_guard_withholds_result() -> None:
    """A raising result guard turns a success into an error result; the inner tool ran exactly once."""
    toolkit = _RecordingToolkit()
    seen: list[dict[str, Any]] = []

    def refuse(kwargs: dict[str, Any], result: Any) -> None:
        seen.append(dict(kwargs))
        raise PermissionError("result outside the policy")

    wrapper = PolicyGuardedTool(_tool(toolkit, "lookup"), result_guards=(refuse,))
    denied = await wrapper.execute(name="public")
    assert denied.status == "error"
    assert toolkit.calls == [("lookup", "public")]
    assert seen == [{"name": "public"}]

    passing = PolicyGuardedTool(_tool(toolkit, "lookup"), result_guards=(lambda kwargs, result: None,))
    allowed = await passing.execute(name="alice")
    assert allowed.status == "success"
    assert allowed.result == "ALICE"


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


class _CleanupToolkit(_RecordingToolkit):
    """Recording toolkit that exposes manager-driven cleanup attempts."""

    def __init__(self) -> None:
        super().__init__()
        self.cleanup_count = 0

    async def cleanup(self) -> None:
        """Record one owning-manager cleanup call."""
        self.cleanup_count += 1


def _ontology(operations: dict[str, OperationDef]) -> MergedOntology:
    """Build the smallest merged ontology accepted by the runtime model."""
    return MergedOntology(
        name="builder-test",
        version="1",
        entities={},
        relations={},
        traversal_patterns={},
        operations=operations,
        layers=[],
        merge_timestamp=datetime.now(timezone.utc),
    )


def _operation(group: str, *grants: ToolGrant) -> OperationDef:
    """Build one operation with the supplied tool grants."""
    return OperationDef(group=group, description=f"{group} operation", tools=list(grants))


def _policy(
    operation_id: str,
    *,
    policy_id: str | None = None,
    scope: dict[str, list[str]] | None = None,
    max_rows: int = 10,
    rule: str = "target_is_self",
    role: str | None = None,
) -> GraphPolicy:
    """Build one valid graph policy for builder tests."""
    return GraphPolicy(
        policy_id=policy_id or f"policy-{operation_id}",
        operation_id=operation_id,
        revision=1,
        enabled=True,
        knowledge_ids=[],
        authorization=AuthorizationSpec(rules=[AuthorizationRule(rule=rule, role=role)]),
        scope=scope or {},
        max_rows=max_rows,
    )


def _principal(*, roles: list[str] | None = None, entity_key: str | None = "employee-1") -> Principal:
    """Build an authenticated principal for builder tests."""
    return Principal(user_id="reader", tenant_id="tenant", roles=roles or [], entity_key=entity_key)


def _catalog() -> PolicyCatalog:
    """Construct a catalog instance for its stateless role_authorized method."""
    return object.__new__(PolicyCatalog)


async def test_guard_allowed_from_denies_outside_scope() -> None:
    """Scope guards fail closed before the inner call, including for a missing argument."""
    toolkit = _RecordingToolkit()

    async def factory(request: ToolBuildRequest) -> AbstractToolkit:
        return toolkit

    grant = ToolGrant(toolkit="Records", method="lookup", allowed_from={"name": "datasets"})
    builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", grant)}),
        _catalog(),
        toolkit_factories={"Records": factory},
    )
    policy = _policy("read", scope={"datasets": ["public"]})
    bundle = await builder.build({"read": policy}, _principal())
    guard = builder._guards_for(grant, [policy], _principal())[0][0]

    with pytest.raises(PermissionError):
        guard({})
    denied = await bundle.tools[0].execute(name="private")
    allowed = await bundle.tools[0].execute(name="public")

    assert denied.status == "error"
    assert allowed.status == "success"
    assert toolkit.calls == [("lookup", "public")]
    await bundle.cleanup()


async def test_guard_principal_argument_self_only() -> None:
    """Self-service permits the bound entity only unless a granting role authorizes broader access."""
    grant = ToolGrant(toolkit="Records", method="lookup", principal_argument="name")
    operation = _operation("records", grant)

    self_toolkit = _RecordingToolkit()

    async def self_factory(request: ToolBuildRequest) -> AbstractToolkit:
        return self_toolkit

    builder = OntologyToolBuilder(
        _ontology({"read": operation}), _catalog(), toolkit_factories={"Records": self_factory}
    )
    self_policy = _policy("read")
    principal = _principal(entity_key="employee-1")
    bundle = await builder.build({"read": self_policy}, principal)

    own = await bundle.tools[0].execute(name="employee-1")
    other = await bundle.tools[0].execute(name="employee-2")
    assert own.status == "success"
    assert other.status == "error"
    assert self_toolkit.calls == [("lookup", "employee-1")]
    unbound_guard = builder._guards_for(grant, [self_policy], _principal(entity_key=None))[0][0]
    with pytest.raises(PermissionError):
        unbound_guard({"name": None})
    await bundle.cleanup()

    role_toolkit = _RecordingToolkit()

    async def role_factory(request: ToolBuildRequest) -> AbstractToolkit:
        return role_toolkit

    role_builder = OntologyToolBuilder(
        _ontology({"read": operation}), _catalog(), toolkit_factories={"Records": role_factory}
    )
    role_policy = _policy("read", rule="has_role", role="hr")
    role_bundle = await role_builder.build({"read": role_policy}, _principal(roles=["hr"]))
    elevated = await role_bundle.tools[0].execute(name="employee-2")
    assert elevated.status == "success"
    assert role_toolkit.calls == [("lookup", "employee-2")]
    await role_bundle.cleanup()


async def test_guard_max_rows() -> None:
    """The row guard accepts absence and rejects over-cap, bool and non-integer values."""
    toolkit = _RecordingToolkit()

    async def factory(request: ToolBuildRequest) -> AbstractToolkit:
        return toolkit

    grant = ToolGrant(toolkit="Records", method="rows", max_rows_argument="max_results")
    builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", grant)}),
        _catalog(),
        toolkit_factories={"Records": factory},
    )
    policy = _policy("read", max_rows=5)
    guard = builder._guards_for(grant, [policy], _principal())[0][0]

    guard({})
    guard({"max_results": 5})
    unset = {"max_results": None}
    guard(unset)
    assert unset == {"max_results": 5}
    for outside in (6, 0, -1):
        with pytest.raises(PermissionError):
            guard({"max_results": outside})
    with pytest.raises(ValueError):
        guard({"max_results": True})
    with pytest.raises(ValueError):
        guard({"max_results": "5"})

    bundle = await builder.build({"read": policy}, _principal())
    absent = await bundle.tools[0].execute()
    over_cap = await bundle.tools[0].execute(max_results=6)
    assert absent.status == "success"
    assert over_cap.status == "error"
    assert toolkit.calls == [("rows", 5)]
    await bundle.cleanup()


async def test_shared_tool_unions_scope_and_takes_largest_cap() -> None:
    """Only exact granting policies widen a shared tool's scope and row cap."""
    toolkit = _RecordingToolkit()
    seen_requests: list[ToolBuildRequest] = []

    async def factory(request: ToolBuildRequest) -> AbstractToolkit:
        seen_requests.append(request)
        return toolkit

    shared = ToolGrant(
        toolkit="Records",
        method="governed",
        allowed_from={"name": "datasets"},
        principal_argument="employee_id",
        max_rows_argument="max_results",
    )
    ontology = _ontology(
        {
            "read-a": _operation("records", shared),
            "read-b": _operation("records", shared),
            "unrelated": _operation("overview"),
        }
    )
    builder = OntologyToolBuilder(ontology, _catalog(), toolkit_factories={"Records": factory})
    policies = {
        "read-a": _policy("read-a", scope={"datasets": ["a"]}, max_rows=5),
        "read-b": _policy("read-b", scope={"datasets": ["b"]}, max_rows=20),
        "unrelated": _policy("unrelated", scope={"datasets": ["secret"]}, max_rows=100),
    }
    bundle = await builder.build(policies, _principal())

    allowed = await bundle.tools[0].execute(name="b", employee_id="employee-1", max_results=20)
    wrong_scope = await bundle.tools[0].execute(name="secret", employee_id="employee-1", max_results=1)
    over_cap = await bundle.tools[0].execute(name="a", employee_id="employee-1", max_results=21)

    assert allowed.status == "success"
    assert wrong_scope.status == "error"
    assert over_cap.status == "error"
    assert toolkit.calls == [("governed", ("b", "employee-1", 20))]
    assert set(seen_requests[0].policies) == {"read-a", "read-b"}
    assert bundle.source_status == {"records": "available", "overview": "overview_only"}
    await bundle.cleanup()


def test_builder_rejects_incompatible_shared_grants() -> None:
    """Direct builder construction rejects every incompatible shared declaration."""

    async def factory(request: ToolBuildRequest) -> AbstractToolkit:
        return _RecordingToolkit()

    first = ToolGrant(toolkit="Records", method="lookup", allowed_from={"name": "datasets"})
    second = ToolGrant(toolkit="Records", method="lookup", allowed_from={"name": "projects"})
    ontology = _ontology({"one": _operation("records", first), "two": _operation("records", second)})

    with pytest.raises(ValueError, match="incompatible guards"):
        OntologyToolBuilder(ontology, _catalog(), toolkit_factories={"Records": factory})
    with pytest.raises(ValueError, match="no registered factory"):
        OntologyToolBuilder(_ontology({"one": _operation("records", first)}), _catalog(), toolkit_factories={})


async def test_named_guard_runs_after_declared_guards() -> None:
    """Named guards see only calls that passed all declared guards; unknown names fail early."""
    named_calls: list[dict[str, Any]] = []
    received_policy_ids: list[list[str]] = []

    def named_factory(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> Any:
        received_policy_ids.append([policy.policy_id for policy in policies])

        def guard(kwargs: dict[str, Any]) -> None:
            named_calls.append(dict(kwargs))

        return guard

    async def factory(request: ToolBuildRequest) -> AbstractToolkit:
        return _RecordingToolkit()

    grant = ToolGrant(
        toolkit="Records",
        method="governed",
        allowed_from={"name": "datasets"},
        principal_argument="employee_id",
        max_rows_argument="max_results",
        guards=["audit"],
    )
    builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", grant)}),
        _catalog(),
        toolkit_factories={"Records": factory},
        guard_factories={"audit": named_factory},
    )
    policy = _policy("read", scope={"datasets": ["public"]}, max_rows=5)
    bundle = await builder.build({"read": policy}, _principal())

    denied = await bundle.tools[0].execute(name="private", employee_id="employee-1", max_results=1)
    allowed = await bundle.tools[0].execute(name="public", employee_id="employee-1", max_results=5)
    assert denied.status == "error"
    assert allowed.status == "success"
    assert named_calls == [{"name": "public", "employee_id": "employee-1", "max_results": 5}]
    assert received_policy_ids == [["policy-read"]]
    await bundle.cleanup()

    unknown = ToolGrant(toolkit="Records", method="lookup", guards=["missing"])
    with pytest.raises(ValueError, match="unknown named guard"):
        OntologyToolBuilder(
            _ontology({"read": _operation("records", unknown)}),
            _catalog(),
            toolkit_factories={"Records": factory},
        )


async def test_named_guard_runs_arguments_then_result() -> None:
    """A NamedGuard's argument part runs first; its result part sees the rewritten kwargs."""
    order: list[str] = []

    def named_factory(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> NamedGuard:
        def rewrite(kwargs: dict[str, Any]) -> None:
            order.append("arguments")
            kwargs["name"] = kwargs["name"].lower()

        def check(kwargs: dict[str, Any], result: Any) -> None:
            order.append(f"result:{kwargs['name']}")

        return NamedGuard(arguments=rewrite, result=check)

    async def factory(request: ToolBuildRequest) -> AbstractToolkit:
        return _RecordingToolkit()

    grant = ToolGrant(toolkit="Records", method="lookup", guards=["audit"])
    builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", grant)}),
        _catalog(),
        toolkit_factories={"Records": factory},
        guard_factories={"audit": named_factory},
    )
    bundle = await builder.build({"read": _policy("read")}, _principal())
    result = await bundle.tools[0].execute(name="PUBLIC")
    assert result.status == "success"
    assert order == ["arguments", "result:public"]
    await bundle.cleanup()


async def test_builder_materialize_false_calls_no_factory() -> None:
    """Non-materialized builds publish logical names and statuses without factory calls."""
    calls = 0

    async def factory(request: ToolBuildRequest) -> AbstractToolkit:
        nonlocal calls
        calls += 1
        return _RecordingToolkit()

    ontology = _ontology(
        {
            "read": _operation(
                "records",
                ToolGrant(toolkit="Records", method="rows"),
                ToolGrant(toolkit="Records", method="lookup"),
            ),
            "overview": _operation("knowledge"),
        }
    )
    builder = OntologyToolBuilder(ontology, _catalog(), toolkit_factories={"Records": factory})
    policies = {name: _policy(name) for name in ontology.operations}
    bundle = await builder.build(policies, _principal(), materialize=False)

    assert calls == 0
    assert bundle.tools == []
    assert bundle.authorized_tool_names == ["Records.lookup", "Records.rows"]
    assert bundle.source_status == {"records": "available", "knowledge": "overview_only"}


async def test_builder_source_unavailable_and_factory_error(caplog: pytest.LogCaptureFixture) -> None:
    """Only SourceUnavailable text is visible; ordinary provider details are sanitized."""

    async def unavailable(request: ToolBuildRequest) -> AbstractToolkit:
        raise SourceUnavailable("planned maintenance")

    async def broken(request: ToolBuildRequest) -> AbstractToolkit:
        raise RuntimeError("secret provider DSN")

    ontology = _ontology(
        {
            "safe": _operation("safe-group", ToolGrant(toolkit="Safe", method="lookup")),
            "broken": _operation("broken-group", ToolGrant(toolkit="Broken", method="lookup")),
        }
    )
    builder = OntologyToolBuilder(
        ontology,
        _catalog(),
        toolkit_factories={"Safe": unavailable, "Broken": broken},
    )
    bundle = await builder.build({name: _policy(name) for name in ontology.operations}, _principal())

    assert bundle.source_status == {
        "safe-group": "unavailable: planned maintenance",
        "broken-group": "unavailable: source is currently unavailable.",
    }
    assert bundle.tools == []
    assert bundle.authorized_tool_names == []
    assert "RuntimeError" in caplog.text
    assert "secret provider DSN" not in caplog.text


async def test_builder_only_builds_granted_toolkits() -> None:
    """Factories run at most once and only for toolkits granted by authorized operations."""
    granted_calls: list[ToolBuildRequest] = []
    denied_calls = 0
    toolkit = _RecordingToolkit()
    owner = ToolManager(include_search_tool=False)
    owner.add_tool(_tool(toolkit, "lookup"))

    async def granted_factory(request: ToolBuildRequest) -> AbstractToolkit:
        granted_calls.append(request)
        request.local_managers.append(owner)
        return toolkit

    async def denied_factory(request: ToolBuildRequest) -> AbstractToolkit:
        nonlocal denied_calls
        denied_calls += 1
        return _RecordingToolkit()

    ontology = _ontology(
        {
            "allowed": _operation(
                "records",
                ToolGrant(toolkit="Granted", method="lookup"),
                ToolGrant(toolkit="Granted", method="rows"),
            ),
            "denied": _operation("other", ToolGrant(toolkit="Denied", method="lookup")),
        }
    )
    builder = OntologyToolBuilder(
        ontology,
        _catalog(),
        toolkit_factories={"Granted": granted_factory, "Denied": denied_factory},
    )
    bundle = await builder.build({"allowed": _policy("allowed")}, _principal())

    assert len(granted_calls) == 1
    assert set(granted_calls[0].policies) == {"allowed"}
    assert denied_calls == 0
    assert bundle.local_managers == [owner]
    assert len(owner.get_all_tools()) == len(toolkit.get_tools())
    assert bundle.authorized_tool_names == ["Granted.lookup", "Granted.rows"]
    await bundle.cleanup()


async def test_builder_cleans_partial_resources() -> None:
    """Guard, missing-method, collision and cancellation failures clean before propagation."""
    guard_toolkit = _CleanupToolkit()

    async def guard_toolkit_factory(request: ToolBuildRequest) -> AbstractToolkit:
        return guard_toolkit

    def broken_guard(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> Any:
        raise RuntimeError("guard setup failed")

    guarded = ToolGrant(toolkit="Guarded", method="lookup", guards=["broken"])
    guard_builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", guarded)}),
        _catalog(),
        toolkit_factories={"Guarded": guard_toolkit_factory},
        guard_factories={"broken": broken_guard},
    )
    with pytest.raises(RuntimeError, match="guard setup failed"):
        await guard_builder.build({"read": _policy("read")}, _principal())
    assert guard_toolkit.cleanup_count == 1

    missing_toolkit = _CleanupToolkit()

    async def missing_factory(request: ToolBuildRequest) -> AbstractToolkit:
        return missing_toolkit

    missing_builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", ToolGrant(toolkit="Missing", method="absent"))}),
        _catalog(),
        toolkit_factories={"Missing": missing_factory},
    )
    with pytest.raises(ValueError, match="does not expose"):
        await missing_builder.build({"read": _policy("read")}, _principal())
    assert missing_toolkit.cleanup_count == 1

    first_toolkit = _CleanupToolkit()
    second_toolkit = _CleanupToolkit()

    async def first_factory(request: ToolBuildRequest) -> AbstractToolkit:
        return first_toolkit

    async def second_factory(request: ToolBuildRequest) -> AbstractToolkit:
        return second_toolkit

    collision_builder = OntologyToolBuilder(
        _ontology(
            {
                "one": _operation("records", ToolGrant(toolkit="A", method="lookup")),
                "two": _operation("records", ToolGrant(toolkit="B", method="lookup")),
            }
        ),
        _catalog(),
        toolkit_factories={"A": first_factory, "B": second_factory},
    )
    with pytest.raises(ValueError, match="Duplicate exposed ontology tool name"):
        await collision_builder.build({"one": _policy("one"), "two": _policy("two")}, _principal())
    assert first_toolkit.cleanup_count == 1
    assert second_toolkit.cleanup_count == 1

    blocking_manager = _BlockingManager()
    factory_started = asyncio.Event()
    never = asyncio.Event()

    async def cancellable_factory(request: ToolBuildRequest) -> AbstractToolkit:
        request.local_managers.append(blocking_manager)
        factory_started.set()
        await never.wait()
        return _RecordingToolkit()

    cancellation_builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", ToolGrant(toolkit="Slow", method="lookup"))}),
        _catalog(),
        toolkit_factories={"Slow": cancellable_factory},
    )
    build_task = asyncio.create_task(cancellation_builder.build({"read": _policy("read")}, _principal()))
    await factory_started.wait()
    build_task.cancel()
    await blocking_manager.cleanup_started.wait()
    assert not build_task.done()
    blocking_manager.release_cleanup.set()
    with pytest.raises(asyncio.CancelledError):
        await build_task
    assert blocking_manager.cleanup_calls == 1


async def test_guarded_tool_opens_lazy_inner_tool_and_keeps_hidden_args() -> None:
    """A standalone inner tool with auto_open is opened before its body runs."""

    class _LazyTool(AbstractTool):
        name = "lazy"
        description = "Lazy tool."
        auto_open = True
        studio_hidden_args = frozenset({"export_path"})

        async def _open(self) -> None:
            self.resource = "open"

        async def _execute(self, **kwargs: Any) -> str:
            return getattr(self, "resource", "closed")

    inner = _LazyTool()
    wrapped = PolicyGuardedTool(inner)

    result = await wrapped.execute()

    assert result.result == "open"
    assert wrapped.studio_hidden_args == frozenset({"export_path"})


async def test_builder_releases_a_toolkit_that_never_got_an_owner() -> None:
    """A failure between the factory and ownership still releases the new toolkit."""
    released: list[bool] = []

    class _BrokenToolkit(_RecordingToolkit):
        def get_tools(self, *args: Any, **kwargs: Any) -> list[AbstractTool]:
            raise RuntimeError("cannot list tools")

        async def cleanup(self) -> None:
            released.append(True)

    async def _factory(request: Any) -> AbstractToolkit:
        return _BrokenToolkit()

    grant = ToolGrant(toolkit="Records", method="rows")
    builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", grant)}), _catalog(), toolkit_factories={"Records": _factory}
    )

    with pytest.raises(RuntimeError, match="cannot list tools"):
        await builder.build({"read": _policy("read")}, _principal())

    assert released == [True]
