# TASK-6540: Check a spec’s Necessity Ladder and register the CLI verb

**Feature**: FEAT-909 - Deterministic check of a spec's Necessity Ladder
**Spec**: `sdd/specs/sdd-spec-ladder-check.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

The CLI discovery test at packages/ai-parrot/tests/sdd/test_sdd_cli.py:276 requires every helper with main to be mounted. Deliver M1 and M2 together to avoid a broken intermediate registry.

## Scope

**Ladder**: R7 · reuses Report/CLI shape of `check_task_graph` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:83`, `:710`. Nothing covers it: Does NOT Exist `parrot.sdd.scripts.check_spec_ladder`, and no reusable Markdown-table parser (query: `grep -rnE "def .*(table\|row)[a-z_]*\(" packages/ai-parrot/src/parrot/sdd packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder packages/ai-parrot/src/parrot/flows/dev_loop/test_scope` → no table parser; `parse_declared_files` reads only a task's file list) · est. ~260 LOC · M1: Ladder check helper · G1–G4 · 3 models, 4 public functions, 7 private checks

**Ladder**: R6 · reuses `VERBS["spec"]` — verified: `packages/ai-parrot/src/parrot/sdd/cli.py:314` · est. ~1 LOC · M2: CLI verb · G1 · one dict entry

**NOT in scope**: Changes outside the table, edits to sample specs, changes to rung semantics or new dependencies.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py` | CREATE | Build the read-only parser, checks and report |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Register one lazy verb |

## Codebase Contract (Anti-Hallucination)

Verified at `4fe166d68bcd21ecd0c3ab39d185b16b295fe0cc`. Use the current anchors below in place of historical design citations.

### Verified Imports

Use only `from __future__ import annotations`, `argparse`, `json`, `re`, `subprocess`, `from pathlib import Path` and `from pydantic import BaseModel, Field` (verified at `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:68`). Keep the dispatcher free of helper imports.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:83,92,695,710` defines Finding, GraphReport, format_report(report: GraphReport) -> str and main(argv: list[str] | None = None) -> int. Follow the shape only.
- `packages/ai-parrot/src/parrot/sdd/cli.py:22,299,444` defines _HELPER_PACKAGE, VERBS and lazy import of the named module’s main. Preserve the tuple of helper name, argv prefix and help text.

### Does NOT Exist

No helper, registered ladder verb or reusable six-cell parser in the SDD stack. No scripts/sdd compatibility shim, symbol lookup, advisory flag or extra dependency.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#Finding",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#GraphReport",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#format_report",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS",
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#_HELPER_PACKAGE"
  ]
}
```

## Implementation Notes

Owns both helper and dispatch so helper discovery stays consistent.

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

1. Read the §2 matrix and the existing graph report pattern. Implement the three models and six-cell parser without imports from the graph checker.
2. Read the five sections and deferred count described below. Keep evidence scoped to the supplied root. Parse escaped pipes and pipes within backtick spans. Ignore HTML comments and headings inside fenced examples.
3. Implement each check separately. Preserve cited line continuations within a cell. Obtain tracked manifests with git ls-files in root and handle missing git or a failed command as the L5 warning.
4. Resolve CLI paths before reads. Return deterministic text or one JSON report on stdout. Keep diagnostic logging separate. Register the verb lazily and run both real-spec checks.

### `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py` (CREATE)

Use the following consecutive blocks as one file. Complete all bounded gaps before committing.

```python
"""``check_spec_ladder.py`` — deterministic check of a spec's Necessity Ladder (FEAT-909).

Exit matrix: 0 pass|skipped · 1 fail (at least one error finding) · 2 invalid (unparseable table or spec).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

LADDER_HEADING: str = "#### Necessity Ladder"
RUNGS: tuple[str, ...] = ("R2", "R3", "R4", "R5", "R6", "R7")
MANIFEST_GLOBS: tuple[str, ...] = ("*pyproject.toml", "*package.json", "*Cargo.toml", "*requirements*.txt", "*go.mod")
EXIT_BY_STATUS: dict[str, int] = {"pass": 0, "skipped": 0, "fail": 1, "invalid": 2}


class LadderRow(BaseModel):
    """One row of a spec's `#### Necessity Ladder` table."""
    module: str            # normalized id, "M1"
    name: str
    rung: str              # "R2" … "R7" (validated by the check, not by the model)
    reuses: str            # raw cell text
    serves: str
    new_code: str
    est_loc: int | None    # None when the cell holds no number


