"""DevLoop session-state model — AHP-style channels, actions & pure reducers.

Authoritative core for ``sdd/specs/agent-host-protocol-session-state.spec.md``
(FEAT-322). Protocol-agnostic: this module deliberately does NOT import
JSON-RPC, aiohttp or Redis. It defines the invariant layers that survive
whatever wire protocol wins (AHP, A2A, or in-house):

1. **State**   — ``DevLoopSessionState`` (per run) and ``RunRegistryState``
                 (root channel): immutable, authoritative, snapshot-able.
2. **Actions** — closed discriminated unions; the *only* mechanism of
                 mutation (``DevLoopAction`` for the session channel,
                 ``RootAction`` for the root channel).
3. **Reducers**— pure ``(state, action) -> state``; run identically host-side
                 and client-side (a future Svelte port mirrors this file 1:1).

Mapping from the current ad-hoc events:

    FlowEventPublisher            DispatchEvent.kind          Action here
    ─────────────────────         ─────────────────────       ─────────────────────
    flow.node_started         →   —                           NodeStarted
    flow.node_completed       →   —                           NodeCompleted
    flow.node_failed          →   —                           NodeFailed
    flow.node_skipped         →   —                           NodeSkipped
    —                             dispatch.queued             DispatchQueued
    —                             dispatch.started            DispatchStarted
    —                             dispatch.message             DispatchDelta
    —                             dispatch.tool_use           DispatchToolUse
    —                             dispatch.tool_result        DispatchToolResult
    —                             dispatch.output_invalid     DispatchOutputInvalid
    —                             dispatch.failed             DispatchFailed
    —                             dispatch.completed          DispatchCompleted
    (new — HITL)                                              GateOpened / GateResolved
    (new — lifecycle)                                         RunCreated / RunCancelled / RunClosed

Host-side sequencing contract (AHP-compatible; the host itself —
``SessionHost`` — and the migration shims land in a second pass, TASK-1849):

* Every accepted action is wrapped in an ``ActionEnvelope`` with a per-channel
  monotonically increasing ``server_seq`` (AHP ``serverSeq``) plus optional
  multi-client ``origin`` attribution (``ActionOrigin``) and a
  ``rejection_reason`` slot.
* ``subscribe(channel)`` → ``Snapshot(state, from_seq)`` + subsequent envelopes.
* Reconnect: client sends ``last_seen_server_seq``; host replays envelopes
  ``> last_seen`` from the retained log (Redis Stream keeps being the log —
  it just stops being the *state*).

HITL arbitration contract (the mutex analogy):

* ``GateResolved`` is only valid while the gate is ``pending``. The host
  validates *before* sequencing: the first client to resolve wins; later
  attempts are rejected with ``GateAlreadyResolvedError`` and never become
  actions. Reducers therefore never see a conflicting resolve — reducers
  stay total and non-raising.

Root channel (``parrot-root://``): a lightweight run catalogue —
``RunRegistryState`` tracks one ``RunSummary`` per run_id, mutated by
``RunAdded`` / ``RunSummaryChanged`` / ``RunRemoved`` through ``reduce_root``.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import (
    Annotated,
    Any,
    Callable,
    Dict,
    List,
    Literal,
    Optional,
    Tuple,
    Union,
)

from pydantic import BaseModel, ConfigDict, Field, field_validator

from parrot.bots.flows.core.gates import (
    AUTO_APPROVER,
    GateError,
    GateErrorCode,
    GateRecord,
    GateSpec,
    is_registered,
)

# ─────────────────────────────────────────────────────────────────────
# Channel URIs — neutral scheme. Mirrors AHP's channel *model* without
# claiming wire compatibility; the parrot-* -> ahp-* (or A2A task-id)
# mapping is owned exclusively by the future wire adapter.
# ─────────────────────────────────────────────────────────────────────

ROOT_CHANNEL = "parrot-root://"


def session_channel(run_id: str) -> str:
    """Return the channel URI for a dev-loop run (AHP session channel).

    Args:
        run_id: The run identifier (e.g. ``run-<hex8>`` or ``rev-<hex8>``).

    Returns:
        The ``parrot-session:/<run_id>`` channel URI.
    """
    return f"parrot-session:/{run_id}"


def terminal_channel(run_id: str, node_id: str) -> str:
    """Return the channel URI for a dispatch pty/stream (AHP terminal channel).

    Args:
        run_id: The run identifier.
        node_id: The node hosting the dispatch (e.g. ``"development"``).

    Returns:
        The ``parrot-terminal:/<run_id>/<node_id>`` channel URI.
    """
    return f"parrot-terminal:/{run_id}/{node_id}"


def changeset_channel(run_id: str) -> str:
    """Return the channel URI for the run's diff/PR view (AHP changeset channel).

    Args:
        run_id: The run identifier.

    Returns:
        The ``parrot-changeset:/<run_id>`` channel URI.
    """
    return f"parrot-changeset:/{run_id}"


# ─────────────────────────────────────────────────────────────────────
# Frozen base — house style: closed, deterministic contracts
# ─────────────────────────────────────────────────────────────────────


class _Frozen(BaseModel):
    """Shared base for all session-state models: frozen and closed."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# ─────────────────────────────────────────────────────────────────────
# State fragments (session channel)
# ─────────────────────────────────────────────────────────────────────

NodeId = Literal[
    "intent_classifier",
    "bug_intake",
    "research",
    "development",
    "qa",
    "deployment_handoff",
    "revision_handoff",
    "failure_handler",
    "close",
    # -- feature-mode topology (FEAT-378) --
    "planner",
    "synthesis",
    "feedback_router",
    "feature_handoff",
    # -- dev-flow intake topology (FEAT-412) --
    # Additive only: dev-flow reuses every node id above from "planner" on.
    "dev_intake",
    "ideation",
]

NodeStatus = Literal["idle", "running", "completed", "failed", "skipped"]

DispatchStatus = Literal["queued", "running", "completed", "failed", "output_invalid"]

RunPhase = Literal[
    "created",  # RunCreated accepted, flow not yet scheduled
    "running",  # at least one node running / more nodes pending
    "awaiting_gate",  # blocked on a pending ApprovalGate (HITL)
    "succeeded",  # close reached via deployment/revision handoff
    "failed",  # failure_handler terminal
    "cancelled",  # RunCancelled accepted
]

GateKind = Literal[
    "manual_criterion",  # QA ManualCriterion instructions
    "deployment_approval",  # gate before Jira → "Ready to Deploy"
    "revision_approval",  # gate before pushing a revision to the PR
    "plan_approval",  # optional: approve ResearchOutput plan
    "review_escalation",  # FEAT-375: adversarial-review ESCALATE disposition
    "open_questions",  # FEAT-412: dev-flow ideation Open Questions round
]

GateStatus = Literal["pending", "approved", "rejected", "expired"]


class DispatchState(_Frozen):
    """Reduced view of one dispatcher execution inside a node.

    Heavy payloads (full SDK messages, tool outputs) do NOT live here —
    AHP's lazy-loading rule: large content is stored by reference and
    fetched separately. The terminal channel carries the raw stream; the
    session state only keeps display-ready counters and the last error.
    """

    status: DispatchStatus
    dispatcher: str = ""  # "claude-code", "codex", ...
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    message_count: int = 0
    tool_use_count: int = 0
    last_error: str = ""
    terminal: str = ""  # terminal channel URI (content by reference)
    # -- FEAT-378 TASK-1927: dispatch telemetry harvest (v0.2 amendment) --
    # Optional so old persisted envelopes (pre-TASK-1927) still validate.
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cache_creation_input_tokens: Optional[int] = None
    cache_read_input_tokens: Optional[int] = None
    total_cost_usd: Optional[float] = None
    num_turns: Optional[int] = None
    duration_ms: Optional[int] = None
    # -- FEAT-496: per-seat detail, additive alongside the roll-up above --
    seats: Dict[str, "SeatState"] = Field(default_factory=dict)


class SeatState(_Frozen):
    """Per-seat detail under a node's DispatchState (FEAT-496).

    `NodeId` is a closed `Literal` (see module docstring / `_owning_node_id`
    in `dispatchers/_shared.py`), so a pooled worker's seat
    (``"development.w1"``) cannot be its own `NodeState`. This model is the
    chosen alternative: seat detail nests under the owning node's
    `DispatchState`, additive to the existing roll-up counters, so the
    roll-up semantics are unchanged and pre-FEAT-496 persisted envelopes
    (which never mention a seat) still validate.
    """

    seat: str
    task_id: str = ""
    task_title: str = ""
    agent: str = ""
    model: str = ""
    status: DispatchStatus = "queued"
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    message_count: int = 0
    tool_use_count: int = 0
    last_tool: str = ""
    last_summary: str = ""
    last_error: str = ""
    # Latest (throttled) reasoning snippet the seat published — claude-code
    # seats with extended thinking only; every other backend leaves it "".
    last_thinking: str = ""
    # Per-seat usage, accumulated from the seat's own dispatch/completed
    # actions (None = never reported; a pool seat may complete several).
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    duration_ms: Optional[int] = None
    completed_count: int = 0


