"""Dream-cycle data models and JSON sidecar state persistence.

Provides the Pydantic v2 models that back the episodic-to-wiki brain
consolidation pipeline (FEAT-390):

- ``DreamState``: persisted scheduler/runner state (JSON sidecar file,
  written atomically). NOT a table in the wiki database.
- ``DreamConfig``: tunables for the dream cycle (thresholds, caps, model).
- ``DistilledKnowledge``: output contract of one distill LLM call.
- ``DreamCycleReport``: structured result of one cycle run.

This module is intentionally import-light: it only depends on
``parrot.memory.gate`` (pure data models), Pydantic and the standard library.
No wiki or episodic-store imports belong here.
"""

from __future__ import annotations

import json
import logging
import os
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from parrot.memory.gate import GateReceipt

logger = logging.getLogger(__name__)


# True only in the request task whose user PBAC allowed to use the brain admin tools. The tools check it
# at execution time: a ToolManager holding them can be visible to other requests of a shared agent.
brain_admin_grant: ContextVar[bool] = ContextVar("brain_admin_grant", default=False)


class DreamState(BaseModel):
    """Persisted scheduler/runner state (JSON sidecar, atomic write).

    Attributes:
        agent_id: Owning agent identifier.
        last_run: Watermark — created_at of the newest consolidated episode.
        next_due: Timestamp of the next scheduled dream cycle.
        interval_hours: Configured interval between cycles.
        running: Lock flag — True while a cycle is in progress.
        running_since: Timestamp the lock was acquired (stale-lock detection).
        cycles_completed: Total number of completed cycles.
        episodes_consolidated: Total number of episodes marked consolidated.
        reinforcement_counts: Maps page_id to the number of distinct cycles
            that reinforced it (used for org-promotion eligibility).
        promoted_pages: Page ids already copied into the org wiki.
    """

    agent_id: str
    last_run: datetime | None = None
    next_due: datetime | None = None
    interval_hours: float = 24.0
    running: bool = False
    running_since: datetime | None = None
    cycles_completed: int = 0
    episodes_consolidated: int = 0
    reinforcement_counts: dict[str, int] = Field(default_factory=dict)
    promoted_pages: list[str] = Field(default_factory=list)


class DreamConfig(BaseModel):
    """Tunables for the dream-cycle consolidation pipeline.

    Attributes:
        importance_threshold: Minimum episode importance to be eligible for
            consolidation (episodes with a non-empty ``lesson_learned`` are
            always eligible regardless of this threshold).
        similarity_threshold: Cosine-similarity threshold for clustering
            episodes by embedding.
        max_groups_per_cycle: Maximum number of groups distilled per cycle;
            excess groups are deferred to the next cycle.
        org_promotion_cycles: Minimum number of distinct-cycle reinforcements
            before a page is promoted to the org wiki.
        distill_model: Default LLM model used for the distill step.
        startup_jitter_seconds: Maximum random jitter applied before a
            catch-up cycle at scheduler startup.
        failure_backoff_divisor: Divisor applied to ``interval_hours`` when
            rescheduling after a store failure (backoff = interval / divisor).
        excluded_categories: Episode categories that are never consolidated.
        include_unverified_turns: Whether ``query_resolution`` / ``partial``
            conversation turns retain the FEAT-390 eligibility behaviour.
        lease_retry_seconds: Standby retry interval for the scheduler lease.
        heuristic_distill: Whether a runner without an LLM client copies
            lessons into pages with the deterministic heuristic. When False,
            such a runner consolidates nothing: only the LLM distill checks a
            group for personal data.
        deterministic_clustering: Whether embedding clustering uses connected
            components at ``similarity_threshold`` instead of the greedy
            single pass.
    """

    importance_threshold: int = 5
    similarity_threshold: float = 0.75
    max_groups_per_cycle: int = 20
    org_promotion_cycles: int = 3
    distill_model: str = "gemini-3.5-flash-lite"
    startup_jitter_seconds: int = 60
    failure_backoff_divisor: int = 4
    excluded_categories: list[str] = Field(default_factory=lambda: ["user_preference"])
    include_unverified_turns: bool = False
    lease_retry_seconds: int = Field(default=300, ge=1)
    heuristic_distill: bool = True
    deterministic_clustering: bool = False
    """When True, cluster by connected components at ``similarity_threshold`` instead of the greedy single pass."""


