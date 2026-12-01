# TASK-5799: LedgerService.audit() reports an invalid cursor instead of raising

**Feature**: FEAT-919 — ledger-service-fixes-2
**Spec**: `sdd/specs/ledger-service-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:9e0be4e742b2`

---

## Context

Spec §2 "Audit" / Module 1. `LedgerService.audit()` (`service.py:661`) calls `self.store.read_cursor()`, which since
FEAT-902 TASK-5713 raises `LedgerCursorInvalid` for a partial, non-integer or negative cursor or an empty event id.
`audit()` is the diagnostic an operator runs to see exactly that state, and today it crashes instead
(`wikitoolkit ledger audit`, `cli.py:4174`).

---

## Scope

- Catch `LedgerCursorInvalid` in `LedgerService.audit()`; log one warning; report `cursor_offset: 0`,
  `cursor_valid: False`, `cursor_error: str(exc)`, `cursor_lag_events: total_events`.
- On a valid cursor, add `cursor_valid: True` and `cursor_error: None`; everything else unchanged.
- `ledger_audit` (CLI) prints `Cursor: INVALID (<error>); the next locked sync rebuilds the index from the log`
  only when `cursor_valid` is false.
- Update the "Invalid cursor" bullet of `wiki/wiki/sqlite-ledger-concurrency.md` § Failure and recovery.
- Tests: partial cursor, valid cursor, CLI output.

**NOT in scope**: repairing the cursor from audit (audit stays read-only); the durable-append change (TASK-5800);
real database errors, which still propagate.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `audit()` catches `LedgerCursorInvalid` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `ledger_audit` prints an invalid cursor |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_cursor_consistency.py` | MODIFY | three audit tests |
| `wiki/wiki/sqlite-ledger-concurrency.md` | MODIFY | Invalid-cursor bullet names the audit report |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.store import LedgerCursorInvalid, LedgerStore  # verified: store.py:24, service.py:33 (LedgerStore only today)
from parrot.knowledge.wiki.ledger.service import LedgerService  # verified: cli.py:128
from parrot.knowledge.wiki.store import SQLitePragmaPolicy  # verified: test_ledger_cursor_consistency.py:15
from parrot.knowledge.wiki.cli import ledger  # verified: test_cli_ledger_outbox.py:12
from click.testing import CliRunner  # verified: test_cli_ledger_outbox.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
logger = logging.getLogger(__name__)  # module logger
class LedgerService:
    @classmethod
    def from_dir(cls, ledger_dir: Path, *, sqlite_policy: SQLitePragmaPolicy | None = None) -> "LedgerService":  # line 198
    async def open_issue(self, title: str, body: str, kind="bug", severity="minor", discovered_from="", about=None, actor="agent:sdd") -> str:  # line 256
    async def audit(self) -> dict[str, Any]:  # line 661; read_cursor at 663; lag formula at 668; return dict 681-690
def _scan_log_for_audit(log: LedgerLog, cursor_offset: int) -> tuple[dict[str, int], int, int, int]:  # line 90

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/store.py
class LedgerCursorInvalid(ValueError):  # line 24
class LedgerStore(SQLiteWikiStore):
    async def read_cursor(self) -> tuple[int, str | None]:  # line 79
    # ledger_transaction(name) async context manager yields an aiosqlite connection (used by test_sqlite_ledger_documentation.py:30)

# packages/ai-parrot/src/parrot/knowledge/wiki/cli.py
@ledger.command("audit")
@remote_cli.remote_aware(proxied=False)
def ledger_audit() -> None:  # line 4176; LedgerService.from_root() at 4178; Cursor offset echo at 4197
# remote_cli.remote_or_none is patched to local mode in tests (test_cli_ledger_outbox.py:18-20)
```

