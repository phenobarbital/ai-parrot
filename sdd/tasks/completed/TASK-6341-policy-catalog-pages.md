# TASK-6341: PolicyCatalog — hydrated, fail-closed knowledge

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6339
**Assigned-to**: unassigned

---

## Context

Spec Module 3 (§3). FEAT-1007's `PolicyCatalog.knowledge()` reduces the knowledge documents a governed operation
references to `id`/`title`/`body`/`source`. With plane references, those documents may carry only a `plane_ref`;
this task adds the optional `pages` keyword so `knowledge()` hydrates them first, and makes ANY degradation fail the
turn closed — even for an optional page plane (decision `governance-reads-fail-closed`, AC16).

> **Cross-feature dependency — FEAT-1007 (merged, PR #2347).** `policy.py` and `test_policy_catalog.py` are on
> `dev`. Every anchor below was re-verified against the merged files on 2026-12-11 (both `grep -c` counts are 1).
> Wherever a block below still says "UNVERIFIED", read it as verified on that date. Shape FEAT-1007 shipped:
> - `knowledge()` has **no intermediate list**: it reads `rows = await self._documents.get_all_nodes(...)`, then
>   reduces each matching row inside one `for row in rows:` loop into `documents[str(key)] = {...}`
>   (`key = row.get(key_field)`, kept when `str(key) in wanted`). Split it: first collect the matching rows
>   (keeping each row's key), hydrate that list as ONE batch, check the outcome, then reduce.
> - `test_policy_catalog.py` has **no pytest fixtures and no SQLite store**: it uses the module helpers
>   `_FakeDocuments`, `_tenant_ctx(**governance_overrides)`, `_principal(...)` and `_policy_row(**overrides)`;
>   the existing knowledge test is `test_catalog_knowledge_reduces_and_omits_missing`. Reuse those helpers.

---

## Scope

**Ladder**: R6 · reuses `PolicyCatalog.knowledge` / `PolicyGraphError` (FEAT-1007 M3) and `PlanePageResolver.hydrate` (TASK-6339) · est. ~25 LOC

- Add the keyword-only `pages: PlanePageResolver | None = None` to `PolicyCatalog.__init__` (its only signature change).
- In `knowledge()`: hydrate the referenced documents as ONE batch before reducing fields; `PlaneUnavailableError`
  → `PolicyGraphError`; `HydrationResult.degraded` or any `page_unavailable` row → `PolicyGraphError`.
  With `pages=None` keep FEAT-1007 behaviour exactly.
- Tests in `test_policy_catalog.py`.

**NOT in scope**: `authorized()` and `groups()` (no change: a federated store already gives them layered, strict
reads); `PrincipalResolver`; the agent turning `PolicyGraphError` into `tool_failed` (FEAT-1007 already does).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` | MODIFY | `pages` keyword; hydrated fail-closed `knowledge()` |
| `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py` | MODIFY | Hydration and degradation tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.pages import HydrationResult, PlanePageResolver   # TASK-6339
from parrot.knowledge.ontology.federated_store import PlaneUnavailableError      # TASK-6337
# FEAT-1007 (unverified until it merges — confirm with grep before use):
from parrot.knowledge.ontology.policy import PolicyCatalog, PolicyGraphError, GraphPolicy
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/policy.py — FEAT-1007 M3 skeleton, UNVERIFIED
class PolicyGraphError(ValueError): ...
class PolicyCatalog:
    def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None
        """Raises PolicyGraphError when the merged ontology has no governance section."""
    async def authorized(self, principal: Principal) -> dict[str, GraphPolicy]      # reads get_all_nodes(policy collection)
    def role_authorized(self, policy: GraphPolicy, principal: Principal) -> bool
    async def knowledge(self, policies: Iterable[GraphPolicy]) -> dict[str, dict[str, Any]]
        """Knowledge documents referenced by the policies, keyed by _key, each reduced to id, title, body,
        source. A referenced id with no document is omitted."""
    async def groups(self) -> dict[str, dict[str, Any]]

# TASK-6339
class HydrationResult(BaseModel): rows: list[dict[str, Any]]; degraded: bool = False
class PlanePageResolver:
    async def hydrate(self, rows: list[dict[str, Any]]) -> HydrationResult   # raises PlaneUnavailableError
```

### Does NOT Exist
- ~~`PolicyCatalog.resolve`~~, ~~`OperationDef.plane`~~, ~~a traversal pattern per policy~~ — dropped from FEAT-1007 v0.5
- ~~a second hydration call per document~~ — one batch per `knowledge()` call
- ~~any change to `authorized()` / `groups()` signatures~~ — spec §5: only the optional `pages` keyword changes

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/policy.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Check the outcome BEFORE projecting to `id`/`title`/`body`/`source`: projection would drop the
  `page_unavailable` marker (spec review finding 3).
- `PolicyGraphError` messages name the policy/knowledge ids, never page content.
- Import `PlanePageResolver` under `TYPE_CHECKING` if a runtime import would create a cycle; `HydrationResult` is not
  needed at runtime here (only its attributes are read).

---

## Implementation Blueprint

### Steps (in order)
1. Verify the FEAT-1007 anchors below; update this contract if any count is not 1 — *why*: the file is not on `dev` yet.
2. Add the `pages` keyword and store it — *why*: the only allowed signature change.
3. Hydrate and check the outcome inside `knowledge()` before the reduction — *why*: AC16.
4. Add the tests — *why*: M3 unit tests.

### `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` (MODIFY)
```python
# occurrences: UNVERIFIED (run: grep -c '    def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None:' policy.py)
# REPLACE the PolicyCatalog constructor signature line with:
    def __init__(
        self,
        documents: GraphDocumentStore,
        tenant_ctx: TenantContext,
        *,
        pages: PlanePageResolver | None = None,
    ) -> None:
# and, at the end of the existing constructor body:
        self._pages = pages
# Document `pages` in the docstring: "Optional resolver for plane_ref knowledge (FEAT-1008); None keeps FEAT-1007 behaviour."
```

```python
# occurrences: UNVERIFIED (run: grep -c '    async def knowledge(self, policies' policy.py)
# INSIDE knowledge(): after the referenced knowledge documents are read and BEFORE they are reduced to
#   id/title/body/source, insert:
        if self._pages is not None and docs:
            try:
                result = await self._pages.hydrate(docs)
            except PlaneUnavailableError as exc:
                raise PolicyGraphError("knowledge page unavailable for a governed operation") from exc
            if result.degraded or any(row.get("page_unavailable") for row in result.rows):
                raise PolicyGraphError("knowledge page unavailable for a governed operation")
            docs = result.rows
# FILL IN: `docs` is a placeholder for the list FEAT-1007's knowledge() builds — bind to its real variable name;
#   if FEAT-1007 reduces each document while reading (no intermediate list), split read and reduction so the batch
#   exists — bounded by AC16 and "one batch".
```

### `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py` (MODIFY)
```python
# APPEND at the end of the file (FEAT-1007's fixtures for a governed ontology and a seeded SQLite store are reused).
# FILL IN: a resolver double — AsyncMock(spec=PlanePageResolver) whose hydrate returns HydrationResult(...) or raises.
# FILL IN: one async test per name in the Test Specification below.
```

### FILL IN checklist
- [ ] anchors verified against FEAT-1007's real `policy.py`
- [ ] the hydration insert bound to the real variable; one batch
- [ ] the four test bodies

---

## Acceptance Criteria

- [ ] AC16 (catalog half): any unavailable or degraded knowledge page raises `PolicyGraphError` before field projection, including an optional page plane.
- [ ] With `pages=None` every FEAT-1007 test in `test_policy_catalog.py` passes unchanged.
- [ ] `PolicyCatalog.__init__` gains only the keyword-only `pages`; `authorized()` / `groups()` unchanged.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py -q`

---

## Test Specification

`test_catalog_knowledge_is_hydrated` (body filled from the resolver), `test_catalog_knowledge_fails_closed_on_missing_page`
(resolver raises `PlaneUnavailableError` → `PolicyGraphError`), `test_catalog_rejects_optional_hydration_degradation`
(`degraded=True` and a `page_unavailable` row each → `PolicyGraphError`), `test_catalog_without_pages_unchanged`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug ontology-knowledge-planes --feature-id FEAT-1008`)
2. **Read the spec** at the path listed above for full context, and FEAT-1007's M3 section
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/ontology-knowledge-planes.json`; FEAT-1007 must already be merged into `dev`
4. **Verify the Codebase Contract** — the FEAT-1007 anchors are UNVERIFIED: grep them first and update the contract
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks and complete every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6341 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6341
- Feature: ontology-knowledge-planes
- Implementation SHA: 51656e343e1f187efc0f7be2a64f69fab03824ef
- Closed at (UTC): 2026-12-11T15:48:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 126.8s · Tokens: 684843/4705 |
