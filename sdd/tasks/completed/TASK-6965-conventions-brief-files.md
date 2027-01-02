# TASK-6965: Read declared task files from a confined brief

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§3 M8 · File scoping. Reuse parser semantics without altering parse_task_files.

Independent work on packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py using the approved M8 contract.

## Scope

**Ladder**: R7 · reuses `load_project_conventions` — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:61`; `parse_task_files` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:207`; `re` (stdlib). Does NOT Exist a `files` parameter (query: `sed -n '61,65p' packages/ai-parrot/src/parrot/flows/conventions.py`) · est. ~75 LOC

- Insert task_files_for_brief after the parser.
- Regression cases for task files for brief failures return empty.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | Insert task_files_for_brief after the parser |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` | MODIFY | Regression cases for task files for brief failures return empty |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from pydantic import BaseModel
from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief
from pathlib import Path
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:207` · `parse_task_files` · `def parse_task_files(task_md: str) -> List[str]:`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py:36` · `test_parse_task_files_from_template_section` · `def test_parse_task_files_from_template_section():`
- `packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py:511` · `TaskScopedBrief.task_file` · `task_file: str = Field(`

### Does NOT Exist

- BaseModel has no guaranteed task_file. Do not change parse_task_files or add a new brief field.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#parse_task_files",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py#test_parse_task_files_from_template_section",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py#TaskScopedBrief.task_file"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Read getattr(brief, "task_file", "") with an empty cwd guard. Confine the resolved path to the checkout before reading UTF-8 so an alias cannot escape.
2. Pass text to parse_task_files unchanged. Exercise success, duplicate paths, unreadable files, escaping symlinks and missing fields so failure restores unfiltered rules.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:207` · occurrences: 1 (verified with `grep -Fc` for ``def parse_task_files(task_md: str) -> List[str]:``).

```python
def task_files_for_brief(brief: BaseModel, cwd: str) -> list[str]:
    """`parse_task_files` over `<cwd>/<brief.task_file>`.                # parse_task_files verified: fidelity.py:207
    Returns [] when `brief` has no `task_file`, `cwd` is empty, the path leaves `cwd`, or the
    file cannot be read."""
    # FILL IN: Read getattr(brief, "task_file", "") with an empty cwd guard. Confine the resolved path to the checkout before reading UTF-8 so an alias cannot escape.
```

**Why** — Reuse parser semantics without altering parse_task_files.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` (MODIFY)

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py:36` · occurrences: 1 (verified with `grep -Fc` for ``def test_parse_task_files_from_template_section():``).

```python
from pydantic import BaseModel
from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief
def test_task_files_for_brief_failures_return_empty(tmp_path: Path) -> None:
    """Task files for brief failures return empty."""
    # FILL IN: no `task_file`, empty `cwd`, traversal, unreadable
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `fidelity.py` — Insert task_files_for_brief after the parser. Follow M8 and the criteria below.
- [ ] `test_fidelity.py` — Regression cases for task files for brief failures return empty. Follow M8 and the criteria below.

## Acceptance Criteria

Covers: AC22

- [ ] The helper returns ordered declared paths for a readable confined brief and [] on missing, escaping or unreadable input. parse_task_files retains its signature and behavior.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py -q`

## Test Specification

- `test_task_files_for_brief_failures_return_empty` — no `task_file`, empty `cwd`, traversal, unreadable

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6965
- Feature: memory-design-standing
- Implementation SHA: e1a370eff6c44f7df21ce64874ad383834dcced0
- Closed at (UTC): 2026-12-31T19:53:09+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: unknown · Tokens: n/a |
