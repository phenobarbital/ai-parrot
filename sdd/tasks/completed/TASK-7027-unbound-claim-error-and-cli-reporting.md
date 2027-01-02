# TASK-7027: UnboundClaimError and CLI claimed_unbound conflict reporting

**Feature**: FEAT-1111 — Unbound Claim Conflict Reporting
**Spec**: `sdd/specs/scripts-issue-claims-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:67c78430847b`

---

## Context

Spec §3 Module 1. When `claim_and_bind()` succeeds in claiming an open issue in the ledger (`LedgerService.claim()`)
but fails while reading the claim expectation or persisting its first binding file, it currently raises a bare
`RuntimeError("claim <id> exists but is unbound (revision <rev>): <exc>")`. Because that error lacks a conflict
marker and `_claim_action()` lets it fall through to `_exception_report()`, the CLI reports `"status": "invalid"`
with exit code `2` instead of a distinct conflict status with the revision (`issue:67c78430847b`).

---

## Scope

**Ladder**: R7 · reuses `claim_and_bind` (`packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:224`), `_claim_action` (`packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:886`) · est. 30 LOC

- Add `UnboundClaimError(RuntimeError)` in `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` storing
  `issue_id`, `revision`, and `detail` and formatting `"claim conflict: claim <issue_id> exists but is unbound (revision <revision or 'unknown'>): <detail>"`.
- Raise `UnboundClaimError` from `claim_and_bind()` when the post-claim expectation lookup or binding write fails.
- Catch `UnboundClaimError` in `_claim_action()` (`packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`),
  unlink the unused `--binding-file`, and return `{"action": "claim", "status": "claimed_unbound", "issue": exc.issue_id, "revision": exc.revision, "error": str(exc)}` with exit code `3`.
- Add unit tests in `packages/ai-parrot/tests/sdd/test_issue_claims.py` and
  `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` covering `UnboundClaimError`, `_claim_action`, and
  `_exception_report`.

**NOT in scope**: Workflow markdown files, packaged `_assets`, wiki pages, or automatic unclaiming/rollback.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` | MODIFY | Define `UnboundClaimError(RuntimeError)` and raise it from `claim_and_bind()` |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | Catch `UnboundClaimError` in `_claim_action()` and return `status: "claimed_unbound"` with revision and exit 3 |
| `packages/ai-parrot/tests/sdd/test_issue_claims.py` | MODIFY | Add regression tests for `UnboundClaimError` attributes, message, and `revision=None` fallback |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | MODIFY | Add CLI tests for `claimed_unbound` exit 3 report, file cleanup, and `_exception_report` classification |

---

## Codebase Contract (Anti-Hallucination)

Verified at `70d3118ea4`. Re-check anchors before editing.

### Verified Imports
```python
from parrot.sdd.scripts.issue_claims import claim_and_bind  # verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:224
from parrot.sdd.scripts.close_resolved_issues import _claim_action, _exception_report, main  # verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:886, :779, :1170
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py
async def claim_and_bind(  # line 224
    *, repo_root: Path, issue_id: str, actor: str, execution_key: str, supervisor_pid: int
) -> ClaimBinding | None: ...

# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
def _exception_report(action: str, exc: BaseException) -> tuple[dict, int]: ...  # line 779
def _claim_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]: ...  # line 886
```

### Does NOT Exist
- ~~`parrot.sdd.scripts.issue_claims.UnboundClaimError`~~ — does not exist yet; created by this task
- ~~`status == "claimed_unbound"`~~ — does not exist yet; returned by `_claim_action()` in this task
- ~~`LedgerService.unclaim()` rollback inside `claim_and_bind()`~~ — forbidden; leave the ledger claim intact for reviewed recovery

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_claims.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_close_resolved_issues.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py#claim_and_bind",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_claim_action",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#_exception_report"
  ]
}
```

---

## Implementation Notes

