"""agent_access_allowed — PBAC by identity without an HTTP request (FEAT-1009 M1)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from navigator_auth.abac.policies.evaluator import PolicyEvaluator

from parrot.auth.agent_guard import PEER_ACTION, agent_access_allowed
from parrot.auth.permission import PermissionContext, build_principal_context


class _Result:
    def __init__(self, allowed: bool) -> None:
        self.allowed = allowed


class FakeEvaluator:
    """Records check_access calls; returns a fixed decision or raises."""

    def __init__(self, allowed: bool = True, error: Exception | None = None) -> None:
        self.allowed, self.error, self.calls = allowed, error, []

    def check_access(self, **kwargs: Any) -> _Result:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return _Result(self.allowed)


@pytest.fixture
def ctx() -> PermissionContext:
    return build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))


def _file_evaluator(tmp_path: Path, policies: str) -> PolicyEvaluator:
    """A real PolicyEvaluator loaded only from a YAML policy file (no registry declaration)."""
    policy_file = tmp_path / "policies.yaml"
    policy_file.write_text('version: "1.0"\ndefaults:\n  effect: deny\npolicies:\n' + policies)
    evaluator = PolicyEvaluator()
    evaluator.load_from_file(policy_file)
    return evaluator


def test_no_policy_is_allowed(tmp_path: Path) -> None:
    """An agent with no registered policy is visible by default (AC 4)."""
    # No evaluator at all and no declaration: public.
    assert agent_access_allowed(None, "hr", None, has_policy=False) is True
    # A real evaluator with an empty index and no declaration: public.
    assert agent_access_allowed(PolicyEvaluator(), "hr", None, has_policy=False) is True
    # A real evaluator whose only policies target other resources: still public.
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: tool_only
    effect: allow
    resources:
      - "tool:jira_create"
    actions:
      - "tool:execute"
    subjects:
      groups:
        - "*"
""",
    )
    assert agent_access_allowed(evaluator, "hr", None, has_policy=False) is True


def test_policy_denies_without_identity_or_evaluator(ctx: PermissionContext) -> None:
    """With a policy, a missing context or a missing evaluator fails closed (AC 5)."""
    evaluator = FakeEvaluator()
    assert agent_access_allowed(evaluator, "hr", None, has_policy=True) is False
    assert evaluator.calls == []
    assert agent_access_allowed(None, "hr", ctx, has_policy=True) is False


def test_policy_denies_when_evaluator_raises(ctx: PermissionContext, caplog: pytest.LogCaptureFixture) -> None:
    """An evaluation error denies and logs only its class, not sensitive details (AC 5)."""
    evaluator = FakeEvaluator(error=RuntimeError("secret-policy-name: confidential contents"))
    with caplog.at_level(logging.WARNING, logger="parrot.auth.agent_guard"):
        assert agent_access_allowed(evaluator, "hr", ctx, has_policy=True) is False

    assert len(evaluator.calls) == 1
    assert "policy evaluation failed: RuntimeError" in caplog.text
    assert "secret-policy-name" not in caplog.text
    assert "confidential contents" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_policy_follows_evaluator_result(ctx: PermissionContext) -> None:
    """The decision follows the evaluator; the call uses PEER_ACTION on agent:<bot>."""
    allowing = FakeEvaluator(allowed=True)
    assert agent_access_allowed(allowing, "hr", ctx, has_policy=True) is True
    assert allowing.calls[0]["action"] == PEER_ACTION == "agent:chat"
    assert allowing.calls[0]["resource_name"] == "hr"

    denying = FakeEvaluator(allowed=False)
    assert agent_access_allowed(denying, "hr", ctx, has_policy=True) is False
    assert denying.calls[0]["action"] == PEER_ACTION


def test_file_only_policy_allows_authorized_identity(tmp_path: Path) -> None:
    """A file-loaded exact agent policy lets the matching role through (AC 2)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: workday_hr_admin
    effect: allow
    resources:
      - "agent:workday-agent"
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
""",
    )
    admin = build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))
    assert agent_access_allowed(evaluator, "workday-agent", admin, has_policy=False) is True


def test_file_only_policy_denies_unauthorized_identity(tmp_path: Path) -> None:
    """A failed subject match is not 'no policy': the role-less user is denied (AC 3)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: workday_hr_admin
    effect: allow
    resources:
      - "agent:workday-agent"
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
""",
    )
    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    assert agent_access_allowed(evaluator, "workday-agent", viewer, has_policy=False) is False


