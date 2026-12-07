# TASK-5772: Render "not run" instead of a green gate when the evidence ran no test

**Feature**: FEAT-914 — zero-test gate in the closeout test report
**Spec**: `sdd/specs/test-scope-report-fixes-3.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:dee91130fa06`

---

## Context

`report.render_markdown` ends its gate chain with `else: rows.append("Gate: ✅ no new reds")` (`report.py:593-594`).
Evidence that ran no test also reaches that `else`: no suite recorded at all, or suites that collected zero tests
(pytest exit 5 is recorded as `status="ok"`, `tests=0`). The closeout report then claims green for a run that
validated nothing. Foreign repositories hit this, since the selector selects nothing outside `packages/*/src` and
`tests/`. Cached-green targets are proven unchanged since green, so cached-only evidence stays ✅ (spec §1, Q2).

---

## Scope

- Add `Collection` to the `collections.abc` import in `report.py`.
- Add the module-private helper `_ran_nothing(results, cached) -> bool` right before `render_markdown`.
- In `render_markdown`, compute `gate_cached` next to `gate_results`: `rerun.cached` when `rerun` is not `None`,
  otherwise every per-task record's `cached` targets. Insert
  `elif _ran_nothing(gate_results, gate_cached): rows.append("Gate: ⚠️ not run — no tests selected")` between the
  new-red branch and the `✅` `else`.
- Add the five unit tests of spec §4 to `test_report.py`.

**NOT in scope**: `impact.py`, `mirror.py`, `select.py`, `baseline.py` (`issue:22669b4a0eaf`); the shipped twins'
workaround prose; `parrot/sdd/scripts/test_report.py`; any other gate branch or table cell.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` | MODIFY | `_ran_nothing` helper + not-run gate branch |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py` | MODIFY | five gate tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from collections.abc import Sequence  # verified: report.py:15 — becomes `Collection, Sequence`
from parrot.flows.dev_loop.test_scope import report  # verified: test_report.py:11
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py
class SuiteResult:  # line 36 — frozen dataclass; fields suite, tests, passed, failed, errors, skipped,
    #   duration_s, exit_code, argv, status, nodes=(), unmapped=0, baseline=()
class TaskTestRecord:  # line 56 — frozen dataclass; fields feature_id, task_id, head_sha, base_ref, tier,
    #   source, recorded_at, attempts, suites, notes=(), cached=()
def _baseline_counts(results: Sequence[SuiteResult]) -> tuple[int | None, int | None, int | None]:  # line 502
def render_markdown(records, task_ids, *, final_head, rerun, rerun_skip_reason, notes=()) -> str:  # line 514
    # :581-583 gate_results = (rerun.suites if rerun is not None else tuple(...per-task suites...))
    # :584     gate_new_red, _, gate_unknown = _baseline_counts(gate_results)
    # :585-592 stale / non-pytest / unclassified / new-red branches
    # :593-594 else: rows.append("Gate: ✅ no new reds")

# packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py
def _result(suite="core", **changes): ...  # line 26 — defaults tests=4, passed=4, status="ok", exit_code=0
def _record(task_id: str, result, head="final", cached=()): ...  # line 304 — one-suite TaskTestRecord
def test_render_cached_count_is_a_union_across_tasks(): ...  # line 508 — last test in the file
```

### Does NOT Exist
- ~~`Collection` imported in `report.py`~~ — added by this task.
- ~~a `no_tests` value in `report.STATUSES`~~ — `RunReport` has it (`runners/pytest.py:98`); recorded
  `SuiteResult`s use `ok` for an exit-5 no-op.
- ~~a gate line in `test_report._no_data_markdown`~~ — none; unchanged.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#render_markdown"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The gate text is exactly `Gate: ⚠️ not run — no tests selected` (U+26A0 U+FE0F, em dash U+2014).
- The new branch comes after every failure / stale branch: those keep precedence.
- `report.py` stays stdlib-only; Google-style docstring on the helper; `black` line length 120.

---

## Implementation Blueprint

### `report.py` (MODIFY)
```python
from collections.abc import Collection, Sequence  # line 15


