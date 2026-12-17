# TASK-6550: Add the `parrot sdd task complexity` planning report

**Feature**: FEAT-1040 — Complexity routing measures what a task edits
**Spec**: `sdd/specs/sdd-complexity-blast-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6548, TASK-6549
**Assigned-to**: unassigned

---

## Context

Spec §2 "Planning (G3)" and §3 Module 3. Shows the strong share of a planned feature and its causes before any coder runs. Covers AC7 and AC8.

---

## Scope

**Ladder**: R7 · reuses `collect_complexity` (`complexity_collectors.py:49`) and `evaluate_complexity` (`complexity.py:304`) · est. 120 LOC

- Create `task_complexity.py` with `assess_index` and `main`.
- Mount it as `parrot sdd task complexity` and allow it for agy.
- Add its foreign-repository scenario and unit tests.

**NOT in scope**: editing the `/sdd-task` commands (TASK-6555); changing `coder_plan`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/task_complexity.py` | CREATE | Report module |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | VERBS entry |
| `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py` | MODIFY | Allow the verb |
| `packages/ai-parrot/tests/sdd/test_task_complexity.py` | CREATE | Unit tests |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | SCENARIOS entry |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `333bf9782a`. Use these names verbatim; verify anything else with grep before using it.

### Verified Imports
```python
import click  # already used by parrot/sdd/cli.py
# import these INSIDE the functions, so `parrot sdd --help` stays light:
from parrot.flows.dev_loop.sdd_coder.complexity import evaluate_complexity  # verified: complexity.py:304
from parrot.flows.dev_loop.sdd_coder.complexity_collectors import collect_complexity  # verified: complexity_collectors.py:49
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy  # verified: complexity_models.py:103
```

### Existing Signatures to Use
```python
async def collect_complexity(worktree: Path, task_file: Path, index_path: Path, policy: ComplexityPolicy) -> ComplexityEvidence  # worktree absolute; the other paths relative to it
# raises ComplexityContractError (a ValueError) when a MODIFY target is missing or a CREATE target exists; ValueError when a file is missing
# evidence.details["blast_details"]: [{"symbol", "impacted_count", "file_count", "truncated"}]
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]]  # packages/ai-parrot/src/parrot/sdd/cli.py:299; module.main(argv) -> int
SCENARIOS: dict[str, Scenario]  # test_wheel_only_foreign_repo.py:436; Scenario(prepare=_seed_feature)
```

### Does NOT Exist
- ~~`parrot sdd task complexity`~~ / ~~`parrot.sdd.scripts.task_complexity`~~ — created here.
- ~~a strong-share field in `CoderPlan`~~ — deferred by the spec.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/task_complexity.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_task_complexity.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#collect_complexity",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity.py#evaluate_complexity",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityPolicy"
  ]
}
```

---

## Implementation Notes

- Trust boundary: resolve the index and every task path and require them inside the resolved root.
- Output through `click.echo`, never `print`.
- Assess tasks one at a time; the collectors are already concurrent inside a task.
- Module name equals the SCENARIOS key: `task_complexity`.

---

## Implementation Blueprint

### Steps (in order)
1. Write the module.
2. Add the CLI row and the agy verb — *why*: both lists are closed.
3. Add the scenario — *why*: the wheel test fails for a documented helper without one.
4. Write the tests with `collect_complexity` patched.

### `packages/ai-parrot/src/parrot/sdd/scripts/task_complexity.py` (CREATE)
```python
"""Report how many pending tasks of a per-spec index would route to a strong seat, and why (FEAT-1040)."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import click


def _inside(root: Path, path: Path) -> Path:
    """Return `path` relative to `root`; raise ValueError when it resolves outside."""
    return (root / path).resolve().relative_to(root)


async def assess_index(root: Path, index_path: Path) -> Dict[str, Any]:
    """Assess every pending task of a per-spec index with the default policy.

    Args:
        root: Repository root.
        index_path: Per-spec index, absolute or relative to `root`.

    Returns:
        `tasks`, `strong`, `measured` and `strong_pct`. A task that cannot be evaluated yet is
        `unmeasured` with its error and is left out of the percentage.

    Raises:
        ValueError: The index or a task path is outside `root`, or the index is malformed.
        OSError: The index cannot be read.
    """
    from parrot.flows.dev_loop.sdd_coder.complexity import evaluate_complexity
    from parrot.flows.dev_loop.sdd_coder.complexity_collectors import collect_complexity
    from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy

    root = root.resolve()
    index_rel = _inside(root, index_path)
    policy = ComplexityPolicy()
    # FILL IN: load and shape-check the index, loop over status == "pending", build one row per task
    raise NotImplementedError


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point: 0 for a report (even above the limit), 2 for a missing or invalid index."""
    parser = argparse.ArgumentParser(description="Report the strong-seat share of a planned feature.")
    parser.add_argument("index", type=Path)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--max-strong", type=float, default=40.0, help="Warn above this percentage (advisory).")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    args = parser.parse_args(argv)
    try:
        report = asyncio.run(assess_index(args.root, args.index))
    except (OSError, ValueError) as exc:
        click.echo(f"task complexity: {exc}", err=True)
        return 2
    # FILL IN: --json or text rendering, then the warning
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```
### `packages/ai-parrot/src/parrot/sdd/cli.py` (MODIFY)
```python
# occurrences: 1 — AFTER `        "graph": ("check_task_graph", (), "Validate a per-spec index task graph."),` (cli.py:331)
        "complexity": ("task_complexity", (), "Report the strong-seat share of a planned feature."),
