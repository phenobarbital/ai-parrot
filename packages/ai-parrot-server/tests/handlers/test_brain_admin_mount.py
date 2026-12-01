"""FEAT-889 M6 — brain admin tools mounted per request only when PBAC allows; shipped policy."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from parrot.memory.dream.models import brain_admin_grant
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit

agent_module = pytest.importorskip("parrot.handlers.agent")
_REPO_ROOT = Path(__file__).resolve().parents[4]
_AGENT_SRC = _REPO_ROOT / "packages" / "ai-parrot-server" / "src" / "parrot" / "handlers" / "agent.py"


class _FakeBrainAdminToolkit(AbstractToolkit):
    """Stand-in with the real prefix (the real toolkit is TASK-5814)."""

    tool_prefix = "brain_admin"

    async def search(self, query: str) -> str:
        """Search the brain."""
        return ""

    async def cycle_status(self) -> dict:
        """Cycle status."""
        return {}


class _Guardian:
    """Minimal Guardian stub for the handler's PBAC check."""

    def __init__(self, denied: list[str] | None = None, raises: bool = False) -> None:
        self.denied = denied or []
        self.raises = raises

    async def filter_resources(self, **kwargs):
        """Return the configured denied resource names."""
        if self.raises:
            raise RuntimeError("PBAC unavailable")
        return SimpleNamespace(denied=self.denied)


def _handler(guardian: _Guardian | None) -> SimpleNamespace:
    """Build the minimum handler state needed by the sync helper."""
    app = {"security": guardian} if guardian else {}
    return SimpleNamespace(request=SimpleNamespace(app=app), logger=MagicMock())


def _agent(toolkit: _FakeBrainAdminToolkit | None) -> SimpleNamespace:
    """Build a bot exposing an optional brain administrator toolkit."""
    service = SimpleNamespace(admin_toolkit=lambda: toolkit) if toolkit else None
    return SimpleNamespace(brain_service=service)


async def _sync(
    guardian: _Guardian | None,
    toolkit: _FakeBrainAdminToolkit | None,
    manager: ToolManager,
) -> None:
    """Invoke the handler helper with a small fake request and agent."""
    await agent_module.AgentTalk._sync_brain_admin_tools(_handler(guardian), _agent(toolkit), manager)


async def test_mount_only_when_allowed() -> None:
    """Allowed user: tools registered; denied user: absent."""
    toolkit = _FakeBrainAdminToolkit()
    manager = ToolManager()

    await _sync(_Guardian(), toolkit, manager)
    assert {name for name in manager.list_tools() if name.startswith("brain_admin_")} == {
        "brain_admin_search",
        "brain_admin_cycle_status",
    }

    await _sync(_Guardian(denied=["brain_admin_search"]), toolkit, manager)
    assert not any(name.startswith("brain_admin_") for name in manager.list_tools())


async def test_mount_fails_closed() -> None:
    """No Guardian, no brain_service, or a raising Guardian: tools absent, no exception."""
    toolkit = _FakeBrainAdminToolkit()
    manager = ToolManager()
    manager.register_toolkit(toolkit)

    await _sync(None, toolkit, manager)
    assert not any(name.startswith("brain_admin_") for name in manager.list_tools())

    manager.register_toolkit(toolkit)
    await _sync(_Guardian(raises=True), toolkit, manager)
    assert not any(name.startswith("brain_admin_") for name in manager.list_tools())

    manager.register_toolkit(toolkit)
    await _sync(_Guardian(), None, manager)
    assert not any(name.startswith("brain_admin_") for name in manager.list_tools())


async def test_mount_revokes_cached_session() -> None:
    """Tools mounted on a cached session manager are removed once the user is no longer allowed."""
    toolkit = _FakeBrainAdminToolkit()
    manager = ToolManager()

    await _sync(_Guardian(), toolkit, manager)
    first_tools = set(manager.list_tools())
    await _sync(_Guardian(denied=["brain_admin_search"]), toolkit, manager)
    assert not any(name.startswith("brain_admin_") for name in manager.list_tools())

    await _sync(_Guardian(), toolkit, manager)
    assert set(manager.list_tools()) == first_tools


async def test_grant_follows_the_pbac_decision() -> None:
    """The execution grant is set only for an allowed request and cleared on every other outcome."""
    toolkit = _FakeBrainAdminToolkit()
    manager = ToolManager()

    await _sync(_Guardian(), toolkit, manager)
    assert brain_admin_grant.get() is True

    await _sync(_Guardian(denied=["brain_admin_search"]), toolkit, manager)
    assert brain_admin_grant.get() is False


def test_sync_runs_before_filter() -> None:
    """The sync call sits immediately before the PBAC tool filter in the POST handler."""
    source = _AGENT_SRC.read_text(encoding="utf-8")
    sync_call = "await self._sync_brain_admin_tools(agent, user_tool_manager)"
    filter_call = "await self._filter_tools_for_user(user_tool_manager)"
    assert sync_call in source
    assert filter_call in source
    assert source.index(sync_call) < source.index(filter_call)


def test_brain_admin_policy_superuser_only() -> None:
    """With shipped policies, brain admin execution is restricted to superusers."""
    evaluator_module = pytest.importorskip("navigator_auth.abac.policies.evaluator")
    resources_module = pytest.importorskip("navigator_auth.abac.policies.resources")
    context_module = pytest.importorskip("navigator_auth.abac.context")

    evaluator = evaluator_module.PolicyEvaluator()
    policies = evaluator_module.PolicyLoader.load_from_directory(_REPO_ROOT / "policies")
    evaluator.load_policies(policies)

    def make_context(groups: list[str]):
        """Build the minimal navigator-auth evaluation context."""
        context = context_module.EvalContext.__new__(context_module.EvalContext)
        context.store = {
            "request": None,
            "user": "brain-admin-test",
            "userinfo": {
                "username": "brain-admin-test",
                "user_id": "brain-admin-test",
                "groups": groups,
                "roles": [],
                "programs": [],
            },
            "session": None,
        }
        context._columns = list(context.store.keys())
        return context

    for groups in (["devops"], ["admin"], ["engineering"]):
        result = evaluator.check_access(
            make_context(list(groups)),
            resources_module.ResourceType.TOOL,
            "brain_admin_search",
            "tool:execute",
        )
        assert result.allowed is False, groups

    superuser = evaluator.check_access(
        make_context(["superuser"]),
        resources_module.ResourceType.TOOL,
        "brain_admin_search",
        "tool:execute",
    )
    assert superuser.allowed is True

    unrelated = evaluator.check_access(
        make_context(["devops"]),
        resources_module.ResourceType.TOOL,
        "jira_search",
        "tool:execute",
    )
    assert unrelated.allowed is True
