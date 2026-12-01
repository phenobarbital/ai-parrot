# TASK-5819: Align cross-session recall tests with extractor provenance cap

**Feature**: FEAT-925 — Cross-Session Recall Provenance Alignment
**Spec**: `sdd/specs/user-extraction-fixes.spec.md`
**Discovered-from**: `issue:23138187a8dc`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Resolve `issue:23138187a8dc` as specified in `sdd/specs/user-extraction-fixes.spec.md` (FEAT-925). Since PR #2157 (`7ff476bcdc`) added `_cap_provenance()` to `parrot.memory.user.extraction`, any candidate whose normalized value does not appear verbatim in the user-authored text is deterministically downgraded to `provenance="inferred"` (`initial_status="pending"`), which `UserMemoryStore.profile()` intentionally excludes from new-session context. `test_user_knowledge_reaches_new_session` fails on `dev` because `FakeExtractionClient` returns the paraphrase `"Prefiere respuestas cortas"` for user input `"Me gustan las respuestas cortas."`.

---

## Scope

- Update `FakeExtractionClient` in `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py` to accept an optional `value: str = "respuestas cortas"` (verbatim substring of `"Me gustan las respuestas cortas."`).
- Update `test_user_knowledge_reaches_new_session` to assert `"respuestas cortas" in context.user_knowledge`.
- Add `test_inferred_user_knowledge_does_not_reach_new_session` using `FakeExtractionClient(value="Prefiere respuestas cortas")` to prove end-to-end that non-verbatim model-asserted `explicit` candidates are capped to `inferred`/`pending` and do not reach a new session's `context.user_knowledge`.
- Update `test_other_user_sees_nothing` so Alice records a query containing `"respuestas cortas"` (producing an active user-knowledge record), verify Alice recalls it in a new session, and verify Bob and tenant `globex` see neither user knowledge nor episodes.

**NOT in scope**: modifying `packages/ai-parrot/src/parrot/memory/user/extraction.py`, `packages/ai-parrot/src/parrot/memory/user/store.py`, or `UnifiedMemoryManager`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py` | MODIFY | Align `FakeExtractionClient` with verbatim provenance cap, add inferred-exclusion e2e test, and make cross-user isolation test active knowledge |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from parrot.memory.agent_memory.factory import create_memory_manager  # verified: packages/ai-parrot/src/parrot/memory/agent_memory/factory.py:148
from parrot.memory.agent_memory.models import AgentMemoryConfig, MemoryEvent, MemoryRequestScope  # verified: packages/ai-parrot/src/parrot/memory/agent_memory/models.py
from parrot.memory.episodic.models import MemoryNamespace  # verified: packages/ai-parrot/src/parrot/memory/episodic/models.py
from parrot.memory.unified.manager import UnifiedMemoryManager  # verified: packages/ai-parrot/src/parrot/memory/unified/manager.py
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/memory/user/extraction.py:64
def _cap_provenance(item: dict[str, Any], user_text: str) -> dict[str, Any]: ...

# packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py:17
class FakeExtractionClient:
    model = "fixture"
    def __init__(self) -> None: ...
    async def ask(self, prompt: str, **kwargs: Any) -> SimpleNamespace: ...

# packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py:80
async def test_user_knowledge_reaches_new_session(tmp_path: Path) -> None: ...

# packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py:151
async def test_other_user_sees_nothing(tmp_path: Path) -> None: ...
```

### Does NOT Exist

