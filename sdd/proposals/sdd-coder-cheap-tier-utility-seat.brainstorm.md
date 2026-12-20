---
# SDD flow type and base branch (FEAT-145).
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-coder, dev-loop, roster, complexity-routing, cheap-tier, utility-seat]
---

# Brainstorm: sdd-coder cheap tier and utility seat

**Date**: 2026-12-19
**Author**: Jesus Lara (with Claude)
**Status**: exploration
**Recommended Option**: B

---

## Problem Statement

The sdd-coder roster routes by complexity in one direction only. FEAT-987 made
`complexity.strong_models` strong-only, so expensive thinking models (Opus, Kimi-K3,
gpt-5.6-sol) never see a `standard` task. Nothing does the opposite:

1. **The plain pool is one undifferentiated bag.** Every `standard` task rotates
   cyclically (`ChunkAssigner`) across qwen, ergo, minimax, gemini, gpt-5.6-terra,
   haiku and sonnet. A zero-point task (a docstring, a rename, a one-file test) is as
   likely to land on sonnet or gpt-5.6-terra as on qwen or haiku. The code admits the
   gap: `eligible_seats_for_tier` has a `cheap` tier that is identical to
   `standard` because "seats carry no cost data".
2. **The sdd-worker spends Sonnet tokens on non-code work.** Summaries, Completion
   Notes and condensing validation logs are done by the orchestrator itself (Sonnet),
   not by a seat.

Affected: whoever pays for feature runs (the repository owner) and anyone waiting on
a worker whose context fills with text that a light model could have produced.

## Constraints & Requirements

- The tier is named `cheap` (the name already exists in `RosterConfig.expert_tier_seats`);
  it is declared as `complexity.cheap_models`, shaped like `strong_models`
  (exact `backend` + `model` identity, never a seat label).
- `unknown` must never be treated as trivial: a trivial task has 0 total points with
  every scored metric measured.
- Asymmetric exclusivity: cheap seats are **preferred** for trivial tasks and still
  serve standard ones; strong seats stay exclusive (FEAT-987 unchanged).
- Complexity ceiling: a cheap seat never takes a standard task above
  `cheap_max_points` (optional per-model `max_points` override), nor one with any
  metric in its 2-point tier. The shipped default is **0** (cheap seats take trivial
  tasks only); it is raised by configuration once telemetry supports it, never guessed.
- Measure before routing: today's telemetry cannot calibrate the ceiling (22 attempts
  across 9 features, no score recorded, native seats absent), so spec 1 ships
  measurement first.
- Never block: a trivial task with no cheap seat available or free goes to a plain
  seat in the same round.
- Failure ladder cheap → plain → strong (extends FEAT-1040; at most three attempts).
- Shipped roster: qwen (`qwen.qwen3-coder-next`), minimax and haiku are cheap; ergo,
  gemini, gpt-5.6-terra and sonnet stay plain.
- Utility seat: closed operations only, served by the `parrot-sdd-coder` MCP server
  (so MCP-backed cheap models only — not the native haiku seat), text in / text out,
  no authority over merge, retry or close. One attempt; on invalid output the worker
  does the work itself and the fallback is recorded. It must never cost more than today.
- The worker records the non-code actions it still performs itself, so the closed
  operation list grows from evidence. Candidate recording ships **before** the
  operations; the only operation fixed up front is condensing a validation log.
- Success metrics: (a) share of trivial tasks completed on a cheap seat at the first
  attempt; (b) Sonnet tokens spent by the sdd-worker per feature.
- One brainstorm, two specs: cheap routing first, utility seat second. Each spec is
  phased: measurement / recording first, behavior change second.

---

## Options Explored

### Option A: `trivial` as a fourth classification

Extend `ComplexityAssessment.classification` to
`trivial | standard | complex | unknown`. `classify_complexity` emits `trivial` for a
fully measured zero-point task; `eligible_seats` gains a branch per classification;
the ceiling for standard tasks is a second filter on `total_points`.

✅ **Pros:**
- The band is a first-class, persisted fact: every report and cached assessment shows it.
- Symmetric with how `complex` is expressed today.

