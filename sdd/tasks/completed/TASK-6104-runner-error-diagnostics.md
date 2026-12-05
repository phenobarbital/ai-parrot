# TASK-6104: Keep the runner's output for a failure without a failing test, and say "runner error" in the verdict

**Feature**: FEAT-974 — sdd-coder engine fixes 6 (cancelled attempts are recorded; a runner error is not a silent test failure)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-6.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:df61dfc19c1e`

---

## Context

Spec §1 Problem B and §2 Module 2. A pytest run that exits non-zero with no failing node (exit 1 with 19 passed;
exit 3 with no report) is a fail-closed red verdict with `failures=()` and no note. `PytestAdapter.parse_report`
drops stdout and stderr, so nothing explains the failure. Ledger issue `issue:df61dfc19c1e` (minor). TASK-6105 makes
the engine's diagnostics use these notes and runner summaries.

---

## Scope

- Add `diagnostic: str = ""` as the LAST field of `RunReport` (`test_scope/datatypes.py`).
- Add `runner_output_excerpt(stdout, stderr)` and its two constants to `test_scope/runners/pytest.py`. In
  `PytestAdapter.parse_report`, fill `diagnostic` for a non-timed-out, non-`no_tests` run with `exit_code != 0` and
  no `failed`/`error` node.
- In `build_verdict` (`test_scope/verdict.py`), add exactly one runner-error note per report whose unclassified
  failure comes from the exit-code / status checks, when the report records no failing test at all: no failed node,
  `failed + errors == 0`, `unmapped == 0`. Status, failures and existing notes are unchanged.
- Add the tests of spec §4 for Module 2.

**NOT in scope**:
- Other runner adapters (vitest, cargo, techwiki, parrot_e2e).
- `select_tests.py` and its `--run` path; `parse_junit_report`; `RunnerSummary` / `verdict_to_json` (the diagnostic
  reaches seats only through the note).
- Verdict status precedence.
- `engine.py` (TASK-6103, TASK-6105).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py` | MODIFY | `RunReport.diagnostic` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py` | MODIFY | `runner_output_excerpt`, constants, fill `diagnostic` |
| `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` | MODIFY | runner-error note |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_pytest.py` | MODIFY | four adapter tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py` | MODIFY | three verdict tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `d7770aaab5`.

### Verified Imports
```python
from .base import EXCERPT_MAX_LINES  # add to runners/pytest.py; EXCERPT_MAX_LINES: int = 30 at runners/base.py:13
                                     # (techwiki.py:11 imports it the same way)
from dataclasses import replace      # runners/pytest.py:6 (already imported)
from ..report import parse_junit_report  # runners/pytest.py:13
# tests
from parrot.flows.dev_loop.test_scope.datatypes import BaselineVerdict, RunReport  # test_verdict.py:5
from parrot.flows.dev_loop.test_scope.verdict import build_verdict, excerpt_of, render_for_prompt, verdict_from_json, verdict_to_json  # test_verdict.py:6-12
from parrot.flows.dev_loop.test_scope.runners.pytest import ADAPTER  # test_runner_pytest.py:12
```

### Existing Signatures to Use
```python
# test_scope/datatypes.py
@dataclass(frozen=True)
class RunReport:  # :152 — runner, suite, tests, passed, failed, errors, skipped, duration_s, exit_code, status,
                  #   nodes=(), failure_text={}, unmapped=0, unmapped_outside_rootdir=0 (:170, last field today)
# test_scope/runners/pytest.py
PYTEST_NO_TESTS_EXIT: int = 5  # :16
class PytestAdapter:
    def parse_report(self, *, report_path: Path | None, exit_code: int, stdout: str, stderr: str, duration_s: float,
                     timed_out: bool, suite: str) -> RunReport  # :68
    #   report_path None -> RunReport(self.kind, suite, 0, 0, 0, 0, 0, duration_s, exit_code, "timed_out"|"no_report")  :86-88
    #   else parse_junit_report(...)  :90-97
    #   if not timed_out and exit_code == PYTEST_NO_TESTS_EXIT and report.tests == 0: return replace(report, status="no_tests")  :98-99
    #   return report  :100
