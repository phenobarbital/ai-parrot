# TASK-6202: `issue.linked` event — payload, reducer, writer and row key

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. The ledger declares an `issue.linked` event kind that nothing writes or reduces. This task gives
it a payload model, a reducer and a service writer, and shows the link on issue rows. Every later task of the
feature stores or reads the Jira mapping through this.

---

## Scope

**Ladder**: R7 · reuses `"issue.linked"` kind (`ledger/events.py:14`), `append_durably` + `_sync_best_effort` as in `LedgerService.acknowledge` (`ledger/service.py:484`) · est. 60 LOC

- Add `IssueLinkedPayload` to `events.py`.
- Add `LedgerIndex._apply_issue_linked` and dispatch `issue.linked` to it from `apply_event`.
- Add `LedgerService.link_issue`.
- Make `_issue_dict` expose the link as `jira`, **only when the issue is linked**.
- Write `test_ledger_issue_linked.py`.

**NOT in scope**: any Jira call, the `jira_export` module (TASK-6204…6206), the CLI (TASK-6207), changes to
`close_issue`, `shared_log.py`, `log.py` or `store.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | MODIFY | `IssueLinkedPayload` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | MODIFY | reducer + dispatch branch |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `link_issue`, `jira` key in `_issue_dict` |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_issue_linked.py` | CREATE | unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any, Final, Literal            # already imported — verified: ledger/events.py:4
from pydantic import BaseModel, Field             # already imported — verified: ledger/events.py:5
from parrot.knowledge.wiki.ledger.events import LedgerEvent          # verified: ledger/events.py:107
from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably  # verified: ledger/service.py:34, ledger/index.py:30
from parrot.knowledge.wiki.ledger.shared_log import is_shareable     # verified: ledger/shared_log.py:73
# test fixture imports — verified: packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py:11-15
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy
```
(`ledger/…` = `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/…`.)

### Existing Signatures to Use
```python
# ledger/events.py
class IssueClosedPayload(BaseModel):            # line 69 (3 fields, ends line 72)
class InsightRecordedPayload(BaseModel):        # line 75 — the new payload goes right above it
class LedgerEvent(BaseModel):                   # line 107; fields event_id, kind, subject, actor, ts, payload

