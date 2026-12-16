---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [skills, embeddings, concurrency, memory]
docs:
  policy: required
  pages: [wiki/skills/skills.md]
  api_modules: [parrot.embeddings.registry, parrot.skills.store, parrot.skills.mixin]
---

# Feature Specification: Shared Embedding Model Registry for Skills

**Feature ID**: FEAT-1035
**Date**: 2026-12-16
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: next feature release

## 1. Motivation & Business Requirements

### Problem Statement

Each fresh SkillRegistry can construct the same all-mpnet-base-v2 encoder. In two local runs with the same public datasets and two new sessions, the process reached 2,875 MiB RSS with three encoder loads and 2,210 MiB with one. Session construction fell from 2.86–3.12 seconds to 0.88–1.00 seconds. These samples motivate counting model constructions independently of allocator behavior.

### Goals

- G1. Let callers and scoped agents reuse a compatible local encoder with one concurrent cold load per process and key.
- G2. Keep FAISS indexes, permissions, skills and persistence private. Preserve explicit models, asynchronous configuration and safe release.

### Non-Goals (explicitly out of scope)

Sharing vectors, user text, retrieval results, model credentials or tenant indexes is outside scope.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:c1234a0702600c05d0f1e755e997cd592ba2499b9f374bcdc5aa976c99936b3c evaluation_digest=sha256:f7fd6200452903d1535d2fdf2edb3819f0a82088b320f6d502112dc6f758994b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Extend the process-local EmbeddingRegistry with a dedicated lease for raw skill encoders. The current general cache constructs provider wrappers and calls `free()` on eviction. A skill registry expects the encoder's dimension and normalized `encode` semantics. Keep the existing five-part key and wrapper API stable. Use a separate typed entry inside the same registry for this contract.

On the first compatible request, register a shared load under the registry lock and construct the encoder off the event loop. Waiters join the same load without holding the lock across I/O. Shield construction from waiter cancellation. Complete or fail every waiter, remove failed or abandoned entries and allow retry. Independent keys can load concurrently. Do not retain a failed exception or its traceback in the registry.

Each successful acquisition has one idempotent lease. The model stays live through the last registry and outstanding inference. Release the raw entry when both counts reach zero. Keep the existing wrapper LRU independent. Count raw keys separately from the wrapper LRU, capped by the same `EMBEDDING_REGISTRY_MAX_MODELS` limit, and never evict an entry in use. When all slots are busy the registry raises a capacity error, and SkillRegistry falls back to its private encoder with a warning. An administrative clear retires active entries and lets existing borrowers finish. Refuse new acquisition of a retiring key until drained. Reset process-owned state after fork. No raw entry may silently disappear from accounting while it can still run.

The mixin passes the decision into SkillRegistry.configure. Explicitly injected encoder objects remain caller-owned. Resolve a configured name or the existing default only from trusted agent settings. Read the actual dimension before creating a private index. Reject a dimension mismatch on restore without overwriting persisted files. Pass the same encoder to tenant children and release the owning lease only after child cleanup.

### Component Diagram

```text
SkillRegistryMixin -> private SkillRegistry -> acquire shared encoder -> EmbeddingRegistry
                         |                            |
                  private FAISS index         bounded model inference
                         |                            |
                    tenant cleanup ----------> release after last use
```

### Integration Points

| Existing component | Integration | Invariant |
| --- | --- | --- |
| EmbeddingRegistry | Extend the singleton with raw encoder leases | Existing provider key shape and eviction remain stable. |
| SkillRegistry | Resolve the model before index initialization | A failed load never publishes a partial model. |
| SkillRegistryMixin | Propagate explicit choices and tenant ownership | Tenant-specific stores and results remain private. |

### Data Models

A raw lease key contains the canonical model identifier, pinned revision when provided, backend, device, precision, file and truncation settings. For the existing default constructor, absent options use stable default sentinels. Share only identical trusted configurations within one process. Reject empty names and unsafe or dynamic options. An explicit encoder takes priority and never becomes a cache key. Model credentials and inference inputs never enter a key or metric.

### New Public Interfaces

