# TASK-6518: Acquire encoders in SkillRegistry and protect inference and restore

**Feature**: FEAT-1035 — Shared Embedding Model Registry for Skills
**Spec**: `sdd/specs/shared-embedding-model-registry.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6517
**Assigned-to**: unassigned

## Context

§3 M2, store portion. Use the lease provided by TASK-6517 while keeping standalone callers private by default. Preserve skill retrieval behavior and avoid overwriting local data when the model dimension changes.

## Scope

**Ladder**: R7 · reuses SkillRegistry.configure verified: packages/ai-parrot/src/parrot/skills/store.py:275 and tenant injection verified: packages/ai-parrot/src/parrot/skills/mixin.py:511. Does NOT Exist `share_embedding_model` (query `rg -n share_embedding_model packages/*/src -g "*.py"`) · est. 80 LOC (M2 total across the store and mixin tasks)

- Add the keyword-only sharing option to `SkillRegistry.configure` and a single module-local trusted lazy loader. Keep explicitly injected models caller-owned.
- Protect synchronous encoding and teardown, drain inference gates and validate dimensions before restoring indexes. Cover initialization, fallback and ranking in the store test file.

**NOT in scope**: Agent defaults, agent benchmarks, registry key management, wrapper eviction, migrations and new persisted files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | Sharing policy, worker pins, dimension validation and exception-safe teardown |
| `packages/ai-parrot/tests/unit/test_skill_tenant_store.py` | MODIFY | Exercise real store setup and ranking with fake encoders |

## Codebase Contract (Anti-Hallucination)

Checked against `3054caf054`. TASK-6517 supplies `EmbeddingRegistry.acquire_skill_encoder(model_name, *, loader)` returning a lease with `model`, `reused`, `use()` and async `release()`. Recheck that prerequisite after merge. The default name is at `packages/ai-parrot/src/parrot/skills/store.py:223`. The optional encoder library is already declared at `packages/ai-parrot-embeddings/pyproject.toml:35`.

### Verified Imports

```python
from parrot.embeddings.registry import EmbeddingRegistry  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
from parrot.skills.store import SkillRegistry  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
from parrot._imports import lazy_import  # verified: packages/ai-parrot/src/parrot/_imports.py:110
import asyncio
from pathlib import Path
from typing import Any
import pytest
```

### Existing Signatures to Use

```python
class EmbeddingRegistry:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
    def instance(cls, max_models: int = None) -> "EmbeddingRegistry":  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:104
def lazy_import(module_path: str, package_name: str | None = None, extra: str | None = None) -> ModuleType:  # verified: packages/ai-parrot/src/parrot/_imports.py:110
def _sync_embedding_gate(model: Any) -> threading.BoundedSemaphore:  # verified: packages/ai-parrot/src/parrot/skills/store.py:61
def _run_sync_embedding(model: Any, function: Any, *args: Any, **kwargs: Any) -> Any:  # verified: packages/ai-parrot/src/parrot/skills/store.py:72
def _normalize_embedding(value: Any, *, allow_zero: bool = False) -> np.ndarray:  # verified: packages/ai-parrot/src/parrot/skills/store.py:102
class SkillRegistry:  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:275
    async def _embedding_value(self, text: str) -> Any:  # verified: packages/ai-parrot/src/parrot/skills/store.py:332
    async def embed_text(self, text: str) -> np.ndarray:  # verified: packages/ai-parrot/src/parrot/skills/store.py:371
    async def search_skills(self, query: str, category: SkillCategory | None = None, tags: list[str] | None = None, include_deprecated: bool = False, max_results: int = 5, *, query_embedding: np.ndarray | None = None) -> list[SkillSearchResult]:  # verified: packages/ai-parrot/src/parrot/skills/store.py:652
    async def _save_to_disk(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:977
    async def _load_from_disk(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:992
    async def cleanup(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:1019
async def test_store_shares_embedding_model(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:  # verified: packages/ai-parrot/tests/unit/test_skill_tenant_store.py:69
```

### Does NOT Exist

- `SkillRegistry.configure` currently lacks `share_embedding_model`. `SkillEncoderLease` is a prerequisite addition, absent from the base revision.
- A persisted FAISS file is not the source of truth. Restore reads JSON records and rebuilds the in-memory index.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/skills/store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_skill_tenant_store.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.instance",
    "sym:packages/ai-parrot/src/parrot/_imports.py#lazy_import",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#_sync_embedding_gate",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#_run_sync_embedding",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#_normalize_embedding",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.configure",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry._embedding_value",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.embed_text",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.search_skills",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry._save_to_disk",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry._load_from_disk",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.cleanup",
    "sym:packages/ai-parrot/tests/unit/test_skill_tenant_store.py#test_store_shares_embedding_model"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Keep named model loading in one private synchronous factory called off-loop. Resolve a supplied encoder object first, including falsey objects, then a trusted string or the store default. Preserve support for injected callables. Only share default settings. A tenant borrowing a parent's model must be able to use its active pin and gate without assuming ownership. Implement the internal borrowed-handle path inside store.py so the mixin can attach it before child configure.

### Key Constraints

- Use the existing optional dependency warning on ImportError. Catch only the exact registry busy signal for capacity fallback. Propagate unrelated errors and cancellation. Never close an externally supplied model.
- Read the actual dimension when supported, otherwise preserve the existing callable dimension contract. Validate a positive dimension and every persisted nonempty vector before adding rows to a private index. Reject mismatch with ValueError. Prevent subsequent cleanup from writing a failed restore.
- Reserve the pin before submission and finish it in the worker's finally path. Release it if submission fails. Cancellation of an awaiter must leave the worker protected. Reclaim strong gate references when queued and running work drains, including private models.

### References in Codebase

`packages/ai-parrot/src/parrot/skills/store.py:56` sets inference concurrency to four. Lines 287–306 handle model selection and index creation. Lines 977–1024 cover persistence and cleanup. `packages/ai-parrot/tests/unit/test_skill_tenant_store.py:37` uses a fake store, so exercise the real SkillRegistry separately.

## Implementation Blueprint

### Steps (in order)

1. Introduce the trusted loader and explicit ownership accounting so all stores use the same factory and private fallback remains available.
2. Configure a fresh private index only after validating model and restored dimensions. Stage restore data before committing it to avoid partial state.
3. Protect queued and running inference in both owner and borrowed stores. Keep the existing normalization and async callable behavior because ranking must stay equivalent.
4. Release the owned lease exactly once on setup failure and cleanup, even if persistence or Redis close fails. Keep the original error visible.
5. Test the real store against deterministic fakes, since existing mixin fixtures replace its implementation.

### `packages/ai-parrot/src/parrot/skills/store.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def configure(' packages/ai-parrot/src/parrot/skills/store.py)
# REPLACE — extend the existing method at `    async def configure(` (verified: packages/ai-parrot/src/parrot/skills/store.py:275)
# At module scope use the existing Any import. Keep optional model imports lazy.
from parrot.embeddings.registry import EmbeddingRegistry

def _load_skill_encoder(model_name: str) -> Any:
    """Construct a local encoder from trusted settings outside the event loop."""
    from parrot._imports import lazy_import
    module = lazy_import("sentence_transformers", package_name="sentence-transformers", extra="embeddings")
    return module.SentenceTransformer(model_name)

# Inside SkillRegistry, preserve existing setup, persistence and extraction behavior.
async def configure(
    self,
    extraction_llm: Any | None = None,
    embedding_model: Any | None = None,
    *,
    share_embedding_model: bool = False,
) -> None:
    """Configure a private store and optionally borrow compatible weights."""
    # FILL IN: handle idempotency, injected objects and trusted names before acquisition (AC1).
    # In the eligible branch, use the same function object for every acquisition.
    # lease = await EmbeddingRegistry.instance().acquire_skill_encoder(model_name, loader=_load_skill_encoder)
    # FILL IN: on the exact busy signal only, log the warning below and load privately off-loop (AC3).
    # self.logger.warning("Shared skill encoder busy, loading privately")
    # FILL IN: check dimension before FAISS setup and validate JSON vectors in _load_from_disk (AC4).
    # FILL IN: unwind only resources created during this attempt on failure or cancellation (AC3).

async def _embedding_value(self, text: str) -> Any:
    """Use one gate per raw encoder and hold a pin until actual completion."""
    # FILL IN: use the owned or borrowed pin around submission and worker completion (AC2).
    # FILL IN: reclaim _SYNC_EMBEDDING_GATES after users drain, retaining the existing concurrency limit (AC3).

async def cleanup(self) -> None:
    """Preserve errors, skip writes after failed setup and release only owned leases in finally."""
    # FILL IN: detach model references and release on every terminal path, including double cleanup (AC3–AC4).

# Initialize private _encoder_lease and _borrowed_encoder_lease to None in __init__.
# Only the former owns a release. A tenant uses the latter solely to pin its parent's model.
```

**Why**: Ownership and execution lifetime differ. Keeping a pin through worker completion avoids freeing busy weights, and validation before index mutation protects the saved corpus.

### `packages/ai-parrot/tests/unit/test_skill_tenant_store.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'async def test_store_shares_embedding_model(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:' packages/ai-parrot/tests/unit/test_skill_tenant_store.py)
# AFTER — append tests after the complete function `async def test_store_shares_embedding_model(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:` (verified: packages/ai-parrot/tests/unit/test_skill_tenant_store.py:69)
from parrot.skills.store import SkillRegistry

@pytest.mark.asyncio
async def test_dimension_and_injection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve explicit objects, direct defaults and saved data across failed setup."""
    # FILL IN: cover private and shared setup, missing dependency, callable and persisted shape mismatch (AC1, AC4).

@pytest.mark.asyncio
async def test_busy_falls_back_private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A full or retiring key gives a warning and a usable private model."""
    # FILL IN: saturate raw slots, retire a key and independently inject unrelated failures (AC3).

@pytest.mark.asyncio
async def test_ranking_equivalence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Compare normalized vectors, top-k IDs and scores on the same deterministic corpus."""
    # FILL IN: compare private and shared stores using distinct temporary namespaces (AC4).
```

**Why**: These tests need real configuration and restoration logic. Replace only expensive model loading and external I/O.

### FILL IN checklist

- [ ] Verify the prerequisite lease, busy sentinel, private factory, borrowed handles, owner release and existing optional imports.
- [ ] Exercise blocked worker cancellation, gate collection and cleanup errors in the real store tests.
- [ ] Validate dimension mismatch without touching either JSON file and compare ranking.

## Acceptance Criteria

- [ ] AC1. Standalone configure defaults to false. An injected object never enters the shared cache. Any trusted name with default settings is eligible when enabled.
- [ ] AC2–3. One gate enforces the existing bound across stores. All ownership, queued pins and strong gate references drain, including after errors.
- [ ] AC3. Busy or retiring keys log a sanitized warning and serve a private model. Other runtime failures propagate.
- [ ] AC4. Dimension mismatch raises ValueError and leaves both files byte-identical after cleanup. Shared and private ranking match.
- [ ] AC6. The declared test command and lint pass offline.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_store.py -q`

## Test Specification

- Use independent persistence directories and a fake encoder with selectable dimension. Set up a mismatch, compare bytes after failed configure and cleanup, then retry with a compatible encoder.
- Force a worker to outlive its awaiter and exercise persistence failure. Assert the gate and owned lease drain, while an injected model remains usable.
- Use a deterministic in-memory index double when the optional index library is unavailable. Do not fetch models or use Redis.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-6518`. Read the approved spec and verify dependencies in `sdd/tasks/index/shared-embedding-model-registry.json`.
2. Recheck the contracts, anchors and imports against the implementation base before editing. Account for changes introduced by prerequisites.
3. Follow the task lifecycle for assignment and status. Complete all blueprint gaps within the declared files and run the validation commands. Run the repository linter on both changed files.
4. Commit only the declared implementation files. Use `parrot sdd task finalize` with real completion evidence and the exact implementation HEAD for closeout.

## Completion Note


- Task: TASK-6518
- Feature: shared-embedding-model-registry
- Implementation SHA: 9f35b26f4bf780e7fd834fbff5cd7eb215ecfa66
- Closed at (UTC): 2026-12-16T02:55:02+00:00
- Fix commits: 9f35b26f4bf780e7fd834fbff5cd7eb215ecfa66

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 498s · Tokens: 4400727 in / 24011 out. Feedback: coder-feedback:4839862b24b1a53819e34dbc (flag-set-after-work-guard) |
