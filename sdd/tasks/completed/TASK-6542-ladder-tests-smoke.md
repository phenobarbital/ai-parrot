# TASK-6542: Cover ladder findings, CLI dispatch and the foreign-wheel scenario

**Feature**: FEAT-909 - Deterministic check of a spec's Necessity Ladder
**Spec**: `sdd/specs/sdd-spec-ladder-check.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6540, TASK-6541
**Assigned-to**: unassigned

## Context

Warnings must not block approval. Installed Markdown also drives release command discovery, so the new invocation needs an executable scenario.

## Scope

**Ladder**: R7 · reuses Scenario pattern — verified: `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:417`. Nothing covers it: Does NOT Exist `packages/ai-parrot/tests/sdd/test_check_spec_ladder.py` (query: `ls` → no such file) · est. ~5 LOC · M4: Tests and release-smoke scenario · G1–G5 · one `SCENARIOS` entry (the test file itself is test code)

**NOT in scope**: Changes outside the table, edits to sample specs, changes to rung semantics or new dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_check_spec_ladder.py` | CREATE | Cover the §4 test matrix |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | Add the seeded smoke scenario |

## Codebase Contract (Anti-Hallucination)

Verified at `4fe166d68bcd21ecd0c3ab39d185b16b295fe0cc`. Use the current anchors below in place of historical design citations.

### Verified Imports

Use `from pathlib import Path`, `json`, `subprocess`, `pytest` (pattern at `packages/ai-parrot/tests/sdd/test_techwiki_check.py:3–7`), `from parrot.sdd.cli import VERBS` and `from parrot.sdd.scripts import check_spec_ladder` after TASK-6540. The wheel scenario reuses existing locals.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/cli.py:299` provides VERBS. Use the main and model contracts from TASK-6540.
- `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:61,134,387,436` defines SLUG, _seed_feature(clone: Path) -> None, Scenario and SCENARIOS. The seed has no table.
- Read the exact three source instructions from TASK-6541 before checking content.

### Does NOT Exist

No test_check_spec_ladder.py or check_spec_ladder scenario at the base. No live model or built wheel required by the local suite.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/sdd/test_check_spec_ladder.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py#main",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#SLUG",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#_seed_feature",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#Scenario",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#SCENARIOS"
  ]
}
```

## Implementation Notes

Needs TASK-6540 for check_spec_ladder.main and VERBS in packages/ai-parrot/src/parrot/sdd/cli.py. Needs TASK-6541 for the three sdd-spec call sites asserted by test_sdd_spec_twins_call_the_command. Owns the isolated fixture tests and foreign-wheel scenario.

| Lean Review | Code | Level | Fails when |
|---|---|---|---|
| L1 | `module-without-row` | error | a `### Module N` heading has no ladder row |
| L1 | `row-without-module` | error | a ladder row names a module with no `### Module N` heading |
| L1 | `duplicate-row` | error | a module has more than one row |
| L1 | `unknown-rung` | error | the Rung cell is not one of R2–R7 |
| L2 | `evidence-missing` | error | an R2, R4 or R5 row cites no `path:NN` |
| L2 | `evidence-path-missing` | error | a cited path does not exist under `--root` |
| L2 | `evidence-line-out-of-range` | error | the cited file has fewer than `NN` lines |
| L2 | `evidence-not-in-contract` | error | an R2 row's cited path does not appear in §6 |
| L2 | `single-change-without-edit-site` | error | an R6 module has no MODIFY row in §6 Edit Sites |
| L3 | `new-code-without-proof` | error | an R7 row does not contain both `Does NOT Exist` and `query:` |
| L4 | `create-outside-new-module` | error | a CREATE row in Edit Sites belongs to no R7 module's `**Path**` list |
| L5 | `undeclared-dependency` | error | a §7 External Dependencies package is in no tracked manifest and no R7 row names it |
| L9 | `new-code-without-test` | warning | an R7 module has no §4 Unit Tests row |
| L9 | `test-for-reused-code` | warning | a §4 Unit Tests row targets an R2–R6 module |
| Totals | `totals-mismatch` | error | the `Totals` line is missing or disagrees with the rows and the `Deferred:` lines |
| — | `manifests-unreadable` | warning | `git ls-files` failed, so L5 was not run |