Set `share_embedding_model = True` on a skills-enabled agent. The existing `skill_embedding_model` accepts an encoder object. In shared mode a trusted string such as `"sentence-transformers/all-mpnet-base-v2"` selects the name. Leaving it unset uses the store default. Sharing is enabled by default on the mixin; set `share_embedding_model = False` to keep a private encoder. Any trusted model name from agent settings can be shared with the default backend, device and precision; non-default options take the private path. The standalone `SkillRegistry.configure` keeps `share_embedding_model=False` as its default so direct callers are unaffected, and accepts the same lease option.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
| --- | --- | --- | --- | --- | --- |
| M1 Raw encoder leases | R7 | EmbeddingRegistry.instance verified: packages/ai-parrot/src/parrot/embeddings/registry.py:104 and eviction verified: packages/ai-parrot/src/parrot/embeddings/registry.py:184. Does NOT Exist `acquire_skill_encoder` (query `rg -n acquire_skill_encoder packages/*/src -g "*.py"`) | G1, AC1–3 | Keyed concurrent acquisition and idempotent release | 125 |
| M2 Skill store and mixin wiring | R7 | SkillRegistry.configure verified: packages/ai-parrot/src/parrot/skills/store.py:275 and tenant injection verified: packages/ai-parrot/src/parrot/skills/mixin.py:511. Does NOT Exist `share_embedding_model` (query `rg -n share_embedding_model packages/*/src -g "*.py"`) | G1–2, AC1, AC3–5 | Opt-in configuration, normalization, inference and cleanup | 80 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 2 · deferred 0 · est. new LOC 205

The registry already caches provider wrappers. Its ordinary eviction can free a model still in use, and the skill path constructs a raw encoder. Locks and the existing per-model semaphore do not track active owners. The optional encoder library supplies inference, while the repository must coordinate sharing and cleanup.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
| --- | --- | --- | --- |
| M1 | no | A single loader per key, separately counted owners and active uses | Cancellation and retirement share a lifecycle boundary. |
| M2 | yes | Shape checks before FAISS, retain the synchronous worker gate, release children first | — |

### Module 1: Raw encoder leases

- **Path**: `packages/ai-parrot/src/parrot/embeddings/registry.py`, `packages/ai-parrot/tests/embeddings/test_registry.py`
- **Responsibility**: Coordinate off-loop cold construction, lifecycle, capacity, failure cleanup and reuse state. Keep the old provider API intact.
- **Depends on**: Existing components only
- **Interface Skeleton**

```python
class SkillEncoderLease:
    """Hold one borrowed encoder. # shortcut: local encoders only, revisit for a second compatible provider."""
    model: Any
    reused: bool
    def use(self) -> ContextManager[Any]:
        """Pin actual inference until worker completion. Reject new work after release."""
    async def release(self) -> None:
        """Relinquish one owner once. Dispose only after the final in-flight use."""

# EmbeddingRegistry — verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
async def acquire_skill_encoder(self, model_name: str, *, loader: Callable[[str], Any]) -> SkillEncoderLease:
    """Accept the trusted default factory only. Reject invalid names, propagate load failure and signal busy capacity."""
```

### Module 2: Skill store and mixin wiring

- **Path**: `packages/ai-parrot/src/parrot/skills/store.py`, `packages/ai-parrot/src/parrot/skills/mixin.py`, `packages/ai-parrot/tests/unit/test_skill_tenant_store.py`, `packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py`
- **Responsibility**: Forward name or injected object, preserve fallback for missing optional dependencies, keep model lifetime independent of any one session. When enabled pass the module's single trusted factory to the registry. Never take a loader from request data.
- **Depends on**: M1
- **Interface Skeleton**

