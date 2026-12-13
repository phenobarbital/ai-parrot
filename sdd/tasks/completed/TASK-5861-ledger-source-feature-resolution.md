# TASK-5861: Enrich service listings with bounded feature ownership lookup

**Feature**: FEAT-934 — Ledger Issue Group Visibility
**Spec**: `sdd/specs/featgroup-ledger-issue.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5860
**Assigned-to**: unassigned

## Context

Implement spec §3 M2. Display filters must not shrink the open pool used for group identity, and task/review provenance needs one best-effort shared-root ownership scan.

## Scope

- Preserve the public `list_issues` signature, filters, ordering and status defaults while adding listing-only metadata.
- Read one synchronized issue snapshot, identify task IDs needed by display-eligible rows, enrich the full snapshot, then return the filtered/sorted selection.
- Add private `_task_feature_ids_sync`, invoked through `asyncio.to_thread` at most once and only when needed.
- Validate JSON shapes and TASK/FEAT IDs; tolerate missing/unreadable/malformed indexes; omit ambiguous owners and bound warning output.
- Extend the existing isolated service tests and keep existing ready-work assertions.

**NOT in scope**: modifying `_issue_dict`, other public row shapes, persisted data, planner rules, renderer or CLI.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | One-snapshot metadata and task ownership lookup |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py` | MODIFY | Service, filtering, provenance and read-bound tests |

## Codebase Contract (Anti-Hallucination)

Reverified on 2026-12-02 against `b902eb1cf35f4fc93c3051bd958a191b90e8ac4d`. Existing anchors and counts were
checked from source; predecessor-created imports are explicitly labeled below.

### Verified Imports

```python
from __future__ import annotations
import asyncio
import json
import re
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
import pytest
from parrot.knowledge.wiki.ledger.events import IssueKind, IssueSeverity, SEVERITY_ORDER
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:23
from parrot.knowledge.wiki.ledger.service import LedgerService
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:150
from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:230
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing
# Dependency contract: TASK-5860 creates this import; verify after it lands.
```

### Existing Signatures to Use

- `LedgerService.list_issues(self, statuses: Sequence[str] = ("open", "claimed"), *, kind: IssueKind | None = None, severity: IssueSeverity | None = None, about_prefix: str | None = None) -> list[dict[str, Any]]`: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:313`.
- `_all_issues(self) -> list[tuple[str, dict[str, Any]]]` is async at :240; `_issue_dict(issue_id: str, state: dict[str, Any]) -> dict[str, Any]` is at :132.
- `_feature_task_ids(self, feature_id: str) -> list[str]` at :509 shows index-level `feature_id` and `tasks[].id`; do not call it once per feature or issue.
- Existing off-thread I/O pattern is at service.py:545; module-level `logger` is at :41.
- `async _sync_best_effort(self) -> None` is at service.py:221; preserve it unchanged. Test lifecycle calls use existing `open_issue` (:256), `claim` (:393), `close_issue` (:435), `unclaim` (:441), `ready_work` (:289) and `get_issue` (:349), matching the existing fixture tests and spec lifecycle regressions.
- `service(tmp_path: Path) -> LedgerService` at `packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py:17` is the fixture to extend. Its baseline `test_ready_work_unchanged` is at :63.
- M1's `enrich_issue_listing(rows, *, task_features) -> list[dict[str, Any]]` is a predecessor-created contract, not yet present at authoring.

### Does NOT Exist

A current _task_feature_ids_sync helper; persistent group fields; ownership inferred from resolved_by, titles or about files.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService._sync_best_effort",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.open_issue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.claim",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.close_issue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.unclaim",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.ready_work",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.get_issue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService.list_issues",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService._all_issues",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#_issue_dict",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService._feature_task_ids",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#plan_fix_batch",
    "sym:packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py#service"
  ]
}
```

## Implementation Notes

- Follow spec §2 and the task's acceptance criteria; preserve the fixed signatures and file ownership.
- Use only existing dependencies. Python changes use strict type hints, Google-style docstrings, black and ruff.
- Blueprint gaps are planning instructions only: remove every FILL IN and unimplemented stub from completed files.
- Parallelism: Consumes enrich_issue_listing created by TASK-5860 in ledger/listing.py. Owns only service.py and test_ledger_list_issues.py; task-index reads are off-thread and read-only.
- No Delegation Contract is emitted: implementation and test bodies remain bounded blueprint work for the normal implementer.
- Keep validation logs in `artifacts/logs/FEAT-934/TASK-5861/`; do not commit logs.

## Implementation Blueprint

### Steps (in order)

