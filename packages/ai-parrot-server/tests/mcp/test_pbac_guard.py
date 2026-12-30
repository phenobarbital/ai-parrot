"""Unit tests for PBAC filtering, re-verification and audit (FEAT-477, TASK-2605).

Exercises `PBACGuard` directly against a plain `StreamableHttpMCPServer`
with tools registered straight from `build_exposure_set()` — deliberately
NOT through `AgentMCPMount`/`_AgentBoundMCPServer`. TASK-2610 wired a
`PBACGuard` (built once per mounted agent, keyed off `_pctx_var`) directly
into `_AgentBoundMCPServer.handle_tools_list`/`handle_tools_call`; calling
those methods with a second, standalone `PBACGuard` — as this file did
before TASK-2610 — would double-guard through two independent `PBACGuard`
instances and require `_pctx_var` to already be published, which is
`_guard()`'s job, not this unit test's. A plain server keeps this file's
`PBACGuard` unit tests focused on `PBACGuard` itself.
"""

import json

import pytest
from aiohttp import web
from parrot.auth.context import _pctx_var
from parrot.auth.permission import PermissionContext, UserSession
from parrot.mcp.agent_mount import AgentMCPMount
from parrot.mcp.agent_tools import build_exposure_set, mcp_tool
from parrot.mcp.config import AgentMCPMountConfig, MCPServerConfig
from parrot.mcp.principal_guard import PBACGuard, resource_for, resource_from_aggregate
from parrot.mcp.transports.streamable_http import StreamableHttpMCPServer
from pydantic import BaseModel


class Args(BaseModel):
    q: str


class Ret(BaseModel):
    ok: bool


class _FakeToolManager:
    def __init__(self, tools: dict):
        self._tools = tools

    def list_tools(self) -> list[str]:
        return list(self._tools)

    def get_tool(self, name: str):
        return self._tools.get(name)


class _FinanceAgent:
    name = "finance"

    def __init__(self):
        self.tool_manager = _FakeToolManager({})

    @mcp_tool(name="forecast", description="d", args_schema=Args, returns=Ret, scope="finance:read")
    async def forecast(self, q: str) -> dict:
        return {"forecast": q}

    @mcp_tool(name="restricted_tool", description="d", args_schema=Args, returns=Ret, scope="finance:admin")
    async def restricted(self, q: str) -> dict:
        return {"restricted": q}


def _pctx(user_id: str) -> PermissionContext:
    return PermissionContext(session=UserSession(user_id=user_id, tenant_id="acme", roles=frozenset()))


class _PolicyResolver:
    """Fake `PBACPermissionResolver`-shaped resolver: denies `restricted_tool`."""

    async def can_execute(self, pctx, resource: str, required_permissions) -> bool:
        return "restricted_tool" not in resource


@pytest.fixture
def server():
    """A plain `StreamableHttpMCPServer` with `_FinanceAgent`'s tools
    registered directly (exposure set + its own `tool_manager` tools) —
    the same registration `AgentMCPMount._register_agent_tools` performs,
    without going through the mount (see module docstring).
    """
    agent = _FinanceAgent()
    srv = StreamableHttpMCPServer(MCPServerConfig(name="test-pbac"))
    for tool in build_exposure_set(agent):
        srv.register_tool(tool)
    # AgentMethodTool holds `agent` by weak reference only (TASK-2600) — keep
    # a strong one alive for the test's duration.
    srv._test_agent = agent
    return srv


@pytest.fixture
def guard(server):
    return PBACGuard("finance", server, resolver=_PolicyResolver().can_execute)


@pytest.fixture
def guard_no_resolver(server):
    return PBACGuard("finance", server, resolver=None)


@pytest.fixture
def denied_pctx():
    return _pctx("denied-user")


@pytest.fixture
def ok_pctx():
    return _pctx("ok-user")


class _LedgerSpy:
    def __init__(self):
        self.calls: list[dict] = []

    def __call__(self, entry: dict) -> None:
        self.calls.append(entry)

    @property
    def last(self) -> dict:
        return self.calls[-1]


