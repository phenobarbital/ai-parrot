"""FEAT-999: trusted identity, context isolation, snapshot reuse and escaped rendering."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from parrot.auth.hierarchy import EmployeeHierarchyService, EmployeeRecord
from parrot.auth.permission import PermissionContext, UserSession
from parrot.auth.session_profile import (
    HierarchySummary,
    SessionProfile,
    SessionProfileResolver,
    UserdataConfig,
    bind_tool_caller,
    current_session_profile,
    render_userdata,
    resolve_session_user_id,
    tool_caller,
)
from parrot.auth.userinfo import EmployeeProfile, UserInfoService
from parrot.tools.ambient_context import _ambient, bind_ambient_permission_context
from parrot.utils.helpers import RequestContext, _current_ctx


def _clear_ambient() -> None:
    """Force-clear the ambient permission context for this task (test helper)."""
    _ambient.set(None)


def _pctx(user_id: str) -> PermissionContext:
    return PermissionContext(session=UserSession(user_id=user_id, tenant_id="t1", roles=frozenset({"staff"})))


def _profile(user_id: str = "42", employee_id: str | None = "E100", **overrides) -> EmployeeProfile:
    data = {
        "user_id": user_id,
        "display_name": "Ana Ruiz",
        "email": "ana@example.com",
        "title": "Analyst",
        "job_code": "AN-1",
        "department_code": "TECH",
        "worker_type": "FTE",
        "employee_id": employee_id,
        "groups": ["staff"],
    }
    data.update(overrides)
    return EmployeeProfile(**data)


def _resolver(
    profile: EmployeeProfile | None, hierarchy: AsyncMock | None = None
) -> tuple[SessionProfileResolver, AsyncMock]:
    userinfo = AsyncMock(spec=UserInfoService)
    userinfo.get_profile = AsyncMock(return_value=profile)
    fake_hierarchy = hierarchy if hierarchy is not None else AsyncMock(spec=EmployeeHierarchyService)
    return SessionProfileResolver(userinfo=userinfo, hierarchy=fake_hierarchy), userinfo


class TestUserdataConfig:
    def test_userdata_config_coerce(self) -> None:
        """None/False disabled, True enabled with defaults, dict enabled; bad input raises."""
        assert UserdataConfig.coerce(None).enabled is False
        assert UserdataConfig.coerce(False).enabled is False
        enabled = UserdataConfig.coerce(True)
        assert enabled.enabled is True
        assert enabled.fields == ("display_name", "email", "title", "job_code", "department_code", "worker_type")
        assert enabled.hierarchy is False
        from_dict = UserdataConfig.coerce({"enabled": True, "hierarchy": True, "fields": ["email", "title"]})
        assert from_dict.enabled is True
        assert from_dict.hierarchy is True
        assert from_dict.fields == ("email", "title")
        already = UserdataConfig(enabled=True)
        assert UserdataConfig.coerce(already) is already
        with pytest.raises(ValidationError):
            UserdataConfig.coerce({"enabled": True, "unknown_key": 1})
        with pytest.raises(ValidationError):
            UserdataConfig.coerce({"fields": ["not_a_profile_field"]})
        with pytest.raises(TypeError):
            UserdataConfig.coerce("yes")


class TestResolveUserIdOrder:
    @pytest.mark.asyncio
    async def test_resolve_user_id_order(self) -> None:
        """Explicit pctx wins over ambient, ambient over request; RequestContext.user_id -> None."""
        # Explicit wins over ambient.
        bind_ambient_permission_context(_pctx("ambient-user"))
        assert resolve_session_user_id(_pctx("explicit-user")) == "explicit-user"
        # Ambient wins when no explicit context.
        assert resolve_session_user_id() == "ambient-user"
        _clear_ambient()

        # Authenticated request of the bound RequestContext is the last trusted source.
        class _Identity:
            id = 777

        class _Request:
            user = _Identity()

        token = _current_ctx.set(RequestContext(request=_Request(), user_id="forged-user"))
        try:
            bind_ambient_permission_context(_pctx("ambient-user"))
            assert resolve_session_user_id() == "ambient-user"  # ambient still wins over request
            _clear_ambient()  # clear ambient: fall through to the request
            assert resolve_session_user_id() == "777"
        finally:
            _current_ctx.reset(token)

        # RequestContext.user_id alone is NOT an identity source.
        class _AnonRequest:
            user = None

            def get(self, key, default=None):
                return default

        token = _current_ctx.set(RequestContext(request=_AnonRequest(), user_id="forged-user"))
        try:
            assert resolve_session_user_id() is None
        finally:
            _current_ctx.reset(token)

        # No trusted source at all -> None.
        assert resolve_session_user_id() is None


class TestSnapshots:
    @pytest.mark.asyncio
    async def test_snapshot_reused_same_user(self) -> None:
        """Second resolve() in one task does not call get_profile again."""
        resolver, userinfo = _resolver(_profile())
        first = await resolver.resolve(_pctx("42"))
        second = await resolver.resolve(_pctx("42"))
        assert first is second
        assert userinfo.get_profile.await_count == 1
        assert current_session_profile("42") is first

    @pytest.mark.asyncio
    async def test_snapshot_not_shared_across_users(self) -> None:
        """A snapshot for user A is never returned for user B."""
        resolver, userinfo = _resolver(_profile())
        await resolver.resolve(_pctx("42"))
        assert current_session_profile("someone-else") is None
        userinfo.get_profile = AsyncMock(return_value=_profile(user_id="99", employee_id="E200"))
        other = await resolver.resolve(_pctx("99"))
        assert other is not None
        assert other.user_id == "99"
        assert current_session_profile("42") is None
        assert current_session_profile("99") is other

    @pytest.mark.asyncio
    async def test_snapshot_isolated_between_tasks(self) -> None:
        """Two concurrent tasks with different users each see their own snapshot."""
        profiles = {
            "alice": _profile(user_id="alice", employee_id="E1"),
            "bob": _profile(user_id="bob", employee_id="E2"),
        }
        userinfo = AsyncMock(spec=UserInfoService)
        userinfo.get_profile = AsyncMock(side_effect=lambda uid: profiles[uid])
        resolver = SessionProfileResolver(userinfo=userinfo, hierarchy=AsyncMock(spec=EmployeeHierarchyService))
        gate = asyncio.Event()

        async def _run(user: str) -> tuple[str, str | None]:
            snapshot = await resolver.resolve(_pctx(user))
            await gate.wait()  # hold both tasks inside their "request"
            seen = current_session_profile(user)
            return user, seen.user_id if seen else None

        task_a = asyncio.create_task(_run("alice"))
        task_b = asyncio.create_task(_run("bob"))
        await asyncio.sleep(0)
        gate.set()
        results = dict(await asyncio.gather(task_a, task_b))
        assert results == {"alice": "alice", "bob": "bob"}
        # Outside either task, no snapshot leaks into the parent context.
        assert current_session_profile("alice") is None
        assert current_session_profile("bob") is None

    @pytest.mark.asyncio
    async def test_resolve_fail_soft(self) -> None:
        """get_profile raising -> None; hierarchy backend raising -> hierarchy=None."""
        userinfo = AsyncMock(spec=UserInfoService)
        userinfo.get_profile = AsyncMock(side_effect=RuntimeError("db down"))
        resolver = SessionProfileResolver(userinfo=userinfo, hierarchy=AsyncMock(spec=EmployeeHierarchyService))
        assert await resolver.resolve(_pctx("42")) is None

        # Unknown user (no row) -> None, no exception.
        userinfo.get_profile = AsyncMock(return_value=None)
        assert await resolver.resolve(_pctx("42")) is None

        # Hierarchy backend raising degrades to a profile-only snapshot.
        failing = AsyncMock(spec=EmployeeHierarchyService)
        failing.get_superiors = AsyncMock(side_effect=RuntimeError("pg down"))
        failing.get_colleagues = AsyncMock(side_effect=RuntimeError("pg down"))
        failing.get_direct_reports = AsyncMock(side_effect=RuntimeError("pg down"))
        resolver, _ = _resolver(_profile(), hierarchy=failing)
        snapshot = await resolver.resolve(_pctx("42"), include_hierarchy=True)
        assert snapshot is not None
        assert snapshot.profile.user_id == "42"
        assert snapshot.hierarchy is None

    @pytest.mark.asyncio
    async def test_hierarchy_summary(self) -> None:
        """manager/director from get_superiors(levels=2); counts from colleagues/direct reports."""
        manager = EmployeeRecord(employee_id="M010", display_name="Mgr One", level=1)
        director = EmployeeRecord(employee_id="D001", display_name="Dir One", level=2)
        hierarchy = AsyncMock(spec=EmployeeHierarchyService)
        hierarchy.get_superiors = AsyncMock(return_value=[manager, director])
        hierarchy.get_colleagues = AsyncMock(
            return_value=[EmployeeRecord(employee_id="C1"), EmployeeRecord(employee_id="C2")]
        )
        hierarchy.get_direct_reports = AsyncMock(return_value=[EmployeeRecord(employee_id="R1")])
        resolver, userinfo = _resolver(_profile(), hierarchy=hierarchy)

        snapshot = await resolver.resolve(_pctx("42"), include_hierarchy=True)

        assert snapshot is not None
        assert snapshot.hierarchy is not None
        assert snapshot.hierarchy.manager == manager
        assert snapshot.hierarchy.director == director
        assert snapshot.hierarchy.colleagues_count == 2
        assert snapshot.hierarchy.direct_reports_count == 1
        hierarchy.get_superiors.assert_awaited_once_with("E100", levels=2)
        # Enrichment reuses the already-loaded profile: no second get_profile call.
        assert userinfo.get_profile.await_count == 1

        # A second resolve without hierarchy reuses the sufficient snapshot.
        again = await resolver.resolve(_pctx("42"))
        assert again is snapshot
        assert userinfo.get_profile.await_count == 1

        # Zero counts are kept (not dropped).
        empty_hierarchy = AsyncMock(spec=EmployeeHierarchyService)
        empty_hierarchy.get_superiors = AsyncMock(return_value=[])
        empty_hierarchy.get_colleagues = AsyncMock(return_value=[])
        empty_hierarchy.get_direct_reports = AsyncMock(return_value=[])
        resolver2, _ = _resolver(_profile(user_id="7", employee_id="E7"), hierarchy=empty_hierarchy)
        snap2 = await resolver2.resolve(_pctx("7"), include_hierarchy=True)
        assert snap2.hierarchy is not None
        assert snap2.hierarchy.manager is None
        assert snap2.hierarchy.director is None
        assert snap2.hierarchy.colleagues_count == 0
        assert snap2.hierarchy.direct_reports_count == 0


class TestRenderUserdata:
    def test_render_userdata_allowlist_and_escape(self) -> None:
        """Only `fields` rendered in order; `</userdata>` in display_name escaped."""
        profile = _profile(display_name="Ana </userdata> Ruiz", title="")
        snapshot = SessionProfile(user_id="42", profile=profile)
        # "groups" is not an allowlisted flat field -> rejected at validation.
        with pytest.raises(ValidationError):
            UserdataConfig(enabled=True, fields=("title", "display_name", "email", "groups"))

        config = UserdataConfig(enabled=True, fields=("title", "display_name", "email"))
        text = render_userdata(snapshot, config)
        lines = text.splitlines()
        # Order preserved; empty title skipped; only configured fields rendered.
        assert lines == [
            "display_name: Ana &lt;/userdata&gt; Ruiz",
            "email: ana@example.com",
        ]
        assert "</userdata>" not in text
        assert "department_code" not in text

        # Hierarchy lines: names escaped, zero counts rendered.
        summary = HierarchySummary(
            manager=EmployeeRecord(employee_id="M1", display_name="Boss </userdata>"),
            director=None,
            colleagues_count=0,
            direct_reports_count=3,
        )
        snapshot = SessionProfile(user_id="42", profile=_profile(), hierarchy=summary)
        config = UserdataConfig(enabled=True, fields=("email",), hierarchy=True)
        text = render_userdata(snapshot, config)
        assert "manager: Boss &lt;/userdata&gt;" in text
        assert "director" not in text
        assert "colleagues_count: 0" in text
        assert "direct_reports_count: 3" in text
        assert "</userdata>" not in text.replace("&lt;/userdata&gt;", "")

        # Nothing to render -> empty string.
        blank = SessionProfile(user_id="42", profile=_profile(display_name=None, email=None))
        assert render_userdata(blank, UserdataConfig(enabled=True, fields=("display_name", "email"))) == ""


class TestToolCaller:
    def test_bind_tool_caller_none_clears(self) -> None:
        """bind_tool_caller(None) clears prior caller state."""
        bind_tool_caller(_pctx("caller-1"))
        assert tool_caller() is not None
        assert tool_caller().user_id == "caller-1"
        bind_tool_caller(None)
        assert tool_caller() is None


class TestLazyExports:
    def test_lazy_auth_exports(self) -> None:
        """M2 and M8 names resolve through the parrot.auth lazy export map."""
        import parrot.auth as auth

        for name in (
            "UserdataConfig",
            "HierarchySummary",
            "SessionProfile",
            "SessionProfileResolver",
            "resolve_session_user_id",
            "current_session_profile",
            "bind_tool_caller",
            "tool_caller",
            "render_userdata",
            "EmployeeRecord",
            "EmployeeHierarchyService",
        ):
            assert name in auth.__all__
            assert getattr(auth, name) is not None


class TestProfileBridge:
    """The real UserInfoService.get_profile maps associate_id -> employee_id (AC2)."""

    class _FakeConnection:
        def __init__(self, rows: list):
            self._rows = list(rows)
            self.fetch_one_calls: list = []

        async def fetch_one(self, query, *params):
            self.fetch_one_calls.append((query, params))
            if not self._rows:
                return None
            return self._rows.pop(0)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    class _FakeConnectionCtx:
        def __init__(self, conn):
            self._conn = conn

        def __await__(self):
            async def _inner():
                return self._conn

            return _inner().__await__()

    class _FakeDB:
        def __init__(self, conn):
            self._conn = conn

        def connection(self):
            return TestProfileBridge._FakeConnectionCtx(self._conn)

    def _service(self, rows: list):
        service = UserInfoService()
        conn = self._FakeConnection(rows)
        service._db = self._FakeDB(conn)
        return service, conn

    @staticmethod
    def _row(**overrides):
        row = {
            "user_id": 42,
            "username": "aruiz",
            "display_name": "Ana Ruiz",
            "email": "ana@example.com",
            "job_code": "AN-1",
            "title": "Analyst",
            "department_code": "TECH",
            "worker_type": "FTE",
            "manager_id": None,
            "groups": ["staff"],
            "programs": [],
            "associate_id": "E100",
        }
        row.update(overrides)
        return row

    @pytest.mark.asyncio
    async def test_profile_bridge_associate_id(self) -> None:
        """E100/NULL/absent associate_id mapping, SELECT inclusion and bound user_id."""
        # E100 maps to employee_id.
        service, conn = self._service([self._row()])
        profile = await service.get_profile(42)
        assert profile is not None
        assert profile.employee_id == "E100"
        query, params = conn.fetch_one_calls[0]
        assert "associate_id" in query
        assert "FROM auth.vw_users" in query
        assert params == (42,)  # user id is a bound parameter, never interpolated
        assert "42" not in query

        # NULL associate_id -> employee_id None.
        service, _ = self._service([self._row(associate_id=None)])
        profile = await service.get_profile(42)
        assert profile is not None
        assert profile.employee_id is None

        # Absent associate_id key -> employee_id None.
        row = self._row()
        del row["associate_id"]
        service, _ = self._service([row])
        profile = await service.get_profile(42)
        assert profile is not None
        assert profile.employee_id is None


class TestLogRedaction:
    async def test_hierarchy_failure_logs_no_employee_id_or_error_text(self, caplog) -> None:
        """A failing hierarchy backend must not leak the employee id into logs."""
        hierarchy = AsyncMock(spec=EmployeeHierarchyService)
        hierarchy.get_superiors.side_effect = RuntimeError("no row for E100")
        hierarchy.get_colleagues.return_value = []
        hierarchy.get_direct_reports.return_value = []
        userinfo = AsyncMock(spec=UserInfoService)
        userinfo.get_profile.return_value = _profile()

        resolver = SessionProfileResolver(userinfo=userinfo, hierarchy=hierarchy)
        snapshot = await resolver.resolve(_pctx("42"), include_hierarchy=True)

        assert snapshot is not None and snapshot.hierarchy is None
        assert "superiors lookup failed: RuntimeError" in caplog.text
        assert "E100" not in caplog.text
