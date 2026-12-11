# TASK-6321: Policy catalog — GraphPolicy and PolicyCatalog

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6320
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3. The graph Policy node keeps only instance state — identity, revision, `enabled`,
authorization rules, knowledge references, `scope` and `max_rows` (Q2: the YAML holds the
contract). `PolicyCatalog` lists the policies a principal may use, reads the knowledge they
reference and the optional group titles. It replaces `CompanyOntologyAgent._authorized_policies`
(agents/ontology_agent.py:575) and `_load_ontology_plane_nodes` (:528), without their
company-specific literals (`chapter == "labor"`, the `"chapters"` / `"knowledge"` collection
names).

Q11: `AuthorizationChecker` is **not** reused — it evaluates resolved targets through
`OntologyTraversalStore`. The catalog reuses only the `AuthorizationSpec` schema, restricted to the
three rule kinds it can decide before arguments exist.

---

## Scope

**Ladder**: R3 · moves `_authorized_policies` and `_load_ontology_plane_nodes` (agents/ontology_agent.py:575, :528); reuses `GraphDocumentStore.get_all_nodes` (contracts.py:57) · est. ~150 LOC

- Create `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` with `PolicyGraphError`,
  `GraphPolicy` and `PolicyCatalog` (`authorized`, `role_authorized`, `knowledge`, `groups`).
- Write `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py`.

**NOT in scope**: argument-level self-service enforcement (the `principal_argument` guard is
TASK-6323); building tools; seed validation (TASK-6326 reuses `GraphPolicy`); FEAT-1008's
`pages` keyword.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` | CREATE | `PolicyGraphError`, `GraphPolicy`, `PolicyCatalog` |
| `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py` | CREATE | unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.contracts import GraphDocumentStore          # contracts.py:31
from parrot.knowledge.ontology.schema import AuthorizationSpec, TenantContext  # schema.py:212, :531
from parrot.knowledge.ontology.principal import Principal                   # TASK-6320
```

### Existing Signatures to Use
```python
# knowledge/ontology/schema.py
class AuthorizationRule(BaseModel):          # :176
    rule: Literal["target_is_self", "target_in_management_chain", "has_role", "same_department", "always"]
    role: str | None = None                  # required (validator at :198) when rule == "has_role"
    description: str | None = None
class AuthorizationSpec(BaseModel):          # :212, extra="forbid"
    rules: list[AuthorizationRule] = Field(default_factory=list)   # OR semantics
    default_deny: bool = True
class TenantContext(BaseModel):              # :531 — tenant_id, ontology: MergedOntology (governance/operations from TASK-6319)
class EntityDef(BaseModel):                  # :40 — collection, key_field

# knowledge/ontology/contracts.py
class GraphDocumentStore(ABC):               # :31
    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:  # :57

# Behaviour being moved (read, do not import): agents/ontology_agent.py:575-597 (_authorized_policies),
#   :528-542 (_load_ontology_plane_nodes); agents/ontology_agent_support/models.py:168-192 (CompanyPolicy
#   identifier validator and max_rows bounds 1..1000).
```

### Does NOT Exist
- ~~`parrot.knowledge.ontology.policy`~~ — created by this task
- ~~`PolicyCatalog.resolve`~~ — specified by an old FEAT-1008 draft, never built (Q6)
- ~~`GraphPolicy.skill_names`~~ / ~~`GraphPolicy.steps`~~ / ~~`GraphPolicy.chapter`~~ — obsolete; must be **rejected** (AC39)
- ~~use of `AuthorizationChecker` or `OntologyTraversalStore`~~ — forbidden here (Q11, AC42); do not copy its traversal engine
- ~~a `"chapters"` collection default~~ — titles only from `governance.group_entity` (Q10)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/policy.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#AuthorizationSpec",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#AuthorizationRule",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TenantContext",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#GraphDocumentStore.get_all_nodes"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Strip only keys starting with `_` (backend metadata: `_key`, `_id`, `_rev`, `_active`, …) before
  validation. Any other unknown key — including `skill_names` — must fail (`extra="forbid"`).