DistilledCategory = Literal["lesson", "decision", "concept", "note"]


class DistilledKnowledge(BaseModel):
    """Output contract of one distill LLM call.

    Attributes:
        title: Short title for the distilled knowledge page.
        body: Full distilled text body.
        category: One of ``lesson | decision | concept | note``.
        confidence: Model confidence in [0, 1].
        personal_data: Whether the model could not avoid personal data. Required
            and strictly boolean: a reply without it is invalid, never "safe".
    """

    # A validation error must not quote the distilled text: it may carry the personal data being refused.
    model_config = ConfigDict(hide_input_in_errors=True)

    title: str
    body: str
    category: DistilledCategory = "lesson"
    confidence: float = 0.5
    personal_data: StrictBool

    @field_validator("category", mode="before")
    @classmethod
    def _known_category(cls, value: Any) -> Any:
        """Normalise the model's category; an unknown one becomes ``note``, the weakest."""
        if not isinstance(value, str):
            return value
        category = value.strip().lower()
        return category if category in get_args(DistilledCategory) else "note"


class DreamCycleReport(BaseModel):
    """Structured result of one dream cycle (logged + returned by run_now).

    Attributes:
        started_at: Cycle start timestamp.
        finished_at: Cycle completion timestamp (None if aborted early).
        episodes_collected: Number of episodes collected for this cycle.
        groups_formed: Number of clusters formed from collected episodes.
        groups_distilled: Number of groups successfully distilled.
        groups_skipped: Number of groups skipped due to LLM failure (retried
            next cycle).
        pages_written: Page ids written/updated in the brain wiki.
        pages_promoted: Page ids promoted to the org wiki this cycle.
        aborted: True if the cycle was aborted before completion.
        abort_reason: Human-readable reason for the abort, if any.
        tenant_id: Tenant scope the cycle ran for.
        groups_rejected_privacy: Groups not archived because they reported
            personal data.
        gate_receipts: Receipts of the gate stages run this cycle; empty
            unless ``DreamConfig.deterministic_clustering`` is enabled.
    """

    started_at: datetime
    finished_at: datetime | None = None
    episodes_collected: int = 0
    groups_formed: int = 0
    groups_distilled: int = 0
    groups_skipped: int = 0
    pages_written: list[str] = Field(default_factory=list)
    pages_promoted: list[str] = Field(default_factory=list)
    aborted: bool = False
    abort_reason: str | None = None
    tenant_id: str | None = None
    groups_rejected_privacy: int = 0
    gate_receipts: list[GateReceipt] = Field(default_factory=list)


def save_state(state: DreamState, path: Path | str) -> None:
    """Atomically persist ``DreamState`` as JSON.

    Writes to a temporary file in the same directory then ``os.replace``s
    it over the target path, so readers never observe a partially written
    file.

    Args:
        state: The dream state to persist.
        path: Destination path of the JSON sidecar file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load_state(path: Path | str, agent_id: str) -> DreamState:
    """Load ``DreamState`` from a JSON sidecar, tolerant of failures.

    Never raises: a missing file, invalid JSON, or a schema mismatch all
    result in a fresh default ``DreamState`` for ``agent_id`` (with a
    WARNING logged for the latter two cases).

    Args:
        path: Path to the JSON sidecar file.
        agent_id: Agent identifier used to build the default state when the
            file is missing or unreadable.

    Returns:
        The loaded ``DreamState``, or a fresh default one on any failure.
    """
    path = Path(path)
    if not path.exists():
        return DreamState(agent_id=agent_id)

    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        return DreamState.model_validate(data)
    except (json.JSONDecodeError, ValueError, OSError) as exc:
        logger.warning(
            "Failed to load DreamState from %s (%s); using default state.",
            path,
            exc,
        )
        return DreamState(agent_id=agent_id)
