"""Unit tests for AgentRegistry.register_db_bot_policies — FEAT-153 TASK-1051.

Tests cover:
  - Loads N policies into the evaluator for valid non-empty permissions.
  - Returns 0 and no-ops for empty / None permissions.
  - Returns 0 and no-ops when self._evaluator is None.
  - Propagates ValueError for malformed permissions (caller handles catch).
  - DB-path and YAML-path produce equivalent evaluator policies (parity test).
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock
from aiohttp.test_utils import make_mocked_request

from parrot.registry.registry import AgentRegistry, BotConfig
from parrot.auth.models import PolicyRuleConfig
from navigator_auth.abac.context import EvalContext
from navigator_auth.abac.policies.evaluator import PolicyEvaluator, PolicyLoader
from navigator_auth.abac.policies.resources import ResourceType

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def registry_with_mock_evaluator() -> AgentRegistry:
    """AgentRegistry with a mocked PolicyEvaluator attached."""
    reg = AgentRegistry()
    reg._evaluator = MagicMock()
    reg._evaluator.load_policies = MagicMock()
    return reg


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("source", ["db", "yaml", "class"])
def test_registration_with_real_evaluator(source: str) -> None:
    """Registered policies must load and enforce group-based allow and deny rules."""
    registry = AgentRegistry()
    registry._evaluator = PolicyEvaluator()
    rules = [
        {"action": "agent:resolve", "groups": ["security"]},
        {"action": "agent:resolve", "effect": "deny", "groups": ["blocked"], "priority": 100},
    ]

    class Factory:
        policy_rules = rules if source == "class" else []

    if source == "db":
        assert registry.register_db_bot_policies("cve-analyst", {"permissions": rules}) == 2
    else:
        config = (
            BotConfig(
                name="cve-analyst",
                class_name="parrot.bots.agent.BasicAgent",
                module="parrot.bots.agent",
                policies=[PolicyRuleConfig(**rule) for rule in rules],
            )
            if source == "yaml"
            else None
        )
        registry._collect_and_register_policies("cve-analyst", Factory, config)

    assert len(registry._evaluator._index.all()) == 2
    for groups, allowed in [(["security"], True), (["security", "blocked"], False), (["other"], False)]:
        context = EvalContext(
            request=make_mocked_request("GET", "/"),
            user=None,
            userinfo={"username": ",".join(groups), "groups": groups},
            session=None,
        )
        result = registry._evaluator.check_access(context, ResourceType.AGENT, "cve-analyst", "agent:resolve")
        assert result.allowed is allowed


@pytest.mark.parametrize("source", ["db", "class"])
def test_incomplete_conversion_does_not_load_partial_policies(
    source: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malformed DENY must not leave only the ALLOW rule registered."""
    registry = AgentRegistry()
    registry._evaluator = PolicyEvaluator()
    rules = [
        {"action": "agent:resolve", "groups": ["security"]},
        {"action": "agent:resolve", "effect": "deny", "groups": ["blocked"]},
    ]
    # Simulate the loader's behavior when it cannot convert one rule.
    converted = PolicyLoader.load_from_dict(
        {"policies": [PolicyRuleConfig(**rules[0]).to_resource_policy("cve-analyst")]}
    )
    monkeypatch.setattr(PolicyLoader, "load_from_dict", MagicMock(return_value=converted))

    class Factory:
        policy_rules = rules

    if source == "db":
        assert registry.register_db_bot_policies("cve-analyst", rules) == 0
    else:
        registry._collect_and_register_policies("cve-analyst", Factory, None)

    assert registry._evaluator._index.all() == []
    assert "Not all agent policy rules could be converted" in caplog.text
    # The partial declaration stays unready: the agent is not public (AC 2).
    assert registry.agent_policy_ready("cve-analyst") is False


