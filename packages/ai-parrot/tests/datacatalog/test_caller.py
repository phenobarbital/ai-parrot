"""Focused FEAT-988 caller-scope, PBAC-clearance, and sample policy acceptance tests."""

from __future__ import annotations

import asyncio
from contextvars import Context
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from aiohttp import web
from navigator_auth.abac.policies.environment import Environment
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader
from navigator_auth.abac.policies.resources import ResourceType

from parrot.auth.context import _pctx_var
from parrot.auth.pbac import setup_pbac
from parrot.auth.permission import PermissionContext, UserSession, to_eval_context
from parrot.datacatalog.caller import CallerScope, PbacClearanceResolver, bind_caller, current_caller
from parrot.datacatalog.models import Confidentiality


def _permission_context(
    user_id: str,
    *,
    tenant_id: str = "principal-tenant",
    programs: object = ("epson", "hisense"),
    groups: object = ("analysts",),
    roles: frozenset[str] = frozenset({"catalog-analyst"}),
) -> PermissionContext:
    """Build a local permission context with explicit claims."""
    metadata: dict[str, object] = {"groups": groups}
    if programs is not None:
        metadata["programs"] = programs
    return PermissionContext(session=UserSession(user_id=user_id, tenant_id=tenant_id, roles=roles, metadata=metadata))


@pytest.mark.asyncio
async def test_caller_from_permission_context() -> None:
    """Normalize claims, reject malformed claims, and exclude principal-as-tenant fallbacks."""
    pctx = _permission_context(
        "alice",
        programs=("epson", "hisense", ""),
        groups=("analysts", ""),
        roles=frozenset({"reader", ""}),
    )

    caller = CallerScope.from_permission_context(pctx)

    assert caller.user_id == "alice"
    assert caller.tenants == frozenset({"epson", "hisense"})
    assert caller.groups == frozenset({"analysts"})
    assert caller.roles == frozenset({"reader"})
    assert caller.permission_context is pctx
    assert caller.anonymous is False

    principal_only = _permission_context("service-account", tenant_id="service-account", programs=None)
    assert CallerScope.from_permission_context(principal_only).tenants == frozenset()

    real_tenant = _permission_context("bob", tenant_id="acme", programs=None)
    assert CallerScope.from_permission_context(real_tenant).tenants == frozenset({"acme"})

    request_scope = MagicMock(
        user_id="rest-user",
        tenants=("epson", "hisense"),
        tenant="hisense",
        groups=("rest-group",),
        is_superuser=True,
    )
    request_caller = CallerScope.from_request_scope(request_scope, pctx)
    assert request_caller.user_id == "rest-user"
    assert request_caller.effective_tenants() == frozenset({"hisense"})
    assert request_caller.groups == frozenset({"rest-group"})
    assert request_caller.is_superuser is True
    assert request_caller.permission_context is pctx

    with pytest.raises(TypeError, match="tenants must be a non-string iterable"):
        CallerScope.from_permission_context(_permission_context("bad-programs", programs="epson"))
    with pytest.raises(TypeError, match="groups must contain only strings"):
        CallerScope.from_permission_context(_permission_context("bad-groups", groups=("analysts", 7)))


@pytest.mark.asyncio
async def test_effective_tenants_active_only_narrows() -> None:
    """A request or grant tenant narrows membership and never widens it."""
    caller = CallerScope(
        user_id="alice",
        tenants={"epson", "hisense", ""},
        active_tenant="epson",
        groups=["analysts", ""],
        roles=("reader",),
    )

    assert caller.tenants == frozenset({"epson", "hisense"})
    assert caller.groups == frozenset({"analysts"})
    assert caller.roles == frozenset({"reader"})
    assert caller.effective_tenants() == frozenset({"epson"})
    assert caller.effective_tenants("hisense") == frozenset({"hisense"})
    assert caller.effective_tenants("outside") == frozenset()

    invalid_active = CallerScope("alice", frozenset({"epson"}), active_tenant="outside")
    assert invalid_active.active_tenant == "outside"
    assert invalid_active.effective_tenants() == frozenset()

    with pytest.raises(TypeError, match="roles must be a non-string iterable"):
        CallerScope("alice", frozenset(), roles="reader")
    with pytest.raises(TypeError, match="tenants must contain only strings"):
        CallerScope("alice", frozenset({"epson", 4}))
    with pytest.raises(TypeError, match="tenants must be a non-string iterable"):
        CallerScope.anonymous_caller("epson")