def _ran_nothing(results: Sequence[SuiteResult], cached: Collection[str]) -> bool:
    """Return whether gate evidence collected no test and proved no target green from the cache.

    Args:
        results: The suites the gate reads (final-HEAD re-run, else every per-task suite).
        cached: The targets the green cache skipped for that same evidence.

    Returns:
        True when nothing was cached and the suites collected zero tests in total, so the gate
        must not read as green (issue:dee91130fa06).
    """
    return not cached and sum(result.tests for result in results) == 0


# inside render_markdown, after gate_results:
    gate_new_red, _, gate_unknown = _baseline_counts(gate_results)
    gate_cached = (
        rerun.cached if rerun is not None else tuple(target for record in records.values() for target in record.cached)
    )
    ...
    elif gate_new_red or gate_unknown:
        rows.append(f"Gate: ❌ {gate_new_red} new red, {gate_unknown} unknown")
    elif _ran_nothing(gate_results, gate_cached):
        rows.append("Gate: ⚠️ not run — no tests selected")
    else:
        rows.append("Gate: ✅ no new reds")
```

### `test_report.py` (MODIFY — append after the last test)
```python
NOT_RUN = "Gate: ⚠️ not run — no tests selected"

def test_gate_without_evidence_is_not_run(): ...            # {} records, rerun=None, with and without "no tasks"
def test_gate_zero_collected_suites_are_not_run(): ...      # _record("TASK-1", _result(tests=0, passed=0))
def test_gate_fresh_rerun_with_zero_tests_is_not_run(): ... # per-task _result() + fresh rerun _result(tests=0, passed=0)
def test_gate_cached_only_evidence_stays_green(): ...       # report.TaskTestRecord(..., suites=(), cached=("tests/test_one.py",))
def test_gate_stale_rerun_outranks_not_run(): ...           # rerun with tests=0 and head="old"
# each asserts the exact gate line, and that "Gate: ✅" is absent where the gate is not green
```

---

## Acceptance Criteria

- [ ] `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py` passes from the worktree with
      `PYTHONPATH=packages/ai-parrot/src`.
- [ ] The five new tests fail against the unmodified `report.py`.
- [ ] No change outside the two listed files.
- [ ] `ruff check` and `black --check` pass on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py -q`

---

## Test Specification

See spec §4 Unit Tests.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`.
2. **Verify the Codebase Contract** before writing code.
3. **Update the per-spec index** → `"in-progress"` with `started_at`.
4. **Implement** following the scope, the codebase contract, and the notes above.
5. **Verify** all acceptance criteria are met.
6. **Close** with `scripts/sdd/close_task.sh` (from a worktree), fill in the Completion Note.

---

## Completion Note

**Completed**: 2026-11-30 by claude-code:sdd-fix (`agent:sdd-fix:0ea8ef5e`) · code commit `6931f25bb2`
**Resolves**: `issue:dee91130fa06` (its zero-test gate part, by owner decision; the rest is `issue:22669b4a0eaf`)

- `report.py`: `Collection` import, `_ran_nothing(results, cached)` before `render_markdown`, `gate_cached` next to
  `gate_results`, and the `Gate: ⚠️ not run — no tests selected` branch between the new-red branch and the ✅ `else`,
  exactly as in the blueprint.
- `test_report.py`: the five tests of spec §4, appended after the last test.
- Validation: `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_report.py -q`
  → 54 passed. `ruff check` clean; `black --check -l 120` unchanged.
- Against the unmodified `report.py` (test copy run from the scratchpad, importing the main checkout on `dev`), the
  three not-run tests fail. `test_gate_cached_only_evidence_stays_green` and `test_gate_stale_rerun_outranks_not_run`
  pass there too: they guard behaviour this task keeps, so the acceptance line "the five new tests fail against the
  unmodified `report.py`" was over-stated. The behaviour change is covered by the three failing ones.
- Neighbouring suites driving `render_markdown`/`test_report` (`tests/sdd_scripts/test_test_report.py`,
  `test_test_command_fallback.py`, `test_done_optimization_contract.py`, `test_wheel_only_foreign_repo.py`): 51 passed,
  2 failed. Both failures are pre-existing and unrelated (`test_wheel_only_foreign_repo.py:703`: documented
  `parrot sdd experts consult/promote/triage` are not in `parrot.sdd.cli.VERBS`). Filed as `issue:1cd256d1b85c`.