@pytest.mark.parametrize("source", ["db", "yaml", "class"])
def test_declaration_readiness_lifecycle(source: str) -> None:
    """Non-empty declarations restrict before loading; only their own success clears them."""
    rules = [{"action": "agent:resolve", "groups": ["security"]}]

    class Factory:
        policy_rules = rules if source == "class" else []

    def declare(registry: AgentRegistry, name: str) -> None:
        if source == "db":
            assert registry.register_db_bot_policies(name, {"permissions": rules}) == 1
        else:
            config = (
                BotConfig(
                    name=name,
                    class_name="parrot.bots.agent.BasicAgent",
                    module="parrot.bots.agent",
                    policies=[PolicyRuleConfig(**rule) for rule in rules],
                )
                if source == "yaml"
                else None
            )
            registry._collect_and_register_policies(name, Factory, config)

    # Absent evaluator: the declaration is recorded unready before the early exit.
    registry = AgentRegistry()
    registry._evaluator = None
    if source == "db":
        assert registry.register_db_bot_policies("cve-analyst", {"permissions": rules}) == 0
    else:
        registry._collect_and_register_policies(
            "cve-analyst",
            Factory,
            (
                None
                if source == "class"
                else BotConfig(
                    name="cve-analyst",
                    class_name="parrot.bots.agent.BasicAgent",
                    module="parrot.bots.agent",
                    policies=[PolicyRuleConfig(**rule) for rule in rules],
                )
            ),
        )
    assert registry.agent_policy_ready("cve-analyst") is False
    assert registry.has_agent_policy("cve-analyst") is False

    # A successful retry of the same source restores readiness.
    registry._evaluator = PolicyEvaluator()
    declare(registry, "cve-analyst")
    assert registry.agent_policy_ready("cve-analyst") is True
    assert registry.has_agent_policy("cve-analyst") is True


def test_independent_source_failures() -> None:
    """A successful load for one source cannot erase another source's failure (AC 3)."""
    registry = AgentRegistry()
    registry._evaluator = PolicyEvaluator()
    rules = [{"action": "agent:resolve", "groups": ["security"]}]

    # DB source fails to load; class/config source succeeds.
    registry._evaluator.load_policies = MagicMock(side_effect=[RuntimeError("boom"), None])
    assert registry.register_db_bot_policies("cve-analyst", {"permissions": rules}) == 0
    assert registry.agent_policy_ready("cve-analyst") is False

    class Factory:
        policy_rules = rules

    registry._collect_and_register_policies("cve-analyst", Factory, None)
    assert registry.has_agent_policy("cve-analyst") is True
    # The DB failure is still outstanding despite the class/config success.
    assert registry.agent_policy_ready("cve-analyst") is False

    # A successful retry of the failed DB source restores readiness.
    registry._evaluator.load_policies = MagicMock(return_value=None)
    assert registry.register_db_bot_policies("cve-analyst", {"permissions": rules}) == 1
    assert registry.agent_policy_ready("cve-analyst") is True


def test_malformed_declaration_marks_unready_and_raises() -> None:
    """A malformed non-empty DB declaration records the failure, then raises ValueError (AC 4)."""
    registry = AgentRegistry()
    registry._evaluator = PolicyEvaluator()
    with pytest.raises(ValueError):
        registry.register_db_bot_policies("cve-analyst", {"permissions": "not-a-list"})
    assert registry.agent_policy_ready("cve-analyst") is False
    assert registry.has_agent_policy("cve-analyst") is False


def test_empty_declarations_stay_ready() -> None:
    """Empty declarations never mark a source unready: the agent stays public (AC 4)."""
    registry = AgentRegistry()
    registry._evaluator = PolicyEvaluator()
    assert registry.register_db_bot_policies("cve-analyst", None) == 0
    assert registry.register_db_bot_policies("cve-analyst", {}) == 0
    assert registry.register_db_bot_policies("cve-analyst", {"permissions": []}) == 0

    class Factory:
        policy_rules = []

    registry._collect_and_register_policies("cve-analyst", Factory, None)
    assert registry.agent_policy_ready("cve-analyst") is True
    assert registry.has_agent_policy("cve-analyst") is False


def test_policy_conditions_preserved(registry_with_mock_evaluator: AgentRegistry) -> None:
    """Conversion retains the policy schema's separate context and environment conditions."""
    rule = {
        "action": "agent:resolve",
        "conditions": {"context": {"department": "security"}, "environment": {"ip_allow": ["127.0.0.1"]}},
    }
    assert registry_with_mock_evaluator.register_db_bot_policies("cve-analyst", [rule]) == 1
    policy = registry_with_mock_evaluator._evaluator.load_policies.call_args.args[0][0]
    assert policy.conditions == rule["conditions"]["context"]
    assert policy._env_conditions == rule["conditions"]["environment"]


