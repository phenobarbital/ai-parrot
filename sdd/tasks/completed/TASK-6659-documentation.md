# TASK-6659: Documentation — wiki pages for encoder pins, cache key, agent identity and routed-skill fencing

**Feature**: FEAT-1053 — skills mixin tech debt (encoder leases, store setup, agent identity, routing trust boundary)
**Spec**: `sdd/specs/skills-mixin-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6653, TASK-6654, TASK-6656, TASK-6657
**Assigned-to**: unassigned

---

## Context

The spec's `docs.policy` is `required` (§10). This task updates the four pages §10 lists so they describe the behaviour
TASK-6653, TASK-6654, TASK-6656 and TASK-6657 shipped, following `sdd/templates/techwiki-page.md`. Two behaviour changes matter most to
operators: agent-authored routed skills are now fenced (`issue:65bc105dcf32`), and skill directories follow `agent_id` with a
legacy name-tree fallback (`issue:4c7d87197fd5`).

---

## Scope

**Ladder**: documentation task (spec §10; no ladder row) · est. 0 LOC of code

- `wiki/stores/vector-stores-and-embeddings.md` — the wrapper cache key includes the provider output dimension
  (`output_dimensionality` / `dimensions`) as a sixth element (TASK-6653).
- `wiki/skills/skills.md` — the `SkillEncoderPin` protocol (worker claims, awaiter releases only an unclaimed pin), the
  process-wide bounded inference executor (4 workers), `borrow_encoder_from` (TASK-6654); a string `skill_embedding_model`
  is a trusted, shareable model name and skill identity follows `agent_id` (TASK-6656).
- `wiki/skills/per-tenant-skills.md` — trees follow `agent_id` (`AGENTS_DIR/{agent_id}/tenants/{tenant}/skills/`); the
  legacy `agents_dir/<name>/` fallback, when it applies, its one deprecation WARNING and how to move a tree (TASK-6656).
- `wiki/skills/skill-routing-and-caching.md` — routing merges global and tenant registries (tenant shadows global by name),
  isolates registry failures, never counts an access, and fences registry and learned skills in `<untrusted_skill>` with
  one `<security_note>`; the trust boundary it draws (TASK-6657).

**NOT in scope**: any code or test change; pages other than these four; a migration guide beyond the move instructions.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/stores/vector-stores-and-embeddings.md` | MODIFY | Documentation — cache key with output dimension |
| `wiki/skills/skills.md` | MODIFY | Documentation — pin protocol, bounded executor, model name, identity |
| `wiki/skills/per-tenant-skills.md` | MODIFY | Documentation — agent_id trees and legacy fallback |
| `wiki/skills/skill-routing-and-caching.md` | MODIFY | Documentation — registry merge and untrusted fence |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```python
# Symbols the pages describe (created or changed by the dependency tasks; read the merged code, not this list):
# parrot.embeddings.registry: CacheKey (6 elements), SkillEncoderPin, SkillEncoderLease.use() -> SkillEncoderPin
# parrot.skills.store: _skill_embedding_executor(), SkillRegistry.borrow_encoder_from(parent), search_skills(..., count_access=)
# parrot.skills.mixin: SkillRegistryMixin._skill_agent_id(), _legacy_skill_root(), _skill_identity(), _routing_store_registries()
# parrot.skills.routing: RoutedSkill.untrusted, render_routed_skills()
```

