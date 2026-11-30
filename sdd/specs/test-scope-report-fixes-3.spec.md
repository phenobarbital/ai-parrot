---
type: feature
base_branch: dev
feature_id: FEAT-914
projects: [ai-parrot]
tags: [dev-loop, test-scope, test-report, ledger-fix]
discovered_from: issue:dee91130fa06
docs:
  policy: none
  pages: []
  api_modules: []
---

# Feature Specification: zero-test gate in the closeout test report

**Feature ID**: FEAT-914
**Date**: 2026-11-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch

---

## 1. Motivation & Business Requirements

### Problem Statement

Ledger `issue:dee91130fa06` (minor feature_gap, from FEAT-633 rev 0.5 C21) lists four deferred v1.1 items for a real
foreign-repository validation phase. The owner chose on 2026-11-30 to ship only one of them now, the zero-test gate
in `report.py`. The other three (layout-aware selection, a provisioned worktree venv, the baseline PYTHONPATH) are
re-filed as `issue:22669b4a0eaf` and still need a brainstorm.

Verified for this spec on 2026-11-30 against `origin/dev` `5ee7f1962c`:

- `render_markdown` (`test_scope/report.py:514`) builds the gate from `gate_results`: the final-HEAD re-run's suites
  when a re-run record exists, otherwise every per-task suite (`report.py:581-583`). The branches cover a stale
  re-run, a failed non-pytest runner, unclassified failures, and new or unknown reds (`report.py:585-592`). Every
  other case renders `Gate: ✅ no new reds` (`report.py:593-594`).
- That `else` also catches evidence that ran no test at all:
  - no suite recorded (nothing selected, a feature with no tasks, or a foreign repository whose layout the selector
    does not understand). `_baseline_counts(())` returns `(0, 0, 0)` (`report.py:502-511`);
  - suites that collected zero tests. `select_tests._is_collection_noop` maps pytest exit 5 to `0`
    (`select_tests.py:144-170`, applied at `:610-615`), so such a suite is recorded as `status="ok"`, `tests=0`.