# ledger/index.py
from parrot.knowledge.wiki.ledger.events import (   # lines 22-29: IssueAcknowledgedPayload, IssueClaimedPayload,
    ...                                             #   IssueClosedPayload, IssueOpenedPayload, IssueUnclaimedPayload, LedgerEvent
)
class LedgerIndex:                              # line 138
    async def apply_event(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:   # line 155
        # last branch: `elif event.kind == "issue.unclaimed":` (172) / `await self._apply_issue_unclaimed(event, conn)` (173)
    async def _read_issue(self, conn, issue_id: str) -> dict[str, Any] | None:               # line 178
    async def _write_issue(self, conn, issue_id: str, state: dict[str, Any], actor: str, ts: str) -> None:  # line 186
    async def _apply_issue_unclaimed(self, event: LedgerEvent, conn) -> None:                # line 284 (ends 297)
    # line 299-301: the comment banner "# ---…" / "    # Cursor / replay" / "# ---…"

# ledger/service.py
from parrot.knowledge.wiki.ledger.events import (   # lines 24-31: IssueKind, IssueSeverity, IssueOpenedPayload,
    ...                                             #   LedgerEvent, SEVERITY_ORDER, compute_issue_id
)
def _issue_dict(issue_id: str, state: dict[str, Any]) -> dict[str, Any]:   # line 139; `return {` at 141, last key
                                                                           #   `"resolved_by": state.get("resolved_by"),` at 153, `}` at 154
class LedgerService:                             # line 157
    async def _sync_best_effort(self) -> None:   # line 228
    async def open_issue(self, title: str, body: str, kind="bug", severity="minor",
                         discovered_from: str = "", about: list[str] | None = None) -> str:  # line 263 (returns issue id)
    async def list_issues(self, statuses=("open", "claimed"), *, kind=None, severity=None, about_prefix=None) -> list[dict]:  # line 381
    async def get_issue(self, issue_id: str) -> dict[str, Any] | None:   # line 427
    async def acknowledge(self, issue_id: str, reason: str, actor: str) -> bool:   # line 484
        # event = LedgerEvent(kind=..., subject=issue_id, actor=actor, payload={...})
        # await append_durably(self.log, event); await self._sync_best_effort(); return True
    async def _issue_state(self, issue_id: str) -> dict[str, Any] | None:   # line 506 (None when no page)
    async def close_issue(self, issue_id: str, reason: str, actor: str, resolved_by=None, force=False) -> bool:  # line 513
    async def unclaim(self, issue_id: str, reason: str, actor: str, force: bool = False) -> bool:   # line 519 (ends 521)
    async def get_context(self, file_paths: list[str], max_tokens: int = 3000) -> str:              # line 523
```

### Does NOT Exist
- ~~`IssueLinkedPayload`~~, ~~`LedgerIndex._apply_issue_linked`~~, ~~`LedgerService.link_issue`~~ — created here.
- ~~`state["jira"]`~~ — the state key is `external`; `jira` is only the public row key.
- ~~`LedgerIndex.link_issue`~~ — do not add an index-level transaction method; the writer lives on the service.
- ~~a `feature_id` key in the issue state~~ — it exists only on `list_issues` rows.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_issue_linked.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py#IssueClosedPayload",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py#LedgerEvent",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex.apply_event",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex._apply_issue_unclaimed",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#_issue_dict",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.acknowledge",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.unclaim"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The reducer is pure: it reads and writes the issue page only. No network, no log append.
- `_issue_dict` must return exactly today's 12 keys for an unlinked issue —
  `test_ledger_export_snapshot.py` pins that key set and `sdd/ledger/issues.jsonl` must not churn.
- The payload holds keys only. No URL, host or credential field.
- Tests are `async def` with no marker (the package uses pytest-asyncio auto mode, as `test_ledger_list_issues.py` does).

### References in Codebase
- `ledger/index.py:284` `_apply_issue_unclaimed` — reducer shape to copy.
- `ledger/service.py:484` `acknowledge` — writer shape to copy.

---

## Implementation Blueprint

### Steps (in order)
1. Add the payload model — *why*: the reducer and the writer both validate against it.
2. Add the reducer and its dispatch branch — *why*: replay must rebuild links from the log alone (AC5).
3. Add `link_issue` and the conditional `jira` key — *why*: the exporter writes and reads the link through the service.
4. Write the tests, then run the three validation commands — *why*: the snapshot and listing tests prove unlinked rows did not change.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class InsightRecordedPayload(BaseModel):' events.py)
# BEFORE — insert above `class InsightRecordedPayload(BaseModel):` (verified: events.py:75), keeping two blank lines around
class IssueLinkedPayload(BaseModel):
    """Link a ledger issue to its external tracker ticket (FEAT-986).

    Carries ticket keys only. Never put a URL, a host or a credential here: the event
    is committed to the shared log.
    """

    system: Literal["jira"] = "jira"
    key: str = Field(description="External ticket key, e.g. NAV-1234")
    parent_key: str | None = Field(default=None, description="Parent (Epic) key")
    group: str = Field(description="Feature group: FEAT-<NNN> or 'unassigned'")
    done: bool = Field(default=False, description="True once the ticket was finished in the tracker")
```
**Why**: field names are fixed by spec §2 Data Models; `Literal` and `Field` are already imported.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` (MODIFY)
```python
# 1) import — add `IssueLinkedPayload,` to the events import block (lines 22-29), after `IssueClosedPayload,`

# 2) occurrences: 1 (verified: grep -c 'await self._apply_issue_unclaimed(event, conn)' index.py)
# AFTER — insert below `            await self._apply_issue_unclaimed(event, conn)` (verified: index.py:173)
        elif event.kind == "issue.linked":
            await self._apply_issue_linked(event, conn)

# 3) occurrences: 1 (verified: grep -c '    # Cursor / replay' index.py)
# BEFORE — insert above the 3-line comment banner whose middle line is `    # Cursor / replay`
#          (verified: index.py:300; the banner starts at 299), i.e. right after `_apply_issue_unclaimed`
    async def _apply_issue_linked(self, event: LedgerEvent, conn: "aiosqlite.Connection") -> None:
        """Store the external-tracker link on the issue state under ``external`` (FEAT-986).

        Pure: no I/O besides the page write. The issue ``status`` never changes.
        A missing page is a no-op; the first link in log order wins; a later event
        with the same key only merges ``done`` and fills a null ``parent_key``.
        """
        payload = IssueLinkedPayload(**event.payload)
        state = await self._read_issue(conn, event.subject)
        if state is None:
            return
        current = state.get("external")
        if not current:
            state["external"] = payload.model_dump()
        elif current.get("key") == payload.key:
            # FILL IN: merge into `current` — done = current done OR payload.done; parent_key stays
            #          unless the stored one is None (then take payload.parent_key). Bounded by spec rule R-c.
            state["external"] = current
        else:
            return  # R-d: a different key never replaces the first link
        await self._write_issue(conn, event.subject, state, event.actor, event.ts)
```
**Why**: the first-link-wins rule is what makes a duplicate link from a second machine harmless; do not log or
raise in the reducer.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` (MODIFY)
```python
# 1) import — add `IssueLinkedPayload,` to the events import block (lines 24-31), after `IssueKind,`

# 2) _issue_dict (line 139): `    return {` occurs 6 times in the file — the one to change is the FIRST,
#    at line 141, inside `_issue_dict`. Change `return {` to `row: dict[str, Any] = {`, keep the 12 keys
#    untouched, and after the closing `}` (line 154) add:
    link = state.get("external")
    if link:
        row["jira"] = dict(link)
    return row
#    Also extend the docstring: "... plus ``jira`` (the external link) only when the issue is linked."

# 3) occurrences: 1 (verified: grep -c '    async def get_context(' service.py)
# BEFORE — insert above `    async def get_context(` (verified: service.py:523), i.e. right after `unclaim`
    async def link_issue(self, issue_id: str, link: IssueLinkedPayload, actor: str) -> bool:
        """Record ``issue.linked`` for an existing issue (FEAT-986).

        Args:
            issue_id: Canonical issue id, e.g. ``issue:3f8a1c9e0b12``.
            link: The external-tracker link to record.
            actor: Actor writing the link, e.g. ``agent:ledger-jira``.

        Returns:
            ``True`` when the event was appended; ``False``, appending nothing, when the issue does not exist.
        """
        await self._sync_best_effort()
        if await self._issue_state(issue_id) is None:
            logger.warning("Refusing issue.linked for unknown issue %s", issue_id)
            return False
        event = LedgerEvent(kind="issue.linked", subject=issue_id, actor=actor, payload=link.model_dump())
        await append_durably(self.log, event)
        await self._sync_best_effort()
        return True
```
**Why**: same append-then-sync shape as `acknowledge`; the sync before the existence check lets a just-opened
issue be linked. `logger` is the module logger `service.py` already uses.

### `packages/ai-parrot/tests/knowledge/wiki/test_ledger_issue_linked.py` (CREATE)
See `## Test Specification` — the scaffold there is the starting file.

### FILL IN checklist
- [ ] `index.py::_apply_issue_linked` — same-key merge; bounded by spec rule R-c
- [ ] `test_ledger_issue_linked.py` — the seven test bodies; bounded by spec §4 rows for M1

---

## Acceptance Criteria

- [ ] `link_issue` appends one `issue.linked` event through `append_durably` and the issue row then has `jira` (AC3, AC4)
- [ ] An unlinked issue row has exactly the previous 12 keys (AC4)
- [ ] Same-key event merges `done`; different-key event is ignored; status never changes (AC5)
- [ ] `LedgerService.rebuild`-style replay (`service.index.rebuild()`) reproduces the link (AC5)
- [ ] `ruff check` clean on the four files
- [ ] All validation commands pass

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_issue_linked.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_export_snapshot.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py -q`

---

## Test Specification

```python
"""FEAT-986: the issue.linked event — reducer, writer and row exposure."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload, LedgerEvent
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.shared_log import is_shareable
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy


@pytest.fixture
def service(tmp_path: Path) -> LedgerService:
    """A LedgerService over an isolated temporary ledger root (same as test_ledger_list_issues.py)."""
    ledger_dir = tmp_path / ".parrot" / "ledger"
    ledger_dir.mkdir(parents=True)
    store = LedgerStore(
        ledger_dir / "ledger.db", wiki_name="ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0)
    )
    log = LedgerLog(str(ledger_dir / "events.jsonl"))
    return LedgerService(LedgerIndex(store, log), store, log, tmp_path)


LINK = IssueLinkedPayload(key="NAV-10", parent_key="NAV-1", group="FEAT-900")


async def test_issue_linked_sets_external(service: LedgerService) -> None:
    issue_id = await service.open_issue("T", "b", "bug", "minor", "spec:FEAT-900", ["sym:a.py#f"])
    assert await service.link_issue(issue_id, LINK, "agent:test")
    row = await service.get_issue(issue_id)
    assert row["jira"] == LINK.model_dump()


async def test_unlinked_row_has_no_jira_key(service: LedgerService) -> None: ...        # FILL IN
async def test_issue_linked_same_key_merges_done(service: LedgerService) -> None: ...   # FILL IN
async def test_issue_linked_other_key_ignored(service: LedgerService) -> None: ...      # FILL IN
async def test_issue_linked_keeps_status(service: LedgerService) -> None: ...           # FILL IN: link a closed issue
async def test_link_issue_unknown_issue(service: LedgerService) -> None: ...            # FILL IN: False, log unchanged
async def test_link_event_is_shareable() -> None: ...                                   # FILL IN: is_shareable(LedgerEvent(kind="issue.linked", ...))
async def test_rebuild_reproduces_link(service: LedgerService) -> None: ...             # FILL IN: await service.index.rebuild()
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug wikitoolkit-ledger-sync-jira --feature-id FEAT-986`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix them with `PYTHONPATH=packages/ai-parrot/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6202 wikitoolkit-ledger-sync-jira verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6202
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 80e70ec9c542d6667a9628ce39d5436dd65d3ed3
- Closed at (UTC): 2026-12-08T01:31:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 2 (1 = kimi-k3, nova 404 model not found) · Duration: 233.0s · Tokens: see seat roll-up |