- ~~`UserMemoryStore.profile(include_pending=True)`~~ — `profile()` only serves `status = 'active'` records.
- ~~`extract_user_knowledge(trust_provenance=True)`~~ — `_cap_provenance()` is unconditional.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/user/extraction.py#_cap_provenance",
    "sym:packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py#FakeExtractionClient",
    "sym:packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py#test_user_knowledge_reaches_new_session",
    "sym:packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py#test_other_user_sees_nothing"
  ]
}
```

---

## Implementation Notes

- Keep all tests offline with no network/provider calls.
- Run pytest from the worktree with `PYTHONPATH=<worktree>/packages/ai-parrot/src`.
- Ensure 120-column `black` formatting and clean `ruff check`.

---

## Implementation Blueprint

### Steps (in order)

1. Update `FakeExtractionClient.__init__` and `ask` to accept `value: str = "respuestas cortas"` — *why*: allows verbatim explicit recall by default and non-verbatim paraphrase testing when overridden.
2. Update `test_user_knowledge_reaches_new_session` assertion to `"respuestas cortas" in context.user_knowledge` — *why*: verifies cross-session recall of verbatim-verified explicit knowledge.
3. Add `test_inferred_user_knowledge_does_not_reach_new_session` — *why*: locks in PR #2157's provenance-cap contract end-to-end across sessions.
4. Update `test_other_user_sees_nothing` to record a query containing `"respuestas cortas"` and verify Alice recalls it in a new session while Bob and `globex` see neither — *why*: prevents vacuous isolation assertions when user knowledge is pending.

### `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'class FakeExtractionClient:' packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py)
# REPLACE class FakeExtractionClient body at line 17:
class FakeExtractionClient:
    """Return fixed knowledge and record extraction prompts."""

    model = "fixture"

    def __init__(self, value: str = "respuestas cortas") -> None:
        """Initialize the recorded extraction-call list and candidate value."""
        self.value = value
        self.calls: list[dict[str, Any]] = []

    async def ask(self, prompt: str, **kwargs: Any) -> SimpleNamespace:
        """Return a deterministic Spanish preference without network access."""
        self.calls.append({"prompt": prompt, **kwargs})
        return SimpleNamespace(
            output=json.dumps(
                [
                    {
                        "kind": "preference",
                        "normalized_key": "response_length",
                        "value": self.value,
                        "provenance": "explicit",
                    }
                ]
            )
        )
```

```python
# occurrences: 1 (verified: grep -c 'assert "Prefiere respuestas cortas" in context.user_knowledge' packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py)
# REPLACE line 104:
        assert "respuestas cortas" in context.user_knowledge
# AFTER test_user_knowledge_reaches_new_session, ADD test_inferred_user_knowledge_does_not_reach_new_session
# using FakeExtractionClient(value="Prefiere respuestas cortas") and asserting receipt.knowledge_ids
# is truthy while context.user_knowledge == "" in a reopened manager/new session.
```

```python
# occurrences: 1 (verified: grep -c 'async def test_other_user_sees_nothing' packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py)
# UPDATE query in test_other_user_sees_nothing to include "respuestas cortas", verify Alice in a new
# session receives "respuestas cortas" in user_knowledge and query in episodic_recall, while Bob and
# tenant "globex" receive empty user_knowledge and empty episodic_recall.
```

**Why this shape**: Keeps production extraction and profile semantics strictly intact while aligning the cross-session recall fixture with `_cap_provenance()` and covering both explicit and capped-inferred paths end-to-end.

### FILL IN checklist

- [ ] `test_cross_session_recall.py::FakeExtractionClient` — parameterize `value` with verbatim default `"respuestas cortas"`.
- [ ] `test_cross_session_recall.py::test_user_knowledge_reaches_new_session` — assert `"respuestas cortas" in context.user_knowledge`.
- [ ] `test_cross_session_recall.py::test_inferred_user_knowledge_does_not_reach_new_session` — add regression test proving non-verbatim model-asserted explicit preference stays pending and excluded from new-session context.
- [ ] `test_cross_session_recall.py::test_other_user_sees_nothing` — include `"respuestas cortas"` in Alice's recorded query and verify Alice sees it while Bob and `globex` see nothing.

---

## Acceptance Criteria

- [ ] `test_user_knowledge_reaches_new_session` passes with verbatim explicit preference delivery.
- [ ] `test_inferred_user_knowledge_does_not_reach_new_session` passes, proving capped inferred preferences are not surfaced in a new session.
- [ ] `test_other_user_sees_nothing` verifies active user knowledge is delivered to Alice and hidden from Bob and tenant `globex`.
- [ ] All tests in `test_cross_session_recall.py`, `test_extraction.py`, and `test_provenance_cap.py` pass.
- [ ] `ruff check` and `black --check` pass on `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py`.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py -q`
- `pytest packages/ai-parrot/tests/memory/user/test_extraction.py -q`
- `pytest packages/ai-parrot/tests/memory/user/test_provenance_cap.py -q`

---

## Completion Note

**Completed by**: agent:sdd-fix:cb5b0e0a
**Date**: 2026-12-01
**Notes**: Parameterized `FakeExtractionClient` to default to the verbatim value `"respuestas cortas"`, aligned `test_user_knowledge_reaches_new_session` with `_cap_provenance()`, added `test_inferred_user_knowledge_does_not_reach_new_session` proving non-verbatim model-asserted explicit candidates stay pending and excluded across sessions, and strengthened `test_other_user_sees_nothing` to verify active user-knowledge isolation. Validated with 18/18 passing tests, `ruff check`, and `black --check`.

**Deviations from spec**: none
