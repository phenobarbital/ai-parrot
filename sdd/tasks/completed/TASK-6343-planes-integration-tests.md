# TASK-6343: Integration tests — layered SQLite planes end to end

**Feature**: FEAT-1008 — Planos de conocimiento para agentes ontológicos
**Spec**: `sdd/specs/ontology-knowledge-planes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6342
**Assigned-to**: unassigned

---

## Context

Spec §4 Integration Tests. Every unit task proved its piece with doubles; this task proves the composition on real
SQLite graph planes and a real SQLite wiki plane in `tmp_path`: tenant policies shadow shared ones, outages of a tenant
or principal plane deny governed turns instead of falling back to shared records, optional page outages deny
governed turns and are never cached on the ungoverned path, seeds land only in the writable plane, and cross-plane
edges are written and traversed without copied vertices (AC13, AC16, AC19, AC23, AC25, AC27).

> **Cross-feature dependency — FEAT-1007.** The governed turn (`OntologyAgent`), `GraphSeedLoader` and
> `PolicyCatalog` come from FEAT-1007. Reuse its test fixtures (e.g. `governed_ontology_dir` in its spec §4) after
> reading the real test modules it shipped; do not re-implement them.
>
> **FEAT-1007 is merged (PR #2347); re-verified 2026-12-11.** The imports and the `GraphSeedLoader` signatures of
> the contract below are exact. Two facts change how this task reuses FEAT-1007's tests:
> - Its fixtures are **private to one module in another directory**: `governed_ontology_dir`, `bound_principal`,
>   `recording_toolkit`, `_agent(...)`, `_TestOntologyAgent`, `_RecordingClient`, `_RecordingToolkit` and
>   `_ONTOLOGY_YAML` all live in `packages/ai-parrot/tests/bots/test_ontology_agent.py`; there is no `conftest.py`
>   for them, and the suite runs with `--import-mode=importlib`. Do not import from that test module and do not move
>   its fixtures (it is not in this task's file list). Read it as the pattern, and build this module's own topology
>   fixture with the same shape — an ontology YAML that declares planes is needed here anyway. This replaces
>   "do not re-implement them" above.
> - **Governed `invoke()` is broken on `dev` (issue:51995d235ae2)**: it raises
>   `TypeError: create_system_prompt() got multiple values for keyword argument 'vector_context'`. Drive governed
>   turns through `await agent.ontology_process(prompt, user_context={}, tenant_id=...)` and assert on the returned
>   `ContextEnvelope` (`state` is one of `ok`, `denied`, `tool_failed`, …), as the Key Constraints already ask.
>   Do not call `agent.invoke()` / `ask()` here unless that issue is closed.

---

## Scope

**Ladder**: tests only · reuses FEAT-1007 fixtures, TASK-6337's `layered_planes` shape and TASK-6339's wiki-plane builders · no production code

- Create `test_planes_integration.py` with the eight integration tests of spec §4.
- Every test runs on the `sqlite` backend under `tmp_path`; nothing names ArangoDB (AC24).

**NOT in scope**: production code changes (if a test exposes a defect, record it in the Completion Note and open a
ledger issue instead of fixing another task's file).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/knowledge/ontology/test_planes_integration.py` | CREATE | Eight end-to-end tests over real SQLite planes |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.contracts import create_ontology_graph_store        # contracts.py:187 ("federated": TASK-6338)
from parrot.knowledge.ontology.federated_store import FederatedGraphStore, PlaneUnavailableError  # TASK-6337
from parrot.knowledge.ontology.pages import PlanePageResolver                      # TASK-6339
from parrot.knowledge.ontology.schema import PlaneDef, TenantContext               # TASK-6334 · schema.py:531
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore        # sqlite_store.py:183
from parrot.knowledge.ontology.cache import OntologyCache                          # cache.py:38
# FEAT-1007 (unverified until it merges):
from parrot.bots.ontology import OntologyAgent
from parrot.knowledge.ontology.seed import GraphSeedLoader
from parrot.knowledge.ontology.policy import PolicyCatalog, PolicyGraphError
```

### Existing Signatures to Use
```python
# FEAT-1007 M10 skeleton (UNVERIFIED)
class GraphSeedLoader:
    def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None
    async def load(self, seed_path: Path, *, extra_checksum: str | None = None) -> bool
