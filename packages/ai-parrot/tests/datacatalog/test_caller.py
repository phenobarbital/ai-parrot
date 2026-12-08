"""Focused FEAT-988 caller-scope and PBAC-clearance acceptance tests."""

from __future__ import annotations

import asyncio
from contextvars import Context
from unittest.mock import MagicMock

import pytest
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader
from navigator_auth.abac.policies.resources import ResourceType

from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext, UserSession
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