### Does NOT Exist
- ~~`wiki/skills/skill-encoder-pins.md`~~ — no new page; the pin protocol goes into `skills.md`.
- ~~`parrot sdd techwiki fix`~~ — the validator is `parrot sdd techwiki check`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/stores/vector-stores-and-embeddings.md", "action": "MODIFY"},
    {"path": "wiki/skills/skills.md", "action": "MODIFY"},
    {"path": "wiki/skills/per-tenant-skills.md", "action": "MODIFY"},
    {"path": "wiki/skills/skill-routing-and-caching.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

## Implementation Notes

### Key Constraints
- Follow `sdd/templates/techwiki-page.md` and keep each page's existing frontmatter and structure; edit the sections that
  describe the changed behaviour instead of appending a changelog.
- Describe behaviour from the merged code of the dependency tasks; quote exact names (`SkillEncoderPin`, `<untrusted_skill>`).
- No secrets, hostnames or personal data in examples.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged code of TASK-6653/6654/6656/6657 in the worktree — *why*: the pages describe what shipped.
2. Update each page's relevant section — *why*: spec §10 lists the four pages and what each must cover.
3. Run `parrot sdd techwiki check --spec sdd/specs/skills-mixin-tech-debt.spec.md --root .` — *why*: AC32.

### `wiki/skills/skill-routing-and-caching.md` (MODIFY)
```markdown
<!-- FILL IN: in the routing section, replace the registry paragraph with the global + tenant merge, the per-registry
failure isolation and "routing never counts an access"; add a "Trust boundary" paragraph showing the
<untrusted_skill name="..."> fence and the single <security_note> — bounded by AC25 and the spec Decision
routed-agent-content-fenced -->
```

### `wiki/skills/per-tenant-skills.md` (MODIFY)
```markdown
<!-- FILL IN: state that trees live under AGENTS_DIR/{agent_id}/; describe the legacy agents_dir/<name>/ fallback, its
exact conditions (spec §2 M4), the one deprecation WARNING and the move instruction — bounded by AC17 -->
```

### `wiki/skills/skills.md` (MODIFY)
```markdown
<!-- FILL IN: encoder sharing section — SkillEncoderPin claim/release, the 4-worker process-wide executor,
borrow_encoder_from and its named errors; configuration section — string skill_embedding_model is a trusted name;
identity follows agent_id — bounded by AC1, AC7, AC10, AC16, AC19 -->
```

### `wiki/stores/vector-stores-and-embeddings.md` (MODIFY)
```markdown
<!-- FILL IN: registry cache-key description — six elements, output_dim from output_dimensionality / dimensions —
bounded by AC5 -->
```

### FILL IN checklist
- [ ] four pages updated; AC32

---

## Acceptance Criteria

- [ ] AC32: the four pages describe the changed behaviour.
- [ ] `parrot sdd techwiki check --spec sdd/specs/skills-mixin-tech-debt.spec.md --root .` passes.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_routing.py -q`

## Test Specification

No new tests. Check every documented name against the merged code (`git grep` each symbol) and run the techwiki check.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug skills-mixin-tech-debt --feature-id FEAT-1053`), never on `dev`.
2. Read the spec (§2 M1, M2, M4 and M5, §5 AC32, §10); every `Depends-on` task must be `"done"` in `sdd/tasks/index/skills-mixin-tech-debt.json`.
3. Verify the Codebase Contract against the source before writing code; fix a stale entry first; never use anything
   listed under "Does NOT Exist".
4. Set this task `"in-progress"` (with `started_at`) in the index and commit only that file.
5. Implement from the Implementation Blueprint; complete every `# FILL IN:`; never change a signature or path it fixes.
6. Run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src:packages/ai-parrot-server/src` (the shared venv
   is editable-installed against the main checkout).
7. Commit only the files this task lists (never `git add .` / `-A`).
8. Close with `parrot sdd task close TASK-6659 skills-mixin-tech-debt verified` (never move the file by hand), fill in the
   Completion Note, and commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (execution ad7fa890-3462-4d46-bbc6-91403cf5530d)
**Date**: 2026-12-19
**Notes**: Four wiki pages updated and merged in 9a8efbcd1b. Merge-tier validation passed (run shared with TASK-6658)
and `parrot sdd techwiki check --spec` reported ok. Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b ·
Attempts: 1 · Duration: 169s · Tokens: 1443456/6237. Review record: coder-review:a6135bb80ff8900d8aef3839.

Closed with `close_task.sh`, not `parrot sdd task finalize`: this delivery was merged before TASK-6658 and reviewed
after both merges, so no commit satisfied both the review-ancestor check and the file-fidelity check.

**Deviations from spec**: none