#: Narrative phases a node reports through :class:`NodeProgress`.
ProgressPhase = Literal["started", "working", "finished"]

#: Upper bound on ``NodeState.progress`` — the narrative is a bounded
#: projection (AHP lazy-loading rule), never a history of every message.
PROGRESS_MAX = 50
PROGRESS_HEADLINE_MAX = 160
PROGRESS_DETAIL_MAX = 400


class NodeProgressEntry(_Frozen):
    """One node-authored narrative line (what it is about to do / did).

    Written by ``DevLoopNode.report_progress`` via :class:`NodeProgress`;
    ``headline`` is the one-liner the console shows, ``detail`` an optional
    second line. Both are clamped at the action boundary, so the projection
    can never grow past its display budget.
    """

    phase: ProgressPhase
    headline: str
    detail: str = ""
    ts: float = 0.0
    seat: str = ""
    task_id: str = ""


class NodeState(_Frozen):
    """Per-node projection of the flow graph."""

    node_id: NodeId
    status: NodeStatus = "idle"
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    error: str = ""
    dispatch: Optional[DispatchState] = None
    # Small, display-ready result summary (e.g. QAReport.passed, PR URL).
    # Full Pydantic results stay in FlowContext; state holds the projection.
    summary: Dict[str, str] = Field(default_factory=dict)
    # Human-readable narrative (bounded to PROGRESS_MAX entries): the
    # node's own "starting X" / "wave 2/3" / "finished: N files" lines.
    # Additive — pre-existing persisted envelopes never carry it.
    progress: List[NodeProgressEntry] = Field(default_factory=list)


class ApprovalGate(_Frozen):
    """A HITL gate: the run blocks until exactly one client resolves it.

    Deterministic contract: ``resolved_by``/``status`` are set at most once
    (host-validated). ``expires_at`` enables auto-expiry policies (e.g.
    escalate to ``escalation_assignee`` after N hours).
    """

    gate_id: str
    kind: GateKind
    node_id: NodeId  # node that opened the gate
    status: GateStatus = "pending"
    on_expiry: Literal["fail", "approve"] = "fail"
    # "fail"    → fail-closed: expiry sweep emits GateExpired (→ escalation).
    #             Mandatory for gates guarding irreversible/external effects
    #             (deployment_approval, blocking manual_criterion,
    #             revision_approval): silence ≠ consent.
    # "approve" → fail-open: expiry sweep emits GateResolved by
    #             "system:ttl-auto-approve" (advisory gates: plan_approval).
    title: str = ""
    instructions: str = ""  # e.g. ManualCriterion.instructions
    payload_ref: str = ""  # changeset/terminal URI with evidence
    opened_at: float = 0.0
    expires_at: Optional[float] = None
    resolved_by: str = ""  # client/user identity — audit trail
    resolved_at: Optional[float] = None
    comment: str = ""
    # -- FEAT-412: structured question/answer gates (kind="open_questions") --
    # Additive and defaulted so pre-FEAT-412 persisted envelopes still
    # validate (same precedent as DispatchState's TASK-1927 fields).
    # ONE gate carries ALL Open Questions of an ideation round (spec §8);
    # ``answers`` maps question -> answer and is folded on resolution.
    # Partial answers are allowed: unanswered questions stay open in the doc.
    questions: List[str] = Field(default_factory=list)
    answers: Dict[str, str] = Field(default_factory=dict)


class JudgeVerdict(_Frozen):
    """One judge's verdict within a QA round (feature-mode, FEAT-378).

    Recorded by :class:`JudgeVerdictRecorded` — one action per judge per
    QA round, so ``JudgePanelReviewDispatcher``'s N-judge majority review
    is fully auditable in session state.
    """

    judge_id: str
    backend: str = ""  # "claude-code", "codex", "gemini", ...
    model: str = ""
    passed: bool = False
    findings_count: int = 0
    summary: str = ""
    ts: float = 0.0


class FeedbackDecisionRecord(_Frozen):
    """Recorded ``FeedbackRouterNode`` decision for one QA round (FEAT-378)."""

    decision: Literal["retry", "escalate", "accept_with_notes"]
    dev_brief: str = ""
    notes: str = ""
    qa_attempt: int = 0
    ts: float = 0.0


class DocsArtifact(_Frozen):
    """Linked docs artifact for a run — feature page + wiki ingest (FEAT-378)."""

    docs_path: str = ""
    wiki_page_id: Optional[str] = None
    pr_url: Optional[str] = None
    ts: float = 0.0


# -- run-summary projections (changeset + per-seat usage) --------------
# Defined HERE (stdlib + pydantic only) and re-exported by ``models/base.py``,
# because this module must stay transport- and package-free while the
# bundle, the nodes and the console all need the same two shapes.


class ChangedFile(_Frozen):
    """One file in a run's :class:`ChangeSet` — the PR-style ``+/-`` row.

    ``status`` follows ``git diff --name-status`` letters (``A`` added,
    ``M`` modified, ``D`` deleted, ``R`` renamed, ``C`` copied, ``T`` type
    change) plus ``?`` for an untracked, not-yet-committed file. Binary
    files carry no line counts (``git diff --numstat`` prints ``-``), so
    ``binary=True`` with zero additions/deletions is an honest row, not an
    empty one.
    """

    path: str = Field(..., description="Repo-relative path (the NEW path for a rename).")
    additions: int = Field(default=0, ge=0)
    deletions: int = Field(default=0, ge=0)
    status: Literal["A", "M", "D", "R", "C", "T", "?"] = "M"
    binary: bool = False


class ChangeSet(_Frozen):
    """What a run touched, measured by git in the worktree — never self-reported.

    Computed by ``parrot.flows.dev_loop.nodes._changeset.compute_changeset``
    after development (and again by the handoff nodes right before the PR,
    so the docs-artifact commit is included). Lives in ``shared["changeset"]``
    and session state (``run/changesetRecorded``) rather than on
    ``DevelopmentOutput``, whose JSON schema is part of the coding
    sub-agent's prompt contract.
    """

    base_ref: str = Field(default="", description="Upstream the diff was taken against, e.g. 'origin/dev'.")
    head_ref: str = "HEAD"
    branch: str = ""
    worktree_path: str = ""
    files: List[ChangedFile] = Field(default_factory=list)
    total_additions: int = 0
    total_deletions: int = 0
    commits: int = Field(default=0, description="Commits on the branch beyond base_ref (`git rev-list --count`).")
    uncommitted: int = Field(default=0, description="Files with uncommitted (or untracked) changes at compute time.")
    computed_at: float = Field(default_factory=time.time)


class SeatUsageSummary(_Frozen):
    """One agent seat's roll-up for the run summary: tasks, retries, time, tokens.

    Built deterministically from the ``sdd-coder`` job journals
    (``<worktree>/.sdd-coder/jobs/*.json``, one ``AttemptRecord`` per
    attempt) by ``parrot.flows.dev_loop.sdd_coder.summary.summarize_job_seats``,
    or from the dev-agent pool's per-seat ``SeatState`` counters. Token
    fields stay ``None`` — and ``usage_known`` ``False`` — when no attempt on
    the seat reported usage (``codex`` CLI, native ``haiku`` seats); a
    fabricated ``0`` would read as "free".
    """

    seat: str = Field(..., description="Seat label ('qwen', 'codex-spark') or pool worker id ('development.w1').")
    backend: str = ""
    model: str = ""
    tasks_handled: List[str] = Field(default_factory=list, description="Distinct TASK ids the seat attempted.")
    tasks_merged: int = Field(default=0, description="Tasks whose final outcome on this seat was merged.")
    attempts: int = 0
    retries: int = Field(default=0, description="Attempts beyond the first for a task (attempt > 1).")
    failures: int = Field(default=0, description="Attempts that ended terminal='failed'.")
    duration_s: float = 0.0
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cost_usd: Optional[float] = None
    usage_known: bool = Field(default=False, description="At least one attempt reported provider token usage.")
    cost_source: str = Field(
        default="unavailable", description="Shared source of the known costs, or 'mixed' (FEAT-966)."
    )
    cost_coverage: str = Field(
        default="unknown", description="Coverage of cost_usd; 'partial' when not every attempt is known."
    )


