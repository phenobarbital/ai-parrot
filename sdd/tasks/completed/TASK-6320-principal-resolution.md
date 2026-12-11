# TASK-6320: Principal — authenticated projection and graph-bound PrincipalResolver

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6319
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2, Decision `governed-identity-from-session`. The caller's identity comes only from
the authenticated session (`ambient_permission_context()`), never from the query or
`user_context`. The graph lookup only *binds* the caller to its principal entity (employee key and
display record); it never replaces the session's user, tenant or roles. Core does no
impersonation — demo aliases stay in the example (TASK-6332).

This moves `CompanyOntologyAgent._get_permission_context` (agents/ontology_agent.py:337) and the
login part of `_caller_identity` (:308) into core, minus the demo-alias branch.

---

## Scope

**Ladder**: R3 · moves `_get_permission_context` and `_caller_identity` (agents/ontology_agent.py:337, :308); reuses `ambient_permission_context` (tools/ambient_context.py:32) and `GraphDocumentStore.query_documents` (contracts.py:81) · est. ~110 LOC

- Create `packages/ai-parrot/src/parrot/knowledge/ontology/principal.py` with `Principal`
  (spec §2 Data Models), `principal_from_ambient()` and `PrincipalResolver`.
- Write `packages/ai-parrot/tests/knowledge/ontology/test_principal.py`.

**NOT in scope**: the demo-alias adapter `_resolve_demo_principal` (TASK-6332); `_describe_caller`
presentation (TASK-6328); policy authorization (TASK-6321).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/principal.py` | CREATE | `Principal`, `principal_from_ambient`, `PrincipalResolver` |
| `packages/ai-parrot/tests/knowledge/ontology/test_principal.py` | CREATE | unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.ambient_context import ambient_permission_context, bind_ambient_permission_context  # ambient_context.py:32, :22
from parrot.knowledge.ontology.contracts import GraphDocumentStore      # contracts.py:31
from parrot.knowledge.ontology.schema import TenantContext, GovernanceDef, PrincipalDef  # :531; the last two from TASK-6319
```

### Existing Signatures to Use
```python
# tools/ambient_context.py
def bind_ambient_permission_context(pctx: Any) -> Any:   # :22 — None keeps an enclosing binding (use in tests)
def ambient_permission_context() -> Any:                 # :32 — the bound object or None

# knowledge/ontology/contracts.py
class GraphDocumentStore(ABC):                           # :31
    async def query_documents(self, ctx: TenantContext, collection: str,
                              filters: dict[str, Any] | None = None,
                              sort_desc: str | None = None, limit: int | None = None) -> list[dict[str, Any]]  # :81

# knowledge/ontology/schema.py
class TenantContext(BaseModel):                          # :531 — tenant_id: str; ontology: MergedOntology
class EntityDef(BaseModel):                              # :40 — collection, key_field

# Behaviour being moved (read it, do not import it): agents/ontology_agent.py
#   _get_permission_context (:337-372) — session attrs user_id/tenant_id/roles + permission_context.channel,
#     or dict keys; rejects blank user_id, non-str tenant_id, non-collection-of-str roles.
#   _caller_identity (:308-335) — login = {user_id: session.user_id, username/email from session.metadata},
#     keeping only non-empty str values.
```

### Does NOT Exist
- ~~`parrot.knowledge.ontology.principal`~~ — created by this task.
- **Name collision warning**: `parrot.auth.principal` already defines an unrelated `Principal`
  (`auth/principal.py:18`) and `PrincipalResolver(Protocol)` (`:37`). Never import from
  `parrot.auth.principal` here, and never re-export these names from `parrot.auth`.
- ~~principal aliases / `roles_field` / impersonation options in core~~ — forbidden (Q13, Non-Goals)
- ~~reading the seed file for identity~~ — identity binds against the graph only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/principal.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_principal.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#ambient_permission_context",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#bind_ambient_permission_context",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#GraphDocumentStore.query_documents",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TenantContext"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `principal_from_ambient()` is pure and strict: any malformed shape returns `{}` (AC3).
- `PrincipalResolver.resolve` checks tenant **before** any graph read (AC4,
  `test_principal_tenant_mismatch_before_graph_read`).
- Graph read errors propagate (the agent's terminal boundary in TASK-6329 turns them into
  `tool_failed`); do not swallow them here.
- No import of `sqlite_store` or `graph_store` (AC21).

---

## Implementation Blueprint

### Steps (in order)
1. Write the module below — *why*: three symbols fixed by the spec skeleton.
2. Fill the projection rules from agents/ontology_agent.py:337 minus the demo branch — *why*: behaviour is moved, not redesigned.
3. Fill `resolve` — *why*: tenant first, then optional entity binding with `limit=2`.
4. Write the tests with a small in-test fake `GraphDocumentStore` (record `query_documents` calls) — *why*: proves the no-read-on-mismatch rule.