@pytest.fixture
def ledger_spy():
    return _LedgerSpy()


@pytest.fixture
def guard_with_ledger(server, ledger_spy):
    return PBACGuard("finance", server, resolver=_PolicyResolver().can_execute, audit_sink=ledger_spy)


class TestPBACGuard:
    async def test_tools_list_filtered_by_policy(self, guard, denied_pctx):
        listed = await guard.tools_list({}, denied_pctx)
        names = [t["name"] for t in listed["tools"]]
        assert "restricted_tool" not in names
        assert "forecast" in names

    async def test_tools_call_reverifies_policy(self, guard, denied_pctx):
        resp = await guard.tools_call({"name": "restricted_tool"}, denied_pctx)
        assert resp["isError"] is True
        assert "Traceback" not in json.dumps(resp)

    async def test_denial_is_audited(self, guard_with_ledger, denied_pctx, ledger_spy):
        await guard_with_ledger.tools_call({"name": "restricted_tool"}, denied_pctx)
        assert ledger_spy.last["decision"] == "deny"

    async def test_every_call_audited_with_arg_hash(self, guard_with_ledger, ok_pctx, ledger_spy):
        await guard_with_ledger.tools_call({"name": "forecast", "arguments": {"q": "secret"}}, ok_pctx)
        entry = ledger_spy.last
        assert entry["decision"] == "allow"
        assert "duration" in entry
        assert "secret" not in json.dumps(entry)

    async def test_deny_by_default_unknown_tool(self, guard, ok_pctx):
        resp = await guard.tools_call({"name": "nope"}, ok_pctx)
        assert resp["isError"] is True

    async def test_deny_by_default_when_no_resolver(self, guard_no_resolver, ok_pctx):
        listed = await guard_no_resolver.tools_list({}, ok_pctx)
        assert listed["tools"] == []
        resp = await guard_no_resolver.tools_call({"name": "forecast"}, ok_pctx)
        assert resp["isError"] is True

    def test_aggregate_name_same_resource(self, guard):
        assert guard.resource_from_aggregate("finance__forecast") == guard.resource_for("forecast")
        assert resource_from_aggregate("finance__forecast") == resource_for("finance", "forecast")

    async def test_permitted_call_executes_and_returns_result(self, guard, ok_pctx):
        resp = await guard.tools_call({"name": "forecast", "arguments": {"q": "x"}}, ok_pctx)
        assert resp.get("isError") in (False, None)


class _BotManager:
    def __init__(self):
        self.bots = {"finance": _FinanceAgent()}

    def get_bots(self) -> dict:
        return dict(self.bots)


class _Grants:
    """Mutable resolver: denies any resource listed in `denied`."""

    def __init__(self):
        self.denied: set[str] = set()

    async def can_execute(self, pctx, resource: str, required_permissions) -> bool:
        return resource not in self.denied


def _mounted(resolver, policy_filter=None):
    bots = _BotManager()
    config = AgentMCPMountConfig(agents=["finance"], resource_server_url="https://h/x", aggregate_enabled=True)
    mount = AgentMCPMount(bots, config, pbac_resolver=resolver, policy_filter=policy_filter)
    mount.setup(web.Application())
    return mount, bots


async def _views(mount) -> tuple[list[str], list[str], list[str]]:
    """Return the direct list, aggregate list and catalog resource as bare tool names."""
    direct = mount._servers["finance"]
    listed = await direct.handle_tools_list({})
    aggregated = await mount._servers["__aggregate__"].handle_tools_list({})
    try:
        read = await direct.handle_resources_read({"uri": "agent://finance/tools"})
        catalog = json.loads(read["contents"][0]["text"])["tools"]
    except ValueError:
        catalog = []
    return (
        sorted(t["name"] for t in listed["tools"]),
        sorted(t["name"].removeprefix("finance__") for t in aggregated["tools"]),
        sorted(catalog),
    )