class DevLoopSessionState(_Frozen):
    """Authoritative, immutable state tree for one dev-loop run.

    This is what ``subscribe(session_channel(run_id))`` snapshots. All
    fields are cheap to serialise; everything heavy is by-reference.
    """

    run_id: str
    channel: str
    revision: bool = False  # initial graph vs revision graph
    phase: RunPhase = "created"
    created_at: float = 0.0
    finished_at: Optional[float] = None
    # Intake projection (from WorkBrief — not the full model).
    work_kind: Literal["bug", "enhancement", "new_feature", ""] = ""
    summary: str = ""
    jira_issue_key: str = ""
    pr_url: str = ""
    nodes: Dict[str, NodeState] = Field(default_factory=dict)
    gates: Dict[str, ApprovalGate] = Field(default_factory=dict)
    cancel_requested_by: str = ""
    error: str = ""
    # -- feature-mode projections (FEAT-378) — keyed/appended by round --
    judge_verdicts: Dict[str, List[JudgeVerdict]] = Field(default_factory=dict)
    feedback_decisions: List[FeedbackDecisionRecord] = Field(default_factory=list)
    docs_artifacts: List[DocsArtifact] = Field(default_factory=list)
    # FEAT-377 (TASK-1910): bounded QA→development repair loop. Persisted via
    # QaAttemptRecorded so the attempt count is replayable via ``view=state``.
    qa_attempts: int = 0
    qa_notes: str = ""
    # Run-summary projections: what git says the run changed (recorded by
    # development, refreshed by the handoff right before the PR) and the
    # per-seat usage roll-up. Both additive/optional so every earlier
    # persisted envelope re-validates.
    changeset: Optional[ChangeSet] = None
    seat_usage: List[SeatUsageSummary] = Field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────
# Actions (session channel) — the closed discriminated union
# ─────────────────────────────────────────────────────────────────────


class _ActionBase(_Frozen):
    """Shared base for session-channel actions: carries a timestamp."""

    ts: float = Field(default_factory=time.time)


# -- run lifecycle ----------------------------------------------------


class RunCreated(_ActionBase):
    type: Literal["run/created"] = "run/created"
    run_id: str
    revision: bool = False
    work_kind: Literal["bug", "enhancement", "new_feature"] = "bug"
    summary: str = ""


class RunCancelled(_ActionBase):
    type: Literal["run/cancelled"] = "run/cancelled"
    requested_by: str


class RunClosed(_ActionBase):
    type: Literal["run/closed"] = "run/closed"
    outcome: Literal["succeeded", "failed"]
    jira_issue_key: str = ""
    pr_url: str = ""


# -- flow node lifecycle (maps FlowEventPublisher) --------------------


class NodeStarted(_ActionBase):
    type: Literal["node/started"] = "node/started"
    node_id: NodeId


class NodeCompleted(_ActionBase):
    type: Literal["node/completed"] = "node/completed"
    node_id: NodeId
    summary: Dict[str, str] = Field(default_factory=dict)


class NodeFailed(_ActionBase):
    type: Literal["node/failed"] = "node/failed"
    node_id: NodeId
    error: str = ""


class NodeSkipped(_ActionBase):
    type: Literal["node/skipped"] = "node/skipped"
    node_id: NodeId


class NodeProgress(_ActionBase):
    """A node narrates what it is about to do, is doing, or concluded.

    Authored by the node itself (``DevLoopNode.report_progress``), never
    derived from the SDK stream — so it says "Generating spec + task index
    from X" rather than "AssistantMessage". Text is clamped at validation
    so a careless caller cannot bloat the persisted envelope.
    """

    type: Literal["node/progress"] = "node/progress"
    node_id: NodeId
    phase: ProgressPhase = "working"
    headline: str = ""
    detail: str = ""
    seat: str = ""
    task_id: str = ""

    @field_validator("headline", mode="before")
    @classmethod
    def _clamp_headline(cls, value: Any) -> str:
        return " ".join(str(value or "").split())[:PROGRESS_HEADLINE_MAX]

    @field_validator("detail", mode="before")
    @classmethod
    def _clamp_detail(cls, value: Any) -> str:
        return str(value or "").strip()[:PROGRESS_DETAIL_MAX]


# -- dispatch lifecycle (maps DispatchEvent) --------------------------


class _DispatchAction(_ActionBase):
    node_id: NodeId
    # -- FEAT-496: seat/task identity, additive and optional so every
    # pre-FEAT-496 persisted ActionEnvelope (which never carries these)
    # still validates. `seat` is the raw dispatch seat ("development.w1"),
    # kept distinct from `node_id` (already rolled up to the owning node
    # by `_owning_node_id` before the action is built) so per-seat detail
    # can be folded without widening the closed `NodeId` Literal.
    seat: str = ""
    task_id: str = ""
    task_title: str = ""
    agent: str = ""
    model: str = ""
    summary: str = ""


class DispatchQueued(_DispatchAction):
    type: Literal["dispatch/queued"] = "dispatch/queued"
    dispatcher: str = ""


class DispatchStarted(_DispatchAction):
    type: Literal["dispatch/started"] = "dispatch/started"
    terminal: str = ""  # terminal channel URI


#: What a ``dispatch/delta`` message actually carried, so a console can
#: filter without guessing from raw keys: ``text``/``thinking`` are the
#: assistant's own words, ``system``/``result`` are SDK lifecycle frames,
#: ``empty`` is a content-less envelope (a bare UserMessage, for instance).
DeltaContentKind = Literal["text", "thinking", "system", "result", "empty"]


class DispatchDelta(_DispatchAction):
    """One SDK message arrived. Content lives on the terminal channel;
    the session state only bumps the counter (lazy loading).

    ``content_kind`` classifies the message (additive; every pre-existing
    envelope reads as ``"empty"``) and ``thinking`` carries the throttled
    reasoning snippet for claude-code seats — the ONE piece of message
    content the narrative view is allowed to keep, clamped to 400 chars.
    """

    type: Literal["dispatch/delta"] = "dispatch/delta"
    content_kind: DeltaContentKind = "empty"
    thinking: str = ""


class DispatchToolUse(_DispatchAction):
    type: Literal["dispatch/tool_use"] = "dispatch/tool_use"
    tool_name: str = ""


class DispatchToolResult(_DispatchAction):
    type: Literal["dispatch/tool_result"] = "dispatch/tool_result"


class DispatchOutputInvalid(_DispatchAction):
    type: Literal["dispatch/output_invalid"] = "dispatch/output_invalid"
    error: str = ""


class DispatchFailed(_DispatchAction):
    type: Literal["dispatch/failed"] = "dispatch/failed"
    error: str = ""


class DispatchCompleted(_DispatchAction):
    type: Literal["dispatch/completed"] = "dispatch/completed"
    # -- FEAT-378 TASK-1927: dispatch telemetry harvest (v0.2 amendment) --
    # Optional so old persisted envelopes (pre-TASK-1927) still validate.
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cache_creation_input_tokens: Optional[int] = None
    cache_read_input_tokens: Optional[int] = None
    total_cost_usd: Optional[float] = None
    num_turns: Optional[int] = None
    duration_ms: Optional[int] = None


# -- HITL gates (new capability) --------------------------------------


class GateOpened(_ActionBase):
    type: Literal["gate/opened"] = "gate/opened"
    gate: ApprovalGate  # status MUST be "pending"


class GateResolved(_ActionBase):
    """Host-arbitrated: sequenced only if the gate is still pending."""

    type: Literal["gate/resolved"] = "gate/resolved"
    gate_id: str
    resolution: Literal["approved", "rejected"]
    resolved_by: str
    comment: str = ""
    # FEAT-412: structured answers for an "open_questions" gate. Defaulted
    # so pre-FEAT-412 persisted envelopes re-validate; folded into the
    # gate by the reducer exactly like ``comment``.
    answers: Dict[str, str] = Field(default_factory=dict)


class GateExpired(_ActionBase):
    type: Literal["gate/expired"] = "gate/expired"
    gate_id: str


# -- projections from node results ------------------------------------


class JiraLinked(_ActionBase):
    type: Literal["run/jiraLinked"] = "run/jiraLinked"
    issue_key: str


class PullRequestLinked(_ActionBase):
    type: Literal["run/prLinked"] = "run/prLinked"
    pr_url: str
    changeset: str = ""  # changeset channel URI


class ChangesetRecorded(_ActionBase):
    """Git-measured file list for the run (``+/-`` per file, commits).

    Recorded once development reconciles ``files_changed`` and again by
    the handoff node right before the PR (so the docs-artifact commit is
    in). The reducer REPLACES — the latest measurement is the truth.
    """

    type: Literal["run/changesetRecorded"] = "run/changesetRecorded"
    changeset: ChangeSet


class SeatUsageRecorded(_ActionBase):
    """Per-seat roll-up (tasks, retries, duration, tokens) for the summary.

    Emitted by ``DevelopmentNode`` from the ``sdd-coder`` job journals or
    the pool's seat counters. The reducer REPLACES the list.
    """

    type: Literal["development/seatUsageRecorded"] = "development/seatUsageRecorded"
    seats: List[SeatUsageSummary] = Field(default_factory=list)


# -- feature-mode projections (new capability, FEAT-378) ---------------