- `UnboundClaimError` MUST subclass `RuntimeError` so existing callers and `test_claim_and_bind_records_the_caller`
  (`pytest.raises(RuntimeError, match="unbound")`) remain fully compatible.
- Include `"claim conflict:"` in the message so `_exception_report()` classifies any uncaught `UnboundClaimError` as
  `("conflict", 3)`.
- In `_claim_action()`, place `except UnboundClaimError as exc:` BEFORE `except BaseException:` and call
  `path.unlink(missing_ok=True)` before returning `(report, 3)`.

---

## Implementation Blueprint

### Steps (in order)
1. Define `UnboundClaimError(RuntimeError)` right above `claim_and_bind()` in `issue_claims.py` and raise it at line 285 — *why*: preserves `RuntimeError` compatibility while exposing structured `issue_id`, `revision`, and `detail` plus a conflict marker for `_exception_report()`.
2. Update `_claim_action()` in `close_resolved_issues.py` to import and catch `UnboundClaimError`, unlink `path`, and return the `"claimed_unbound"` report with exit `3` — *why*: distinguishes a persisted-but-unbound claim from invalid input (`2`) and exposes `revision` directly in JSON.
3. Add unit tests in `test_issue_claims.py` and `test_close_resolved_issues.py` covering both known and `None` revision cases, file cleanup, and `_exception_report()` — *why*: proves AC1, AC2, and AC3 deterministically without touching the real ledger.

### `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'async def claim_and_bind(' packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py)
# BEFORE `async def claim_and_bind(` (verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:224)
class UnboundClaimError(RuntimeError):
    """Raised when ``claim_and_bind`` claimed an issue but failed to persist its first binding."""

    def __init__(self, *, issue_id: str, revision: str | None, detail: str) -> None:
        self.issue_id = issue_id
        self.revision = revision
        self.detail = detail
        super().__init__(
            f"claim conflict: claim {issue_id} exists but is unbound "
            f"(revision {revision or 'unknown'}): {detail}"
        )

# occurrences: 1 (verified: grep -Fc 'raise RuntimeError(f"claim {issue_id} exists but is unbound' packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py)
# REPLACE `raise RuntimeError(f"claim {issue_id} exists but is unbound (revision {revision or 'unknown'}): {exc}") from exc` (verified: issue_claims.py:285)
        raise UnboundClaimError(issue_id=issue_id, revision=revision, detail=str(exc)) from exc
```
**Why this shape**: Subclassing `RuntimeError` preserves backwards compatibility for existing callers while giving
`_claim_action()` typed fields (`issue_id`, `revision`, `detail`) and ensuring `_exception_report()` maps any direct
propagation to exit `3` via `"claim conflict:"`.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def _claim_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:' packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py)
# INSIDE `_claim_action` (verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:886)
    from parrot.sdd.scripts.issue_claims import UnboundClaimError, claim_and_bind
    # ... existing file reservation and dry-run logic unchanged ...
    # FILL IN: catch UnboundClaimError before `except BaseException:`, unlink `path` with missing_ok=True,
    # and return ({"action": "claim", "status": "claimed_unbound", "issue": exc.issue_id,
    # "revision": exc.revision, "error": str(exc)}, 3) — bounded by AC2
```
**Why this shape**: Intercepting `UnboundClaimError` inside `_claim_action()` emits a stable, machine-readable
`"claimed_unbound"` status and top-level `"revision"` field with exit `3` without altering any other action's report.

