# TASK-6770: Publish first-group intents with ledger deliveries

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6768, TASK-6769
**Assigned-to**: unassigned

## Context

At each fresh destination attempt read complete archive and live history. Replay prior opening membership including terminal, archived and unmarked openings. Resolve task/review/spec ownership using enrich_issue_listing and the destination ownership map. Distinguish unassigned from unresolved historic ownership; defer affected decisions if history is incomplete.

## Scope

**Ladder**: | M2: Ledger integration | R7 | MergePlan at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:38`. Does NOT Exist: first-group eligibility in the shared delivery plan (query: `rg -n 'jira_auto_create' packages/ai-parrot/src/parrot/knowledge/wiki/ledger`) | G2, G3, AC3–AC5 | eligibility flag and batch integration | ~75 |

TASK-6768 supplies dispatch and the shared intent/receipt format; TASK-6769 supplies opening events with origin-time eligibility

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` | MODIFY | Publish first-group intents with ledger deliveries |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from collections.abc import Sequence
from pathlib import Path
from parrot.knowledge.wiki.ledger.events import LedgerEvent
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing
from parrot.sdd.jira_auto import dispatch
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:387` — `async def _attempt(self, batch: LedgerBatch, attempt: int) -> LedgerDeliveryReport | None:` (LedgerIntegrator._attempt).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:58` — `def read_logical_log(repo_root: Path) -> list[tuple[bytes, LedgerEvent]]:` (read_logical_log).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py:37` — `def enrich_issue_listing(` (enrich_issue_listing).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:328` — `def _task_feature_ids_sync(self, task_ids: Collection[str]) -> dict[str, str]:` (LedgerService._task_feature_ids_sync).

### Does NOT Exist

LedgerIntegrator._stage_group_intents on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#LedgerIntegrator._attempt",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#read_logical_log",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/listing.py#enrich_issue_listing",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py#LedgerService._task_feature_ids_sync"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. At each fresh destination attempt read complete archive and live history. Replay prior opening membership including terminal, archived and unmarked openings. Resolve task/review/spec ownership using enrich_issue_listing and the destination ownership map. Distinguish unassigned from unresolved historic ownership; defer affected decisions if history is incomplete.
2. Apply accepted new openings in delivery order, reserving first membership even for an ineligible opening. Ignore duplicates, later members and reopenings. For a first eligible named group produce one group intent for the source FEAT ID with the originating event locator. Recompute from the fetched head after a rejected push.
3. Include only exact generated intent paths alongside existing ALLOWLIST entries in staging and post-commit path/hash checks. Preserve clean-tree, base-parent and remote-content verification. Account for replay and previously published pending intents.
4. After verified publication and independently of outbox acknowledgement, dispatch pending eligible intents on the shared destination ref. Isolate Jira failure so verified ledger delivery and acknowledgement remain successful. Perform blocking history/filesystem work off the event loop.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` (MODIFY)

Anchor (1 occurrence): async def _attempt(self, batch: LedgerBatch, attempt: int) -> LedgerDeliveryReport | None:

```python
def _stage_group_intents(self, root: Path, prior: Sequence[LedgerEvent], added: Sequence[LedgerEvent]) -> list[Path]:
    """Stage eligible first group intents beside the shared log in the destination checkout."""
    # FILL IN: return only the derived intent paths from this fresh-base attempt.
```

### FILL IN checklist

- [ ] Three issues across two new groups create two intents in their qualifying commits and lead to exactly two Bugs. Archived groups, old delayed batches, unresolved ownership and rebuilds cannot create retrospective tickets.
- [ ] Concurrent shared deliveries recompute membership. A Jira outage leaves the ledger acknowledged and its intents recoverable.

## Acceptance Criteria

- [ ] Three issues across two new groups create two intents in their qualifying commits and lead to exactly two Bugs. Archived groups, old delayed batches, unresolved ownership and rebuilds cannot create retrospective tickets.
- [ ] Concurrent shared deliveries recompute membership. A Jira outage leaves the ledger acknowledged and its intents recoverable.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py::test_second_clone_does_not_duplicate -q`

## Test Specification

After verified publication and independently of outbox acknowledgement, dispatch pending eligible intents on the shared destination ref. Isolate Jira failure so verified ledger delivery and acknowledgement remain successful. Perform blocking history/filesystem work off the event loop.

## Completion Note


- Task: TASK-6770
- Feature: sdd-jira-auto-create
- Implementation SHA: f8d34e60c615d5206fb518035ca2904173ed3e81
- Closed at (UTC): 2026-12-23T01:23:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