### Does NOT Exist
- ~~`LedgerService.audit()["cursor_valid"]`~~ / ~~`["cursor_error"]`~~ — this task creates them.
- ~~`LedgerStore.repair_cursor()`~~ — no repair API; audit stays read-only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_cursor_consistency.py", "action": "MODIFY"},
    {"path": "wiki/wiki/sqlite-ledger-concurrency.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.audit",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/store.py#LedgerCursorInvalid",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/store.py#LedgerStore.read_cursor",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#ledger_audit"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Tests use `LedgerService.from_dir(tmp_path / ".parrot" / "ledger", ...)` so `shared_root` is `tmp_path`;
  never the real `.parrot/ledger/`.
- Do not catch anything broader than `LedgerCursorInvalid` (real database errors must propagate).

---

## Implementation Blueprint

### Steps (in order)
1. Import `LedgerCursorInvalid` next to `LedgerStore` in `service.py`.
2. Wrap `read_cursor()` in `audit()` and add the two keys — *why*: spec §2 Audit.
3. Add the CLI line — *why*: operators read the CLI, not the dict.
4. Update the wiki bullet and add the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'offset, last_event_id = await self.store.read_cursor()' service.py)
# REPLACE the first two statements of audit() (service.py:663-668) with:
        cursor_valid = True
        cursor_error: str | None = None
        try:
            offset, last_event_id = await self.store.read_cursor()
        except LedgerCursorInvalid as exc:
            # issue:9e0be4e742b2 — audit is the diagnostic for exactly this state: report it, never raise.
            logger.warning("Ledger cursor is invalid (%s); the next locked sync rebuilds the index from the log.", exc)
            offset, last_event_id = 0, None
            cursor_valid, cursor_error = False, str(exc)

        event_counts, total_events, applied_count, log_size = await asyncio.to_thread(
            _scan_log_for_audit, self.log, offset
        )
        if not cursor_valid:
            lag = total_events
        else:
            lag = 0 if last_event_id is None and offset == 0 else max(0, total_events - applied_count)
# and in the returned dict, after "cursor_offset": offset,
            "cursor_valid": cursor_valid,
            "cursor_error": cursor_error,
```

### `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` (MODIFY)
```python
# occurrences: 1 — AFTER `    click.echo(f"Cursor offset: {audit['cursor_offset']}")` (cli.py:4197)
    if not audit.get("cursor_valid", True):
        click.echo(
            f"Cursor: INVALID ({audit.get('cursor_error')}); the next locked sync rebuilds the index from the log"
        )
```

### FILL IN checklist
- [ ] `audit()` docstring mentions the invalid-cursor report.
- [ ] Wiki bullet: "`LedgerService.audit()` / `wikitoolkit ledger audit` report it (`cursor_valid: false`, `cursor_error`)
      and count every event as lag; they never raise."

---

## Acceptance Criteria

- [ ] `audit()` on a ledger whose `ledger_state` holds only `cursor_offset` returns `cursor_valid: False`, a non-empty
      `cursor_error`, `cursor_lag_events == total_events`, and raises nothing.
- [ ] `wikitoolkit ledger audit` on such a ledger exits 0 and prints `Cursor: INVALID`.
- [ ] A synced ledger reports `cursor_valid: True`, `cursor_error: None`.
- [ ] `ruff check` passes on the changed Python files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_cursor_consistency.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_service_reads.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_ledger_cursor_consistency.py (append)
async def _service_with_one_issue(tmp_path: Path) -> LedgerService: ...  # from_dir(tmp_path / ".parrot" / "ledger") + open_issue

@pytest.mark.asyncio
async def test_audit_reports_partial_cursor(tmp_path: Path) -> None:
    """Only cursor_offset in ledger_state: audit reports it and never raises."""

@pytest.mark.asyncio
async def test_audit_reports_valid_cursor(tmp_path: Path) -> None:
    """A synced ledger reports cursor_valid True and no error."""

def test_ledger_audit_cli_prints_invalid_cursor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`ledger audit` exits 0 and prints the INVALID line (from_root patched to the temp ledger, local mode)."""
```

---

## Agent Instructions

Work in `feat-FEAT-919-ledger-service-fixes-2`. Verify the contract, implement, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot/src`, commit only the listed files, close with `scripts/sdd/close_task.sh`.

---

## Completion Note

**Completed by**: claude-code:sdd-fix (fork, actor agent:sdd-fix:41502959)
**Date**: 2026-12-01
**Notes**: `LedgerService.audit()` catches `LedgerCursorInvalid`, logs one warning and reports `cursor_valid: False`,
`cursor_error`, `cursor_offset: 0` and `cursor_lag_events == total_events`; a valid cursor adds `cursor_valid: True`,
`cursor_error: None`. `wikitoolkit ledger audit` prints `Cursor: INVALID (<error>); the next locked sync rebuilds the
index from the log` only for an invalid cursor. Wiki "Invalid cursor" bullet updated. Three tests added to
`test_ledger_cursor_consistency.py`; with the source change stashed, all three fail (mutation check), with it 7/7 pass,
and `test_ledger_service_reads.py` stays green (12 passed together). ruff clean; files were and stay black-clean.
Code commit `2d8c9f942c`.
**Deviations from spec**: none
