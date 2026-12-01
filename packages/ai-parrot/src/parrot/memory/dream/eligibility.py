"""Eligibility — which episodes may be consolidated into a brain (FEAT-889 M2).

A conversation turn has no verified outcome (FEAT-571 M0), so it is not evidence; personal
preferences never enter a brain shared by a tenant's users. See spec §2 "Eligibility".
"""

from __future__ import annotations

from ..episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory
from .models import DreamConfig


def _value(member: object) -> str:
    """Return an enum member's value, or the plain string form."""
    return str(getattr(member, "value", member))


def is_eligible(episode: EpisodicMemory, config: DreamConfig) -> bool:
    """Apply the four rules of spec §2 "Eligibility". Pure; never raises.

    Rule 1 also excludes an episode cited by a fact its user forgot (``metadata["forgotten"]``,
    FEAT-889 R7): forgotten evidence never becomes brain knowledge.

    Args:
        episode: Candidate episode.
        config: Dream tunables (threshold, excluded categories, unverified-turn flag).

    Returns:
        True only when all four rules hold.
    """
    try:
        metadata = episode.metadata or {}
        if "consolidated_into" in metadata or metadata.get("forgotten"):
            return False
        category = _value(episode.category)
        if category in config.excluded_categories:
            return False
        if (
            category == EpisodeCategory.QUERY_RESOLUTION.value
            and _value(episode.outcome) == EpisodeOutcome.PARTIAL.value
            and not config.include_unverified_turns
        ):
            return False
        return episode.importance >= config.importance_threshold or bool(episode.lesson_learned)
    except Exception:  # noqa: BLE001 - unexpected shapes are not eligible
        return False
