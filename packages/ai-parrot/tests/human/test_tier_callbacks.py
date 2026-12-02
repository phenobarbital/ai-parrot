"""Tests for FEAT-940 tier lifecycle callbacks (HitlTierEvent, manager dispatch, decisions).

Later FEAT-940 tasks append their tests to this module.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from parrot.human.events import HitlTierEvent


def test_tier_event_defaults() -> None:
    """Only kind + interaction_id are required; an unknown kind is rejected."""
    event = HitlTierEvent(kind="approved", interaction_id="i-1")

    assert event.tier_level == 0
    assert event.policy_id is None
    assert event.tier_name is None
    assert event.cause is None
    assert event.respondent is None
    assert event.value is None
    assert event.originator is None
    assert event.source_agent is None
    assert event.question is None
    assert event.action_metadata == {}
    assert event.timestamp.tzinfo is not None
    assert event.timestamp.utcoffset() is not None

    with pytest.raises(ValidationError):
        HitlTierEvent(kind="decided", interaction_id="i-1")