❌ **Cons:**
- About thirteen comparisons on `classification` across `engine.py` (10), `roster.py`,
  `effort.py` and `complexity.py` assume "`standard` = everything that is not
  restricted"; each needs an audit, and a missed one silently mis-routes trivial tasks
  (the FEAT-987 "unknown is undispatchable" bug was exactly this kind of drift).
- Changes the assessment schema, so every cached assessment and persisted plan is
  invalidated and old records need a compatibility path.
- Still needs the points-based ceiling for standard tasks, so two mechanisms coexist.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `pydantic` v2 | policy and assessment models | already used; no new dependency |

🔗 **Existing Code to Reuse:**
- `parrot/flows/dev_loop/sdd_coder/complexity.py` — `classify_complexity` scoring
- `parrot/flows/dev_loop/sdd_coder/roster.py` — `eligible_seats`, `is_strong_seat`

---

### Option B: cheap band derived at routing time (classification unchanged)

Keep the three classifications. "Trivial" and "cheap-eligible" are **routing bands**
computed from data the assessment already carries (`total_points`,
`component_points`) plus the policy (`cheap_models`, `cheap_max_points`). A
standard task is: *trivial* (0 points) → cheap seats preferred, plain as fallback;
*low* (≤ ceiling, no 2-point metric) → cheap and plain in rotation; *high* → plain
only. `unknown` is never `standard`, so it can never reach a cheap seat without any
extra rule. The band is recorded on the plan and the dispatch log for the metric.

✅ **Pros:**
- No change to the classification vocabulary: existing `== "standard"` checks,
  admission and FEAT-1040 escalation keep their meaning.
- One mechanism (points + policy) covers both the trivial preference and the ceiling.
- The "unknown never trivial" rule holds by construction.
- Only `policy_sha256` changes (once), as it did when `effort` was added.

❌ **Cons:**
- The band is derived, so it must be recorded explicitly wherever it is reported.
- "Preferred" is not expressible in today's `ChunkAssigner` (it filters by a set);
  the assigner needs a preferred-then-allowed pass.
- The retry ladder becomes stage-aware (today any plain failure jumps to strong).

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `pydantic` v2 | `CheapModelIdentity`, policy fields | already used; no new dependency |

🔗 **Existing Code to Reuse:**
- `roster.py` — `is_strong_seat` / `eligible_seats` as the pattern for `is_cheap_seat`
- `complexity_models.py` — `StrongModelIdentity`, `ComplexityPolicy` validators
- `engine.py` — `_eligible_retry_labels`, `_escalates`, `escalated_from` (FEAT-1040)
- `pool.py` — roster warnings (`Roster has no strong models…`) as the pattern for cheap warnings

---

### Option C: outcome-learned seat ceilings

No static `cheap_models`. Each plain seat gets a ceiling learned from telemetry: the
engine tracks first-attempt success per (model, points) and routes a task only to
seats whose observed success at that score is above a threshold; cheap-ness comes
from the pricing tables under `parrot/observability/cost/pricing/`.

✅ **Pros:**
- Self-calibrating; no hand-tuned `cheap_max_points`.
- Reacts when a model is upgraded or degraded.

❌ **Cons:**
- Non-deterministic routing: the same plan can change between runs, which breaks the
  cached-plan and idempotency guarantees the engine relies on.
- Cold start: no data for a new model; needs a static default anyway.
- Samples per (model, score) are small today; the signal would be noise.
- Not every seat has a published price (see the pricing README).

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `pandas` | telemetry aggregation | already used by `scripts/analyze_sdd_coder_usage.py` |

🔗 **Existing Code to Reuse:**
- `scripts/analyze_sdd_coder_usage.py` — per-seat / per-bucket aggregation
- `parrot/flows/dev_loop/sdd_coder/telemetry.py`

---

## Recommendation

**Option B** is recommended because:

It delivers every agreed behavior with the smallest change to what already works.
The owner's rule "unknown never downgrades to trivial" is free in B (an `unknown`
task is not `standard`), whereas A has to defend it in every comparison. A's only
real advantage — the band as a persisted classification — is recovered by recording
the band on the plan and dispatch log, which the success metric needs anyway.

