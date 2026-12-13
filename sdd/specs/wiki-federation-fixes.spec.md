---
type: feature
base_branch: dev
projects: [core]
tags: [wiki, federation, schema-plane]
docs:
  policy: none
---

# Feature Specification: Wiki Federation Bare-Id Overlay Routing Fix

**Feature ID**: FEAT-945
**Date**: 2026-12-03
**Author**: Claude (`/sdd-fix issue:608c334fe494`)
**Status**: approved
**Target version**: 2.2.x

---

## 1. Motivation & Business Requirements

### Problem Statement

`FederatedWikiStore` routes an unqualified page id to an overlay namespace when the id's kind is one of that
overlay's `overlay_prefixes` (FEAT-566 M13). The kind is extracted with `_BARE_ID_KIND_RE`
(`federation.py:77`), a hard-coded list of kinds. That list does not contain `source`, `schema` or `table`,
although `mcp_server.py:286` mounts the SQL schema plane with `overlay_prefixes=["source", "schema", "table"]`.

Two visible defects follow (ledger `issue:608c334fe494`, reproduced on `93907c095e`):

1. `get_page("table:x/a.b")`, `get_page("schema:x/a")` and `get_page("source:x")` return `None`: the bare id is
   looked up in the local plane instead of the schema overlay. Only `schema::table:x/a.b` resolves.
   `neighbors("table:x/a.b")` reads the local plane for the same reason.
2. `neighbors("schema::table:x/a.b")` returns the overlay-owned neighbour `table:x/a.c` unqualified and with no
   `namespace` key, because `_overlay_requalify_neighbors` uses the same pattern and skips kinds it does not list.

The list has already needed a manual edit once: `term` was added for the glossary overlay (FEAT-917 TASK-5788).
Every new overlay kind repeats the defect until someone edits the pattern.

### Goals

- G1: A bare id whose kind is in a mounted overlay's `overlay_prefixes` routes to that overlay, for any kind,
  with no kind list to maintain in `federation.py`.
- G2: Neighbours of an overlay seed that are of an overlay-owned kind are returned qualified to that overlay,
  for any kind.
- G3: Ids whose kind no overlay owns, and ids that are already namespace-qualified, behave as they do today.

### Non-Goals (explicitly out of scope)

- `context.py`'s `_ID_KINDS` / `_BARE_ID_PREFIX_RE` (`context.py:52`), which decides whether an id containing
  `::` is a local id or a qualified one. Schema, ledger and glossary ids do not contain `::`; it is not part
  of this issue.
- Any change to which overlays `mcp_server.py` mounts or to their `overlay_prefixes`.
- The MCP tool layer (`wiki_page`, `wiki_related`, `wiki_schema_*`).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d46cde2f430e6cb39ab27301f902fc43ef897123c96d987b069529fe34ccc1ea evaluation_digest=sha256:ef22360cf4554a40629f13bf07962daade112cb23896cc9d55fff89f2983688b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Replace the hard-coded kind list in `_BARE_ID_KIND_RE` with a pattern that captures the leading `<kind>` of
any unqualified id: the text before the first `:`, when that `:` is not the start of a `::` namespace
separator. Which kinds are overlay-owned is then decided only by the configured `overlay_prefixes`, which
both call sites already consult:

- `_route_bare_overlay_id` looks the captured kind up in `self._prefix_to_namespace`.
- `_overlay_requalify_neighbors` tests the captured kind against `overlay_handle.config.overlay_prefixes`.

Neither method changes. The constant keeps its name; no symbol is added.

Routing a bare overlay seed to its overlay exposes one more gap, found while implementing (rev 0.2). A local
page references an overlay page by its **bare** id (`sym:m.py#Model -> table:x/a.b`), but for a foreign seed
`neighbors` only asks the local plane for references to the **qualified** id (`schema::table:x/a.b`). Before
the fix the bare seed was answered by the local plane, so those references showed up by accident; with
correct routing they would disappear. `neighbors` therefore also asks the local plane for references to the
unqualified seed when the seed's namespace is an overlay.

