---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-coder, dev-loop, roster, complexity-routing, cheap-tier, utility-seat]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md]
---

# Feature Specification: SDD coder cheap routing and score telemetry

**Feature ID**: FEAT-1047
**Date**: 2026-12-19
**Author**: Jesus Lara (with Codex)
**Status**: approved
**Target version**: next release after 3.0.2 (unassigned)

## 1. Motivation & Business Requirements

Source: `sdd/proposals/sdd-coder-cheap-tier-utility-seat.brainstorm.md`, part 1 of 2. FEAT-1048 covers worker text operations.

### Problem Statement

Rotation gives a fully measured rename the same access to expensive plain seats as a multi-file change. The brainstorm found 22 attempts over nine features without scores or native coverage. That sample cannot justify a higher ceiling.

### Goals

1. Measure first-attempt outcomes by model and points across MCP and native attempts before changing assignment.
2. Prefer cheap seats for measured zeroes without delaying a task. Keep strong restrictions and cap retries.
3. Ship a conservative roster and measure the share of trivial tasks merged on a cheap first attempt.

### Non-Goals (explicitly out of scope)

- Deferred: automatic learned ceilings. Recommendations remain offline.
- Deferred: a fourth classification. Keep existing assessment values.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d1ba498480a689052ac187f83f36331b2e4ed34b9ce90ebcf54ccf7016b25f91 evaluation_digest=sha256:1923a338b3b68fae145550d9479d15b09574e6f6167e30d76ba5e2f84ba72188 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Option B keeps `standard`, `complex` and `unknown`. Derive a routing band from the frozen assessment and active policy. Phase 1 writes measurements without changing selection. Land and verify this independently before phase 2 enables policy enforcement and ships configuration.

### Component Diagram

`assessment + policy → band → eligible and preferred labels → chunk → admission → attempt → outcome → offline report`

### Integration Points

| Existing component | Change | Invariant |
|---|---|---|
| Policy and roster | Exact backend and model matching, native backend normalized to `native` | No label matching or price inference |
| Engine and pool | Plan, probe fallback, reservation, review retry and dispatch use the same eligibility | Recheck actual effective identity before running |
| Worker | Report native terminal observations and request retry after verified failure | Only merge determines success |
| JSONL and analyzer | Join by attempt UID, highest outcome sequence wins | Keep token calibration separate |

### Data Models

Add `cheap_models: tuple[CheapModelIdentity, ...] = ()` and `cheap_max_points: int = 0` to ComplexityPolicy. Require nonblank canonical name, backend and model. Reject extra keys, duplicate identity pairs, overlap with strong identities and negative, boolean or fractional ceilings. A per-entry `max_points` overrides the global value including explicit zero. Include policy fields in the existing digest. No assessment schema change.

Add nullable `routing_band` to PlannedTask, AttemptRecord and AttemptUsageRow. Copy `classification`, `total_points`, `component_points`, `seat_tier` (cheap/plain/strong), `escalated_from` and a one-based `dispatch_ordinal` to usage rows from engine-owned data. Keep old rows readable. An ordinal counts actual dispatches per execution/task, independent of branch numbering.

| Assessment | Band | Allowed initial seats | Preference |
|---|---|---|---|
| No cheap policy | null | Existing behavior | None |
| Complex or unknown | null | Strong only | None |
| Standard, all scored metrics ok or not_applicable, zero | trivial | Plain and cheap | Cheap |
| Standard, positive, every component below two and at least one configured ceiling admits | cheap_eligible | Plain plus individually qualifying cheap | None |
| Other measured standard | plain_only | Plain only | None |

Missing or unknown scored evidence cannot yield trivial. Reject inconsistent cached standard evidence and reassess. A known hard limit can still yield complex. Derive bands independently of temporary seat health. Keep expert-tier selection separate from task scoring.

### New Public Interfaces