Also cover unreadable-spec and malformed-table (invalid, exit 2). A heading-free spec skips with exit 0.

 `|`.** A cell may hold an escaped pipe (`\|`, as this spec's M1 row does)
  or a pipe inside backticks. Split rows on unescaped pipes outside backtick spans, and test it.
- **Citations in free text.** A `path:NN` is taken only from inside backticks, and only when the
  part before the colon contains a `/` or a `.` — otherwise `:108`-style continuations (`…/pyproject.toml:108`, `:116`)
  would be misread. A bare `` `:116` `` continuation refers to the previous path in the same cell.

## Implementation Blueprint

### Steps (in order)

1. Build the minimal isolated two-module fixture and one override per failing rule. Use a disposable git repository with one tracked manifest for L5 and a non-repository case for its warning.
2. Implement the §4 test names with small independent assertions. Test backticks, escaped pipes, citation continuation, missing file, empty table, warnings alone, mixed findings, exact output and exit statuses.
3. Check the live dispatch table and all three source instructions. Seed the wheel scenario with the existing no-table feature so the command skips with exit zero.

### `packages/ai-parrot/tests/sdd/test_check_spec_ladder.py` (CREATE)

Use the following consecutive blocks as one file. Complete all bounded gaps before committing.

```python
"""FEAT-909 checks for mechanical Lean Review."""
from pathlib import Path
import json
import subprocess

import pytest

from parrot.sdd.cli import VERBS
from parrot.sdd.scripts import check_spec_ladder


def _spec(tmp_path: Path, **overrides: str) -> Path:
    """Write a minimal valid spec with R2 and R7 modules and replace named sections."""
    # FILL IN: include actual evidence, edit sites, unit tests and totals (AC2–4).

def test_parse_ladder_returns_rows_in_order(tmp_path: Path) -> None:
    """Six cells per row, ids normalized, `~80` → 80."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_parse_ladder_none_without_heading(tmp_path: Path) -> None:
    """No heading → `None`."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_parse_ladder_rejects_wrong_column_count(tmp_path: Path) -> None:
    """`ValueError`."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_valid_spec_passes_and_prints_ladder_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Status `pass`, exit 0, exact `Ladder:` line."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_spec_without_table_is_skipped(tmp_path: Path) -> None:
    """Status `skipped`, exit 0."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_malformed_table_is_invalid(tmp_path: Path) -> None:
    """Status `invalid`, exit 2, no traceback."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).
```

```python
def test_coverage_findings(tmp_path: Path) -> None:
    """`module-without-row`, `row-without-module`, `duplicate-row`, `unknown-rung`."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_reuse_evidence_findings(tmp_path: Path) -> None:
    """`evidence-missing`, `evidence-path-missing`, `evidence-line-out-of-range`, `evidence-not-in-contract`, `single-change-without-edit-site`."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_new_code_needs_proof(tmp_path: Path) -> None:
    """`new-code-without-proof` when either `Does NOT Exist` or `query:` is absent."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_create_row_must_belong_to_new_module(tmp_path: Path) -> None:
    """`create-outside-new-module` for an R2 module and for an unowned path."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_dependency_must_be_declared_or_justified(tmp_path: Path) -> None:
    """`undeclared-dependency`; passes when a tracked manifest names it or an R7 row does."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_manifests_unreadable_is_a_warning(tmp_path: Path) -> None:
    """Outside a git repository L5 is skipped with the warning, exit unaffected."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_test_rows_are_warnings(tmp_path: Path) -> None:
    """`new-code-without-test`, `test-for-reused-code`; exit 0."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_totals_mismatch(tmp_path: Path) -> None:
    """Wrong count, wrong LOC sum and missing line each raise `totals-mismatch`."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_json_output_is_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`--json` prints `LadderReport.model_dump()`."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_cli_dispatches_ladder() -> None:
    """`VERBS["spec"]["ladder"]` resolves to `check_spec_ladder`."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).

def test_sdd_spec_twins_call_the_command() -> None:
    """Both full twins and the codex skill name `parrot sdd spec ladder`."""
    # FILL IN: assert the specified outcome (AC2–4, AC6).
```

**Why**: Warnings must not block approval. Installed Markdown also drives release command discovery, so the new invocation needs an executable scenario.

### `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:461)
    "check_task_graph": Scenario(
```

Insert immediately before the anchor in SCENARIOS. Keep the default expected exit of 0.

```python
    "check_spec_ladder": Scenario(prepare=_seed_feature, placeholders={"<feature-name>": SLUG}),
```

**Why**: Warnings must not block approval. Installed Markdown also drives release command discovery, so the new invocation needs an executable scenario.

### FILL IN checklist

- [ ] Build the minimal isolated two-module fixture and one override per failing rule. Use a disposable git repository with one tracked manifest for L5 and a non-repository case for its warning.
- [ ] Implement the §4 test names with small independent assertions. Test backticks, escaped pipes, citation continuation, missing file, empty table, warnings alone, mixed findings, exact output and exit statuses.
- [ ] Check the live dispatch table and all three source instructions. Seed the wheel scenario with the existing no-table feature so the command skips with exit zero.
- [ ] Resolve all planning markers and verify the resulting diff against AC11.

## Acceptance Criteria

- [ ] AC2–4. All 17 named tests cover the matrix, invalid cases, JSON and exact text. Confirm new-code-without-test remains a warning.
- [ ] AC5–7. Verify dispatch, three instruction paths and the seeded check_spec_ladder scenario. Keep the built-wheel run release-only.
- [ ] AC9, AC11. Run ruff check on the new test file and keep fixtures isolated from the real index.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_check_spec_ladder.py -q`

## Test Specification

Run `ruff check packages/ai-parrot/tests/sdd/test_check_spec_ladder.py`. Validate unreadable-spec and malformed-table as single error findings, escaped pipe and continuation citations and both sample specs. The foreign-wheel job needs a built wheel and remains release-only.

## Agent Instructions

Use the feature worktree. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-spec-ladder-check.json`. Recheck anchors before edits. Follow the active SDD workflow, commit only declared changes and report exact validation evidence. The owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note


- Task: TASK-6542
- Feature: sdd-spec-ladder-check
- Implementation SHA: 9d4559325a520fd2ce5cf9fbcb6a6a540f64c8d0
- Closed at (UTC): 2026-12-19T02:57:23+00:00
- Fix commits: 9d4559325a520fd2ce5cf9fbcb6a6a540f64c8d0

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review | Fixed call-site test targets and added pipe/quoted-heading tests (coder-feedback:be456cd2fff3dc6108063b0d). 19 passed. |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 192.814s · Tokens: 3928137/11344 |