```
### `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py` (MODIFY)
```python
# occurrences: 1 — REPLACE the "task" row (agy_permissions.py:1151)
    "task": frozenset({"close", "complexity", "finalize", "graph", "state", "review", "heal"}),
```
### `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (MODIFY)
```python
# AFTER the `"spec_tools": Scenario(...)` entry of SCENARIOS
    "task_complexity": Scenario(prepare=_seed_feature),
```

### FILL IN checklist
- [ ] `assess_index` rows — keys: `id`, `classification`, `points`, `reason_codes`, `high_impact` (symbols with `impacted_count >= policy.hard_limits["blast_symbols"]`), `undeclared_modify_paths`, `error`. `strong` counts `complex` and `unknown`; `strong_pct` is 0.0 when nothing is measured.
- [ ] per-task errors — catch `ValueError` from `collect_complexity` only; a task path outside root must propagate (exit 2).
- [ ] text output — one line per task, then `strong: S/M (P%)`; above the limit, `⚠️  strong share P% exceeds N%` plus the triggers and high-impact symbols.

---

## Acceptance Criteria

- [ ] AC7 — the command prints share, triggers and high-impact edited symbols, and supports `--json`.
- [ ] AC8 — exit 0 when only the limit is exceeded; unmeasurable tasks do not abort the report.
- [ ] An index or task path outside root exits 2.
- [ ] `parrot sdd --help` does not import `parrot.flows`.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_task_complexity.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli_import_light.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_agy_permissions.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_non_helper_nouns_are_the_commands_without_a_verbs_row -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `test_report_share_and_threshold_warning` | two tasks, one complex: 50%, warning, exit 0 |
| `test_report_unmeasured_task_does_not_abort` | a missing MODIFY target is `unmeasured` and not in the share |
| `test_report_rejects_path_outside_root` | exit 2 for the index and for a task `file` |

Patch `collect_complexity` at `parrot.flows.dev_loop.sdd_coder.complexity_collectors.collect_complexity`: the import is inside the function.

---

## Agent Instructions

1. Read the spec sections named in Context, then verify the Codebase Contract above.
2. Implement only the files listed. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` in a worktree.
3. Commit the listed files only; never touch `sdd/tasks/` from a coder seat.

---

## Completion Note


- Task: TASK-6550
- Feature: sdd-complexity-blast-scope
- Implementation SHA: c2342a509bb6a3caa1a2206fdff1813693d2bbc7
- Closed at (UTC): 2026-12-17T00:33:11+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 259.8s · Tokens: 3255389/11605 |
