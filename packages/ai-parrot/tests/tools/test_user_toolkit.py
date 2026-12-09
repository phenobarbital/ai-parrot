"""FEAT-999: self scope, reuse, errors, truncation and generated tool schemas."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from parrot.auth.permission import PermissionContext, UserSession
from parrot.auth.session_profile import SessionProfileResolver, bind_tool_caller
from parrot.auth.userinfo import EmployeeProfile
from parrot.tools.user_toolkit import UserToolkit


def _permission_context(user_id: str) -> PermissionContext:
    """Build an isolated trusted caller for a test."""
    return PermissionContext(session=UserSession(user_id=user_id, tenant_id="tenant", roles=frozenset()))


def _profile(user_id: str, employee_id: str | None = "E100") -> EmployeeProfile:
    """Build a minimal employee profile for a test caller."""
    return EmployeeProfile(
        user_id=user_id,
        display_name=f"User {user_id}",
        email=f"{user_id}@example.com",
        employee_id=employee_id,
    )


def _record(employee_id: str, *, level: int = 0) -> EmployeeProfile:
    """Build a JSON-serializable hierarchy record stand-in."""
    return EmployeeProfile(user_id=employee_id, display_name=employee_id, employee_id=employee_id, job_code=str(level))


def _resolver(profile: EmployeeProfile | None) -> tuple[SessionProfileResolver, AsyncMock, AsyncMock]:
    """Build a resolver with isolated async backend doubles."""
    userinfo = AsyncMock()
    hierarchy = AsyncMock()
    userinfo.get_profile.return_value = profile
    return SessionProfileResolver(userinfo=userinfo, hierarchy=hierarchy), userinfo, hierarchy


@pytest.mark.asyncio
async def test_user_toolkit_no_session() -> None:
    """Every tool returns the exact no-session result when no caller is bound."""
    resolver, userinfo, _ = _resolver(_profile("unused"))
    toolkit = UserToolkit(resolver=resolver)
    bind_tool_caller(None)
    expected = {"status": "unavailable", "message": "No session user identified"}

    assert await toolkit.get_my_profile() == expected
    assert await toolkit.get_my_managers() == expected
    assert await toolkit.get_my_colleagues() == expected
    assert await toolkit.get_my_reports() == expected
    assert await toolkit.get_my_hierarchy() == expected
    userinfo.get_profile.assert_not_awaited()


@pytest.mark.asyncio
async def test_user_toolkit_profile_not_found_for_every_method() -> None:
    """Every tool returns the exact missing-profile result for a trusted caller."""
    resolver, _, _ = _resolver(None)
    toolkit = UserToolkit(resolver=resolver)
    bind_tool_caller(_permission_context("missing-profile-user"))
    expected = {"status": "unavailable", "message": "Profile not found"}

    assert await toolkit.get_my_profile() == expected
    assert await toolkit.get_my_managers() == expected
    assert await toolkit.get_my_colleagues() == expected
    assert await toolkit.get_my_reports() == expected
    assert await toolkit.get_my_hierarchy() == expected


@pytest.mark.asyncio
async def test_user_toolkit_reuses_snapshot() -> None:
    """The toolkit returns the already-bound prompt snapshot without another profile read."""
    pctx = _permission_context("snapshot-user")
    profile = _profile("snapshot-user")
    resolver, userinfo, _ = _resolver(profile)
    snapshot = await resolver.resolve(pctx)
    assert snapshot is not None
    bind_tool_caller(pctx)

    result = await UserToolkit(resolver=resolver).get_my_profile()

    assert result == profile.model_dump(mode="json")
    userinfo.get_profile.assert_awaited_once_with("snapshot-user")


@pytest.mark.asyncio
async def test_user_toolkit_levels_depth() -> None:
    """Levels/depth preserve 1, 2 and None semantics and reject nonpositive bounds."""
    resolver, _, hierarchy = _resolver(_profile("bounds-user"))
    toolkit = UserToolkit(resolver=resolver)
    bind_tool_caller(_permission_context("bounds-user"))
    hierarchy.get_superiors.side_effect = lambda employee_id, levels: [
        _record(f"M{index}", level=index) for index in range(1, 4 if levels is None else levels + 1)
    ]
    hierarchy.get_direct_reports.return_value = [_record("R1", level=1)]
    hierarchy.get_subordinates.side_effect = lambda employee_id, depth: [
        _record(f"R{index}", level=index) for index in range(1, 4 if depth is None else depth + 1)
    ]

    assert [item["employee_id"] for item in (await toolkit.get_my_managers(1))["managers"]] == ["M1"]
    assert [item["employee_id"] for item in (await toolkit.get_my_managers(2))["managers"]] == ["M1", "M2"]
    assert [item["employee_id"] for item in (await toolkit.get_my_managers(None))["managers"]] == [
        "M1",
        "M2",
        "M3",
    ]
    assert [item["employee_id"] for item in (await toolkit.get_my_reports(1))["reports"]] == ["R1"]
    assert [item["employee_id"] for item in (await toolkit.get_my_reports(2))["reports"]] == ["R1", "R2"]
    assert [item["employee_id"] for item in (await toolkit.get_my_reports(None))["reports"]] == [
        "R1",
        "R2",
        "R3",
    ]
    for invalid in (0, -1):
        assert await toolkit.get_my_managers(invalid) == {
            "status": "invalid",
            "message": "levels must be a positive integer or null",
        }
        assert await toolkit.get_my_reports(invalid) == {
            "status": "invalid",
            "message": "depth must be a positive integer or null",
        }

    assert hierarchy.get_superiors.await_args_list[0].kwargs == {"levels": 1}
    hierarchy.get_direct_reports.assert_awaited_once_with("E100")
    assert hierarchy.get_subordinates.await_args_list[0].kwargs == {"depth": 2}
    assert hierarchy.get_subordinates.await_args_list[1].kwargs == {"depth": None}


@pytest.mark.asyncio
async def test_user_toolkit_truncates_all_list_results() -> None:
    """Manager, colleague and report lists cap at 200 and report truncation."""
    resolver, _, hierarchy = _resolver(_profile("truncation-user"))
    toolkit = UserToolkit(resolver=resolver)
    bind_tool_caller(_permission_context("truncation-user"))
    records = [_record(f"E{index}") for index in range(201)]
    hierarchy.get_superiors.return_value = records
    hierarchy.get_colleagues.return_value = records
    hierarchy.get_subordinates.return_value = records

    managers = await toolkit.get_my_managers(None)
    colleagues = await toolkit.get_my_colleagues()
    reports = await toolkit.get_my_reports(None)

    assert len(managers["managers"]) == len(colleagues["colleagues"]) == len(reports["reports"]) == 200
    assert managers["truncated"] is colleagues["truncated"] is reports["truncated"] is True


@pytest.mark.asyncio
async def test_user_toolkit_hierarchy_summary_reuses_and_enriches_snapshot() -> None:
    """Hierarchy output is the resolver summary over the same profile snapshot."""
    pctx = _permission_context("summary-user")
    resolver, userinfo, hierarchy = _resolver(_profile("summary-user"))
    hierarchy.get_superiors.return_value = [
        {"employee_id": "M1", "display_name": "Manager"},
        {"employee_id": "D1", "display_name": "Director"},
    ]
    hierarchy.get_colleagues.return_value = [_record("C1"), _record("C2")]
    hierarchy.get_direct_reports.return_value = [_record("R1")]
    await resolver.resolve(pctx)
    bind_tool_caller(pctx)

    result = await UserToolkit(resolver=resolver).get_my_hierarchy()

    assert result["manager"]["employee_id"] == "M1"
    assert result["director"]["employee_id"] == "D1"
    assert result["colleagues_count"] == 2
    assert result["direct_reports_count"] == 1
    userinfo.get_profile.assert_awaited_once_with("summary-user")


@pytest.mark.asyncio
async def test_user_toolkit_normalizes_profile_and_hierarchy_backend_errors() -> None:
    """Backend failures produce stable unavailable results and never escape."""
    profile_resolver, userinfo, _ = _resolver(_profile("profile-error-user"))
    userinfo.get_profile.side_effect = RuntimeError("database details")
    profile_toolkit = UserToolkit(resolver=profile_resolver)
    bind_tool_caller(_permission_context("profile-error-user"))
    profile_error = {"status": "unavailable", "message": "Profile not found"}
    assert await profile_toolkit.get_my_profile() == profile_error
    assert await profile_toolkit.get_my_managers() == profile_error
    assert await profile_toolkit.get_my_colleagues() == profile_error
    assert await profile_toolkit.get_my_reports() == profile_error
    assert await profile_toolkit.get_my_hierarchy() == profile_error

    hierarchy_resolver, _, hierarchy = _resolver(_profile("hierarchy-error-user"))
    hierarchy.get_superiors.side_effect = RuntimeError("manager backend details")
    hierarchy.get_colleagues.side_effect = RuntimeError("colleague backend details")
    hierarchy.get_direct_reports.side_effect = RuntimeError("reports backend details")
    hierarchy.get_subordinates.side_effect = RuntimeError("subtree backend details")
    hierarchy_toolkit = UserToolkit(resolver=hierarchy_resolver)
    bind_tool_caller(_permission_context("hierarchy-error-user"))
    hierarchy_error = {"status": "unavailable", "message": "Hierarchy not available"}
    assert await hierarchy_toolkit.get_my_managers() == hierarchy_error
    assert await hierarchy_toolkit.get_my_colleagues() == hierarchy_error
    assert await hierarchy_toolkit.get_my_reports() == hierarchy_error
    assert await hierarchy_toolkit.get_my_reports(None) == hierarchy_error
    assert await hierarchy_toolkit.get_my_hierarchy() == hierarchy_error


@pytest.mark.asyncio
async def test_user_toolkit_missing_employee_id_is_unavailable() -> None:
    """Hierarchy tools do not call their backend without a trusted employee id."""
    resolver, _, hierarchy = _resolver(_profile("no-employee-user", employee_id=None))
    toolkit = UserToolkit(resolver=resolver)
    bind_tool_caller(_permission_context("no-employee-user"))
    expected = {"status": "unavailable", "message": "Hierarchy not available"}

    assert await toolkit.get_my_managers() == expected
    assert await toolkit.get_my_colleagues() == expected
    assert await toolkit.get_my_reports() == expected
    assert await toolkit.get_my_hierarchy() == expected
    assert not hierarchy.mock_calls


@pytest.mark.asyncio
async def test_user_toolkit_caller_context_is_concurrent_and_clearable() -> None:
    """One shared toolkit isolates concurrent callers and replacing the caller with None clears it."""
    userinfo = AsyncMock()
    hierarchy = AsyncMock()

    async def get_profile(user_id: str) -> EmployeeProfile:
        """Yield once so both caller contexts overlap before returning."""
        await asyncio.sleep(0)
        return _profile(user_id)

    userinfo.get_profile.side_effect = get_profile
    toolkit = UserToolkit(resolver=SessionProfileResolver(userinfo=userinfo, hierarchy=hierarchy))

    async def invoke(pctx: PermissionContext) -> dict:
        """Invoke a profile lookup after binding this task's caller."""
        await toolkit._pre_execute("user_get_my_profile", _permission_context=pctx)
        return await toolkit.get_my_profile()

    first, second = await asyncio.gather(
        invoke(_permission_context("concurrent-a")),
        invoke(_permission_context("concurrent-b")),
    )

    assert first["user_id"] == "concurrent-a"
    assert second["user_id"] == "concurrent-b"
    await toolkit._pre_execute("user_get_my_profile", _permission_context=_permission_context("clear-user"))
    await toolkit._pre_execute("user_get_my_profile", _permission_context=None)
    assert await toolkit.get_my_profile() == {
        "status": "unavailable",
        "message": "No session user identified",
    }


def test_user_toolkit_generated_names_and_schemas() -> None:
    """Exactly five separately named tools expose traversal bounds but no identity argument."""
    toolkit = UserToolkit(resolver=AsyncMock())
    expected_properties = {
        "user_get_my_profile": set(),
        "user_get_my_managers": {"levels"},
        "user_get_my_colleagues": set(),
        "user_get_my_reports": {"depth"},
        "user_get_my_hierarchy": set(),
    }

    assert set(toolkit.list_tool_names()) == set(expected_properties)
    for tool in toolkit.get_tools():
        properties = set(tool.args_schema.model_json_schema().get("properties", {}))
        assert properties == expected_properties[tool.name]
        assert properties.isdisjoint({"user_id", "employee_id", "employee", "email"})