See M1–M2. Expose bands in full and compact plan and attempt views. Preserve existing unavailable-seat codes.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 measurement | R7 | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43`, §6 gap `success_by_score` (rg success_by_score) | AC1–2 | projection, native linkage, aggregation | 145 |
| M2 routing | R7 | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) | AC3–5 | policy, assignment, retry transitions | 245 |
| M3 defaults | R6 | §6 MODIFY both `strong_models` anchors and roster page | AC6 | YAML and documentation | 12 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 2 · deferred 2 · est. new LOC 402

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | Existing JSONL sink and UID join | Concurrent terminal reconciliation |
| M2 | no | Table above and bounded transitions below | Admission and retry ownership |
| M3 | yes | Insert exact pairs below beside strong_models in both YAML files and update roster table | — |

### Module 1: Score telemetry and native reconciliation

**Path**: telemetry.py, models.py, engine.py, toolkit.py, roster.py, complexity_models.py, usage analyzer and worker copies in §6. **Depends on** existing observations. Declare policy fields and pure band calculation here so measurement can run before assignment changes. Ship no cheap defaults in this phase.

**Interface Skeleton**

```python
# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:166
def build_attempt_row(record: AttemptRecord, *, feature_id: str, job_id: str, task_id: str,
                      declared_files: Optional[int], spec_rows: Optional[List[UsageRecord]] = None) -> AttemptUsageRow:
    """Allowlist validated score fields. Exclude source, errors, prompts and unknown token estimates."""

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103
class CheapModelIdentity(BaseModel):
    """Validate strict identity and optional nonnegative override before accepting policy."""
    canonical_model: str
    backend: str
    model: str
    max_points: int | None = None

def routing_band(assessment: ComplexityAssessment, policy: ComplexityPolicy) -> Literal["trivial", "cheap_eligible", "plain_only"] | None:
    """Apply §2 to validated evidence. Fail closed on inconsistent scored metrics."""

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:1785
async def record_native_observation(self, feature: str, worktree: str, execution_id: str,
                                    observation: dict[str, object]) -> EvidenceRef:
    """Validate scope, UID and event replay before projecting finished evidence. Never release or accept."""

# scripts/analyze_sdd_coder_usage.py
def success_by_score(df: pd.DataFrame) -> pd.DataFrame:
    """Count complete first attempts, flag gaps and suppress unsupported ceilings."""
```

Capture assessment and identity at reservation. Worker sends dispatched and finished evidence using the issued UID before merge, including failed launches where observable. Under an execution-scoped lock emit one attempt on verified finish, reconciling missing observations at merge or terminal failure using the same UID. Never attach a previous MCP UID to a native merge. Persist no invented counters. Treat unsettled dispatches as incomplete. Repeated observations, cancellation and re-merge must not duplicate attempts. Preserve event conflicts and evidence errors. Log sink failure without changing task outcome. Include cancellation on MCP too.

Count first dispatches only, including failures. Numerator for the trivial KPI is cheap first attempts with effective outcome `merged`, denominator all settled trivial first attempts. Report incomplete, unscored and legacy counts separately. In measurement runs without configured identities use the fully measured standard-zero predicate for the baseline, leaving band and cheap share unset. Show model/backend, score, successes, attempts, rate and escalations. For each cheap identity propose the highest contiguous score from zero with at least 12 settled first attempts per score, no two-point components and observed success at least its zero-point baseline. Show gaps, never write config. This conservative comparison is a draft calibration rule.

### Module 2: Assignment, admission and retry

**Path**: roster.py, engine.py, pool.py, models.py, toolkit.py and workers in §6. **Depends on** M1.

**Interface Skeleton**

```python
# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:257
def is_cheap_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:
    """Match only the effective normalized backend and deployed model."""

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276
def eligible_seats(assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy) -> List[RosterSeat]:
    """Filter in roster order with the same fail-closed ceiling used by admission."""

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:360
def assign(self, wave: List[TaskRef], task_files: Dict[str, str], *,
           eligible_labels: Optional[Dict[str, Set[str]]] = None,
           preferred_labels: Optional[Dict[str, Set[str]]] = None) -> List[PlanChunk]:
    """Try unused preferred ∩ allowed then unused allowed before closing a chunk."""

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2457
async def _eligible_retry_labels(self, ctx: _FeatureCtx, task: PlannedTask, *,
                                 execution_id: Optional[str] = None, failed_seat: RosterSeat | None = None) -> Optional[Set[str]]:
    """Restrict retries to the next authorized rung. Keep unrelated review calls scoped."""

