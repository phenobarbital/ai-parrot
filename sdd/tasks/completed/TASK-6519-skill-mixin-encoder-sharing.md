# TASK-6519: Enable sharing on agents and verify tenant isolation and resource use

**Feature**: FEAT-1035 — Shared Embedding Model Registry for Skills
**Spec**: `sdd/specs/shared-embedding-model-registry.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6518
**Assigned-to**: unassigned

## Context

A startup agent and freshly scoped bots each configure a store. Share compatible weights across live agents while preserving independent retrieval, tenant views and persistence. TASK-6518 introduces the store switch and the distinction between an owned lease and a borrowed pin.

## Scope

**Ladder**: R7 · reuses SkillRegistry.configure verified: packages/ai-parrot/src/parrot/skills/store.py:275 and tenant injection verified: packages/ai-parrot/src/parrot/skills/mixin.py:511. Does NOT Exist `share_embedding_model` (query `rg -n share_embedding_model packages/*/src -g "*.py"`) · est. 80 LOC (M2 total across the store and mixin tasks)

- Enable sharing by default on `SkillRegistryMixin`. Forward the configured model and the boolean to the parent store and preserve per-tenant injection.
- Cover normal teardown, partial setup, cancellation and persistence errors. Add an offline comparison for three overlapping sessions and a tenant-isolation regression.

**NOT in scope**: Changing store or singleton internals, adding public constructor arguments, changing tenant routing or measuring a production deployment.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | Forward the sharing default, borrow the parent pin and unwind stores safely |
| `packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py` | MODIFY | Test overlapping agents, offline measurements and tenant teardown |

## Codebase Contract (Anti-Hallucination)

Checked against `3054caf054`. TASK-6518 adds the keyword-only `share_embedding_model=False` parameter to `SkillRegistry.configure` and the internal `_encoder_lease` and `_borrowed_encoder_lease` fields. Verify these on the integration base. `psutil` is already declared in `packages/ai-parrot/pyproject.toml:77`.

### Verified Imports

```python
from parrot.skills.mixin import SkillRegistryMixin  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:52
from parrot.skills.store import SkillRegistry  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
from parrot.skills.store import create_skill_registry  # verified: packages/ai-parrot/src/parrot/skills/store.py:1027
import pytest
from pathlib import Path
from time import perf_counter
import psutil
```

### Existing Signatures to Use

```python
class SkillRegistryMixin:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:52
    async def _configure_skill_registry(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:475
    async def _configure_tenant_store_registries(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:511
    async def _cleanup_skill_registry(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:998
    def _resolve_skills_dir(self) -> Optional[Path]:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:428
class SkillRegistry:  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:275
    async def cleanup(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:1019
def create_skill_registry(namespace: str, persistence_path: str | None = None, redis_url: str | None = None, **kwargs) -> SkillRegistry:  # verified: packages/ai-parrot/src/parrot/skills/store.py:1027
def make_host(tmp_path, **kw):  # verified: packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py:29
async def test_tenant_based_false_no_scan(agent_tree):  # verified: packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py:40
```

### Does NOT Exist

- `share_embedding_model` is absent from `packages/ai-parrot/src/parrot/skills/mixin.py`. Add an attribute next to `skill_embedding_model`.
- The two new tests below are absent from `packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py`. Use the existing `make_host` test helper.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/skills/mixin.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_registry",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_tenant_store_registries",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._cleanup_skill_registry",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_skills_dir",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.configure",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.cleanup",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#create_skill_registry",
    "sym:packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py#make_host",
    "sym:packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py#test_tenant_based_false_no_scan"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Keep the factory and per-agent directory resolution. The root store owns the only lease in each agent. Reuse its resolved encoder object for all tenant stores. Give each child access to the parent pin solely for inference.

### Key Constraints

- Keep the disabled and already-configured early returns. Preserve tool registration, file discovery, tenant order and the injected object’s identity. Reject invalid flags with `ValueError` before acquiring resources.
- Each tenant keeps its own namespace, index and persistence path. Avoid acquiring an extra owner for a child. If no model is available, retain the optional-dependency behavior.
- On configuration failure clean up partially initialized stores too. Attempt every child before releasing the parent, reset references and propagate the original failure or cancellation. A second cleanup must be safe.
- Use local fakes, thread barriers and private temporary trees. Record per-session measurements without model contents or prompts. Use counts and identity as assertions. RSS and elapsed time are diagnostic.

### References in Codebase

`packages/ai-parrot/src/parrot/skills/mixin.py:88` defines the existing model setting. Lines 496 and 522–533 show parent configuration and child injection. `packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py:29` creates a host with skill setup disabled.

## Implementation Blueprint

### Steps (in order)

1. Add the default-on attribute and validate it before creating the parent so the store can make a single acquisition decision.
2. Propagate the resolved object and a borrowed pin to each child so work remains protected even during simultaneous cleanup.
3. Handle failed initialization and teardown through a common child-first path so a failing save cannot leak the parent owner.
4. Exercise shared and private runs with a single counting fake so the comparison isolates model construction from index creation.

### `packages/ai-parrot/src/parrot/skills/mixin.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc '    async def _configure_skill_registry(self) -> None:' packages/ai-parrot/src/parrot/skills/mixin.py)
# REPLACE — extend the existing method at `    async def _configure_skill_registry(self) -> None:` (verified: packages/ai-parrot/src/parrot/skills/mixin.py:475)
# Inside SkillRegistryMixin, adjacent to skill_embedding_model.
share_embedding_model: bool = True

async def _configure_skill_registry(self) -> None:
    """Configure one independent store per agent and share compatible encoders."""
    if not self.enable_skill_registry or self._skill_registry is not None:
        return
    # FILL IN: validate the flag and preserve existing namespace, path and factory setup (AC1).
    try:
        await self._skill_registry.configure(
            embedding_model=self.skill_embedding_model,
            share_embedding_model=self.share_embedding_model,
        )
        # FILL IN: retain tools, file discovery, tenant configuration and logging in order (AC4).
    except BaseException:
        # FILL IN: unwind initialized stores without masking cancellation or setup errors (AC3).
        raise

async def _configure_tenant_store_registries(self) -> None:
    """Borrow the global encoder for each independent tenant store."""
    # FILL IN: preserve guards, path selection and the existing per-tenant factory loop (AC4).
    # In that loop, before publishing each registry:
    # registry._borrowed_encoder_lease = getattr(self._skill_registry, "_encoder_lease", None)
    # await registry.configure(embedding_model=embedding_model)
    # FILL IN: unwind a failed child before propagating the error (AC3).

async def _cleanup_skill_registry(self) -> None:
    """Attempt all child cleanups, then release the owner and preserve errors."""
    # FILL IN: clear child references and reset the parent even if a save fails (AC3).
```

**Why**: The tenant already receives a resolved model. Using its parent’s pin keeps work alive without extending ownership beyond the agent.

### `packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -Fc 'async def test_tenant_based_false_no_scan(agent_tree):' packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py)
# AFTER — append tests after the complete function `async def test_tenant_based_false_no_scan(agent_tree):` (verified: packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py:40)
# Merge imports at module scope. Reuse pytest and Path.
from time import perf_counter
import psutil

@pytest.mark.asyncio
async def test_tenant_scope_cleanup(agent_tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate tenant retrieval and drain all children even on persistence failure."""
    host = make_host(agent_tree, tenant_based=True)
    host.enable_skill_registry = True
    # FILL IN: install a counting fake, block concurrent work, fail a child save and cancel setup in separate cases (AC2–4).

@pytest.mark.asyncio
@pytest.mark.parametrize("shared", [True, False])
async def test_two_agents_one_encoder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shared: bool,
) -> None:
    """Measure startup plus two live bots and verify the construction count."""
    # FILL IN: patch the trusted factory with one deterministic encoder factory per run (AC1).
    process = psutil.Process()
    agents = []
    try:
        for i in range(3):
            host = make_host(tmp_path / str(i))
            host.enable_skill_registry = True
            if not shared:
                host.share_embedding_model = False
            agents.append(host)
            start = perf_counter()
            await host._configure_skill_registry()
            elapsed = perf_counter() - start
            rss = process.memory_info().rss
            # FILL IN: report mode, session, cumulative constructions, elapsed seconds and RSS bytes (AC5).
        # FILL IN: assert model identities, distinct indexes and paths, scoped hits and totals 1 vs 3 (AC1, AC4).
    finally:
        # FILL IN: parameterize shutdown order and verify the survivor remains usable (AC3).
        for host in reversed(agents):
            await host._cleanup_skill_registry()
```

**Why**: Comparing live hosts in one process exercises actual reuse. Measuring after each configuration makes cold startup and later sessions distinguishable.

### FILL IN checklist

- [ ] Verify the inherited default, explicit opt-out, disabled setup and injected object precedence.
- [ ] Exercise tenant borrowing, partial setup, cancellation and child-first failure handling.
- [ ] Make the AC5 measurements visible with pytest capture disabled. Complete all assertions and remove planning markers.

## Acceptance Criteria

- [ ] AC1. Three overlapping agents create one compatible encoder by default and three with sharing disabled. Supplied objects retain caller ownership.
- [ ] AC2–3. Tenant inference observes the same four-worker bound and keeps active pins alive through cancellation. Failed setup and saves release every owner after work drains.
- [ ] AC4. Distinct FAISS indexes and persistence trees return only the expected skills, including after another agent closes.
- [ ] AC5. Both modes emit constructor count, configuration latency and RSS after each session. The comparison is deterministic for counts and identity.
- [ ] AC6. Existing and new offline mixin tests and lint pass.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py -q`

## Test Specification

- `test_tenant_scope_cleanup` checks tenant isolation, concurrent work, reverse cleanup, failures and repeat cleanup. Verify no residual owners or gate references once the worker exits.
- `test_two_agents_one_encoder` uses an offline fake with a known dimension. Run with `pytest packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py -k test_two_agents_one_encoder -s` to view all measurements. Exercise both close orders and verify the disabled and injected paths separately.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-6519`. Read the approved spec and verify dependencies in `sdd/tasks/index/shared-embedding-model-registry.json`.
2. Recheck the contracts, anchors and imports against the implementation base before editing. Account for changes introduced by prerequisites.
3. Follow the task lifecycle for assignment and status. Complete all blueprint gaps within the declared files and run the validation commands. Run the repository linter on both changed files.
4. Commit only the declared implementation files. Use `parrot sdd task finalize` with real completion evidence and the exact implementation HEAD for closeout.

## Completion Note


- Task: TASK-6519
- Feature: shared-embedding-model-registry
- Implementation SHA: 97223e4a38697fd6b4be5c7ca4ac2071e33ba332
- Closed at (UTC): 2026-12-16T03:04:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 395s · Tokens: 2242865 in / 17302 out |
