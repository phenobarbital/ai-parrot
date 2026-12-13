"""FEAT-999: authorization matrix, fail-closed errors and non-disclosing results."""

from unittest.mock import AsyncMock

import pytest

from parrot.auth.hierarchy import EmployeeHierarchyService, EmployeeRecord
from parrot.auth.permission import PermissionContext, UserSession
from parrot.auth.session_profile import (
    SessionProfile,
    SessionProfileResolver,
    _snapshot,
    bind_tool_caller,
    tool_caller,
)
from parrot.auth.userinfo import EmployeeProfile, UserInfoService
from parrot.tools.ambient_context import _ambient, bind_ambient_permission_context
from parrot.tools.employee_toolkit import AccessScope, EmployeeToolkit

EXPECTED_FORBIDDEN = {
    "status": "forbidden",
    "message": "Employee not found or not accessible",
}


@pytest.fixture(autouse=True)
def _reset_task_context() -> None:
    """Ensure every test starts and ends with clean ContextVars."""
    bind_tool_caller(None)
    _ambient.set(None)
    _snapshot.set(None)
    yield
    bind_tool_caller(None)
    _ambient.set(None)
    _snapshot.set(None)


def _pctx(user_id: str, roles: frozenset[str] = frozenset()) -> PermissionContext:
    return PermissionContext(session=UserSession(user_id=user_id, tenant_id="t1", roles=roles))


def _profile(
    user_id: str = "u-mgr",
    employee_id: str | None = "E_MGR",
    groups: list[str] | None = None,
    email: str | None = "mgr@example.com",
    display_name: str = "Manager One",
) -> EmployeeProfile:
    return EmployeeProfile(
        user_id=user_id,
        display_name=display_name,
        email=email,
        employee_id=employee_id,
        groups=list(groups or []),
    )


def _org_records() -> dict[str, EmployeeRecord]:
    return {
        "E_CEO": EmployeeRecord(
            employee_id="E_CEO",
            display_name="Chief Exec",
            email="ceo@example.com",
            department="EXEC",
            reports_to=None,
        ),
        "E_DIR": EmployeeRecord(
            employee_id="E_DIR",
            display_name="Director Eng",
            email="dir@example.com",
            department="ENG",
            reports_to="E_CEO",
        ),
        "E_MGR": EmployeeRecord(
            employee_id="E_MGR",
            display_name="Manager One",
            email="mgr@example.com",
            department="ENG",
            reports_to="E_DIR",
        ),
        "E_SUB1": EmployeeRecord(
            employee_id="E_SUB1",
            display_name="Sub One",
            email="sub1@example.com",
            department="ENG",
            reports_to="E_MGR",
        ),
        "E_SUB2": EmployeeRecord(
            employee_id="E_SUB2",
            display_name="Sub Two",
            email="sub2@example.com",
            department="ENG",
            reports_to="E_SUB1",
        ),
        "E_CROSS_SUB": EmployeeRecord(
            employee_id="E_CROSS_SUB",
            display_name="Cross Dept Sub",
            email="cross@example.com",
            department="OPS",
            reports_to="E_MGR",
        ),
        "E_PEER_ENG": EmployeeRecord(
            employee_id="E_PEER_ENG",
            display_name="Peer Eng",
            email="peer@example.com",
            department="ENG",
            reports_to="E_DIR",
        ),
        "E_OTHER_FIN": EmployeeRecord(
            employee_id="E_OTHER_FIN",
            display_name="Finance Person",
            email="fin@example.com",
            department="FIN",
            reports_to="E_CEO",
        ),
    }


def _make_fake_hierarchy(records: dict[str, EmployeeRecord] | None = None) -> AsyncMock:
    """Build an isolated EmployeeHierarchyService double backed by in-memory records."""
    data = dict(_org_records() if records is None else records)

    async def get_employee(eid: str) -> EmployeeRecord | None:
        return data.get(eid)

    async def get_superiors(eid: str, levels: int | None = None) -> list[EmployeeRecord]:
        result: list[EmployeeRecord] = []
        current = data.get(eid)
        limit = 50 if levels is None else levels
        depth = 0
        seen = {eid}
        while current and current.reports_to and depth < limit:
            mgr_id = current.reports_to
            if mgr_id in seen or mgr_id not in data:
                break
            seen.add(mgr_id)
            depth += 1
            mgr = data[mgr_id]
            result.append(mgr.model_copy(update={"level": depth}))
            current = mgr
        return result

    async def get_direct_reports(eid: str) -> list[EmployeeRecord]:
        return [
            rec.model_copy(update={"level": 1})
            for rec in data.values()
            if rec.reports_to == eid and rec.employee_id != eid
        ]

    async def get_subordinates(eid: str, depth: int | None = None) -> list[EmployeeRecord]:
        limit = 50 if depth is None else depth
        result: list[EmployeeRecord] = []
        frontier = [eid]
        seen = {eid}
        for level in range(1, limit + 1):
            next_frontier: list[str] = []
            for parent_id in frontier:
                for rec in data.values():
                    if rec.reports_to == parent_id and rec.employee_id not in seen:
                        seen.add(rec.employee_id)
                        result.append(rec.model_copy(update={"level": level}))
                        next_frontier.append(rec.employee_id)
            if not next_frontier:
                break
            frontier = next_frontier
        return result

    async def get_colleagues(eid: str) -> list[EmployeeRecord]:
        emp = data.get(eid)
        if emp is None or not emp.reports_to:
            return []
        return [rec for rec in data.values() if rec.reports_to == emp.reports_to and rec.employee_id != eid]

    async def is_manager(eid: str) -> bool:
        return any(rec.reports_to == eid and rec.employee_id != eid for rec in data.values())

    async def reports_to(eid: str, manager_id: str) -> bool:
        superiors = await get_superiors(eid, levels=None)
        return any(sup.employee_id == manager_id for sup in superiors)

    async def same_department(eid: str, other_id: str) -> bool:
        a = data.get(eid)
        b = data.get(other_id)
        if a is None or b is None or not a.department or not b.department:
            return False
        return a.department == b.department

    async def get_relationship(eid: str, other_id: str) -> dict:
        if eid == other_id:
            return {"relationship": "same_person", "level": None}
        for sup in await get_superiors(other_id, levels=None):
            if sup.employee_id == eid:
                return {"relationship": "manages", "level": sup.level}
        for sup in await get_superiors(eid, levels=None):
            if sup.employee_id == other_id:
                return {"relationship": "reports_to", "level": sup.level}
        a = data.get(eid)
        b = data.get(other_id)
        if a and b and a.reports_to and a.reports_to == b.reports_to:
            return {"relationship": "colleagues", "level": None}
        if a and b and a.department and a.department == b.department:
            return {"relationship": "same_department", "level": None}
        return {"relationship": "none", "level": None}

    hierarchy = AsyncMock(spec=EmployeeHierarchyService)
    hierarchy.get_employee = AsyncMock(side_effect=get_employee)
    hierarchy.get_superiors = AsyncMock(side_effect=get_superiors)
    hierarchy.get_direct_reports = AsyncMock(side_effect=get_direct_reports)
    hierarchy.get_subordinates = AsyncMock(side_effect=get_subordinates)
    hierarchy.get_colleagues = AsyncMock(side_effect=get_colleagues)
    hierarchy.is_manager = AsyncMock(side_effect=is_manager)
    hierarchy.reports_to = AsyncMock(side_effect=reports_to)
    hierarchy.same_department = AsyncMock(side_effect=same_department)
    hierarchy.get_relationship = AsyncMock(side_effect=get_relationship)
    return hierarchy


