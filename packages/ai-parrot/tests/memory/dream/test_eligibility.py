"""FEAT-889 M2 — eligibility predicate."""

from typing import Any

from parrot.memory.dream.eligibility import is_eligible
from parrot.memory.dream.models import DreamConfig
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory


def _episode(**overrides: Any) -> EpisodicMemory:
    """Build an episode; defaults to a verified tool success with importance 1."""
    defaults: dict[str, Any] = {
        "agent_id": "a1",
        "situation": "s",
        "action_taken": "a",
        "outcome": EpisodeOutcome.SUCCESS,
        "importance": 1,
    }
    defaults.update(overrides)
    return EpisodicMemory(**defaults)


def test_unverified_turn_not_eligible() -> None:
    """query_resolution / partial is rejected even with a lesson and importance 5."""
    episode = _episode(
        category=EpisodeCategory.QUERY_RESOLUTION,
        outcome=EpisodeOutcome.PARTIAL,
        importance=5,
        lesson_learned="A plausible but unverified lesson",
    )

    assert is_eligible(episode, DreamConfig()) is False


def test_user_preference_not_eligible() -> None:
    """Excluded category rejected regardless of importance."""
    episode = _episode(
        category=EpisodeCategory.USER_PREFERENCE,
        importance=10,
        lesson_learned="The user prefers concise answers",
    )

    assert is_eligible(episode, DreamConfig()) is False


def test_verified_episode_eligible() -> None:
    """A tool failure with importance 7, and a decision with a lesson, are accepted."""
    important_failure = _episode(outcome=EpisodeOutcome.FAILURE, importance=7)
    decision_with_lesson = _episode(
        category=EpisodeCategory.DECISION,
        lesson_learned="Retry with a smaller batch",
    )

    assert is_eligible(important_failure, DreamConfig()) is True
    assert is_eligible(decision_with_lesson, DreamConfig()) is True


def test_include_unverified_turns_flag() -> None:
    """The flag restores the FEAT-390 behaviour."""
    episode = _episode(
        category=EpisodeCategory.QUERY_RESOLUTION,
        outcome=EpisodeOutcome.PARTIAL,
        importance=5,
    )

    assert is_eligible(episode, DreamConfig(include_unverified_turns=True)) is True


def test_consolidated_and_low_importance_rejected() -> None:
    """Rule 1 and rule 4: consolidated, or low importance without a lesson, is rejected."""
    consolidated = _episode(importance=10, metadata={"consolidated_into": "page-1"})
    low_importance = _episode(importance=1)
    malformed = _episode().model_copy(update={"metadata": object()})
    config = DreamConfig()

    assert is_eligible(consolidated, config) is False
    assert is_eligible(low_importance, config) is False
    assert is_eligible(malformed, config) is False


def test_forgotten_episode_rejected() -> None:
    """Rule 1: an episode cited by a fact its user forgot never becomes brain knowledge (R7)."""
    forgotten = _episode(importance=10, lesson_learned="kept", metadata={"forgotten": True})
    kept = _episode(importance=10, lesson_learned="kept", metadata={"forgotten": False})
    config = DreamConfig()

    assert is_eligible(forgotten, config) is False
    assert is_eligible(kept, config) is True