ADAPTER = PytestAdapter()  # end of module
# test_scope/verdict.py
def excerpt_of(text: str, *, max_lines: int = EXCERPT_MAX_LINES) -> str  # :13 (last N lines)
def _unmapped_note(report: RunReport) -> str  # :30
def build_verdict(*, tier, reports, baseline=(), cached=(), notes=(), evidence=()) -> ValidationVerdict  # :51
#   per report: failed_nodes = [(nodeid, status) for nodeid, status in report.nodes if status in {"failed", "error"}]  :96
#   reported_failures = report.failed + report.errors  :114
#   if report.unmapped or reported_failures > len(failed_nodes): has_unclassified_failure = True  :115-116
#   if report.unmapped: verdict_notes.append(_unmapped_note(report))  :117-118
#   if report.status in {"unavailable", "no_report"} and report.exit_code != 0: has_unclassified_failure = True  :119-120
#   if report.status == "failed" and not failed_nodes: has_unclassified_failure = True  :121-122
#   if report.exit_code != 0 and not failed_nodes and report.status != "timed_out": has_unclassified_failure = True  :123-124
```

### Does NOT Exist
- `RunReport.diagnostic`, `runner_output_excerpt`, `RUNNER_OUTPUT_MAX_CHARS`, `RUNNER_OUTPUT_STDOUT_LINES`.
- No runner-error note in `build_verdict`, and no `_runner_error_note` helper.
- `RunnerSummary` has no diagnostic/output field, and this task adds none.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_pytest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py#RunReport",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py#PytestAdapter.parse_report",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py#build_verdict"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `test_scope` is stdlib only (module docstrings say so). Add no third-party import.
- `RunReport` is constructed positionally in many places, so `diagnostic` MUST be the last field and defaulted.
- A run with a failing node keeps `diagnostic == ""`, because its failure text already explains it.
- The runner-error note must not appear when any test actually failed. That covers a failed node, a junit
  failure/error count above 0, or an unmapped testcase, which keeps the existing `_unmapped_note`. The note may only
  say "not a test failure" when nothing failed.
- Existing exact-notes assertions must still hold: `test_verdict.py:77`, `:116`, `:143`, `:155`. Those reports either
  have failing nodes or exit 0.

---

## Implementation Blueprint

### Steps (in order)
1. Add the field to `RunReport`, because the adapter and the verdict both need it.
2. Add the constants and `runner_output_excerpt` to `runners/pytest.py`, then fill `diagnostic` in `parse_report`.
3. Rework the three unclassified checks in `build_verdict` so they compute one `runner_error` flag per report and add
   one note. Folding them into one flag guarantees one note even when several checks fire for the same report.
4. Add the tests, then run the Validation Commands and `ruff check` on the changed files.

### `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    unmapped_outside_rootdir: int = 0' datatypes.py)
# AFTER — insert below `    unmapped_outside_rootdir: int = 0` (verified: datatypes.py:170)
    # Bounded runner output kept when the run failed without a failing node (issue:df61dfc19c1e).
    diagnostic: str = ""
```
**Why**: it is the last field, so positional constructions are unaffected.

### `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/runners/pytest.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'PYTEST_NO_TESTS_EXIT: int = 5' runners/pytest.py)
# AFTER — insert below `PYTEST_NO_TESTS_EXIT: int = 5` (verified: runners/pytest.py:16); also add
#         `from .base import EXCERPT_MAX_LINES` after `from ..report import parse_junit_report` (:13)
# Bounds of the runner output kept on a report that failed without a failing node (issue:df61dfc19c1e).
RUNNER_OUTPUT_MAX_CHARS: int = 4000
RUNNER_OUTPUT_STDOUT_LINES: int = 5