def test_file_only_policy_denies_without_identity(tmp_path: Path) -> None:
    """A file-loaded policy plus a missing identity fails closed (AC 3)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: workday_hr_admin
    effect: allow
    resources:
      - "agent:workday-agent"
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
""",
    )
    assert agent_access_allowed(evaluator, "workday-agent", None, has_policy=False) is False


def test_file_only_wildcard_agent_policy_is_enforced(tmp_path: Path) -> None:
    """A file-loaded agent:* policy protects every agent name it covers (AC 1)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: deny_all_agents
    effect: deny
    resources:
      - "agent:*"
    actions:
      - "agent:chat"
    subjects:
      groups:
        - "*"
""",
    )
    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    assert agent_access_allowed(evaluator, "hr", viewer, has_policy=False) is False


def test_unqualified_wildcard_resource_is_enforced(tmp_path: Path) -> None:
    """An unqualified "*" resource covers agent resources in the PDP, so it protects (AC 1)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: wildcard_everything
    effect: allow
    resources:
      - "*"
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
""",
    )
    admin = build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))
    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    assert agent_access_allowed(evaluator, "hr", admin, has_policy=False) is True
    assert agent_access_allowed(evaluator, "hr", viewer, has_policy=False) is False


def test_explicit_deny_overrides_allow(tmp_path: Path) -> None:
    """An explicit file-loaded deny wins over a broader allow (AC 3)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: deny_eve
    effect: deny
    resources:
      - "agent:workday-agent"
    actions:
      - "agent:chat"
    subjects:
      users:
        - eve
    priority: 20
  - name: allow_all
    effect: allow
    resources:
      - "agent:workday-agent"
    actions:
      - "agent:chat"
    subjects:
      groups:
        - "*"
    priority: 10
""",
    )
    eve = build_principal_context("eve", channel="test", tenant_id="t-1")
    bob = build_principal_context("bob", channel="test", tenant_id="t-1")
    assert agent_access_allowed(evaluator, "workday-agent", eve, has_policy=False) is False
    assert agent_access_allowed(evaluator, "workday-agent", bob, has_policy=False) is True


@pytest.mark.parametrize("resource", ["agent:[h]r-agent", "[h]r-agent"])
def test_bracket_pattern_policy_is_enforced(tmp_path: Path, resource: str) -> None:
    """A bracket-class policy the Python helper misses still protects the agent (AC 1)."""
    evaluator = _file_evaluator(
        tmp_path,
        f"""  - name: bracket_hr
    effect: allow
    resources:
      - "{resource}"
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
""",
    )
    admin = build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))
    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    assert agent_access_allowed(evaluator, "hr-agent", admin, has_policy=False) is True
    assert agent_access_allowed(evaluator, "hr-agent", viewer, has_policy=False) is False
    assert agent_access_allowed(evaluator, "hr-agent", None, has_policy=False) is False


def test_policy_without_resources_is_enforced(tmp_path: Path) -> None:
    """A policy with ``resources: []`` applies to everything, so it protects the agent (AC 1)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: no_resources
    effect: allow
    resources: []
    actions:
      - "agent:chat"
    subjects:
      roles:
        - hr_admin
""",
    )
    admin = build_principal_context("u-1", channel="test", tenant_id="t-1", roles=frozenset({"hr_admin"}))
    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    assert agent_access_allowed(evaluator, "hr-agent", admin, has_policy=False) is True
    assert agent_access_allowed(evaluator, "hr-agent", viewer, has_policy=False) is False
    assert agent_access_allowed(evaluator, "hr-agent", None, has_policy=False) is False


@pytest.mark.parametrize("action", ["*", "agent:resolve", "agent:configure"])
def test_policy_protects_whatever_its_actions(tmp_path: Path, action: str) -> None:
    """A policy limited to another action still protects the agent from ``agent:chat`` (AC 2)."""
    evaluator = _file_evaluator(
        tmp_path,
        f"""  - name: other_action
    effect: allow
    resources:
      - "agent:hr-agent"
    actions:
      - "{action}"
    subjects:
      roles:
        - hr_admin
""",
    )
    viewer = build_principal_context("u-2", channel="test", tenant_id="t-1", roles=frozenset())
    assert agent_access_allowed(evaluator, "hr-agent", viewer, has_policy=False) is False


