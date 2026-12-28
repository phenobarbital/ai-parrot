"""Pydantic payloads of the sdd_coder kernel (spec §2 "Data Models"). No logic, no I/O."""

from __future__ import annotations

import os
import re
import sys
import warnings
from datetime import datetime, timedelta
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback
from parrot.knowledge.wiki.ledger.coder_reviews import CoderReview
from parrot.knowledge.wiki.ledger.coder_suspensions import ModelKey, SuspensionPolicy, SuspensionReason

from parrot.flows.dev_loop.models import (  # verified: models/base.py:407, :497
    DevAgentBackend,
    DevelopmentOutput,
    SeatUsageSummary,
)

from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    COMPLEXITY_ERROR_CODES,
    ComplexityAssessment,
    ComplexityBlock,
    ComplexityPolicy,
)
from parrot.flows.dev_loop.sdd_coder.evidence import ATTEMPT_UID_PATTERN
from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef

SeatKind = Literal["mcp", "native"]
SeatEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]
TaskOutcome = Literal[
    "queued",
    "running",
    "merged",
    "merge_conflict",
    "failed",
    "fidelity_violation",
    "retry_native",
    "retry_dispatched",
    "not_dispatched",
    "validation_failed",
]
"""`not_dispatched` (FEAT-559): a queued task lost its seat before admission --
no synthetic attempt is recorded; the reason lives in `TaskResult.diagnostics`."""

ExecutionStatus = Literal["active", "exhausted", "recovery_required", "closed"]
"""Execution-pool lifecycle state (FEAT-559 spec §2 "Execution lifecycle, ownership and recovery")."""

ERROR_CODES: frozenset[str] = frozenset(
    {
        "feature_not_found",
        "index_unreadable",
        "dependency_cycle",
        "worktree_outside_base",
        "task_not_pending",
        "task_not_in_plan",
        "task_already_running",
        "seat_unavailable",
        "seat_busy",
        "roster_empty",
        "job_not_found",
        "branch_not_found",
        "dirty_feature_worktree",
        "merge_conflict",
        "fidelity_violation",
        # `_consolidate` could not take the feature-worktree merge lock within
        # `engine.MERGE_LOCK_TIMEOUT_S`; the caller retries `coder_merge` later.
        "merge_busy",
        # A state-changing coder_* call waited more than `toolkit.EXCLUSIVE_WAIT_S` for
        # another one to finish (the stdio server runs calls concurrently); retry later.
        "engine_busy",
        "invalid_arguments",
        "internal_error",
        # FEAT-559: execution pool / suspension lifecycle errors (spec §2).
        "execution_required",
        "execution_not_found",
        "execution_scope_mismatch",
        "execution_config_mismatch",
        "execution_closed",
        "execution_in_progress",
        "execution_busy",
        "execution_recovery_required",
        "plan_stale",
        "model_suspended",
        "suspension_history_unavailable",
        "suspension_persistence_failed",
        # FEAT-559: `suspend_model` already raises this (engine.py) for an
        # attempt_uid that is not one of the pool's own admitted reservations;
        # it belongs in this closed set alongside the other admission-scoped
        # codes above, and `coder_record_native_observation` (FEAT-584 M2/R3)
        # raises it too for an attempt_uid this execution never issued.
        "attempt_not_found",
        # FEAT-584 M2/R3: `coder_record_native_observation` error codes.
        "observation_conflict",
        "artifact_not_found",
        "artifact_scope_mismatch",
        "evidence_persistence_failed",
        "evidence_invalid",
        # FEAT-584 M8/R8: `coder_bg_status`/`coder_run_validation` error codes.
        "background_not_found",
        "background_scope_mismatch",
        "background_source_unsupported",
        "background_status_unavailable",
        "validation_request_conflict",
        "validation_scope_invalid",
        # No pytest launcher starts on this host: refused before any seat is launched (issue:67ce408b3a5f).
        "validation_runner_unavailable",
        # FEAT-1039: an invalid task contract is refused before any seat is reserved; a rejected attempt
        # whose private snapshot could not be stored keeps its original work (never deleted).
        "invalid_task_contract",
        "recovery_capture_failed",
        # FEAT-1039: private recovery review (`coder_recovery_report` / `coder_resolve_recovery`).
        "recovery_conflict",
        "recovery_stale",
        "recovery_scope_mismatch",
        "recovery_review_required",
        "recovery_pending",
        "recovery_route_unavailable",
        "recovery_budget_exhausted",
        # FEAT-1050 M3: coder_record_feedback for an attempt held with a recovery cause other than implementation_defect.
        "feedback_ineligible",
    }
    # Complexity routing error codes (FEAT-561 spec §2) are owned by
    # `complexity_models.COMPLEXITY_ERROR_CODES` and unioned in rather than
    # re-listed here, so a code added there can never silently miss this set.
    | COMPLEXITY_ERROR_CODES
)
#: Reserved task ids (`TASK-<NNN>`) and a brief's local, unreserved task ids
#: (`HOTFIX-<KEY>-<n>`, `scripts/sdd/brief_meta.brief_task_id`). `<KEY>` uses
#: brief_meta's own `_SAFE_REF_RE` character class. Re-declared, not imported:
#: see `background.py` and `optimization_models._TASK_ID_PATTERN`.
_TASK_ID_RE = re.compile(r"^(?:TASK-\d{1,5}|HOTFIX-[A-Za-z0-9][A-Za-z0-9._-]*-\d{1,5})$")


def _check_uuid(v: str) -> str:
    """Reject anything that is not a valid UUID string.

    Spec §2 architecture overview: "a caller-generated UUID `execution_id`".
    Applied only to fields where a fresh explicit id is always supplied by
    the caller -- NOT to the legacy-compatible `execution_id: str = ""`
    telemetry fields on `CoderPlan`/`CoderJob`/`AttemptRecord`/`NativePrep`,
    which must keep parsing historical records that predate this feature.
    """
    try:
        UUID(v)
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError(f"execution_id must be a valid UUID string, got {v!r}") from exc
    return v