### Component Diagram

```
bare id ──→ _BARE_ID_KIND_RE (generic <kind>:) ──→ _route_bare_overlay_id ──→ _prefix_to_namespace ──→ overlay handle
                        │
                        └──→ _overlay_requalify_neighbors ──→ overlay_prefixes ──→ qualify_id(overlay, id)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `FederatedWikiStore._route_bare_overlay_id` | uses the pattern | unchanged body |
| `FederatedWikiStore._overlay_requalify_neighbors` | uses the pattern | unchanged body |
| `WikiNamespaceConfig.overlay_prefixes` | read | the only source of overlay-owned kinds |

### Data Models

None.

### New Public Interfaces

None.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: generic bare-id kind pattern | R6 | `_prefix_to_namespace` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py:684`; `overlay_prefixes` test — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py:1290`; `_local_incoming_references` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py:1225` | G1, G2, G3, AC1–AC5, AC8 | one changed pattern + its comment; one extra call in `neighbors` | ~8 |

Totals: 1 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 0 · est. new LOC 8

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: generic bare-id kind pattern | yes | Exact pattern and the four tests are fixed below | — |

### Module 1: Generic bare-id kind pattern

- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
- **Responsibility**: Capture the kind of any unqualified id so that overlay ownership depends only on the
  configured `overlay_prefixes`.
- **Depends on**: nothing
- **Interface Skeleton** *(no bodies)*:
  ```python
  # packages/ai-parrot/src/parrot/knowledge/wiki/federation.py  (modifies federation.py:77)
  #: Leading ``<kind>`` of an unqualified id (``issue`` in ``issue:xyz``). Any kind matches; which kinds are
  #: overlay-owned is decided by each namespace's ``overlay_prefixes``. A ``<ns>::`` prefix does not match.
  _BARE_ID_KIND_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?!:)")  # verified: federation.py:77
  ```
  In `FederatedWikiStore.neighbors` (federation.py:1096), inside the existing
  `if namespace is not None and direction in ("in", "both"):` block, after the lookup for the qualified seed:
  when `handle` is an overlay (`handle.config.overlay_prefixes` is non-empty), also call
  `self._local_incoming_references(local_id, rel=rel)` and merge its rows before the existing de-duplication.

  Contract of the pattern:
  - `issue:3f8a`, `table:x/a.b`, `schema:x/a`, `source:x`, `term:churn`, `sym:pkg.py#F` → group 1 is the kind.
  - `schema::table:x/a.b`, `roblox::class/Players` → no match (the first `:` starts `::`).
  - `class/Players`, `` (empty) → no match.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_bare_overlay_ids_route_to_schema_overlay` | Module 1 | Parametrized over `table:x/a.b`, `schema:x/a`, `source:x`: `get_page` returns the overlay page with `concept_id == "schema::<id>"` and `namespace == "schema"` |
| `test_overlay_seed_neighbors_qualify_overlay_owned_kinds` | Module 1 | `neighbors("table:x/a.b")` (bare) returns `schema::table:x/a.c` with `namespace == "schema"` and the code-plane neighbour `sym:m.py#Model` unqualified with `namespace is None` |
| `test_bare_id_of_unowned_kind_stays_local` | Module 1 | A local page `widget:one` (a kind no overlay owns) is returned by `get_page` from the local plane with `namespace is None` |
| `test_bare_id_kind_pattern_ignores_qualified_ids` | Module 1 | `_route_bare_overlay_id` returns `None` for `schema::table:x/a.b` and `class/Players`, and `"schema"` for `table:x/a.b` |

### Integration Tests