What is traded off: "trivial" is a routing band, not a classification value, so a
reader of a raw `ComplexityAssessment` sees `standard` and must look at the band
field. C is deferred: its calibration idea is right, but only as an offline report
that proposes `cheap_max_points`, never as live routing.

The utility seat is independent of A/B/C and is described below as the second spec.

---

## Feature Description

### User-Facing Behavior

**Spec 1 — cheap routing.** Phase 1 changes no routing: every attempt's telemetry row
gains the task's score, per-metric points and routing band (native seats included),
and `scripts/analyze_sdd_coder_usage.py` reports first-attempt success by model and
score, recommending a ceiling only for segments with at least `MIN_SAMPLES` (12)
attempts. Phase 2 turns routing on. The operator adds a `cheap_models` list next to
`strong_models` in the roster yaml, optionally with `max_points` per entry, and
`cheap_max_points` in the policy. `coder_plan` shows, per task, its routing band
(`trivial`, `cheap_eligible`, `plain_only`, or none for complex/unknown). Reports
show how many trivial tasks finished on a cheap seat at the first attempt, and which
escalated. With no `cheap_models` configured, behavior is exactly today's.

**Spec 2 — utility seat.** The sdd-worker gets MCP tools for a closed set of
operations and calls them instead of writing that text itself. Phase 1 ships only
candidate recording plus one operation (condense a validation log): the worker
records each non-code action it performed itself, and a report lists them by
frequency. Phase 2 adds the operations that two or three real features justify
(likely candidates: summarize text, draft a Completion Note from a delivery report).

### Internal Behavior

**Cheap routing.**
- `ComplexityPolicy` gains `cheap_models` (identity + optional `max_points`) and
  `cheap_max_points`. Validation rejects duplicates and any model listed as both
  strong and cheap.
- A pure function derives the band from an assessment and the policy. Trivial =
  `standard` and `total_points == 0`. Cheap-eligible = `standard`,
  `total_points <= ceiling` and no component at 2 points. Everything else standard
  is plain-only.
- Planning passes two label sets per task to the assigner: *preferred* (cheap seats,
  trivial only) and *allowed*. The assigner tries the preferred set first and falls
  back to the allowed set **in the same chunk**, so a busy or missing cheap seat
  never delays the task.
- For a cheap-eligible task, each cheap seat is allowed only if its own
  `max_points` (or the policy default) admits the task's score.