class JudgeVerdictRecorded(_ActionBase):
    """One judge's verdict inside a QA round (``JudgePanelReviewDispatcher``).

    Keyed by ``round`` so retries accumulate a fresh list rather than
    overwriting the previous panel's verdicts.
    """

    type: Literal["feature/judgeVerdictRecorded"] = "feature/judgeVerdictRecorded"
    round: str  # QA round identifier the verdict belongs to
    judge_id: str
    backend: str = ""
    model: str = ""
    passed: bool = False
    findings_count: int = 0
    summary: str = ""


class FeedbackDecisionRecorded(_ActionBase):
    type: Literal["feature/feedbackDecisionRecorded"] = "feature/feedbackDecisionRecorded"
    decision: Literal["retry", "escalate", "accept_with_notes"]
    dev_brief: str = ""
    notes: str = ""
    qa_attempt: int = 0


class DocsArtifactLinked(_ActionBase):
    type: Literal["feature/docsArtifactLinked"] = "feature/docsArtifactLinked"
    docs_path: str = ""
    wiki_page_id: Optional[str] = None
    pr_url: Optional[str] = None


class QaAttemptRecorded(_ActionBase):
    """Recorded each time QA fails and a repair retry is dispatched
    (FEAT-377 TASK-1910 — G1 bounded QA→development repair loop).

    Note: the spec's §2 Data Models sketch names this action's `type`
    literal ``"qa_attempt_recorded"``; every other action in this union
    follows a strict ``"<namespace>/camelCase"`` convention (e.g.
    ``"run/jiraLinked"``), so this uses ``"run/qaAttemptRecorded"``
    instead for consistency — semantically identical, no reducer dispatch
    anywhere parses the string structurally.
    """

    type: Literal["run/qaAttemptRecorded"] = "run/qaAttemptRecorded"
    attempt: int  # 1-based attempt that just failed
    qa_notes: str = ""  # condensed QAReport failure summary


DevLoopAction = Annotated[
    Union[
        RunCreated,
        RunCancelled,
        RunClosed,
        NodeStarted,
        NodeCompleted,
        NodeFailed,
        NodeSkipped,
        NodeProgress,
        DispatchQueued,
        DispatchStarted,
        DispatchDelta,
        DispatchToolUse,
        DispatchToolResult,
        DispatchOutputInvalid,
        DispatchFailed,
        DispatchCompleted,
        GateOpened,
        GateResolved,
        GateExpired,
        JiraLinked,
        PullRequestLinked,
        ChangesetRecorded,
        SeatUsageRecorded,
        QaAttemptRecorded,
        JudgeVerdictRecorded,
        FeedbackDecisionRecorded,
        DocsArtifactLinked,
    ],
    Field(discriminator="type"),
]


# ─────────────────────────────────────────────────────────────────────
# Envelope & snapshot (AHP-aligned; extends the design sketch with
# multi-client attribution — spec §2)
# ─────────────────────────────────────────────────────────────────────


class ActionOrigin(_Frozen):
    """Multi-client attribution for an accepted action (AHP common type)."""

    client_id: str
    client_seq: int


class ActionEnvelope(_Frozen):
    """Wire-agnostic envelope — mirrors AHP's ActionEnvelope."""

    channel: str
    server_seq: int
    action: DevLoopAction
    origin: Optional[ActionOrigin] = None
    rejection_reason: str = ""


class Snapshot(_Frozen):
    """``subscribe()`` result — state + the seq it corresponds to."""

    channel: str
    state: DevLoopSessionState
    from_seq: int


# ─────────────────────────────────────────────────────────────────────
# Root channel (``parrot-root://``) — run catalogue (spec §2, proposal U2)
# ─────────────────────────────────────────────────────────────────────


class RunSummary(_Frozen):
    """Small, display-ready projection of a run for the root catalogue."""

    run_id: str
    phase: RunPhase
    work_kind: str = ""
    summary: str = ""
    jira_issue_key: str = ""
    pr_url: str = ""
    pending_gate_count: int = 0
    created_at: float = 0.0
    finished_at: Optional[float] = None
    parked: bool = Field(
        default=False,
        description=(
            "FEAT-377 TASK-1917 (G6): True while this run has released its "
            "FLOW_MAX_CONCURRENT_RUNS slot to await a gate "
            "(DEV_LOOP_GATE_PARK=true). Orthogonal to `phase` — a run can "
            "be `awaiting_gate` (session-state phase) while still holding "
            "its slot when parking is disabled."
        ),
    )


class RunRegistryState(_Frozen):
    """Authoritative state tree for the root channel (run catalogue)."""

    channel: str = ROOT_CHANNEL
    runs: Dict[str, RunSummary] = Field(default_factory=dict)


class _RootActionBase(_Frozen):
    """Shared base for root-channel actions: carries a timestamp."""

    ts: float = Field(default_factory=time.time)


class RunAdded(_RootActionBase):
    type: Literal["root/runAdded"] = "root/runAdded"
    summary: RunSummary


class RunSummaryChanged(_RootActionBase):
    type: Literal["root/runSummaryChanged"] = "root/runSummaryChanged"
    summary: RunSummary


class RunRemoved(_RootActionBase):
    type: Literal["root/runRemoved"] = "root/runRemoved"
    run_id: str


class RunParked(_RootActionBase):
    """FEAT-377 TASK-1917 (G6): a run released its concurrency slot to
    await a gate. Applied by ``DevLoopRunner`` when
    ``DEV_LOOP_GATE_PARK=true`` and the FIRST gate for this run opens
    (a run with multiple concurrently-pending gates parks once, on the
    0->1 transition)."""

    type: Literal["root/runParked"] = "root/runParked"
    run_id: str


class RunResumed(_RootActionBase):
    """FEAT-377 TASK-1917 (G6): a parked run re-acquired its concurrency
    slot — applied on the LAST pending gate's resolution (the 1->0
    transition), whether by explicit approval/rejection or TTL expiry."""

    type: Literal["root/runResumed"] = "root/runResumed"
    run_id: str


RootAction = Annotated[
    Union[RunAdded, RunSummaryChanged, RunRemoved, RunParked, RunResumed],
    Field(discriminator="type"),
]


# ─────────────────────────────────────────────────────────────────────
# Exceptions — HITL gate arbitration (raised by SessionHost, TASK-1849)
# ─────────────────────────────────────────────────────────────────────


class GateNotFoundError(KeyError):
    """Raised when a command targets a ``gate_id`` that does not exist."""


class GateAlreadyResolvedError(RuntimeError):
    """Second (and later) resolve attempts on a gate — first one won.

    Carries the resolver identity/status in the exception message so
    callers can surface a 409-style conflict with resolver attribution.
    """


# ─────────────────────────────────────────────────────────────────────
# Reducers — pure, total, non-raising
# ─────────────────────────────────────────────────────────────────────

_TERMINAL_PHASES: frozenset = frozenset({"succeeded", "failed", "cancelled"})


def _with_node(state: DevLoopSessionState, node_id: str, **changes) -> DevLoopSessionState:
    """Return ``state`` with ``node_id``'s :class:`NodeState` updated.

    Creates the node projection on first touch (default ``idle`` state)
    so events can arrive in any order without raising.
    """
    node = state.nodes.get(node_id, NodeState(node_id=node_id))  # type: ignore[arg-type]
    nodes = {**state.nodes, node_id: node.model_copy(update=changes)}
    return state.model_copy(update={"nodes": nodes})


def _with_dispatch(state: DevLoopSessionState, node_id: str, **changes) -> DevLoopSessionState:
    """Return ``state`` with ``node_id``'s :class:`DispatchState` updated."""
    node = state.nodes.get(node_id, NodeState(node_id=node_id))  # type: ignore[arg-type]
    dispatch = node.dispatch or DispatchState(status="queued")
    node = node.model_copy(update={"dispatch": dispatch.model_copy(update=changes)})
    return state.model_copy(update={"nodes": {**state.nodes, node_id: node}})