| Test | Description |
|---|---|
| `test_two_overlays_cross_kind_neighbors` (existing) | Still passes: the bare seed `table:x/a.b` is now answered by the schema overlay and still lists the local page `sym:m.py#Model` that references it (AC8) |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/schema/test_mcp_mount.py
- packages/ai-parrot/tests/knowledge/wiki/test_federation_attrs.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_wiki_mount.py
- packages/ai-parrot/tests/knowledge/wiki/test_mcp_server_namespaces.py
markers: none

### Test Data / Fixtures

The four new tests build their stores the way `test_two_overlays_cross_kind_neighbors` does
(`test_mcp_mount.py:80`): a `SQLiteWikiStore` local plane, a `SchemaStore` overlay wrapped in a
`NamespaceHandle` with `overlay_prefixes=["source", "schema", "table"]`, inside a temporary directory.

---

## 5. Acceptance Criteria

- [ ] AC1: `get_page` on a `FederatedWikiStore` with the schema overlay mounted resolves bare `table:`,
      `schema:` and `source:` ids from the overlay, qualified as `schema::<id>`.
- [ ] AC2: `neighbors` of a bare overlay seed is answered by the overlay store.
- [ ] AC3: an overlay-owned neighbour of an overlay seed is returned as `schema::<id>` with
      `namespace == "schema"`; a code-plane neighbour stays unqualified with `namespace is None`.
- [ ] AC4: a bare id whose kind no overlay owns is still answered by the local plane.
- [ ] AC5: `federation.py` contains no list of id kinds for bare-id routing.
- [ ] AC6: every file in the Validation Contract passes.
- [ ] AC8: `neighbors` of an overlay seed still lists local pages that reference it by its bare id.
- [ ] AC7: no public symbol, file or dependency beyond §3 Interface Skeletons and §6 Edit Sites.

---

## 6. Codebase Contract

### Verified Imports

```python
from parrot.knowledge.wiki.federation import FederatedWikiStore, NamespaceHandle  # verified: tests/knowledge/wiki/schema/test_mcp_mount.py:5
from parrot.knowledge.wiki.project import WikiNamespaceConfig  # verified: tests/knowledge/wiki/schema/test_mcp_mount.py:7
from parrot.knowledge.wiki.schema.store import SchemaStore  # verified: tests/knowledge/wiki/schema/test_mcp_mount.py:8
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiPageRecord  # verified: tests/knowledge/wiki/schema/test_mcp_mount.py:9
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/federation.py
_BARE_ID_KIND_RE = re.compile(r"^(issue|task|spec|insight|term|file|dir|mod|pkg|doc|func|class|concept|page|sym):")  # line 77

class FederatedWikiStore(BaseWikiStore):  # line 626
    def __init__(self, local: BaseWikiStore, local_name: str = "local", handles: list[NamespaceHandle] | None = None,
                 skipped: list[NamespaceSkip] | None = None, *, qualify_local: bool = False,
                 origin_local: BaseWikiStore | None = None) -> None:  # line 642
    self._prefix_to_namespace: dict[str, str]  # line 684
    def _route(self, page_id: str) -> tuple[NamespaceHandle | None, str, bool]:  # line 889
    def _route_bare_overlay_id(self, page_id: str) -> str | None:  # line 921 — uses _BARE_ID_KIND_RE at line 931
    async def get_page(self, concept_id: str, include_body: bool = True) -> dict[str, Any] | None:  # line 964
    async def neighbors(self, concept_id: str, rel: str | None = None, direction: str = "both") -> list[dict[str, Any]]:  # line 1096
    async def _overlay_requalify_neighbors(self, rows: list[dict[str, Any]], overlay_handle: NamespaceHandle) -> list[dict[str, Any]]:  # line 1253 — uses _BARE_ID_KIND_RE at line 1282

# packages/ai-parrot/src/parrot/knowledge/wiki/project.py
class WikiNamespaceConfig:
    overlay_prefixes: list[str]  # line 244
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| generic `_BARE_ID_KIND_RE` | `FederatedWikiStore._route_bare_overlay_id` | `_BARE_ID_KIND_RE.match(page_id)` | `federation.py:931` |
| generic `_BARE_ID_KIND_RE` | `FederatedWikiStore._overlay_requalify_neighbors` | `_BARE_ID_KIND_RE.match(str(concept_id))` | `federation.py:1282` |

### Does NOT Exist (Anti-Hallucination)

- ~~`FederatedWikiStore.overlay_kinds`~~ — no such attribute; the map is `_prefix_to_namespace`.
- ~~`parrot.knowledge.wiki.federation.bare_id_kind()`~~ — no helper function; the pattern is used directly.
- ~~a wiki page documenting `overlay_prefixes`~~ — `grep -rli 'overlay_prefixes' wiki/ docs/` returns nothing.
- `_BARE_ID_KIND_RE` is not imported outside `federation.py` (`grep -rn '_BARE_ID_KIND_RE' packages/`).

### Edit Sites (Blueprint Anchors)

Verified against: `93907c095e`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py` | MODIFY | `_BARE_ID_KIND_RE = re.compile(r"^(issue\|task\|spec\|insight\|term\|file\|dir\|mod\|pkg\|doc\|func\|class\|concept\|page\|sym):")` | `federation.py:77` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py` | MODIFY | `incoming = await self._local_incoming_references(qualified_seed, rel=rel)` | `federation.py:1155` | 1 |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_mcp_mount.py` | MODIFY | `async def test_two_overlays_cross_kind_neighbors() -> None:` | `test_mcp_mount.py:80` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Change the pattern and the comment above it only; leave both call sites as they are.
- New tests are appended to `test_mcp_mount.py` and reuse its store-building style.

