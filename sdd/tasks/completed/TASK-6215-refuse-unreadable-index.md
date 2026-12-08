# TASK-6215: close_resolved_issues refuses a missing or malformed --index cleanly

**Feature**: FEAT-990 — close_resolved_issues refuses an unreadable --index cleanly
**Spec**: `sdd/specs/scripts-close-resolved-issues-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:71f14d067d8b`

---

## Context

`parrot sdd closeout resolve-issues` (module `parrot.sdd.scripts.close_resolved_issues`) is the `/sdd-done`
ledger close step. It reads the index with `json.loads(index_file.read_text(encoding="utf-8"))` and no error
handling, so a wrong `--index` path or a truncated index ends in a raw traceback with exit 1. `/sdd-done`
treats a failure as report-and-continue, so the user sees a traceback where a one-line reason belongs.
Ledger issue `issue:71f14d067d8b` (found by the 2.3.0 release smoke). Implements spec §3 Modules 1 and 2.

---

## Scope

- Add `IndexReadError(ValueError)` with `path` and `reason` attributes.
- Add the private helper `_load_index(index_file: Path) -> dict` that turns every read/parse failure, and a
  non-object top-level JSON value, into `IndexReadError`.
- Make `close_resolved_issues()` call `_load_index()` instead of the inline `json.loads(...)`.
- Make `main()` catch `IndexReadError` only, write `close_resolved_issues: cannot read index <path>: <reason>`
  as one line to stderr, print nothing to stdout, and return 2.
- Update the module docstring's exit-code sentence.
- Add the four tests listed in the spec §4 to the helper's existing test file.

**NOT in scope**: `issue:70eaa18f007b` (same file, different issue); index schema validation (an object
without `tasks` still yields an empty report and exit 0); error handling for the `git diff` subprocess or
the ledger calls; any change to `.claude/commands/sdd-done.md`, `parrot/sdd/cli.py` or the
`scripts/sdd/close_resolved_issues.py` shim.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `IndexReadError`, `_load_index()`, use it, refuse in `main()` |
| `tests/sdd_scripts/test_close_resolved_issues.py` | MODIFY | four tests for the refusal |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

Verified against `origin/dev` `83f9ce7491`.

### Verified Imports
```python
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:40-49 (current imports, excerpt)
from __future__ import annotations

import argparse
import json
import re
import subprocess          # line 45 — add `import sys` directly below it
from pathlib import Path

# tests/sdd_scripts/test_close_resolved_issues.py:11 — the shim aliases sys.modules to
# parrot.sdd.scripts.close_resolved_issues, so new names import through it unchanged
from scripts.sdd.close_resolved_issues import _task_file, close_resolved_issues, collect_links
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
class IssueOutcome(BaseModel):  # line 66
class CloseReport(BaseModel):  # line 76
def close_resolved_issues(  # line 155
    *,
    worktree: Path,
    index_path: Path,
    base: str,
    feature_id: str | None = None,
    actor: str = "agent:sdd-done",
    dry_run: bool = False,
    changed_files: set[str] | None = None,
    ledger: LedgerRunner = _default_runner,
) -> CloseReport:
    # docstring "Returns:" block ends with `        The per-issue report.` at line 179
    index_file = index_path if index_path.is_absolute() else worktree / index_path  # line 181
    index = json.loads(index_file.read_text(encoding="utf-8"))  # line 182
def main(argv: list[str] | None = None) -> int:  # line 254
    # argparse: --worktree (Path, required), --index (Path, required), --base (required),
    #           --feature-id, --actor (default "agent:sdd-done"), --dry-run
    report = close_resolved_issues(  # line 264 — worktree=args.worktree.resolve(), index_path=args.index, ...
    print(report.model_dump_json(indent=2))  # noqa: T201 — CLI output contract  # line 272
    return 0  # line 273
```

Module docstring, lines 34-37:
```
Prints a JSON report on stdout and exits 0 unless invoked wrongly; a ledger
write failure is reported per issue (``read-only`` when the shared ledger is
not writable), never raised — closing is bookkeeping and must not fail
``/sdd-done``.
```

### Does NOT Exist
- ~~`IndexReadError`~~, ~~`_load_index`~~ — this task creates them.
- ~~`import sys`~~ in `close_resolved_issues.py` — not imported yet; add it.
- ~~`self.logger`~~ / any logger in this module — it is a CLI script with a stdout contract; write the
  refusal with `sys.stderr.write(...)`, never `print`.
