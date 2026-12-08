# TASK-6247: `close_resolved_issues` — refuse any undecodable index cleanly; keep the tail of Jira stderr

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6208
**Assigned-to**: unassigned

**Discovered-from**: `issue:9547ecaa0a80`
**Discovered-from**: `issue:ee9dd2728fbb`
**Discovered-from**: `issue:47a08ba78ca6`
**Discovered-from**: `issue:4b681e1c210c`

---

## Context

Two small findings against `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`, the script
behind `/sdd-done`'s issue closing. FEAT-986 extended it with `_reconcile_jira` (TASK-6208, spec Module 5), and
FEAT-990 (merged to `dev`, merged into this branch) added `_load_index`.

- `issue:47a08ba78ca6` (minor, found by FEAT-990's review): `_load_index` wraps `json.loads` in
  `except json.JSONDecodeError` only. Deeply nested input (`'[' * 100000`) raises `RecursionError`, and a
  5000-digit integer raises a plain `ValueError` (Python's int-digits limit). Both escape as a traceback with
  exit 1, where `main` should give its one-line refusal with exit 2.
- `issue:4b681e1c210c` (minor), the script half: `_reconcile_jira` keeps the FIRST 200 characters of the push's
  stderr. A Python traceback puts its cause on the LAST line, so the cause gets cut. (The CLI half is TASK-6246.)

---

## Scope

- `_load_index`: catch `(ValueError, RecursionError)` around `json.loads` (it covers `json.JSONDecodeError`,
  a `ValueError` subclass), re-raised as `IndexReadError` exactly as today.
- `_reconcile_jira`: keep the LAST 200 characters of the stripped stderr/stdout instead of the first 200.
- Tests for both.

**NOT in scope**: the "path containing a newline yields a two-line refusal" cosmetic edge mentioned in
`issue:47a08ba78ca6` (the issue's title and suggested fix do not cover it); `ledger show` / `ledger close` detail
truncation elsewhere in the file; `cli.py` (TASK-6246).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `_load_index` except tuple; `_reconcile_jira` stderr tail |
| `tests/sdd_scripts/test_close_resolved_issues.py` | MODIFY | tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# close_resolved_issues.py — already imported; add nothing
import json
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
class IndexReadError(ValueError):                    # line 81 — __init__(self, path: Path, reason: str)
def _reconcile_jira(worktree, closed, actor, ledger) -> tuple[dict | None, str]:   # line 179
    #   detail = (done.stderr or done.stdout or "no output").strip()[:200]        # line 202 (occurrences: 1)
def _load_index(index_file: Path) -> dict:           # line 208
    #   except json.JSONDecodeError as exc:          # line 228 (occurrences: 1)
def main(argv: list[str] | None = None) -> int:      # refuses an unreadable index with exit 2 + one stderr line

# tests/sdd_scripts/test_close_resolved_issues.py
def test_close_jira_failure_never_raises(worktree)               # line 202 — FakeLedger.jira_rc / jira_out
def test_main_refuses_malformed_index(tmp_path, capsys)          # line 356 — pattern: _write + _run_main, rc 2,
                                                                 #   one stderr line starting "close_resolved_issues: cannot read index "
```

### Does NOT Exist
- ~~`json.JSONDecodeError` catching `RecursionError`~~ — it does not; that is the bug.
- ~~`FakeLedger.jira_err`~~ — check the `FakeLedger` class in the test module for the attribute that feeds
  `stderr` before using one; add a keyword/attribute to the fake only if none exists.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_close_resolved_issues.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_load_index",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_reconcile_jira",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#IndexReadError"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Widen the `except` in `_load_index`, so every undecodable index takes `main`'s exit-2 refusal path.
2. Switch `_reconcile_jira` to the stderr tail, so `/sdd-done` shows the cause line of a traceback.
3. Add the tests.

### `close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF '    except json.JSONDecodeError as exc:')  line 228 — replace with:
    except (ValueError, RecursionError) as exc:  # JSONDecodeError, int-digits limit, deep nesting

# occurrences: 1 (verified: grep -cxF '            detail = (done.stderr or done.stdout or "no output").strip()[:200]')
# line 202 — replace with:
            detail = (done.stderr or done.stdout or "no output").strip()[-200:]
```

### FILL IN checklist
- [ ] tests only — the code change is the two lines above

---

## Acceptance Criteria

- [ ] `main` on an index file holding `'[' * 100000` returns 2 with exactly one stderr line starting
      `close_resolved_issues: cannot read index `, and so does an index holding `'1' + '0' * 5000`.
- [ ] When the Jira push fails with stderr longer than 200 characters, `report.jira_detail` is its last 200
      characters (the final traceback line included).
- [ ] Existing tests in the module still pass; `ruff check` clean on both files.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_close_resolved_issues.py -q`

---

## Test Specification

```python
# tests/sdd_scripts/test_close_resolved_issues.py — additions (bodies FILL IN, follow test_main_refuses_malformed_index)

def test_main_refuses_deeply_nested_index(tmp_path, capsys) -> None: ...

def test_main_refuses_oversized_integer_index(tmp_path, capsys) -> None: ...

def test_close_jira_detail_keeps_stderr_tail(worktree) -> None:
    """Failed push whose stderr is 'x' * 300 + 'RealCause: boom' → jira_detail ends with 'RealCause: boom'."""
```

---

## Agent Instructions

Standard SDD flow (see `sdd/templates/task.md` § Agent Instructions). Feature slug: `wikitoolkit-ledger-sync-jira`.
Run tests with `PYTHONPATH=packages/ai-parrot/src`.

---

## Completion Note


- Task: TASK-6247
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 199b76d9c905665960f312b33b2ec89bb629e6e8
- Closed at (UTC): 2026-12-08T15:55:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 105.2s · Tokens: 82344 in / 7701 out |