@pytest.mark.asyncio
async def test_current_caller_fallbacks() -> None:
    """Use bound, permission-context, and configured-anonymous scopes without context bleed."""
    authenticated = _permission_context("fallback-user", programs=("epson",))

    async def from_permission_context_var() -> CallerScope:
        token = _pctx_var.set(authenticated)
        try:
            return current_caller()
        finally:
            _pctx_var.reset(token)

    fallback = await asyncio.create_task(from_permission_context_var(), context=Context())
    assert fallback.user_id == "fallback-user"
    assert fallback.tenants == frozenset({"epson"})

    async def configured_anonymous() -> CallerScope:
        return current_caller(("public-tenant",))

    anonymous = await asyncio.create_task(configured_anonymous(), context=Context())
    assert anonymous.anonymous is True
    assert anonymous.tenants == frozenset({"public-tenant"})

    async def bound_anonymous() -> CallerScope:
        token = _pctx_var.set(authenticated)
        try:
            bind_caller(None)
            return current_caller(("configured-tenant",))
        finally:
            _pctx_var.reset(token)

    rebound = await asyncio.create_task(bound_anonymous(), context=Context())
    assert rebound.anonymous is True
    assert rebound.tenants == frozenset({"configured-tenant"})

    ready = asyncio.Event()

    async def independently_bound(user_id: str, tenant: str) -> CallerScope:
        bind_caller(_permission_context(user_id, programs=(tenant,)))
        await ready.wait()
        return current_caller()

    first = asyncio.create_task(independently_bound("first-user", "epson"))
    second = asyncio.create_task(independently_bound("second-user", "hisense"))
    await asyncio.sleep(0)
    ready.set()
    first_caller, second_caller = await asyncio.gather(first, second)

    assert (first_caller.user_id, first_caller.tenants) == ("first-user", frozenset({"epson"}))
    assert (second_caller.user_id, second_caller.tenants) == ("second-user", frozenset({"hisense"}))


@pytest.mark.asyncio
async def test_pbac_clearance_levels_and_fail_closed(caplog: pytest.LogCaptureFixture) -> None:
    """Use datasource catalog policies and return PUBLIC for every unresolved path."""
    pctx = _permission_context("alice", programs=("epson",), roles=frozenset({"catalog-analyst"}))
    caller = CallerScope.from_permission_context(pctx)
    evaluator = PolicyEvaluator()
    evaluator.load_policies(
        PolicyLoader.load_from_dict(
            {
                "policies": [
                    {
                        "name": "catalog-confidential",
                        "effect": "allow",
                        "resources": ["datasource:catalog:confidential"],
                        "actions": ["datasource:read"],
                        "subjects": {"roles": ["catalog-analyst"]},
                    }
                ]
            }
        )
    )
    recording_evaluator = MagicMock(wraps=evaluator)

    clearance = await PbacClearanceResolver(recording_evaluator).clearance(caller)

    assert clearance is Confidentiality.CONFIDENTIAL
    calls = recording_evaluator.check_access.call_args_list
    assert [call.kwargs["resource_type"] for call in calls] == [ResourceType.DATASOURCE, ResourceType.DATASOURCE]
    assert [call.kwargs["resource_name"] for call in calls] == ["catalog:restricted", "catalog:confidential"]
    assert [call.kwargs["action"] for call in calls] == ["datasource:read", "datasource:read"]

    denied_evaluator = PolicyEvaluator()
    assert await PbacClearanceResolver(denied_evaluator).clearance(caller) is Confidentiality.PUBLIC

    broken_evaluator = MagicMock()
    broken_evaluator.check_access.side_effect = RuntimeError("policy backend unavailable")
    assert await PbacClearanceResolver(broken_evaluator).clearance(caller) is Confidentiality.PUBLIC
    assert "defaulted to PUBLIC" in caplog.text

    anonymous_evaluator = MagicMock()
    assert (
        await PbacClearanceResolver(anonymous_evaluator).clearance(CallerScope.anonymous_caller(("epson",)))
        is Confidentiality.PUBLIC
    )
    anonymous_evaluator.check_access.assert_not_called()

    missing_context_evaluator = MagicMock()
    assert (
        await PbacClearanceResolver(missing_context_evaluator).clearance(
            CallerScope("authenticated-without-context", frozenset({"epson"}))
        )
        is Confidentiality.PUBLIC
    )
    missing_context_evaluator.check_access.assert_not_called()


