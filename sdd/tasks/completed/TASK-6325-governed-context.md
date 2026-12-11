# TASK-6325: Governed context — build_governed_context

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6321, TASK-6322
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6. The example assembles what the model is told about the caller's authorized
ontology inside `CompanyOntologyAgent.ontology_process` (agents/ontology_agent.py:446-526), using
company literals (`chapter`, `_CHAPTER_DESCRIPTIONS`, `_OPERATION_DESCRIPTIONS`, `dataset_names`,
`projects`, `policy.steps`, `policy.skill_names`). This task moves that assembly into a pure core
function driven by the YAML declarations: group descriptions from `governance.groups`, operation
descriptions and skills from `OperationDef`, allowed tools from `OperationDef.tools`, scope from
`GraphPolicy.scope` (Q2, AC39).

---

## Scope

**Ladder**: R3 · moves the context assembly of `ontology_process` (agents/ontology_agent.py:446-526); reuses `EnrichedContext` / `ContextEnvelope` (schema.py:586, :629) · est. ~100 LOC

- Create `packages/ai-parrot/src/parrot/knowledge/ontology/governed.py` with
  `build_governed_context(...)` exactly as the spec skeleton.
- Create `packages/ai-parrot/tests/knowledge/ontology/test_governed_context.py`.

**NOT in scope**: loading skills or knowledge (the caller passes them — TASK-6329); building the
bundle (TASK-6323); rendering the envelope into a prompt (`_format_envelope_context`, unchanged).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/governed.py` | CREATE | `build_governed_context` |
| `packages/ai-parrot/tests/knowledge/ontology/test_governed_context.py` | CREATE | unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.schema import ContextEnvelope, EnrichedContext, MergedOntology  # schema.py:629, :586, :454
from parrot.knowledge.ontology.principal import Principal                 # TASK-6320
from parrot.knowledge.ontology.policy import GraphPolicy                  # TASK-6321
from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle    # TASK-6322
```

### Existing Signatures to Use
```python
# knowledge/ontology/schema.py
class EnrichedContext(BaseModel):          # :586
    source: str = "none"
    graph_context: list[dict[str, Any]] | None = None
    vector_context: list[dict[str, Any]] | None = None   # leave None (AC18)
    tool_hint: str | None = None                           # rendered at intent_router.py:998
    intent: ResolvedIntent | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
class ContextEnvelope(BaseModel):          # :629, extra="forbid"
    state: Literal["ok", "disabled", "not_configured", "ambiguous", "entity_not_found",
                   "denied", "auth_required", "render_error", "tool_failed"]
    context: EnrichedContext | None
class MergedOntology(BaseModel):           # :454 — + operations: dict[str, OperationDef], governance: GovernanceDef | None (TASK-6319)
# OperationDef: group, description, skill: str | None, tools: list[ToolGrant(toolkit, method, ...)]
# GovernanceDef: groups: dict[str, str] (group -> description), group_entity, group_title_field, principal, ...

# TASK-6320 Principal: user_id, tenant_id, roles, channel, entity_key, record, login
# TASK-6321 GraphPolicy: policy_id, operation_id, revision, enabled, knowledge_ids, authorization, scope, max_rows
# TASK-6322 OntologyToolBundle: source_status: dict[str, str], authorized_tool_names: list[str]

# Behaviour being moved (read, do not import): agents/ontology_agent.py:446-526 —
#   knowledge row = {id, title, body, source}; caller row; tool_hint wording; metadata keys.
```

### Does NOT Exist
- ~~`parrot.knowledge.ontology.governed`~~ — created by this task
- ~~`GraphPolicy.skill_names`~~ / ~~`.steps`~~ / ~~`.chapter`~~ / ~~`.dataset_names`~~ / ~~`.projects`~~ — skills come from `OperationDef.skill`, tools from `OperationDef.tools`, scope from `GraphPolicy.scope`
- ~~`_CHAPTER_DESCRIPTIONS` / `_OPERATION_DESCRIPTIONS` in core~~ — descriptions are YAML declarations
- ~~a `mode` key in the caller row~~ — company-specific; the example passes it through `extra`
- ~~`OntologyCache` use~~ — the governed path neither reads nor writes it (spec §7)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/governed.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_governed_context.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#EnrichedContext",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#ContextEnvelope",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#MergedOntology"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Pure function: no I/O, no logging of bodies, deterministic ordering (groups sorted, operations
  sorted by `operation_id`, knowledge ids sorted).
- Authorized groups = sorted distinct `ontology.operations[p.operation_id].group` over `policies`.
- Per group: `skills` maps each distinct non-None `OperationDef.skill` of that group's authorized
  operations to its text in `skills` (skip names missing from `skills`); `knowledge` lists the
  knowledge docs referenced by that group's policies (skip missing ids).
- `source_status` per group = `bundle.source_status.get(group, "overview_only")`.
- `caller`: `tenant` (principal.tenant_id), `roles`, plus `entity_key` and `record` only when
  bound, plus `login` only when non-empty. No `user_id` echo beyond `login`.
- `extra` keys `caller`, `today`, `authorized_groups` → `ValueError` (reserved).

---

## Implementation Blueprint

### Steps (in order)
1. Write the module below — *why*: the signature is fixed by the spec skeleton.
2. Fill the group rows — *why*: AC16.
3. Fill tool_hint and metadata, keeping the example's wording — *why*: preserve live tool-choice behaviour.
4. Write the tests — *why*: AC16, AC39 (skills only from operations).