def _check_uuid_optional(v: Optional[str]) -> Optional[str]:
    """Apply `_check_uuid` only when a value is present (mirrors `_require_utc_optional`)."""
    if v is None:
        return None
    return _check_uuid(v)


def _require_utc(value: datetime) -> datetime:
    """Reject a naive or non-UTC-offset timestamp (spec R3: 'timestamps UTC para correlación')."""
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError(f"timestamp must be timezone-aware UTC, got {value!r}")
    return value


def _require_utc_optional(value: Optional[datetime]) -> Optional[datetime]:
    """Apply `_require_utc` only when a timestamp is actually present."""
    if value is None:
        return value
    return _require_utc(value)


class RosterSeat(BaseModel):
    """One seat of the model roster (config-driven, spec G8).

    `backend` is required for `kind == "mcp"` and must be omitted for
    `kind == "native"` (the Haiku seat, a native Claude Code sub-agent).

    `weight` is the seat's relative share of admitted attempts inside its
    reservation ring (strong or standard): with weights 3 and 1 and both seats
    healthy and free, the first takes three attempts for each one of the second.
    A `weight` of 0 makes the seat a last resort, used only when no healthy
    eligible seat of positive weight remains. A busy positive seat does remain:
    the work waits or is deferred instead of spilling onto a zero-weight seat.
    """

    label: str = Field(..., min_length=1, max_length=32)
    kind: SeatKind = "mcp"
    backend: Optional[DevAgentBackend] = None
    model: str = ""
    fallback_model: str = ""
    effort: Optional[SeatEffort] = None
    weight: int = Field(1, ge=0, strict=True)

    @model_validator(mode="after")
    def _backend_required_for_mcp(self) -> "RosterSeat":
        """kind='mcp' ⇒ backend must be set; kind='native' ⇒ backend must be None.

        A `model_validator` (rather than a `field_validator` on `backend`) is
        used because Pydantic v2 field validators do not run against a field's
        default value unless `validate_default=True` — and `backend` defaults
        to `None`, which is exactly the case that must be rejected for `kind='mcp'`.
        """
        if self.kind == "mcp" and not self.backend:
            raise ValueError(f"RosterSeat {self.label!r}: backend is required when kind='mcp'")
        if self.kind == "native" and self.backend is not None:
            raise ValueError(f"RosterSeat {self.label!r}: backend must be None when kind='native'")
        return self


LintFormatter = Literal["auto", "black", "ruff", "none"]


class LintConfig(BaseModel):
    """Engine-owned per-task lint pass, run at the merge boundary instead of by the coder LLM.

    Attributes:
        autofix: Apply Ruff fixes + the formatter to the task's changed ``.py`` files and commit
            the result on the attempt branch before merging. Ruff fixes require an explicit
            in-repository Ruff configuration and a verified scope (the lines the delivery owns);
            without them nothing is written and the reason is listed in ``LintReport.skipped``.
        formatter: ``auto`` picks black when the repo's ``pyproject.toml`` has ``[tool.black]``,
            ``ruff format`` when it has ruff format settings, and no formatter otherwise (so a
            repo with no declared style is never reformatted to a default line length).
        error_select: Correctness rules (syntax errors, undefined names) reported separately as
            ``LintReport.errors`` so the orchestrator fixes them; everything else is residual
            style debt left for the full pass in ``/sdd-done``. Never blocks the merge.
        format_scope: Scope of Ruff fixes AND formatting. ``changed-lines`` writes only inside the
            task's changed hunks (every edit of a fix must lie within them; black
            ``--line-ranges`` / ``ruff format --range`` are only hints) so an unclean base file is
            not rewritten wholesale under the task's name; ``file`` restores whole-file processing
            and is an engine-only opt-in. Files the task added are always processed whole (FEAT-702).
        autofix_unfixable: Ruff rule codes the autofix passes as ``--unfixable``; ruff adds them to
            the repository's own ``lint.unfixable`` and never fixes them, but they are still reported
            as findings. ``F401`` by default: in an ordinary module ruff's safe fix deletes
            intentional re-exports (issue:681bedd01be1). ``[]`` restores the old behaviour.
    """

    autofix: bool = True
    formatter: LintFormatter = "auto"
    error_select: List[str] = Field(default_factory=lambda: ["E9", "F63", "F7", "F82"])
    format_scope: Literal["changed-lines", "file"] = "changed-lines"
    autofix_unfixable: List[str] = Field(default_factory=lambda: ["F401"])


class LintReport(BaseModel):
    """Outcome of the engine lint pass over one task branch."""

    formatter: str = "none"
    fixed_files: List[str] = Field(default_factory=list)
    commit: str = ""
    errors: List[str] = Field(default_factory=list)
    residual_count: int = 0
    residual: List[str] = Field(default_factory=list)
    tool_error: str = ""
    #: Entries ``"<repo-relative-path>: <reason-code> <detail>"``; ``"."`` for pass-level skips.
    skipped: List[str] = Field(default_factory=list)


def _caller_stacklevel() -> int:
    """``warnings.warn`` stacklevel, from a pydantic hook, of the first frame outside pydantic (Python 3.11-safe).

    Level 1 is the hook that calls ``warnings.warn``, level 2 its caller; pydantic's own frames
    (``BaseModel.__init__`` and friends) are skipped so the warning names the code that built the model.
    """
    import pydantic

    pydantic_root = os.path.dirname(pydantic.__file__)
    frame = sys._getframe(2)  # 0: this helper, 1: the hook, 2: the hook's caller
    level = 2
    while frame is not None and frame.f_code.co_filename.startswith(pydantic_root):
        frame = frame.f_back
        level += 1
    return level