# new toolkit operation, verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:347
async def coder_retry_native(self, feature: str, worktree: str, task_id: str,
                             execution_id: str, attempt_uid: str) -> CoderResult:
    """Resume once after verified native failure. Reject foreign, live or stale UIDs before mutation."""
```

Keep cyclic order and one seat per chunk. If preferred admission races, try free plain seats immediately, including across kinds. Reissue the correct preparation or MCP job through the worker before launch. Never run a native seat in the MCP dispatcher. Block only when no allowed seat exists. Warn independently for each unavailable cheap identity and for cheap-only non-strong capacity, including when strong_models is empty.

For cheap-enabled standard tasks advance cheap → plain → strong on dispatch errors, empty delivery, timeout, validation red or fidelity violation. Skip unavailable plain directly to strong. Choose a healthy untried free matching seat, MCP then native within each retry stage. Stop at success, cancellation, unresolved merge conflict, exhaustion or three launches. Count repairs within the limit. A validation red on the first rung gets the same-seat repair (FEAT-709), counted within the three launches; rejected work that was captured is held for review (FEAT-1039) and never advances to another seat. *(Amended 2026-12-19: replaces "advance instead of same-seat repair", which conflicted with FEAT-1039.)* Preserve FEAT-1040 and same-seat repair unchanged without cheap configuration. Keep restricted tasks strong-only. Pass the immediately failed label through `escalated_from` but only an authorized strong target gets strong effort or an exception to initial admission.

Bind retry arguments to CoderPrepareNativeArgs plus required UID. Check execution, task and terminal evidence or engine validation failure. Reject mismatches with `attempt_not_found` or `execution_scope_mismatch`. Atomically claim the transition, release the finished reservation once and return the existing TaskResult payload with attempts or `retry_native` preparation. Replay returns the recorded result without launching again. Keep merge and cleanup authoritative. Update worker allowlists and retry instructions.

### Module 3: Shipped roster and operator guidance

**Path**: both YAML files and wiki in §6. **Depends on** M2.

**Interface Skeleton** (configuration only, verified: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml:25`)

```yaml
# Measure before raising this strict ceiling. Preserve all strong identities.
cheap_max_points: 0
cheap_models:
  - {canonical_model: qwen, backend: nova, model: qwen.qwen3-coder-next}
  - {canonical_model: minimax, backend: nova, model: minimax.minimax-m2.5}
  - {canonical_model: haiku, backend: native, model: haiku}
```

Keep ergo, gemini, gpt-5.6-terra and sonnet plain.

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| Score projection and grouping | M1 | Legacy nulls, unknown vs N/A, secret exclusion, last sequence, failures, 11/12 samples, gap and rate regression |
| Band truth table | M1 | Empty policy, overlap, duplicate, zero override, two-point veto, hard limit and missing evidence |
| Rotation and transitions | M2 | Busy, suspended, missing and fallback identities, no plain, replay, cap and warning combinations |

### Integration Tests

| Test | Description |
|---|---|
| Native and MCP lifecycle | Probe and plan both YAMLs, record finish twice, merge twice, cancel, fail sink and verify UID join and no early release |
| Escalation | Cross kinds both ways, reject stale UID, recheck after probe substitution, verify efforts, branch ownership, validation and three-launch cap |
| Compatibility | Compare phase 1 and empty policy against existing plan, retry and blocking fixtures |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py
markers: none

### Test Data / Fixtures

Use synthetic assessments, fake dispatchers, native evidence, temporary git worktrees and JSONL fixtures. No live calls.