# FEAT-1007 M7 skeleton (UNVERIFIED): OntologyAgent(tenant_id=..., ...); await agent.configure();
#   ontology_process(...) -> ContextEnvelope with state 'ok' | 'denied' | 'tool_failed' | ...
# TASK-6338: FederatedGraphStore.create_edges / is_reachable across planes
```

### Does NOT Exist
- ~~`fakeredis`~~ — not installed; use `AsyncMock(spec=OntologyCache)` for cache assertions
- ~~an ArangoDB fixture in these tests~~ — forbidden (AC24)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_planes_integration.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py#SQLiteOntologyGraphStore"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Simulate an outage by pointing an optional plane's `root` at a path that cannot be opened, or by injecting a
  failing store through `FederatedGraphStore(stores=...)` — never by monkeypatching the code under test.
- Assert outcomes, not log text: envelope `state`, granted tools (none), `cache.set` calls, rows in each plane file.
- Absolute `root` paths only (spec §7 "Paths in options").

---

## Implementation Blueprint

### Steps (in order)
1. Read FEAT-1007's shipped test modules for the governed agent and seed fixtures — *why*: reuse, not re-implementation.
2. Write a module fixture that builds shared + tenant SQLite planes and a wiki plane under `tmp_path` — *why*: one realistic topology for all eight tests.
3. Write the eight tests — *why*: spec §4 Integration Tests.

### `packages/ai-parrot/tests/knowledge/ontology/test_planes_integration.py` (CREATE)
```python
"""FEAT-1008 end-to-end: layered SQLite planes, page hydration and governed turns."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.knowledge.ontology.federated_store import FederatedGraphStore
from parrot.knowledge.ontology.schema import PlaneDef

# FILL IN: imports of the FEAT-1007 fixtures/builders you found in step 1.


@pytest.fixture
def plane_topology(tmp_path: Path) -> dict[str, PlaneDef]:
    """shared (tenant literal 'shared', precedence 0), tenant (precedence 10, writable), handbook (wiki)."""
    # FILL IN: build the SQLite wiki plane with one knowledge page; return the plane map.


@pytest.mark.asyncio
async def test_two_sqlite_planes_layered(plane_topology) -> None:
    """A tenant policy with the same policy_id replaces the shared one; shared knowledge stays readable (AC13)."""
    # FILL IN


# FILL IN: test_tenant_plane_down_denies_governed_turn (AC19), test_principal_plane_down_denies_governed_turn (AC27),
#   test_knowledge_from_wiki_plane (AC14/AC22), test_optional_page_plane_down_denies_governed_turn (AC16),
#   test_required_page_recovers_without_incomplete_cache (AC23), test_seed_into_writable_plane,
#   test_write_and_traverse_foreign_endpoint (AC25/AC26).
```

### FILL IN checklist
- [ ] topology fixture and FEAT-1007 fixture reuse
- [ ] the eight test bodies, each asserting the AC named next to it

---

## Acceptance Criteria

- [ ] AC13, AC16, AC19, AC23, AC25, AC26, AC27 hold end to end on real SQLite planes.
- [ ] `GraphSeedLoader` through the federation writes only the writable plane.
- [ ] AC24: the file runs on `sqlite` only and never names ArangoDB.
- [ ] `ruff check` passes on the new file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_planes_integration.py -q`

---

## Test Specification

`test_two_sqlite_planes_layered`, `test_tenant_plane_down_denies_governed_turn`,
`test_principal_plane_down_denies_governed_turn`, `test_knowledge_from_wiki_plane`,
`test_optional_page_plane_down_denies_governed_turn`, `test_required_page_recovers_without_incomplete_cache`,
`test_seed_into_writable_plane`, `test_write_and_traverse_foreign_endpoint` — descriptions in spec §4 Integration Tests.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug ontology-knowledge-planes --feature-id FEAT-1008`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/ontology-knowledge-planes.json`; FEAT-1007 must already be merged into `dev`
4. **Verify the Codebase Contract** — the FEAT-1007 entries are UNVERIFIED: grep them first and update the contract
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks and complete every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6343 ontology-knowledge-planes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6343
- Feature: ontology-knowledge-planes
- Implementation SHA: 86411f42f0578463865486628ef5e6f2d3279276
- Closed at (UTC): 2026-12-11T16:08:11+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 485.9s · Tokens: n/a |