```python
# SkillRegistryMixin — verified: packages/ai-parrot/src/parrot/skills/mixin.py:52
share_embedding_model: bool = True
async def _configure_skill_registry(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:475
    """Validate opt-in configuration and keep each agent namespace and index independent."""

# SkillRegistry — verified: packages/ai-parrot/src/parrot/skills/store.py:198
async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None, *, share_embedding_model: bool = False) -> None:
    """Validate dimensions before restoring data. On skill_encoder_busy, log a warning and build a private encoder. Release an acquired lease on cancellation or setup failure."""
async def cleanup(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:1019
    """Release leases in finally, preserve persistence errors and never close an injected encoder."""
```

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
| --- | --- | --- |
| `test_one_cold_load` | M1 | Race 32 acquisitions across two keys, count constructions, let one waiter cancel and verify loop responsiveness. |
| `test_retry_and_retire` | M1 | All waiters receive the same load failure. Retry succeeds. Exercise all waiters cancelling, fork reset, busy capacity, clear and double release. |
| `test_inference_survives_cleanup` | M1 | Block encoding in a worker, cancel the awaiting task and release all owners. Free only after the worker finishes. |
| `test_dimension_and_injection` | M2 | Check inferred dimension, mismatch on restore, explicit object precedence, default-on sharing, opt-out and missing optional dependency. |
| `test_busy_falls_back_private` | M2 | With all raw slots busy or the key retiring, configure logs a warning, builds a private encoder and does not fail. |
| `test_tenant_scope_cleanup` | M2 | Verify the same inference bound across tenant children, registry-local indexes and failure during persistence. |

### Integration Tests

| Test | Description |
| --- | --- |
| `test_two_agents_one_encoder` | Build a startup agent and two fresh bots. Observe one model load, distinct retrieval indexes, distinct persistence paths and no cross-tenant skill hits. Close them in both orders. |
| `test_ranking_equivalence` | Compare normalized vectors, top-k skill IDs and scores to the private-encoder path with the same deterministic fixture. |

### Validation Contract

tests:
- packages/ai-parrot/tests/embeddings/test_registry.py
- packages/ai-parrot/tests/unit/test_skill_tenant_store.py
- packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py
markers: none

### Test Data / Fixtures

Use a counting fake encoder with a configurable dimension, thread barriers and private temporary namespaces. Stub index I/O locally. The baseline uses three separate constructors. No downloads or credentials.

## 5. Acceptance Criteria

- [ ] AC1. A startup agent and two scoped bots with default settings construct one encoder. The opt-out path (`share_embedding_model = False`) and injected object behavior match existing contracts.
- [ ] AC2. Concurrent acquisition is single-flight, with retry after failure and no disposal during active inference. Different model settings remain isolated.
- [ ] AC3. Once all owners and work drain, entries and inference-gate references reach zero. Registry clear and capacity handling do not invalidate in-use encoders, and a busy registry makes the skill store fall back to a private encoder instead of failing.
- [ ] AC4. Two agents sharing weights produce equivalent retrieval results for their own fixtures with separate indexes. A dimension mismatch leaves persisted artifacts intact.
- [ ] AC5. A reproducible local comparison records constructor count, configuration latency and RSS after each session. The acceptance gate uses object identity and counts, since RSS varies by allocator.
- [ ] AC6. The §4 contract passes offline, including existing behavior with the feature disabled. Edit scope stays within §3 and §6. The §10 page passes `parrot sdd techwiki check`.

## 6. Codebase Contract

### Verified Imports

```python
from parrot.embeddings.registry import EmbeddingRegistry  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
from parrot.skills.store import SkillRegistry  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
from parrot.skills.mixin import SkillRegistryMixin  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:52
```

### Existing Class Signatures

These declarations describe the base revision. Each block groups signatures by file. §3 identifies the proposed additions.