class LadderFinding(BaseModel):
    """One problem found in a ladder table."""
    level: str             # "error" | "warning"
    code: str
    modules: list[str] = Field(default_factory=list)
    message: str


class LadderReport(BaseModel):
    """Result of checking one spec."""
    spec: str
    status: str            # "pass" | "fail" | "skipped" | "invalid"
    rows: list[LadderRow] = Field(default_factory=list)
    deferred: int = 0
    ladder_line: str = ""
    findings: list[LadderFinding] = Field(default_factory=list)

    @property
    def errors(self) -> list[LadderFinding]:
        """Findings that fail the check."""
        # FILL IN: select only error findings (AC2).
```

```python
def parse_ladder(spec_md: str) -> list[LadderRow] | None:
    """Rows of the `#### Necessity Ladder` table, in order.

    Returns None when the spec has no such heading. The table is the first run of `|` lines after the
    heading; HTML comments, the header row and the separator row are skipped.

    Raises:
        ValueError: The heading exists but a row does not have six cells, or there are no rows.
    """
    # FILL IN: satisfy AC2–4 and the function contract.


def check_ladder(spec_path: Path, root: Path) -> LadderReport:
    """Run L1–L5, L9 and the Totals check over one spec.

    Never raises for a bad spec: an unreadable file or a ValueError from `parse_ladder` yields
    status "invalid" with one error finding (`unreadable-spec` / `malformed-table`).
    Module ids are normalized ("### Module 3: X" and "M3: X" both → "M3").
    Evidence citations are every `path:NN` inside backticks in the "Reuses" cell.
    Manifests are the tracked files matching MANIFEST_GLOBS (`git ls-files` with cwd=root);
    when git fails, L5 is skipped with the `manifests-unreadable` warning.
    """
    # FILL IN: satisfy AC2–4 and the function contract.


