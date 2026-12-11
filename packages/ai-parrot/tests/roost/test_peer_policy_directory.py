"""has_agent_policy and policy-filtered find_capability (FEAT-1009 M1)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from navigator_auth.abac.policies.evaluator import PolicyEvaluator

from parrot.auth.permission import build_principal_context
from parrot.bots.abstract import AbstractBot
from parrot.registry import AgentRegistry
from parrot.roost import RoostAgentConfig

RULES = {"permissions": [{"action": "agent:chat", "roles": ["hr_admin"]}]}


class _DummyBot(AbstractBot):
    """Registration-only bot."""


class _PolicyBot(_DummyBot):
    """Bot carrying a class-level policy rule."""

    policy_rules = [{"action": "agent:chat", "roles": ["hr_admin"]}]


def _registry(tmp_path: Path) -> AgentRegistry:
    registry = AgentRegistry(agents_dir=tmp_path / "agents")
    for name in ("workday-agent", "hr-public"):
        registry.register(name, _DummyBot, roost=RoostAgentConfig(capabilities=[f"hr.{name}"], keywords=["hr"]))
    return registry


def test_has_agent_policy_recorded_on_registration(tmp_path: Path) -> None:
    """A successful load_policies records the agent; a failed load does not."""
    registry = _registry(tmp_path)
    assert registry.has_agent_policy("workday-agent") is False

    # DB path: successful load records the name.
    registry._evaluator = MagicMock()
    assert registry.register_db_bot_policies("workday-agent", RULES) == 1
    assert registry.has_agent_policy("workday-agent") is True
    assert registry.has_agent_policy("hr-public") is False

    # Class/BotConfig path: successful load records the name.
    registry._collect_and_register_policies("hr-public", _PolicyBot, None)
    assert registry.has_agent_policy("hr-public") is True

    # A load_policies failure must not mark the agent.
    registry._evaluator = MagicMock()
    registry._evaluator.load_policies.side_effect = RuntimeError("boom")
    assert registry.register_db_bot_policies("other-agent", RULES) == 0
    assert registry.has_agent_policy("other-agent") is False
    registry._collect_and_register_policies("another-agent", _PolicyBot, None)
    assert registry.has_agent_policy("another-agent") is False


def test_agent_policy_ready_declaration_lifecycle(tmp_path: Path) -> None:
    """Declarations restrict before setup; only their own source's success restores readiness."""
    registry = _registry(tmp_path)
    # No declarations: ready and public.
    assert registry.agent_policy_ready("workday-agent") is True

    # Pre-setup declaration (no evaluator): recorded unready, not loaded.
    assert registry.register_db_bot_policies("workday-agent", RULES) == 0
    assert registry.agent_policy_ready("workday-agent") is False
    assert registry.has_agent_policy("workday-agent") is False

    # A successful retry of the failed source restores readiness.
    registry._evaluator = PolicyEvaluator()
    assert registry.register_db_bot_policies("workday-agent", RULES) == 1
    assert registry.agent_policy_ready("workday-agent") is True

    # Empty declarations never mark a source unready.
    assert registry.register_db_bot_policies("hr-public", None) == 0
    registry._collect_and_register_policies("hr-public", _DummyBot, None)
    assert registry.agent_policy_ready("hr-public") is True


def test_setup_replays_declarations_registered_before_evaluator(tmp_path: Path) -> None:
    """Declarations that could not load pre-setup are retried once the evaluator is attached."""
    registry = _registry(tmp_path)
    registry._collect_and_register_policies("hr-public", _PolicyBot, None)
    assert registry.register_db_bot_policies("workday-agent", RULES) == 0
    registry._registered_agents["hr-public"].factory = _PolicyBot
    assert registry.agent_policy_ready("hr-public") is False
    assert registry.agent_policy_ready("workday-agent") is False

    pdp = MagicMock()
    pdp._evaluator = PolicyEvaluator()
    registry.setup({"abac": pdp})

    assert registry.agent_policy_ready("hr-public") is True
    assert registry.agent_policy_ready("workday-agent") is True
    assert registry.has_agent_policy("workday-agent") is True


def test_setup_replay_failure_stays_restricted(tmp_path: Path) -> None:
    """A replay that fails again leaves the agent unready."""
    registry = _registry(tmp_path)
    registry._mark_policy_source_failed("workday-agent", "db")
    registry._pending_db_permissions["workday-agent"] = "not-valid"
    pdp = MagicMock()
    pdp._evaluator = PolicyEvaluator()
    registry.setup({"abac": pdp})
    assert registry.agent_policy_ready("workday-agent") is False


def test_partially_converted_declaration_stays_unready(tmp_path: Path) -> None:
    """A declaration with a dropped rule is not 'loaded': nothing loads and the agent stays restricted."""
    registry = _registry(tmp_path)
    registry._evaluator = PolicyEvaluator()

    class _Partial(_DummyBot):
        policy_rules = [{"action": "agent:chat", "roles": ["a"]}, "garbage-invalid"]

    registry._collect_and_register_policies("workday-agent", _Partial, None)
    assert registry.agent_policy_ready("workday-agent") is False
    assert registry.has_agent_policy("workday-agent") is False


