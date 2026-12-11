# TASK-6330: End-to-end — governed OntologyAgent on SQLite

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6329
**Assigned-to**: unassigned

---

## Context

Spec §4 Integration Tests, row `test_ontology_agent_end_to_end_sqlite`. The unit tests of M1–M7
and M10 use fakes; this test runs the whole governed path on the real SQLite graph store and a fake
LLM client, before the company example is migrated (TASK-6332): a minimal two-operation ontology,
seeded by `GraphSeedLoader`, served by an `OntologyAgent` built only from YAML declarations and
toolkit factories.

---

## Scope

**Ladder**: R7 · reuses the fixtures `governed_ontology_dir`, `bound_principal`, `recording_toolkit` (TASK-6328) and `SQLiteOntologyGraphStore` through `create_ontology_graph_store("sqlite", root=...)` (contracts.py:187) · est. ~120 LOC (test only)

- Add `test_ontology_agent_end_to_end_sqlite` to `packages/ai-parrot/tests/bots/test_ontology_agent.py`,
  covering in one scenario:
  1. no bound identity → `denied` context, the client receives no tools;
  2. a caller with the gating role → the role-gated tool reaches the client; without the role it
     does not;
  3. the self-service tool, called by the model with another employee's key → `PermissionError`
     from the guard, the inner toolkit method is never called; with the caller's own key it runs;
  4. after each `ask` / `invoke` the request toolkit's `_close` ran (tools released after the turn).

**NOT in scope**: production code changes. If the scenario exposes a defect in M1–M7/M10, record it
in the Completion Note and stop — do not fix it here.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/bots/test_ontology_agent.py` | MODIFY | add the end-to-end test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.ontology import OntologyAgent                                   # TASK-6328
from parrot.knowledge.ontology.guarded_tools import ToolBuildRequest             # TASK-6323 (factory argument)
from parrot.tools.ambient_context import bind_ambient_permission_context         # ambient_context.py:22
from parrot.tools.toolkit import AbstractToolkit                                 # toolkit.py:232
```

### Existing Signatures to Use
```python
# knowledge/ontology/contracts.py
def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore   # :187 — "sqlite" -> SQLiteOntologyGraphStore(root=...)
# tools/toolkit.py
class AbstractToolkit:                       # :232 — auto_open, _open(), _close() (:451)
# TASK-6328 fixtures in tests/bots/test_ontology_agent.py: governed_ontology_dir, bound_principal, recording_toolkit
# TASK-6324: OntologyTurnToolsMixin.execute_llm_call passes llm_kwargs["tools"] — assert on the recording client
# A recording client double that executes one requested tool call: model it on the client double in
#   packages/ai-parrot/tests/bots/test_ontology_company_agent.py (test_ontology_tool_policy_guardrails, :372)
```

### Does NOT Exist
- ~~a live LLM in this test~~ — use the recording client double
- ~~ArangoDB~~ — SQLite only
- ~~new fixtures outside `test_ontology_agent.py`~~ / ~~a new `conftest.py`~~ — reuse TASK-6328's fixtures

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/bots/test_ontology_agent.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- One test function, several `ask`/`invoke` calls, each under its own
  `bind_ambient_permission_context` binding (or `permission_context=` for `invoke`).
- Assert on observable effects only: tools handed to the client, the inner method's call log,
  `_close` counts, envelope/prompt text. Do not reach into private attributes beyond the turn
  state helpers the mixin exposes.

---

## Implementation Blueprint

### Steps (in order)
1. Re-read TASK-6328's fixtures and make the seed hold two employees (E1 with the gating role, E2 without) — *why*: steps 2 and 3 need both.
2. Write the test — *why*: spec integration row.

### `packages/ai-parrot/tests/bots/test_ontology_agent.py` (MODIFY)
```python
# AFTER — append at the end of the file (after the turn tests added by TASK-6329)
@pytest.mark.asyncio
async def test_ontology_agent_end_to_end_sqlite(governed_ontology_dir, recording_toolkit) -> None:
    """Denied without identity; role-gated tool only with the role; self-service guard; tools released."""
    # FILL IN: build and configure the agent on SQLite (graph_options={"root": tmp_path / "graph"})
    # FILL IN: (1) no identity — denied, no tools
    # FILL IN: (2) E1 with role — role-gated tool present; E2 without role — absent
    # FILL IN: (3) self-service tool with E2's key as E1 (not role-authorized for it) — guard denies, inner not called; own key runs
    # FILL IN: (4) _close count incremented after each turn
    # FILL IN: await agent.shutdown()
```

### FILL IN checklist
- [ ] scenario steps 1-4 with real assertions

---

## Acceptance Criteria

- [ ] The end-to-end scenario passes on SQLite with a fake client.
- [ ] AC7, AC8, AC13, AC33 hold end to end.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_agent.py::test_ontology_agent_end_to_end_sqlite -q`

---

## Test Specification

`test_ontology_agent_end_to_end_sqlite` — spec §4 Integration Tests.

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
9. **Close the task** with `parrot sdd task close TASK-6330 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6330
- Feature: declarative-ontology-agent
- Implementation SHA: cd3af170a18dda79c7c452cbb4c201fa982f9030
- Closed at (UTC): 2026-12-11T01:11:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 373s · Tokens: n/a |