## 5. Acceptance Criteria

- [ ] AC1. Both seat kinds produce attributable score rows before selection changes. No duplicate attempts or invented measurements.
- [ ] AC2. Report first-attempt shares, escalations and sample-gated advice without changing policy.
- [ ] AC3. Only fully measured standard zeroes receive preference. Planning and admission enforce every ceiling and the two-point veto.
- [ ] AC4. Trivial tasks take free plain capacity in the same round. Missing plain capacity skips to strong on failure.
- [ ] AC5. No more than three launches on the new ladder. Empty policy preserves legacy behavior and restricted tasks never downgrade.
- [ ] AC6. Both rosters load identically with the three specified cheap identities, zero ceiling and documented warnings.

## 6. Codebase Contract

### Verified Imports

`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:140–154` imports ChunkAssigner, eligible_seats, is_strong_seat, ExecutionPool, CoderTelemetrySink, OutcomeRow and build_attempt_row.

### Existing Class Signatures

M1–M2 cite existing signatures inline. `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:277–282` has classification, total_points, component_points and evidence. `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:514` exposes `async select_free_seat(self, *, kind: SeatKind, tried_seats: Set[str], eligible_labels: Optional[Set[str]] = None, wait: bool = False) -> Optional[RosterSeat]`.

### Integration Points

| Component | Verified attachment |
|---|---|
| Scoring | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py:304` defines `evaluate_complexity`, missing metric logic at line 370 |
| Planning and admission | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2225`, native check at 2728 and MCP check at 4749 |
| Retry | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:2493` and 5497 currently assume a single escalation. Merge at 3970 excludes native telemetry |
| Observation | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:1091` dispatched/finished, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:422` worker tool |
| Report | `scripts/analyze_sdd_coder_usage.py:21` MIN_SAMPLES=12, UID join at 33, merged-only token cohort at 204 |

### Does NOT Exist (Anti-Hallucination)

`rg 'cheap_models|routing_band|preferred_labels|success_by_score|coder_retry_native' packages/ai-parrot/src/parrot/flows/dev_loop scripts/analyze_sdd_coder_usage.py` returned no matches. The existing tier filter (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:318`) has no score. Neither Python collections, Pydantic validators nor pandas grouping supply native attempt ownership, outcome semantics or roster transitions. No preferred package is listed at `sdd/CONVENTIONS.md:29`.

### Edit Sites (Blueprint Anchors)

Verified against `785327124cbb8026a455d2da29b7008643f0fbd2` with `grep -Fxc`. Class headers scope member edits. Worker anchors mark instruction insertion points. Change explicit tool allowlists in the same files where present.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` | MODIFY | `class ComplexityPolicy(BaseModel):` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py:103` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `def eligible_seats(` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py` | MODIFY | `class AttemptUsageRow(BaseModel):` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY | `class ExecutionPool:` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:91` | 1 |
| `scripts/analyze_sdd_coder_usage.py` | MODIFY | `def recommend(df: pd.DataFrame, *, max_tokens: int) -> pd.DataFrame:` | `scripts/analyze_sdd_coder_usage.py:127` | 1 |
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` | MODIFY | `        strong_models:` | `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml:50` | 1 |
| `examples/sdd-coder-mcp.yaml` | MODIFY | `        strong_models:` | `examples/sdd-coder-mcp.yaml:93` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `class PlannedTask(BaseModel):` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:392` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `class SddCoderEngine:` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:587` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | `class SddCoderToolkit(AbstractToolkit):` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:84` | 1 |
| `.claude/agents/sdd-worker.md` | MODIFY | `## Completion` | `.claude/agents/sdd-worker.md:740` | 1 |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | `## Completion` | `.agents/agents/sdd-worker/agent.md:709` | 1 |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | `## Completion` | `.agent/agents/sdd-worker/agent.md:368` | 1 |
| `.codex/agents/sdd-worker.toml` | MODIFY | `developer_instructions = """` | `.codex/agents/sdd-worker.toml:4` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | `## Completion` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:740` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | `## Completion` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:709` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | `developer_instructions = """` | `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:4` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `## The roster` | `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:72` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py` | MODIFY | `class TestRowShape:` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py:33` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py` | MODIFY | `class TestJoin:` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_usage_analysis.py:41` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py` | MODIFY | `async def test_complex_task_blocked_without_strong_models(` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py:177` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py` | MODIFY | `def test_assign_distinct_seats_per_chunk(tasks, seats):` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py:35` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py` | MODIFY | `async def test_pool_private_state(mock_suspension_store: Mock, sample_roster: RosterConfig, sample_seats: list) -> None:` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py:82` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py` | MODIFY | `async def test_engine_attempt_cwd_is_task_branch(git_sandbox_feature, noop_probe):` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py:128` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` | MODIFY | `async def test_engine_plan_from_real_index(git_sandbox_feature, explicit_model_roster, noop_probe):` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:35` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py` | MODIFY | `async def test_observation_does_not_settle_attempt(tmp_path: Path, git_sandbox_feature, noop_probe) -> None:` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py:48` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py` | MODIFY | `async def test_gate_runs_after_lint_and_banned_imports_before_merge_lock(git_sandbox_feature, monkeypatch):` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:86` | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Keep routing pure and deterministic. Recheck effective keys after probes and during admission. Never turn a reservation into acceptance. Keep worker copies aligned and use the existing observation channel.