```python
class EmbeddingRegistry:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
    def instance(cls, max_models: int = None) -> "EmbeddingRegistry":  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:104
    def _evict_if_needed(self) -> None:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:184
    async def get_or_create(self, model_name: str, model_type: str = "huggingface", **kwargs) -> Any:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:223
    async def unload(self, model_name: str, model_type: str = "huggingface") -> bool:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:310

def _sync_embedding_gate(model: Any) -> threading.BoundedSemaphore:  # verified: packages/ai-parrot/src/parrot/skills/store.py:61
def _run_sync_embedding(model: Any, function: Any, *args: Any, **kwargs: Any) -> Any:  # verified: packages/ai-parrot/src/parrot/skills/store.py:72
class SkillRegistry:  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:275
    async def _embedding_value(self, text: str) -> Any:  # verified: packages/ai-parrot/src/parrot/skills/store.py:332
    async def cleanup(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:1019

class SkillRegistryMixin:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:52
    async def _configure_skill_registry(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:475
    async def _configure_tenant_store_registries(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:511
    async def _cleanup_skill_registry(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:998

class SentenceTransformerModel(EmbeddingModel):  # verified: packages/ai-parrot-embeddings/src/parrot/embeddings/huggingface.py:112
    async def encode(self, texts: List[str], **kwargs) -> np.ndarray:  # verified: packages/ai-parrot-embeddings/src/parrot/embeddings/huggingface.py:410
```

`packages/ai-parrot/src/parrot/embeddings/registry.py:40` defines the existing wrapper key. `packages/ai-parrot/src/parrot/skills/store.py:223` supplies the default name. `packages/ai-parrot/src/parrot/skills/store.py:298` constructs an encoder directly. `packages/ai-parrot/src/parrot/skills/mixin.py:88` exposes injection and `packages/ai-parrot/src/parrot/skills/mixin.py:522` passes the model to children. The wrapper's async encode is at `packages/ai-parrot-embeddings/src/parrot/embeddings/huggingface.py:410`. The strong-reference inference gate at `packages/ai-parrot/src/parrot/skills/store.py:57` must release its retired entries.

### Integration Points

| New component | Connects to | Via | Verified at |
| --- | --- | --- | --- |
| M1 | EmbeddingRegistry | Extend the singleton with raw encoder leases | `packages/ai-parrot/src/parrot/embeddings/registry.py:104` |
| M2 | SkillRegistry | Resolve the model before index initialization | `packages/ai-parrot/src/parrot/skills/store.py:275` |
| M2 | SkillRegistryMixin | Propagate explicit choices and tenant ownership | `packages/ai-parrot/src/parrot/skills/mixin.py:475` |

### Does NOT Exist (Anti-Hallucination)

- `acquire_skill_encoder` — There is no raw encoder lease on the singleton. Search `rg -n acquire_skill_encoder packages/*/src -g "*.py"` returned no matches.
- `share_embedding_model` — The skill mixin has no cross-instance encoder reuse flag. Search `rg -n share_embedding_model packages/*/src -g "*.py"` returned no matches.

### Edit Sites (Blueprint Anchors)

Verified against: `0fad04d490570e1659d2b788ceb4d284d1ce1c0e`. Counts use fixed-string grep. Recheck before task generation. The documentation row belongs to §10.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
| --- | --- | --- | --- | --- |
| `packages/ai-parrot/src/parrot/embeddings/registry.py` | MODIFY | `class EmbeddingRegistry:` | `packages/ai-parrot/src/parrot/embeddings/registry.py:55` | 1 |
| `packages/ai-parrot/tests/embeddings/test_registry.py` | MODIFY | `class TestGetOrCreate:` | `packages/ai-parrot/tests/embeddings/test_registry.py:66` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `    async def configure(` | `packages/ai-parrot/src/parrot/skills/store.py:275` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `    async def _configure_skill_registry(self) -> None:` | `packages/ai-parrot/src/parrot/skills/mixin.py:475` | 1 |
| `packages/ai-parrot/tests/unit/test_skill_tenant_store.py` | MODIFY | `async def test_store_shares_embedding_model(host: tuple[SkillRegistryMixin, list[FakeRegistry]]) -> None:` | `packages/ai-parrot/tests/unit/test_skill_tenant_store.py:69` | 1 |
| `packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py` | MODIFY | `async def test_tenant_based_false_no_scan(agent_tree):` | `packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py:40` | 1 |
| `wiki/skills/skills.md` | MODIFY | `# Skills system: discovery, toolkits and mixin` | `wiki/skills/skills.md:6` | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Use a stable factory identity for the raw path. Only support the existing default backend settings in the first version. Send unsupported configurations through their existing private path. For a trusted named model, load through the same optional import as the private path. Reuse the current inference gate with a shared raw model identity. Hold the use pin in the worker itself and reserve queued work before scheduling.

