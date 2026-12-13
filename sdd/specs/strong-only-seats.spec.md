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

# Feature Specification: Strong models are strong-only in the sdd-coder roster

**Feature ID**: FEAT-987
**Date**: 2026-12-08
**Author**: Jesus Lara
**Status**: approved
**Target version**: next release

> Source: direct request (no brainstorm / proposal). Follows FEAT-964 (Amazon Ergo seat) and FEAT-561
> (complexity routing, `sdd/specs/complex-sdd-tasks.spec.md`).
>
> **Revision 2026-12-08 (b) — no per-seat flag.** The first draft added an opt-in `strong_only` flag per seat.
> The owner simplified it: every model listed under `complexity.strong_models` is strong-only, with no new
> configuration key. The slug keeps its name; `RosterSeat.strong_only` and `validate_strong_only_seats` from the
> first draft are not built.

---

## 1. Motivation & Business Requirements

### Problem Statement

`complexity.strong_models` is a **permit**, not an exclusion. Tasks classified `complex` or `unknown` may only
run on a seat whose exact `(backend, model)` is listed there, but a `standard` task rotates over the **whole**
roster: `eligible_seats()` returns every seat unchanged for `standard`, and the expert `cheap` tier only sorts
strong seats last. An expensive thinking model (`gemini-4-neon-high`, `opus`, `gpt-5.6-sol`, `moonshotai.kimi-k3`
at 3 / 15 USD per MTok) is therefore spent on trivial work such as running a pytest or fixing a lint error. That
defeats the purpose of having seats of different strength.

### Goals

- **G1** — A seat whose `(backend, model)` is listed in `complexity.strong_models` (a *strong seat*) serves only
  `complex` / `unknown` tasks. Every other seat (a *plain seat*) serves only `standard` tasks, as today.
- **G2** — A strong seat is never selected for a `standard` task: not at planning, not at dispatch admission,
  not as a retry seat, not by native preparation, and not through the `standard` / `cheap` expert-tier hints.
  Planner-side eligibility and dispatch-time admission stay in step.
- **G3** — No new configuration key. `strong_models` is the single place that decides a seat's role.
- **G4** — A `standard` task with no plain seat available is reported as a routing block with its own error
  code; other ready tasks keep dispatching. The roster warnings name the situation.
- **G5** — A roster with an empty `strong_models` behaves exactly as today.
- **G6** — The tracked roster copies follow the owner's split and the current seats:
  - strong: `opus`, `gpt-5.6-sol`, `kimi-k3` (`moonshotai.kimi-k3`), `agy` (`google_coding` /
    `gemini-4-neon-high`);
  - plain: `sonnet`, `haiku`, `gpt-5.6-terra` (the last two leave `strong_models`), `qwen` on
    `qwen.qwen3-coder-next`, `ergo`, a new `minimax` seat (`minimax.minimax-m2.5`), `gemini`, `codex-spark`.

### Non-Goals (explicitly out of scope)

- Changing how a task is classified (`ComplexityPolicy` bands, thresholds, evidence).
- A per-seat `strong_only` flag or a global switch (rejected by the owner on 2026-12-08: the list is the switch).
- The operator-local, git-ignored `.parrot/mcp-toolkits.yaml`; the operator edits it by hand once this ships.
- Deferred: a per-seat cost field and cost-ordered routing — justified once seats carry price data and the
  `cheap` tier needs an ordering among plain seats.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:dfb4aa0462e2ae2bb0ccf8277aaacca4ef148ea3fbd070df33166f73c5b4b020 evaluation_digest=sha256:b5b071c2f4f582cc551bfc2b2e107edaf0b3c12f9da95eb8c7232ee81af45e2f rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One predicate, applied at every place that today treats `standard` as "any seat".

- `is_strong_seat(seat, policy) -> bool` — new function in `roster.py`: true when `(backend, seat.model)` is in
  `policy.strong_models`, with `backend = "native"` for `kind == "native"` seats. This is the rule
  `eligible_seats` already applies inline for `complex` / `unknown`.
- `eligible_seats()` — for `standard`, return the seats that are **not** strong (roster order kept). The
  `complex` / `unknown` branch returns the same result as today.