class FeedbackConfig(BaseModel):
    """Bound historical lessons and allow a measured baseline without injection."""

    enabled: bool = True
    max_tokens: int = Field(default=1800, ge=0, le=6000)
    max_age_days: int = Field(
        default=90,
        ge=1,
        le=365,
        json_schema_extra={
            "deprecated": True,
            "description": "Feedback ageing will move to dynamics; the current value still filters historical feedback.",
        },
    )

    def model_post_init(self, __context: Any) -> None:
        """Warn only when callers explicitly configure the deprecated age bound."""
        if "max_age_days" in self.model_fields_set:
            warnings.warn(
                "FeedbackConfig.max_age_days is deprecated; dynamics will own feedback ageing in a future release. "
                "Its current filtering effect remains unchanged.",
                DeprecationWarning,
                stacklevel=_caller_stacklevel(),
            )


class FailureModel(BaseModel):
    """One failed test node inside a validation verdict (FEAT-709)."""

    runner: str
    nodeid: str
    verdict: Literal["new_red", "baseline_red", "unknown"]
    excerpt: str


class RunnerSummaryModel(BaseModel):
    """Per-runner counts inside a validation verdict (FEAT-709)."""

    runner: str
    suite: str
    tests: int
    passed: int
    failed: int
    errors: int
    skipped: int
    cached: int
    duration_s: float
    exit_code: int
    status: str


class ValidationVerdictModel(BaseModel):
    """Pydantic mirror of the kernel ValidationVerdict (FEAT-709)."""

    model_config = ConfigDict(populate_by_name=True)

    schema_version: int = Field(alias="schema")
    status: Literal["passed", "failed", "timed_out", "unavailable", "blocked"]
    tier: Literal["task", "merge", "feature"]
    runners: List[RunnerSummaryModel] = Field(default_factory=list)
    failures: List[FailureModel] = Field(default_factory=list)
    cached: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)
    evidence: List[str] = Field(default_factory=list)

    @classmethod
    def from_kernel(cls, verdict: Any) -> "ValidationVerdictModel":
        """Build the model from a kernel ``ValidationVerdict`` dataclass.

        Args:
            verdict: A ``test_scope.datatypes.ValidationVerdict`` instance.

        Returns:
            The validated Pydantic mirror.
        """
        from parrot.flows.dev_loop.test_scope.verdict import verdict_to_json

        return cls.model_validate(verdict_to_json(verdict))


class RunnerConfig(BaseModel):
    """Engine-owned task-tier validation gate settings (FEAT-709)."""

    gate_overall_timeout_s: int = Field(default=600, ge=1, le=7200)
    same_seat_repair: bool = True


class RosterConfig(BaseModel):
    """Ordered roster + engine bounds (spec: wait ≤ 300 s)."""

    seats: List[RosterSeat] = Field(..., min_length=1)
    wait_timeout_max_s: int = Field(default=300, ge=10, le=300)
    smoke_timeout_s: int = Field(default=60, ge=5, le=300)
    lint: LintConfig = Field(default_factory=LintConfig)
    feedback: FeedbackConfig = Field(default_factory=FeedbackConfig)
    complexity: ComplexityPolicy = Field(default_factory=ComplexityPolicy)
    suspension_policy: SuspensionPolicy = Field(default_factory=SuspensionPolicy)
    runners: RunnerConfig = Field(default_factory=RunnerConfig)
    """FEAT-559: cooldown/summary-budget policy shared by every execution pool for this roster."""


class SeatProbeResult(BaseModel):
    """Outcome of probing one seat at first use (spec G8).

    `probe_*` fields (FEAT-559) are structured failure metadata for the
    ONE probe call that ran on this seat, so roster wiring need not infer
    a failure from prose. They are independent of `fallback_used`: a
    primary probe can fail (recorded here) while a configured fallback
    still succeeds, leaving `available=True`.
    """

    label: str
    kind: SeatKind
    backend: Optional[str] = None
    available: bool
    model_used: str = ""
    fallback_used: bool = False
    reason: str = ""
    probe_uid: str = ""
    probe_observed_at: str = ""
    probe_duration_s: float = 0.0
    probe_exception_class: str = ""
    weight: int = 1
    """The seat's effective scheduling weight (`RosterSeat.weight`)."""


class PlannedTask(BaseModel):
    """A task with its assigned seat inside one chunk."""

    task_id: str
    task_file: str
    title: str = ""
    seat_label: str
    native: bool = False
    backend: Optional[str] = None
    model: str = ""
    assessment_id: str = ""
    routing_band: Literal["trivial", "cheap_eligible", "plain_only"] | None = None


class PlanChunk(BaseModel):
    """One slice of the current wave, sized to at most `len(available_roster)`."""

    index: int = Field(..., ge=0)
    tasks: List[PlannedTask]


class OrphanBranch(BaseModel):
    """A `<feature>--TASK-NNN-a<n>` branch with no live job (design research S2)."""

    task_id: str
    branch: str
    worktree_path: str = ""
    commits: int = 0
    files: List[str] = Field(default_factory=list)


