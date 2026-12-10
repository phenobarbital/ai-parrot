# TASK-6254: Per-delivery sent-card records

**Feature**: FEAT-993 — Update Sent HITL Adaptive Cards in Teams
**Spec**: `sdd/specs/hitl-update-adaptive-cards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implement spec §3 Module 3 for FEAT-993. Per-delivery addressing prevents the latest recipient from overwriting every other card's identity while retaining compatibility with records already in Redis.

---

## Scope

**Ladder**: R6 · reuses `SentActivityStore` — verified: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:162` · serves G2, AC 3 · new code optional `delivery_id` / `question` arguments on `set` / `get` / `delete` · est. ~30 LOC

R6 applies to extending the existing production class: no new production module or dependency. The sole CREATE row is the test file explicitly required by spec §6. A read after deleting a delivery may still return the legacy fallback; test key deletion directly rather than incorrectly expecting get(id, deleted_delivery) always to be None.

### Binding module requirements (spec §3)

- **Path**: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py`
- **Responsibility**: address one sent card per delivery.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py  (modifies)
  class SentActivityStore:  # verified: proactive.py:162
      async def set(
          self,
          interaction_id: str,
          conversation_reference: ConversationReference,
          activity_id: str,
          recipient: str,
          delivery_id: Optional[str] = None,
          question: Optional[str] = None,
      ) -> None:
          """Store the sent-activity metadata.

          Always writes ``hitl:teams:sent:{interaction_id}`` (latest send, as today). With
          ``delivery_id`` also writes ``hitl:teams:sent:{interaction_id}:{delivery_id}``. Both carry
          ``question`` when given.
          """

      async def get(self, interaction_id: str, delivery_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
          """Return the record of one delivery, or of the latest send when ``delivery_id`` is None.

          With ``delivery_id`` and no per-delivery record, falls back to the interaction key (records
          written before this feature). Callers compare ``record["recipient"]`` before using it.
          """

      async def delete(self, interaction_id: str, delivery_id: Optional[str] = None) -> None:
          """Delete the per-delivery record when ``delivery_id`` is given, else the interaction key."""
  ```

**NOT in scope**: other modules' production changes, new dependencies, retry infrastructure, event-bus redesign, Action.Execute, locale frameworks or changes to server-side authorization/consensus.

**Parallelism**: Independent extension of SentActivityStore plus the explicitly specified storage test file; consumes no new feature symbols and changes no shared service configuration.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py` | MODIFY | Module 3 deliverable |
| `packages/ai-parrot-integrations/tests/test_sent_activity_store.py` | CREATE | Focused regression coverage |

---

## Codebase Contract (Anti-Hallucination)

Verified against `ca6be54e2284836cc9039aa370f5a6cc9a4790a4` on dev. Dependency-created symbols are explicitly marked below; recheck after dependencies land.

### Verified Imports

```python
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, MagicMock
import pytest
from botbuilder.schema import ConversationReference
from parrot.integrations.msteams.proactive import SentActivityStore
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml; Pydantic in core; Bot Framework is provided by the existing integrations msteams dependencies. Repository import evidence is in the signatures below and the existing import blocks of each target.

### Existing Signatures to Use

```python
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:162
class SentActivityStore():
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:182
def _key(self, interaction_id: str) -> str:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:185
async def set(self, interaction_id: str, conversation_reference: ConversationReference, activity_id: str, recipient: str) -> None:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:214
async def get(self, interaction_id: str) -> Optional[Dict[str, Any]]:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:239
async def delete(self, interaction_id: str) -> None:
```

### Does NOT Exist

- SentActivityStore has no delivery_id/question arguments before this task.
- There is no store listing/index API; the manager supplies delivery ids.
- test_sent_activity_store.py does not exist and is expressly declared CREATE in spec §6.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/tests/test_sent_activity_store.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#SentActivityStore",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#SentActivityStore._key",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#SentActivityStore.set",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#SentActivityStore.get",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py#SentActivityStore.delete"
  ]
}
```

---

## Implementation Notes

Keep changes limited to declared files. Use typed functions and Google-style docstrings; preserve existing import conventions. Use the shared activated venv and prefix worktree tests with PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src. Do not uv sync in a worktree. Store validation output under artifacts/logs/FEAT-993/. No source implementation is part of this planning run.

No Delegation Contract is signed: the blueprints retain bounded test/behavior or documentation decisions and therefore use the normal implementation route.

---

## Implementation Blueprint

These are scoped edit fragments, not replacement files unless marked CREATE. Complete every FILL IN before finalizing implementation.

### Steps (in order)

1. Recheck the listed anchors and dependency contracts — source freshness protects against unrelated changes.
2. Apply the mechanical signatures, imports and wiring below — the spec fixes their public contract.
3. Complete the bounded behaviors and test cases from Scope — tests must exercise the stated outcomes.
4. Run this task's Validation Commands and changed-file lint — verify the contract without widening scope.

### `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``    def _key(self, interaction_id: str) -> str:``; occurrences: 1; `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:182`.