- `authorized()` keeps a policy only when **all** hold: `enabled`, `authorization.default_deny is True`,
  `operation_id in ontology.operations`, and at least one rule matches (`has_role` with one of the
  principal's roles; `always`; `target_is_self` with `principal.entity_key` set) — AC5, AC6.
- Rule kinds `same_department` / `target_in_management_chain` fail **validation** (AC42), they are
  never silently skipped.
- A row that fails `GraphPolicy` validation raises `PolicyGraphError` (the graph is inconsistent
  with the contract); the agent turns it into a terminal `tool_failed` (TASK-6329).

---

## Implementation Blueprint

### Steps (in order)
1. Write the module below — *why*: symbols fixed by the spec skeleton.
2. Fill the `GraphPolicy` validators — *why*: AC39, AC42.
3. Fill `authorized`, `knowledge`, `groups` — *why*: AC5, AC6, AC41.
4. Write the tests with an in-test fake store keyed by collection — *why*: no backend import (AC21).

### `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` (CREATE)
```python
"""Authorized policy catalog for governed ontology agents (FEAT-1007 M3)."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import AuthorizationSpec, TenantContext

logger = logging.getLogger(__name__)

_SUPPORTED_RULES = frozenset({"has_role", "always", "target_is_self"})


class PolicyGraphError(ValueError):
    """The policy graph is missing or inconsistent with the YAML contract."""


class GraphPolicy(BaseModel):
    """Persisted policy document (instance state only; the contract lives in the YAML)."""

    policy_id: str
    operation_id: str
    revision: int = Field(ge=1)
    enabled: bool
    knowledge_ids: list[str]
    authorization: AuthorizationSpec
    scope: dict[str, list[str]] = Field(default_factory=dict)
    max_rows: int = Field(ge=1, le=1000)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _strip_backend_metadata(cls, data: Any) -> Any:
        """Drop backend-owned ``_``-prefixed keys; reject the obsolete ``skill_names`` explicitly."""
        # FILL IN: if dict -> drop keys starting with "_"; if "skill_names" present raise ValueError
        #          ("skill_names is obsolete; OperationDef.skill selects the skill") — bounded by AC39
        return data

    @field_validator("policy_id", "operation_id")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        """Reject blank identifiers."""
        if not value.strip():
            raise ValueError("policy identifiers must be non-empty")
        return value

    @field_validator("authorization")
    @classmethod
    def _supported_rules_only(cls, value: AuthorizationSpec) -> AuthorizationSpec:
        """Allow only has_role, always and target_is_self (catalog-decidable rules)."""
        # FILL IN: raise ValueError naming any rule.rule not in _SUPPORTED_RULES — bounded by AC42
        return value


class PolicyCatalog:
    """Reads policies, knowledge and group titles of one tenant graph."""

    def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        """Bind the store and tenant.

        Raises:
            PolicyGraphError: When the merged ontology has no governance section.
        """
        governance = tenant_ctx.ontology.governance
        if governance is None:
            raise PolicyGraphError("Ontology has no governance section")
        self._documents = documents
        self._tenant_ctx = tenant_ctx
        self._governance = governance

    def _collection(self, entity_name: str) -> str:
        """Collection of a declared entity; PolicyGraphError when undeclared or without one."""
        # FILL IN
        raise NotImplementedError

    async def authorized(self, principal: Principal) -> dict[str, GraphPolicy]:
        """Policies the principal may use, keyed by ``operation_id``.

        Raises:
            PolicyGraphError: On an invalid policy document or a duplicate ``operation_id``
                among the kept policies.
        """
        rows = await self._documents.get_all_nodes(self._tenant_ctx, self._collection(self._governance.policy_entity))
        # FILL IN: validate each dict row (ValidationError -> PolicyGraphError, log the policy id only);
        #          apply the keep rules from Key Constraints; duplicate kept operation_id -> PolicyGraphError — AC5, AC6
        raise NotImplementedError

    def role_authorized(self, policy: GraphPolicy, principal: Principal) -> bool:
        """True when a ``has_role`` or ``always`` rule — not ``target_is_self`` — authorizes the principal."""
        # FILL IN — used by the principal_argument guard (TASK-6323)
        raise NotImplementedError

    async def knowledge(self, policies: Iterable[GraphPolicy]) -> dict[str, dict[str, Any]]:
        """Knowledge documents referenced by the policies, keyed by ``_key``.

        Each is reduced to ``id``, ``title``, ``body``, ``source``. A referenced id with no document
        is omitted. No read when no policy references knowledge.
        """
        # FILL IN: one get_all_nodes(knowledge collection); key by the entity key_field (default "_key")
        raise NotImplementedError

    async def groups(self) -> dict[str, dict[str, Any]]:
        """Group-title rows keyed by group id, restricted to ``governance.groups``.

        With ``governance.group_entity`` set, read exactly its declared collection via
        ``get_all_nodes`` and key rows by its ``key_field``. Otherwise return ``{}`` without a read.
        Titles never affect authorization.
        """
        # FILL IN — bounded by AC41 and test_catalog_groups_use_declared_entity
        raise NotImplementedError
```
**Why this shape**: the class and method signatures are fixed by the spec. `_collection` is a
private helper (no new public symbol). Logging a rejected policy logs its id and the exception
type, never document bodies.

### `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py` (CREATE)
```python
"""FEAT-1007 M3: policy catalog."""

from __future__ import annotations

import pytest

from parrot.knowledge.ontology.policy import GraphPolicy, PolicyCatalog, PolicyGraphError


class _FakeDocuments:
    """In-memory get_all_nodes(ctx, collection) that records the collections read."""
    # FILL IN


def _tenant_ctx(**governance):  # builds a MergedOntology via OntologyMerger().merge_definitions(...)
    ...  # FILL IN


async def test_catalog_filters_disabled_and_unauthorized() -> None: ...    # FILL IN: disabled, default_deny False, undeclared op, role-less
async def test_catalog_target_is_self_needs_entity() -> None: ...          # FILL IN
async def test_catalog_duplicate_operation_raises() -> None: ...           # FILL IN: PolicyGraphError
def test_policy_rejects_unsupported_authorization_rules() -> None: ...     # FILL IN: same_department, target_in_management_chain; OR across supported rules
def test_policy_rejects_obsolete_skill_names() -> None: ...                # FILL IN: _key/_rev stripped; skill_names and other business extras rejected
async def test_catalog_groups_use_declared_entity() -> None: ...           # FILL IN: renamed collection/key/title; no entity -> no read; absent title falls back
async def test_catalog_knowledge_reduces_and_omits_missing() -> None: ...  # FILL IN
```

### FILL IN checklist
- [ ] `GraphPolicy._strip_backend_metadata` / `_supported_rules_only`; bounded by AC39, AC42
- [ ] `PolicyCatalog._collection`, `authorized`, `role_authorized`, `knowledge`, `groups`; bounded by AC5, AC6, AC41
- [ ] seven tests with real bodies

---

## Acceptance Criteria

- [ ] AC5: `authorized` never returns a disabled, non-default-deny, undeclared or duplicated operation.
- [ ] AC6: a `target_is_self` rule authorizes only a principal bound to its graph entity.
- [ ] AC39 (graph half): `GraphPolicy.skill_names` is rejected, not ignored.
- [ ] AC41 (catalog half): titles come only from the declared group entity; absent rows fall back.
- [ ] AC42: unsupported rule kinds fail `GraphPolicy` validation; supported rules keep OR semantics.
- [ ] AC21: no import of `sqlite_store` / `graph_store`.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py -q`

---

## Test Specification

See the CREATE block above (spec §4, M3 rows).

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
9. **Close the task** with `parrot sdd task close TASK-6321 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (execution aeaf2a52-e873-453c-b57d-7b1be6e86bb1)
**Date**: 2026-12-11
**Notes**: Implemented in 722e5e3cbf (+ lint 430fc10b02), merged in 34d4fbb3e6. Reviewed with zero fixes
(coder-review:f0c709d7ae4f32ca3962f0d0). Merge-tier validation: 15 passed.
Closed with close_task.sh: the review was recorded after another task's fix commit, so `task finalize` could not bind it.
Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 156s · Tokens: 2230357 in / 10928 out

**Deviations from spec**: none