class CoderPlan(BaseModel):
    """`coder_plan` payload: next wave sliced into distinct-seat chunks."""

    feature_id: str
    feature: str
    feature_branch: str
    index_path: str
    pending: List[str]
    blocked: List[str]
    chunks: List[PlanChunk]
    roster: List[SeatProbeResult]
    orphan_branches: List[OrphanBranch]
    assessments: Dict[str, ComplexityAssessment] = Field(default_factory=dict)
    """Task ID to ComplexityAssessment mapping for this plan's tasks."""
    routing_blocks: List[ComplexityBlock] = Field(default_factory=list)
    """Routing blocks preventing dispatch of affected tasks."""
    execution_id: str = ""
    """FEAT-559: the execution this plan was cached under. Empty only for
    plans predating this feature; a new plan always carries its execution."""
    pool_generation: int = Field(default=0, ge=0)
    """Execution pool generation this plan was computed against; `run_chunk`
    rejects a stale plan (`plan_stale`) once the generation has moved on."""
    recovery_pending: List[str] = Field(default_factory=list)
    """FEAT-1039: attempt uids holding a captured snapshot that still awaits a recorded review decision."""
    suspension_summary: str = ""
    """FEAT-599 (FEAT-559 AC-12): same text as `ExecutionPoolView.suspension_summary` for this plan's
    execution pool; empty on the legacy (no execution) path."""


class AttemptRecord(BaseModel):
    """Per-attempt telemetry (spec G9, design research S8)."""

    attempt: int = Field(..., ge=1, le=20)
    seat_label: str
    backend: str = ""
    model: str = ""
    started_at: str
    ended_at: str = ""
    duration_s: float = 0.0
    usage: Dict[str, Any] = Field(default_factory=dict)
    error: str = ""
    development_output: Optional[DevelopmentOutput] = None
    """Validated coder response, including blockers, retained even when this attempt fails.

    This is coder-reported evidence, not proof of delivery. Older/native attempts
    and dispatches that fail before producing valid output leave it unset.
    """
    attempt_uid: str = ""
    """Globally unique id for this attempt, minted by the engine.

    The telemetry join key. `attempt` cannot serve: it restarts at 1 on every
    `_run_task` invocation (engine.py:592) while each chunk gets a fresh job id
    (jobs.py:30), so a task re-dispatched in a later job reuses the same
    number. Defaults empty; the engine sets it.
    """
    job_id: str = ""
    resolved_model: str = ""
    """The model the dispatcher actually resolved, which can differ from the
    roster seat's configured `model` via `_resolve_model`'s client fallbacks
    (dispatchers/llm.py:879)."""
    turns: int = 0
    terminal: str = "completed"
    """One of "completed", "failed" or "salvaged"."""
    error_class: str = ""
    """Exception type name only. The full message stays in `error` and never
    reaches the dataset."""
    declared_files: Optional[int] = None
    """Count of files the task declared, captured DURING the attempt: the task
    file lives in the worktree that /sdd-done removes."""
    declared_files_known: bool = False
    turns_with_unknown_usage: int = 0
    turn_series: List[Tuple[int, Optional[int], Optional[int]]] = Field(default_factory=list)
    """Per turn: (round_number, input_tokens or None, output_tokens or None)."""
    budget_report: Dict[str, Any] = Field(default_factory=dict)
    """BudgetReport.model_dump() when an observational ledger was bound."""
    assessment_id: str = ""
    """ComplexityAssessment ID for this attempt, enabling audit trail."""
    execution_id: str = ""
    """FEAT-559: the execution this attempt ran under. Empty for attempts
    recorded before this feature landed; new attempts always carry one."""
    validation_status: str = ""
    """FEAT-709: task-tier validation verdict status for this attempt; empty when no gate ran."""
    escalated_from: str = ""
    """FEAT-1040: label of the plain seat whose failure sent this standard task to a strong seat; empty otherwise."""
    routing_band: Literal["trivial", "cheap_eligible", "plain_only"] | None = None
    """FEAT-1047: routing band at reservation; None when unset or on historical records."""
    classification: Literal["standard", "complex", "unknown"] | None = None
    """FEAT-1047: assessment classification; None means not recorded."""
    total_points: int | None = Field(default=None, ge=0)
    """FEAT-1047: assessment score; None means unmeasured, which differs from a measured zero."""
    component_points: dict[str, Annotated[int, Field(ge=0, le=2)]] | None = None
    """FEAT-1047: per-metric points (0-2); None means unmeasured."""
    seat_tier: Literal["cheap", "plain", "strong"] | None = None
    """FEAT-1047: tier of the seat that ran the attempt; None on historical records."""
    dispatch_ordinal: int | None = Field(default=None, ge=1)
    """FEAT-1047: one-based actual dispatch count per execution and task; never a branch number."""


RecoveryState = Literal["empty", "captured", "capture_failed"]
"""FEAT-1039: ``empty`` = verified nothing to lose (hold released); ``captured`` = a complete private snapshot
exists and the attempt stays held for review; ``capture_failed`` = the snapshot is partial or unavailable and
the original work is retained untouched."""

RecoveryLayer = Literal["committed", "staged", "unstaged", "untracked", "ignored"]


class RecoveryBlob(BaseModel):
    """One privately stored piece of an attempt's delivery (metadata only; the bytes live outside Git)."""

    layer: RecoveryLayer
    kind: Literal["patch", "file", "symlink"]
    path: str = ""
    """Repo-relative path for a file/symlink blob; empty for a whole-layer patch."""
    blob: str = ""
    """Relative name of the stored blob inside the snapshot directory; empty for a symlink."""
    sha256: str = ""
    size: int = 0
    mode: int = 0
    link_target: str = ""


class RecoveryExcluded(BaseModel):
    """An item the capture deliberately did not store; it keeps the original attempt held."""

    layer: RecoveryLayer
    path: str
    reason: str


class RecoverySnapshot(BaseModel):
    """Immutable, content-addressed record of what a rejected attempt left behind (FEAT-1039)."""

    schema_version: int = 1
    attempt_uid: str
    task_id: str = ""
    branch: str = ""
    base_ref: str = ""
    head: str = ""
    complete: bool = True
    empty: bool = False
    blobs: List[RecoveryBlob] = Field(default_factory=list)
    excluded: List[RecoveryExcluded] = Field(default_factory=list)
    digest: str = ""
    """sha256 over the canonical blobs/excluded/head/base_ref, set by the capture."""