def runner_output_excerpt(stdout: str, stderr: str) -> str:
    """Return a bounded excerpt of a runner's output: the stderr tail, then the stdout tail.

    pytest prints ``INTERNALERROR>`` traces and its final summary line on stdout, and plugin or interpreter errors
    on stderr, so both are kept. Empty streams are skipped.

    Args:
        stdout: The runner's standard output.
        stderr: The runner's standard error.

    Returns:
        At most ``EXCERPT_MAX_LINES`` stderr lines plus ``RUNNER_OUTPUT_STDOUT_LINES`` stdout lines, capped at
        ``RUNNER_OUTPUT_MAX_CHARS`` characters; ``""`` when both streams are empty.
    """
    # FILL IN: last EXCERPT_MAX_LINES lines of stderr.rstrip(), then last RUNNER_OUTPUT_STDOUT_LINES lines of
    #          stdout.rstrip(), joined with "\n", skipping empty parts; keep the LAST RUNNER_OUTPUT_MAX_CHARS
    #          characters when longer — bounded by test_runner_output_excerpt_is_bounded

# occurrences: 1 (verified: grep -cF '        if not timed_out and exit_code == PYTEST_NO_TESTS_EXIT and report.tests == 0:' runners/pytest.py)
# REPLACE the tail of parse_report (verified: runners/pytest.py:98-100):
        if not timed_out and exit_code == PYTEST_NO_TESTS_EXIT and report.tests == 0:
            return replace(report, status="no_tests")
        if not timed_out and exit_code != 0 and not any(status in {"failed", "error"} for _node, status in report.nodes):
            # issue:df61dfc19c1e: a red exit with nothing failing is a runner problem; keep what it printed.
            return replace(report, diagnostic=runner_output_excerpt(stdout, stderr))
        return report
```
**Why**: also extend the `parse_report` docstring with one sentence about `diagnostic`. The `no_tests` return stays
first, so an exit-5 report never carries a diagnostic.

### `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -cF on the three lines below, verdict.py:119, :121, :123)
# REPLACE verdict.py:119-124:
#        if report.status in {"unavailable", "no_report"} and report.exit_code != 0:
#            has_unclassified_failure = True
#        if report.status == "failed" and not failed_nodes:
#            has_unclassified_failure = True
#        if report.exit_code != 0 and not failed_nodes and report.status != "timed_out":
#            has_unclassified_failure = True
        runner_failed = (
            (report.status in {"unavailable", "no_report"} and report.exit_code != 0)
            or (report.status == "failed" and not failed_nodes)
            or (report.exit_code != 0 and not failed_nodes and report.status != "timed_out")
        )
        if runner_failed:
            has_unclassified_failure = True
            if not failed_nodes and not reported_failures and not report.unmapped:
                verdict_notes.append(_runner_error_note(report))

# New helper — insert above `def build_verdict(` (verified: verdict.py:51), after _unmapped_note:
def _runner_error_note(report: RunReport) -> str:
    """Explain a red report in which no test failed: the runner itself failed (issue:df61dfc19c1e).

    Args:
        report: A report that exited non-zero (or wrote no report) without any failing test.

    Returns:
        The verdict note, with the runner's output excerpt when the adapter kept one.
    """
    note = (
        f"{report.suite}: runner error, not a test failure -- {report.runner} exited {report.exit_code} "
        f"(status {report.status}) with {report.passed} passed and no failing test"
    )
    # FILL IN: when report.diagnostic is non-empty, append "; output:\n" + report.diagnostic — bounded by spec §2 M2
    return note