### `packages/ai-parrot/tests/sdd/test_issue_claims.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'async def test_claim_and_bind_records_the_caller(' packages/ai-parrot/tests/sdd/test_issue_claims.py)
# AFTER `test_claim_and_bind_records_the_caller` (verified: packages/ai-parrot/tests/sdd/test_issue_claims.py:180)
@pytest.mark.asyncio
async def test_claim_and_bind_raises_unbound_claim_error_with_revision(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """issue:67c78430847b: post-claim binding failure raises UnboundClaimError with structured revision."""
    # FILL IN: test write failure (known 12-hex revision) and read+history failure (revision is None),
    # asserting isinstance(err, UnboundClaimError), isinstance(err, RuntimeError),
    # err.issue_id, err.revision, err.detail, and "claim conflict:" in str(err) — bounded by AC1
```
**Why this shape**: Exercises both the normal revision-found path and the degraded `revision=None` history-failure
path against a real temporary `LedgerService`.

### `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def test_cli_claim_adopt_and_quarantine(' packages/ai-parrot/tests/sdd/test_close_resolved_issues.py)
# AFTER `test_cli_claim_adopt_and_quarantine` (verified: packages/ai-parrot/tests/sdd/test_close_resolved_issues.py:449)
def test_cli_claim_reports_claimed_unbound_conflict_with_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """issue:67c78430847b: CLI reports claimed_unbound (exit 3) with revision and removes binding file."""
    # FILL IN: force binding write failure and also history failure (revision=None), run main(["--action", "claim", ...]),
    # assert exit code == 3, report["status"] == "claimed_unbound", report["issue"] == issue,
    # report["revision"] == expected (or None), and not binding_file.exists() — bounded by AC2


def test_exception_report_classifies_unbound_claim_error_as_conflict() -> None:
    """issue:67c78430847b: fallback _exception_report classifies UnboundClaimError as conflict (exit 3)."""
    # FILL IN: assert closeout_cli._exception_report("claim", UnboundClaimError(...)) returns status "conflict" and code 3 — bounded by AC3
```
**Why this shape**: Directly pins both the `_claim_action()` JSON contract and the `_exception_report()` fallback.

### FILL IN checklist
- [ ] `close_resolved_issues.py::_claim_action` — catch `UnboundClaimError`, unlink `path`, return `claimed_unbound` / exit `3`; bounded by AC2
- [ ] `test_issue_claims.py::test_claim_and_bind_raises_unbound_claim_error_with_revision` — verify known and `None` revision cases; bounded by AC1
- [ ] `test_close_resolved_issues.py::test_cli_claim_reports_claimed_unbound_conflict_with_revision` — verify exit `3`, JSON fields, and file cleanup; bounded by AC2
- [ ] `test_close_resolved_issues.py::test_exception_report_classifies_unbound_claim_error_as_conflict` — verify `("conflict", 3)`; bounded by AC3

---

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC6

- [ ] `UnboundClaimError(RuntimeError)` is defined in `issue_claims.py` and raised on post-claim binding failure
- [ ] `--action claim` returns exit `3`, `"status": "claimed_unbound"`, `"issue"`, `"revision"`, and removes `--binding-file`
- [ ] `_exception_report()` classifies `UnboundClaimError` as `("conflict", 3)`
- [ ] All tests pass with worktree `PYTHONPATH=packages/ai-parrot/src`
- [ ] `ruff check` passes on all modified files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_issue_claims.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_close_resolved_issues.py -q`

---

## Test Specification

See the blueprint blocks above for `test_issue_claims.py` and `test_close_resolved_issues.py`.

---

## Agent Instructions

1. Work in the `FEAT-1111` worktree (`feat-FEAT-1111-scripts-issue-claims-fixes-2`). Read `sdd/specs/scripts-issue-claims-fixes-2.spec.md`.
2. Verify the Codebase Contract before editing, then implement the blueprint and complete every `FILL IN`.
3. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src` and `ruff check` on touched files.
4. Commit only the listed files, then close with `parrot sdd task close TASK-7027 scripts-issue-claims-fixes-2 verified`.

---

## Completion Note

- Task: TASK-7027
- Feature: scripts-issue-claims-fixes-2
- Implementation SHA: 1a716d7308cf73a8d2a0ce7b862f196567e002ee
- Closed at (UTC): 2027-01-01T02:39:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 197s · Tokens: n/a |