class RecoveryPathDisposition(BaseModel):
    """One reviewer decision for one captured (or excluded) path of a recovery snapshot."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(..., min_length=1, max_length=1024)
    layer: RecoveryLayer
    action: Literal["reuse", "exclude"]
    reason: str = Field(..., min_length=3, max_length=2000)


RecoveryDecision = Literal["adopt", "salvage", "repair", "redispatch", "discard", "reuse"]


class RecoveryResolution(BaseModel):
    """Complete review evidence for one recovery snapshot (FEAT-1039); bound to the retrieved report."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    report_ref: str = Field(..., min_length=8, max_length=128)
    snapshot_digest: str = Field(..., min_length=8, max_length=128)
    revision: int = Field(..., ge=1)
    request_id: str = Field(..., min_length=8, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    decision: RecoveryDecision
    reason: str = Field(..., min_length=3, max_length=2000)
    review_evidence: str = Field(..., min_length=3, max_length=4000)
    paths: List[RecoveryPathDisposition] = Field(..., min_length=1, max_length=2000)
    repair_unsuitable: str = Field("", max_length=2000)
    """FEAT-1050: why a repair on the original seat cannot fix this; required for `redispatch`."""
    remaining_work: str = Field("", max_length=4000)
    """FEAT-1050: what the salvaged subset leaves undone; required for `salvage` and the legacy `reuse`."""


class RecoveryReceipt(BaseModel):
    """Durable proof that a complete report was retrieved and a decision recorded (not proof of attention)."""

    model_config = ConfigDict(extra="forbid")

    attempt_uid: str
    request_id: str
    decision: RecoveryDecision
    state: Literal["resolved", "pending_transfer"]
    """``resolved`` only for a discard; every other choice stays held and pending transfer."""
    snapshot_digest: str
    revision: int
    report_ref: str
    reviewer_execution_id: str
    payload_digest: str
    path_count: int
    decided_at: str


class TaskResult(BaseModel):
    """Outcome of consolidating one task's latest attempt."""

    task_id: str
    outcome: TaskOutcome
    branch: str = ""
    worktree_path: str = ""
    attempts: List[AttemptRecord] = Field(default_factory=list)
    conflict_files: List[str] = Field(default_factory=list)
    unexpected_files: List[str] = Field(default_factory=list)
    diagnostics: str = ""
    development_output: Optional[DevelopmentOutput] = None
    lint: Optional[LintReport] = None
    native_retry: Optional["NativePrep"] = None
    """FEAT-588: native attempt-2 reservation for `retry_native` outcomes only."""
    job_id: str = ""
    """FEAT-1047: job running the MCP continuation, for `retry_dispatched` outcomes only."""
    validation: Optional[ValidationVerdictModel] = None
    """FEAT-709: engine task-tier validation verdict, when the gate ran."""
    recovery_state: Optional[RecoveryState] = None
    """FEAT-1039: set when an unaccepted attempt was inspected for recovery; the original outcome is unchanged."""
    attempt_uid: str = ""
    """FEAT-1039: the attempt whose delivery the recovery fields describe."""
    snapshot_digest: str = ""
    """FEAT-1039: digest of the private ``RecoverySnapshot`` (never its bytes)."""


class NativePrep(BaseModel):
    """Sub-worktree handed to `sdd-worker` for a `native` (Haiku) planned task."""

    task_id: str
    task_file: str
    branch: str
    worktree_path: str
    seat_label: str
    model: str = "haiku"
    effort: Optional[str] = None
    """Effort the orchestrator passes to the `Agent` tool (`low|medium|high|xhigh|max`); `None` keeps the
    session default. Resolved like MCP seats: strong_models (complex/unknown) -> seat -> unset."""
    attempt_uid: str = ""
    coder_feedback: str = ""
    validation_verdict: str = ""
    """FEAT-709: rendered verdict of the failed previous attempt (same-seat repair)."""
    experience_briefing: str = ""
    assessment_id: str = ""
    """ComplexityAssessment ID for native attempts, enabling attribution."""
    execution_id: str = ""
    """FEAT-559: the execution this native reservation belongs to."""
    bg_handle: Optional[str] = None
    """FEAT-584 M8/R8: opaque `coder_bg_status` handle registered for this native
    reservation's launch (never set for a legacy/no-execution call -- a
    `BackgroundRegistration` requires a real `execution_id`)."""


class CoderJob(BaseModel):
    """A running/finished chunk dispatch, tracked by the in-memory `JobTable`."""

    job_id: str
    feature_id: str
    chunk_task_ids: List[str]
    state: Literal["running", "done", "error"]
    started_at: str
    ended_at: str = ""
    tasks: List[TaskResult] = Field(default_factory=list)
    error: str = ""
    execution_id: str = ""
    """FEAT-559: the execution that dispatched this chunk. Empty only for
    jobs journaled before this feature; `JobTable.create` always requires
    one for new jobs (never minted implicitly)."""
    bg_handle: Optional[str] = None
    """FEAT-584 M8/R8: opaque `coder_bg_status` handle for this dispatch's own
    background registration -- `job_id` itself, never invented, and never set
    without a durable registry/real `execution_id` behind it."""


class CoderJobView(CoderJob):
    """A `CoderJob` snapshot plus its per-seat roll-up, as `coder_status`/`coder_wait` return it.

    `seats` is computed by `summary.summarize_job_seats` over this one job at
    read time — never journaled — so the orchestrator prints the Seats table
    from data instead of re-deriving it from `tasks[*].attempts[*]` by hand.
    """

    seats: List[SeatUsageSummary] = Field(default_factory=list)


class CleanupReport(BaseModel):
    """Result of `coder_cleanup` — sub-worktrees removed vs. kept for inspection."""

    removed: List[str] = Field(default_factory=list)
    kept: List[str] = Field(default_factory=list)


class PoolSeatView(BaseModel):
    """One seat's admission state inside an execution pool (spec §2 `PoolSeatView`).

    `configured_model`/`backend` are the roster's static configuration;
    `resolved_key` is the effective `ModelKey` once the seat has actually
    been probed/dispatched (absent before then). Runtime locks/conditions
    belong to the pool's own runtime object, never to this serialized view.
    """

    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=32)
    kind: SeatKind
    backend: Optional[str] = None
    configured_model: str = ""
    resolved_key: Optional[ModelKey] = None
    available: bool = False
    busy: bool = False
    suspended: bool = False
    probe_unavailable: bool = False
    reason: str = ""
    suspension_id: str = ""
    suspended_until: str = ""
    suspension_source: str = ""
    """FEAT-599 (FEAT-559 AC-12): `SuspensionRecord.source` of the incident that suspended this seat."""
    source_task_id: str = ""
    """FEAT-599: task id (or probe uid) whose attempt caused the suspension; empty when unattributed."""
    source_execution_id: str = ""
    """FEAT-599: execution that recorded the suspension."""
    weight: int = 1
    """The seat's effective scheduling weight (`RosterSeat.weight`)."""