### `packages/ai-parrot/src/parrot/knowledge/ontology/principal.py` (CREATE)
```python
"""Authenticated caller for governed ontology agents (FEAT-1007 M2).

The identity, tenant and roles come only from the host-bound permission context; the graph only
binds the caller to its principal entity.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.schema import TenantContext
from parrot.tools.ambient_context import ambient_permission_context

logger = logging.getLogger(__name__)


class Principal(BaseModel):
    """Authenticated caller. Built only from host-provided facts, never from the query."""

    user_id: str
    tenant_id: str
    roles: list[str]
    channel: str | None = None
    entity_key: str | None = None
    record: dict[str, Any] | None = None
    login: dict[str, str] = Field(default_factory=dict)

    model_config = ConfigDict(extra="forbid")


def principal_from_ambient() -> dict[str, Any]:
    """Project ``ambient_permission_context()`` into principal fields.

    Returns:
        ``user_id``, ``tenant_id``, sorted unique ``roles``, ``channel`` and ``login`` (user_id,
        username, email from ``session.metadata``; non-empty str values only). ``{}`` when no
        context is bound, ``user_id`` is blank, ``tenant_id`` is not a str, or ``roles`` is not a
        collection of str. Accepts a context with a ``.session`` attribute or a plain dict.
    """
    permission_context = ambient_permission_context()
    if permission_context is None:
        return {}
    # FILL IN: session-attribute branch and dict branch exactly as agents/ontology_agent.py:342-360
    #          (no demo_identities branch) — bounded by AC3
    # FILL IN: login mapping as agents/ontology_agent.py:323-333 — omit the "login" key when empty
    raise NotImplementedError


class PrincipalResolver:
    """Bind an authenticated projection to the ontology's principal entity."""

    def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        """No aliases or impersonation configuration; uses the authenticated projection.

        Args:
            documents: Graph document store of the tenant.
            tenant_ctx: Tenant context whose ontology declares ``governance.principal``.
        """
        self._documents = documents
        self._tenant_ctx = tenant_ctx

    async def resolve(self, projection: Mapping[str, Any]) -> Principal | None:
        """Return the principal, or ``None`` for an empty projection or a mismatched tenant.

        The projection tenant is validated against ``tenant_ctx`` before any graph read. User,
        tenant and roles are kept unchanged. With ``governance.principal`` set, the entity is read
        with ``query_documents(ctx, collection, filters={user_field: user_id}, limit=2)``; exactly
        one match fills ``entity_key`` (from the entity's ``key_field``) and ``record`` (only
        ``display_fields``), otherwise both stay ``None``. Graph roles never replace session roles.
        Read errors propagate.
        """
        if not projection:
            return None
        if projection.get("tenant_id") != self._tenant_ctx.tenant_id:
            return None
        principal = Principal(
            user_id=projection["user_id"],
            tenant_id=projection["tenant_id"],
            roles=list(projection["roles"]),
            channel=projection.get("channel"),
            login=dict(projection.get("login") or {}),
        )
        governance = self._tenant_ctx.ontology.governance
        if governance is None or governance.principal is None:
            return principal
        # FILL IN: look up governance.principal.entity in ontology.entities (collection, key_field);
        #          query_documents(..., filters={user_field: user_id}, limit=2); exactly one row ->
        #          entity_key = str(row[key_field]) and record = {f: row[f] for f in display_fields if f in row}
        #          — bounded by AC4 and test_principal_resolver_binds_unique_entity
        return principal
```
**Why this shape**: signatures are fixed by the spec skeleton. `resolve` never reads the graph
for a mismatched tenant, and never copies graph `roles` into the principal.

### `packages/ai-parrot/tests/knowledge/ontology/test_principal.py` (CREATE)
```python
"""FEAT-1007 M2: principal projection and resolution."""

from __future__ import annotations

import pytest

from parrot.knowledge.ontology.principal import PrincipalResolver, principal_from_ambient


class _FakeDocuments:
    """Records query_documents calls; returns configured rows."""
    # FILL IN: implement only query_documents (a duck-typed fake is enough for this module)


def test_principal_from_ambient_rejects_malformed() -> None: ...          # FILL IN: none bound, blank user, non-str tenant, bad roles, unknown object -> {}
def test_principal_from_ambient_projects_session_and_login() -> None: ... # FILL IN: sorted roles, channel, login subset
async def test_principal_resolver_binds_unique_entity() -> None: ...      # FILL IN: one match fills entity_key/record; zero or two leave None
async def test_principal_preserves_session_identity() -> None: ...        # FILL IN: graph row roles != session roles; principal keeps session roles
async def test_principal_tenant_mismatch_before_graph_read() -> None: ... # FILL IN: no query_documents call recorded
```
Bind contexts in tests with `bind_ambient_permission_context(...)` inside a task or reset the
ContextVar afterwards (a `contextvars.copy_context().run` wrapper works for sync tests).

### FILL IN checklist
- [ ] `principal_from_ambient` — both input shapes, all rejection rules, login mapping; bounded by AC3
- [ ] `PrincipalResolver.resolve` — entity binding with limit=2; bounded by AC4
- [ ] five tests with real bodies

---

## Acceptance Criteria

- [ ] AC3: `principal_from_ambient()` returns `{}` for every malformed session shape.
- [ ] AC4 (core half): resolution preserves authenticated user/tenant/roles and checks tenant before graph lookup.
- [ ] AC21: `principal.py` imports neither `sqlite_store` nor `graph_store`.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_principal.py -q`

---

## Test Specification

See the CREATE block above (spec §4, M2 rows).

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
9. **Close the task** with `parrot sdd task close TASK-6320 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6320
- Feature: declarative-ontology-agent
- Implementation SHA: 9ff8ffa7632ace375f96a3b01f8f4f7042d1ba43
- Closed at (UTC): 2026-12-11T00:02:39+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 151s · Tokens: 1094449 in / 7750 out |
