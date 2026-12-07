# TASK-5959: User-plane consolidation over the gate, with receipts and opt-in embeddings

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5952, TASK-5953, TASK-5956, TASK-5957
**Assigned-to**: unassigned

---

## Context

Module 8 of the spec (§3 "Module 8: User consolidation", Phase 2). `UserConsolidator` adapts the pure
gate (TASK-5953) to the user plane. It loads one user's active, currently valid atoms that no schema
cites, and optionally embeds them with the shared MiniLM worker. Then it runs the gate and persists
one `memory_gate_receipts` row per executed stage. It runs in the background write path, right after
extraction applied at least one record, and it is skipped when its input is unchanged. In Phase 2 it
never calls an LLM. The receipts are the calibration data for the provisional thresholds (§8 Q1) and
the evidence the Phase 3 gate waits for (§8 Q3).

---

## Scope

**Ladder**: R7 · reuses `SharedEpisodeEmbeddingProvider.acquire/preload/embed_batch` `episodic/local_embedding.py:99,109,119`; `EpisodicEmbeddingConfig.identity` `:43`; `_ACTIVE_VALID_SELECT` `store.py:33`; `_ManagedResource` handling `agent_memory/factory.py:202-204` · est. ~140 LOC

- Create `memory/user/consolidation.py` with `UserConsolidator(store, *, config, embedding_provider=None)` and `run(*, scope, now)`.
- `UnifiedMemoryManager`: a `user_embedding_provider` constructor keyword, the `consolidator`
  attribute, `_run_user_consolidation(scope)`, and the hook at the end of `_record_user_knowledge`.
  The manager releases the provider at `cleanup()`.
- `create_memory_manager`: when `config.user_embedding` is set, acquire and preload the provider as an
  owned `_ManagedResource`, and pass it as `user_embedding_provider`.
- Write `tests/memory/user/test_consolidation.py`.