class ExecutionPoolView(BaseModel):
    """`coder_begin_execution` / status payload: one execution's pool state (spec §2 `ExecutionPoolView`).

    Bound immutably to `(execution_id, feature_id, worktree_path)` for its
    whole lifetime; `generation` increments on every suspension so a stale
    cached plan can be rejected before it reaches admission.
    """

    model_config = ConfigDict(extra="forbid")

    execution_id: str = Field(..., min_length=1)
    feature_id: str = Field(..., min_length=1)
    worktree_path: str = Field(..., min_length=1)
    status: ExecutionStatus
    generation: int = Field(..., ge=0)
    seats: List[PoolSeatView] = Field(default_factory=list)
    fallback_required: bool = False
    fallback_reason: str = ""
    persisted: bool = True
    persistence_degraded: bool = False
    roster_warnings: List[str] = Field(default_factory=list)
    """FEAT-588 advisory notes about unavailable complex-task retry capacity."""
    recovery_pending: List[str] = Field(default_factory=list)
    """FEAT-1039: attempt uids holding a captured snapshot that still awaits a recorded review decision."""
    suspension_summary: str = ""
    """FEAT-599 (FEAT-559 AC-12): bounded `render_suspension_history()` text over every suspension this
    pool knows about (inherited from durable history + its own). Display only -- the pool's exclusion
    sets remain the selection authority."""

    _exec = field_validator("execution_id")(_check_uuid)


class ExecutionSnapshot(BaseModel):
    """Durable per-execution journal payload (spec §2 `ExecutionSnapshot`; architecture
    "Execution lifecycle, ownership and recovery" -- journaled under
    `<feature-worktree>/.sdd-coder/executions/<uuid>.json`).

    Carries everything a restart needs to replay: scope/fingerprint binding,
    admitted attempts, native reservations, outstanding jobs and both local
    (this execution's own) and inherited (durable, pre-existing) exclusions.
    """

    model_config = ConfigDict(extra="forbid")

    execution_id: str = Field(..., min_length=1)
    feature_id: str = Field(..., min_length=1)
    worktree_path: str = Field(..., min_length=1)
    roster_fingerprint: str = Field(..., min_length=1)
    rotation_anchors: List[str] = Field(default_factory=list)
    """Seat preceding the next turn in each nonempty reservation ring."""
    rotation_phase: Optional[Dict[str, int]] = None
    """label -> turns consumed in its ring's current weighted cycle; ``None`` in label-only snapshots."""
    admitted_attempts: Dict[str, str] = Field(default_factory=dict)
    """attempt_uid -> task_id."""
    native_reservations: Dict[str, str] = Field(default_factory=dict)
    """task_id -> reservation id."""
    outstanding_job_ids: List[str] = Field(default_factory=list)
    local_exclusions: List[ModelKey] = Field(default_factory=list)
    inherited_exclusions: List[ModelKey] = Field(default_factory=list)
    status: ExecutionStatus
    generation: int = Field(..., ge=0)

    _exec = field_validator("execution_id")(_check_uuid)


class CoderError(BaseModel):
    """A domain failure, closed to `ERROR_CODES`."""

    code: str
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("code")
    @classmethod
    def _known_code(cls, v: str) -> str:
        """Only codes from ERROR_CODES are allowed (closed set, spec §2)."""
        if v not in ERROR_CODES:
            raise ValueError(f"unknown error code {v!r}")
        return v


class CoderResult(BaseModel):
    """Tool envelope — mirrors parrot_tools OperationResult; core MUST NOT import parrot_tools."""

    status: Literal["ok", "error"]
    operation: str
    data: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[CoderError] = None
    elapsed_ms: int = Field(default=0, ge=0)


#: Canonical lowercase UUID (same pattern as `checkpoint.py`/`background.py`/`evidence.py`).
EXECUTION_ID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
EXECUTION_ID_DESCRIPTION = (
    "Canonical lowercase UUID4 identifying this worker execution; generate it with uuid.uuid4() "
    "(e.g. `python -c 'import uuid; print(uuid.uuid4())'`), never hand-write it. "
    "Reuse the same id for every call."
)


def _advertise_execution_id(schema: Dict[str, Any], _model: Any = None) -> None:
    """Make the JSON schema of every `_Args` model describe `execution_id` (format + pattern).

    The MCP client otherwise only sees the generic ``Parameter: execution_id`` text.
    """
    prop = schema.get("properties", {}).get("execution_id")
    if prop is not None:
        prop["description"] = EXECUTION_ID_DESCRIPTION
        prop["pattern"] = EXECUTION_ID_PATTERN