- `eligible_seats_for_tier()` — the `standard` and `cheap` hints return the plain seats in roster order; `complex`
  is unchanged. `cheap` no longer needs its strong-last sort, so both hints share one path.
- Engine admission, kept in step with the planner:
  - `plan()` — a `standard` task with no eligible seat gets a `ComplexityBlock` with the new code
    `standard_seat_unavailable` (the existing branch emits `complex_model_unavailable` for every
    classification).
  - `_eligible_retry_labels()` — for a `standard` task it returns the labels of `eligible_seats()` when
    `strong_models` is non-empty, and `None` (unrestricted, today's behaviour) when it is empty.
  - `_run_attempt()` — a `standard` task on a strong seat raises `CoderFailure("standard_seat_unavailable")`
    before any worktree or dispatcher is created.
  - `prepare_native()` — the same refusal for a native strong seat, before `manager.create()`.
- `ExecutionPool._roster_warnings()` — adds a warning when `strong_models` is non-empty and no seat is plain.

`ChunkAssigner` needs no change: `assign()` and `retry_seat()` already honour `eligible_labels`.

### Component Diagram

```
complexity.strong_models ──→ is_strong_seat(seat, policy)
                                   │
        plan() ──→ eligible_seats()┤  standard: plain seats        complex/unknown: strong seats
        _eligible_retry_labels() ──┤
        _run_attempt() ────────────┤  admission refuses standard on a strong seat
        prepare_native() ──────────┘
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `eligible_seats` / `eligible_seats_for_tier` | modifies | `standard` and `cheap` paths exclude strong seats |
| `SddCoderEngine` | modifies | plan block code; retry labels; two admission checks |
| `ExecutionPool._roster_warnings` | modifies | one more advisory |
| `COMPLEXITY_ERROR_CODES` / `ERROR_CODES` | extends | `standard_seat_unavailable` |

### Data Models

No model changes.

### New Public Interfaces

```python
def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: error code | R6 | `COMPLEXITY_ERROR_CODES` — verified: `sdd_coder/complexity_models.py:298`; `ERROR_CODES` — verified: `sdd_coder/models.py:51` | G4, AC6 | one code in two sets | ~2 |
| M2: eligibility rule | R7 | `eligible_seats` — verified: `sdd_coder/roster.py:257`; `eligible_seats_for_tier` — verified: `sdd_coder/roster.py:299`. The strong test exists only inline: Does NOT Exist `is_strong_seat` (query: `grep -rn "def is_strong_seat\|def _is_strong" packages/ai-parrot/src` finds only the nested `_is_strong` closure at `roster.py:320`) | G1, G2, G3, G5, AC1–AC4 | 1 function, two filters | ~20 |
| M3: engine admission and warnings | R7 | `plan` block branch — verified: `sdd_coder/engine.py:2077`; `_eligible_retry_labels` — verified: `sdd_coder/engine.py:2296`; `_run_attempt` admission — verified: `sdd_coder/engine.py:3951`; `prepare_native` — verified: `sdd_coder/engine.py:2504`; `_roster_warnings` — verified: `sdd_coder/pool.py:299`. No standard-task admission exists: Does NOT Exist `standard_seat_unavailable` (query: `grep -rn "standard_seat_unavailable" packages/`) | G2, G4, G5, AC5–AC9 | 5 edits at existing sites | ~40 |
| M4: roster copies and docs | R6 | shipped template — verified: `parrot/mcp/_toolkit_templates/sdd-coder.yaml:24`; example — verified: `examples/sdd-coder-mcp.yaml:67`; wiki seat table — verified: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:138` | G6, AC10, AC11 | config and prose only | ~40 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 2 · deferred 1 · est. new LOC ~100

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | the code string and both sets are fixed below | — |
| M2 | yes | signature and filter rule fixed below | — |
| M3 | no | — | five admission sites in a 4 800-line engine; each must be read in context to stay in step |
| M4 | yes | seat rows and `strong_models` rows fixed in M4 below | — |

### Module 1: Error code

- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py`
- **Responsibility**: declare the block code for a standard task with no plain seat.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # sdd_coder/models.py  ERROR_CODES (verified: models.py:51)  += "standard_seat_unavailable"
  # sdd_coder/complexity_models.py  COMPLEXITY_ERROR_CODES (verified: complexity_models.py:298)
  #   += "standard_seat_unavailable"   (ComplexityBlock._validate_code rejects any other code)
  ```

### Module 2: Eligibility rule

- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`
- **Responsibility**: the single definition of which seats a classification or tier may use.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # sdd_coder/roster.py  (new)
  def is_strong_seat(seat: RosterSeat, policy: ComplexityPolicy) -> bool:
      """True when (backend, seat.model) is one of policy.strong_models, with backend "native" for
      kind="native" seats. Never matches a label or an alias."""

  # (modifies eligible_seats, verified: roster.py:257)
  def eligible_seats(
      assessment: ComplexityAssessment, seats: List[RosterSeat], policy: ComplexityPolicy
  ) -> List[RosterSeat]:
      """standard: the seats that are not strong, in order. complex/unknown: the strong seats (unchanged)."""

  # (modifies eligible_seats_for_tier, verified: roster.py:299)
  def eligible_seats_for_tier(
      tier: str, seats: List[RosterSeat], policy: ComplexityPolicy, config: RosterConfig
  ) -> List[RosterSeat]:
      """standard and cheap hints: plain seats in roster order. complex: unchanged."""
  ```

### Module 3: Engine admission and warnings

- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py`
- **Responsibility**: enforce the rule at dispatch time and report it.
- **Depends on**: Modules 1 and 2.
- **Interface Skeleton** (no new public symbol; behaviour of existing methods):
  ```python
  # engine.py  plan() (verified: engine.py:2077)
  #   empty eligible set: code is "standard_seat_unavailable" when assessment.classification == "standard",
  #   "complex_model_unavailable" otherwise (unchanged). details carries "classification".

  async def _eligible_retry_labels(self, ctx, task, *, execution_id=None) -> Optional[Set[str]]:
      """standard task: None when complexity.strong_models is empty (unchanged); otherwise the labels of
      eligible_seats(). complex/unknown and the missing-assessment branch: unchanged."""  # verified: engine.py:2296

  # engine.py  _run_attempt() (verified: engine.py:3951)
  #   assessment is standard and is_strong_seat(seat, policy) -> CoderFailure("standard_seat_unavailable", ...),
  #   raised in the same admission block, before sub-worktree or dispatcher creation.

  # engine.py  prepare_native() (verified: engine.py:2504; else-branch `model = seat.model or "haiku"`, :2549)
  #   standard assessment and is_strong_seat(seat, policy) -> CoderFailure("standard_seat_unavailable", ...)
  #   before manager.create().

  # pool.py  ExecutionPool._roster_warnings() (verified: pool.py:299)
  #   appends "Roster has only strong seats; every standard task will block at admission." when strong_models
  #   is non-empty and no seat in self._seats is plain. Existing warnings are kept; the early return for
  #   "fewer than two MCP retry-capable strong seats" becomes an append.
  ```

### Module 4: Roster copies and documentation

- **Path**: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`, `examples/sdd-coder-mcp.yaml`,
  `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
- **Responsibility**: apply the owner's strong / plain split and document the rule.
- **Depends on**: Module 2 (its test reads the template through `eligible_seats`).
- **Decided content**:
  - `qwen` seat model becomes `qwen.qwen3-coder-next` in all three copies.
  - Add `{label: minimax, kind: mcp, backend: nova, model: minimax.minimax-m2.5}` (plain) to the template and the
    example, and a row to the wiki table.
  - Add `{label: kimi-k3, kind: mcp, backend: nova, model: moonshotai.kimi-k3}` to the template and the example.
  - Template: add `{label: agy, kind: mcp, backend: google_coding, model: gemini-4-neon-high}`.
  - `strong_models` in the template becomes exactly:
    ```yaml
    - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
    - {canonical_model: opus-4, backend: native, model: opus}
    - {canonical_model: kimi-k3, backend: nova, model: moonshotai.kimi-k3}
    - {canonical_model: gemini-4-neon, backend: google_coding, model: gemini-4-neon-high}
    ```
    `gpt-5.6-terra` and `sonnet-5` are removed from it; their seats stay in the roster as plain seats.
  - Example: remove the `gpt-5.6-terra` and `sonnet-5` rows from `strong_models`, keep both Gemini 4 Neon rows,
    add the `kimi-k3` row. The example has no `gpt-5.6-sol` or `opus` seat; add both seats and their rows so it
    matches the template.
  - Rewrite the comments in the template and example that describe `strong_models` as an allowlist only: a seat
    listed there serves complex / unknown tasks **and nothing else**.
  - Wiki: update the Complexity Routing section (strong models are exclusive; `standard_seat_unavailable`), the
    seat table, and the sentence naming `gpt-5.6-terra` or `sonnet-5` as the strong candidates.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_is_strong_seat_mcp_and_native` | M2 | exact `(backend, model)` match; native seat matches backend `native`; label and alias never match |
| `test_eligible_seats_standard_excludes_strong_seats` | M2 | replaces `test_eligible_seats_standard_returns_all_seats_unchanged`: strong seat dropped, order kept |
| `test_eligible_seats_standard_all_seats_without_strong_models` | M2 | empty `strong_models`: all seats returned (G5) |
| `test_eligible_seats_partition` | M2 | for any roster, standard and complex results are disjoint and together cover every seat |
| `test_eligible_seats_for_tier_plain_only` | M2 | `standard` and `cheap` hints return only plain seats; `complex` only strong seats |
| `test_plan_blocks_standard_when_only_strong_seats` | M3 | block code `standard_seat_unavailable`; a complex task in the same wave still plans |
| `test_plan_never_assigns_standard_to_strong_seat` | M3 | mixed roster: no standard task lands on a strong seat |
| `test_retry_labels_standard_excludes_strong_seats` | M3 | label set holds plain seats only; `None` when `strong_models` is empty |
| `test_run_attempt_refuses_standard_on_strong_seat` | M3 | `standard_seat_unavailable`, no sub-worktree created |
| `test_prepare_native_refuses_standard_on_strong_seat` | M3 | same refusal for a native strong seat |
| `test_roster_warnings_only_strong_seats` | M3 | advisory present; absent with one plain seat |
| `test_shipped_template_strong_plain_split` | M4 | template: strong labels are `{gpt-5.6-sol, opus, kimi-k3, agy}`; `sonnet`, `haiku`, `gpt-5.6-terra` are plain |

### Integration Tests

| Test | Description |
|---|---|
| `test_eligible_seats_agrees_with_dispatch_admission` (existing, extended) | planner eligibility and dispatch admission agree for a strong and a plain seat on all three classifications |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_models.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_routing.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_execution_pool_integration.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_pool.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_task_tier_end_to_end.py
- packages/ai-parrot/tests/mcp/test_toolkit_seed_install_metadata.py
- packages/ai-parrot/tests/tools/test_optimizations_core.py
markers: none

### Test Data / Fixtures

Reuse `_assessment(classification)` in `test_roster.py` (verified: `test_roster.py:131`).

---

## 5. Acceptance Criteria

- [ ] **AC1** — `eligible_seats` for `standard` returns no seat that `is_strong_seat` accepts, and keeps roster order.
- [ ] **AC2** — For `complex` and `unknown`, `eligible_seats` returns the same seats as before this change.
- [ ] **AC3** — With an empty `strong_models`, plan, retry set and warnings are the same as before this change.
- [ ] **AC4** — `eligible_seats_for_tier` returns only plain seats for the `standard` and `cheap` hints.
- [ ] **AC5** — `plan()` never assigns a `standard` task to a strong seat.
- [ ] **AC6** — With only strong seats available, a `standard` task yields a routing block with code
      `standard_seat_unavailable`, and a `complex` task in the same wave is still planned.
- [ ] **AC7** — A failed `standard` attempt is never retried on a strong seat.
- [ ] **AC8** — `_run_attempt` and `prepare_native` refuse a `standard` task on a strong seat with
      `standard_seat_unavailable` before allocating a worktree.
- [ ] **AC9** — `ExecutionPool` reports the "only strong seats" warning when it applies.
- [ ] **AC10** — The shipped template's strong seats are exactly `gpt-5.6-sol`, `opus`, `kimi-k3` and `agy`;
      `sonnet`, `haiku`, `gpt-5.6-terra`, `qwen` (`qwen.qwen3-coder-next`), `ergo`, `minimax`, `gemini` and
      `codex-spark` are plain. The example loads and carries the same split for the seats it has.
- [ ] **AC11** — `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` states that strong models are exclusive and
      its seat table matches the shipped template (`parrot sdd techwiki check`).
- [ ] **AC12** — The Validation Contract tests pass and `ruff check` is clean on the touched files. Existing
      tests that put a standard task on a strong seat are updated to the new rule, not deleted.
- [ ] **AC13** — No public symbol, file or dependency beyond §3 Interface Skeletons and §6 Edit Sites.

---

## 6. Codebase Contract

Paths below are relative to `packages/ai-parrot/src/parrot/flows/dev_loop/` unless they start with `packages/`,
`examples/` or `wiki/`.

### Verified Imports

```python
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat  # verified: sdd_coder/models.py:158, :336
from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, RosterProbe, available_seats, eligible_seats  # verified: sdd_coder/engine.py:135
from parrot.flows.dev_loop.sdd_coder.roster import ChunkAssigner, eligible_seats  # verified: sdd_coder/pool.py:28
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy, StrongModelIdentity  # verified: sdd_coder/complexity_models.py:103, :83
```

### Existing Class Signatures

```python
# sdd_coder/models.py
ERROR_CODES: frozenset[str]                       # line 51
class RosterSeat(BaseModel):                      # line 158
    label: str                                    # line 165
    kind: SeatKind = "mcp"                        # line 166
    backend: Optional[DevAgentBackend] = None     # line 167
    model: str = ""                               # line 168
class RosterConfig(BaseModel):                    # line 336
    complexity: ComplexityPolicy                  # line 344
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
class ExecutionPool:                              # line 91
    def _roster_warnings(self) -> List[str]       # line 299
```

`DevAgentBackend` (verified: `models/base.py:429`) already includes `nova`, `google_coding` and
`google_antigravity`.

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `is_strong_seat` | `eligible_seats` standard branch | call | `sdd_coder/roster.py:287` |
| `is_strong_seat` | `_run_attempt` / `prepare_native` admission | call | `sdd_coder/engine.py:3951`, `:2549` |
| `standard_seat_unavailable` | `ComplexityBlock.code` | closed set | `sdd_coder/complexity_models.py:335` |

### Does NOT Exist (Anti-Hallucination)

- ~~`is_strong_seat`~~, ~~`standard_seat_unavailable`~~ — added by this spec
  (`grep -rn "is_strong_seat\|standard_seat_unavailable" packages/` is empty at the base commit).
- ~~`RosterSeat.strong_only`~~, ~~`validate_strong_only_seats`~~ — first-draft names; do not add them.
- ~~`RosterSeat.cost` / `RosterSeat.price` / `RosterSeat.tier`~~ — seats carry no cost or tier data.
- ~~`ComplexityPolicy.strong_exclusive`~~ — no switch; the list is the rule.
- ~~`StrongModelIdentity.seat_label`~~ — identities match on `(backend, model)` only.

### Edit Sites (Blueprint Anchors)

Verified against: `b5240c0848`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `ERROR_CODES: frozenset[str] = frozenset(` | `models.py:51` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py` | MODIFY | `        "complex_model_unavailable",` (inside `COMPLEXITY_ERROR_CODES`) | `complexity_models.py:302` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `    if assessment.classification == "standard":` | `roster.py:287` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | MODIFY | `        return sorted(seats, key=_is_strong)` | `roster.py:324` | 1 |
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

- Match seats to the policy on `(backend, model)` only, `backend = "native"` for `kind == "native"`.
- Raise `CoderFailure(code, message, task_id=...)` for admission refusals, as the neighbouring
  `complex_model_unavailable` branches do.
- Keep the `eligible_seats` docstring's statement that planner eligibility and dispatch admission must stay in
  step, and extend it to the `standard` rule.
- The existing inline `strong_keys` checks in `engine.py` (lines 3952 and 4115) stay as they are; only the new
  standard-task checks call `is_strong_seat`.

### Known Risks / Gotchas

- **This changes behaviour for every roster with a non-empty `strong_models`.** Strong seats stop serving
  standard tasks as soon as this ships. An operator whose roster lists most seats as strong is left with few
  plain seats; the new warning and `standard_seat_unavailable` make that visible. Release notes must say so.
- **Existing tests assume the old rule.** `test_eligible_seats_standard_returns_all_seats_unchanged`
  (`test_roster.py:157`) asserts the opposite and is replaced. Engine, pool and task-tier tests that plan a
  standard task on a strong seat need their rosters adjusted; they are in the Validation Contract so the task
  that changes the rule sees them fail.
- **Measured impact (2026-12-08, `origin/dev` at `912fe75478` with the rule applied).** Of the sdd_coder tests
  in the Validation Contract, three fail because of the rule: `test_roster.py::test_eligible_seats_standard_returns_all_seats_unchanged`
  and two `test_engine_dispatch.py::TestComplexityDispatchAdmission` tests that plan a standard task on an
  all-strong roster. `test_engine_plan_merge.py::test_engine_merge_forwards_execution_id_after_forget_task_state`
  already fails on `origin/dev` without this change, so that file is left out of the Validation Contract.
- **`None` versus a set in `_eligible_retry_labels`.** `None` means unrestricted. Return a set for standard
  tasks only when `strong_models` is non-empty (AC3).
- **Complex capacity after the split.** With `gpt-5.6-terra` and `sonnet` plain, complex tasks in the shipped
  template run on `gpt-5.6-sol`, `kimi-k3`, `agy` and native `opus`. Three of them are MCP seats, so the retry
  ladder (which skips native seats) keeps at least two candidates, as
  `test_shipped_template_has_two_retry_capable_strong_seats` requires.
- **Fallback models.** `available_seats` substitutes a smoke-test `fallback_model` before planning. A strong
  seat running on its fallback no longer matches `strong_models`, so it becomes a plain seat for that execution.
  None of the strong seats in the shipped template declares a fallback.
- **`standard_seat_unavailable` must be added to both closed sets** (`ERROR_CODES` and `COMPLEXITY_ERROR_CODES`);
  `ComplexityBlock` rejects a code missing from the second.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:dfb4aa0462e2ae2bb0ccf8277aaacca4ef148ea3fbd070df33166f73c5b4b020 evaluation_digest=sha256:b5b071c2f4f582cc551bfc2b2e107edaf0b3c12f9da95eb8c7232ee81af45e2f rules_version=1 status=pass -->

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
  "evaluation_digest": "sha256:b5b071c2f4f582cc551bfc2b2e107edaf0b3c12f9da95eb8c7232ee81af45e2f",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:dfb4aa0462e2ae2bb0ccf8277aaacca4ef148ea3fbd070df33166f73c5b4b020",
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

- [x] Per-seat `strong_only` flag, or every `strong_models` entry exclusive? — *Resolved by the owner,
      2026-12-08*: every model under `strong_models` is strong-only; no flag.
- [x] Which seats are strong? — *Resolved by the owner, 2026-12-08*: `gemini-4-neon-high`, `opus`, `gpt-5.6-sol`
      (and `kimi-k3`) are strong; `sonnet`, `haiku` and `gpt-5.6-terra` are plain.
- [x] Is `gpt-5.6-luna` a strong model? — *Resolved by the owner, 2026-12-08*: no. It is a normal
      (non-thinking) model and never belongs in `strong_models`. The shipped template has no `gpt-5.6-luna`
      seat and this spec adds none.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document — the spec was written from a direct request)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: strong models are exclusive,
    `standard_seat_unavailable`, refreshed seat table and strong-candidate list.
- **API modules**:
  - `parrot.flows.dev_loop.sdd_coder.roster`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**: M3 → M1 (uses the new code) and M2 (calls `is_strong_seat`, relies on the
  `eligible_seats` rule); M4 → M2 (its template test partitions seats through `eligible_seats`). M1 and M2 have
  no edge between them; M3 and M4 have no edge between them.
- **Shared files**: `tests/flows/dev_loop/sdd_coder/test_roster.py` is changed by M2 and M4 — serialize those two
  tasks.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none. FEAT-964 is already merged to `dev`.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Jesus Lara | Initial draft (per-seat `strong_only` flag) |
| 0.2 | 2026-12-08 | Jesus Lara | Simplified: every `strong_models` entry is exclusive; owner's strong / plain split |
| 0.3 | 2026-12-08 | Jesus Lara | `gpt-5.6-luna` resolved as a plain model |
| 0.4 | 2026-12-08 | Jesus Lara | Validation Contract aligned with the task set; measured test impact recorded |
