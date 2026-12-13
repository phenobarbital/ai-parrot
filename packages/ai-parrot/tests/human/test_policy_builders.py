"""FEAT-940 Module 2: tier/policy callbacks, factories and stable policy builder."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import parrot.human.models as models_mod
from parrot.human.models import (
    DEFAULT_INTERACT_TIMEOUT,
    EscalationActionType,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
)


async def _cb(_event: object) -> None:
    """Accept a tier event for callback validation tests."""


def _sync_cb(_event: object) -> None:
    """Provide an invalid synchronous callback for validation tests."""


def test_on_event_rejects_sync_callable() -> None:
    """AC4: a sync callable on a tier or a policy raises ValueError."""
    with pytest.raises(ValueError, match="on_event must be an async callable"):
        EscalationTier.interact("t", ["a@x.com"], on_event=_sync_cb)
    with pytest.raises(ValueError, match="on_event must be an async callable"):
        EscalationPolicy(name="p", on_event=_sync_cb)

    tier = EscalationTier.interact("t", ["a@x.com"], on_event=_cb)
    policy = EscalationPolicy(name="p", on_event=_cb)
    assert tier.on_event is _cb
    assert policy.on_event is _cb


def test_on_event_not_serialized() -> None:
    """AC5: on_event is absent from tier, policy and interaction dumps."""
    tier = EscalationTier.interact("t", ["a@x.com"], on_event=_cb)
    policy = EscalationPolicy.build("p", [tier], on_event=_cb)
    interaction = HumanInteraction(question="q", policy=policy)

    assert "on_event" not in tier.model_dump()
    assert "on_event" not in tier.model_dump_json()
    assert "on_event" not in policy.model_dump()
    assert "on_event" not in policy.model_dump()["tiers"][0]
    assert "on_event" not in policy.model_dump_json()
    assert "on_event" not in interaction.model_dump()["policy"]
    assert "on_event" not in interaction.model_dump()["policy"]["tiers"][0]

    serialized = interaction.model_dump_json()
    assert "on_event" not in serialized
    restored = HumanInteraction.model_validate_json(serialized)
    assert restored.policy is not None
    assert restored.policy.on_event is None
    assert restored.policy.tiers[0].on_event is None


def test_interact_factory_defaults() -> None:
    """AC6: interact() defaults to 300 s; the field default stays 3600."""
    tier = EscalationTier.interact("T1", ["a@x.com"])

    assert tier.timeout == DEFAULT_INTERACT_TIMEOUT == 300.0
    assert EscalationTier.model_fields["timeout"].default == 3600.0
    assert tier.action_type == EscalationActionType.INTERACT
    assert tier.channel_type == "teams"
    assert tier.level == 1
    with pytest.raises(ValueError, match="no target_humans"):
        EscalationTier.interact("T1", [])


def test_notify_factory_metadata() -> None:
    """notify() produces the NotifyBackend metadata keys and action type."""
    tier = EscalationTier.notify(
        "Finance",
        ["finance@example.com"],
        provider="ses",
        cc_originator=True,
        subject_template="Approve {question}",
    )
    without_subject = EscalationTier.notify("Audit", ["audit@example.com"])

    assert tier.action_type == EscalationActionType.NOTIFY
    assert tier.level == 1
    assert tier.timeout == 3600.0
    assert tier.action_metadata == {
        "kind": "notify",
        "provider": "ses",
        "to": ["finance@example.com"],
        "cc_originator": True,
        "subject_template": "Approve {question}",
    }
    assert without_subject.action_metadata == {
        "kind": "notify",
        "provider": "email",
        "to": ["audit@example.com"],
        "cc_originator": False,
    }


def test_notify_factory_user_message() -> None:
    """notify() stores the requester notice only when one is given."""
    tier = EscalationTier.notify("Audit", ["audit@example.com"], user_message="Approvers were notified.")

    assert tier.action_metadata["user_message"] == "Approvers were notified."
    assert "user_message" not in EscalationTier.notify("Audit", ["audit@example.com"]).action_metadata


def test_build_renumbers_and_stable_id() -> None:
    """AC7: levels, callback identity and policy id are deterministic."""
    tiers = [
        EscalationTier.interact("Requester", ["requester@example.com"]),
        EscalationTier.interact("Manager", ["manager@example.com"], on_event=_cb),
        EscalationTier.notify("Finance", ["finance@example.com"]),
    ]

    first = EscalationPolicy.build("Expense Tiered Approval", tiers)
    second = EscalationPolicy.build("Expense Tiered Approval", tiers)

    assert [tier.level for tier in first.tiers] == [1, 2, 3]
    assert first.tiers[1].on_event is _cb
    assert first.policy_id == second.policy_id == "expense-tiered-approval"
    with pytest.raises(ValueError, match="requires at least one tier"):
        EscalationPolicy.build("x", [])
    with pytest.raises(ValueError, match="Cannot derive a policy_id"):
        EscalationPolicy.build("!!!", [tiers[0]])


def test_models_module_stays_import_light() -> None:
    """Spec section 7: models.py imports no config, event or channel module."""
    tree = ast.parse(Path(models_mod.__file__).read_text())
    imported_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported_modules.add(f"{'.' * node.level}{node.module or ''}")

    assert not any(module.startswith("navconfig") for module in imported_modules)
    assert ".events" not in imported_modules
    assert "parrot.human.events" not in imported_modules
    assert not any("channels" in module for module in imported_modules)


def test_models_with_callbacks_still_generate_json_schema() -> None:
    """Runtime-only callbacks are left out of the JSON schema instead of breaking it."""
    assert "on_event" not in EscalationTier.model_json_schema()["properties"]
    assert "on_event" not in EscalationPolicy.model_json_schema()["properties"]
    assert HumanInteraction.model_json_schema()["properties"]