def _make_toolkit(
    *,
    profiles_by_uid: dict[str, EmployeeProfile | None] | None = None,
    profiles_by_email: dict[str, EmployeeProfile | None] | None = None,
    hierarchy: AsyncMock | None = None,
    scope_groups: dict[str, AccessScope] | None = None,
) -> tuple[EmployeeToolkit, AsyncMock, AsyncMock]:
    uid_map = dict(profiles_by_uid or {})
    email_map = {k.lower(): v for k, v in (profiles_by_email or {}).items()}

    userinfo = AsyncMock(spec=UserInfoService)
    userinfo.get_profile = AsyncMock(side_effect=lambda uid: uid_map.get(str(uid)))
    userinfo.get_profile_by_email = AsyncMock(side_effect=lambda email: email_map.get(email.strip().lower()))
    fake_hierarchy = hierarchy if hierarchy is not None else _make_fake_hierarchy()
    resolver = SessionProfileResolver(userinfo=userinfo, hierarchy=fake_hierarchy)
    toolkit = EmployeeToolkit(resolver=resolver, scope_groups=scope_groups)
    return toolkit, userinfo, fake_hierarchy


@pytest.mark.asyncio
async def test_employee_scope_resolution() -> None:
    """Verify default, unioned role/group, custom replacement, manager fallback, and fail-closed scope resolution."""
    toolkit, _, hierarchy = _make_toolkit()

    # Default mapping: superuser and admin in profile.groups -> ALL.
    su_caller = SessionProfile(user_id="1", profile=_profile("1", "E_SUB2", groups=["superuser"]))
    assert await toolkit._caller_scope(su_caller, _pctx("1")) is AccessScope.ALL

    admin_caller = SessionProfile(user_id="2", profile=_profile("2", "E_SUB2", groups=["admin"]))
    assert await toolkit._caller_scope(admin_caller, _pctx("2")) is AccessScope.ALL

    # Session roles union profile.groups: role alone grants ALL even with empty profile groups.
    role_admin = SessionProfile(user_id="3", profile=_profile("3", "E_SUB2", groups=[]))
    assert await toolkit._caller_scope(role_admin, _pctx("3", roles=frozenset({"admin"}))) is AccessScope.ALL

    # Manager without mapped group -> SUBORDINATES.
    mgr_caller = SessionProfile(user_id="4", profile=_profile("4", "E_MGR", groups=["staff"]))
    assert await toolkit._caller_scope(mgr_caller, _pctx("4")) is AccessScope.SUBORDINATES

    # Non-manager without mapped group -> SELF.
    plain_caller = SessionProfile(user_id="5", profile=_profile("5", "E_SUB2", groups=["staff"]))
    assert await toolkit._caller_scope(plain_caller, _pctx("5")) is AccessScope.SELF

    # Caller with missing employee_id skips is_manager and resolves to SELF.
    no_eid_caller = SessionProfile(user_id="6", profile=_profile("6", None, groups=["staff"]))
    hierarchy.is_manager.reset_mock()
    assert await toolkit._caller_scope(no_eid_caller, _pctx("6")) is AccessScope.SELF
    hierarchy.is_manager.assert_not_awaited()

    # Custom scope_groups replaces DEFAULT_SCOPE_GROUPS (admin is no longer ALL; hr gets DEPARTMENT).
    custom_map = {
        "hr": AccessScope.DEPARTMENT,
        "lead": AccessScope.SUBORDINATES,
        "exec_audit": AccessScope.ALL,
    }
    custom_toolkit, _, _ = _make_toolkit(scope_groups=custom_map)
    # Mutating caller's dict after construction does not affect toolkit.
    custom_map["staff"] = AccessScope.ALL
    assert await custom_toolkit._caller_scope(plain_caller, _pctx("5")) is AccessScope.SELF

    # DEFAULT_SCOPE_GROUPS and instance _scope_groups are immutable.
    with pytest.raises(TypeError):
        EmployeeToolkit.DEFAULT_SCOPE_GROUPS["x"] = AccessScope.ALL  # type: ignore[index]
    with pytest.raises(TypeError):
        custom_toolkit._scope_groups["x"] = AccessScope.ALL  # type: ignore[index]

    # Admin without manager status drops to SELF under replacement map.
    assert await custom_toolkit._caller_scope(admin_caller, _pctx("2")) is AccessScope.SELF

    # HR via profile group or session role resolves to DEPARTMENT.
    hr_caller = SessionProfile(user_id="7", profile=_profile("7", "E_SUB2", groups=["hr"]))
    assert await custom_toolkit._caller_scope(hr_caller, _pctx("7")) is AccessScope.DEPARTMENT
    role_hr = SessionProfile(user_id="8", profile=_profile("8", "E_SUB2", groups=[]))
    assert await custom_toolkit._caller_scope(role_hr, _pctx("8", roles=frozenset({"hr"}))) is AccessScope.DEPARTMENT

    # Widest scope wins across roles union profile.groups.
    multi_caller = SessionProfile(user_id="9", profile=_profile("9", "E_SUB2", groups=["lead"]))
    assert (
        await custom_toolkit._caller_scope(multi_caller, _pctx("9", roles=frozenset({"hr"}))) is AccessScope.DEPARTMENT
    )
    assert (
        await custom_toolkit._caller_scope(multi_caller, _pctx("9", roles=frozenset({"hr", "exec_audit"})))
        is AccessScope.ALL
    )

    # Empty replacement mapping disables default admin/superuser elevation, keeping manager fallback.
    empty_toolkit, _, _ = _make_toolkit(scope_groups={})
    assert await empty_toolkit._caller_scope(admin_caller, _pctx("2")) is AccessScope.SELF
    assert await empty_toolkit._caller_scope(mgr_caller, _pctx("4")) is AccessScope.SUBORDINATES

    # Backend failure in is_manager fails closed to SELF.
    failing_hierarchy = _make_fake_hierarchy()
    failing_hierarchy.is_manager = AsyncMock(side_effect=RuntimeError("pg down"))
    fail_toolkit, _, _ = _make_toolkit(hierarchy=failing_hierarchy)
    assert await fail_toolkit._caller_scope(mgr_caller, _pctx("4")) is AccessScope.SELF


