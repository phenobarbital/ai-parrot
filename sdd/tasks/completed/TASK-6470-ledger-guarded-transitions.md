# TASK-6470: Atomic lifecycle guards and live/delivery replay parity

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6467
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M3. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R7 · reuses Transactional close/unclaim at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:593`; no lifecycle expectation API (Does NOT Exist N3, query: `rg -g '*.py' -e lifecycle_event_id -e apply_guarded_resolution -e IssueExpectation packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) · serves G4, AC8–AC11 · est. 180 LOC for M3 (shared across its subtasks).

- Track the event ID only when opened/claimed/unclaimed/closed/superseded actually changes lifecycle state.
- Add optional all-or-none operation_id/expected payload metadata while keeping historical unguarded events readable.
- Implement exact expectation comparison and idempotent results inside the existing ledger transaction, including strict legacy revision reconstruction.
- Enforce the same guards in delivery replay and conflict detection; redundancy filtering must not conceal guarded conflicts.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/tests/knowledge/wiki/test_guarded_issue_resolution.py` | CREATE | Declared implementation/test starting point |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
from typing import Literal
from parrot.knowledge.wiki.ledger.resolution_models import IssueExpectation, GuardedMutationResult
from pathlib import Path
import pytest
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.events import LedgerEvent

# Additional blueprint/test imports (new modules come from this task or its named dependencies):
from parrot.knowledge.wiki.ledger.resolution_models import IssueExpectation
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:70
class IssueClosedPayload(BaseModel):

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:49
class IssueUnclaimedPayload(BaseModel):

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:118
class LedgerEvent(BaseModel):

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:139
class LedgerIndex:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:380
    async def _sync_locked(self, conn: "aiosqlite.Connection") -> tuple[int, int, str | None]:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:512
    async def _append_durably(self, event: LedgerEvent) -> tuple[str, int]:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:593
    async def close_issue(
        self, issue_id: str, actor: str, reason: str, resolved_by: str | None = None, force: bool = False
    ) -> bool:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:195
class LedgerService:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:101
def find_transition_conflicts(
    remote: Sequence[LedgerEvent], new: Sequence[LedgerEvent]
) -> list[LedgerDeliveryConflict]:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:136
def drop_redundant_closes(remote: Sequence[LedgerEvent], plan: MergePlan) -> MergePlan:

# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:178
def _apply(state: dict[str, dict[str, Any]], event: LedgerEvent) -> None:
```

### Does NOT Exist

- N3: lifecycle_event_id, issue_expectation and apply_guarded_resolution do not exist at the base.
- The global replay cursor is not an issue revision; no timestamp substitute or whole-ledger rebuild is authorized for missing per-issue history.
- Manual unguarded APIs remain existing APIs; do not make automated callers use their force parameter.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_guarded_issue_resolution.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py#IssueClosedPayload",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py#IssueUnclaimedPayload",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py#LedgerEvent",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex.compact",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex._sync_locked",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex._append_durably",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py#LedgerIndex.close_issue",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#find_transition_conflicts",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#drop_redundant_closes",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#_apply"
  ]
}
```

## Implementation Notes

Include `LedgerIndex.compact` (index.py:681) in the materialization review. Its explicit field list
must preserve the effective lifecycle ID and applied operation marker for terminal issues. Test compaction
between append and retry. A matching operation must still return `already_applied` with its original
event ID and evidence. A different terminal operation remains `already_terminal`.

**Jira group intents (FEAT-1081).** `integration.py` now also stages Jira intents (`_stage_group_intents`, `_retry_deferred`) and dispatches them after publication, and `IssueOpenedPayload` has `jira_auto_eligible`. Preserve that behaviour: only conflict detection, redundancy filtering and `_apply` change here. A guarded conflict must be found before anything is staged or published. Line numbers moved; locate the anchors by text.

Consumes IssueExpectation and GuardedMutationResult from TASK-6467 (packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py); modifies ledger files disjoint from storage and planning.



Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Extend payload validation and effective lifecycle reduction — ineffective claims must not invalidate ownership expectations.
2. Add strict expectation and guarded write methods — state checks and append must be atomic.
3. Update scratch/delivery replay and redundancy filtering together — a separate reducer cannot ignore the new guards.
4. Exercise real temporary ledger transactions and fake remote logs — cover replay after a durable append and both ABA variants.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `class IssueClosedPayload(BaseModel):` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:70)
from parrot.knowledge.wiki.ledger.resolution_models import IssueExpectation

# Add to BOTH existing IssueClosedPayload and IssueUnclaimedPayload:
    operation_id: str | None = None
    expected: IssueExpectation | None = None
    # FILL IN: validate all-or-none pair and canonical operation identity; AC10–AC11.
# Keep existing fields and legacy payload behavior intact.
```

**Why**: Optional paired fields preserve historical compatibility while allowing replay to reject a stale automated operation.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `class LedgerIndex:` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:139)
from typing import Literal
from parrot.knowledge.wiki.ledger.resolution_models import IssueExpectation, GuardedMutationResult
# Add methods inside the existing LedgerIndex class.
    async def issue_expectation(self, issue_id: str) -> IssueExpectation:
        """Strictly sync and expose the last effective lifecycle revision; unknown history is an error."""
        # FILL IN: materialized revision or strict issue-local effective replay; AC8–AC11.
        raise NotImplementedError
    async def apply_guarded_resolution(
        self, issue_id: str, *, expected: IssueExpectation, operation_id: str,
        action: Literal["close", "unclaim"], actor: str, reason: str, resolved_by: str | None = None,
    ) -> GuardedMutationResult:
        """Compare/apply atomically; preserve terminal evidence and deduplicate exact retries."""
        # FILL IN: sync/check/append/reduce in one ledger_transaction, no force; AC8–AC11.
        raise NotImplementedError
