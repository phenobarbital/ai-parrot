"""agent_access_allowed — PBAC by identity without an HTTP request (FEAT-1009 M1)."""

from __future__ import annotations

from typing import Any

import pytest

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


def test_no_policy_is_allowed() -> None:
    """An agent with no registered policy is visible by default (AC 4)."""
    assert agent_access_allowed(None, "hr", None, has_policy=False) is True
    assert agent_access_allowed(FakeEvaluator(allowed=False), "hr", None, has_policy=False) is True


def test_policy_denies_without_identity_or_evaluator(ctx: PermissionContext) -> None:
    """With a policy, a missing context or a missing evaluator fails closed (AC 5)."""
    evaluator = FakeEvaluator()
    assert agent_access_allowed(evaluator, "hr", None, has_policy=True) is False
    assert evaluator.calls == []
    assert agent_access_allowed(None, "hr", ctx, has_policy=True) is False


def test_policy_denies_when_evaluator_raises(ctx: PermissionContext) -> None:
    """An evaluation error denies and never escapes the helper (AC 5)."""
    evaluator = FakeEvaluator(error=RuntimeError("boom"))
    assert agent_access_allowed(evaluator, "hr", ctx, has_policy=True) is False
    assert len(evaluator.calls) == 1


def test_policy_follows_evaluator_result(ctx: PermissionContext) -> None:
    """The decision follows the evaluator; the call uses PEER_ACTION on agent:<bot>."""
    allowing = FakeEvaluator(allowed=True)
    assert agent_access_allowed(allowing, "hr", ctx, has_policy=True) is True
    assert allowing.calls[0]["action"] == PEER_ACTION == "agent:chat"
    assert allowing.calls[0]["resource_name"] == "hr"

    denying = FakeEvaluator(allowed=False)
    assert agent_access_allowed(denying, "hr", ctx, has_policy=True) is False
    assert denying.calls[0]["action"] == PEER_ACTION
