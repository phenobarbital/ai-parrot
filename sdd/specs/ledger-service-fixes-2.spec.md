---
type: feature
base_branch: dev
feature_id: FEAT-919
projects: [ai-parrot]
tags: [ledger, sqlite, cancellation, ledger-fix]
discovered_from: issue:9e0be4e742b2
docs:
  policy: required
  pages:
    - wiki/wiki/sqlite-ledger-concurrency.md
  api_modules:
    - parrot.knowledge.wiki.ledger.log
    - parrot.knowledge.wiki.ledger.service
---

# Feature Specification: ledger audit reports an invalid cursor; every ledger append drains on cancellation

**Feature ID**: FEAT-919
**Date**: 2026-12-01
**Author**: Jesus Lara (via /sdd-fix, Claude Code)
**Status**: approved
**Target version**: next patch

---

## 1. Motivation & Business Requirements

### Problem Statement

Two open ledger issues against `LedgerService` (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`),
both found in the FEAT-902 review and drained by `/sdd-fix` as group `fixgroup:7500ca896ea4`:

- `issue:9e0be4e742b2` (major bug). `LedgerService.audit()` (`service.py:661`) calls `self.store.read_cursor()`
  (`service.py:663`). Since FEAT-902 TASK-5713, `LedgerStore.read_cursor_in()` raises `LedgerCursorInvalid`
  (`store.py:116-125`) for a partial, non-integer or negative cursor, or an empty event id. `audit()` does not
  catch it, so the one diagnostic an operator runs to see a broken cursor crashes with a traceback instead
  (`wikitoolkit ledger audit`, `cli.py:4174`). The sync path already treats an invalid cursor as "rebuild the
  projection from the log" (`index.py:354-391`); only the audit path fails.
- `issue:088575c249c4` (minor tech debt). `LedgerService.open_issue()` (`service.py:285`) and
  `LedgerService.acknowledge()` (`service.py:424`) append with `await asyncio.to_thread(self.log.append, event)`.
  So do `CoderFeedbackStore.record()`/`retract()` (`coder_feedback.py:112`, `:140`), `CoderReviewStore.record()`
  (`coder_reviews.py:97`) and `CoderSuspensionStore.record()` (`coder_suspensions.py:305`). Only claim, close and
  unclaim go through `LedgerIndex._append_durably()` (`index.py:506`, callers `:596`, `:643`, `:680`). A caller
  cancelled while one of the other appends is in flight gets `CancelledError` at once, while the worker thread is
  still writing and fsyncing the line. `wiki/wiki/sqlite-ledger-concurrency.md` § Guarantees "Cancellation" reads
  as a guarantee for every append.

Verified for this spec on 2026-12-01 against `origin/dev` `dbe7115f86`.

### Goals
- `LedgerService.audit()` never raises `LedgerCursorInvalid`. It reports the cursor state with two new keys,
  `cursor_valid: bool` and `cursor_error: str | None`, and `wikitoolkit ledger audit` prints an invalid cursor.
- Every ledger append in `LedgerService` and in the three coder stores drains a dispatched append and fsync
  before cancellation propagates, the same way claim, close and unclaim already do.
- The wiki page describes what is guaranteed, and for which operations.

### Non-Goals (explicitly out of scope)
- Repairing an invalid cursor from `audit()`: audit stays read-only. The next locked sync already rebuilds.
- Running `_sync_best_effort()` after a cancelled `open_issue()`/`acknowledge()`: the event is durable in the log,
  and the next sync materializes it (the documented replay path).
- `close_task.py:152`'s synchronous `LedgerLog.append` (no event loop, nothing to cancel) and
  `shared_log.py:245`'s `append_line` import path (runs under its own lock; out of the issue's scope).
- Any change to `LedgerLog.append()` itself, the cursor format, or the SQLite schema.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:bd430b6db293a57adb5b4a2efccffb5b20b5fd99cdf740854410763078f3ad2e evaluation_digest=sha256:de7474b22b23d6e4fd39e51ed6c23061e8dbc7109dded18e08222b008fd9469b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Audit (issue:9e0be4e742b2).** `audit()` wraps `self.store.read_cursor()` in
`try/except LedgerCursorInvalid as exc`. On an invalid cursor it logs one warning, reports
`cursor_offset: 0`, `cursor_valid: False`, `cursor_error: str(exc)`, and sets `cursor_lag_events` to
`total_events`: the next locked sync rebuilds the whole projection from the log, so every event is pending.
On a valid cursor it reports `cursor_valid: True`, `cursor_error: None`, and everything else is unchanged.
`ledger_audit` in `cli.py` prints one extra line, only when the cursor is invalid:
`Cursor: INVALID (<error>); the next locked sync rebuilds the index from the log`.
Real database errors still propagate, as the wiki page documents.

**Durable appends (issue:088575c249c4).** The body of `LedgerIndex._append_durably()` moves, unchanged, into
a module-level coroutine `append_durably(log, event)` in `parrot/knowledge/wiki/ledger/log.py`, next to
`LedgerLog`. `LedgerIndex._append_durably(event)` becomes a one-line delegate (same signature, same behaviour;
existing tests monkeypatch it). The six other append sites call `await append_durably(self.log, event)` instead of
`await asyncio.to_thread(self.log.append, event)`. The wiki page names the function and lists every operation that
uses it.

### Component Diagram
```
LedgerService.open_issue / acknowledge ─┐
CoderFeedbackStore.record / retract ────┤
CoderReviewStore.record ────────────────┼──→ log.append_durably(log, event) ──→ LedgerLog.append (thread)
CoderSuspensionStore.record ────────────┤
LedgerIndex._append_durably (claim/close/unclaim) ┘
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `LedgerStore.read_cursor()` | uses, unchanged | raises `LedgerCursorInvalid` (`store.py:79`, `:116-125`) |
| `LedgerIndex._append_durably()` | modifies (delegates) | `index.py:506-536` |
| `LedgerLog.append()` | uses, unchanged | `log.py:49` |
| `wikitoolkit ledger audit` | modifies (one line) | `cli.py:4174-4201` |

### Data Models
None. `audit()` returns a plain dict; two keys are added.

### New Public Interfaces
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py
async def append_durably(log: LedgerLog, event: LedgerEvent) -> tuple[str, int]:
    """Append ``event`` off-thread; if the caller is cancelled after dispatch, drain the append before re-raising."""
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: audit reports an invalid cursor | yes | keys, values and CLI line fixed in §2 | — |
| M2: one durable append helper | yes | function name, module, signature and call sites fixed in §2 | — |

### Module 1: audit reports an invalid cursor (issue:9e0be4e742b2)
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`, `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`
- **Responsibility**: `audit()` returns `cursor_valid`/`cursor_error` and never raises `LedgerCursorInvalid`; the CLI shows it.
- **Depends on**: nothing new.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py  (modifies service.py:661)
  async def audit(self) -> dict[str, Any]:
      """Return log size, per-kind event counts, cursor state and lag, broken edges, and SQLite settings.

      An invalid persisted cursor is reported (``cursor_valid: False``, ``cursor_error``), never raised.
      """
  ```

### Module 2: one durable append helper (issue:088575c249c4)
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py`, `index.py`, `service.py`,
  `coder_feedback.py`, `coder_reviews.py`, `coder_suspensions.py`, `wiki/wiki/sqlite-ledger-concurrency.md`
- **Responsibility**: every ledger append made from async code drains on cancellation; the doc says so precisely.
- **Depends on**: Module 1 (same file, `service.py`).
- **Interface Skeleton**: `append_durably(log, event)` in §2 New Public Interfaces;
  `LedgerIndex._append_durably(self, event) -> tuple[str, int]` keeps its signature (`index.py:506`).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_audit_reports_partial_cursor` | M1 | only `cursor_offset` in `ledger_state` → no raise; `cursor_valid` False, `cursor_error` set, lag = total events |
| `test_audit_reports_valid_cursor` | M1 | a synced ledger → `cursor_valid` True, `cursor_error` None |
| `test_ledger_audit_cli_prints_invalid_cursor` | M1 | `wikitoolkit ledger audit` on a partial cursor exits 0 and prints the INVALID line |
| `test_open_issue_drains_append_before_cancellation` | M2 | gated append: the cancelled `open_issue` stays pending until the append finishes, then raises `CancelledError`; the event is in the log |
| `test_acknowledge_drains_append_before_cancellation` | M2 | same for `acknowledge` |
| `test_coder_feedback_record_drains_append_before_cancellation` | M2 | same for `CoderFeedbackStore.record` |
| `test_no_ledger_module_appends_without_drain` | M2 | no ledger module except `log.py` calls `asyncio.to_thread(self.log.append` |
| `test_cancellation_guarantee_names_every_durable_append` | M2 | the wiki page names `append_durably` and the operations that use it |

### Integration Tests
| Test | Description |
|---|---|
| existing `test_ledger_append_cancellation.py` | claim/close/unclaim drain semantics stay green through the delegate |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_cursor_consistency.py
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_append_cancellation.py
- packages/ai-parrot/tests/knowledge/wiki/test_sqlite_ledger_documentation.py
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_service_reads.py
markers: none

### Test Data / Fixtures

Temporary ledgers only: `LedgerService.from_dir(tmp_path / "ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1))`,
as `test_ledger_append_cancellation.py` already does. Never the real `.parrot/ledger/`.

---

## 5. Acceptance Criteria

- [ ] `LedgerService.audit()` on a ledger whose `ledger_state` holds only `cursor_offset` returns
      `cursor_valid: False` and a non-empty `cursor_error`, and raises nothing.
- [ ] `wikitoolkit ledger audit` on such a ledger exits 0 and prints `Cursor: INVALID`.
- [ ] `grep -n "to_thread(self.log.append" packages/ai-parrot/src/parrot/knowledge/wiki/ledger/*.py` finds nothing.
- [ ] A cancelled `open_issue`, `acknowledge` or `CoderFeedbackStore.record` raises `CancelledError` only after its
      append finished, and the event is in `events.jsonl`.
- [ ] Every test in the Validation Contract passes from the worktree with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `wiki/wiki/sqlite-ledger-concurrency.md` names `append_durably` and lists the operations it covers;
      `parrot sdd techwiki check` raises nothing new for that page.
- [ ] `ruff check` passes on every changed Python file.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.store import LedgerCursorInvalid, LedgerStore  # verified: index.py:32, store.py:24
from parrot.knowledge.wiki.ledger.log import LedgerLog  # verified: service.py:32, coder_feedback.py:17
from parrot.knowledge.wiki.ledger.events import LedgerEvent  # verified: log.py:7
from parrot.knowledge.wiki.ledger.service import LedgerService  # verified: test_ledger_append_cancellation.py:13
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedback, CoderFeedbackStore  # verified: tests/memory/dynamics/test_feedback.py:12
from parrot.knowledge.wiki.store import SQLitePragmaPolicy  # verified: test_ledger_append_cancellation.py:14
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py
class LedgerLog:  # line 38
    def __init__(self, path: str) -> None:  # line 41 (self.path)
    def append(self, event: LedgerEvent) -> tuple[str, int]:  # line 49 (blocking: open/write/fsync)

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py
class LedgerIndex:
    async def _append_durably(self, event: LedgerEvent) -> tuple[str, int]:  # line 506 (body 520-536)

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/store.py
class LedgerCursorInvalid(ValueError):  # line 24
class LedgerStore(SQLiteWikiStore):
    async def read_cursor(self) -> tuple[int, str | None]:  # line 79

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
class LedgerService:
    @classmethod
    def from_dir(cls, ledger_dir: Path, *, sqlite_policy: SQLitePragmaPolicy | None = None) -> "LedgerService":  # line 198
    async def open_issue(self, title, body, kind="bug", severity="minor", discovered_from="", about=None, actor="agent:sdd") -> str:  # line 256
    async def acknowledge(self, issue_id: str, reason: str, actor: str) -> bool:  # line 406 (human: actors only)
    async def audit(self) -> dict[str, Any]:  # line 661

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py
class CoderFeedbackStore:  # line 81
    def __init__(self, log: LedgerLog) -> None:  # line 88
    async def record(self, feedback: CoderFeedback) -> CoderFeedbackReceipt:  # line 97
    async def retract(self, feedback_id: str, reason: str, actor: str) -> bool:  # line 115
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `append_durably()` | `LedgerLog.append()` | `asyncio.to_thread` inside a shielded task | `index.py:520` |
| `LedgerIndex._append_durably()` | `append_durably(self.log, event)` | delegate | `index.py:506` |
| `ledger_audit` (CLI) | `LedgerService.audit()` | `_run(service.audit())` | `cli.py:4179` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.knowledge.wiki.ledger.log.append_durably`~~ — created by this feature (Module 2).
- ~~`LedgerService.audit()["cursor_valid"]`~~ / ~~`["cursor_error"]`~~ — created by this feature (Module 1).
- ~~`LedgerStore.repair_cursor()`~~ — no repair API exists; audit stays read-only.
- ~~`fakeredis`~~, a live ledger fixture — tests use `tmp_path` ledgers only.

### Edit Sites (Blueprint Anchors)
Verified against: `dbe7115f86`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `        offset, last_event_id = await self.store.read_cursor()` | `service.py:663` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `        await asyncio.to_thread(self.log.append, event)` | `service.py:285`, `:424` | 2 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `    click.echo(f"Cursor offset: {audit['cursor_offset']}")` | `cli.py:4197` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py` | MODIFY | `class LedgerLog:` | `log.py:38` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | MODIFY | `    async def _append_durably(self, event: LedgerEvent) -> tuple[str, int]:` | `index.py:506` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_feedback.py` | MODIFY | `        await asyncio.to_thread(self.log.append, event)` | `coder_feedback.py:112`, `:140` | 2 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_reviews.py` | MODIFY | `        await asyncio.to_thread(self.log.append, event)` | `coder_reviews.py:97` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_suspensions.py` | MODIFY | `        await asyncio.to_thread(self.log.append, event)` | `coder_suspensions.py:305` | 1 |
| `wiki/wiki/sqlite-ledger-concurrency.md` | MODIFY | `- \`LedgerIndex._append_durably(event)\` is internal (not public API). Claim, close and unclaim use it.` | `:29` | 1 |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_cursor_consistency.py` | MODIFY | (append tests) | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_append_cancellation.py` | MODIFY | (append tests) | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_sqlite_ledger_documentation.py` | MODIFY | (append test) | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Move `_append_durably`'s body verbatim; keep the docstring's cancellation contract.
- `self.logger`-style module logger (`logger = logging.getLogger(__name__)` already exists in `service.py`).
- Tests copy the gated-append pattern of `test_cancel_keeps_writer_until_append_settles`.

### Known Risks / Gotchas
- The ledger is live infrastructure for every session. Tests must use `tmp_path` ledgers only.
- `coder_feedback.py` imports `LedgerService` from `service.py`; importing `append_durably` from `log.py`
  adds no cycle (`log.py` imports only `events.py`).
- Another `/sdd-fix` fork (group `fixgroup:9e05eea07395`) may touch `CoderFeedbackStore.context()` in the same
  file; this feature only changes the two append lines, so a merge is mechanical.
- A cancelled append can delay cancellation by the duration of the fsync, by design (already documented).

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:bd430b6db293a57adb5b4a2efccffb5b20b5fd99cdf740854410763078f3ad2e evaluation_digest=sha256:de7474b22b23d6e4fd39e51ed6c23061e8dbc7109dded18e08222b008fd9469b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/432c5dff-096a-481c-b277-79dd00c875a9/scratchpad/clone-ledger-service-fixes-2/sdd/specs/ledger-service-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: cancellation, ledger, ledger-fix, sqlite
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "cancellation",
      "ledger",
      "ledger-fix",
      "sqlite"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/432c5dff-096a-481c-b277-79dd00c875a9/scratchpad/clone-ledger-service-fixes-2/sdd/specs/ledger-service-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:de7474b22b23d6e4fd39e51ed6c23061e8dbc7109dded18e08222b008fd9469b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:bd430b6db293a57adb5b4a2efccffb5b20b5fd99cdf740854410763078f3ad2e",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Reuse FEAT-902 (`wiki-ledger-sqlite-hardening`, the plan's "open" parent)? — No. All seven of its tasks are
      `done`/`done-with-issues` and its PR #2163 is merged; its per-spec index only lacks `completed_at`. Adding tasks
      to a shipped feature would reopen it, so `/sdd-fix` minted FEAT-919. — *Owner: /sdd-fix*
- [x] Code fix or doc scoping for `issue:088575c249c4`? — Code fix (the issue's preferred option), and the page is
      updated to match. — *Owner: /sdd-fix*

---

## 9. Design Research Cross-Check

> Status: skipped (ledger-fix spec authored from two verified issues; no exploration document).

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/wiki/sqlite-ledger-concurrency.md` — update: `append_durably` in Public API; the Cancellation guarantee
    lists every operation that uses it; audit reports an invalid cursor (Failure and recovery).
- **API modules**:
  - `parrot.knowledge.wiki.ledger.log`
  - `parrot.knowledge.wiki.ledger.service`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara (via /sdd-fix) | Initial spec from `issue:9e0be4e742b2` and `issue:088575c249c4` |