```

**Why**: The expectation and append must share the same transaction; an earlier read followed by a separate close permits reassignment races.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `class LedgerService:` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:195)
from typing import Literal
from parrot.knowledge.wiki.ledger.resolution_models import IssueExpectation, GuardedMutationResult
# Add the same signatures to LedgerService; delegate to self.index.
    async def issue_expectation(self, issue_id: str) -> IssueExpectation:
        """Strictly sync and expose the last effective lifecycle revision; unknown history is an error."""
        # FILL IN: await self.index.issue_expectation(issue_id); preserve strict errors; AC8–AC11.
        raise NotImplementedError
    async def apply_guarded_resolution(
        self, issue_id: str, *, expected: IssueExpectation, operation_id: str,
        action: Literal["close", "unclaim"], actor: str, reason: str, resolved_by: str | None = None,
    ) -> GuardedMutationResult:
        """Compare/apply atomically; preserve terminal evidence and deduplicate exact retries."""
        # FILL IN: await self.index.apply_guarded_resolution with every argument unchanged; AC8–AC11.
        raise NotImplementedError
```

**Why**: Expose guarded semantics through the service without a second implementation or best-effort fallback.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `def find_transition_conflicts(` (verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:101)
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:101
def find_transition_conflicts(
    remote: Sequence[LedgerEvent], new: Sequence[LedgerEvent]
) -> list[LedgerDeliveryConflict]:
    # FILL IN: compare lifecycle expectations in replay before publication; AC11.
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:136
def drop_redundant_closes(remote: Sequence[LedgerEvent], plan: MergePlan) -> MergePlan:
    # FILL IN: preserve guarded conflicts; recognize only the exact already-applied operation; AC10–AC11.
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:178
def _apply(state: dict[str, dict[str, Any]], event: LedgerEvent) -> None:
    # FILL IN: mirror effective lifecycle IDs and guarded transition rules; AC8–AC11.
```

**Why**: A remote stale operation must fail before publication, not disappear as an ordinary redundant terminal event.

### `packages/ai-parrot/tests/knowledge/wiki/test_guarded_issue_resolution.py` (CREATE)

```python
"""FEAT-1031 regression coverage using temporary state only."""
from pathlib import Path
import pytest
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.events import LedgerEvent

class TestGuardedResolution:
    """Exercise the acceptance boundaries owned by this task."""
    @pytest.mark.asyncio
    async def test_reassignment_and_aba(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """reclaim by either the same or another actor rejects a stale expected revision"""
        # FILL IN: construct controlled inputs and assert reclaim by either the same or another actor rejects a stale expected revision
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_append_crash_and_terminal(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """retry after append creates no duplicate effective event and preserves other terminal evidence"""
        # FILL IN: construct controlled inputs and assert retry after append creates no duplicate effective event and preserves other terminal evidence
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_legacy_and_delivery(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """legacy rows reconstruct effective revisions and conflicting guarded delivery remains visible"""
        # FILL IN: construct controlled inputs and assert legacy rows reconstruct effective revisions and conflicting guarded delivery remains visible
        raise NotImplementedError
```

**Why**: Test both the successful path and rejected transitions; use synthetic IDs and temporary repositories so no live claim is touched.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/knowledge/wiki/test_guarded_issue_resolution.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

## Acceptance Criteria

Covers: AC8, AC9, AC10, AC11

- [ ] AC8–AC11: stale expectations append nothing, including same-actor ABA; Jira links/acknowledgements do not advance lifecycle.
- [ ] Exact retries return already_applied; unrelated terminal results remain already_terminal with original evidence.
- [ ] Legacy effective history is derived strictly under transaction; unavailable history yields unknown_revision.
- [ ] Closed and unclaimed payloads reject half-specified guards; old payloads keep their historical semantics.
- [ ] Delivery refuses a guarded mismatch even when the ordinary redundancy filter would drop a terminal event.
- [ ] Compaction before retry preserves the event ID, original resolution and operation identity without appending again.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/test_guarded_issue_resolution.py packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py -q`

## Test Specification

Use the test scaffolds in the per-file blueprint. Complete the assertions and fixtures; test rejection and crash/race cases alongside success. The feature contract is cached once in the per-spec index; do not substitute the entire feature suite for this task's targeted commands. No production issue, active process or real provider request may be used as a fixture.

## Agent Instructions

1. Provision/reuse the feature worktree with `parrot sdd worktree ensure --slug ledger-issue-closure-reliability --feature-id FEAT-1031`; implement there.
2. Read the spec and verify dependencies are done in `sdd/tasks/index/ledger-issue-closure-reliability.json`.
3. Recheck the contract and attachment anchors before edits; stop on drift rather than inventing an API.
4. Implement only declared files, complete the bounded blueprint gaps, and run the Validation Commands.
5. Commit scoped implementation and finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; never manually stamp done or move this file.
6. Report pending host actions; no worker-side ledger publication or merge confirmation.

## Completion Note

- Task: TASK-6470
- Feature: ledger-issue-closure-reliability
- Implementation SHA: 8ba73c1cb0e706cf89181b312782cc62d48650cb
- Closed at (UTC): 2026-12-30T00:33:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deferred | issue:3875526a4528 (minor, mixed-version writers) |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 477s · Tokens: 180457 total |