async def _calls(mount, tool: str = "forecast") -> list[bool]:
    """Call `tool` by both names and return each `isError`."""
    results = []
    for server, name in (("finance", tool), ("__aggregate__", f"finance__{tool}")):
        resp = await mount._servers[server].handle_tools_call({"name": name, "arguments": {"q": "x"}})
        results.append(bool(resp.get("isError")))
    return results


def _publish(pctx: PermissionContext) -> None:
    """Publish `pctx`; each async test runs in its own context copy, so nothing leaks."""
    _pctx_var.set(pctx)


_BOTH = ["forecast", "restricted_tool"]


class TestMountGrant:
    async def test_grant_revoked_after_list(self):
        grants = _Grants()
        mount, _ = _mounted(grants.can_execute)
        _publish(_pctx("u"))
        assert await _views(mount) == (_BOTH, _BOTH, _BOTH)
        assert await _calls(mount) == [False, False]

        grants.denied.add(resource_for("finance", "forecast"))
        assert await _calls(mount) == [True, True]
        only = ["restricted_tool"]
        assert await _views(mount) == (only, only, only)

    async def test_agent_denial_hides_everything(self):
        grants = _Grants()
        grants.denied.add("mcp:agent:finance")
        mount, _ = _mounted(grants.can_execute)
        _publish(_pctx("u"))
        direct = mount._servers["finance"]
        assert await _views(mount) == ([], [], [])
        assert await _calls(mount) == [True, True]
        assert await direct.handle_resources_list({}) == {"resources": []}
        with pytest.raises(ValueError):
            await direct.handle_resources_read({"uri": "agent://finance/identity"})

    @pytest.mark.parametrize(
        ("scopes", "listed", "error"),
        [((), [], True), (("read",), [], True), (("write",), [], False), (("read", "write"), _BOTH, False)],
    )
    async def test_delegated_scopes(self, scopes, listed, error):
        mount, _ = _mounted(_Grants().can_execute)
        pctx = _pctx("u")
        pctx.extra.update(credential_type="oauth", client_id="c", scopes=frozenset(scopes))
        _publish(pctx)
        assert await _views(mount) == (listed, listed, listed)
        assert await _calls(mount) == [error, error]

    async def test_custom_filter_narrows_every_surface_and_fails_closed(self):
        mount, _ = _mounted(_Grants().can_execute, policy_filter=lambda agent, tool: tool != "forecast")
        _publish(_pctx("u"))
        only = ["restricted_tool"]
        assert await _views(mount) == (only, only, only)
        assert await _calls(mount) == [True, True]

        def _broken(agent, tool):
            raise RuntimeError("boom")

        broken, _ = _mounted(_Grants().can_execute, policy_filter=_broken)
        assert await _views(broken) == ([], [], [])
        assert await _calls(broken) == [True, True]

    async def test_custom_filter_cannot_widen_and_no_resolver_denies(self):
        mount, _ = _mounted(None, policy_filter=lambda agent, tool: True)
        _publish(_pctx("u"))
        assert await _views(mount) == ([], [], [])
        assert await _calls(mount) == [True, True]

    @pytest.mark.parametrize("answer", ["yes", RuntimeError("boom")])
    async def test_bad_resolver_answer_denies(self, answer):
        def _resolver(pctx, resource, required_permissions):
            if isinstance(answer, Exception):
                raise answer
            return answer

        mount, _ = _mounted(_resolver)
        _publish(_pctx("u"))
        assert await _views(mount) == ([], [], [])
        assert await _calls(mount) == [True, True]

    async def test_reload_keeps_the_same_decision(self):
        grants = _Grants()
        grants.denied.add(resource_for("finance", "forecast"))
        mount, bots = _mounted(grants.can_execute)
        _publish(_pctx("u"))
        bots.bots["finance"] = _FinanceAgent()
        only = ["restricted_tool"]
        read = await mount._servers["finance"].handle_resources_read({"uri": "agent://finance/tools"})
        assert json.loads(read["contents"][0]["text"])["tools"] == only
        assert await _views(mount) == (only, only, only)
        assert await _calls(mount) == [True, True]