def _fold_seat_from_action(
    state: DevLoopSessionState,
    action: "_DispatchAction",
    *,
    message_delta: bool = False,
    tool_use_delta: bool = False,
) -> DevLoopSessionState:
    """Additively fold per-seat detail from a dispatch action (FEAT-496).

    No-op when the action carries no ``seat`` — every pre-FEAT-496 action
    and every single-agent (non-pooled) dispatch falls through
    byte-identically, since ``seat`` defaults to ``""``. Keeps the existing
    roll-up counters on ``DispatchState`` untouched; this only ever writes
    into ``DispatchState.seats``.

    Args:
        state: The state already updated by the roll-up fold
            (``_with_dispatch``) for this action.
        action: The dispatch action being folded.
        message_delta: Bump the seat's ``message_count`` by one.
        tool_use_delta: Bump the seat's ``tool_use_count`` by one.

    Returns:
        ``state`` with the seat entry created/updated, or ``state``
        unchanged when the action carries no seat.
    """
    seat = getattr(action, "seat", "") or ""
    if not seat:
        return state
    node_id = action.node_id
    node = state.nodes.get(node_id, NodeState(node_id=node_id))  # type: ignore[arg-type]
    dispatch = node.dispatch or DispatchState(status="queued")
    prior = dispatch.seats.get(seat, SeatState(seat=seat))

    changes: Dict[str, Any] = {}
    task_id = getattr(action, "task_id", "") or ""
    if task_id:
        changes["task_id"] = task_id
    task_title = getattr(action, "task_title", "") or ""
    if task_title:
        changes["task_title"] = task_title
    agent = getattr(action, "agent", "") or ""
    if agent:
        changes["agent"] = agent
    model = getattr(action, "model", "") or ""
    if model:
        changes["model"] = model
    summary = getattr(action, "summary", "") or ""
    if summary:
        changes["last_summary"] = summary[:160]
    tool_name = getattr(action, "tool_name", "") or ""
    if tool_name:
        changes["last_tool"] = tool_name
    error = getattr(action, "error", "") or ""
    if error:
        changes["last_error"] = error[:500]
    thinking = getattr(action, "thinking", "") or ""
    if thinking:
        changes["last_thinking"] = thinking[:PROGRESS_DETAIL_MAX]

    t = action.type
    if t == "dispatch/queued":
        changes["status"] = "queued"
    elif t == "dispatch/started":
        changes["status"] = "running"
        changes["started_at"] = action.ts
    elif t == "dispatch/failed":
        changes["status"] = "failed"
        changes["finished_at"] = action.ts
    elif t == "dispatch/output_invalid":
        changes["status"] = "output_invalid"
    elif t == "dispatch/completed":
        changes["status"] = "completed"
        changes["finished_at"] = action.ts
        changes["completed_count"] = prior.completed_count + 1
        changes["input_tokens"] = _add_optional(prior.input_tokens, getattr(action, "input_tokens", None))
        changes["output_tokens"] = _add_optional(prior.output_tokens, getattr(action, "output_tokens", None))
        changes["duration_ms"] = _add_optional(prior.duration_ms, getattr(action, "duration_ms", None))
    if message_delta:
        changes["message_count"] = prior.message_count + 1
    if tool_use_delta:
        changes["tool_use_count"] = prior.tool_use_count + 1

    updated_seat = prior.model_copy(update=changes)
    seats = {**dispatch.seats, seat: updated_seat}
    node = node.model_copy(update={"dispatch": dispatch.model_copy(update={"seats": seats})})
    return state.model_copy(update={"nodes": {**state.nodes, node_id: node}})


def _add_optional(previous, incoming):
    """Sum two optional numbers, keeping "unreported" distinct from zero.

    Args:
        previous: The value already on the dispatch record, or ``None``.
        incoming: The value carried by the action, or ``None``.

    Returns:
        Their sum; the non-``None`` one when only one is reported; and
        ``None`` when neither is — never a fabricated ``0``.
    """
    if incoming is None:
        return previous
    if previous is None:
        return incoming
    return previous + incoming


def _recompute_phase(state: DevLoopSessionState) -> DevLoopSessionState:
    """Derive ``phase`` after gate transitions. Terminal phases are sticky."""
    if state.phase in _TERMINAL_PHASES:
        return state
    pending = any(g.status == "pending" for g in state.gates.values())
    phase: RunPhase = "awaiting_gate" if pending else "running"
    return state.model_copy(update={"phase": phase})


def reduce(  # noqa: C901 — a flat, exhaustive match is the point
    state: DevLoopSessionState, action: DevLoopAction
) -> DevLoopSessionState:
    """Pure reducer: ``(state, action) -> new_state``.

    Total over the action union; unknown/late actions against terminal
    states degrade to no-ops rather than raising (host validation is the
    layer that rejects — the reducer only folds).

    Args:
        state: The current session state.
        action: The action to fold.

    Returns:
        The new session state. ``fold(log) == state`` is the invariant
        this function must uphold under any action sequence.
    """
    t = action.type

    # -- run lifecycle
    if t == "run/created":
        # Terminal-sticky (FEAT-322 TASK-1850): a late/duplicate run/created
        # replayed against an already-terminal state must not resurrect the
        # phase — mirrors the guard already on run/cancelled below.
        if state.phase in _TERMINAL_PHASES:
            return state
        return state.model_copy(
            update={
                "phase": "running",
                "created_at": action.ts,
                "revision": action.revision,
                "work_kind": action.work_kind,
                "summary": action.summary,
            }
        )
    if t == "run/cancelled":
        if state.phase in _TERMINAL_PHASES:
            return state
        return state.model_copy(
            update={
                "phase": "cancelled",
                "cancel_requested_by": action.requested_by,
                "finished_at": action.ts,
            }
        )
    if t == "run/closed":
        # Terminal-sticky (FEAT-322 TASK-1850): a late/duplicate run/closed
        # against an already-terminal state must not flip the phase again
        # (e.g. failed -> succeeded) — same guard as run/created/cancelled.
        if state.phase in _TERMINAL_PHASES:
            return state
        return state.model_copy(
            update={
                "phase": action.outcome,
                "finished_at": action.ts,
                "jira_issue_key": action.jira_issue_key or state.jira_issue_key,
                "pr_url": action.pr_url or state.pr_url,
            }
        )

    # -- node lifecycle
    if t == "node/started":
        return _with_node(state, action.node_id, status="running", started_at=action.ts, error="")
    if t == "node/completed":
        return _with_node(state, action.node_id, status="completed", finished_at=action.ts, summary=action.summary)
    if t == "node/failed":
        new = _with_node(state, action.node_id, status="failed", finished_at=action.ts, error=action.error)
        return new.model_copy(update={"error": action.error})
    if t == "node/skipped":
        return _with_node(state, action.node_id, status="skipped")
    if t == "node/progress":
        node = state.nodes.get(action.node_id)
        prior = list(node.progress) if node else []
        entry = NodeProgressEntry(
            phase=action.phase,
            headline=action.headline,
            detail=action.detail,
            ts=action.ts,
            seat=action.seat,
            task_id=action.task_id,
        )
        return _with_node(state, action.node_id, progress=[*prior, entry][-PROGRESS_MAX:])

    # -- dispatch lifecycle
    if t == "dispatch/queued":
        new_state = _with_dispatch(state, action.node_id, status="queued", dispatcher=action.dispatcher)
        return _fold_seat_from_action(new_state, action)
    if t == "dispatch/started":
        new_state = _with_dispatch(
            state, action.node_id, status="running", started_at=action.ts, terminal=action.terminal
        )
        return _fold_seat_from_action(new_state, action)
    if t == "dispatch/delta":
        node = state.nodes.get(action.node_id)
        count = node.dispatch.message_count if node and node.dispatch else 0
        new_state = _with_dispatch(state, action.node_id, message_count=count + 1)
        return _fold_seat_from_action(new_state, action, message_delta=True)
    if t == "dispatch/tool_use":
        node = state.nodes.get(action.node_id)
        count = node.dispatch.tool_use_count if node and node.dispatch else 0
        new_state = _with_dispatch(state, action.node_id, tool_use_count=count + 1)
        return _fold_seat_from_action(new_state, action, tool_use_delta=True)
    if t == "dispatch/tool_result":
        # counters only on tool_use; result content is by-ref. Still fold
        # seat detail (e.g. is_error / last_summary) when labelled.
        return _fold_seat_from_action(state, action)
    if t == "dispatch/output_invalid":
        new_state = _with_dispatch(state, action.node_id, status="output_invalid", last_error=action.error)
        return _fold_seat_from_action(new_state, action)
    if t == "dispatch/failed":
        new_state = _with_dispatch(
            state, action.node_id, status="failed", finished_at=action.ts, last_error=action.error
        )
        return _fold_seat_from_action(new_state, action)
    if t == "dispatch/completed":
        # Accumulate rather than assign. A node can complete several
        # dispatches: every worker of a dev-agent pool rolls up to the
        # `development` node, and a QA repair loop redispatches the same
        # node a second time. Assigning made the node report only the LAST
        # dispatch's spend — the node-level twin of the seat-level
        # "Finding 2" the FEAT-479 ledger fixed by appending. Single
        # dispatch per node (every pre-pool path) folds identically, since
        # summing onto an absent previous value is that value.
        node = state.nodes.get(action.node_id)
        prev = node.dispatch if node else None
        new_state = _with_dispatch(
            state,
            action.node_id,
            status="completed",
            finished_at=action.ts,
            input_tokens=_add_optional(getattr(prev, "input_tokens", None), action.input_tokens),
            output_tokens=_add_optional(getattr(prev, "output_tokens", None), action.output_tokens),
            cache_creation_input_tokens=_add_optional(
                getattr(prev, "cache_creation_input_tokens", None), action.cache_creation_input_tokens
            ),
            cache_read_input_tokens=_add_optional(
                getattr(prev, "cache_read_input_tokens", None), action.cache_read_input_tokens
            ),
            total_cost_usd=_add_optional(getattr(prev, "total_cost_usd", None), action.total_cost_usd),
            num_turns=_add_optional(getattr(prev, "num_turns", None), action.num_turns),
            duration_ms=_add_optional(getattr(prev, "duration_ms", None), action.duration_ms),
        )
        return _fold_seat_from_action(new_state, action)

    # -- gates (HITL)
    if t == "gate/opened":
        gates = {**state.gates, action.gate.gate_id: action.gate}
        return _recompute_phase(state.model_copy(update={"gates": gates}))
    if t == "gate/resolved":
        gate = state.gates.get(action.gate_id)
        if gate is None or gate.status != "pending":
            return state  # host should have rejected; reducer stays total
        gate = gate.model_copy(
            update={
                "status": action.resolution,
                "resolved_by": action.resolved_by,
                "resolved_at": action.ts,
                "comment": action.comment,
                # FEAT-412: fold structured answers exactly like ``comment``.
                # Empty for every non-``open_questions`` gate, so the previous
                # (empty) value is preserved byte-identically.
                "answers": dict(action.answers),
            }
        )
        gates = {**state.gates, gate.gate_id: gate}
        return _recompute_phase(state.model_copy(update={"gates": gates}))
    if t == "gate/expired":
        gate = state.gates.get(action.gate_id)
        if gate is None or gate.status != "pending":
            return state
        gates = {**state.gates, gate.gate_id: gate.model_copy(update={"status": "expired"})}
        return _recompute_phase(state.model_copy(update={"gates": gates}))

    # -- projections
    if t == "run/jiraLinked":
        return state.model_copy(update={"jira_issue_key": action.issue_key})
    if t == "run/prLinked":
        return state.model_copy(update={"pr_url": action.pr_url})
    if t == "run/changesetRecorded":
        return state.model_copy(update={"changeset": action.changeset})
    if t == "development/seatUsageRecorded":
        return state.model_copy(update={"seat_usage": list(action.seats)})

    # -- feature-mode projections (FEAT-378)
    if t == "feature/judgeVerdictRecorded":
        verdict = JudgeVerdict(
            judge_id=action.judge_id,
            backend=action.backend,
            model=action.model,
            passed=action.passed,
            findings_count=action.findings_count,
            summary=action.summary,
            ts=action.ts,
        )
        round_verdicts = state.judge_verdicts.get(action.round, [])
        judge_verdicts = {
            **state.judge_verdicts,
            action.round: [*round_verdicts, verdict],
        }
        return state.model_copy(update={"judge_verdicts": judge_verdicts})
    if t == "feature/feedbackDecisionRecorded":
        record = FeedbackDecisionRecord(
            decision=action.decision,
            dev_brief=action.dev_brief,
            notes=action.notes,
            qa_attempt=action.qa_attempt,
            ts=action.ts,
        )
        return state.model_copy(update={"feedback_decisions": [*state.feedback_decisions, record]})
    if t == "feature/docsArtifactLinked":
        artifact = DocsArtifact(
            docs_path=action.docs_path,
            wiki_page_id=action.wiki_page_id,
            pr_url=action.pr_url,
            ts=action.ts,
        )
        return state.model_copy(update={"docs_artifacts": [*state.docs_artifacts, artifact]})

    # -- QA repair loop (FEAT-377 TASK-1910)
    if t == "run/qaAttemptRecorded":
        return state.model_copy(
            update={
                "qa_attempts": action.attempt,
                "qa_notes": action.qa_notes,
            }
        )

    return state  # forward-compat: unknown action → no-op