def test_clear_registry_resets_owned_policy_state(tmp_path: Path) -> None:
    """Clearing drops declaration and readiness records before same-name registration."""
    registry = _registry(tmp_path)
    registry._evaluator = MagicMock()
    assert registry.register_db_bot_policies("workday-agent", RULES) == 1

    registry._evaluator = None
    assert registry.register_db_bot_policies("hr-public", RULES) == 0
    assert registry.has_agent_policy("workday-agent") is True
    assert registry.agent_policy_ready("hr-public") is False

    registry.clear_registry()

    assert registry.has_agent_policy("workday-agent") is False
    assert registry.agent_policy_ready("hr-public") is True
    registry.register(
        "hr-public",
        _DummyBot,
        roost=RoostAgentConfig(capabilities=["hr.hr-public"], keywords=["hr"]),
    )
    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    matches = registry.find_capability("hr", viewer=viewer, enforce_agent_policy=True)
    assert "hr-public" in {match.agent_name for match in matches}


def test_unready_declaration_denies_despite_allow(tmp_path: Path) -> None:
    """A permissive evaluator default or another source's load cannot override unready state."""
    registry = _registry(tmp_path)
    evaluator = PolicyEvaluator()
    evaluator._default_effect = "allow"  # permissive default: check_access would allow
    registry._evaluator = evaluator

    # Conversion failure: every declared rule is skipped, nothing loads.
    class _BadRuleBot(_DummyBot):
        policy_rules = ["not-a-rule"]

    registry._collect_and_register_policies("workday-agent", _BadRuleBot, None)
    assert registry.has_agent_policy("workday-agent") is False
    assert registry.agent_policy_ready("workday-agent") is False

    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    matches = registry.find_capability("hr", viewer=viewer, enforce_agent_policy=True)
    assert [match.agent_name for match in matches] == ["hr-public"]

    # Another source's successful load cannot erase the outstanding class/config failure.
    assert registry.register_db_bot_policies("workday-agent", RULES) == 1
    assert registry.agent_policy_ready("workday-agent") is False
    matches = registry.find_capability("hr", viewer=viewer, enforce_agent_policy=True)
    assert [match.agent_name for match in matches] == ["hr-public"]


def test_find_capability_hides_denied_agent(tmp_path: Path) -> None:
    """A denied agent is filtered before rank/limit and never consumes a slot (AC 3)."""
    registry = _registry(tmp_path)
    registry._evaluator = PolicyEvaluator()
    assert registry.register_db_bot_policies("workday-agent", RULES) == 1

    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    matches = registry.find_capability("hr", limit=1, viewer=viewer, enforce_agent_policy=True)
    assert [match.agent_name for match in matches] == ["hr-public"]

    # The privileged viewer still sees the restricted agent.
    admin = build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))
    names = {match.agent_name for match in registry.find_capability("hr", viewer=admin, enforce_agent_policy=True)}
    assert names == {"workday-agent", "hr-public"}


_FILE_ONLY_POLICY = """version: "1.0"
defaults:
  effect: deny
policies:
  - name: workday_hr_admin
    effect: allow
    resources:
      - "agent:workday-agent"
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
"""


def test_find_capability_file_only_policy(tmp_path: Path) -> None:
    """A file-loaded policy with no registry declaration still gates discovery (AC 1, AC 2)."""
    registry = _registry(tmp_path)
    evaluator = PolicyEvaluator()
    policy_file = tmp_path / "policies.yaml"
    policy_file.write_text(_FILE_ONLY_POLICY)
    evaluator.load_from_file(policy_file)
    registry._evaluator = evaluator
    # File-only: the registry never declared a policy for either agent.
    assert registry.has_agent_policy("workday-agent") is False
    assert registry.has_agent_policy("hr-public") is False

    # The unauthorized viewer never sees the protected agent; the public peer
    # consumes the remaining limit slot instead of the denied one.
    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    matches = registry.find_capability("hr", limit=2, viewer=viewer, enforce_agent_policy=True)
    assert [match.agent_name for match in matches] == ["hr-public"]

    # The authorized identity still discovers the protected agent.
    admin = build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))
    names = {match.agent_name for match in registry.find_capability("hr", viewer=admin, enforce_agent_policy=True)}
    assert names == {"workday-agent", "hr-public"}


def test_clear_registry_preserves_evaluator_owned_file_policy(tmp_path: Path) -> None:
    """Clearing registry state does not erase file policies owned by the shared evaluator."""
    registry = _registry(tmp_path)
    evaluator = PolicyEvaluator()
    policy_file = tmp_path / "policies.yaml"
    policy_file.write_text(_FILE_ONLY_POLICY)
    evaluator.load_from_file(policy_file)
    registry._evaluator = evaluator

    registry.clear_registry()
    for name in ("workday-agent", "hr-public"):
        registry.register(
            name,
            _DummyBot,
            roost=RoostAgentConfig(capabilities=[f"hr.{name}"], keywords=["hr"]),
        )

    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    matches = registry.find_capability("hr", viewer=viewer, enforce_agent_policy=True)
    assert [match.agent_name for match in matches] == ["hr-public"]

    admin = build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))
    names = {match.agent_name for match in registry.find_capability("hr", viewer=admin, enforce_agent_policy=True)}
    assert names == {"workday-agent", "hr-public"}


def test_find_capability_unchanged_without_flag(tmp_path: Path) -> None:
    """enforce_agent_policy=False keeps today's behaviour; the evaluator is never called (AC 13)."""
    registry = _registry(tmp_path)
    registry._evaluator = MagicMock()
    assert registry.register_db_bot_policies("workday-agent", RULES) == 1
    registry._evaluator.reset_mock()

    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    without_viewer = registry.find_capability("hr")
    with_viewer = registry.find_capability("hr", viewer=viewer)
    # Same result as today: both agents, in the same (ranked) order, flag off.
    assert [match.agent_name for match in without_viewer] == [match.agent_name for match in with_viewer]
    assert {match.agent_name for match in without_viewer} == {"workday-agent", "hr-public"}
    registry._evaluator.check_access.assert_not_called()
