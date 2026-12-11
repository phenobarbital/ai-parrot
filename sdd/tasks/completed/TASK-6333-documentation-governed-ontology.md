# TASK-6333: Documentation — ontology-governed-operations.md and ontology-agent.md

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6332
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 9 and §10 Documentation (`docs.policy: required`). After the core (M1–M7, M10) and
the example migration (M8) land, the wiki must describe the declarative model and the new agent.
The existing page `wiki/bots/agents/ontology-agent.md` still describes the removed selection flow
(single operation catalog, persisted policy steps, `CompanySelection`, `__company_op_` triggers) —
21 occurrences of obsolete names; AC23 requires none to remain outside `sdd/`.

---

## Scope

**Ladder**: R7 · `wiki/bots/agents/ontology-agent.md` (existing page) · docs

- Create `wiki/knowledge/ontology-governed-operations.md` from `sdd/templates/techwiki-page.md`:
  YAML reference for `governance` and `operations` (including `group_entity` / `group_title_field`
  and YAML-only skills), trust split (session identity vs graph binding), compatible shared grants,
  the guard kinds (`allowed_from`, `principal_argument`, `max_rows_argument`, named guards), toolkit
  factory ownership (`ToolBuildRequest.local_managers`), preserved framework gates, terminal errors,
  and verified seed publication (`GraphSeedLoader` marker protocol).
- Update `wiki/bots/agents/ontology-agent.md`: building an agent on `OntologyAgent`, the one-scope
  `invoke` and the classification hook, identity/prompt reuse, demo-only aliases with tenant
  restrictions, cancellation cleanup; remove every obsolete name.
- Public API links use `ref:<module>` for the seven API modules of §10.

**NOT in scope**: code changes; other wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/knowledge/ontology-governed-operations.md` | CREATE | declarative operations reference |
| `wiki/bots/agents/ontology-agent.md` | MODIFY | rewrite around `OntologyAgent` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Modules the pages document (all created by this feature):
parrot.bots.ontology                       # OntologyAgent — TASK-6328/6329
parrot.bots.mixins.ontology_tools          # OntologyTurnToolsMixin — TASK-6324
parrot.knowledge.ontology.policy           # GraphPolicy, PolicyCatalog, PolicyGraphError — TASK-6321
parrot.knowledge.ontology.guarded_tools    # PolicyGuardedTool, OntologyToolBundle, OntologyToolBuilder, ToolBuildRequest, SourceUnavailable — TASK-6322/6323
parrot.knowledge.ontology.governed         # build_governed_context — TASK-6325
parrot.knowledge.ontology.principal        # Principal, PrincipalResolver, principal_from_ambient — TASK-6320
parrot.knowledge.ontology.seed             # GraphSeedLoader, StaleSeedError — TASK-6326
```

### Existing Signatures to Use
```text
wiki/bots/agents/ontology-agent.md — anchor `# Ontology company agent` (verified: ontology-agent.md:6, occurrences 1)
sdd/templates/techwiki-page.md — sections: Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas, Related
agents/ontology_agent/company.ontology.yaml — the migrated YAML (TASK-6332): quote it, do not invent fields
```

### Does NOT Exist
- ~~`OperationSelector`~~, ~~`PolicyExecutor`~~, ~~`OntologyRAGMixin.run_operation`~~, ~~`trust_session_identity`~~, ~~`OperationDef.plane`~~, ~~`OperationDef.steps`~~ — never built; do not document them
- ~~`GraphPolicy.skill_names`~~ — rejected; skills come from `OperationDef.skill`
- ~~core principal aliases~~ — demo aliases are example-only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/knowledge/ontology-governed-operations.md", "action": "CREATE"},
    {"path": "wiki/bots/agents/ontology-agent.md", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Write from the merged code, not from the spec: read each module before describing it.
- Repository files outside `wiki/` are linked with commit-pinned GitHub URLs (template rule).
- After editing: `git grep -n -e '__company_op_' -e CompanyPolicyExecutor -e CompanySelection -- . ':!sdd'` returns nothing (AC23).

---

## Implementation Blueprint

### Steps (in order)
1. Read the seven modules and the migrated company YAML — *why*: document what exists.
2. Create the reference page from the template — *why*: AC26.
3. Rewrite the agent page; keep its frontmatter keys — *why*: AC26, AC23.
4. Run the techwiki check and the AC23 grep — *why*: validation.

### `wiki/knowledge/ontology-governed-operations.md` (CREATE)
```markdown
---
title: Ontology-governed operations
summary: Declare operations, tool grants and guards in the ontology YAML; tools are granted per turn.
---