### `packages/ai-parrot/src/parrot/knowledge/ontology/governed.py` (CREATE)
```python
"""Governed ontology context for one authorized caller (FEAT-1007 M6)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import ContextEnvelope, EnrichedContext, MergedOntology

_RESERVED_EXTRA = frozenset({"caller", "today", "authorized_groups"})


def build_governed_context(
    *,
    ontology: MergedOntology,
    tenant_id: str,
    principal: Principal,
    policies: Mapping[str, GraphPolicy],
    knowledge: Mapping[str, dict[str, Any]],
    group_titles: Mapping[str, str],
    skills: Mapping[str, str],
    bundle: OntologyToolBundle,
    today: date,
    extra: Mapping[str, Any] | None = None,
) -> ContextEnvelope:
    """Return ``state='ok'`` with ``context.source='ontology'``.

    ``graph_context[0]`` = {caller, today, authorized_groups, **extra}; then one row per
    authorized group, sorted: group, title, description, source_status, knowledge, skills,
    operations (policy_id, operation_id, revision, description, scope, max_rows, allowed_tools
    as ``'<toolkit>.<method>'``). ``tool_hint`` names ``bundle.authorized_tool_names`` or states
    that no business tool is available. ``metadata``: tenant, groups, policy_ids, revisions,
    operations, skills, authorized_tools, source_status.

    Raises:
        ValueError: When ``extra`` uses a reserved key.
    """
    extra = dict(extra or {})
    reserved = _RESERVED_EXTRA.intersection(extra)
    if reserved:
        raise ValueError(f"extra uses reserved context keys: {sorted(reserved)}")
    governance = ontology.governance
    group_descriptions = governance.groups if governance is not None else {}
    caller: dict[str, Any] = {"tenant": principal.tenant_id, "roles": list(principal.roles)}
    # FILL IN: entity_key/record when bound; login when non-empty — bounded by Key Constraints
    groups = sorted({ontology.operations[p.operation_id].group for p in policies.values()})
    group_rows: list[dict[str, Any]] = []
    rendered_skills: set[str] = set()
    for group in groups:
        group_policies = sorted(
            (p for p in policies.values() if ontology.operations[p.operation_id].group == group),
            key=lambda p: p.operation_id,
        )
        # FILL IN: knowledge rows {id, title, body, source}; skills {name: text}; operations list;
        #          add rendered skill names to rendered_skills — bounded by AC16, AC39
        group_rows.append(
            {
                "group": group,
                "title": group_titles.get(group, group),
                "description": group_descriptions.get(group, ""),
                "source_status": bundle.source_status.get(group, "overview_only"),
                # FILL IN: "knowledge", "skills", "operations"
            }
        )
    graph_context = [
        {"caller": caller, "today": today.isoformat(), "authorized_groups": groups, **extra},
        *group_rows,
    ]
    # FILL IN: tool_hint — reuse the example wording (agents/ontology_agent.py:496-502), "chapter" -> "group"
    tool_hint = ""
    metadata: dict[str, Any] = {
        "tenant": tenant_id,
        "groups": groups,
        "policy_ids": sorted(p.policy_id for p in policies.values()),
        "revisions": {p.policy_id: p.revision for p in policies.values()},
        "operations": sorted(p.operation_id for p in policies.values()),
        "skills": sorted(rendered_skills),
        "authorized_tools": list(bundle.authorized_tool_names),
        "source_status": dict(bundle.source_status),
    }
    context = EnrichedContext(source="ontology", graph_context=graph_context, tool_hint=tool_hint, metadata=metadata)
    return ContextEnvelope(state="ok", context=context)
```
**Why this shape**: keyword-only signature fixed by the spec. `rendered_skills` is local and keeps
`metadata["skills"]` equal to what the model actually sees.

### `packages/ai-parrot/tests/knowledge/ontology/test_governed_context.py` (CREATE)
```python
"""FEAT-1007 M6: governed context."""

from __future__ import annotations

from datetime import date

import pytest

from parrot.knowledge.ontology.governed import build_governed_context
from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal

# FILL IN: a two-group MergedOntology built with OntologyMerger().merge_definitions([...]) and two GraphPolicy rows


def test_governed_context_shape() -> None: ...                  # FILL IN: caller row, sorted group rows, title fallback, tool hint both ways, metadata keys, vector_context None
def test_governed_context_skills_from_operations() -> None: ... # FILL IN: only authorized operations' OperationDef.skill rendered; reserved extra keys -> ValueError
```

### FILL IN checklist
- [ ] caller fields; bounded by Key Constraints
- [ ] knowledge / skills / operations per group; bounded by AC16, AC39
- [ ] tool_hint wording; bounded by the example text
- [ ] two tests with real bodies

---

## Acceptance Criteria

- [ ] AC16: the governed context lists, per authorized group, its knowledge, skills, operations and source status, and names the turn's tools in `tool_hint`.
- [ ] AC39 (context half): skills come only from `OperationDef.skill`.
- [ ] AC41 (context half): a missing title falls back to the group id.
- [ ] AC21: no import of `sqlite_store` / `graph_store`.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_governed_context.py -q`

---

## Test Specification

See the CREATE block above (spec §4, M6 rows).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug declarative-ontology-agent --feature-id FEAT-1007`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/declarative-ontology-agent.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6325 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6325
- Feature: declarative-ontology-agent
- Implementation SHA: a77ef383c5f8019de7fada70d229f862243ac6c3
- Closed at (UTC): 2026-12-11T00:27:19+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 155s · Tokens: 124407 in / 15878 out |