**NOT in scope**: `UserConsolidator.induce`, the special-category filter, the daily budget and any
LLM call (Phase 3, M12); the dream-cycle flag (TASK-5960); and embeddings used for recall (governing
decision `user-atom-embeddings-are-gate-only`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/user/consolidation.py` | CREATE | `UserConsolidator` |
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | Provider keyword, `consolidator`, hook, release at cleanup |
| `packages/ai-parrot/src/parrot/memory/agent_memory/factory.py` | MODIFY | Opt-in provider acquisition |
| `packages/ai-parrot/tests/memory/user/test_consolidation.py` | CREATE | AC18–AC20 |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.memory.gate import GateConfig, GateItem, GateResult, run_gate            # created by TASK-5953
from parrot.memory.user.store import UserMemoryStore                                 # memory/user/store.py:118
from parrot.memory.user.models import UserKnowledge                                  # memory/user/models.py:71
from parrot.memory.agent_memory.models import ChatStorageEvidenceRef, MemoryRequestScope  # memory/agent_memory/models.py:137,89
from parrot.memory.episodic.local_embedding import SharedEpisodeEmbeddingProvider    # memory/episodic/local_embedding.py:80
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/user/store.py
_ACTIVE_VALID_SELECT = ("SELECT knowledge_id, payload, searchable_text FROM user_knowledge WHERE tenant_id = ? AND agent_id = ? "
                        "AND user_id = ? AND status = 'active' AND (valid_from IS NULL OR valid_from <= ?) AND (expires_at IS NULL OR expires_at > ?)")  # line 33
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]   # TASK-5952
    def _require_identity(scope) -> tuple[str, str, str]                 # line 878 (static)
    def _context_key(context) -> str                                     # line 914 (static)
# user_knowledge columns embedding / embedding_model, tables user_schema_evidence and memory_gate_receipts: TASK-5952

# packages/ai-parrot/src/parrot/memory/episodic/local_embedding.py
class SharedEpisodeEmbeddingProvider(EpisodeEmbeddingProvider):    # line 80
    def identity(self) -> str                                      # property, line 93-94 (config identity)
    def acquire(cls, config) -> SharedEpisodeEmbeddingProvider     # classmethod, line 99 — owner count +1
    async def preload(self) -> None                                # line 109
    async def embed_batch(self, texts: list[str]) -> list[list[float]]   # line 119
    async def close(self) -> None                                  # line 129 — owner count -1

# packages/ai-parrot/src/parrot/memory/agent_memory/models.py
class ChatStorageEvidenceRef(BaseModel):   # line 137 — session_id (145); parse(reference) classmethod (162)

# packages/ai-parrot/src/parrot/memory/unified/manager.py
    def __init__(..., extraction_client_factory: Callable[[], Any] | None = None,)   # line 123 (anchor, last param)
        self.brain_service = brain_service                                          # line 136 (anchor; TASK-5957 inserts below it)
    async def cleanup(self) -> None                                                 # line 165
    async def _record_user_knowledge(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]  # line 1038
        return statuses, knowledge_ids, failures                                    # line 1091 (anchor)

# packages/ai-parrot/src/parrot/memory/agent_memory/factory.py
class _ManagedResource: resource: Any; owned: bool                   # line 26
async def create_memory_manager(config, *, namespace, ...)           # line 161
            user_memory_store = UserMemoryStore(path, **user_options)    # line 216 (anchor)
    return UnifiedMemoryManager(...)                                 # line 223 (final return)
# episodic provider block to mirror: lines 200-204
```

### Does NOT Exist
- ~~any consolidation over user atoms~~: `grep -rn "user_knowledge" memory/dream/` → 0. The dream cycle never sees user memory.
- ~~`UserConsolidator.induce`~~: Phase 3.
- ~~a session column on `user_knowledge`~~: `session_key` comes from the first `chatstorage/` evidence ref, else the creation date (§7 Known Shortcuts).
- ~~embedding-based recall of user knowledge~~: vectors are for the gate only (FEAT-904 non-goal amended narrowly).
- ~~`UnifiedMemoryManager._subsystems` closing the provider~~: `_subsystems` lists only stores (line 1265). Release the provider explicitly in `cleanup`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/user/consolidation.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/memory/unified/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/agent_memory/factory.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/user/test_consolidation.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/episodic/local_embedding.py#SharedEpisodeEmbeddingProvider",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/local_embedding.py#SharedEpisodeEmbeddingProvider.embed_batch",
    "sym:packages/ai-parrot/src/parrot/memory/unified/manager.py#UnifiedMemoryManager._record_user_knowledge",
    "sym:packages/ai-parrot/src/parrot/memory/unified/manager.py#UnifiedMemoryManager.cleanup",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/factory.py#create_memory_manager",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/factory.py#_ManagedResource",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore._require_identity"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Input query: the active, currently valid atoms of the identity (the `_ACTIVE_VALID_SELECT` predicate with `now`), excluding `knowledge_id IN (SELECT knowledge_id FROM user_schema_evidence)`. Every query binds the identity triple.
- Item mapping (spec): `partition` = `context_key`, `group_key` = `f"{kind}:{normalized_key or ''}"`, `dedup_key` = sha256 of `normalized_key + json(value, sort_keys)`, `session_key` = the session of the first `chatstorage/` ref (`ChatStorageEvidenceRef.parse`), else `created_at.date().isoformat()`, `observed_at` = `created_at`.
- `run_id` = sha256 over the sorted `(knowledge_id, revision)` pairs plus `config.model_dump_json()`. When `memory_gate_receipts` already holds rows for `(identity, run_id)`, return `None` without running (AC19).
- Embeddings: only with a provider. Embed the atoms whose `embedding_model` differs from `provider.identity` in **one** `embed_batch` call over `searchable_text`, then store `embedding` (JSON) and `embedding_model`. On any embedding exception, log the type and continue on the vector-less path (no vectors on any item). Without a provider, never compute or store anything (AC20).
- Persist receipts in one `transaction()`: `INSERT OR IGNORE` one row per receipt, with `counts` as compact JSON and `created_at = now.isoformat()`. Rows hold reason codes and integers only (AC18).
- Manager hook: before `return statuses, knowledge_ids, failures`, call `await self._run_user_consolidation(event.scope)` only when `"applied" in statuses`. `_run_user_consolidation` never raises: it logs `type(exc).__name__`.
- Provider ownership: `create_memory_manager` acquires and preloads the provider, and appends `_ManagedResource(resource=provider, owned=True)` so a later failure unwinds it. The manager keeps it in a private attribute and releases it once at the end of `cleanup()`. Do not add a public method for this.
- Never log atom content.

---

## Implementation Blueprint

### Steps (in order)
1. Create `consolidation.py`: the constructor, `run`, and the private helpers `_load_atoms`, `_embed_missing`, `_to_item`, `_run_id`, `_persist`. *Why*: AC18–AC20.
2. Manager: the keyword, the attributes, `_run_user_consolidation`, the hook, and the release in `cleanup`. *Why*: the background write path is the only trigger (spec §2 Overview).
3. Factory: the opt-in provider acquisition. *Why*: the same ownership rules as the episodic provider.
4. Write the tests. *Why*: AC18–AC20.

### `packages/ai-parrot/src/parrot/memory/user/consolidation.py` (CREATE)
```python
"""Deterministic consolidation of one user's atoms through the gate (FEAT-942 M8). No LLM here."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime

from parrot.memory.agent_memory.models import ChatStorageEvidenceRef, MemoryRequestScope
from parrot.memory.episodic.local_embedding import SharedEpisodeEmbeddingProvider
from parrot.memory.gate import GateConfig, GateItem, GateResult, run_gate
from parrot.memory.user.models import UserKnowledge
from parrot.memory.user.store import UserMemoryStore


class UserConsolidator:
    """Deterministic consolidation of one user's active atoms. No LLM in this module's Phase 2 surface."""

    def __init__(
        self,
        store: UserMemoryStore,
        *,
        config: GateConfig,
        embedding_provider: SharedEpisodeEmbeddingProvider | None = None,
    ) -> None:
        self._store = store
        self._config = config
        self._provider = embedding_provider
        self.logger = logging.getLogger(__name__)

    async def run(self, *, scope: MemoryRequestScope, now: datetime) -> GateResult | None:
        """Gate the user's active, currently valid atoms that no schema cites; persist one receipt row per stage.

        ``run_id`` is a hash of the sorted input ids and revisions and of the config; when receipts
        for that ``run_id`` already exist the run is skipped and ``None`` is returned.
        With a provider, atoms lacking an embedding for the provider's model identity are
        embedded from ``searchable_text`` in one batch and stored; an embedding failure
        degrades to the vector-less path. Item mapping: ``partition`` = context_key,
        ``group_key`` = kind + normalized_key, ``dedup_key`` = hash of normalized_key + value,
        ``session_key`` = session of the first ChatStorage evidence ref, else the creation date.
        Atoms of another identity can never be read: every query binds the identity triple.
        """
        identity = UserMemoryStore._require_identity(scope)
        # FILL IN: atoms = _load_atoms(identity, now); run_id = _run_id(atoms); skip when receipts exist;
        #   vectors = _embed_missing(...) if self._provider else {}; items = [_to_item(...)];
        #   result = run_gate(items, self._config, run_id=run_id); _persist(identity, result, now); return result
        #   — bounded by Key Constraints, AC18-AC20

    # FILL IN: private helpers _load_atoms, _embed_missing, _to_item, _run_id, _persist (each async where it does SQL)
```
**Why this shape**: the public surface is exactly the spec skeleton (one class, `run`). Everything
else is private. The Phase 3 `induce` method is deliberately absent.

### `packages/ai-parrot/src/parrot/memory/unified/manager.py` (MODIFY)
```python
# FILL IN (imports): `from parrot.memory.user.consolidation import UserConsolidator`, next to the user
#   imports (lines 37-39); datetime/timezone already imported by TASK-5957 — reuse.

# occurrences: 1 (verified: grep -c '        extraction_client_factory: Callable\[\[\], Any\] | None = None,' memory/unified/manager.py)
# AFTER — insert below that line (verified: memory/unified/manager.py:123)
        user_embedding_provider: Any | None = None,

# AFTER — insert below the `self.intentions = (...)` block TASK-5957 added under `        self.brain_service = brain_service`
        self._user_embedding_provider = user_embedding_provider
        self.consolidator: UserConsolidator | None = (
            UserConsolidator(
                user_memory_store, config=self.config.user_consolidation, embedding_provider=user_embedding_provider
            )
            if self.config.enable_user_consolidation and user_memory_store is not None
            else None
        )

# occurrences: 1 (verified: grep -c '        return statuses, knowledge_ids, failures' memory/unified/manager.py)
# BEFORE — insert above that line (verified: memory/unified/manager.py:1091)
        if "applied" in statuses:
            await self._run_user_consolidation(event.scope)

# AFTER the _record_user_knowledge method — add:
    async def _run_user_consolidation(self, scope: MemoryRequestScope) -> None:
        """Run the consolidator after extraction applied at least one record; never raises (logs the exception type)."""
        if self.consolidator is None or scope.user_id is None:
            return
        try:
            await self.consolidator.run(scope=scope, now=datetime.now(timezone.utc))
        except Exception as exc:  # noqa: BLE001 - consolidation must never fail the write path
            self.logger.warning("User consolidation failed: %s", type(exc).__name__)

# FILL IN (cleanup, line 165): after the subsystem loop and before re-raising first_error, release
#   self._user_embedding_provider once (set the attribute to None first, then await provider.close());
#   a failure there is logged by type and recorded as first_error when none is set yet.
```

### `packages/ai-parrot/src/parrot/memory/agent_memory/factory.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '            user_memory_store = UserMemoryStore(path, \*\*user_options)' memory/agent_memory/factory.py)
# BEFORE — insert above that line (verified: memory/agent_memory/factory.py:216)
            if config.user_embedding is not None:
                user_embedding_provider = SharedEpisodeEmbeddingProvider.acquire(config.user_embedding)
                resources.append(_ManagedResource(resource=user_embedding_provider, owned=True))
                await user_embedding_provider.preload()
# FILL IN: declare `user_embedding_provider: SharedEpisodeEmbeddingProvider | None = None` next to
#   `user_memory_store: UserMemoryStore | None = None` (line ~197), and pass
#   `user_embedding_provider=user_embedding_provider` to the final `return UnifiedMemoryManager(...)` (line 223).
```
**Why**: this mirrors the episodic provider block (lines 200-204) exactly. `acquire` shares one worker
per `(pid, config)`, so an agent using the same model for episodes and atoms holds two owners of one
worker, and each owner is released once.

### `packages/ai-parrot/tests/memory/user/test_consolidation.py` (CREATE)
```python
"""UserConsolidator (FEAT-942 M8) over a real SQLite file."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from parrot.memory.gate import GateConfig
from parrot.memory.user.consolidation import UserConsolidator
from parrot.memory.user.store import UserMemoryStore


class _FakeProvider:
    """Deterministic stand-in for SharedEpisodeEmbeddingProvider (identity + embed_batch)."""
    # FILL IN: identity = "fake-model"; embed_batch returns fixed vectors; a `fail` flag raises RuntimeError


async def test_receipts_persisted_and_run_skipped_when_unchanged(tmp_path: Path) -> None:
    """One row per stage; a second run returns None (AC18, AC19)."""
    # FILL IN


async def test_receipts_hold_no_content(tmp_path: Path) -> None:
    """Stored rows contain reason codes and integers only (AC18)."""
    # FILL IN: assert no atom value / knowledge_id substring appears in any memory_gate_receipts row


async def test_embedding_failure_degrades(tmp_path: Path) -> None:
    """Provider error -> vector-less path, no exception."""
    # FILL IN


async def test_embeddings_only_with_provider(tmp_path: Path) -> None:
    """Without a provider no vector is stored; with one, vectors carry the model identity (AC20)."""
    # FILL IN
```

### FILL IN checklist
- [ ] `consolidation.py`: the `run` body and five private helpers.
- [ ] `manager.py`: imports and the provider release in `cleanup`.
- [ ] `factory.py`: the provider variable and the return-kwarg wiring.
- [ ] `test_consolidation.py`: the fake provider and four test bodies.

---

## Acceptance Criteria

- [ ] AC18: every gate run on the user plane persists one receipt per executed stage; receipts hold only reason codes and integers.
- [ ] AC19: an unchanged input does not produce a second run.
- [ ] AC20: without `user_embedding` no embedding is computed or stored; with it, vectors are stored per atom with the model identity and are erased with the atom.
- [ ] AC12 (receipts part): receipts of one identity are never read for another.
- [ ] Consolidation failures never fail `_record_user_knowledge`.
- [ ] Existing factory and background-extraction tests still pass.
- [ ] `ruff check` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/user/test_consolidation.py -q`
- `pytest packages/ai-parrot/tests/memory/agent_memory/test_factory.py -q`
- `pytest packages/ai-parrot/tests/memory/agent_memory/test_background_extraction.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `user/test_consolidation.py::test_receipts_persisted_and_run_skipped_when_unchanged` | AC18, AC19 |
| `user/test_consolidation.py::test_receipts_hold_no_content` | AC18 |
| `user/test_consolidation.py::test_embedding_failure_degrades` | degrade path |
| `user/test_consolidation.py::test_embeddings_only_with_provider` | AC20 |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§2 Overview "Phase 2", §3 Module 8, §7).
3. **Check dependencies**: TASK-5952, TASK-5953, TASK-5956 and TASK-5957 must be `done`. TASK-5956 edits `factory.py` and TASK-5957 edits `manager.py` first.
4. **Verify the Codebase Contract**; re-locate every manager/factory anchor with `grep -n`.
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Implement** from the blueprint, completing every `# FILL IN:` marker.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the files listed above.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5959 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note


- Task: TASK-5959
- Feature: memory-overlay
- Implementation SHA: 17d833dd257bb88e301925a93db7ee0b9bf80cfd
- Closed at (UTC): 2026-12-03T18:52:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 470.0s · Tokens: n/a |

Feature review follow-up: fix commit b4f6dfe052 (gate runs in a worker thread); feedback coder-feedback:a81057f0f95c4266448dfadb; memory tests 682 passed, 7 skipped.