def test_detector_agrees_with_engine(tmp_path: Path) -> None:
    """Every (pattern, name) pair the engine matches is detected as covered (AC 3)."""
    from navigator_auth.abac.policies.environment import Environment
    from navigator_auth.abac.policies.resources import ResourceType

    from parrot.auth.agent_guard import _has_agent_resource_policy
    from parrot.auth.permission import to_eval_context

    patterns = [
        "agent:hr-agent",
        "agent:hr-*",
        "agent:*",
        "agent:hr-agen?",
        "agent:[h]r-agent",
        "agent:[^x]r-agent",
        "agent:[!x]r-agent",
        "agent:[hx]r-agent",
        "*",
        "hr-agent",
        "[h]r-agent",
        "tool:*",
        "tool:hr-agent",
        "agent:other",
        "agent:[x]y",
    ]
    names = ["hr-agent", "xr-agent", "hr-agent2", "other", "y", "hr"]
    identity = build_principal_context("u-1", channel="test", tenant_id="t-1")
    for pattern in patterns:
        # A fresh evaluator per pattern holds exactly the policy under test.
        single = _file_evaluator(
            tmp_path,
            f"""  - name: only
    effect: allow
    resources:
      - "{pattern}"
    actions:
      - "agent:chat"
    subjects:
      groups:
        - "*"
""",
        )
        for name in names:
            result = single.check_access(
                ctx=to_eval_context(identity),
                resource_type=ResourceType.AGENT,
                resource_name=name,
                action=PEER_ACTION,
                env=Environment(),
            )
            if result.allowed and result.matched_policy == "only":
                assert _has_agent_resource_policy(single, name) is True, (pattern, name)


def test_unrelated_policies_keep_agent_public(tmp_path: Path) -> None:
    """Policies on other resources or other agents leave ``hr`` public (AC 5)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: tool_only
    effect: allow
    resources:
      - "tool:*"
    actions:
      - "tool:execute"
    subjects:
      groups:
        - "*"
  - name: other_agent
    effect: allow
    resources:
      - "agent:other"
    actions:
      - "agent:chat"
    subjects:
      groups:
        - "*"
  - name: bracket_other
    effect: allow
    resources:
      - "agent:[x]y"
    actions:
      - "agent:chat"
    subjects:
      groups:
        - "*"
""",
    )
    identity = build_principal_context("u-1", channel="test", tenant_id="t-1")
    assert agent_access_allowed(evaluator, "hr", identity, has_policy=False) is True
    assert agent_access_allowed(evaluator, "hr", None, has_policy=False) is True


def test_engine_error_during_coverage_check_denies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An engine error inside the coverage check denies, without leaking details (AC 6)."""
    evaluator = _file_evaluator(
        tmp_path,
        """  - name: other_agent
    effect: allow
    resources:
      - "agent:other"
    actions:
      - "agent:chat"
    subjects:
      groups:
        - "*"
""",
    )

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("secret")

    monkeypatch.setattr("navigator_auth.abac.policies.evaluator.evaluate_single", _boom)
    identity = build_principal_context("u-1", channel="test", tenant_id="t-1")
    with caplog.at_level(logging.WARNING, logger="parrot.auth.agent_guard"):
        assert agent_access_allowed(evaluator, "hr", identity, has_policy=False) is False
    guard_records = [r for r in caplog.records if r.name == "parrot.auth.agent_guard"]
    assert guard_records
    assert all("secret" not in r.getMessage() for r in guard_records)


def test_policy_inspection_error_fails_closed(ctx: PermissionContext, caplog: pytest.LogCaptureFixture) -> None:
    """A broken policy index denies and logs only the exception class (AC 4)."""

    class _BrokenIndex:
        def all(self) -> Any:
            raise RuntimeError("secret-policy-name: index unavailable")

    class _BrokenEvaluator(FakeEvaluator):
        _index = _BrokenIndex()

    evaluator = _BrokenEvaluator(allowed=True)
    with caplog.at_level(logging.WARNING, logger="parrot.auth.agent_guard"):
        assert agent_access_allowed(evaluator, "hr", ctx, has_policy=False) is False

    # The failure happened before any access evaluation.
    assert evaluator.calls == []
    assert "policy inspection failed: RuntimeError" in caplog.text
    assert "secret-policy-name" not in caplog.text
    assert "index unavailable" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_missing_policy_index_fails_closed(ctx: PermissionContext) -> None:
    """An evaluator without an inspectable index denies (AC 4)."""
    evaluator = FakeEvaluator(allowed=True)
    assert agent_access_allowed(evaluator, "hr", ctx, has_policy=False) is False
    assert evaluator.calls == []