def reduce_root(state: RunRegistryState, action: RootAction) -> RunRegistryState:
    """Pure reducer for the root channel (run catalogue).

    Total and non-raising, mirroring :func:`reduce`: an unknown/late
    ``root/runRemoved`` for a run_id not in ``state.runs`` is a no-op.

    Args:
        state: The current run-registry state.
        action: The root action to fold.

    Returns:
        The new run-registry state.
    """
    t = action.type

    if t == "root/runAdded" or t == "root/runSummaryChanged":
        runs = {**state.runs, action.summary.run_id: action.summary}
        return state.model_copy(update={"runs": runs})
    if t == "root/runRemoved":
        if action.run_id not in state.runs:
            return state  # unknown run removal = no-op
        runs = {k: v for k, v in state.runs.items() if k != action.run_id}
        return state.model_copy(update={"runs": runs})
    if t == "root/runParked" or t == "root/runResumed":
        # FEAT-377 TASK-1917: a late/unknown run_id (e.g. already removed)
        # is a no-op — mirrors runRemoved's guard above.
        existing = state.runs.get(action.run_id)
        if existing is None:
            return state
        updated = existing.model_copy(update={"parked": t == "root/runParked"})
        runs = {**state.runs, action.run_id: updated}
        return state.model_copy(update={"runs": runs})

    return state  # forward-compat: unknown action → no-op


# ─────────────────────────────────────────────────────────────────────
# Host-side sequencing + gate arbitration (the AHP "mutex")
# ─────────────────────────────────────────────────────────────────────


class _SessionGateStore:
    """Session-scoped in-memory store used by the synchronous dev-loop host.

    ``SessionHost.resolve_gate`` / ``expire_due_gates`` are synchronous and sequenced through ``apply``, while
    ``GateHost`` is async, so the legacy host applies the same transitions to these ``GateRecord`` objects itself
    (sharing ``AUTO_APPROVER``) instead of delegating. Keep the two in step when changing expiry policy.
    """

    def __init__(self) -> None:
        """Initialize an empty gate record mapping."""
        self.records: Dict[str, GateRecord] = {}

    async def put(self, record: GateRecord) -> None:
        """Persist one gate record in memory."""
        self.records[record.gate_id] = record

    async def compare_and_put(self, record: GateRecord, *, expected_status: str) -> bool:
        """Store ``record`` iff the stored record has ``expected_status`` (no await between check and write)."""
        current = self.records.get(record.gate_id)
        if current is None or current.status != expected_status:
            return False
        self.records[record.gate_id] = record
        return True

    async def get(self, gate_id: str) -> Optional[GateRecord]:
        """Return a gate record by identifier."""
        return self.records.get(gate_id)

    async def pending(self, owner: Optional[str] = None) -> List[GateRecord]:
        """Return pending records, optionally restricted to an owner."""
        return [
            record
            for record in self.records.values()
            if record.status == "pending" and (owner is None or record.owner == owner)
        ]


