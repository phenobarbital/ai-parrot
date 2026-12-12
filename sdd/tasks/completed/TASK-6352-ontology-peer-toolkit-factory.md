# TASK-6352: OntologyAgent "Roost" toolkit factory (peer_toolkit_factory)

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6350
**Assigned-to**: unassigned

---

## Context

Spec G6 / §3 **Module 6**: `OntologyAgent` (FEAT-1007) receives peer consultation as one more
per-turn toolkit factory, without schema changes. The ontology YAML grants
`{toolkit: Roost, method: find_peers}` / `{toolkit: Roost, method: ask_peer}` to an operation; the
policies granting that operation carry the peer patterns in `GraphPolicy.scope["peers"]` (caller key).

**FEAT-1007 is now merged on `dev`** — the spec wrote M6 against FEAT-1007's spec and asked this task
to re-verify the contract first. Re-verified 2026-12-11 against `5a3d71b5bd`:
- `ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]` — the factory is **async**.
- `ToolBuildRequest(principal: Principal, policies: Mapping[str, GraphPolicy], local_managers: list[ToolManager])`.
- `GraphPolicy.scope: dict[str, list[str]]`; `request.policies` holds the authorized policies that grant
  the toolkit (`OntologyToolBuilder.build`, guarded_tools.py:261-268). This **resolves spec §8 open
  question 1**: the scope is available to the factory.
- `SourceUnavailable(RuntimeError)`; `str(exc)` is shown to the user as the source status.

---

## Scope

**Ladder**: R7 · reuses FEAT-1007 `ToolkitFactory` / `ToolBuildRequest` / `SourceUnavailable` (knowledge/ontology/guarded_tools.py:155,147,26) · est. ~35 LOC

- Create `parrot/knowledge/ontology/peer_tools.py` with `PEER_SCOPE_KEY = "peers"` and
  `peer_toolkit_factory(endpoint, *, timeout=60.0) -> ToolkitFactory`.
- Write `tests/knowledge/ontology/test_peer_tools.py`.

**NOT in scope**: registering the factory inside `OntologyAgent` (spec Deferred); YAML schema changes;
named guards (`allowed_from` cannot express patterns — spec §8).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py` | CREATE | `PEER_SCOPE_KEY`, `peer_toolkit_factory` |
| `packages/ai-parrot/tests/knowledge/ontology/test_peer_tools.py` | CREATE | scope union, unavailability, read-only gate |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `5a3d71b5bd` (origin/dev, 2026-12-11). TASK-6350 symbols are marked *(dep)*.

### Verified Imports
```python
from parrot.knowledge.ontology.guarded_tools import (       # knowledge/ontology/guarded_tools.py
    PolicyGuardedTool,   # line 30
    SourceUnavailable,   # line 26
    ToolBuildRequest,    # line 147
    ToolkitFactory,      # line 155
)
from parrot.knowledge.ontology.policy import GraphPolicy     # knowledge/ontology/policy.py:24
from parrot.knowledge.ontology.principal import Principal    # knowledge/ontology/principal.py:22
from parrot.knowledge.ontology.schema import AuthorizationRule, AuthorizationSpec   # schema.py:176,212
from parrot.roost.endpoint import RoostEndpoint              # roost/endpoint.py:71
from parrot.roost.peers import PeerToolkit                   # (dep) TASK-6350
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py
class SourceUnavailable(RuntimeError): ...                                   # line 26
class PolicyGuardedTool(AbstractTool):                                       # line 30
    def __init__(self, inner: AbstractTool, guards=(), *, policy_note=None)  # raises ValueError for write tools
                                                                             # or a remote execution route
@dataclass
class ToolBuildRequest:                                                      # line 147
    principal: Principal
    policies: Mapping[str, GraphPolicy]
    local_managers: list[ToolManager]
ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]    # line 155
# OntologyToolBuilder.build (line 215): awaits the factory once per toolkit name; SourceUnavailable ->
#   source status "unavailable: <str(exc)>"; the bundle's cleanup calls ToolManager.cleanup_toolkits(), which
#   calls the toolkit's cleanup()/stop() — PeerToolkit keeps the AbstractToolkit no-ops (endpoint never closed).

