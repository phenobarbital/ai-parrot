# TASK-5800: Route every async ledger append through one durable-append helper

**Feature**: FEAT-919 — ledger-service-fixes-2
**Spec**: `sdd/specs/ledger-service-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5799
**Assigned-to**: unassigned
**Discovered-from**: `issue:088575c249c4`

---

## Context

Spec §2 "Durable appends" / Module 2. Only claim, close and unclaim append through
`LedgerIndex._append_durably()` (`index.py:506`), which drains a dispatched append and fsync before cancellation
propagates. `LedgerService.open_issue()` (`service.py:285`), `LedgerService.acknowledge()` (`service.py:424`),
`CoderFeedbackStore.record()`/`retract()` (`coder_feedback.py:112`, `:140`), `CoderReviewStore.record()`
(`coder_reviews.py:97`) and `CoderSuspensionStore.record()` (`coder_suspensions.py:305`) still call
`await asyncio.to_thread(self.log.append, event)`, so a cancelled caller sees `CancelledError` while its line is
still being written. The wiki page's Cancellation guarantee reads as general.

---

## Scope

- Add `async def append_durably(log: LedgerLog, event: LedgerEvent) -> tuple[str, int]` at the end of
  `ledger/log.py`, with the body of `LedgerIndex._append_durably` moved verbatim (`self.log` → `log`).
- Make `LedgerIndex._append_durably(event)` a one-line delegate (signature unchanged).
- Replace the six `await asyncio.to_thread(self.log.append, event)` calls with `await append_durably(self.log, event)`.
- Update `wiki/wiki/sqlite-ledger-concurrency.md`: the FEAT-902 symbol bullet (`:29`) and the Cancellation
  guarantee name `append_durably` and every operation that uses it, and what is outside it.
- Tests: three drain-on-cancel tests (open_issue, acknowledge, CoderFeedbackStore.record), one source guard,
  one docs content test.

**NOT in scope**: `close_task.py`'s synchronous append; `shared_log.py`'s `append_line` import; running
`_sync_best_effort()` after a cancelled open/acknowledge; any change to `LedgerLog.append()`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py` | MODIFY | add `append_durably()` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | MODIFY | `_append_durably` delegates |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | open_issue / acknowledge use it |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` | MODIFY | record / retract use it |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py` | MODIFY | record uses it |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_suspensions.py` | MODIFY | record uses it |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_append_cancellation.py` | MODIFY | drain tests + source guard |
| `packages/ai-parrot/tests/knowledge/wiki/test_sqlite_ledger_documentation.py` | MODIFY | docs content test |
| `wiki/wiki/sqlite-ledger-concurrency.md` | MODIFY | guarantee scoped and complete |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.log import LedgerLog  # verified: index.py:31, service.py:32, coder_feedback.py:17, coder_reviews.py:15, coder_suspensions.py:33
from parrot.knowledge.wiki.ledger.events import LedgerEvent  # verified: log.py:7
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback, CoderFeedbackStore  # verified: tests/memory/dynamics/test_feedback.py:12
from parrot.knowledge.wiki.ledger.service import LedgerService  # verified: test_ledger_append_cancellation.py:13
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py  (imports asyncio at line 1)
class LedgerLog:  # line 38
    def append(self, event: LedgerEvent) -> tuple[str, int]:  # line 49

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py
class LedgerIndex:
    async def _append_durably(self, event: LedgerEvent) -> tuple[str, int]:  # line 506; body 520-536

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
class LedgerService:
    async def open_issue(...) -> str:  # line 256; append at 285
    async def acknowledge(self, issue_id: str, reason: str, actor: str) -> bool:  # line 406; append at 424; human: only

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py
class CoderFeedbackStore:
    def __init__(self, log: LedgerLog) -> None:  # line 88
    async def record(self, feedback: CoderFeedback) -> CoderFeedbackReceipt:  # line 97; append at 112
    async def retract(self, feedback_id: str, reason: str, actor: str) -> bool:  # line 115; append at 140
# CoderFeedback fields used by tests/memory/dynamics/test_feedback.py:20-33 (task_id, attempt_uid, backend, model,
# source="code_review", pattern, files, defect, evidence, correction, verification)

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py
class CoderReviewStore:
    async def record(self, review: CoderReviewMeasurement) -> CoderFeedbackReceipt:  # line 84; append at 97

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_suspensions.py
class CoderSuspensionStore:
    async def record(self, suspension: SuspensionRecord) -> SuspensionReceipt:  # line 284; append at 305