class SessionHost:
    """Minimal authoritative host for one session channel.

    Responsibilities (per AHP): hold the state tree, validate commands,
    sequence accepted actions with ``server_seq``, retain the envelope log
    for replay, and let gate-opening nodes ``await`` a gate's resolution.
    Transport (WS/REST) and persistence (Redis XADD of the envelope) plug
    in via ``on_envelope`` — this class stays pure-ish and NEVER imports
    redis/aiohttp itself.

    NOT thread-safe by design: one host per run, driven from the runner's
    event loop (single-writer). Multi-client writes arrive as commands and
    are serialised here — that's the whole point.
    """

    def __init__(
        self,
        run_id: str,
        *,
        on_envelope: Optional[Callable[[ActionEnvelope], None]] = None,
    ) -> None:
        """Initialize a fresh host for ``run_id``.

        Args:
            run_id: The run this host is authoritative for.
            on_envelope: Optional sink invoked with every accepted
                :class:`ActionEnvelope` (e.g. XADD to
                ``flow:{run_id}:actions``). Exceptions raised by the sink
                are swallowed — the new-path publish must never break a
                run.
        """
        self._state = DevLoopSessionState(run_id=run_id, channel=session_channel(run_id))
        self._seq = 0
        self._log: List[ActionEnvelope] = []
        self._on_envelope = on_envelope
        self._gate_events: Dict[str, asyncio.Event] = {}
        from .gate_adapter import register_devloop_gate_kinds

        register_devloop_gate_kinds()
        self._gate_store = _SessionGateStore()

    def _seed_gate_store(self) -> None:
        """Refresh generic records from the authoritative dev-loop state."""
        from .gate_adapter import DevLoopGateAdapter

        self._gate_store.records = {
            gate.gate_id: DevLoopGateAdapter.to_record(
                gate,
                owner=f"{self._state.run_id}:{gate.node_id}",
            )
            for gate in self._state.gates.values()
        }

    # -- read side ----------------------------------------------------

    @property
    def state(self) -> DevLoopSessionState:
        """The current, authoritative session state."""
        return self._state

    def snapshot(self) -> Snapshot:
        """Return a :class:`Snapshot` of the current state and seq."""
        return Snapshot(channel=self._state.channel, state=self._state, from_seq=self._seq)

    def replay_since(self, last_seen_server_seq: int) -> List[ActionEnvelope]:
        """Return all envelopes with ``server_seq > last_seen_server_seq``."""
        return [e for e in self._log if e.server_seq > last_seen_server_seq]

    # -- write side ---------------------------------------------------

    def apply(
        self,
        action: DevLoopAction,
        origin: Optional[ActionOrigin] = None,
    ) -> ActionEnvelope:
        """Sequence + fold one action. Trusted-producer path (the flow).

        Args:
            action: The action to sequence and fold.
            origin: Optional multi-client attribution for this action.

        Returns:
            The sequenced :class:`ActionEnvelope`.
        """
        self._seq += 1
        envelope = ActionEnvelope(
            channel=self._state.channel,
            server_seq=self._seq,
            action=action,
            origin=origin,
        )
        self._state = reduce(self._state, action)
        self._log.append(envelope)
        self._signal_gate_waiters(action)
        if self._on_envelope is not None:
            try:
                self._on_envelope(envelope)
            except Exception:  # noqa: BLE001 — never break a run
                pass
        return envelope

    def _signal_gate_waiters(self, action: DevLoopAction) -> None:
        """Wake any ``wait_gate`` coroutine when a gate reaches a final state."""
        if action.type in ("gate/resolved", "gate/expired"):
            event = self._gate_events.get(action.gate_id)
            if event is not None:
                event.set()

    def resolve_gate(
        self,
        gate_id: str,
        resolution: Literal["approved", "rejected"],
        resolved_by: str,
        comment: str = "",
        origin: Optional[ActionOrigin] = None,
        answers: Optional[Dict[str, str]] = None,
    ) -> ActionEnvelope:
        """Client command path — validated BEFORE sequencing.

        First writer wins; later attempts raise and never become actions.
        This is the arbitration AHP describes for tool-call confirmation,
        applied to deployment/QA gates.

        Args:
            gate_id: The gate to resolve.
            resolution: ``"approved"`` or ``"rejected"``.
            resolved_by: Identity of the resolving client/user.
            comment: Optional free-text audit comment.
            origin: Optional multi-client attribution (FEAT-322 TASK-1855 —
                the REST command layer records the calling client here).
            answers: FEAT-412 — structured ``question -> answer`` mapping for
                an ``open_questions`` gate. Required (non-empty) when
                approving such a gate; ignored for every other kind. Partial
                answers are allowed: questions the user left out simply stay
                open in the ideation document.

        Returns:
            The sequenced :class:`ActionEnvelope` for the resolution.

        Raises:
            GateNotFoundError: ``gate_id`` does not exist.
            GateAlreadyResolvedError: the gate is no longer ``"pending"``.
            ValueError: An ``open_questions`` gate is being approved with no
                answers — approving an ideation round means answering at
                least one question (rejection needs none: it aborts the
                ideation).
        """
        gate = self._state.gates.get(gate_id)
        if gate is None:
            raise GateNotFoundError(gate_id)
        if gate.status != "pending":
            raise GateAlreadyResolvedError(
                f"gate {gate_id} already {gate.status} " f"by {gate.resolved_by or 'system'}"
            )
        answers = dict(answers or {})
        if gate.kind == "open_questions" and resolution == "approved" and not answers:
            raise ValueError(
                f"gate {gate_id} is an 'open_questions' gate: approving it "
                "requires at least one answer (use resolution='rejected' to "
                "abort the ideation instead)"
            )
        self._seed_gate_store()
        record = self._gate_store.records[gate_id].model_copy(
            update={
                "status": resolution,
                "resolved_by": resolved_by,
                "resolved_at": time.time(),
                "comment": comment,
                "answers": answers,
            }
        )
        self._gate_store.records[gate_id] = record
        return self.apply(
            GateResolved(
                gate_id=record.gate_id,
                resolution=record.status,
                resolved_by=record.resolved_by,
                comment=record.comment,
                answers=record.answers,
                ts=record.resolved_at,
            ),
            origin=origin,
        )

    def open_gate(
        self,
        *,
        kind: GateKind,
        node_id: NodeId,
        title: str,
        instructions: str = "",
        payload_ref: str = "",
        ttl_seconds: Optional[int] = None,
        on_expiry: Literal["fail", "approve"] = "fail",
        questions: Optional[List[str]] = None,
    ) -> Tuple[str, ActionEnvelope]:
        """Open a new gate (convenience for QA/DeploymentHandoff nodes).

        Args:
            kind: The gate kind (``manual_criterion``, ``deployment_approval``,
                ``revision_approval``, ``plan_approval``,
                ``review_escalation``, ``open_questions``).
            node_id: The node opening the gate.
            title: Short human-readable title.
            instructions: Longer instructions/context for the approver.
            payload_ref: Changeset/terminal URI carrying supporting evidence.
            ttl_seconds: Optional per-gate TTL override.
            on_expiry: ``"fail"`` (fail-closed) or ``"approve"`` (fail-open).
            questions: FEAT-412 — the structured Open Questions carried by an
                ``open_questions`` gate (ONE gate per ideation round holds
                ALL of that round's questions). The UI renders one input per
                entry and POSTs back an ``answers`` mapping.

        Returns:
            A ``(gate_id, envelope)`` tuple.
        """
        from .gate_adapter import DevLoopGateAdapter

        spec = GateSpec(
            kind=kind,
            title=title,
            instructions=instructions,
            questions=list(questions or []),
            ttl_seconds=ttl_seconds,
            on_expiry=on_expiry,
        )
        if not is_registered(spec.kind):
            raise GateError(GateErrorCode.UNKNOWN_KIND, spec.kind)
        self._seed_gate_store()
        now = time.time()
        record = GateRecord(
            gate_id=uuid.uuid4().hex,
            kind=spec.kind,
            owner=f"{self._state.run_id}:{node_id}",
            spec=spec,
            payload_ref=payload_ref,
            opened_at=now,
            expires_at=(now + spec.ttl_seconds) if spec.ttl_seconds else None,
        )
        self._gate_store.records[record.gate_id] = record
        gate = DevLoopGateAdapter.from_record(record, node_id=node_id)
        return record.gate_id, self.apply(GateOpened(gate=gate))

    def expire_due_gates(self, now: Optional[float] = None) -> List[ActionEnvelope]:
        """Expiry sweep — call periodically from the runner's loop.

        For each pending gate past its ``expires_at``, applies the gate's
        ``on_expiry`` policy: ``"fail"`` → ``GateExpired`` (fail-closed;
        the flow routes to failure/escalation); ``"approve"`` →
        ``GateResolved`` by ``system:ttl-auto-approve`` (fail-open; audited
        in-state exactly like a human resolution). Reducer stays untouched.

        Args:
            now: Optional override for the current time (testing).

        Returns:
            The list of envelopes emitted by this sweep pass.
        """
        self._seed_gate_store()
        current_time = time.time() if now is None else now
        recovered: List[GateRecord] = []
        for record in self._gate_store.records.values():
            if record.status != "pending" or record.expires_at is None or current_time < record.expires_at:
                continue
            if record.spec.on_expiry == "approve":
                updated = record.model_copy(
                    update={
                        "status": "approved",
                        "resolved_by": AUTO_APPROVER,
                        "resolved_at": current_time,
                        "comment": "TTL expired; fail-open policy.",
                    }
                )
            else:
                updated = record.model_copy(update={"status": "expired"})
            self._gate_store.records[record.gate_id] = updated
            recovered.append(updated)
        out: List[ActionEnvelope] = []
        for record in recovered:
            if record.status == "approved":
                out.append(
                    self.apply(
                        GateResolved(
                            gate_id=record.gate_id,
                            resolution="approved",
                            resolved_by=record.resolved_by,
                            comment=record.comment,
                            answers=record.answers,
                            ts=record.resolved_at,
                        )
                    )
                )
            else:
                out.append(self.apply(GateExpired(gate_id=record.gate_id)))
        return out

    async def wait_gate(self, gate_id: str) -> ApprovalGate:
        """Await a gate's resolution (approved/rejected/expired).

        Works regardless of ordering: if the gate is already resolved when
        called, returns immediately; otherwise awaits the internal
        ``asyncio.Event`` set by :meth:`apply` when a matching
        ``gate/resolved``/``gate/expired`` action folds.

        Args:
            gate_id: The gate to wait on.

        Returns:
            The final :class:`ApprovalGate` (status != ``"pending"``).

        Raises:
            GateNotFoundError: ``gate_id`` does not exist in state.
        """
        gate = self._state.gates.get(gate_id)
        if gate is None:
            raise GateNotFoundError(gate_id)
        if gate.status != "pending":
            return gate
        event = self._gate_events.setdefault(gate_id, asyncio.Event())
        await event.wait()
        self._gate_events.pop(gate_id, None)
        return self._state.gates[gate_id]