1. Materialize the full snapshot once and select visible task provenance without dropping hidden group members — because filtering must not rename groups.
2. Scan shared-root task indexes once in the new sync helper, off-thread — because source lookup must not block async callers or perform per-issue scans.
3. Enrich the full snapshot, then apply existing filters/sort — because new fields must not change existing list semantics.
4. Add isolated service tests including conflicting ownership and bounded reads — because malformed repository metadata must not hide valid ledger issues.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` (MODIFY)

```python
# Add import alongside existing ledger imports:
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing
# Add standard-library re if used; asyncio/json/Collection/Sequence/Any already exist.
# REPLACE method at anchor: "    async def list_issues("
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:313; occurrences: 1 (grep -c -F).
    async def list_issues(
        self,
        statuses: Sequence[str] = ("open", "claimed"),
        *,
        kind: IssueKind | None = None,
        severity: IssueSeverity | None = None,
        about_prefix: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return filtered issue rows with group and source feature identifiers."""
        await self._sync_best_effort()
        # FILL IN: one _all_issues read, existing filters, requested task IDs,
        # one optional to_thread lookup, full-snapshot enrichment and sort; AC1–AC4.
        raise NotImplementedError

# INSERT private helper immediately before list_issues in the same class.
    def _task_feature_ids_sync(self, task_ids: Collection[str]) -> dict[str, str]:
        """Resolve requested task IDs to unambiguous shared-root feature owners."""
        # FILL IN: one scan, strict shapes/IDs, conflicting-owner removal,
        # I/O/JSON/encoding tolerance and bounded warnings; AC3–AC5.
        raise NotImplementedError
```

**Why**: Use the verified list_issues attachment point. Do not copy these stubs into unrelated methods or change shared projections.

### `packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py` (MODIFY)

```python
# Add json, Any and AsyncMock imports from Verified Imports as needed.
# Preserve existing tests and fixture; APPEND after existing test body.
# Anchor: "async def test_ready_work_unchanged(service: LedgerService) -> None:"
# verified: packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py:63; occurrences: 1 (grep -c -F).

async def test_group_ids_survive_display_filters(service: LedgerService) -> None:
    """Keep full open-pool IDs when kind/severity/about filters hide members."""
    # FILL IN: seed a mixed transitive group and compare all filtered results.
    raise NotImplementedError

async def test_feature_ownership_and_statuses(service: LedgerService) -> None:
    """Resolve spec/task/review provenance while excluding non-open group members."""
    # FILL IN: temporary indexes, all statuses, ready/get_issue shape checks.
    raise NotImplementedError

async def test_bad_or_ambiguous_feature_indexes(
    service: LedgerService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep listing available for malformed/unreadable and conflicting ownership."""
    # FILL IN: invalid shapes, JSON/encoding/OSError, distinct/same-feature duplicates.
    raise NotImplementedError

async def test_listing_read_bounds(
    service: LedgerService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read one snapshot and skip or perform exactly one ownership scan."""
    # FILL IN: AsyncMock spies; hidden task rows must not trigger ownership lookup.
    raise NotImplementedError
```

**Why**: Extend the real temporary service fixture rather than testing only a mocked row dictionary.

### FILL IN checklist

- [ ] Preserved filters and single-snapshot flow (AC1–AC2).
- [ ] Ownership lookup, failure tolerance and bounded logging (AC3–AC5).
- [ ] Service tests for membership transitions and projection compatibility (AC6).

## Acceptance Criteria

- [ ] AC1: One synchronization/read sequence provides all returned rows and open-pool group identity.
- [ ] AC2: Kind/severity/about/status filters and severity ordering retain existing behavior; filtered views keep canonical full-pool IDs.
- [ ] AC3: Direct spec provenance needs no index; displayed task/review rows resolve by unique index-level feature_id.
- [ ] AC4: Task-index I/O runs off-thread at most once, skips when unnecessary, and uses shared_root.
- [ ] AC5: Missing, unreadable, invalid-encoding/JSON/shape indexes and conflicting owners cannot fail listing; ambiguous or unknown features are null.
- [ ] AC6: Non-open groups are null; ready_work/get_issue/export shape contracts remain unchanged; service tests, black and ruff pass.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_list_issues.py -q`

## Test Specification

Preserve all original tests. Add mixed kind/severity bridge-member filtering, all status cases, task/review/direct provenance, completed-feature sources, absent index directories, invalid JSON/encoding/shapes, simulated OSError, and two-index ownership conflicts versus same-feature duplicates. Spy on _all_issues and the new helper to verify one snapshot and zero/one scan; ensure task references in hidden rows do not trigger a scan. Compare a fresh ready-work plan after claim/release/close.



## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug featgroup-ledger-issue --feature-id FEAT-934`; do not implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/featgroup-ledger-issue.json`.
3. Reverify existing anchors and predecessor-created imports before editing. Report scope/contract drift before expanding files.
4. Implement only declared targets from the blueprints; preserve unrelated changes.
5. Activate the shared environment and set `PYTHONPATH=packages/ai-parrot/src` when testing from a worktree so imports resolve to that branch.
6. Run the Validation Commands and the task's additional content/asset checks; apply black and ruff to changed Python files.
7. Commit only task implementation files. Complete via `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
8. Let finalization own the Completion Note and active-to-completed move; inspect and commit the resulting SDD state. Never manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5861
- Feature: featgroup-ledger-issue
- Implementation SHA: 8300ebec3749518aadd3457812c7b15aa19c3afd
- Closed at (UTC): 2026-12-02T14:16:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 306.7s · Tokens: n/a |