- The shipped `/sdd-done`, sdd-worker, qa-runner and sdd-autopilot prose works around this ("report '⚠️ not run —
  no tests selected', never ✅ — even when `test_report render` prints its ✅ gate line"). The report itself still
  claims green.
- Cached targets are different. `green_cache` "may only ever skip work it can prove unchanged"
  (`green_cache.py:1-4`), and the report already prints their count (`report.py:579-580`). A gate whose evidence is
  only cached-green targets is proven green.

### Goals
- `render_markdown` prints `Gate: ⚠️ not run — no tests selected` when the gate's evidence collected zero tests and
  holds zero cached-green targets, and no earlier gate branch fired.
- Every other gate outcome is unchanged, including cached-only evidence (✅) and the precedence of the stale,
  non-pytest, unclassified and new-red branches.

### Non-Goals (explicitly out of scope)
- Layout-aware selection (`impact.py`, `mirror.py`, `select.py`), the baseline PYTHONPATH (`baseline.py:140-180`) and a
  provisioned worktree venv: `issue:22669b4a0eaf`.
- The workaround sentence in the shipped twins (`sdd-done`, sdd-worker, qa-runner, sdd-autopilot under
  `packages/ai-parrot/src/parrot/sdd/_assets/` and the repo copies). It stays correct as defensive wording, and
  editing it means touching six twins plus the asset manifest.
- A final-HEAD re-run that selects nothing writes no `_rerun` record, so the gate falls back to the per-task records.
  That fallback is unchanged.
- Counting all-skipped suites as "not run": the gate checks collected tests (`SuiteResult.tests`), as the shipped
  prose does ("0 collected").
- `parrot/sdd/scripts/test_report.py` and `_no_data_markdown` (no gate line) are unchanged.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:da7a4a58335117ec1b0ee575e7aeadf6cc99a9fc6ad89409cbf87f91e192924d evaluation_digest=sha256:1f08025a084b7ffdb45228b10cf8c36ee72a9f3f6c9314b842119e138d21854b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One private helper and one new gate branch in `test_scope/report.py`:

1. `_ran_nothing(results, cached) -> bool` returns `True` when `cached` is empty and
   `sum(result.tests for result in results) == 0`.
2. In `render_markdown`, next to `gate_results`, the gate's cached targets are `rerun.cached` when a re-run record
   exists, otherwise every per-task record's `cached` targets. This mirrors how `gate_results` is chosen.
3. A new branch sits after the new-red branch and before the `else`:
   `elif _ran_nothing(gate_results, gate_cached): rows.append("Gate: ⚠️ not run — no tests selected")`.
   Every earlier branch needs a failure or a stale re-run, so those keep precedence.

### Component Diagram
```
records / rerun ──→ gate_results ──→ _baseline_counts ──→ stale? non-pytest? unclassified? new red?
                └─→ gate_cached ──┐                                                    │ no
                                  └──────────→ _ran_nothing ──→ ⚠️ not run — no tests selected
                                                       │ no
                                                       └──→ ✅ no new reds
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `report.render_markdown` | modifies | new gate branch (`report.py:584-594`) |
| `report.SuiteResult.tests`, `TaskTestRecord.cached` | uses, unchanged | gate evidence |
| `parrot/sdd/scripts/test_report.py` | unchanged caller | prints whatever `render_markdown` returns |

### Data Models
None.

### New Public Interfaces
None (`_ran_nothing` is module-private).

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: zero-test gate | yes | helper signature, branch order and gate text fixed in §2 | — |

### Module 1: zero-test gate
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` and its tests
  `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py`
- **Responsibility**: never render a green gate for evidence that ran no test.
- **Depends on**: nothing new (`collections.abc.Collection` from the stdlib).
- **Interface Skeleton** *(signatures + docstrings only)*:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py  (modifies report.py:15, :514, :584-594)
  def _ran_nothing(results: Sequence[SuiteResult], cached: Collection[str]) -> bool:
      """Return whether gate evidence collected no test and proved no target green from the cache."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_gate_without_evidence_is_not_run` | M1 | `render_markdown({}, [], rerun=None)` prints `Gate: ⚠️ not run — no tests selected`, also with `rerun_skip_reason="no tasks"` |
| `test_gate_zero_collected_suites_are_not_run` | M1 | a per-task suite with `tests=0`, `status="ok"` prints the not-run gate |
| `test_gate_fresh_rerun_with_zero_tests_is_not_run` | M1 | a fresh re-run with a zero-test ok suite prints the not-run gate, even when per-task records ran tests |
| `test_gate_cached_only_evidence_stays_green` | M1 | a record with no suites and cached targets prints `Gate: ✅ no new reds` |
| `test_gate_stale_rerun_outranks_not_run` | M1 | a stale re-run with zero tests still prints `Gate: ⚠️ final HEAD re-run is stale` |
| existing `test_report.py` tests | M1 | unchanged, still pass |

### Integration Tests
| Test | Description |
|---|---|
| — | `render_markdown` is a pure function; the unit tests cover it |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py
markers: none

### Test Data / Fixtures

The existing helpers `_result(suite="core", **changes)` (`test_report.py:26`) and
`_record(task_id, result, head="final", cached=())` (`test_report.py:304`). A record with no suites is built
directly with `report.TaskTestRecord(..., suites=(), cached=(...))`.

---

## 5. Acceptance Criteria

- [ ] `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py` passes from the worktree with
      `PYTHONPATH=packages/ai-parrot/src`.
- [ ] Evidence with zero collected tests and zero cached targets renders `Gate: ⚠️ not run — no tests selected`,
      never `Gate: ✅ no new reds`.
- [ ] Cached-only evidence still renders `Gate: ✅ no new reds`. Stale, non-pytest, unclassified and new-red gates are
      unchanged.
- [ ] No change outside `report.py` and `test_report.py`.
- [ ] `ruff check` and `black --check` (line length 120) pass on both changed files.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop.test_scope import report  # verified: test_report.py:11
from collections.abc import Sequence  # verified: report.py:15 (this feature adds Collection)
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py
@dataclass(frozen=True)
class SuiteResult:  # line 36
    suite: str
    tests: int
    passed: int
    failed: int
    errors: int
    skipped: int
    duration_s: float
    exit_code: int
    argv: tuple[str, ...]
    status: str
    nodes: tuple[tuple[str, str], ...] = ()
    unmapped: int = 0
    baseline: tuple[tuple[str, str], ...] = ()

@dataclass(frozen=True)
class TaskTestRecord:  # line 56
    feature_id: str
    task_id: str
    head_sha: str
    base_ref: str
    tier: str
    source: str
    recorded_at: str
    attempts: int
    suites: tuple[SuiteResult, ...]
    notes: tuple[str, ...] = field(default_factory=tuple)
    cached: tuple[str, ...] = field(default_factory=tuple)

def _baseline_counts(results: Sequence[SuiteResult]) -> tuple[int | None, int | None, int | None]:  # line 502
def render_markdown(
    records: dict[str, TaskTestRecord],
    task_ids: list[str],
    *,
    final_head: str,
    rerun: TaskTestRecord | None,
    rerun_skip_reason: str | None,
    notes: tuple[str, ...] = (),
) -> str:  # line 514

# packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py
def _result(suite="core", **changes): ...  # line 26 — defaults tests=4, passed=4, status="ok"
def _record(task_id: str, result, head="final", cached=()): ...  # line 304
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_ran_nothing` | `render_markdown` gate | new `elif` before the `✅` `else` | `report.py:591-594` |

### Does NOT Exist (Anti-Hallucination)
- ~~a `no_tests` value in `report.STATUSES`~~ — `STATUSES` (`report.py:33`) has `ok`, `failed`, `timed_out`,
  `no_junit`, `report_parse_error`, `selection_error`. The `no_tests` status belongs to `RunReport`
  (`runners/pytest.py:98`), not to the recorded `SuiteResult` this gate reads.
- ~~`Collection` imported in `report.py`~~ — added by this feature.
- ~~a gate line in `test_report._no_data_markdown`~~ — it renders none, and it stays unchanged.

### Edit Sites (Blueprint Anchors)
Verified against: `5ee7f1962c`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `from collections.abc import Sequence` | `report.py:15` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `def render_markdown(` | `report.py:514` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `    gate_new_red, _, gate_unknown = _baseline_counts(gate_results)` | `report.py:584` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `        rows.append("Gate: ✅ no new reds")` | `report.py:594` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py` | MODIFY | `def test_render_cached_count_is_a_union_across_tasks():` | `test_report.py:508` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- `report.py` is stdlib-only, like the rest of the kernel. Keep the helper pure, with a Google-style docstring.
- `black` line length 120; strict type hints.

### Known Risks / Gotchas
- In a worktree the shared venv imports the main checkout: run pytest with `PYTHONPATH=packages/ai-parrot/src`.
- The gate text must be exactly `Gate: ⚠️ not run — no tests selected` (U+26A0 U+FE0F, em dash). It matches the
  wording the shipped prose already uses.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:da7a4a58335117ec1b0ee575e7aeadf6cc99a9fc6ad89409cbf87f91e192924d evaluation_digest=sha256:1f08025a084b7ffdb45228b10cf8c36ee72a9f3f6c9314b842119e138d21854b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/15285859-cbaf-4167-9316-ae609ba06883/scratchpad/dev-clone/sdd/specs/test-scope-report-fixes-3.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: ledger-fix, test-report, test-scope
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
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "ledger-fix",
      "test-report",
      "test-scope"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/15285859-cbaf-4167-9316-ae609ba06883/scratchpad/dev-clone/sdd/specs/test-scope-report-fixes-3.spec.md"
    }
  ],
  "evaluation_digest": "sha256:1f08025a084b7ffdb45228b10cf8c36ee72a9f3f6c9314b842119e138d21854b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:da7a4a58335117ec1b0ee575e7aeadf6cc99a9fc6ad89409cbf87f91e192924d",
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
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Which part of `issue:dee91130fa06` ships now? — *Resolved (Jesus Lara, 2026-11-30, /sdd-fix)*: only the
  zero-test gate. Layout-aware selection, the venv and the baseline PYTHONPATH move to `issue:22669b4a0eaf`.
- [x] Q2. Does cached-only evidence count as "not run"? — *Resolved (/sdd-fix research)*: no. The green cache only
  skips targets it can prove unchanged since green, and the report already prints their count.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored by /sdd-fix from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none` — internal report-rendering fix, no wiki page documents the gate lines.
- **Pages**: none.
- **API modules**: none.

---

## Worktree Strategy

One feature worktree `feat-FEAT-914-test-scope-report-fixes-3` off `origin/dev`, one task, two files.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-11-30 | Jesus Lara | Created by /sdd-fix from `issue:dee91130fa06` (fixgroup:96859e916d5d); deferred parts re-filed as `issue:22669b4a0eaf` |
