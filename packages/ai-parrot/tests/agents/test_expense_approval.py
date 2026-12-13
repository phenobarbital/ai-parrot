"""Tests for the FEAT-940 HITL ExpenseApprovalAgent reference implementation.

Run: ``pytest packages/ai-parrot/tests/agents/test_expense_approval.py -v``
"""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Load agents/expense_approval.py directly (the repo's ``agents/`` dir is not a
# package and would otherwise shadow the stdlib ``operator`` module on sys.path).
# ---------------------------------------------------------------------------
_REPO_ROOT = Path(__file__).resolve().parents[4]
_AGENT_PATH = _REPO_ROOT / "agents" / "expense_approval.py"

# FEAT-617 (issue:c3c59277ef77): /agents/ is gitignored (.gitignore:293) and
# expense_approval.py was deleted in 1fac04add, so this module can never resolve in
# CI or a fresh worktree -- it raised FileNotFoundError at COLLECTION time, taking the
# whole tree's collection down with it. Skip cleanly instead; the tests below still
# run for anyone who has the agent file locally.
if not _AGENT_PATH.is_file():
    pytest.skip(
        f"agents/expense_approval.py not present at {_AGENT_PATH} "
        "(/agents/ is gitignored); skipping agent wiring tests",
        allow_module_level=True,
    )


def _load_agent_module():
    spec = importlib.util.spec_from_file_location(
        "expense_approval_agent_under_test", _AGENT_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m = _load_agent_module()


def test_expense_policy_shape():
    """The reference agent defines stable Teams and email escalation tiers."""
    policy = m.build_expense_policy()
    second_policy = m.build_expense_policy()

    assert [tier.level for tier in policy.tiers] == [1, 2, 3]
    tier1, tier2, tier3 = policy.tiers
    assert tier1.target_humans == [m.TIER1_APPROVER]
    assert tier1.channel_type == "teams"
    assert tier1.timeout == 300
    assert tier2.target_humans == [m.TIER2_APPROVER]
    assert tier2.channel_type == "teams"
    assert tier2.timeout == 300
    assert tier3.action_type.value == "notify"
    assert tier3.action_metadata["provider"] == "email"
    assert tier3.action_metadata["to"] == [m.TIER1_APPROVER, m.TIER2_APPROVER]
    assert tier3.action_metadata["subject_template"] == "Expense escalation: {question}"
    assert tier3.action_metadata["user_message"] == m.TIER3_USER_MESSAGE
    assert m.TIER3_USER_MESSAGE == (
        "All approval routes have been exhausted and the responsible approvers have been notified."
    )
    assert policy.policy_id == second_policy.policy_id == "expense-tiered-approval"
    assert policy.on_event is m.audit_expense_decision


@pytest.mark.asyncio
async def test_expense_audit_callback_logs(caplog):
    """Approved and rejected decisions are logged while other lifecycle events are ignored."""
    event_fields = {
        "interaction_id": "interaction-1",
        "tier_level": 2,
        "tier_name": "Teams Approval (Manager B)",
        "respondent": "manager@example.com",
        "question": "Do not log this question",
    }

    with caplog.at_level(logging.INFO):
        await m.audit_expense_decision(m.HitlTierEvent(kind="approved", **event_fields))
    assert len(caplog.records) == 1
    assert caplog.records[0].levelno == logging.INFO
    assert "interaction-1" in caplog.records[0].message
    assert "Teams Approval (Manager B)" in caplog.records[0].message
    assert "Do not log this question" not in caplog.records[0].message

    caplog.clear()
    with caplog.at_level(logging.INFO):
        await m.audit_expense_decision(m.HitlTierEvent(kind="rejected", **event_fields))
    assert len(caplog.records) == 1
    assert caplog.records[0].levelno == logging.WARNING

    caplog.clear()
    with caplog.at_level(logging.INFO):
        await m.audit_expense_decision(m.HitlTierEvent(kind="entered", **event_fields))
    assert caplog.records == []


def test_expense_agent_model():
    """The agent exposes the fixed model and the two policy-bound tool contracts."""
    assert m.ExpenseApprovalAgent.llm == "google"
    assert m.ExpenseApprovalAgent.model == "gemini-3.6-flash"

    tools = m._build_approval_tools()
    assert [tool.name for tool in tools] == [
        "request_quick_approval",
        "request_approval_with_escalation",
    ]
    assert tools[0].wait_strategy == m.WaitStrategy.BLOCK
    assert tools[1].wait_strategy == m.WaitStrategy.SUSPEND
    properties = tools[0].args_schema.model_json_schema()["properties"]
    assert {"amount", "reason", "requestor"}.issubset(properties)

    for name in (
        "_notify_cfg",
        "_TeamsApprovalToolBase",
        "QuickTeamsApprovalTool",
        "EscalatingTeamsApprovalTool",
        "_tier3_emails",
        "_build_policy",
    ):
        assert not hasattr(m, name)
    assert "EXPENSE_TIER" not in _AGENT_PATH.read_text()