### Known Risks / Gotchas

A fallback model can change tiers. A retried native task can leave a stale MCP record keyed by task alone. Test both. Rebuild stale plans once when the policy hash changes. Never interpret absent token counters as free usage.

### External Dependencies

None added. Existing Pydantic v2 (`packages/ai-parrot/pyproject.toml:54`) and pandas (`packages/ai-parrot/pyproject.toml:180`) support validation and offline aggregation.

## Worktree Strategy

**Isolation**: per-spec. One feature worktree with per-task sub-worktrees.
M2 → M1 consumes the scored band. M3 → M2 consumes policy and eligibility. M1 and M2 share models, engine, toolkit and worker files. Serialize overlapping edits. PR #2430 landed at a45d2aade3. Coordinate with FEAT-1050 (sdd-coder-engine-tech-debt-2, modules 2, 5, 6 and 9). Serialize overlapping engine edits, refresh anchors after the first merge and preserve cancellation settlement, attempt ownership and recovery restrictions.
No exclusive resources.

## Consequences

<!-- decision-audit: input_digest=sha256:d1ba498480a689052ac187f83f36331b2e4ed34b9ce90ebcf54ccf7016b25f91 evaluation_digest=sha256:1923a338b3b68fae145550d9479d15b09574e6f6167e30d76ba5e2f84ba72188 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: cheap-tier, complexity-routing, roster, sdd-coder, utility-seat
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "cheap-tier",
      "complexity-routing",
      "roster",
      "sdd-coder",
      "utility-seat"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md"
    }
  ],
  "evaluation_digest": "sha256:1923a338b3b68fae145550d9479d15b09574e6f6167e30d76ba5e2f84ba72188",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:d1ba498480a689052ac187f83f36331b2e4ed34b9ce90ebcf54ccf7016b25f91",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

Shared decisions from the brainstorm. Routing belongs to FEAT-1047 and utility operations to FEAT-1048.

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
- [x] How native seats write telemetry rows — *Owner: spec author*. FEAT-1047 uses verified terminal observations and merge reconciliation keyed by attempt UID.
- [x] Size bounds (input and output) for utility operations — *Owner: Jesus Lara*. Applies only to FEAT-1048: evaluate first.

## 9. Design Research Cross-Check

Status: skipped (brainstorm status is `exploration`. Independent design research requires `accepted`.)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

## 10. Documentation

- **Policy**: required
- **Pages**
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update roster identities, bands, retries, warnings and score report interpretation.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | Jesus Lara with Codex | Initial draft |