```python
# Anchor: '    def _key(self, interaction_id: str) -> str:'; occurrences: 1; verified: packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py:182
# INSIDE SentActivityStore only (do not change ConversationReferenceStore).
def _key(self, interaction_id: str, delivery_id: Optional[str] = None) -> str:
    """Return the legacy key or one delivery's key."""
    key = f"{_SENT_PREFIX}{interaction_id}"
    return f"{key}:{delivery_id}" if delivery_id is not None else key

async def set(
    self, interaction_id: str, conversation_reference: ConversationReference,
    activity_id: str, recipient: str, delivery_id: Optional[str] = None,
    question: Optional[str] = None,
) -> None:
    """Write latest-send metadata and, when supplied, the per-delivery record."""
    # FILL IN: preserve serialization/error handling; include question when provided;
    # always write legacy key, additionally delivery key, both with self._ttl.

async def get(
    self, interaction_id: str, delivery_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Read one delivery, falling back to the latest send on a missing delivery key."""
    # FILL IN: read selected key; fallback ONLY on miss; deserialize reference as today.
    # Preserve log-and-None failure behavior and all existing one-argument callers.

async def delete(self, interaction_id: str, delivery_id: Optional[str] = None) -> None:
    """Delete only the selected delivery key, or the legacy key when no id is given."""
    # FILL IN: preserve log-and-swallow behavior; do not delete other deliveries.
```

**Why**: Per-delivery addressing prevents the latest recipient from overwriting every other card's identity while retaining compatibility with records already in Redis.

### `packages/ai-parrot-integrations/tests/test_sent_activity_store.py` (CREATE)

CREATE: the following is the whole-file starting point; fill test bodies before running validation.

```python
"""Per-delivery sent-activity storage and legacy compatibility."""
from unittest.mock import AsyncMock, MagicMock

import pytest
from botbuilder.schema import ConversationReference

from parrot.integrations.msteams.proactive import SentActivityStore


@pytest.fixture
def redis() -> MagicMock:
    """In-memory async Redis API supporting the store's exact operations."""
    values: dict[str, str] = {}
    client = MagicMock()
    client.get = AsyncMock(side_effect=lambda key: values.get(key))
    client.setex = AsyncMock(side_effect=lambda key, ttl, value: values.update({key: value}))
    client.delete = AsyncMock(side_effect=lambda key: values.pop(key, None))
    return client


@pytest.mark.asyncio
async def test_sent_store_per_delivery_roundtrip(redis: MagicMock) -> None:
    """Two recipients retain independent activity ids, questions and references."""
    # FILL IN: set two delivery ids, read both and latest-send; assert shared TTL (AC3).


@pytest.mark.asyncio
async def test_sent_store_falls_back_to_interaction_key(redis: MagicMock) -> None:
    """Old one-key records remain readable after deployment."""
    # FILL IN: legacy set/get and missing delivery lookup; absent question stays optional.


@pytest.mark.asyncio
async def test_sent_store_delete_is_per_delivery(redis: MagicMock) -> None:
    """Deleting one key retains the other delivery and the legacy latest-send record."""
    # FILL IN: inspect delete's exact key and the survivors; get(deleted) may fall back.
    # Add failure/invalid JSON and repeated-delete coverage in this file (M3 contract).
```

**Why**: Per-delivery addressing prevents the latest recipient from overwriting every other card's identity while retaining compatibility with records already in Redis. Reuse the fixtures and helpers listed in the contract; assert outcomes rather than copying the implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot-integrations/tests/test_sent_activity_store.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.

---

## Acceptance Criteria

- [ ] Two deliveries retain independent activity ids, recipients, questions and conversation references.
- [ ] Every set updates the legacy latest-send key and optionally the delivery key with unchanged TTL.
- [ ] Missing per-delivery reads fall back to the legacy key; legacy calls remain compatible.
- [ ] Deleting a delivery affects only its key; legacy delete affects only the interaction key.
- [ ] Serialization and Redis failures preserve the existing logged best-effort behavior.
- [ ] All task validation commands pass; ruff check passes on changed Python files; no unfinished placeholders remain.

---

## Validation Commands

- `pytest packages/ai-parrot-integrations/tests/test_sent_activity_store.py -q`

---

## Test Specification

Use the per-file test blueprints and scope cases above. Keep existing regressions, add negative/failure cases for the new contract, and use deterministic async doubles without external services. The feature-wide Validation Contract is cached once in the task index, not duplicated in each task.

---

## Agent Instructions

1. Use `$sdd-start TASK-6254` to provision the feature worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/hitl-update-adaptive-cards.json`.
3. Verify the Codebase Contract, implement only declared files, and run task validation.
4. Commit scoped implementation and use `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. It owns the Completion Note and active-to-completed move; do not move task files or fabricate completion evidence.

## Completion Note


- Task: TASK-6254
- Feature: hitl-update-adaptive-cards
- Implementation SHA: 29acec74f80105e3f740d0de39709cad5af7df46
- Closed at (UTC): 2026-12-08T19:18:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 304.0s · Tokens: n/a |