def _repo_root() -> Path:
    """Resolve the current worktree root independently of navconfig working-directory changes."""
    return Path(__file__).resolve().parents[4]


@pytest.mark.asyncio
async def test_sample_catalog_clearance_policy(caplog: pytest.LogCaptureFixture) -> None:
    """Load the shipped catalog clearance policy and verify evaluator vocabulary and fail-closed behavior."""
    repo_root = _repo_root()
    policies_dir = repo_root / "policies"
    datasets_dir = policies_dir / "datasets"
    sample_policy_path = datasets_dir / "catalog-clearance.yaml"

    assert sample_policy_path.is_file()
    raw_doc = yaml.safe_load(sample_policy_path.read_text(encoding="utf-8"))
    raw_policies = raw_doc["policies"]
    assert [policy["name"] for policy in raw_policies] == [
        "catalog-public",
        "catalog-internal",
        "catalog-confidential",
        "catalog-restricted",
    ]
    expected_resources = [f"datasource:catalog:{level.name.lower()}" for level in Confidentiality]
    assert [policy["resources"] for policy in raw_policies] == [[resource] for resource in expected_resources]
    assert all(policy["actions"] == ["datasource:read"] for policy in raw_policies)
    for policy in raw_policies:
        assert not any(resource.startswith("dataset:") for resource in policy["resources"])
        assert "dsn" not in policy and "credentials" not in policy and "password" not in policy

    loaded_sample = PolicyLoader.load_from_file(sample_policy_path)
    assert [policy.name for policy in loaded_sample] == [
        "catalog-public",
        "catalog-internal",
        "catalog-confidential",
        "catalog-restricted",
    ]

    # Load policies/datasets/ (including sample.yml with dataset:* baseline allow) into a real evaluator.
    dataset_dir_policies = PolicyLoader.load_from_directory(datasets_dir)
    loaded_names = {policy.name for policy in dataset_dir_policies}
    assert {"catalog-public", "catalog-internal", "catalog-confidential", "catalog-restricted"}.issubset(loaded_names)
    assert "allow-datasets-authenticated" in loaded_names

    evaluator = PolicyEvaluator()
    evaluator.load_policies(dataset_dir_policies)
    recording_evaluator = MagicMock(wraps=evaluator)
    resolver = PbacClearanceResolver(recording_evaluator)

    # Baseline authenticated user matches dataset:* in sample.yml, yet stays at PUBLIC catalog clearance.
    baseline_pctx = _permission_context("baseline-user", groups=("analysts",), roles=frozenset())
    dataset_baseline_check = evaluator.check_access(
        ctx=to_eval_context(baseline_pctx),
        resource_type=ResourceType.DATASET,
        resource_name="sales",
        action="dataset:read",
        env=Environment(),
    )
    assert dataset_baseline_check.allowed is True

    # High-to-low evaluation matrix with recorded evaluator checks.
    matrix: list[tuple[str, frozenset[str], Confidentiality, list[str]]] = [
        (
            "baseline-user",
            frozenset(),
            Confidentiality.PUBLIC,
            ["catalog:restricted", "catalog:confidential", "catalog:internal", "catalog:public"],
        ),
        (
            "internal-user",
            frozenset({"catalog-internal"}),
            Confidentiality.INTERNAL,
            ["catalog:restricted", "catalog:confidential", "catalog:internal"],
        ),
        (
            "confidential-user",
            frozenset({"catalog-confidential"}),
            Confidentiality.CONFIDENTIAL,
            ["catalog:restricted", "catalog:confidential"],
        ),
        (
            "restricted-user",
            frozenset({"catalog-restricted"}),
            Confidentiality.RESTRICTED,
            ["catalog:restricted"],
        ),
        (
            "multi-role-user",
            frozenset({"catalog-internal", "catalog-confidential"}),
            Confidentiality.CONFIDENTIAL,
            ["catalog:restricted", "catalog:confidential"],
        ),
    ]

    for user_id, roles, expected_level, expected_resources_checked in matrix:
        recording_evaluator.check_access.reset_mock()
        caller = CallerScope.from_permission_context(_permission_context(user_id, groups=("analysts",), roles=roles))

        resolved = await resolver.clearance(caller)

        assert resolved is expected_level
        calls = recording_evaluator.check_access.call_args_list
        assert [call.kwargs["resource_type"] for call in calls] == [ResourceType.DATASOURCE] * len(
            expected_resources_checked
        )
        assert [call.kwargs["resource_name"] for call in calls] == expected_resources_checked
        assert [call.kwargs["action"] for call in calls] == ["datasource:read"] * len(expected_resources_checked)

    # Full policies/ loading via setup_pbac() includes slugs.yaml (datasource:* for use/list) without elevating read.
    app = web.Application()
    _pdp, pbac_evaluator, _guardian = setup_pbac(app, policy_dir=str(policies_dir))
    assert pbac_evaluator is not None
    pbac_resolver = PbacClearanceResolver(pbac_evaluator)

    concurrent_callers = [
        CallerScope.from_permission_context(
            _permission_context("pbac-baseline", groups=("analysts",), roles=frozenset())
        ),
        CallerScope.from_permission_context(
            _permission_context("pbac-internal", groups=("analysts",), roles=frozenset({"catalog-internal"}))
        ),
        CallerScope.from_permission_context(
            _permission_context("pbac-confidential", groups=("analysts",), roles=frozenset({"catalog-confidential"}))
        ),
        CallerScope.from_permission_context(
            _permission_context("pbac-restricted", groups=("analysts",), roles=frozenset({"catalog-restricted"}))
        ),
        CallerScope.anonymous_caller(("epson",)),
    ]
    concurrent_results = await asyncio.gather(*(pbac_resolver.clearance(caller) for caller in concurrent_callers))
    assert concurrent_results == [
        Confidentiality.PUBLIC,
        Confidentiality.INTERNAL,
        Confidentiality.CONFIDENTIAL,
        Confidentiality.RESTRICTED,
        Confidentiality.PUBLIC,
    ]

    # Anonymous caller never invokes the evaluator and remains PUBLIC.
    recording_evaluator.check_access.reset_mock()
    assert await resolver.clearance(CallerScope.anonymous_caller(("epson",))) is Confidentiality.PUBLIC
    recording_evaluator.check_access.assert_not_called()

    # Evaluator runtime failure fails closed to PUBLIC and records the attempted call and warning.
    failing_evaluator = MagicMock()
    failing_evaluator.check_access.side_effect = RuntimeError("evaluator unavailable")
    caplog.clear()
    failing_caller = CallerScope.from_permission_context(
        _permission_context("failing-restricted", groups=("analysts",), roles=frozenset({"catalog-restricted"}))
    )
    assert await PbacClearanceResolver(failing_evaluator).clearance(failing_caller) is Confidentiality.PUBLIC
    assert failing_evaluator.check_access.call_count == 1
    assert failing_evaluator.check_access.call_args.kwargs["resource_name"] == "catalog:restricted"
    assert "defaulted to PUBLIC" in caplog.text


@pytest.mark.asyncio
async def test_concurrent_calls_on_a_shared_tool_keep_their_own_caller() -> None:
    """A toolkit hook that runs after an await must still see its own call's context."""
    import asyncio

    from parrot.auth.permission import PermissionContext, UserSession
    from parrot.tools.toolkit import AbstractToolkit

    seen: dict[str, str] = {}

    class _Slow(AbstractToolkit):
        auto_open = True

        async def _ensure_open(self) -> None:
            await asyncio.sleep(0.02)

        async def _pre_execute(self, tool_name: str, **kwargs) -> None:
            seen[kwargs["label"]] = kwargs["_permission_context"].session.user_id

        async def ping(self, label: str) -> str:
            """Return the label."""
            return label

    tool = _Slow().get_tools()[0]

    async def _call(user: str) -> None:
        pctx = PermissionContext(session=UserSession(user_id=user, tenant_id=user, roles=frozenset()))
        await tool.execute(label=user, _permission_context=pctx)

    await asyncio.gather(_call("alice"), _call("bob"))

    assert seen == {"alice": "alice", "bob": "bob"}
