# TASK-6520: Documentation — wiki/skills/skills.md

**Feature**: FEAT-1035 — Shared Embedding Model Registry for Skills
**Spec**: `sdd/specs/shared-embedding-model-registry.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6517, TASK-6518, TASK-6519
**Assigned-to**: unassigned

## Context

Operators need to know which settings allow encoder reuse, which resources remain private and how to verify the behavior. §10 requires updating the existing skills page after all three runtime tasks land.

## Scope

**Ladder**: Documentation required by §10. M1 and M2 supply the interfaces. No additional runtime code.

- Update `wiki/skills/skills.md` using `sdd/templates/techwiki-page.md`. Document the mixin and standalone defaults, trusted names, explicit injection, opt-out and capacity fallback.
- Add a two-agent verification recipe, shutdown behavior and the reproducible offline measurement command from TASK-6519.

**NOT in scope**: Runtime changes, new pages, dependency changes and performance guarantees.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/skills/skills.md` | MODIFY | Configuration, ownership, fallback and reproducible verification |

## Codebase Contract (Anti-Hallucination)

Checked against `3054caf054`. Verify the final `SkillEncoderLease` and busy signal from TASK-6517, `SkillRegistry.configure` and release paths from TASK-6518, and the flag and test name from TASK-6519 against the merged worktree.

### Verified Imports

```python
from parrot.skills.mixin import SkillRegistryMixin  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:52
from parrot.skills.store import SkillRegistry  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
from parrot.embeddings.registry import EmbeddingRegistry  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
```

### Existing Signatures to Use

```python
class SkillRegistryMixin:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:52
    async def _configure_skill_registry(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:475
    async def _cleanup_skill_registry(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/mixin.py:998
class SkillRegistry:  # verified: packages/ai-parrot/src/parrot/skills/store.py:198
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:275
    async def cleanup(self) -> None:  # verified: packages/ai-parrot/src/parrot/skills/store.py:1019
class EmbeddingRegistry:  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:55
    def instance(cls, max_models: int = None) -> "EmbeddingRegistry":  # verified: packages/ai-parrot/src/parrot/embeddings/registry.py:104
```

### Does NOT Exist

- `share_embedding_model` and `acquire_skill_encoder` are absent at the base revision. Only document the signatures delivered by the prerequisites.
- There is no shared tenant index or cross-process model cache.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/skills/skills.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_registry",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._cleanup_skill_registry",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.configure",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.cleanup",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.instance"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Keep the page’s YAML metadata, H1 and section order. Extend the existing attribute table and examples. Use the existing `ref:` link style for the three modules in §10.

### Key Constraints

- Keep the page in English. Use supported agent attributes and store keywords, without exposing internal lease fields as configuration.
- Explain that the feature shares compatible weights and their inference limit within one process. Indexes, permissions, skills and persistence remain independent.
- Give expected construction counts for overlapping lifetimes. Separate diagnostic timings and RSS from acceptance criteria and avoid promises about production memory savings.

### References in Codebase

`wiki/skills/skills.md:31` (public API), `:144` (mixin attributes), `:168` (setup), `:184` (tenants), `:195` (examples) and `:283` (gotchas). Follow the structure of `sdd/templates/techwiki-page.md`.

## Implementation Blueprint

### Steps (in order)

1. Check all merged public signatures so the page describes the delivered default and opt-out.
2. Extend the attribute table and lifecycle guidance to distinguish standalone, agent and injected ownership.
3. Walk through the verification recipe and run the wiki checker to confirm the documented behavior and references.

### `wiki/skills/skills.md` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fc '# Skills system: discovery, toolkits and mixin' wiki/skills/skills.md)
# UPDATE — retain the heading at `# Skills system: discovery, toolkits and mixin` (verified: wiki/skills/skills.md:6)
# Keep frontmatter and all existing sections. Merge the following into the indicated sections.
## Public API
[SkillRegistryMixin](ref:parrot.skills.mixin)
[SkillRegistry](ref:parrot.skills.store)
[EmbeddingRegistry](ref:parrot.embeddings.registry)

### `SkillRegistryMixin` attributes
| `share_embedding_model` | `True` | Reuse a compatible local encoder in this process. Set to `False` for a private encoder. |
# FILL IN: expand the existing skill_embedding_model row with trusted names and injection (AC1).

### What `configure()` wires up
Standalone `SkillRegistry.configure` defaults to `share_embedding_model=False`.
# FILL IN: describe explicit opt-in, supported defaults, tenant ownership and cleanup (AC1–3).

## Usage Examples
### Verify encoder sharing
# FILL IN: give two simultaneous agents separate directories and independent skills (AC4).
# FILL IN: run the TASK-6519 comparison and explain its three-session output (AC5).

## Gotchas
# FILL IN: describe capacity, retirement, warning, private fallback and dimension mismatch (AC3–4).
# Remove all editorial instructions before validating the page (AC6).
```

**Why**: The existing configuration and usage sections are where operators choose model settings and verify isolation. Keeping the page intact preserves its discovery and routing guidance.

### FILL IN checklist

- [ ] Verify the final API links and remove all planning markers.
- [ ] Show the trusted default, a supported name, explicit opt-out and caller-owned object handling.
- [ ] Provide expected results and a repeatable comparison command with cleanup instructions.

## Acceptance Criteria

- [ ] AC1–2. The page distinguishes defaults, trusted names with default backend/device/precision, private non-default settings and caller-owned injected models.
- [ ] AC3–4. Explain the separate raw cap from `EMBEDDING_REGISTRY_MAX_MODELS`, warning and private fallback for busy or retiring keys, release after child cleanup and in-flight work, and dimension errors that preserve saved files.
- [ ] AC5. A two-agent recipe verifies one load and isolated retrieval. The comparison command explains one versus three constructors and reports per-session latency and RSS.
- [ ] AC6. The required techwiki validation passes with only the declared page edited.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/shared-embedding-model-registry.spec.md --root .`

## Test Specification

- Inspect rendered headings, attribute table and API links. Replay the two-agent recipe with separate stores and verify a surviving agent remains usable after the first closes.
- Verify the example command against `pytest packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py -k test_two_agents_one_encoder -s` on the implementation branch. Run the wiki check from the worktree root.

## Agent Instructions

1. Work in the feature worktree provisioned by `$sdd-start TASK-6520`. Read the approved spec and verify dependencies in `sdd/tasks/index/shared-embedding-model-registry.json`.
2. Recheck the contracts, anchors and imports against the implementation base before editing. Account for changes introduced by prerequisites.
3. Follow the task lifecycle for assignment and status. Complete all blueprint gaps within the declared files and run the validation commands. Check the rendered examples and links.
4. Commit only the declared implementation files. Use `parrot sdd task finalize` with real completion evidence and the exact implementation HEAD for closeout.

## Completion Note


- Task: TASK-6520
- Feature: shared-embedding-model-registry
- Implementation SHA: 20302157cbcbeb77507a013145a59fc9dfa13b29
- Closed at (UTC): 2026-12-16T03:08:04+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