```

### Does NOT Exist
- ~~`parrot.knowledge.wiki.ledger.log.append_durably`~~ — this task creates it.
- ~~`LedgerLog.append_async()`~~ — no async method on `LedgerLog`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_suspensions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_append_cancellation.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_sqlite_ledger_documentation.py", "action": "MODIFY"},
    {"path": "wiki/wiki/sqlite-ledger-concurrency.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py#LedgerLog.append",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex._append_durably",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.open_issue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.acknowledge",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#CoderFeedbackStore.record",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py#CoderFeedbackStore.retract",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py#CoderReviewStore.record",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_suspensions.py#CoderSuspensionStore.record"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Move the drain loop verbatim; existing `test_ledger_append_cancellation.py` tests (which monkeypatch
  `service.log.append` and `service.index._append_durably`) must stay green unchanged.
- `log.py` must not import `index.py` or `service.py` (no import cycle).
- Temporary ledgers only.

---

## Implementation Blueprint

### Steps (in order)
1. Append `append_durably()` to `log.py` — *why*: one seam that needs only a `LedgerLog`, usable by the coder stores.
2. Delegate `LedgerIndex._append_durably` and import the function in `index.py`.
3. Replace the six call sites and add the import in each module.
4. Update the wiki page and add the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py` (MODIFY)
```python
# AFTER the end of class LedgerLog (end of file)
async def append_durably(log: LedgerLog, event: LedgerEvent) -> tuple[str, int]:
    """Append ``event`` off-thread; drain a dispatched append and fsync before propagating cancellation.

    Args:
        log: The ledger log to append to.
        event: The event to durably append.

    Returns:
        The event id and informational byte offset returned by :meth:`LedgerLog.append`.

    Raises:
        asyncio.CancelledError: If the caller is cancelled after the append is dispatched. The append is
            still drained before cancellation is re-raised; a failed drain is chained as its cause.
    """
    append_task = asyncio.create_task(asyncio.to_thread(log.append, event))
    # FILL IN: the remainder of LedgerIndex._append_durably's body (index.py:521-536), verbatim
```

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` (MODIFY)
```python
# occurrences: 1 — the body of `async def _append_durably(self, event: LedgerEvent) -> tuple[str, int]:` (index.py:506)
        return await append_durably(self.log, event)
# and: from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably   (index.py:31)
```

### Call sites (MODIFY)
```python
# occurrences: service.py 2, coder_feedback.py 2, coder_reviews.py 1, coder_suspensions.py 1
# REPLACE `        await asyncio.to_thread(self.log.append, event)` with:
        await append_durably(self.log, event)
# and extend each module's `from parrot.knowledge.wiki.ledger.log import LedgerLog` with `, append_durably`
```

### FILL IN checklist
- [ ] `log.py::append_durably` — verbatim body; keep `raise cancellation from append_error` semantics.
- [ ] Wiki: `:29` bullet names `append_durably` (module function) and the internal delegate; Cancellation bullet lists
      `open_issue`, `acknowledge`, claim/close/unclaim, `CoderFeedbackStore` record/retract, `CoderReviewStore`,
      `CoderSuspensionStore`; states that a cancelled open/acknowledge skips its best-effort sync (next sync
      materializes the event) and that synchronous `close_task.py` appends and the shared-log `append_line` import are
      outside the guarantee.

---

## Acceptance Criteria

- [ ] `grep -n "to_thread(self.log.append" packages/ai-parrot/src/parrot/knowledge/wiki/ledger/*.py` finds nothing.
- [ ] A cancelled `open_issue`, `acknowledge` or `CoderFeedbackStore.record` stays pending until its gated append is
      released, then raises `CancelledError`, and the event is in `events.jsonl`.
- [ ] Existing `test_ledger_append_cancellation.py` tests pass unchanged.
- [ ] `ruff check` passes on the changed Python files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_append_cancellation.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_sqlite_ledger_documentation.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_service_reads.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_ledger_append_cancellation.py (append)
async def _cancel_during_gated_append(log: LedgerLog, monkeypatch: pytest.MonkeyPatch, operation) -> None:
    """Gate log.append, cancel the operation mid-append, assert it is still pending, release, expect CancelledError."""

@pytest.mark.asyncio
async def test_open_issue_drains_append_before_cancellation(service, monkeypatch) -> None: ...
@pytest.mark.asyncio
async def test_acknowledge_drains_append_before_cancellation(service, monkeypatch) -> None: ...
@pytest.mark.asyncio
async def test_coder_feedback_record_drains_append_before_cancellation(service, monkeypatch) -> None: ...
def test_no_ledger_module_appends_without_drain() -> None:
    """No ledger module except log.py calls asyncio.to_thread(self.log.append ...)."""

# packages/ai-parrot/tests/knowledge/wiki/test_sqlite_ledger_documentation.py (append)
def test_cancellation_guarantee_names_every_durable_append() -> None:
    """The Cancellation guarantee names append_durably and every operation that uses it."""
```

---

## Agent Instructions

Work in `feat-FEAT-919-ledger-service-fixes-2` after TASK-5799 is done. Implement, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot/src`, commit only the listed files, close with `scripts/sdd/close_task.sh`.

---

## Completion Note

**Completed by**: claude-code:sdd-fix (fork, actor agent:sdd-fix:41502959)
**Date**: 2026-12-01
**Notes**: `append_durably(log, event)` added at the end of `ledger/log.py` with `LedgerIndex._append_durably`'s drain
loop moved verbatim; `_append_durably` is now a one-line delegate (signature unchanged, existing monkeypatching tests
green). `LedgerService.open_issue`/`acknowledge`, `CoderFeedbackStore.record`/`retract`, `CoderReviewStore.record` and
`CoderSuspensionStore.record` call it; `grep to_thread(self.log.append` over the ledger package finds nothing. Wiki
page: the FEAT-902 symbol bullet and the Cancellation guarantee name `append_durably`, every covered operation, the
skipped best-effort sync after a cancelled open/acknowledge, and what is outside (sync `close_task.py`, shared-log
`append_line`). Five tests added (three gated drain-on-cancel tests, a source guard, a docs content test); with the
source and doc changes stashed all five fail (mutation check). Validation contract: 24 passed. Consumer sanity
(sdd_coder test_feedback/test_suspensions, memory/dynamics test_feedback/test_coder_evidence, ledger from_dir/bulk):
81 passed. ruff clean; black applied only to files that were black-clean (index.py and the docs test were not and
were left unformatted). Code commit `ddcc875a00`.
**Deviations from spec**: none