# packages/ai-parrot/src/parrot/knowledge/ontology/policy.py:24
class GraphPolicy(BaseModel):  # extra="forbid"
    policy_id: str; operation_id: str; revision: int (>=1); enabled: bool; knowledge_ids: list[str]
    authorization: AuthorizationSpec; scope: dict[str, list[str]] = {}; max_rows: int (1..1000)

# packages/ai-parrot/src/parrot/knowledge/ontology/principal.py:22
class Principal(BaseModel): user_id; tenant_id; roles; entity_key    # Principal(user_id=..., tenant_id=..., roles=[], entity_key=None)

# packages/ai-parrot/src/parrot/bots/ontology.py:50-58 — OntologyAgent(..., toolkit_factories: Mapping[str, ToolkitFactory] | None = None, ...)

# (dep) packages/ai-parrot/src/parrot/roost/peers.py
class PeerToolkit(AbstractToolkit):
    def __init__(self, endpoint, *, allowed_peers: Optional[Sequence[str]] = None, timeout: float = 60.0, **kwargs)
    # stores patterns as self._allowed_peers (tuple | None)
```

### Does NOT Exist
- ~~`parrot.knowledge.ontology.peer_tools`~~ — created by this task.
- ~~a synchronous `ToolkitFactory`~~ — the factory must be an `async` callable.
- ~~`ToolBuildRequest.scope`~~ / ~~`ToolBuildRequest.allowed_peers`~~ — read `policy.scope` from `request.policies.values()`.
- ~~`OntologyAgent.register_toolkit_factory`~~ — factories are passed to the constructor only.
- ~~`ToolGrant.peers`~~ / a `peers:` YAML section — deferred by the spec.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_peer_tools.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#SourceUnavailable",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#ToolBuildRequest",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#PolicyGuardedTool",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/policy.py#GraphPolicy",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/principal.py#Principal"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Policy/principal fixtures: `tests/knowledge/ontology/test_guarded_tools.py:335-360` (`_policy`, `_principal`).

### Key Constraints
- `endpoint` is a zero-argument callable read **on every call**, because the agent's endpoint is created
  in `configure()`, after the constructor registered the factory.
- `endpoint()` is `None` or its `registry` is `None` → `raise SourceUnavailable("peer consultation is not available")`.
- `allowed_peers` = `sorted` union of `policy.scope.get("peers", [])` over `request.policies.values()`.
  A granting policy without `peers` contributes nothing; an empty union means nothing is reachable (AC 11).
- The factory never closes or stops the endpoint, and needs nothing from `request.local_managers`
  (the builder assigns an owning manager itself, guarded_tools.py:345-386).

---

## Implementation Blueprint

### Steps (in order)
1. Create `peer_tools.py` from the block — *why*: the async factory shape is fixed by `ToolkitFactory`.
2. Write the three tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py` (CREATE)
```python
"""The "Roost" toolkit factory: governed peer consultation for OntologyAgent (FEAT-1009)."""
from __future__ import annotations

from collections.abc import Callable
from typing import Optional

from parrot.knowledge.ontology.guarded_tools import SourceUnavailable, ToolBuildRequest, ToolkitFactory
from parrot.roost.endpoint import RoostEndpoint
from parrot.roost.peers import PeerToolkit

PEER_SCOPE_KEY = "peers"


def peer_toolkit_factory(
    endpoint: Callable[[], Optional[RoostEndpoint]], *, timeout: float = 60.0
) -> ToolkitFactory:
    """ToolkitFactory for the toolkit name "Roost": a per-turn PeerToolkit over the shared endpoint.

    Args:
        endpoint: Returns the agent's Roost endpoint (or None); called on every turn.
        timeout: Seconds ask_peer waits for an answer.

    Returns:
        An async factory; it raises SourceUnavailable when there is no endpoint or no registry.
    """

    async def factory(request: ToolBuildRequest) -> PeerToolkit:
        current = endpoint()
        # FILL IN: raise SourceUnavailable("peer consultation is not available") when current or current.registry is None;
        #   allowed = sorted({pattern for policy in request.policies.values() for pattern in policy.scope.get(PEER_SCOPE_KEY, [])});
        #   return PeerToolkit(current, allowed_peers=allowed, timeout=timeout) — bounded by AC 11
        raise NotImplementedError

    return factory
```
**Why this shape**: a closure over the endpoint accessor keeps the endpoint shared and request-free;
the toolkit itself is new per turn and owns no resource.