### Known Risks / Gotchas

- `_overlay_requalify_neighbors` now also matches code-plane kinds that were missing from the old list. Such a
  row gets `namespace = None` and keeps its id, which is the same shape `_qualify_row` gives a local row.
- A namespace name may contain a single colon (`legal:civil::concept:x`). Such an id reaches
  `_route_bare_overlay_id` only after `split_namespaced_id` found no namespace, so routing is unaffected.
- The existing `test_two_overlays_cross_kind_neighbors` passed before the fix because the local plane answered
  the bare seed; it did not prove overlay routing. With correct routing it fails unless `neighbors` also looks
  up local references to the bare seed (rev 0.2, AC8). The new tests assert on the overlay's own pages and edges.
- `test_mcp_mount.py::test_no_schema_plane_keeps_tool_surface_unchanged` is red on `dev` (`93907c095e`): its
  `BASE_TOOLS` set lacks `wiki_spec_consequences`. The file is in the Validation Contract, so the task adds
  that one name to the set. It is unrelated to routing.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:d46cde2f430e6cb39ab27301f902fc43ef897123c96d987b069529fe34ccc1ea evaluation_digest=sha256:ef22360cf4554a40629f13bf07962daade112cb23896cc9d55fff89f2983688b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/wiki-federation-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: knowledge-wiki
- Unmapped tags: federation, schema-plane
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "knowledge-wiki"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "federation",
      "schema-plane"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/wiki-federation-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:ef22360cf4554a40629f13bf07962daade112cb23896cc9d55fff89f2983688b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:d46cde2f430e6cb39ab27301f902fc43ef897123c96d987b069529fe34ccc1ea",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; spec authored from ledger `issue:608c334fe494`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `none`. No wiki page describes bare-id overlay routing, and the behaviour documented in the
  `overlay_prefixes` field description (`project.py:244`) becomes true as written.

---

## Worktree Strategy

- Isolation: one feature worktree for the spec.
- Module dependency graph: a single module, no edges.
- Shared files: none across modules.
- Exclusive resources: none.
- Cross-feature dependencies: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Claude | Initial draft from ledger `issue:608c334fe494` |
| 0.2 | 2026-12-03 | Claude | Found in TASK-5940: local references to a bare overlay id (AC8, extra call in `neighbors`); stale `BASE_TOOLS` in the contract test file |