# Ontology-governed operations

## Purpose
<!-- FILL IN: the declarative model in one paragraph; who authorizes (graph policy) vs who declares (YAML) -->

## Public API
- [`OntologyAgent`](ref:parrot.bots.ontology) — agent whose business tools are granted per turn
- [`OntologyTurnToolsMixin`](ref:parrot.bots.mixins.ontology_tools) — request-local tool scope
- [`PolicyCatalog`](ref:parrot.knowledge.ontology.policy) — authorized policies of a principal
- [`OntologyToolBuilder`](ref:parrot.knowledge.ontology.guarded_tools) — guarded tools of one turn
- [`build_governed_context`](ref:parrot.knowledge.ontology.governed) — context the model receives
- [`PrincipalResolver`](ref:parrot.knowledge.ontology.principal) — binds the session caller to its entity
- [`GraphSeedLoader`](ref:parrot.knowledge.ontology.seed) — validated, verified seed publication

## Configuration & Parameters
<!-- FILL IN: governance and operations keys; ToolGrant fields; shared-grant compatibility; skills -->

## Usage Examples
<!-- FILL IN: a minimal two-operation YAML + an OntologyAgent subclass with toolkit/guard factories -->

## Gotchas
<!-- FILL IN: two enforcement layers; self-service needs the entity; unguarded grants warn; seed revision bumps -->

## Related
- [Ontology agent](../bots/agents/ontology-agent.md) — the company example built on this model
```

### `wiki/bots/agents/ontology-agent.md` (MODIFY)
```markdown
<!-- REPLACE the body below the frontmatter (anchor `# Ontology company agent`, ontology-agent.md:6).
     Update the frontmatter `summary` to the governed-tools model. -->
<!-- FILL IN: Purpose; building an agent (class attributes, factories, configure); turn cycle
     (one-scope invoke, classification hook, terminal graph branch); identity and prompt layers;
     demo-only aliases (demo mode + HTTP + same tenant); cleanup and cancellation; the company example. -->
```

### FILL IN checklist
- [ ] reference page sections
- [ ] agent page rewrite with no obsolete names

---

## Acceptance Criteria

- [ ] AC26: both pages exist and pass `parrot sdd techwiki check`.
- [ ] AC23 (docs half): no `__company_op_`, `CompanyPolicyExecutor` or `CompanySelection` outside `sdd/`.

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/declarative-ontology-agent.spec.md --root .`

---

## Test Specification

Documentation task — validated by the techwiki check (spec §10).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug declarative-ontology-agent --feature-id FEAT-1007`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/declarative-ontology-agent.json`
4. **Verify the Codebase Contract** before writing anything; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `FILL IN`
7. **Verify** all acceptance criteria — run the Validation Commands
8. **Commit** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6333 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6333
- Feature: declarative-ontology-agent
- Implementation SHA: ba36048704b2742d76a76148624b44d54ac9aa1f
- Closed at (UTC): 2026-12-11T01:16:38+00:00
- Fix commits: ba36048704b2742d76a76148624b44d54ac9aa1f

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: glm5 · Backend: nova · Model: zai.glm-5 · Attempts: 1 · Duration: 205s · Tokens: 512216 in / 5875 out · Review fix: doc examples corrected (coder-feedback:9a61e51d8330b44f7b7ddf94) |