@pytest.mark.asyncio
async def test_employee_authorize() -> None:
    """Verify full authorization matrix across every scope and fail-closed backend errors."""
    toolkit, _, _ = _make_toolkit()
    mgr = SessionProfile(user_id="mgr", profile=_profile("mgr", "E_MGR"))

    # SELF: only self allowed.
    assert await toolkit._authorize(mgr, AccessScope.SELF, "E_MGR") is True
    assert await toolkit._authorize(mgr, AccessScope.SELF, "E_SUB1") is False
    assert await toolkit._authorize(mgr, AccessScope.SELF, "E_PEER_ENG") is False
    assert await toolkit._authorize(mgr, AccessScope.SELF, "E_OTHER_FIN") is False
    assert await toolkit._authorize(mgr, AccessScope.SELF, "E_UNKNOWN") is False

    # SUBORDINATES: self + direct/indirect subordinates (even cross-dept); peers/superiors/unrelated/unknown denied.
    assert await toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_MGR") is True
    assert await toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_SUB1") is True
    assert await toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_SUB2") is True
    assert await toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_CROSS_SUB") is True
    assert await toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_DIR") is False
    assert await toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_PEER_ENG") is False
    assert await toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_OTHER_FIN") is False
    assert await toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_UNKNOWN") is False

    # DEPARTMENT: self + same department (ENG); different department (OPS/FIN/EXEC) and unknown denied.
    assert await toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_MGR") is True
    assert await toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_SUB1") is True
    assert await toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_PEER_ENG") is True
    assert await toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_DIR") is True
    assert await toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_CROSS_SUB") is False
    assert await toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_OTHER_FIN") is False
    assert await toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_CEO") is False
    assert await toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_UNKNOWN") is False

    # ALL: allows any non-blank target id (existence is verified separately via get_employee).
    assert await toolkit._authorize(mgr, AccessScope.ALL, "E_MGR") is True
    assert await toolkit._authorize(mgr, AccessScope.ALL, "E_OTHER_FIN") is True
    assert await toolkit._authorize(mgr, AccessScope.ALL, "") is False
    assert await toolkit._authorize(mgr, AccessScope.ALL, "   ") is False

    # Missing caller employee_id: denied for SELF/SUBORDINATES/DEPARTMENT, allowed for ALL.
    no_eid = SessionProfile(user_id="noeid", profile=_profile("noeid", None))
    assert await toolkit._authorize(no_eid, AccessScope.SELF, "E_MGR") is False
    assert await toolkit._authorize(no_eid, AccessScope.SUBORDINATES, "E_MGR") is False
    assert await toolkit._authorize(no_eid, AccessScope.DEPARTMENT, "E_MGR") is False
    assert await toolkit._authorize(no_eid, AccessScope.ALL, "E_MGR") is True

    # Backend failures in reports_to and same_department deny (fail closed).
    failing_h = _make_fake_hierarchy()
    failing_h.reports_to = AsyncMock(side_effect=RuntimeError("db timeout"))
    failing_h.same_department = AsyncMock(side_effect=RuntimeError("db timeout"))
    fail_toolkit, _, _ = _make_toolkit(hierarchy=failing_h)
    assert await fail_toolkit._authorize(mgr, AccessScope.SUBORDINATES, "E_SUB1") is False
    assert await fail_toolkit._authorize(mgr, AccessScope.DEPARTMENT, "E_PEER_ENG") is False


