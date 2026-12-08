---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-coder, dev-loop, roster, code-seat, complexity-routing]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md
  api_modules:
    - parrot.flows.dev_loop.sdd_coder.roster
---

# Feature Specification: Strong-only seats in the sdd-coder roster

**Feature ID**: FEAT-987
**Date**: 2026-12-08
**Author**: Jesus Lara
**Status**: draft
**Target version**: next release

> Source: direct request (no brainstorm / proposal). Follows FEAT-964 (Amazon Ergo seat) and FEAT-561
> (complexity routing, `sdd/specs/complex-sdd-tasks.spec.md`).

---

## 1. Motivation & Business Requirements

### Problem Statement

`complexity.strong_models` is a **permit**, not an exclusion. Tasks classified `complex` or `unknown` may only
run on a seat whose exact `(backend, model)` is listed there, but a `standard` task rotates over the **whole**
roster: `eligible_seats()` returns every seat unchanged for `standard`, and the expert `cheap` tier only sorts
strong seats last. An expensive thinking model placed in the roster (for example `moonshotai.kimi-k3` at
3 / 15 USD per MTok, or `gemini-4-neon`) is therefore spent on trivial work such as a lint fix. That defeats the
purpose of having seats of different strength: a strong seat exists for complex code reasoning, not for cheap
tasks. Today the only way to keep such a model off cheap tasks is to leave it out of the roster, which also
removes it from complex tasks.

### Goals

- **G1** — A roster seat can declare `strong_only: true`. Such a seat is eligible only for `complex` /
  `unknown` tasks and for the `complex` expert-tier hint.
- **G2** — A `strong_only` seat is never selected for a `standard` task: not at planning, not at dispatch
  admission, not as a retry seat, not by native preparation, and not through the `standard` / `cheap` expert-tier
  hints. Planner-side eligibility and dispatch-time admission stay in step.
- **G3** — Misconfiguration fails at start-up: a `strong_only` seat whose `(backend, model)` is not in
  `complexity.strong_models` could never run and is a configuration error.
- **G4** — A `standard` task with no eligible seat (every available seat is `strong_only`) is reported as a
  routing block with its own error code; other ready tasks keep dispatching. The roster warnings name the
  situation before any task is planned.
- **G5** — Default `false`: a roster without the flag behaves exactly as today.
- **G6** — The three tracked roster copies document the flag and are aligned with the current seats: `qwen` on
  `qwen.qwen3-coder-next`, a `minimax` seat (`minimax.minimax-m2.5`), and `kimi-k3` (`moonshotai.kimi-k3`) and
  `gemini-4-neon` as `strong_only` seats with matching `strong_models` rows.

### Non-Goals (explicitly out of scope)

- Changing how a task is classified (`ComplexityPolicy` bands, thresholds, evidence).
- Making every strong model exclusive by default. The flag is per seat and opt-in; `sonnet`, `opus` and the
  `gpt-5.6-*` seats keep serving standard tasks until an operator flags them.
- The operator-local, git-ignored `.parrot/mcp-toolkits.yaml`; the operator edits it by hand.
- Deferred: a per-seat cost field and cost-ordered routing — justified once seats carry price data and the
  `cheap` tier needs a real ordering rather than the strong / non-strong split.
- Deferred: a global `complexity.strong_exclusive` switch — justified if operators end up flagging every strong
  seat by hand.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:dc254bbd55a094a42eb75cb8e5482ed6300539d4c55751cd02328a0226d8ce1a evaluation_digest=sha256:4ca3f4b6fc7e09f228fffca07007a294e9632d66c38c6356bbf1eda213889a6e rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One boolean on `RosterSeat` and one filter applied at every place that today treats `standard` as "any seat".

- `RosterSeat.strong_only: bool = False`.
- `eligible_seats()` — for `standard`, return the seats that are not `strong_only` (roster order kept). The
  `complex` / `unknown` branch is unchanged, so a `strong_only` seat that is in `strong_models` stays eligible
  there.