```
**Why**: `has_unclassified_failure` is set exactly as before (the three checks are OR-ed), so verdict status does not
change. `reported_failures` is the variable already computed at :114.

### Tests (MODIFY, append at end of each file)
```python
# test_runner_pytest.py — reuse the inline junit-writing style of test_exit_five_with_executed_tests_keeps_failed (:113)
def test_parse_report_exit_1_without_failures_keeps_runner_output(tmp_path: Path) -> None:
    """issue:df61dfc19c1e: exit 1 with every test passing keeps the runner's stderr."""
    # FILL IN: junit with 19 passing testcases (generate the <testcase> elements in a loop); exit_code=1;
    #          stderr="boom on teardown\n" -> status != "no_tests"; "boom on teardown" in report.diagnostic


def test_parse_report_no_report_keeps_runner_output() -> None:
    # FILL IN: report_path=None, exit_code=3, stdout="...\nINTERNALERROR> KeyError: 'x'\n" -> status "no_report",
    #          "INTERNALERROR> KeyError: 'x'" in report.diagnostic


def test_parse_report_failed_node_or_clean_run_has_no_diagnostic(tmp_path: Path) -> None:
    # FILL IN: exit 0 passing junit -> ""; exit 1 junit with a <failure> testcase -> ""; exit 5 with 0 tests -> no_tests, ""


def test_runner_output_excerpt_is_bounded() -> None:
    # FILL IN: 200 stderr lines + 50 stdout lines -> <= EXCERPT_MAX_LINES + 5 lines, <= 4000 chars,
    #          contains the last stderr line and the last stdout line; ("", "") -> ""


# test_verdict.py
def test_runner_error_note_names_exit_and_output() -> None:
    """issue:df61dfc19c1e: a red exit with 19 passing tests says why instead of 'failed' with nothing."""
    # FILL IN: RunReport("pytest", "ai-parrot", 19, 19, 0, 0, 0, 1.0, 1, "failed", diagnostic="INTERNALERROR> x");
    #          status "failed", failures == (), exactly one note containing "ai-parrot: runner error, not a test failure",
    #          "exited 1", "19 passed", "INTERNALERROR> x"


def test_no_report_runner_error_note() -> None:
    # FILL IN: RunReport("pytest", "ai-parrot[contract]", 0, 0, 0, 0, 0, 1.0, 3, "no_report"); one note containing
    #          "exited 3 (status no_report)" and no "; output:"


def test_failing_node_adds_no_runner_error_note() -> None:
    # FILL IN: build_verdict(tier="task", reports=(_failed_report(),)) -> no note contains "runner error"
```

### FILL IN checklist
- [ ] `runner_output_excerpt` body.
- [ ] Output suffix in `_runner_error_note`.
- [ ] `parse_report` docstring sentence.
- [ ] Seven test bodies.

---

## Acceptance Criteria

- [ ] `RunReport.diagnostic: str = ""` is the last field, and every existing construction still works.
- [ ] `parse_report` sets `diagnostic` only for a non-timed-out, non-`no_tests` run with `exit_code != 0` and no
      failed/error node, bounded by `runner_output_excerpt`.
- [ ] `build_verdict` adds exactly one runner-error note per report that is red without any failing test. Status,
      failures and every existing note are unchanged, and the existing `test_verdict.py` assertions still pass.
- [ ] The seven new tests pass. `ruff check` is clean on the five files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_runner_pytest.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_verdict.py -q`

---

## Test Specification

See the Tests block above and spec §4 (rows for Module 2).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree**, never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-fixes-6 --feature-id FEAT-974`).
2. **Read the spec** at the path listed above.
3. **Check dependencies**: none.
4. **Verify the Codebase Contract** before writing code.
5. **Update status** in `sdd/tasks/index/sdd-coder-engine-fixes-6.json` to `"in-progress"`.
6. **Implement** from the blueprint; complete every `FILL IN`.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the five files above.
9. **Close the task**: `parrot sdd task close TASK-6104 sdd-coder-engine-fixes-6 verified`.
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6104
- Feature: sdd-coder-engine-fixes-6
- Implementation SHA: f4c60836c24c38a1fc0836e3d66ccf2335fd8629
- Closed at (UTC): 2026-12-05T02:20:46+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 349s · Tokens: n/a |