- Dispatch-time admission mirrors planning (the two must stay in step — see the
  warning in `eligible_seats`' docstring): a cheap seat refuses a task above its ceiling.
- Retry is stage-aware: a failure on a cheap seat retries on a plain (non-cheap,
  non-strong) seat; a failure on a plain seat escalates to strong as FEAT-1040 does
  today. `escalated_from` keeps recording the previous seat.
- Roster warnings: cheap model configured with no matching available seat; roster
  whose only non-strong seats are cheap (plain-only tasks would block).

**Utility seat.**
- A small set of MCP tools on `SddCoderToolkit`, each with typed input, a bounded
  input size, a bounded output size and an output check (non-empty, within length,
  required sections present).
- The model is picked from the MCP-backed entries of `cheap_models` (qwen, minimax);
  the call goes through `AbstractClient` with no tools and no history — the same
  shape `TargetedWriterToolkit.writer_generate` already uses.
- One attempt. Failure, timeout or a failed output check returns a structured
  "fallback" result; the worker then does the work itself.
- Every call records operation, model, tokens and outcome; every worker fallback and
  every self-performed non-code action is recorded as a candidate. Candidates are
  their own record type on the ledger store `CoderFeedbackStore` already uses, shown
  in the same report — not a `CoderFeedback` row.
- The worker prompt (`sdd-worker.md` and its shipped copies) names the operations and
  the rule "utility output is text, never a decision".

### Edge Cases & Error Handling

- No `cheap_models`: no band, no preference; identical to current routing.
- All cheap seats suspended or unavailable: trivial tasks go to plain seats.
- A task that scores 0 only because a metric is `not_applicable`: still trivial
  (`not_applicable` is a measured state); a metric `unknown` or missing makes the
  task `unknown`, which is strong-only.
- Per-model `max_points: 0`: that seat serves trivial tasks only.
- Cheap seat fails and no plain seat is available: go straight to strong (never stall
  on a missing rung).
- A model listed in both `cheap_models` and `strong_models`: config error at load.
- Utility seat with no MCP-backed cheap model available: the tool returns "fallback"
  immediately; the worker proceeds as today.
- Utility input above the size bound: rejected before any model call.

---

## Capabilities

### New Capabilities
- `sdd-coder-score-telemetry`: score, per-metric points and band on every attempt
  row (MCP and native), plus success-by-score analysis. *If not built*: the ceiling
  stays a guess and metric (a) cannot be computed.
- `sdd-coder-cheap-routing`: `cheap_models` policy, routing band, preferred
  assignment, per-seat ceiling, three-rung retry ladder, band reporting.
  *If not built*: trivial tasks keep landing on sonnet / gpt-5.6-terra at random.
- `sdd-coder-utility-seat`: closed text operations served by cheap MCP models, with
  single-attempt fallback and usage records.
  *If not built*: the worker keeps spending Sonnet tokens on summaries and notes.
- `sdd-worker-utility-candidates`: record and report the non-code actions the worker
  still performs itself. *If not built*: the operation list grows by guesswork.

### Modified Capabilities
- `strong-only-seats` (FEAT-987): unchanged for strong seats; `eligible_seats` and the
  admission check gain the cheap ceiling.
- FEAT-1040 escalation: becomes one rung of a three-rung ladder.

### Deferred Capabilities
- Deferred: `outcome-learned-ceilings` — enough samples per (model, score) to trust
  automatic calibration; until then an offline report proposes `cheap_max_points`.
- Deferred: `utility-seat-native-haiku` — evidence that MCP-only cheap models are
  insufficient for the closed operations.
- Deferred: `utility-free-prompt` — a recurring worker action that no closed
  operation can express.

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `sdd_coder/complexity_models.py` | extends | `CheapModelIdentity`, `cheap_models`, `cheap_max_points`; `policy_sha256` changes once |
| `sdd_coder/roster.py` | modifies | `is_cheap_seat`, band helper, ceiling in `eligible_seats`, preferred pass in `ChunkAssigner` |
| `sdd_coder/engine.py` | modifies | planning label sets, dispatch admission, stage-aware `_eligible_retry_labels` / `_escalates` |
| `sdd_coder/pool.py` | modifies | roster warnings; retry seat selection honours the ladder |
| `sdd_coder/models.py` | extends | band on planned task / dispatch log entry |
| `sdd_coder/toolkit.py` | extends | utility tools (spec 2) |
| `mcp/_toolkit_templates/sdd-coder.yaml`, `examples/sdd-coder-mcp.yaml` | modifies | ship `cheap_models` |
| `.claude/agents/sdd-worker.md` + `.agents/` + `_assets` copies | modifies | utility operations and candidate recording (spec 2) |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | modifies | roster roles, routing table |
| `sdd_coder/telemetry.py` | extends | score, component points and band per attempt; native seats write rows too |
| `scripts/analyze_sdd_coder_usage.py` | extends | first-attempt success by (model, points); ceiling recommendation gated by `MIN_SAMPLES` |
| `scripts/sdd/token_audit.py` | depends on | measures worker Sonnet tokens per feature (metric b) |

No new dependency. No breaking change: both additions are inert until configured.

---

## Code Context

### User-Provided Code

None.

### Verified Codebase References

All paths are under `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/` unless
stated; verified on `dev` at e53ae41358.

#### Classes & Signatures
```python
# complexity_models.py:83
class StrongModelIdentity(BaseModel):
    canonical_model: str
    backend: str
    model: str
    effort: Optional[_SeatEffort] = None

# complexity_models.py:103
class ComplexityPolicy(BaseModel):
    version: str = "v2"
    strong_models: Tuple[StrongModelIdentity, ...] = ()      # line 132
    bands: Dict[str, Tuple[int, int]]            # cyclomatic_max, blast_symbols, weighted_files, modules, acceptance_criteria
    hard_limits: Dict[str, int]                  # cyclomatic_max 21, blast_symbols 30
    two_point_thresholds: Dict[str, int]
    score_threshold: int = 5                     # line 157

# complexity_models.py (ComplexityAssessment, frozen)
    classification: Literal["standard", "complex", "unknown"]   # line 277
    total_points: int                                           # line 278
    component_points: Dict[str, int]

# roster.py:257
def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool: ...
# roster.py:276
def eligible_seats(assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy) -> List[RosterSeat]: ...
# roster.py:318
def eligible_seats_for_tier(tier: str, seats: List[RosterSeat], policy: ComplexityPolicy, config: RosterConfig) -> List[RosterSeat]: ...
# roster.py:352
class ChunkAssigner:
    def assign(self, wave: List[TaskRef], task_files: Dict[str, str], *, eligible_labels: Optional[Dict[str, Set[str]]] = None) -> List[PlanChunk]: ...  # line 360
    def _next_seat(self, used_labels: Set[str], allowed: Optional[Set[str]]) -> Optional[RosterSeat]: ...  # line 431
    def retry_seat(...)  # line 444

# models.py:168
class RosterSeat(BaseModel):
    label: str; kind: SeatKind = "mcp"; backend: Optional[DevAgentBackend] = None
    model: str = ""; fallback_model: str = ""; effort: Optional[SeatEffort] = None
# models.py:351
class RosterConfig(BaseModel):
    seats: List[RosterSeat]
    complexity: ComplexityPolicy                                            # line 359
    expert_tier_seats: Dict[str, Literal["complex", "standard", "cheap"]]   # line 363

# engine.py:2457
async def _eligible_retry_labels(self, ctx: _FeatureCtx, task: PlannedTask, *, execution_id: Optional[str] = None) -> Optional[Set[str]]: ...
# engine.py (FEAT-1040)
async def _escalates(self, ctx: _FeatureCtx, task: PlannedTask, seat: RosterSeat, *, execution_id: Optional[str] = None) -> bool: ...

# toolkit.py:84
class SddCoderToolkit(AbstractToolkit):
    async def coder_record_feedback(self, feature: str, worktree: str, feedback: Union[Dict[str, Any], BaseModel], execution_id: str) -> CoderResult: ...  # line 366
    async def coder_feedback_report(self, feature: str, worktree: str) -> CoderResult: ...  # line 510

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py:28
class CoderFeedback(BaseModel):
    task_id: str; attempt_uid: str; backend: str; model: str
    source: Literal["review_fix_commit", "code_review"]   # line 41
    files: list[str]  # min_length=1
    defect: Text; evidence: Text; correction: Text; verification: Text
```

#### Verified Imports
```python
from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, eligible_seats, is_strong_seat  # used at pool.py:28
from parrot.flows.dev_loop.sdd_coder.complexity_models import StrongModelIdentity                 # used at effort.py:10
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback                             # used at toolkit.py:380
```

#### Key Attributes & Constants
- `classify_complexity` point logic: `complexity.py:323-378` — `unknown` is assigned when
  a scored metric is missing or in state `unknown` and the score is below the threshold.
- `engine.py:2225` — planning builds `eligible_labels` from `eligible_seats(...)`.
- `engine.py:2488-2490` — with `strong_models` set, every retry goes to strong seats.
- `models.py:504` — `escalated_from: str = ""` on the dispatch log entry.
- `pool.py:305-318` — roster warnings for missing strong / only-strong rosters.
- Shipped roster and `strong_models`: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml:25-54`.
- `TargetedWriterToolkit.writer_generate`: `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/writer.py`
  — precedent for a no-tools, no-history model call behind an MCP tool.
- Telemetry attempt rows (`sdd_coder/telemetry.py`, `seat_label` at line 53, `terminal` at line 59)
  carry seat, models, tokens, turns and outcome — no score, classification or band.
  Dataset: `artifacts/logs/sdd-coder-usage/<feature_id>.jsonl`.
- `scripts/analyze_sdd_coder_usage.py`: `MIN_SAMPLES: int = 12`, `recommend(df, *, max_tokens)` groups by (seat_label, bucket).
- Worker tool allowlist: `.claude/agents/sdd-worker.md:27` (new utility tools must be added there).

### Does NOT Exist (Anti-Hallucination)
- ~~`ComplexityPolicy.cheap_models`~~ / ~~`cheap_max_points`~~ — to be created.
- ~~`CheapModelIdentity`~~, ~~`is_cheap_seat`~~ — to be created.
- ~~`classification == "trivial"`~~ — not a classification value, and Option B keeps it that way.
- ~~`RosterSeat.tier`~~ / ~~`RosterSeat.max_points`~~ / any cost field on a seat — seats carry no cost data.
- ~~A preferred-seat argument on `ChunkAssigner.assign`~~ — only the `eligible_labels` filter exists.
- ~~`CoderFeedback.source = "utility_candidate"`~~ — `CoderFeedback` describes a defect in
  a coder delivery (needs `task_id`, `attempt_uid`, `files`, `defect`…); candidates need
  their own record type on the same store, not a new `source` value.
- ~~`total_points` / `classification` / band in telemetry rows~~ — not recorded today.
- ~~Telemetry rows for native seats~~ — none in the current dataset.
- ~~Any utility / summarize tool on `SddCoderToolkit`~~ — every existing `coder_*` tool
  is about dispatch, merge, validation or reporting.

---

## Parallelism Assessment

- **Internal parallelism**: The two specs are independent. Inside spec 1, policy
  models → band helper → assigner / engine are sequential (shared `roster.py` and
  `engine.py`); yaml and wiki updates can run alongside the last task. Inside spec 2,
  the toolkit tools and the worker-prompt change are separable.
- **Cross-feature independence**: PR #2430 (codex-spark removal) touches the same
  roster yaml and wiki table — land it first. Any in-flight work on `engine.py` retry
  paths conflicts with spec 1.
- **Recommended isolation**: per-spec (one worktree per spec, tasks sequential).
- **Rationale**: spec 1 concentrates on two hot files where planning and admission
  must stay in step; parallel edits there are how FEAT-987's drift bug happened.

---

## Open Questions

- [x] Name of the tier — *Owner: Jesus Lara*: `cheap`, declared as `cheap_models`.
- [x] Can `unknown` be trivial? — *Owner: Jesus Lara*: never.
- [x] Exclusivity — *Owner: Jesus Lara*: asymmetric; cheap preferred for trivial, still serves standard under a ceiling.
- [x] Which seats are cheap — *Owner: Jesus Lara*: qwen coder, haiku, minimax.
- [x] Trivial task with no cheap seat free — *Owner: Jesus Lara*: never block; send to a plain seat.
- [x] Failure ladder — *Owner: Jesus Lara*: cheap → plain → strong.
- [x] Utility seat interface — *Owner: Jesus Lara*: closed MCP operations, served only by parrot-sdd-coder (no native haiku).
- [x] Utility failure — *Owner: Jesus Lara*: one attempt, then the worker does it and the fallback is recorded.
- [x] How to grow the operation list — *Owner: Jesus Lara*: the worker records its own non-code actions through the feedback channel.
- [x] Success metrics — *Owner: Jesus Lara*: trivial tasks resolved on a cheap seat; Sonnet tokens in the worker.
- [x] One feature or two — *Owner: Jesus Lara*: one brainstorm, two specs.
- [x] Default `cheap_max_points` — *Owner: Jesus Lara*: measure first; ship 0 (trivial only) and raise it by configuration when a segment has at least 12 samples.
- [x] Is "trivial" a routing band (Option B) or a fourth classification (Option A)? — *Owner: Jesus Lara*: routing band (Option B).
- [x] Record type for utility candidates — *Owner: Jesus Lara*: its own record type on the same ledger store and report.
- [x] Initial closed operation list — *Owner: Jesus Lara*: not decided up front; ship candidate recording plus "condense a validation log", choose the rest from recorded evidence.
- [ ] Size bounds (input and output) for utility operations — *Owner: Jesus Lara*
- [ ] How native seats write telemetry rows (the worker dispatches them, not the engine) — *Owner: spec author*
