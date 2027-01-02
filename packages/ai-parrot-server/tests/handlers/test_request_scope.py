"""FEAT-605 M1 — RequestScope seam (spec §4 unit tests)."""
from __future__ import annotations

import itertools
from dataclasses import replace

import pytest
from aiohttp.test_utils import make_mocked_request
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session.data import SessionData
from parrot.handlers import ui_surfaces_scope as legacy
from parrot.handlers.scope import (
    EMPTY_SCOPE,
    RequestScope,
    SessionScopeResolver,
    get_scope_resolver,
    has_installed_resolver,
    normalize_visibility,
    scope_grants,
    scope_grants_read,
)


class _Resolver:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    async def resolve(self, request):
        return RequestScope(user_id=self.tag, tenant=None, groups=frozenset())


def test_legacy_aliases_identity():
    assert legacy.SurfaceScope is RequestScope
    assert legacy.SessionSurfaceScopeResolver is SessionScopeResolver
    old = legacy.SurfaceScope(user_id="u", tenant="t", groups=frozenset(), is_superuser=True)
    assert (old.may_author, old.may_administer, old.studio_enabled) == (True, False, True)
    assert legacy.EMPTY_SCOPE is EMPTY_SCOPE and legacy.SurfaceScope.EMPTY is EMPTY_SCOPE


def test_resolver_key_precedence():
    new, old = _Resolver("new"), _Resolver("old")
    assert get_scope_resolver({"scope_resolver": new, "ui_surfaces_scope_resolver": old}) is new
    assert get_scope_resolver({"ui_surfaces_scope_resolver": old}) is old
    assert isinstance(get_scope_resolver({}), SessionScopeResolver)
    assert has_installed_resolver({"ui_surfaces_scope_resolver": old}) and not has_installed_resolver({})
    assert has_installed_resolver({"scope_resolver": new})


_CASES = list(
    itertools.product(
        [None, "other", "t1"],  # record tenant
        ["private", "tenant", "groups", "bogus"],
        [False, True],  # superuser
        [False, True],  # may_administer
        [False, True],  # group overlap
    )
)


@pytest.mark.parametrize("rec_tenant,vis,su,adm,overlap", _CASES)
def test_scope_grants_matrix(rec_tenant, vis, su, adm, overlap):
    scope = RequestScope(
        user_id="u", tenant="t1", groups=frozenset({"g1"}), is_superuser=su, may_administer=adm
    )
    allowed = ["g1"] if overlap else ["g2"]
    got = scope_grants(tenant=rec_tenant, visibility=vis, allowed_groups=allowed, scope=scope)
    if rec_tenant != "t1":
        expected = False
    elif su or adm:
        expected = True
    else:
        expected = vis == "tenant" or (vis == "groups" and overlap)
    assert got is expected


def test_scope_grants_scope_without_tenant_never_matches():
    scope = RequestScope(user_id="u", tenant=None, groups=frozenset({"g"}), is_superuser=True, may_administer=True)
    assert not scope_grants(tenant="t", visibility="tenant", allowed_groups=[], scope=scope)
    assert not scope_grants(tenant=None, visibility="tenant", allowed_groups=[], scope=scope)


def test_tenants_defaults_to_tenant() -> None:
    """Legacy construction derives memberships only from a non-empty tenant."""
    assert RequestScope("u", "t1", frozenset()).tenants == frozenset({"t1"})
    assert RequestScope("u", None, frozenset()).tenants == frozenset()

    empty_tenant = RequestScope("u", "", frozenset())
    assert empty_tenant.tenant == ""
    assert empty_tenant.tenants == frozenset()


def test_tenants_always_contains_tenant() -> None:
    """An explicit membership set includes the non-empty write tenant."""
    scope = RequestScope(user_id="u", tenant="t1", groups=frozenset(), tenants={"t2"})

    assert scope.tenant == "t1"
    assert scope.tenants == frozenset({"t1", "t2"})


def test_tenants_normalized_and_validated() -> None:
    """Membership input becomes a frozenset and invalid elements fail closed."""
    members = ["t2", "", "t2"]
    original = members.copy()
    inputs = [
        members,
        ("t2", "", "t2"),
        {"t2", ""},
        (tenant for tenant in ["t2", "", "t2"]),
    ]

    for memberships in inputs:
        scope = RequestScope(user_id="u", tenant="t1", groups=frozenset(), tenants=memberships)
        assert scope.tenants == frozenset({"t1", "t2"})
    assert members == original

    invalid_memberships = ["t2", b"t2", ["t2", 1], ["t2", 0], ["t2", None]]
    for memberships in invalid_memberships:
        with pytest.raises(TypeError):
            RequestScope(user_id="u", tenant=None, groups=frozenset(), tenants=memberships)


def test_empty_scope_has_no_tenants() -> None:
    """The shared empty scope has no read memberships."""
    assert EMPTY_SCOPE.tenants == frozenset()