- ~~a test file for this helper under `packages/ai-parrot/tests/`~~ — behaviour tests live in the repo-root
  `tests/sdd_scripts/test_close_resolved_issues.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_close_resolved_issues.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#close_resolved_issues",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#CloseReport"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Catch `IndexReadError` only in `main()`. Never catch bare `OSError` or `ValueError` there: pydantic's
  `ValidationError` is a `ValueError`, and an unrelated failure would be mislabelled as an index problem.
- `UnicodeDecodeError` is a `ValueError`, not an `OSError` — handle it explicitly in `_load_index()`, and
  BEFORE the `OSError` clause for readability.
- Chain every `IndexReadError` with `from exc` so the original error stays on `__cause__`.
- On refusal stdout stays empty: `/sdd-done` and other callers parse stdout as the JSON report.
- Exit code 2, the same code argparse uses for a bad invocation.

---

## Implementation Blueprint

### Steps (in order)
1. Add `import sys` below `import subprocess` — *why*: `main()` writes the refusal to stderr.
2. Insert `IndexReadError` above `class CloseReport(BaseModel):` — *why*: it groups with the module's other
   classes, and it must exist before `_load_index()` and `main()` reference it.
3. Insert `_load_index()` directly above `def close_resolved_issues(` — *why*: one place converts every
   read/parse failure into the typed error.
4. Replace the inline `json.loads(...)` at line 182 with `_load_index(index_file)` and add a `Raises:` block to
   the docstring — *why*: library callers get one documented exception.
5. Wrap the call in `main()` in `try`/`except IndexReadError` — *why*: the CLI refuses cleanly with exit 2.
6. Update the module docstring's exit-code sentence — *why*: it documents the CLI contract.
7. Add the four tests, then run the Validation Commands and `ruff check --fix` on both files.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY) — import
```python
# occurrences: 1 (verified: grep -c 'import subprocess' close_resolved_issues.py)
# AFTER — insert below `import subprocess` (verified: close_resolved_issues.py:45)
import sys
```

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY) — `IndexReadError`
```python
# occurrences: 1 (verified: grep -c 'class CloseReport(BaseModel):' close_resolved_issues.py)
# BEFORE — insert above `class CloseReport(BaseModel):` (verified: close_resolved_issues.py:76), two blank lines around it
class IndexReadError(ValueError):
    """The ``--index`` file is missing, unreadable, not JSON, or not a JSON object."""

    def __init__(self, path: Path, reason: str) -> None:
        """Record the index path and the reason it could not be read.

        Args:
            path: The index file the helper tried to read.
            reason: One-line description of the failure.
        """
        self.path = path
        self.reason = reason
        super().__init__(f"cannot read index {path}: {reason}")
```
**Why this shape**: spec §2 New Public Interfaces fixes the base class (`ValueError`, so existing
`except ValueError` callers keep working), the attributes and the message. `main()` prefixes the message with
`close_resolved_issues: ` — do not put that prefix in the exception itself.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY) — `_load_index`
```python
# occurrences: 1 (verified: grep -c 'def close_resolved_issues(' close_resolved_issues.py)
# BEFORE — insert above `def close_resolved_issues(` (verified: close_resolved_issues.py:155)
def _load_index(index_file: Path) -> dict:
    """Read and parse a per-spec or brief index.

    Args:
        index_file: The index file to read.

    Returns:
        The parsed index object.

    Raises:
        IndexReadError: The file is missing or unreadable, is not UTF-8 JSON, or is not a JSON object.
    """
    try:
        text = index_file.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise IndexReadError(index_file, str(exc)) from exc
    except OSError as exc:
        raise IndexReadError(index_file, exc.strerror or str(exc)) from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IndexReadError(index_file, str(exc)) from exc
    if not isinstance(data, dict):
        raise IndexReadError(index_file, f"expected a JSON object, got {type(data).__name__}")
    return data
```
**Why this shape**: spec §3 Module 1. `exc.strerror` gives the short OS reason ("No such file or directory")
without repeating the path, which the message already carries.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY) — use it
```python
# occurrences: 1 (verified: grep -c 'index = json.loads(index_file.read_text(encoding="utf-8"))' close_resolved_issues.py)
# REPLACE line 182 `    index = json.loads(index_file.read_text(encoding="utf-8"))` with:
    index = _load_index(index_file)

# occurrences: 1 (verified: grep -c '        The per-issue report.' close_resolved_issues.py)
# AFTER — insert below `        The per-issue report.` (verified: close_resolved_issues.py:179), blank line first
    Raises:
        IndexReadError: The index file is missing, unreadable, not JSON, or not a JSON object.
```

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY) — `main()`
```python
# occurrences: 1 (verified: grep -c '    report = close_resolved_issues(' close_resolved_issues.py)
# REPLACE lines 264-273 (from `    report = close_resolved_issues(` through `    return 0`) with:
    try:
        report = close_resolved_issues(
            worktree=args.worktree.resolve(),
            index_path=args.index,
            base=args.base,
            feature_id=args.feature_id,
            actor=args.actor,
            dry_run=args.dry_run,
        )
    except IndexReadError as exc:
        sys.stderr.write(f"close_resolved_issues: {exc}\n")
        return 2
    print(report.model_dump_json(indent=2))  # noqa: T201 — CLI output contract
    return 0
```
**Why**: spec §1 Goals — one stderr line, empty stdout, exit 2. Keep the `noqa: T201` comment verbatim.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY) — module docstring
```
# occurrences: 1 (verified: grep -c 'Prints a JSON report on stdout and exits 0 unless invoked wrongly; a ledger' close_resolved_issues.py)
# REPLACE the sentence at lines 34-37 with:
Prints a JSON report on stdout and exits 0. It exits 2, printing one line to
stderr and nothing to stdout, when invoked wrongly or when the index cannot be
read (missing, unreadable, not JSON, or not a JSON object). A ledger write
failure is reported per issue (``read-only`` when the shared ledger is not
writable), never raised — closing is bookkeeping and must not fail
``/sdd-done``.
```

### `tests/sdd_scripts/test_close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from scripts.sdd.close_resolved_issues import _task_file, close_resolved_issues, collect_links' test_close_resolved_issues.py)
# REPLACE line 11 with:
from scripts.sdd.close_resolved_issues import IndexReadError, _task_file, close_resolved_issues, collect_links, main

# APPEND at the end of the file:


def _run_main(worktree: Path, index: str) -> int:
    return main(["--worktree", str(worktree), "--index", index, "--base", "HEAD", "--dry-run"])


def test_main_refuses_missing_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = _run_main(tmp_path, "sdd/briefs/missing.index.json")
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.out == ""
    lines = captured.err.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("close_resolved_issues: cannot read index ")
    assert str(tmp_path.resolve() / "sdd/briefs/missing.index.json") in lines[0]


def test_main_refuses_malformed_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # FILL IN: write `{"tasks": [` to tmp_path / INDEX with _write(), run _run_main(tmp_path, INDEX), and assert
    # rc == 2, empty stdout, exactly one stderr line with the same prefix — bounded by spec §5 AC1


def test_main_refuses_non_object_index(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # FILL IN: write `[]` to tmp_path / INDEX, run _run_main, assert rc == 2, empty stdout, and that the stderr
    # line contains "expected a JSON object, got list" — bounded by spec §5 AC2


def test_close_resolved_issues_raises_index_read_error(tmp_path: Path) -> None:
    # FILL IN: call close_resolved_issues(worktree=tmp_path, index_path=Path("sdd/missing.json"), base="HEAD",
    # dry_run=True) under pytest.raises(IndexReadError); assert the error is a ValueError, its .path equals
    # tmp_path / "sdd/missing.json", and its __cause__ is a FileNotFoundError — bounded by spec §4
```
**Why**: spec §4. `INDEX` and `_write()` already exist at the top of the test file — reuse them. No test may
reach the ledger: the index is read before any ledger call, and every test passes `--dry-run` / `dry_run=True`.

### FILL IN checklist
- [ ] `test_main_refuses_malformed_index` body — bounded by spec §5 AC1
- [ ] `test_main_refuses_non_object_index` body — bounded by spec §5 AC2
- [ ] `test_close_resolved_issues_raises_index_read_error` body — bounded by spec §4

---

## Acceptance Criteria

- [ ] A missing index, and an index containing `{"tasks": [`, make `main()` return 2 with exactly one stderr
      line `close_resolved_issues: cannot read index <path>: <reason>` and empty stdout.
- [ ] An index whose top-level value is not a JSON object is refused the same way.
- [ ] Every pre-existing test in `tests/sdd_scripts/test_close_resolved_issues.py` passes unchanged.
- [ ] The four new tests pass; `packages/ai-parrot/tests/sdd/test_scripts_closeout_helpers.py` passes.
- [ ] `ruff check` is clean on both files.

---

## Validation Commands

> Run from the worktree root with `PYTHONPATH=packages/ai-parrot/src:.`.

- `pytest tests/sdd_scripts/test_close_resolved_issues.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_scripts_closeout_helpers.py -q`

---

## Test Specification

See the test file block in the Implementation Blueprint: the four tests from spec §4, appended to
`tests/sdd_scripts/test_close_resolved_issues.py`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-close-resolved-issues-fixes --feature-id FEAT-990`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/scripts-close-resolved-issues-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6215 scripts-close-resolved-issues-fixes verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6215
- Feature: scripts-close-resolved-issues-fixes
- Implementation SHA: 54e56ce5b2be1932a6167536980a68653f50a4c0
- Closed at (UTC): 2026-12-08T01:34:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 · Duration: 228.6s · Tokens: n/a (attempt 1 on kimi-k3 failed: model not found, 404) |