class _Args(BaseModel):
    """Base for every MCP tool argument model — no undeclared keys accepted (design research S6)."""

    model_config = ConfigDict(extra="forbid", json_schema_extra=_advertise_execution_id)


def _check_task_id(v: str) -> str:
    """Reject anything that is neither `TASK-<1-5 digits>` nor `HOTFIX-<KEY>-<1-5 digits>`.

    The second shape is a brief's local, unreserved task id (FEAT-698,
    `scripts/sdd/brief_meta.brief_task_id`); without it the MCP coder surface
    refuses every `/sdd-brief --split` task the engine would have accepted.
    """
    if not _TASK_ID_RE.fullmatch(v):
        raise ValueError(f"invalid task id {v!r}; expected TASK-<1-5 digits> or HOTFIX-<KEY>-<1-5 digits>")
    return v


def _check_task_ids(vs: List[str]) -> List[str]:
    """Apply `_check_task_id` to every element of a list."""
    return [_check_task_id(v) for v in vs]


def _check_abs(v: str) -> str:
    """Reject a non-absolute worktree path."""
    if not os.path.isabs(v):
        raise ValueError("worktree must be an absolute path")
    return v


class CoderPlanArgs(_Args):
    feature: str
    worktree: str
    execution_id: str = Field(..., min_length=1)
    _wt = field_validator("worktree")(_check_abs)
    _exec = field_validator("execution_id")(_check_uuid)


class CoderPlanRequestArgs(CoderPlanArgs):
    """`coder_plan` request arguments (FEAT-584 M3/R2): scope plus response projection.

    Deliberately split from `CoderPlanArgs` itself: `coder_begin_execution`
    reuses `CoderPlanArgs` directly, and `CoderRecordFeedbackArgs`/
    `CoderRecordReviewArgs`/`CoderRecordNativeObservationArgs` all inherit
    from it -- none of those may silently start accepting `response_mode`.
    """

    response_mode: Literal["full", "compact"] = "full"


class CoderRunChunkArgs(_Args):
    feature: str
    worktree: str
    task_ids: List[str] = Field(..., min_length=1)
    execution_id: str = Field(..., min_length=1)
    _wt = field_validator("worktree")(_check_abs)
    _tids = field_validator("task_ids")(_check_task_ids)
    _exec = field_validator("execution_id")(_check_uuid)


class CoderPrepareNativeArgs(_Args):
    feature: str
    worktree: str
    task_id: str
    execution_id: str = Field(..., min_length=1)
    _wt = field_validator("worktree")(_check_abs)
    _tid = field_validator("task_id")(_check_task_id)
    _exec = field_validator("execution_id")(_check_uuid)


class CoderMergeArgs(CoderPrepareNativeArgs):
    """Same shape as prepare_native."""


class CoderTaskContextArgs(CoderPrepareNativeArgs):
    """Same shape as prepare_native (FEAT-584 M1b/R1b) -- read-only, never allocates a worktree."""


class CoderDeliveryReportArgs(CoderPrepareNativeArgs):
    """Same shape as prepare_native (FEAT-584 M1b/R1b) -- read-only, never merges/validates/approves."""


class CoderRecoveryReportArgs(CoderPrepareNativeArgs):
    """`coder_recovery_report`: one page of the authorized snapshot of ``attempt_uid`` (read-only)."""

    attempt_uid: str = Field(..., pattern=ATTEMPT_UID_PATTERN)
    cursor: Optional[str] = Field(default=None, max_length=256)


class CoderResolveRecoveryArgs(CoderPrepareNativeArgs):
    """`coder_resolve_recovery`: record a reviewed decision for ``attempt_uid``."""

    attempt_uid: str = Field(..., pattern=ATTEMPT_UID_PATTERN)
    resolution: RecoveryResolution


class CoderRecordCandidateArgs(CoderPlanArgs):
    """Record a scoped local worker action."""

    action_id: str
    action: str = Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")
    origin: Literal["self", "fallback"]

    @field_validator("action_id")
    @classmethod
    def _action_uuid(cls, value: str) -> str:
        """Normalize the action identifier for replay."""
        return str(UUID(value))


class CoderCondenseValidationArgs(CoderPlanArgs):
    """Request condensation for a registered validation handle."""

    action_id: str
    bg_handle: str = Field(min_length=1)

    @field_validator("action_id")
    @classmethod
    def _action_uuid(cls, value: str) -> str:
        """Normalize the action identifier for replay."""
        return str(UUID(value))


class CoderRecordFeedbackArgs(CoderPlanArgs):
    """Record a worker-confirmed correction from a known coder attempt."""

    feedback: CoderFeedback


class CoderRecordReviewArgs(CoderPlanArgs):
    """Complete review measurement, including zero-fix deliveries."""

    review: CoderReview


class CoderWaitArgs(_Args):
    job_id: str
    timeout_seconds: int = Field(default=120, ge=1, le=300)
    response_mode: Literal["full", "compact"] = "full"


class CoderStatusArgs(_Args):
    job_id: str
    response_mode: Literal["full", "compact"] = "full"


class CoderReadArtifactArgs(_Args):
    """`coder_read_artifact` arguments (FEAT-584 M3/R2): opaque, execution-scoped only.

    `artifact_id` is never a filesystem path -- confinement to one
    execution's own evidence directory happens entirely inside
    `ExecutionEvidenceStore` (evidence.py), never here; this schema only
    bounds shape and type.
    """

    execution_id: str = Field(..., min_length=1)
    artifact_id: str = Field(..., min_length=1, max_length=128)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=8192, ge=1, le=16384)
    _exec = field_validator("execution_id")(_check_uuid)