async def test_session_resolver_fills_tenants() -> None:
    """Session memberships expand while single-tenant resolution stays stable."""
    cases = [
        (["a"], "a", frozenset({"a"})),
        (["a", "b"], None, frozenset({"a", "b"})),
        ([""], "", frozenset()),
        (["", "a"], None, frozenset({"a"})),
        (["a", "a"], None, frozenset({"a"})),
        (("a", "b"), None, frozenset({"a", "b"})),
        (["a", 0, None, "b"], None, frozenset({"a", "b"})),
    ]

    for programs, expected_tenant, expected_tenants in cases:
        request = make_mocked_request("GET", "/")
        request["NAV_SESSION"] = SessionData(
            data={AUTH_SESSION_OBJECT: {"user_id": 1, "programs": programs, "groups": [], "superuser": False}}
        )

        scope = await SessionScopeResolver().resolve(request)

        assert scope.tenant == expected_tenant, f"programs={programs!r}"
        assert scope.tenants == expected_tenants, f"programs={programs!r}"

    for userinfo in ({"user_id": 1, "programs": {"a"}}, "invalid"):
        request = make_mocked_request("GET", "/")
        request["NAV_SESSION"] = SessionData(data={AUTH_SESSION_OBJECT: userinfo})

        scope = await SessionScopeResolver().resolve(request)

        assert scope.tenants == frozenset(), f"userinfo={userinfo!r}"

    scope = await SessionScopeResolver().resolve(make_mocked_request("GET", "/"))
    assert scope.tenants == frozenset()


def test_replace_scope_memberships() -> None:
    """Distinguish a changed active tenant from narrowed read membership."""
    original = RequestScope("user", "A", frozenset())
    for active in (None, "B"):
        retained = replace(original, tenant=active)
        narrowed = replace(original, tenant=active, tenants=frozenset())
        assert retained.tenants == (frozenset({"A", "B"}) if active == "B" else frozenset({"A"}))
        assert narrowed.tenants == (frozenset({"B"}) if active == "B" else frozenset())
        for tenant in ("A", "B"):
            for scope in (retained, narrowed):
                assert scope_grants_read(tenant=tenant, visibility="tenant", allowed_groups=[], scope=scope) is (
                    tenant in scope.tenants
                )
                assert scope_grants(tenant=tenant, visibility="tenant", allowed_groups=[], scope=scope) is (
                    tenant == active
                )


def test_scope_grants_read_matrix() -> None:
    """Membership is mandatory before privileges or visibility can grant."""
    cases = itertools.product(
        [None, "", "outside", "t1", "t2"],
        ["private", "tenant", "groups", "bogus"],
        [False, True],
        [False, True],
        [False, True],
    )

    for record_tenant, visibility, is_superuser, may_administer, group_overlap in cases:
        scope = RequestScope(
            user_id="u",
            tenant="t1",
            groups=frozenset({"g1"}),
            is_superuser=is_superuser,
            may_administer=may_administer,
            tenants={"t1", "t2"},
        )
        allowed_groups = ["g1"] if group_overlap else ["g2"]
        granted = scope_grants_read(
            tenant=record_tenant,
            visibility=visibility,
            allowed_groups=allowed_groups,
            scope=scope,
        )
        if record_tenant not in scope.tenants:
            expected = False
        elif is_superuser:
            expected = True
        elif may_administer and record_tenant == scope.tenant:
            expected = True
        else:
            expected = visibility == "tenant" or (visibility == "groups" and group_overlap)

        context = (
            f"tenant={record_tenant!r}, visibility={visibility!r}, superuser={is_superuser}, "
            f"administer={may_administer}, overlap={group_overlap}"
        )
        assert granted is expected, context

    empty_scope = RequestScope(user_id="u", tenant=None, groups=frozenset(), tenants=frozenset())
    assert not scope_grants_read(tenant="t1", visibility="tenant", allowed_groups=[], scope=empty_scope)


def test_scope_grants_read_administer_limited_to_single_tenant() -> None:
    """Administration does not extend to other members of the tenant set."""
    for scope_tenant in ("t1", None):
        scope = RequestScope(
            user_id="u",
            tenant=scope_tenant,
            groups=frozenset(),
            may_administer=True,
            tenants={"t1", "t2"},
        )
        for record_tenant, visibility in itertools.product(("t1", "t2"), ("private", "bogus")):
            granted = scope_grants_read(
                tenant=record_tenant,
                visibility=visibility,
                allowed_groups=[],
                scope=scope,
            )
            assert granted is (
                scope_tenant == "t1" and record_tenant == "t1"
            ), f"scope_tenant={scope_tenant!r}, record_tenant={record_tenant!r}, visibility={visibility!r}"


def test_scope_grants_unchanged_for_multi_program_scope() -> None:
    """The legacy rule still denies a scope without a single tenant."""
    for is_superuser, may_administer in itertools.product((False, True), repeat=2):
        scope = RequestScope(
            user_id="u",
            tenant=None,
            groups=frozenset({"g1"}),
            is_superuser=is_superuser,
            may_administer=may_administer,
            tenants={"t1", "t2"},
        )
        for visibility in ("private", "tenant", "groups", "bogus"):
            assert not scope_grants(tenant="t1", visibility=visibility, allowed_groups=["g1"], scope=scope)


def test_normalize_visibility():
    from parrot.handlers.models.ui_surfaces import SurfaceVisibility

    assert normalize_visibility(SurfaceVisibility.tenant) == "tenant"
    assert normalize_visibility("groups") == "groups"
    assert normalize_visibility("x") == "private"
    assert normalize_visibility(None) == "private"