class TestRegisterDbBotPolicies:
    """Unit tests for AgentRegistry.register_db_bot_policies."""

    def test_loads_into_evaluator(self, registry_with_mock_evaluator: AgentRegistry):
        """Non-empty valid permissions → load_policies called once, returns N."""
        n = registry_with_mock_evaluator.register_db_bot_policies(
            "finance_bot",
            {
                "permissions": [
                    {
                        "action": "agent:resolve",
                        "effect": "allow",
                        "groups": ["finance"],
                    },
                ],
            },
        )
        assert n == 1
        registry_with_mock_evaluator._evaluator.load_policies.assert_called_once()
        # Verify the evaluator receives an object covering the correct resource.
        call_args = registry_with_mock_evaluator._evaluator.load_policies.call_args
        policy_dicts = call_args[0][0]
        assert len(policy_dicts) == 1
        assert policy_dicts[0].covers_resource(ResourceType.AGENT, "finance_bot")

    def test_empty_dict_no_op(self, registry_with_mock_evaluator: AgentRegistry):
        """Empty permissions ({}) → 0 policies registered, evaluator not called."""
        n = registry_with_mock_evaluator.register_db_bot_policies("bot", {})
        assert n == 0
        registry_with_mock_evaluator._evaluator.load_policies.assert_not_called()

    def test_none_no_op(self, registry_with_mock_evaluator: AgentRegistry):
        """None permissions → 0 policies registered, evaluator not called."""
        n = registry_with_mock_evaluator.register_db_bot_policies("bot", None)
        assert n == 0
        registry_with_mock_evaluator._evaluator.load_policies.assert_not_called()

    def test_empty_permissions_list_no_op(self, registry_with_mock_evaluator: AgentRegistry):
        """permissions=[] (empty) → 0, evaluator not called."""
        n = registry_with_mock_evaluator.register_db_bot_policies("bot", {"permissions": []})
        assert n == 0
        registry_with_mock_evaluator._evaluator.load_policies.assert_not_called()

    def test_no_evaluator_no_op(self):
        """When self._evaluator is None → returns 0 without error."""
        reg = AgentRegistry()
        reg._evaluator = None
        # Provide valid permissions — should still be a no-op
        n = reg.register_db_bot_policies(
            "bot",
            {"permissions": [{"action": "agent:resolve", "effect": "allow"}]},
        )
        assert n == 0

    def test_malformed_permissions_raises(self, registry_with_mock_evaluator: AgentRegistry):
        """Malformed permissions → ValueError raised (caller is responsible for catch)."""
        with pytest.raises(ValueError):
            registry_with_mock_evaluator.register_db_bot_policies(
                "bot",
                {"permissions": "not-a-list"},
            )

    def test_multiple_rules_loaded(self, registry_with_mock_evaluator: AgentRegistry):
        """Multiple rules → all loaded in single load_policies call."""
        n = registry_with_mock_evaluator.register_db_bot_policies(
            "finance_bot",
            {
                "permissions": [
                    {"action": "agent:resolve", "effect": "allow", "groups": ["engineering", "ops"], "priority": 10},
                    {"action": "agent:resolve", "effect": "deny", "roles": ["contractors"], "priority": 100},
                ],
            },
        )
        assert n == 2
        call_args = registry_with_mock_evaluator._evaluator.load_policies.call_args
        policy_dicts = call_args[0][0]
        assert len(policy_dicts) == 2

    def test_db_path_parity_with_yaml_path(self):
        """DB-loaded and YAML-loaded rules produce identical evaluator policies."""
        rule_data = {
            "action": "agent:resolve",
            "effect": "allow",
            "groups": ["finance"],
            "priority": 10,
        }
        bot_name = "finance_bot"

        # --- DB path ---
        reg_db = AgentRegistry()
        reg_db._evaluator = PolicyEvaluator()
        reg_db.register_db_bot_policies(bot_name, {"permissions": [rule_data]})

        # --- YAML path: _collect_and_register_policies ---
        reg_yaml = AgentRegistry()
        reg_yaml._evaluator = PolicyEvaluator()

        # Build a BotConfig with the same rule
        rule = PolicyRuleConfig(**rule_data)
        bot_config = BotConfig(
            name=bot_name,
            class_name="parrot.bots.agent.BasicAgent",
            module="parrot.bots.agent",
            policies=[rule],
        )

        # Call the YAML-path method directly (using a dummy factory class)
        class _FakeFactory:
            policy_rules = []

        reg_yaml._collect_and_register_policies(bot_name, _FakeFactory, bot_config)
        assert len(reg_db._evaluator._index.all()) == 1
        assert reg_db._evaluator._policies_json == reg_yaml._evaluator._policies_json