# ─────────────────────────────────────────────────────────────────────
# Adapters from the current ad-hoc events (migration shims, Fase 1)
# ─────────────────────────────────────────────────────────────────────

_FLOW_EVENT_MAP: Dict[str, str] = {
    "node_started": "node/started",
    "node_completed": "node/completed",
    "node_failed": "node/failed",
    "node_skipped": "node/skipped",
}

_DISPATCH_KIND_MAP: Dict[str, type] = {
    "dispatch.queued": DispatchQueued,
    "dispatch.started": DispatchStarted,
    "dispatch.message": DispatchDelta,
    "dispatch.tool_use": DispatchToolUse,
    "dispatch.tool_result": DispatchToolResult,
    "dispatch.output_invalid": DispatchOutputInvalid,
    "dispatch.failed": DispatchFailed,
    "dispatch.completed": DispatchCompleted,
}


def action_from_flow_event(
    event: str, node_id: str, ts: float, error: str = "", node_result: Any = None
) -> Optional[DevLoopAction]:
    """Map a ``FlowEventPublisher`` event to a :data:`DevLoopAction`.

    Args:
        event: The flow event name (e.g. ``"node_started"``, unprefixed —
            callers strip the ``"flow."`` prefix before calling this shim).
        node_id: The node the event concerns.
        ts: Event timestamp (POSIX seconds).
        error: Optional error string (only used for ``node_failed``).
        node_result: Serialised node result (only for ``node_completed``).

    Returns:
        The mapped action, or ``None`` if ``event`` is not recognised
        (forward-compat: unknown events are ignored, never raise).
    """
    mapped = _FLOW_EVENT_MAP.get(event)
    if mapped is None:
        return None
    if mapped == "node/started":
        return NodeStarted(node_id=node_id, ts=ts)  # type: ignore[arg-type]
    if mapped == "node/completed":
        summary: Dict[str, str] = {}
        if isinstance(node_result, dict):
            summary = {str(k): str(v) for k, v in node_result.items()}
        return NodeCompleted(node_id=node_id, ts=ts, summary=summary)  # type: ignore[arg-type]
    if mapped == "node/failed":
        return NodeFailed(node_id=node_id, ts=ts, error=error[:500])  # type: ignore[arg-type]
    return NodeSkipped(node_id=node_id, ts=ts)  # type: ignore[arg-type]


def classify_delta_content(payload: dict) -> DeltaContentKind:
    """Classify a ``dispatch.message`` payload (:data:`DeltaContentKind`).

    Single source of truth for "does this message carry anything worth a
    narrative row": the dispatchers stamp its result onto the raw event
    payload (``normalize_payload``), the state shim copies it onto
    :class:`DispatchDelta`, and the consoles read the field instead of
    guessing from raw keys.

    Precedence: visible assistant text, then a thinking snippet, then the
    SDK lifecycle frames (``ResultMessage`` → ``"result"``, a
    ``SystemMessage``/``subtype`` init frame → ``"system"``); anything
    else — the bare ``UserMessage`` envelopes that made the console
    unreadable — is ``"empty"``.
    """
    stamped = payload.get("content_kind")
    if stamped in ("text", "thinking", "system", "result", "empty"):
        return stamped  # type: ignore[return-value]
    if payload.get("text"):
        return "text"
    if payload.get("thinking"):
        return "thinking"
    message_class = str(payload.get("message_class") or "")
    if message_class == "ResultMessage" or payload.get("num_turns") is not None:
        return "result"
    if message_class == "SystemMessage" or payload.get("subtype"):
        return "system"
    return "empty"


def action_from_dispatch_event(
    kind: str,
    node_id: str,
    ts: float,
    payload: Optional[dict] = None,
    seat: str = "",
) -> Optional[DevLoopAction]:
    """Map a ``DispatchEvent.kind`` to a :data:`DevLoopAction`.

    Args:
        kind: The dispatch event kind (e.g. ``"dispatch.queued"``).
        node_id: The node hosting the dispatch (already rolled up to the
            owning node via ``_owning_node_id`` when the raw event's
            ``node_id`` is a pool seat).
        ts: Event timestamp (POSIX seconds).
        payload: Optional raw payload dict; only display-ready fields are
            extracted (lazy-loading rule — heavy content stays by-reference).
        seat: The raw dispatch seat (FEAT-496, e.g. ``"development.w1"``),
            distinct from ``node_id``. ``payload["seat"]`` (stamped by
            ``DispatchLabels``) wins when present; this parameter is the
            fallback for unlabelled dispatches. Defaults to ``""`` so every
            existing caller (pre-FEAT-496) is unaffected.

    Returns:
        The mapped action, or ``None`` if ``kind`` is not recognised.
    """
    cls = _DISPATCH_KIND_MAP.get(kind)
    if cls is None:
        return None
    payload = payload or {}
    kwargs: dict = {"node_id": node_id, "ts": ts}
    # FEAT-496: seat/task identity — labels are authoritative, the caller's
    # derived `seat` is the fallback for an unlabelled dispatch.
    resolved_seat = str(payload.get("seat", "") or seat or "")
    if resolved_seat:
        kwargs["seat"] = resolved_seat
    for field, payload_key in (
        ("task_id", "task_id"),
        ("task_title", "task_title"),
        ("agent", "agent"),
        ("model", "model"),
        ("summary", "summary"),
    ):
        value = payload.get(payload_key)
        if value:
            kwargs[field] = str(value)[:160] if field == "summary" else str(value)
    if cls in (DispatchOutputInvalid, DispatchFailed):
        kwargs["error"] = str(payload.get("error", ""))[:500]
    if cls is DispatchToolUse:
        kwargs["tool_name"] = str(payload.get("tool_name", ""))
    if cls is DispatchDelta:
        kwargs["content_kind"] = classify_delta_content(payload)
        thinking = payload.get("thinking")
        if thinking:
            kwargs["thinking"] = " ".join(str(thinking).split())[:PROGRESS_DETAIL_MAX]
    if cls is DispatchQueued:
        kwargs["dispatcher"] = str(payload.get("dispatcher", ""))
    if cls is DispatchCompleted:
        usage = payload.get("usage")
        if isinstance(usage, dict):
            if usage.get("input_tokens") is not None:
                kwargs["input_tokens"] = int(usage["input_tokens"])
            if usage.get("output_tokens") is not None:
                kwargs["output_tokens"] = int(usage["output_tokens"])
            if usage.get("cache_creation_input_tokens") is not None:
                kwargs["cache_creation_input_tokens"] = int(usage["cache_creation_input_tokens"])
            if usage.get("cache_read_input_tokens") is not None:
                kwargs["cache_read_input_tokens"] = int(usage["cache_read_input_tokens"])
            if usage.get("total_cost_usd") is not None:
                kwargs["total_cost_usd"] = float(usage["total_cost_usd"])
            if usage.get("num_turns") is not None:
                kwargs["num_turns"] = int(usage["num_turns"])
            if usage.get("duration_ms") is not None:
                kwargs["duration_ms"] = int(usage["duration_ms"])
    return cls(**kwargs)  # type: ignore[return-value]


__all__ = [
    "ActionEnvelope",
    "ActionOrigin",
    "ApprovalGate",
    "ChangeSet",
    "ChangedFile",
    "ChangesetRecorded",
    "SeatUsageRecorded",
    "SeatUsageSummary",
    "DevLoopAction",
    "DevLoopSessionState",
    "DispatchCompleted",
    "DispatchDelta",
    "DispatchFailed",
    "DispatchOutputInvalid",
    "DispatchQueued",
    "DispatchStarted",
    "DispatchState",
    "DispatchStatus",
    "DispatchToolResult",
    "DispatchToolUse",
    "GateAlreadyResolvedError",
    "GateExpired",
    "GateKind",
    "GateNotFoundError",
    "GateOpened",
    "GateResolved",
    "GateStatus",
    "JiraLinked",
    "DeltaContentKind",
    "NodeCompleted",
    "NodeFailed",
    "NodeId",
    "NodeProgress",
    "NodeProgressEntry",
    "NodeSkipped",
    "NodeStarted",
    "NodeState",
    "NodeStatus",
    "PROGRESS_MAX",
    "ProgressPhase",
    "PullRequestLinked",
    "QaAttemptRecorded",
    "ROOT_CHANNEL",
    "RootAction",
    "RunAdded",
    "RunCancelled",
    "RunCreated",
    "RunClosed",
    "RunParked",
    "RunPhase",
    "RunRegistryState",
    "RunRemoved",
    "RunResumed",
    "RunSummary",
    "RunSummaryChanged",
    "SessionHost",
    "Snapshot",
    "action_from_dispatch_event",
    "action_from_flow_event",
    "changeset_channel",
    "classify_delta_content",
    "reduce",
    "reduce_root",
    "session_channel",
    "terminal_channel",
]