### Known Risks / Gotchas

An async lock attached to a different loop can strand waiters. Use process-level synchronization around the shared result and loop-safe completion. Use `ValueError` for invalid configuration or dimension and `RuntimeError("skill_encoder_busy")` for exhausted or retiring entries; SkillRegistry catches only the latter and falls back to the private path. Avoid permanent strong references in the gate map. Expose a reuse boolean per acquisition, never the model or input text, to diagnostics.

### External Dependencies

No new dependency. Keep the optional sentence-transformers dependency at `packages/ai-parrot-embeddings/pyproject.toml:35` lazy.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
| --- | --- | --- | --- |
| M1 | Local encoder only | Default backend contract | A second backend provides compatible lifetime and encoding semantics |

## Decisions

```yaml
schema_version: 1
document_id: shared-embedding-model-registry
entries:
  - id: isolate-skill-state
    statement: Only the encoder and its inference capacity are shared. Each registry owns its own index and persistence.
    relation: constrains
    about: [skills, bots]
    targets: ["file:packages/ai-parrot/src/parrot/skills/store.py"]
    contradicts: []
    supersedes: []
    rationale: Model weights are reusable but retrieval state and indexes have separate owners.
    rejected_alternatives: ["Share the complete skill registry across tenants"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:c1234a0702600c05d0f1e755e997cd592ba2499b9f374bcdc5aa976c99936b3c evaluation_digest=sha256:f7fd6200452903d1535d2fdf2edb3819f0a82088b320f6d502112dc6f758994b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: concurrency, embeddings
- Targets resolved: 1/1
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
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "concurrency",
      "embeddings"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:f7fd6200452903d1535d2fdf2edb3819f0a82088b320f6d502112dc6f758994b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:c1234a0702600c05d0f1e755e997cd592ba2499b9f374bcdc5aa976c99936b3c",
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
    "structural_revision": "sha256:2c31d4f087e7d809e453fd60bfed3b8892b17231494e1973b689ec507a0a8979",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] What is reusable? The model and inference gate are shared, with private skill stores and FAISS indexes.
- [x] Default for `share_embedding_model`? Enabled (`True`) on `SkillRegistryMixin`; agents opt out with `False`. Standalone `SkillRegistry.configure` keeps `False` as its keyword default.
- [x] How is raw-encoder capacity bounded? Its own counter, separate from the wrapper LRU, capped by the same `EMBEDDING_REGISTRY_MAX_MODELS`; in-use entries are never evicted.
- [x] What happens when capacity is exhausted or the key is retiring? `SkillRegistry.configure` catches `skill_encoder_busy`, logs a warning and builds a private encoder; the agent never fails to start for capacity.
- [x] Which model names can be shared in v1? Any trusted name from agent settings with the default backend, device and precision; non-default options use the private path.

## 9. Design Research Cross-Check

Status: skipped (direct feature notes from the accepted discussion, with no accepted exploration file or completed intake record for the independent review).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
| --- | --- | --- | --- | --- |

## 10. Documentation

- **Policy**: required
- **Pages**: `wiki/skills/skills.md` — update. Document the default-on flag and how to opt out, injected models, supported name semantics, capacity errors, release and a two-agent verification recipe.
- **API modules**: `parrot.embeddings.registry`, `parrot.skills.store`, `parrot.skills.mixin`

## Worktree Strategy

- **Isolation**: per-spec. One feature worktree with a sub-worktree per task.
- **Module graph**: M2 → M1 for the lease contract. Independent modules can run concurrently.
- **Shared files**: None between modules. Coordinate skill-store observation changes with FEAT-1037.
- **Exclusive resources**: none. Tests use local fakes.
- **Cross-feature dependencies**: No prerequisite. FEAT-1037 consumes the reuse indicator when available.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-16 | Jesus Lara / Codex | Initial draft from the Verizon performance investigation. |
| 0.2 | 2026-12-15 | Jesus Lara / Claude | Resolved open questions (default on, separate capacity counter, private fallback on busy, any trusted name); status approved. |