### `packages/ai-parrot/tests/knowledge/ontology/test_peer_tools.py` (CREATE)
```python
"""peer_toolkit_factory — the OntologyAgent "Roost" factory (FEAT-1009 M6)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from parrot.knowledge.ontology.guarded_tools import PolicyGuardedTool, SourceUnavailable, ToolBuildRequest
from parrot.knowledge.ontology.peer_tools import peer_toolkit_factory
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import AuthorizationRule, AuthorizationSpec
from parrot.roost.peers import PeerToolkit


def _policy(operation_id: str, scope: dict[str, list[str]] | None = None) -> GraphPolicy:
    return GraphPolicy(
        policy_id=f"policy-{operation_id}", operation_id=operation_id, revision=1, enabled=True, knowledge_ids=[],
        authorization=AuthorizationSpec(rules=[AuthorizationRule(rule="target_is_self", role=None)]),
        scope=scope or {}, max_rows=10,
    )


def _request(*policies: GraphPolicy) -> ToolBuildRequest:
    principal = Principal(user_id="reader", tenant_id="tenant", roles=[], entity_key=None)
    return ToolBuildRequest(principal=principal, policies={p.operation_id: p for p in policies}, local_managers=[])


@pytest.mark.asyncio
async def test_factory_scope_union() -> None:
    # FILL IN: endpoint = SimpleNamespace(registry=object()); policies with peers ["hr.*"], ["workday-agent", "hr.*"] and
    #   none -> PeerToolkit whose _allowed_peers == ("hr.*", "workday-agent"); only the no-peers policy -> () (AC 11)
    raise NotImplementedError


@pytest.mark.asyncio
async def test_factory_source_unavailable() -> None:
    # FILL IN: endpoint() -> None, and an endpoint whose registry is None, both raise SourceUnavailable (AC 11)
    raise NotImplementedError


@pytest.mark.asyncio
async def test_factory_tools_pass_the_guarded_tool_gate() -> None:
    # FILL IN: every tool of the produced PeerToolkit wraps in PolicyGuardedTool(tool) without ValueError
    #   (no write access, no remote execution route) — spec §7 "FEAT-1007 read-only gate"
    raise NotImplementedError
```

### FILL IN checklist
- [ ] `peer_tools.py::peer_toolkit_factory.factory` — unavailability + scope union; bounded by AC 11
- [ ] three test bodies; bounded by spec §4 M6 rows and the read-only gate

---

## Acceptance Criteria

- [ ] AC 11 — the factory yields a per-turn `PeerToolkit` whose patterns are the union of `scope["peers"]`, and raises `SourceUnavailable` without an endpoint (or registry).
- [ ] `PeerToolkit`'s tools pass `PolicyGuardedTool`'s read-only / local-execution gate.
- [ ] `ruff check packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py` is clean.
- [ ] Regression suites outside the spec's Validation Contract also pass (run as one command): pytest packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py -q

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_peer_tools.py -q`

---

## Test Specification

`test_factory_scope_union`, `test_factory_source_unavailable`, `test_factory_tools_pass_the_guarded_tool_gate` (block above).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug roost-governed-peer-consultation --feature-id FEAT-1009`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/roost-governed-peer-consultation.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/roost-governed-peer-consultation.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6352 roost-governed-peer-consultation verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6352
- Feature: roost-governed-peer-consultation
- Implementation SHA: 94e8b26fc6e7ab43ffaffbef95c2eb6689fe96ef
- Closed at (UTC): 2026-12-11T16:36:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 95.4s · Tokens: 88096/6004 |