@pytest.mark.asyncio
async def test_employee_forbidden_hides_existence() -> None:
    """Unknown and out-of-scope targets return the exact same forbidden payload across all scopes and tools."""
    profiles = {
        "u-self": _profile("u-self", "E_SUB2", groups=["staff"]),
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-hr": _profile("u-hr", "E_MGR", groups=["hr"]),
        "u-admin": _profile("u-admin", "E_SUB2", groups=["admin"]),
    }
    toolkit, _, _ = _make_toolkit(
        profiles_by_uid=profiles,
        scope_groups={"admin": AccessScope.ALL, "hr": AccessScope.DEPARTMENT},
    )

    # SELF: out-of-scope existing vs unknown produce byte-identical forbidden dicts.
    bind_tool_caller(_pctx("u-self"))
    out_of_scope = await toolkit.get_info("E_OTHER_FIN")
    unknown = await toolkit.get_info("E_DOES_NOT_EXIST")
    assert out_of_scope == EXPECTED_FORBIDDEN
    assert unknown == EXPECTED_FORBIDDEN
    assert out_of_scope == unknown

    # SUBORDINATES: out-of-scope existing vs unknown identical.
    bind_tool_caller(_pctx("u-mgr"))
    assert await toolkit.get_info("E_OTHER_FIN") == EXPECTED_FORBIDDEN
    assert await toolkit.get_info("E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN
    assert await toolkit.get_managers("E_OTHER_FIN") == EXPECTED_FORBIDDEN
    assert await toolkit.get_colleagues("E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN
    assert await toolkit.get_reports("E_OTHER_FIN") == EXPECTED_FORBIDDEN

    # DEPARTMENT: different-dept existing vs unknown identical.
    bind_tool_caller(_pctx("u-hr"))
    assert await toolkit.get_info("E_OTHER_FIN") == EXPECTED_FORBIDDEN
    assert await toolkit.get_info("E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN

    # ALL: unknown target still returns the exact same forbidden payload on every tool.
    bind_tool_caller(_pctx("u-admin"))
    assert await toolkit.get_info("E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN
    assert await toolkit.get_managers("E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN
    assert await toolkit.get_colleagues("E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN
    assert await toolkit.get_reports("E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_DOES_NOT_EXIST", "E_SUB1") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_SUB1", "E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_DOES_NOT_EXIST", "E_DOES_NOT_EXIST") == EXPECTED_FORBIDDEN

    # Blank target returns exact forbidden.
    assert await toolkit.get_info("   ") == EXPECTED_FORBIDDEN


@pytest.mark.asyncio
async def test_employee_email_resolution() -> None:
    """Emails containing '@' resolve through UserInfoService.get_profile_by_email to employee_id."""
    profiles = {
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-admin": _profile("u-admin", "E_SUB2", groups=["admin"]),
    }
    emails = {
        "sub1@example.com": _profile("u-sub1", "E_SUB1", email="sub1@example.com"),
        "fin@example.com": _profile("u-fin", "E_OTHER_FIN", email="fin@example.com"),
        "noeid@example.com": _profile("u-noeid", None, email="noeid@example.com"),
        "ambiguous@example.com": None,  # get_profile_by_email returns None on ambiguity
    }
    toolkit, userinfo, _ = _make_toolkit(profiles_by_uid=profiles, profiles_by_email=emails)

    # Manager looking up subordinate by email succeeds.
    bind_tool_caller(_pctx("u-mgr"))
    res = await toolkit.get_info("sub1@example.com")
    assert res["status"] == "ok"
    assert res["employee"]["employee_id"] == "E_SUB1"
    userinfo.get_profile_by_email.assert_awaited_with("sub1@example.com")

    # Plain employee_id does NOT invoke get_profile_by_email.
    userinfo.get_profile_by_email.reset_mock()
    res_id = await toolkit.get_info("E_SUB1")
    assert res_id["status"] == "ok"
    userinfo.get_profile_by_email.assert_not_awaited()

    # Out-of-scope email target returns exact forbidden.
    assert await toolkit.get_info("fin@example.com") == EXPECTED_FORBIDDEN

    # Missing, ambiguous, and employee_id-less emails all return exact forbidden even for admin.
    bind_tool_caller(_pctx("u-admin"))
    assert await toolkit.get_info("missing@example.com") == EXPECTED_FORBIDDEN
    assert await toolkit.get_info("ambiguous@example.com") == EXPECTED_FORBIDDEN
    assert await toolkit.get_info("noeid@example.com") == EXPECTED_FORBIDDEN

    # Backend error in get_profile_by_email fails closed with exact forbidden (no raw exception).
    userinfo.get_profile_by_email = AsyncMock(side_effect=RuntimeError("vw_users error"))
    assert await toolkit.get_info("sub1@example.com") == EXPECTED_FORBIDDEN


@pytest.mark.asyncio
async def test_employee_relationship_both_visible() -> None:
    """get_relationship requires both operands to be visible regardless of operand ordering."""
    profiles = {
        "u-self": _profile("u-self", "E_SUB2", groups=["staff"]),
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-hr": _profile("u-hr", "E_MGR", groups=["hr"]),
        "u-admin": _profile("u-admin", "E_SUB2", groups=["admin"]),
    }
    emails = {
        "sub1@example.com": _profile("u-sub1", "E_SUB1", email="sub1@example.com"),
        "sub2@example.com": _profile("u-sub2", "E_SUB2", email="sub2@example.com"),
    }
    toolkit, _, _ = _make_toolkit(
        profiles_by_uid=profiles,
        profiles_by_email=emails,
        scope_groups={"admin": AccessScope.ALL, "hr": AccessScope.DEPARTMENT},
    )

    # Manager (SUBORDINATES) can query relationship between two visible subordinates (even by email).
    bind_tool_caller(_pctx("u-mgr"))
    ok = await toolkit.get_relationship("sub1@example.com", "sub2@example.com")
    assert ok == {
        "status": "ok",
        "employee_id": "E_SUB1",
        "other_employee_id": "E_SUB2",
        "relationship": "manages",
        "level": 1,
    }

    # Both operand orderings deny when one side is out of scope (E_DIR is above E_MGR).
    assert await toolkit.get_relationship("E_SUB1", "E_DIR") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_DIR", "E_SUB1") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_MGR", "E_OTHER_FIN") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_OTHER_FIN", "E_MGR") == EXPECTED_FORBIDDEN

    # Both operand orderings deny when one side is unknown.
    assert await toolkit.get_relationship("E_MGR", "E_UNKNOWN") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_UNKNOWN", "E_MGR") == EXPECTED_FORBIDDEN

    # SELF scope: self vs self succeeds; self vs anyone else denied in both orders.
    bind_tool_caller(_pctx("u-self"))
    same = await toolkit.get_relationship("E_SUB2", "E_SUB2")
    assert same["status"] == "ok"
    assert same["relationship"] == "same_person"
    assert await toolkit.get_relationship("E_SUB2", "E_SUB1") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_SUB1", "E_SUB2") == EXPECTED_FORBIDDEN

    # DEPARTMENT (ENG): ENG vs ENG succeeds; ENG vs OPS denied in both orders.
    bind_tool_caller(_pctx("u-hr"))
    dept_ok = await toolkit.get_relationship("E_MGR", "E_PEER_ENG")
    assert dept_ok["status"] == "ok"
    assert dept_ok["relationship"] == "colleagues"
    assert await toolkit.get_relationship("E_MGR", "E_CROSS_SUB") == EXPECTED_FORBIDDEN
    assert await toolkit.get_relationship("E_CROSS_SUB", "E_MGR") == EXPECTED_FORBIDDEN

    # ALL: any two existing employees succeed.
    bind_tool_caller(_pctx("u-admin"))
    all_ok = await toolkit.get_relationship("E_SUB2", "E_CEO")
    assert all_ok["status"] == "ok"
    assert all_ok["relationship"] == "reports_to"
    assert all_ok["level"] == 4


@pytest.mark.asyncio
async def test_traversal_filters_out_of_scope_rows() -> None:
    """Choosing a visible root cannot bypass caller scope on managers, colleagues, or reports."""
    profiles = {
        "u-self": _profile("u-self", "E_PEER_ENG", groups=["staff"]),
        "u-self-restricted": _profile("u-self-restricted", "E_SUB1", groups=["restricted"]),
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-hr": _profile("u-hr", "E_MGR", groups=["hr"]),
    }
    toolkit, _, _ = _make_toolkit(
        profiles_by_uid=profiles,
        scope_groups={"hr": AccessScope.DEPARTMENT, "restricted": AccessScope.SELF},
    )

    # SELF (plain non-manager): querying own managers and colleagues exposes NO other employees.
    bind_tool_caller(_pctx("u-self"))
    self_mgrs = await toolkit.get_managers("E_PEER_ENG", levels=3)
    assert self_mgrs == {
        "status": "ok",
        "employee_id": "E_PEER_ENG",
        "managers": [],
        "count": 0,
        "truncated": False,
        "message": "No managers visible within your access scope.",
    }
    self_cols = await toolkit.get_colleagues("E_PEER_ENG")
    assert self_cols["status"] == "ok"
    assert self_cols["colleagues"] == []

    # Explicit SELF scope on a node with reports: traversal still filters out E_SUB2.
    bind_tool_caller(_pctx("u-self-restricted"))
    self_reps = await toolkit.get_reports("E_SUB1", depth=2)
    assert self_reps["status"] == "ok"
    assert self_reps["reports"] == []

    # SUBORDINATES: manager querying E_SUB2's upward chain sees E_SUB1 and self (E_MGR), NOT E_DIR or E_CEO.
    bind_tool_caller(_pctx("u-mgr"))
    sub_mgrs = await toolkit.get_managers("E_SUB2", levels=None)
    assert sub_mgrs["status"] == "ok"
    assert [m["employee_id"] for m in sub_mgrs["managers"]] == ["E_SUB1", "E_MGR"]

    # SUBORDINATES: manager querying colleagues of E_SUB1 sees E_CROSS_SUB (also reports to E_MGR).
    sub_cols = await toolkit.get_colleagues("E_SUB1")
    assert sub_cols["status"] == "ok"
    assert [c["employee_id"] for c in sub_cols["colleagues"]] == ["E_CROSS_SUB"]

    # SUBORDINATES: manager querying colleagues of self (E_MGR) cannot see peer E_PEER_ENG.
    mgr_cols = await toolkit.get_colleagues("E_MGR")
    assert mgr_cols["status"] == "ok"
    assert mgr_cols["colleagues"] == []

    # DEPARTMENT (ENG): querying E_MGR's reports excludes E_CROSS_SUB (OPS).
    bind_tool_caller(_pctx("u-hr"))
    dept_reps = await toolkit.get_reports("E_MGR", depth=2)
    assert dept_reps["status"] == "ok"
    assert {r["employee_id"] for r in dept_reps["reports"]} == {"E_SUB1", "E_SUB2"}

    # DEPARTMENT (ENG): querying E_MGR's managers sees E_DIR (ENG) but NOT E_CEO (EXEC).
    dept_mgrs = await toolkit.get_managers("E_MGR", levels=2)
    assert dept_mgrs["status"] == "ok"
    assert [m["employee_id"] for m in dept_mgrs["managers"]] == ["E_DIR"]

    # DEPARTMENT (ENG): querying E_SUB1's colleagues filters out E_CROSS_SUB (OPS).
    dept_cols = await toolkit.get_colleagues("E_SUB1")
    assert dept_cols["status"] == "ok"
    assert dept_cols["colleagues"] == []


@pytest.mark.asyncio
async def test_visibility_predicate_matches_authorize() -> None:
    """The per-call predicate admits exactly the rows the per-row _authorize oracle admits (AC2)."""
    profiles = {
        "u-self": _profile("u-self", "E_PEER_ENG", groups=["staff"]),
        "u-self-restricted": _profile("u-self-restricted", "E_SUB1", groups=["restricted"]),
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-hr": _profile("u-hr", "E_MGR", groups=["hr"]),
        "u-admin": _profile("u-admin", "E_SUB2", groups=["admin"]),
    }
    toolkit, _, hierarchy = _make_toolkit(
        profiles_by_uid=profiles,
        scope_groups={"hr": AccessScope.DEPARTMENT, "restricted": AccessScope.SELF, "admin": AccessScope.ALL},
    )
    org = _org_records()

    async def _oracle(
        caller: SessionProfile,
        scope: AccessScope,
        rows: list[EmployeeRecord],
    ) -> tuple[list[dict], bool]:
        visible: list[dict] = []
        truncated = False
        for row in rows:
            if not await toolkit._authorize(caller, scope, row.employee_id):
                continue
            if len(visible) >= EmployeeToolkit.MAX_RESULTS:
                truncated = True
                break
            visible.append(row.model_dump(mode="json"))
        return visible, truncated

    for uid in profiles:
        bind_tool_caller(_pctx(uid))
        caller, pctx, error = await toolkit._resolve_caller()
        assert error is None and caller is not None
        scope = await toolkit._caller_scope(caller, pctx)
        for root_id in org:
            for rows in (
                await hierarchy.get_superiors(root_id, levels=None),
                await hierarchy.get_colleagues(root_id),
                await hierarchy.get_subordinates(root_id, depth=None),
            ):
                actual = await toolkit._filter_and_cap(caller, scope, rows)
                expected = await _oracle(caller, scope, rows)
                assert actual == expected, f"caller={uid} scope={scope} root={root_id}"


@pytest.mark.asyncio
async def test_filter_and_cap_makes_bounded_hierarchy_calls() -> None:
    """SUBORDINATES and DEPARTMENT traversals make one visibility lookup, never one per row (AC1)."""
    records = _org_records()
    for idx in range(30):
        eid = f"E_EXTRA_{idx:03d}"
        records[eid] = EmployeeRecord(
            employee_id=eid,
            display_name=f"Extra {idx}",
            department="ENG",
            reports_to="E_MGR",
        )
    profiles = {
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-hr": _profile("u-hr", "E_MGR", groups=["hr"]),
    }
    toolkit, _, hierarchy = _make_toolkit(
        profiles_by_uid=profiles,
        hierarchy=_make_fake_hierarchy(records),
        scope_groups={"hr": AccessScope.DEPARTMENT},
    )
    rows = await hierarchy.get_subordinates("E_MGR", depth=None)
    assert len(rows) >= 30

    # SUBORDINATES: exactly one get_subordinates call, reports_to never awaited.
    bind_tool_caller(_pctx("u-mgr"))
    caller, pctx, error = await toolkit._resolve_caller()
    assert error is None and caller is not None
    scope = await toolkit._caller_scope(caller, pctx)
    assert scope is AccessScope.SUBORDINATES
    hierarchy.reset_mock()
    visible, truncated = await toolkit._filter_and_cap(caller, scope, rows)
    assert hierarchy.get_subordinates.await_count == 1
    hierarchy.get_subordinates.assert_awaited_once_with("E_MGR", depth=None)
    assert hierarchy.reports_to.await_count == 0
    assert hierarchy.same_department.await_count == 0
    assert truncated is False
    assert {row["employee_id"] for row in visible} == {"E_SUB1", "E_SUB2", "E_CROSS_SUB"} | {
        f"E_EXTRA_{idx:03d}" for idx in range(30)
    }

    # DEPARTMENT: exactly one get_employee call, same_department never awaited.
    bind_tool_caller(_pctx("u-hr"))
    caller, pctx, error = await toolkit._resolve_caller()
    assert error is None and caller is not None
    scope = await toolkit._caller_scope(caller, pctx)
    assert scope is AccessScope.DEPARTMENT
    hierarchy.reset_mock()
    visible, truncated = await toolkit._filter_and_cap(caller, scope, rows)
    assert hierarchy.get_employee.await_count == 1
    hierarchy.get_employee.assert_awaited_once_with("E_MGR")
    assert hierarchy.same_department.await_count == 0
    assert hierarchy.reports_to.await_count == 0
    assert hierarchy.get_subordinates.await_count == 0
    assert truncated is False
    assert {row["employee_id"] for row in visible} == {"E_SUB1", "E_SUB2"} | {f"E_EXTRA_{idx:03d}" for idx in range(30)}


@pytest.mark.asyncio
async def test_filter_and_cap_empty_records_makes_no_call() -> None:
    """Empty records return ([], False) without touching the hierarchy (AC4)."""
    profiles = {
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-hr": _profile("u-hr", "E_MGR", groups=["hr"]),
    }
    toolkit, _, hierarchy = _make_toolkit(
        profiles_by_uid=profiles,
        scope_groups={"hr": AccessScope.DEPARTMENT},
    )

    for uid, expected_scope in (("u-mgr", AccessScope.SUBORDINATES), ("u-hr", AccessScope.DEPARTMENT)):
        bind_tool_caller(_pctx(uid))
        caller, pctx, error = await toolkit._resolve_caller()
        assert error is None and caller is not None
        scope = await toolkit._caller_scope(caller, pctx)
        assert scope is expected_scope
        hierarchy.reset_mock()
        assert await toolkit._filter_and_cap(caller, scope, []) == ([], False)
        assert hierarchy.get_subordinates.await_count == 0
        assert hierarchy.get_employee.await_count == 0
        assert hierarchy.reports_to.await_count == 0
        assert hierarchy.same_department.await_count == 0


@pytest.mark.asyncio
async def test_visibility_backend_error_fails_closed(caplog: pytest.LogCaptureFixture) -> None:
    """A failing visibility lookup admits only the caller's own row and logs a warning (AC3)."""
    profiles = {
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-hr": _profile("u-hr", "E_MGR", groups=["hr"]),
    }

    # SUBORDINATES: get_subordinates raising on the visibility call leaves only the caller's own row.
    toolkit, _, hierarchy = _make_toolkit(profiles_by_uid=profiles, scope_groups={"hr": AccessScope.DEPARTMENT})
    bind_tool_caller(_pctx("u-mgr"))
    hierarchy.get_subordinates = AsyncMock(side_effect=RuntimeError("pg down"))
    with caplog.at_level("WARNING"):
        result = await toolkit.get_managers("E_SUB2", levels=None)
    assert result["status"] == "ok"
    assert [m["employee_id"] for m in result["managers"]] == ["E_MGR"]
    assert any(record.levelname == "WARNING" and "get_subordinates" in record.getMessage() for record in caplog.records)

    # DEPARTMENT: get_employee raising on the visibility call (second call) leaves only the caller's own row.
    toolkit, _, hierarchy = _make_toolkit(profiles_by_uid=profiles, scope_groups={"hr": AccessScope.DEPARTMENT})
    bind_tool_caller(_pctx("u-hr"))
    real_get_employee = hierarchy.get_employee.side_effect
    calls = 0

    async def _fail_second_get_employee(eid: str) -> EmployeeRecord | None:
        nonlocal calls
        calls += 1
        if calls == 1:
            return await real_get_employee(eid)
        raise RuntimeError("pg down")

    hierarchy.get_employee = AsyncMock(side_effect=_fail_second_get_employee)
    caplog.clear()
    with caplog.at_level("WARNING"):
        result = await toolkit.get_managers("E_SUB2", levels=None)
    assert result["status"] == "ok"
    assert [m["employee_id"] for m in result["managers"]] == ["E_MGR"]
    assert any(record.levelname == "WARNING" and "get_employee" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_empty_traversal_carries_fixed_message() -> None:
    """Empty traversal lists carry a fixed message that does not depend on hidden rows (AC5)."""
    profiles = {
        "u-self": _profile("u-self", "E_PEER_ENG", groups=["staff"]),
        "u-mgr": _profile("u-mgr", "E_MGR", groups=["staff"]),
        "u-admin": _profile("u-admin", "E_SUB2", groups=["admin"]),
    }
    toolkit, _, _ = _make_toolkit(
        profiles_by_uid=profiles,
        scope_groups={"admin": AccessScope.ALL},
    )

    # (1) Hidden rows: SELF-scope caller's managers of E_PEER_ENG are all out of scope.
    bind_tool_caller(_pctx("u-self"))
    hidden = await toolkit.get_managers("E_PEER_ENG", levels=3)
    assert hidden["status"] == "ok"
    assert hidden["managers"] == []
    assert hidden["message"] == "No managers visible within your access scope."

    # (2) Genuinely none: ALL-scope caller asking for E_CEO's managers (E_CEO has none).
    bind_tool_caller(_pctx("u-admin"))
    genuinely_none = await toolkit.get_managers("E_CEO")
    assert genuinely_none["status"] == "ok"
    assert genuinely_none["managers"] == []
    assert genuinely_none["message"] == "No managers visible within your access scope."

    # The message is identical whether rows were hidden or none existed.
    assert hidden["message"] == genuinely_none["message"]

    # (3) Colleagues and reports variants carry their own fixed message.
    bind_tool_caller(_pctx("u-self"))
    cols = await toolkit.get_colleagues("E_PEER_ENG")
    assert cols["status"] == "ok"
    assert cols["colleagues"] == []
    assert cols["message"] == "No colleagues visible within your access scope."

    bind_tool_caller(_pctx("u-admin"))
    reps = await toolkit.get_reports("E_SUB2", depth=2)
    assert reps["status"] == "ok"
    assert reps["reports"] == []
    assert reps["message"] == "No reports visible within your access scope."

    # (4) A non-empty list has no "message" key.
    bind_tool_caller(_pctx("u-mgr"))
    non_empty = await toolkit.get_colleagues("E_SUB1")
    assert non_empty["status"] == "ok"
    assert non_empty["colleagues"] != []
    assert "message" not in non_empty


@pytest.mark.asyncio
async def test_list_truncation_and_no_out_of_scope_truncation_leak() -> None:
    """Lists cap at MAX_RESULTS (200) with truncated=True, and hidden rows never flip truncated."""
    records = {
        "E_MGR": EmployeeRecord(employee_id="E_MGR", display_name="Mgr", department="ENG"),
    }
    for idx in range(205):
        eid = f"E_ENG_{idx:03d}"
        records[eid] = EmployeeRecord(
            employee_id=eid,
            display_name=f"Eng {idx}",
            department="ENG",
            reports_to="E_MGR",
        )
    profiles = {
        "u-admin": _profile("u-admin", "E_MGR", groups=["admin"]),
        "u-hr": _profile("u-hr", "E_MGR", groups=["hr"]),
    }
    toolkit, _, _ = _make_toolkit(
        profiles_by_uid=profiles,
        hierarchy=_make_fake_hierarchy(records),
        scope_groups={"admin": AccessScope.ALL, "hr": AccessScope.DEPARTMENT},
    )

    bind_tool_caller(_pctx("u-admin"))
    res = await toolkit.get_reports("E_MGR", depth=1)
    assert res["status"] == "ok"
    assert res["count"] == EmployeeToolkit.MAX_RESULTS == 200
    assert len(res["reports"]) == 200
    assert res["truncated"] is True

    # 3 visible ENG reports + 220 hidden OPS reports -> count=3, truncated=False.
    mixed_records = {
        "E_MGR": EmployeeRecord(employee_id="E_MGR", display_name="Mgr", department="ENG"),
    }
    for idx in range(220):
        mixed_records[f"E_OPS_{idx:03d}"] = EmployeeRecord(
            employee_id=f"E_OPS_{idx:03d}",
            display_name=f"Ops {idx}",
            department="OPS",
            reports_to="E_MGR",
        )
    for idx in range(3):
        mixed_records[f"E_VIS_{idx}"] = EmployeeRecord(
            employee_id=f"E_VIS_{idx}",
            display_name=f"Vis {idx}",
            department="ENG",
            reports_to="E_MGR",
        )
    mixed_toolkit, _, _ = _make_toolkit(
        profiles_by_uid=profiles,
        hierarchy=_make_fake_hierarchy(mixed_records),
        scope_groups={"hr": AccessScope.DEPARTMENT},
    )
    bind_tool_caller(_pctx("u-hr"))
    mixed_res = await mixed_toolkit.get_reports("E_MGR", depth=1)
    assert mixed_res["status"] == "ok"
    assert mixed_res["count"] == 3
    assert mixed_res["truncated"] is False


@pytest.mark.asyncio
async def test_bounds_validation_and_traversal_dispatch() -> None:
    """Invalid levels/depth return status=invalid; depth=1 uses direct reports, depth>1/None uses subordinates."""
    profiles = {"u-admin": _profile("u-admin", "E_MGR", groups=["admin"])}
    toolkit, _, hierarchy = _make_toolkit(profiles_by_uid=profiles)
    bind_tool_caller(_pctx("u-admin"))

    for bad in (0, -1, -5, True, False):
        m_res = await toolkit.get_managers("E_SUB2", levels=bad)
        assert m_res["status"] == "invalid"
        r_res = await toolkit.get_reports("E_MGR", depth=bad)
        assert r_res["status"] == "invalid"

    # depth=1 -> get_direct_reports; depth=2 / depth=None -> get_subordinates.
    await toolkit.get_reports("E_MGR", depth=1)
    hierarchy.get_direct_reports.assert_awaited_once_with("E_MGR")
    hierarchy.get_subordinates.assert_not_awaited()

    await toolkit.get_reports("E_MGR", depth=2)
    hierarchy.get_subordinates.assert_awaited_with("E_MGR", depth=2)

    await toolkit.get_reports("E_MGR", depth=None)
    hierarchy.get_subordinates.assert_awaited_with("E_MGR", depth=None)

    await toolkit.get_managers("E_SUB2", levels=None)
    hierarchy.get_superiors.assert_awaited_with("E_SUB2", levels=None)


@pytest.mark.asyncio
async def test_missing_caller_missing_profile_missing_eid_and_backend_errors() -> None:
    """Unauthenticated, missing-profile, missing-employee_id, and backend-error paths never raise."""
    profiles = {
        "u-missing": None,
        "u-noeid-staff": _profile("u-noeid-staff", None, groups=["staff"]),
        "u-noeid-admin": _profile("u-noeid-admin", None, groups=["admin"]),
        "u-admin": _profile("u-admin", "E_MGR", groups=["admin"]),
    }
    toolkit, _, _ = _make_toolkit(profiles_by_uid=profiles)

    # No session identity -> unavailable across all 5 tools.
    expected_no_user = {"status": "unavailable", "message": "No session user identified"}
    assert await toolkit.get_info("E_MGR") == expected_no_user
    assert await toolkit.get_managers("E_MGR") == expected_no_user
    assert await toolkit.get_colleagues("E_MGR") == expected_no_user
    assert await toolkit.get_reports("E_MGR") == expected_no_user
    assert await toolkit.get_relationship("E_MGR", "E_SUB1") == expected_no_user

    # Identity present, profile missing -> unavailable across all 5 tools.
    bind_tool_caller(_pctx("u-missing"))
    expected_no_profile = {"status": "unavailable", "message": "Profile not found"}
    assert await toolkit.get_info("E_MGR") == expected_no_profile
    assert await toolkit.get_managers("E_MGR") == expected_no_profile
    assert await toolkit.get_colleagues("E_MGR") == expected_no_profile
    assert await toolkit.get_reports("E_MGR") == expected_no_profile
    assert await toolkit.get_relationship("E_MGR", "E_SUB1") == expected_no_profile

    # Missing caller employee_id: plain staff denied; admin (ALL) allowed.
    bind_tool_caller(_pctx("u-noeid-staff"))
    assert await toolkit.get_info("E_MGR") == EXPECTED_FORBIDDEN
    bind_tool_caller(_pctx("u-noeid-admin"))
    admin_res = await toolkit.get_info("E_MGR")
    assert admin_res["status"] == "ok"
    assert admin_res["employee"]["employee_id"] == "E_MGR"

    # Ambient permission context is honored when tool_caller() is None, including its roles.
    bind_tool_caller(None)
    bind_ambient_permission_context(_pctx("u-noeid-staff", roles=frozenset({"admin"})))
    ambient_res = await toolkit.get_info("E_MGR")
    assert ambient_res["status"] == "ok"
    assert ambient_res["employee"]["employee_id"] == "E_MGR"
    _ambient.set(None)

    # Backend failures during traversal/lookup never propagate raw exceptions.
    broken = _make_fake_hierarchy()
    broken.get_superiors = AsyncMock(side_effect=RuntimeError("boom superiors"))
    broken.get_colleagues = AsyncMock(side_effect=RuntimeError("boom colleagues"))
    broken.get_direct_reports = AsyncMock(side_effect=RuntimeError("boom reports"))
    broken.get_relationship = AsyncMock(side_effect=RuntimeError("boom rel"))
    broken_toolkit, _, _ = _make_toolkit(profiles_by_uid=profiles, hierarchy=broken)
    bind_tool_caller(_pctx("u-admin"))

    expected_hier_err = {"status": "unavailable", "message": "Hierarchy not available"}
    assert await broken_toolkit.get_managers("E_SUB1") == expected_hier_err
    assert await broken_toolkit.get_colleagues("E_SUB1") == expected_hier_err
    assert await broken_toolkit.get_reports("E_MGR") == expected_hier_err
    assert await broken_toolkit.get_relationship("E_MGR", "E_SUB1") == expected_hier_err

    broken.get_employee = AsyncMock(side_effect=RuntimeError("boom emp"))
    assert await broken_toolkit.get_info("E_MGR") == expected_hier_err


@pytest.mark.asyncio
async def test_generated_tool_names_and_pre_execute_binding() -> None:
    """Toolkit generates the exact 5 employee_* tools and binds/clears _permission_context in _pre_execute."""
    profiles = {"u-admin": _profile("u-admin", "E_MGR", groups=["admin"])}
    toolkit, _, _ = _make_toolkit(profiles_by_uid=profiles)

    tools = {tool.name: tool for tool in toolkit.get_tools()}
    assert set(tools.keys()) == {
        "employee_get_info",
        "employee_get_managers",
        "employee_get_colleagues",
        "employee_get_reports",
        "employee_get_relationship",
    }

    # Execute through ToolkitTool.execute with _permission_context.
    pctx = _pctx("u-admin")
    result = await tools["employee_get_info"].execute(employee="E_OTHER_FIN", _permission_context=pctx)
    assert result.success is True
    assert result.result["status"] == "ok"
    assert result.result["employee"]["employee_id"] == "E_OTHER_FIN"
    assert tool_caller() is pctx

    # Subsequent execution with _permission_context=None clears the task-local caller.
    cleared = await tools["employee_get_info"].execute(employee="E_OTHER_FIN", _permission_context=None)
    assert tool_caller() is None
    assert cleared.result == {"status": "unavailable", "message": "No session user identified"}