class CoderCleanupArgs(_Args):
    feature: str
    worktree: str
    execution_id: str = Field(..., min_length=1)
    keep_conflicted: bool = True
    _wt = field_validator("worktree")(_check_abs)
    _exec = field_validator("execution_id")(_check_uuid)


class CoderFeedbackReportArgs(_Args):
    """`coder_feedback_report` arguments -- read-only and repository-wide.

    Deliberately split from `CoderPlanArgs` (FEAT-559): the feedback report
    never starts, resumes or requires an execution, unlike the other seven
    scoped orchestration/review tools.
    """

    feature: str
    worktree: str
    _wt = field_validator("worktree")(_check_abs)


class SuspendModelArgs(_Args):
    """`coder_suspend_model` arguments.

    The target model is resolved by the engine from `attempt_uid` -- the
    caller never names a model directly, so it cannot invent an arbitrary
    suspension target.
    """

    execution_id: str = Field(..., min_length=1)
    attempt_uid: str = Field(..., min_length=1, max_length=128)
    reason: SuspensionReason
    evidence_ref: str = Field(default="", max_length=300)
    _exec = field_validator("execution_id")(_check_uuid)


class CoderEndExecutionArgs(_Args):
    """`coder_end_execution` arguments (FEAT-559 TASK-3283).

    Deliberately minimal: `coder_begin_execution` reuses `CoderPlanArgs`
    (identical feature/worktree/execution_id shape); no other existing model
    has ONLY `execution_id`, so this one small class is unavoidable here --
    a disclosed exception to TASK-3283's own file scope (see its Completion
    Note), added in this ledger-adjacent models module rather than guessed
    into toolkit.py.
    """

    execution_id: str = Field(..., min_length=1)


class CoderBgStatusArgs(_Args):
    """`coder_bg_status` arguments (FEAT-584 M8/R8): opaque, execution-scoped read.

    `handle` is caller-opaque free text emitted only at registration time --
    never a PID or a path the model may invent -- so this schema only bounds
    its shape (non-empty), never its content.
    """

    execution_id: str = Field(..., min_length=1)
    handle: str = Field(..., min_length=1)
    since_revision: Optional[int] = Field(default=None, ge=0)
    tail_bytes: int = Field(default=2048, ge=0, le=4096)
    _exec = field_validator("execution_id")(_check_uuid)


class CoderBgWaitArgs(CoderBgStatusArgs):
    """`coder_bg_wait` arguments: `coder_bg_status`'s read plus a bounded blocking budget.

    Same opaque, execution-scoped handle contract as `CoderBgStatusArgs` (it is
    subclassed so the two can never drift); `timeout_seconds` mirrors
    `CoderWaitArgs`' own <=300s cap, so a blocking background wait is bounded
    exactly like a job wait.
    """

    timeout_seconds: int = Field(default=120, ge=1, le=300)


class CoderRunValidationArgs(_Args):
    """`coder_run_validation` arguments (FEAT-584 M8/R8): admits one protected, idempotent selection.

    `tier='task'` (FEAT-709) is admitted here but its *obligations* are not
    enforced here: exactly one `task_ids` entry, an `attempt_uid` this
    execution issued, and the engine-supplied fork SHA as `base_ref` are
    checked by `BackgroundRunner.run_validation` (`background.py`), which owns
    that rule. This model only stops the schema from refusing a request the
    toolkit's own signature advertises.
    """

    feature: str
    worktree: str
    execution_id: str = Field(..., min_length=1)
    task_ids: List[str] = Field(..., min_length=1)
    tier: Literal["task", "merge", "feature"]
    timeout_seconds: int = Field(..., ge=1, le=7200)
    request_id: str = Field(..., min_length=1)
    attempt_uid: Optional[str] = None
    _wt = field_validator("worktree")(_check_abs)
    _tids = field_validator("task_ids")(_check_task_ids)
    _exec = field_validator("execution_id")(_check_uuid)
    _attempt_uuid = field_validator("attempt_uid")(_check_uuid_optional)


class NativeObservation(BaseModel):
    """Typed `coder_record_native_observation.observation` payload (FEAT-584 spec §2 R3).

    Reports host-observed agent linkage and completion for an already-issued
    native attempt -- never authoritative acceptance, never a released
    reservation (the engine's own `record_native_observation` enforces that
    part; this model only enforces the payload's own shape).

    `started_at`/`ended_at` may both be omitted: the real span is unknown
    when only the arrival time of the result is known (spec: "El span real
    puede ser null"). A supplied pair must not be reversed -- no invented
    duration.
    """

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(..., min_length=1)
    task_id: str
    attempt_uid: str = Field(..., min_length=1)
    agent_id: str = Field(..., min_length=1)
    observed_at: datetime
    kind: Literal["dispatched", "finished"]
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    terminal: Optional[Literal["completed", "failed", "salvaged"]] = None
    evidence_ref: EvidenceRef

    _tid = field_validator("task_id")(_check_task_id)
    _attempt_uuid = field_validator("attempt_uid")(_check_uuid)
    _observed_utc = field_validator("observed_at")(_require_utc)
    _started_utc = field_validator("started_at")(_require_utc_optional)
    _ended_utc = field_validator("ended_at")(_require_utc_optional)

    @model_validator(mode="after")
    def _reject_reversed_span(self) -> "NativeObservation":
        """Reject an invented (reversed) span when both endpoints are supplied."""
        if self.started_at is not None and self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError(
                f"observation has a reversed span: ended_at {self.ended_at} < started_at {self.started_at}"
            )
        return self


class CoderRecordNativeObservationArgs(CoderPlanArgs):
    """`coder_record_native_observation` arguments; `observation` is a fully typed schema (spec R3)."""

    observation: NativeObservation
    _exec = field_validator("execution_id")(_check_uuid)