- `eligible_seats_for_tier()` — the `standard` and `cheap` hints drop `strong_only` seats; `complex` is unchanged.
- `validate_strong_only_seats()` — new function in `roster.py`, called from `SddCoderEngine.__init__`. It raises
  `ValueError` naming every `strong_only` seat whose `(backend, model)` (`backend="native"` for native seats) is
  not in `complexity.strong_models`. It lives in the engine constructor, not in a `RosterConfig` validator,
  because `SddCoderToolkit.__init__` installs the `complexity` block with `model_copy(update=...)`, which does
  not re-run model validators.
- Engine admission, kept in step with the planner:
  - `plan()` — a `standard` task with no eligible seat gets a `ComplexityBlock` with the new code
    `standard_seat_unavailable` (the existing branch emits `complex_model_unavailable` for every
    classification).
  - `_eligible_retry_labels()` — for a `standard` task it returns the label set from `eligible_seats()` when
    the roster holds at least one `strong_only` seat, and `None` (unrestricted, today's behaviour) otherwise.
  - `_run_attempt()` — a `standard` task on a `strong_only` seat raises `CoderFailure("standard_seat_unavailable")`
    before any worktree or dispatcher is created.
  - `prepare_native()` — the same refusal for a native `strong_only` seat, before `manager.create()`.
- `ExecutionPool._roster_warnings()` — adds a warning when every seat is `strong_only`.

`ChunkAssigner` needs no change: `assign()` and `retry_seat()` already honour `eligible_labels`.

### Component Diagram

```
mcp-toolkits.yaml ──→ SddCoderToolkit ──→ SddCoderEngine.__init__ ──→ validate_strong_only_seats()
                                               │
              plan() ──→ eligible_seats() ─────┤  standard: seats without strong_only
              _eligible_retry_labels() ────────┤  complex/unknown: strong_models match (unchanged)
              _run_attempt() / prepare_native()┘  admission refuses standard on a strong_only seat
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `RosterSeat` | extends | one field, default `False` |
| `eligible_seats` / `eligible_seats_for_tier` | modifies | filter on the `standard` and `cheap` paths |
| `SddCoderEngine` | modifies | constructor validation; plan block code; retry labels; two admission checks |
| `ExecutionPool._roster_warnings` | modifies | one more advisory |
| `COMPLEXITY_ERROR_CODES` / `ERROR_CODES` | extends | `standard_seat_unavailable` |

### Data Models

```python
class RosterSeat(BaseModel):
    ...
    strong_only: bool = False
```

### New Public Interfaces

```python
def validate_strong_only_seats(config: RosterConfig) -> None: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: seat flag and error code | R6 | `RosterSeat` — verified: `sdd_coder/models.py:158`; `COMPLEXITY_ERROR_CODES` — verified: `sdd_coder/complexity_models.py:298`; `ERROR_CODES` — verified: `sdd_coder/models.py:51` | G1, G4, G5, AC1 | one field, one code in two sets | ~6 |
| M2: eligibility and validation | R7 | `eligible_seats` — verified: `sdd_coder/roster.py:257`; `eligible_seats_for_tier` — verified: `sdd_coder/roster.py:299`. Nothing validates a seat against the policy: Does NOT Exist `validate_strong_only_seats` (query: `grep -rn "strong_only" packages/`) | G1, G2, G3, AC2–AC5 | two filters, 1 function | ~30 |
| M3: engine admission and warnings | R7 | `plan` block branch — verified: `sdd_coder/engine.py:2077`; `_eligible_retry_labels` — verified: `sdd_coder/engine.py:2296`; `_run_attempt` admission — verified: `sdd_coder/engine.py:3951`; `prepare_native` — verified: `sdd_coder/engine.py:2504`; `_roster_warnings` — verified: `sdd_coder/pool.py:299`. No standard-task admission exists: Does NOT Exist `standard_seat_unavailable` (query: `grep -rn "standard_seat_unavailable" packages/`) | G2, G3, G4, AC3, AC6–AC10 | 5 edits at existing sites | ~45 |
| M4: roster copies and docs | R6 | shipped template — verified: `parrot/mcp/_toolkit_templates/sdd-coder.yaml:24`; example — verified: `examples/sdd-coder-mcp.yaml:67`; wiki seat table — verified: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:138` | G6, AC11, AC12 | config and prose only | ~40 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 2 · deferred 2 · est. new LOC ~120

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | field name, type, default and the code string are fixed below | — |
| M2 | yes | signatures, filter rule and error message content fixed below | — |
| M3 | no | — | five admission sites in a 4 800-line engine; each must be read in context to stay in step |
| M4 | yes | seat rows and `strong_models` rows fixed in M4 below | — |

### Module 1: Seat flag and error code

- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py`
- **Responsibility**: declare the flag and the block code.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # sdd_coder/models.py  (modifies RosterSeat, verified: models.py:158)
  class RosterSeat(BaseModel):
      effort: Optional[SeatEffort] = None  # verified: models.py:170
      strong_only: bool = False
      """True: the seat serves only complex/unknown tasks, never standard ones."""

  # sdd_coder/models.py  ERROR_CODES (verified: models.py:51)  += "standard_seat_unavailable"
  # sdd_coder/complexity_models.py  COMPLEXITY_ERROR_CODES (verified: complexity_models.py:298)
  #   += "standard_seat_unavailable"   (ComplexityBlock._validate_code rejects any other code)
  ```

### Module 2: Eligibility and validation

- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
- **Responsibility**: the single definition of which seats a classification or tier may use, and the start-up
  check.
- **Depends on**: Module 1 (`RosterSeat.strong_only`).
- **Interface Skeleton**:
  ```python
  # sdd_coder/roster.py  (modifies eligible_seats, verified: roster.py:257)
  def eligible_seats(
      assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy
  ) -> List[RosterSeat]:
      """standard: seats without strong_only, in order. complex/unknown: unchanged."""

  # (modifies eligible_seats_for_tier, verified: roster.py:299)
  def eligible_seats_for_tier(
      tier: str, seats: List[RosterSeat], policy: ComplexityPolicy, config: RosterConfig
  ) -> List[RosterSeat]:
      """standard and cheap hints exclude strong_only seats; complex is unchanged."""

  # new
  def validate_strong_only_seats(config: RosterConfig) -> None:
      """Raise ValueError listing every strong_only seat whose (backend, model) -- backend "native"
      for kind="native" -- is not in config.complexity.strong_models. Returns None otherwise."""
  ```

### Module 3: Engine admission and warnings

- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py`
- **Responsibility**: enforce the rule at dispatch time and report it.
- **Depends on**: Modules 1 and 2.
- **Interface Skeleton** (no new public symbol; behaviour of existing methods):
  ```python
  # engine.py  SddCoderEngine.__init__ (verified: engine.py:514, `self.roster, self._probe = roster, ...`)
  #   calls validate_strong_only_seats(roster) first; ValueError propagates.

  # engine.py  plan() (verified: engine.py:2077)
  #   empty eligible set: code is "standard_seat_unavailable" when assessment.classification == "standard",
  #   "complex_model_unavailable" otherwise (unchanged). details carries "classification".

  async def _eligible_retry_labels(self, ctx, task, *, execution_id=None) -> Optional[Set[str]]:
      """standard task: None when no roster seat is strong_only (unchanged); otherwise the labels of
      eligible_seats(). complex/unknown and the missing-assessment branch: unchanged."""  # verified: engine.py:2296

  # engine.py  _run_attempt() (verified: engine.py:3951)
  #   assessment is standard and seat.strong_only -> CoderFailure("standard_seat_unavailable", ...), raised in
  #   the same admission block, before sub-worktree or dispatcher creation.

  # engine.py  prepare_native() (verified: engine.py:2504; else-branch `model = seat.model or "haiku"`)
  #   standard assessment and seat.strong_only -> CoderFailure("standard_seat_unavailable", ...) before
  #   manager.create().

  # pool.py  ExecutionPool._roster_warnings() (verified: pool.py:299)
  #   appends "Roster has only strong_only seats; every standard task will block at admission." when every
  #   seat in self._seats is strong_only. Existing warnings are kept; the two early returns become appends.
  ```

### Module 4: Roster copies and documentation

- **Path**: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`, `examples/sdd-coder-mcp.yaml`,
  `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
- **Responsibility**: document `strong_only` and align the tracked rosters.
- **Depends on**: Module 1 (the template is loaded through `RosterSeat` by a pinned test).
- **Decided content**:
  - `qwen` seat model becomes `qwen.qwen3-coder-next` in all three copies.
  - Add `{label: minimax, kind: mcp, backend: nova, model: minimax.minimax-m2.5}` to the template and example,
    and a row to the wiki table.
  - Add `{label: kimi-k3, kind: mcp, backend: nova, model: moonshotai.kimi-k3, strong_only: true}` with
    `{canonical_model: kimi-k3, backend: nova, model: moonshotai.kimi-k3}` under `strong_models`.
  - Template: add `{label: gemini-4-neon, kind: mcp, backend: google_antigravity, model: gemini-4-neon,
    strong_only: true}` with `{canonical_model: gemini-4-neon, backend: google_antigravity, model: gemini-4-neon}`.
    Example: its existing `antigravity` and `agy` seats (already in `strong_models`) gain `strong_only: true`.
  - A comment block in the template and example, and a wiki subsection, stating the rule, the default and the
    start-up error. The wiki seat table gains a `strong_only` column.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_eligible_seats_standard_excludes_strong_only` | M2 | standard: flagged seats dropped, order kept |
| `test_eligible_seats_complex_keeps_strong_only` | M2 | complex and unknown: a flagged strong seat stays eligible |
| `test_eligible_seats_standard_unchanged_without_flag` | M2 | no flag anywhere: all seats returned (G5) |
| `test_eligible_seats_for_tier_excludes_strong_only` | M2 | `standard` and `cheap` hints drop flagged seats; `complex` keeps them |
| `test_validate_strong_only_seats_rejects_unlisted` | M2 | flagged MCP seat and flagged native seat not in `strong_models` raise `ValueError` naming the label |
| `test_validate_strong_only_seats_accepts_listed` | M2 | flagged seats listed in `strong_models` pass |
| `test_engine_init_rejects_unlisted_strong_only` | M3 | `SddCoderEngine(...)` raises; also through `SddCoderToolkit` with a separate `complexity` kwarg |
| `test_plan_blocks_standard_when_only_strong_only` | M3 | block code `standard_seat_unavailable`; a complex task in the same wave still plans |
| `test_plan_never_assigns_standard_to_strong_only` | M3 | mixed roster: no standard task lands on a flagged seat |
| `test_retry_labels_standard_restricted_with_strong_only` | M3 | label set excludes flagged seats; `None` when the roster has no flag |
| `test_run_attempt_refuses_standard_on_strong_only` | M3 | `standard_seat_unavailable`, no sub-worktree created |
| `test_prepare_native_refuses_standard_on_strong_only` | M3 | same refusal for a native flagged seat |
| `test_roster_warnings_all_strong_only` | M3 | advisory present |
| `test_shipped_template_strong_only_seats_are_listed` | M4 | template loads and `validate_strong_only_seats` passes; `kimi-k3` and `gemini-4-neon` are flagged |

### Integration Tests

| Test | Description |
|---|---|
| `test_eligible_seats_agrees_with_dispatch_admission` (existing, extended) | planner eligibility and dispatch admission agree for a flagged seat on all three classifications |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py
markers: none

### Test Data / Fixtures

Reuse `_assessment(classification)` in `test_roster.py` (verified: `test_roster.py:131`) and build seats with
`RosterSeat(label=..., kind=..., backend=..., model=..., strong_only=True)`.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `RosterSeat(label="x", kind="mcp", backend="nova", model="m").strong_only is False`; `strong_only: true`
      parses from YAML.
- [ ] **AC2** — `eligible_seats` for `standard` returns no `strong_only` seat and keeps roster order.
- [ ] **AC3** — For `complex` and `unknown`, results are identical to today for any roster, flagged or not.
- [ ] **AC4** — `eligible_seats_for_tier` returns no `strong_only` seat for the `standard` and `cheap` hints.
- [ ] **AC5** — A `strong_only` seat missing from `complexity.strong_models` makes `SddCoderEngine(...)` raise
      `ValueError` naming the seat label, including when `complexity` reaches the toolkit as a separate kwarg.
- [ ] **AC6** — `plan()` never assigns a `standard` task to a `strong_only` seat.
- [ ] **AC7** — With only `strong_only` seats available, a `standard` task yields a routing block with code
      `standard_seat_unavailable`, and a `complex` task in the same wave is still planned.
- [ ] **AC8** — A failed `standard` attempt is never retried on a `strong_only` seat.
- [ ] **AC9** — `_run_attempt` and `prepare_native` refuse a `standard` task on a `strong_only` seat with
      `standard_seat_unavailable` before allocating a worktree.
- [ ] **AC10** — A roster without any `strong_only` seat produces the same plan, retry set and warnings as
      before this change (the existing sdd_coder tests pass unmodified, apart from the extended agreement test).
- [ ] **AC11** — The shipped template and the example load, pass `validate_strong_only_seats`, carry `qwen` on
      `qwen.qwen3-coder-next`, a `minimax` seat, and `kimi-k3` and Gemini 4 Neon seats flagged `strong_only` with
      matching `strong_models` rows.
- [ ] **AC12** — `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` documents the flag and its seat table matches
      the shipped template (`parrot sdd techwiki check`).
- [ ] **AC13** — The Validation Contract tests pass and `ruff check` is clean on the touched files.
- [ ] **AC14** — No public symbol, file or dependency beyond §3 Interface Skeletons and §6 Edit Sites.

---

## 6. Codebase Contract

Paths below are relative to `packages/ai-parrot/src/parrot/flows/dev_loop/` unless they start with `packages/`,
`examples/` or `wiki/`.

### Verified Imports

```python
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat  # verified: sdd_coder/models.py:158, :336
from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, RosterProbe, available_seats, eligible_seats  # verified: sdd_coder/engine.py:135
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy, StrongModelIdentity  # verified: sdd_coder/complexity_models.py:103, :83
```

### Existing Class Signatures

```python
# sdd_coder/models.py
class RosterSeat(BaseModel):                      # line 158
    label: str = Field(..., min_length=1, max_length=32)   # line 165
    kind: SeatKind = "mcp"                        # line 166
    backend: Optional[DevAgentBackend] = None     # line 167
    model: str = ""                               # line 168
    fallback_model: str = ""                      # line 169
    effort: Optional[SeatEffort] = None           # line 170

class RosterConfig(BaseModel):                    # line 336
    seats: List[RosterSeat] = Field(..., min_length=1)     # line 339
    complexity: ComplexityPolicy = Field(default_factory=ComplexityPolicy)  # line 344
    expert_tier_seats: Dict[str, Literal["complex", "standard", "cheap"]]   # line 348

# sdd_coder/complexity_models.py
class StrongModelIdentity(BaseModel):             # line 83   fields: canonical_model, backend, model, effort
class ComplexityPolicy(BaseModel):                # line 103
    strong_models: Tuple[StrongModelIdentity, ...] = ()    # line 129
COMPLEXITY_ERROR_CODES: frozenset[str]            # line 298
class ComplexityBlock(BaseModel):                 # line 313  `_validate_code` rejects codes outside the set (line 335)

# sdd_coder/roster.py
def eligible_seats(assessment, seats, policy) -> List[RosterSeat]            # line 257
def eligible_seats_for_tier(tier, seats, policy, config) -> List[RosterSeat] # line 299
class ChunkAssigner:                              # line 339
    def assign(self, wave, task_files, *, eligible_labels=None) -> List[PlanChunk]           # line 347
    def retry_seat(self, failed_label, exclude, *, eligible_labels=None) -> Optional[RosterSeat]  # line 431

# sdd_coder/engine.py
class SddCoderEngine:                             # line 492
    async def plan(...)                           # line 1972
    async def _eligible_retry_labels(self, ctx, task, *, execution_id=None) -> Optional[Set[str]]  # line 2296
    async def prepare_native(...)                 # line 2504
    async def _run_attempt(...)                   # line 3824
    async def _select_retry_seat(self, pool, failed_label, tried_seats, *, eligible_labels=None)   # line 4577

# sdd_coder/pool.py
class ExecutionPool:
    def _roster_warnings(self) -> List[str]       # line 299

# sdd_coder/toolkit.py
class SddCoderToolkit:  # __init__ builds RosterConfig (line 138), then
    # cfg = cfg.model_copy(update={"complexity": cfg.complexity.model_validate(complexity)})  -- no re-validation
```

`DevAgentBackend` (verified: `models/base.py:429`) already includes `nova` and `google_antigravity`.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `validate_strong_only_seats` | `SddCoderEngine.__init__` | call before `self.roster` is used | `sdd_coder/engine.py:514` |
| `RosterSeat.strong_only` | `eligible_seats` standard branch | attribute read | `sdd_coder/roster.py:287` |
| `standard_seat_unavailable` | `ComplexityBlock.code` | closed set | `sdd_coder/complexity_models.py:335` |

### Does NOT Exist (Anti-Hallucination)

- ~~`RosterSeat.strong_only`~~, ~~`validate_strong_only_seats`~~, ~~`standard_seat_unavailable`~~ — added by this
  spec (`grep -rn "strong_only\|standard_seat_unavailable" packages/` is empty at the base commit).
- ~~`RosterSeat.cost` / `RosterSeat.price` / `RosterSeat.tier`~~ — seats carry no cost or tier data.
- ~~`ComplexityPolicy.strong_exclusive`~~ — no global switch; do not add one.
- ~~`StrongModelIdentity.seat_label`~~ — identities match on `(backend, model)` only.
- ~~a `RosterConfig` model validator that sees the final `complexity`~~ — the toolkit swaps it in with
  `model_copy`, so validation must run in the engine constructor.

### Edit Sites (Blueprint Anchors)

Verified against: `b5240c0848`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `    effort: Optional[SeatEffort] = None` | `models.py:170` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `ERROR_CODES: frozenset[str] = frozenset(` | `models.py:51` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` | MODIFY | `        "complex_model_unavailable",` (inside `COMPLEXITY_ERROR_CODES`) | `complexity_models.py:302` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `    if assessment.classification == "standard":` | `roster.py:287` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `        return sorted(seats, key=_is_strong)` then the final `    return list(seats)` of `eligible_seats_for_tier` | `roster.py:324-325` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        self.roster, self._probe = roster, probe or RosterProbe(smoke_timeout_s=roster.smoke_timeout_s)` | `engine.py:514` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `                eligible = eligible_seats(assessment, seats, self.roster.complexity)` | `engine.py:2077` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `        if assessment.classification not in ("complex", "unknown"):` | `engine.py:2321` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `            model = seat.model or "haiku"` | `engine.py:2549` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `            if assessment is not None and assessment.classification in ("complex", "unknown"):` | `engine.py:3951` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py` | MODIFY | `    def _roster_warnings(self) -> List[str]:` | `pool.py:299` | 1 |
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` | MODIFY | `        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}` | `sdd-coder.yaml:25` | 1 |
| `examples/sdd-coder-mcp.yaml` | MODIFY | `        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}` | `sdd-coder-mcp.yaml:68` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `\| label \| kind \| backend \| model \| fallback_model \|` | `sdd-coder-orchestrator.md:138` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Match seats to the policy exactly as `eligible_seats` does: key `(backend, model)`, with `backend = "native"`
  for `kind == "native"`. Never match on label or alias.
- Raise `CoderFailure(code, message, task_id=...)` for admission refusals, as the neighbouring
  `complex_model_unavailable` branches do.
- Keep the `eligible_seats` docstring's statement that planner eligibility and dispatch admission must stay in
  step, and extend it to the `standard` rule.

### Known Risks / Gotchas

- **`None` versus a set in `_eligible_retry_labels`.** `None` means unrestricted. Returning a set for every
  standard task would change retry behaviour for rosters without the flag; return a set only when the roster has
  a `strong_only` seat (AC10).
- **Native seats in `_run_attempt`.** The existing complex check compares `seat.backend` directly because only
  MCP seats reach that path. The new standard check reads `seat.strong_only` and needs no backend mapping.
- **Fallback models.** `available_seats` substitutes a smoke-test `fallback_model` before planning. A
  `strong_only` seat whose model was replaced no longer matches `strong_models`, so it is eligible for nothing;
  that is correct (it must not serve standard tasks) and is visible in the plan's seat report.
- **Shipped template test.** `test_shipped_template_has_two_retry_capable_strong_seats` requires at least two
  non-native strong seats; adding flagged strong seats only raises that count.
- **Seats that are in `strong_models` but not flagged** keep serving standard tasks. That is the opt-in default
  (G5), not a defect.
- **`standard_seat_unavailable` must be added to both closed sets** (`ERROR_CODES` and `COMPLEXITY_ERROR_CODES`);
  `ComplexityBlock` rejects a code missing from the second.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:dc254bbd55a094a42eb75cb8e5482ed6300539d4c55751cd02328a0226d8ce1a evaluation_digest=sha256:4ca3f4b6fc7e09f228fffca07007a294e9632d66c38c6356bbf1eda213889a6e rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/strong-only-seats.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: code-seat, complexity-routing, roster, sdd-coder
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
      "code-seat",
      "complexity-routing",
      "roster",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/strong-only-seats.spec.md"
    }
  ],
  "evaluation_digest": "sha256:4ca3f4b6fc7e09f228fffca07007a294e9632d66c38c6356bbf1eda213889a6e",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:dc254bbd55a094a42eb75cb8e5482ed6300539d4c55751cd02328a0226d8ce1a",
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

- [ ] The template's Gemini 4 Neon seat uses `google_antigravity` / `gemini-4-neon`, as the example already
      does. Should it be the `google_coding` (agy) seat `gemini-4-neon-high` instead, or both? — *Owner: Jesus Lara*
- [ ] Should the shipped template also flag `opus`, `sonnet` and the `gpt-5.6-*` seats `strong_only`? This spec
      leaves them unflagged so standard tasks keep their current rotation. — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document — the spec was written from a direct request)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: `strong_only` rule, start-up error,
    `standard_seat_unavailable`, refreshed seat table.
- **API modules**:
  - `parrot.flows.dev_loop.sdd_coder.roster`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**: M2 → M1 (reads `RosterSeat.strong_only`); M3 → M1 (error code) and M2 (calls
  `validate_strong_only_seats`, relies on the `eligible_seats` rule); M4 → M1 (the pinned template test loads
  seats through `RosterSeat`) and M2 (its new test calls `validate_strong_only_seats`).
  M3 and M4 have no edge between them and may run concurrently.
- **Shared files**: `tests/flows/dev_loop/sdd_coder/test_roster.py` is extended by M2 and M4 — serialize those
  two tasks, or put the M4 test in `test_toolkit.py`.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none. FEAT-964 is already merged to `dev`.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Jesus Lara | Initial draft |
