# TASK-6964: Filter marked sections in the conventions loader

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

§3 M8 · File scoping. Preserve the light loader, neutral fallback and unknown-name error.

Independent work on packages/ai-parrot/src/parrot/flows/conventions.py using the approved M8 contract.

## Scope

**Ladder**: R7 · reuses `load_project_conventions` — verified: `packages/ai-parrot/src/parrot/flows/conventions.py:61`; `parse_task_files` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:207`; `re` (stdlib). Does NOT Exist a `files` parameter (query: `sed -n '61,65p' packages/ai-parrot/src/parrot/flows/conventions.py`) · est. ~75 LOC

- Add keyword-only files and stdlib section filtering.
- Regression cases for conventions markers always stripped.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/conventions.py` | MODIFY | Add keyword-only files and stdlib section filtering |
| `packages/ai-parrot/tests/flows/test_conventions.py` | MODIFY | Regression cases for conventions markers always stripped |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from parrot.flows.conventions import _glob_match
import os
import re
from typing import Sequence
from pathlib import Path
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/conventions.py:61` · `load_project_conventions` · `def load_project_conventions( cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES, ) -> str:`
- `packages/ai-parrot/src/parrot/flows/conventions.py:31` · `_strip_frontmatter` · `def _strip_frontmatter(text: str) -> str:`
- `packages/ai-parrot/tests/flows/test_conventions.py:63` · `test_conventions_strip_frontmatter_and_join` · `def test_conventions_strip_frontmatter_and_join(): # Every name in CODER_RULE_NAMES yields a "## Project rule: <name>" heading`
- `packages/ai-parrot/tests/flows/test_conventions.py:20` · `rules_worktree` · `def rules_worktree(tmp_path: Path) -> Path:`

### Does NOT Exist

- There is no files keyword or existing marker parser. Do not import any parrot modules into this stdlib leaf.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/conventions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/test_conventions.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#load_project_conventions",
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#_strip_frontmatter",
    "sym:packages/ai-parrot/tests/flows/test_conventions.py#test_conventions_strip_frontmatter_and_join",
    "sym:packages/ai-parrot/tests/flows/test_conventions.py#rules_worktree"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Implement POSIX segment matching with **/ accepting zero directories and * bounded by /. Python 3.11 lacks PurePath.full_match.
2. Always remove marker lines. Associate a marker with its own heading through the next marker or subsequent level-two heading so unmarked sections survive. Keep everything for missing or empty files.
3. Verify mixed marked and unmarked sections, consecutive markers, root and nested paths, package and neutral fallbacks and the import-light test.

### `packages/ai-parrot/src/parrot/flows/conventions.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/conventions.py:61` · occurrences: 1 (verified with `grep -Fc` for ``def load_project_conventions(``).

```python
def load_project_conventions(
    cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES,
    files: Sequence[str] | None = None,
) -> str:                                                           # verified: conventions.py:61
    """As today, plus: marker lines are always removed from the returned text, and with a
    non-empty `files` every marked section whose globs match none of them is dropped. A
    section runs from its marker to the line before the next marker or `## ` heading at the
    same level. Unmarked sections are always kept. `files=None` or `[]` filters nothing."""

def _glob_match(path: str, pattern: str) -> bool:
    """Posix glob: `**/` matches zero or more directories, `*` does not cross `/`."""

def _scope_sections(text: str, files: Sequence[str]) -> str:
    """Remove markers and omit only inapplicable marked sections."""
# FILL IN: use _scope_sections(_strip_frontmatter(text), files or ()).strip() in the existing block.
```

**Why** — Preserve the light loader, neutral fallback and unknown-name error.

### `packages/ai-parrot/tests/flows/test_conventions.py` (MODIFY)

- `packages/ai-parrot/tests/flows/test_conventions.py:63` · occurrences: 1 (verified with `grep -Fc` for ``def test_conventions_strip_frontmatter_and_join():``).

```python
from parrot.flows.conventions import _glob_match
def test_conventions_markers_always_stripped(tmp_path: Path) -> None:
    """Conventions markers always stripped."""
    # FILL IN: no marker in the output, with or without `files`


def test_conventions_files_drop_unmatched_sections(tmp_path: Path) -> None:
    """Conventions files drop unmatched sections."""
    # FILL IN: a `.svelte` task loses the Cython section


def test_conventions_empty_files_filter_nothing(tmp_path: Path) -> None:
    """Conventions empty files filter nothing."""
    # FILL IN: `[]` and None are equal


def test_glob_match_double_star_and_single_star(tmp_path: Path) -> None:
    """Glob match double star and single star."""
    # FILL IN: `**/*.py` matches `a.py` and `x/y/a.py`; `*.py` not `x/a.py`
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `conventions.py` — Add keyword-only files and stdlib section filtering. Follow M8 and the criteria below.
- [ ] `test_conventions.py` — Regression cases for conventions markers always stripped. Follow M8 and the criteria below.

## Acceptance Criteria

Covers: AC20, AC21, AC34

- [ ] All markers disappear, only nonmatching marked sections are dropped and both no-files forms preserve all sections.
- [ ] The isolated import test, neutral checkout fallback, package copy and unknown-name tests pass.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/test_conventions.py -q`

## Test Specification

- `test_conventions_markers_always_stripped` — no marker in the output, with or without `files`
- `test_conventions_files_drop_unmatched_sections` — a `.svelte` task loses the Cython section
- `test_conventions_empty_files_filter_nothing` — `[]` and None are equal
- `test_glob_match_double_star_and_single_star` — `**/*.py` matches `a.py` and `x/y/a.py`; `*.py` not `x/a.py`

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6964
- Feature: memory-design-standing
- Implementation SHA: 8ff8e827f9283df7f091b4f461263636e6b72dbc
- Closed at (UTC): 2026-12-31T19:53:12+00:00
- Fix commits: 08a895dd2fefc73e309b55963aa750043d9522ce

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 117s · Tokens: n/a |