def format_report(report: LadderReport) -> str:
    """Render status, findings in error-first order and the computed Ladder line."""
    # FILL IN: satisfy AC2–4 and the function contract.


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: `<spec> [--root .] [--json]`; returns EXIT_BY_STATUS[report.status]."""
    # FILL IN: satisfy AC2–4 and the function contract.


# private, one per check — each returns list[LadderFinding]
def _check_coverage(rows: list[LadderRow], modules: dict[str, list[str]]) -> list[LadderFinding]:
    """Return findings for L1."""
    # FILL IN: apply the matching §2 rule (AC3–4).
def _check_reuse_evidence(rows: list[LadderRow], spec_md: str, edit_sites: dict[str, str], modules: dict[str, list[str]], root: Path) -> list[LadderFinding]:
    """Return findings for L2."""
    # FILL IN: apply the matching §2 rule (AC3–4).
def _check_new_code_proof(rows: list[LadderRow]) -> list[LadderFinding]:
    """Return findings for L3."""
    # FILL IN: apply the matching §2 rule (AC3–4).
def _check_create_rows(rows: list[LadderRow], edit_sites: dict[str, str], modules: dict[str, list[str]]) -> list[LadderFinding]:
    """Return findings for L4."""
    # FILL IN: apply the matching §2 rule (AC3–4).
def _check_dependencies(rows: list[LadderRow], packages: list[str], root: Path) -> list[LadderFinding]:
    """Return findings for L5."""
    # FILL IN: apply the matching §2 rule (AC3–4).
def _check_tests(rows: list[LadderRow], tested_modules: list[str]) -> list[LadderFinding]:
    """Return findings for L9."""
    # FILL IN: apply the matching §2 rule (AC3–4).
def _check_totals(rows: list[LadderRow], deferred: int, spec_md: str) -> tuple[str, list[LadderFinding]]:
    """Return the computed Ladder line and any totals mismatch."""
    # FILL IN: apply the matching §2 rule (AC3–4).
```

Read these sections with private functions that accept the spec text.
 `modules` = `{"M1": [paths in the module's **Path** bullet]}` from `### Module N` blocks;
 `edit_sites` = `{path: "CREATE" | "MODIFY"}` from the table under `### Edit Sites`;
 `packages` = backticked first cells of the table under `### External Dependencies`;
 `tested_modules` = normalized Module cells of the table under `### Unit Tests`;
 `deferred` = number of `- Deferred:` lines under `### Non-Goals`.
 The `Ladder:` line format is exactly the one in `/sdd-spec` §7:
 `Ladder: reuse <R2> · stdlib/platform <R3+R4> · dependency <R5> · single change <R6> · new <R7> · deferred <k> · est. new LOC <sum>`.

**Why**: The CLI discovery test at packages/ai-parrot/tests/sdd/test_sdd_cli.py:276 requires every helper with main to be mounted. Deliver M1 and M2 together to avoid a broken intermediate registry.

### `packages/ai-parrot/src/parrot/sdd/cli.py` (MODIFY)

```text
# occurrences: 1 (grep -Fxc, verified: packages/ai-parrot/src/parrot/sdd/cli.py:366)
        "consequences": ("check_spec_consequences", (), "Decision-audit gate for a spec (FEAT-784)."),
```

Insert after the anchor in `VERBS["spec"]`.

```python
        "ladder": ("check_spec_ladder", (), "Check a spec's Necessity Ladder (FEAT-909)."),
```

**Why**: The CLI discovery test at packages/ai-parrot/tests/sdd/test_sdd_cli.py:276 requires every helper with main to be mounted. Deliver M1 and M2 together to avoid a broken intermediate registry.

### FILL IN checklist

- [ ] Read the §2 matrix and the existing graph report pattern. Implement the three models and six-cell parser without imports from the graph checker.
- [ ] Read the five sections and deferred count described below. Keep evidence scoped to the supplied root. Parse escaped pipes and pipes within backtick spans. Ignore HTML comments and headings inside fenced examples.
- [ ] Implement each check separately. Preserve cited line continuations within a cell. Obtain tracked manifests with git ls-files in root and handle missing git or a failed command as the L5 warning.
- [ ] Resolve CLI paths before reads. Return deterministic text or one JSON report on stdout. Keep diagnostic logging separate. Register the verb lazily and run both real-spec checks.
- [ ] Resolve all planning markers and verify the resulting diff against AC11.

## Acceptance Criteria

- [ ] AC1–2. Help lists ladder. A legacy spec skips. Unreadable input and malformed tables return 2 with one finding and no traceback. Errors return 1, warnings alone return 0.
- [ ] AC3–5. Implement every code at its specified severity. Match the exact Ladder line and verify both real specs exit 0. No writes or heavy imports.
- [ ] AC9, AC11. CLI stays lazy and the new helper passes ruff check. No new dependency, compatibility shim or extra public API.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli_import_light.py -q`

## Test Specification

Baseline on `4fe166d68b` before implementation: `test_sdd_cli_mounts_every_helper`
failed on `codex_review` alone (test_sdd_cli.py:289). Recheck the base before comparing
the delivered change. Report persistent failures separately. Keep the validation contract
intact and do not register or exempt unrelated helpers to satisfy this task.

- `parrot sdd spec ladder sdd/specs/ponytail-like-stairway.spec.md` must exit 0.
- `parrot sdd spec ladder sdd/specs/sdd-spec-ladder-check.spec.md` must exit 0.
- Check help, skip, invalid and error exits manually until TASK-6542 lands. Run `ruff check packages/ai-parrot/src/parrot/sdd/scripts/check_spec_ladder.py`.

## Agent Instructions

Use the feature worktree. Read the spec and confirm dependencies in `sdd/tasks/index/sdd-spec-ladder-check.json`. Recheck anchors before edits. Follow the active SDD workflow, commit only declared changes and report exact validation evidence. The owning worker finalizes against the implementation SHA via `parrot sdd task finalize`.

## Completion Note


- Task: TASK-6540
- Feature: sdd-spec-ladder-check
- Implementation SHA: 819aecf07ccaba12a05dc0a0e59e76ed397814d9
- Closed at (UTC): 2026-12-19T02:27:29+00:00
- Fix commits: 819aecf07ccaba12a05dc0a0e59e76ed397814d9

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review | Delivery returned invalid on every spec; corrected by reviewer (feedback coder-feedback:a4db18753ee729716877bb19). Both real specs exit 0. Pre-existing baseline red: test_sdd_cli_mounts_every_helper (codex_review). Reuse: R7 helper follows check_task_graph shape; no existing table parser. |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 155.882s · Tokens: 3920932/16320 |
