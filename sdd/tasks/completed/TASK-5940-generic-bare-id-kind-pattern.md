# TASK-5940: Generic bare-id kind pattern for overlay routing

**Feature**: FEAT-945 — Wiki Federation Bare-Id Overlay Routing Fix
**Spec**: `sdd/specs/wiki-federation-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:608c334fe494`

---

## Context

`FederatedWikiStore` extracts the kind of an unqualified id with `_BARE_ID_KIND_RE`, a hard-coded list that
omits `source`, `schema` and `table`. The SQL schema plane is mounted with exactly those `overlay_prefixes`,
so bare schema ids are looked up in the local plane (`get_page` returns `None`) and overlay-owned neighbours
of a schema seed come back unqualified. Implements spec §3 Module 1 (ledger `issue:608c334fe494`).

---

## Scope

**Ladder**: R6 · reuses `_prefix_to_namespace` (`federation.py:684`) and the `overlay_prefixes` test (`federation.py:1290`) · est. 4 LOC

- Replace the pattern of `_BARE_ID_KIND_RE` with one that captures the kind of any unqualified id.
- Update the comment above the constant.
- Add four regression tests to `test_mcp_mount.py`.
- (spec rev 0.2) In `neighbors`, for an overlay seed also ask the local plane for references to the bare seed (AC8).
- (spec rev 0.2) Add `wiki_spec_consequences` to the stale `BASE_TOOLS` set in `test_mcp_mount.py`.

**NOT in scope**: `_route_bare_overlay_id` and `_overlay_requalify_neighbors` bodies; `context.py`
(`_ID_KINDS`, `_BARE_ID_PREFIX_RE`, `split_namespaced_id`); `mcp_server.py`; any new helper, file or symbol.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py` | MODIFY | Generic `_BARE_ID_KIND_RE` and its comment |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_mcp_mount.py` | MODIFY | Four regression tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# already imported at the top of test_mcp_mount.py (lines 1-9) — add nothing
from pathlib import Path
import pytest
from parrot.knowledge.wiki.federation import FederatedWikiStore, NamespaceHandle
from parrot.knowledge.wiki.project import WikiNamespaceConfig, WikiProjectConfig, save_project_config
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiPageRecord, create_wiki_store
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/federation.py
_BARE_ID_KIND_RE = re.compile(r"^(issue|task|spec|insight|term|file|dir|mod|pkg|doc|func|class|concept|page|sym):")  # line 77

class FederatedWikiStore(BaseWikiStore):  # line 626
    def __init__(self, local, local_name="local", handles=None, skipped=None, *, qualify_local=False, origin_local=None)  # line 642
    def _route_bare_overlay_id(self, page_id: str) -> str | None:  # line 921 (pattern used at line 931)
    async def get_page(self, concept_id: str, include_body: bool = True) -> dict[str, Any] | None:  # line 964
    async def neighbors(self, concept_id: str, rel: str | None = None, direction: str = "both") -> list[dict[str, Any]]:  # line 1096
    async def _overlay_requalify_neighbors(self, rows, overlay_handle) -> list[dict[str, Any]]:  # line 1253 (pattern used at line 1282)

# packages/ai-parrot/tests/knowledge/wiki/schema/test_mcp_mount.py:80 — the store-building style to copy
async def test_two_overlays_cross_kind_neighbors() -> None:
```

Rows returned by `get_page` / `neighbors` are dicts with `concept_id` and `namespace` keys.
`SQLiteWikiStore(path, wiki_name=...)`, `SchemaStore(path)`, `store.upsert_pages([WikiPageRecord(concept_id=, title=, category=)])`
and `store.add_edges([(src, dst, rel)])` are used exactly this way at `test_mcp_mount.py:87-99`.

### Does NOT Exist

- ~~`FederatedWikiStore.overlay_kinds`~~ — the map is `_prefix_to_namespace`.
- ~~`parrot.knowledge.wiki.federation.bare_id_kind()`~~ — no helper; do not add one.
- `_BARE_ID_KIND_RE` is not imported anywhere outside `federation.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/federation.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_mcp_mount.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/federation.py#FederatedWikiStore._route_bare_overlay_id",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/federation.py#FederatedWikiStore._overlay_requalify_neighbors"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- The constant keeps its name and stays a compiled pattern with one capture group: both call sites read
  `match.group(1)`.
- A `<ns>::` prefix must not match (`(?!:)` after the first colon).

### References in Codebase

- `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py:286` — the schema overlay's prefixes.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the two comment lines and the pattern at `federation.py:75-77` with the block below — *why*: overlay
   ownership must come only from the configured `overlay_prefixes`, not from a list in this file.
2. Append the four tests to `test_mcp_mount.py` — *why*: the existing overlay test passes without overlay
   routing (the local plane holds the incoming edge), so nothing guards this behaviour today.
3. Run the Validation Commands — *why*: the same pattern also feeds `_overlay_requalify_neighbors`.

### `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_BARE_ID_KIND_RE = re.compile' packages/ai-parrot/src/parrot/knowledge/wiki/federation.py)
# REPLACE the comment at lines 75-76 and the assignment at line 77 (verified: federation.py:77)
#: Leading ``<kind>`` of an unqualified id (``issue`` in ``issue:xyz``). Any kind matches: which kinds are
#: overlay-owned is decided by each namespace's ``overlay_prefixes`` (FEAT-566 M13), never by a list here.
#: A ``<ns>::`` prefix does not match.
_BARE_ID_KIND_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?!:)")
```
**Why**: spec §3 Module 1 fixes this exact pattern. Do not touch the two call sites.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_mcp_mount.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_two_overlays_cross_kind_neighbors() -> None:' packages/ai-parrot/tests/knowledge/wiki/schema/test_mcp_mount.py)
# APPEND at the end of the file, after `test_two_overlays_cross_kind_neighbors` (verified: test_mcp_mount.py:80)
async def _schema_federation(root: Path) -> FederatedWikiStore:
    """Build a local plane plus a schema overlay holding source/schema/table pages."""
    # FILL IN: local SQLiteWikiStore with pages `sym:m.py#Model` (category "symbol") and `widget:one`
    #   (category "concept"); SchemaStore with pages `source:x`, `schema:x/a`, `table:x/a.b`, `table:x/a.c`
    #   and edges (`table:x/a.b` -> `table:x/a.c`, "references"), (`table:x/a.b` -> `sym:m.py#Model`, "maps_to");
    #   one NamespaceHandle named "schema" with overlay_prefixes=["source", "schema", "table"] — bounded by AC1-AC4


@pytest.mark.asyncio
@pytest.mark.parametrize("page_id", ["table:x/a.b", "schema:x/a", "source:x"])
async def test_bare_overlay_ids_route_to_schema_overlay(tmp_path: Path, page_id: str) -> None:
    """A bare id of an overlay-owned kind is answered by the schema overlay."""
    # FILL IN: get_page(page_id) -> concept_id == f"schema::{page_id}" and namespace == "schema" (AC1)


@pytest.mark.asyncio
async def test_overlay_seed_neighbors_qualify_overlay_owned_kinds(tmp_path: Path) -> None:
    """Neighbours of a bare overlay seed: overlay kinds are qualified, code-plane kinds are not."""
    # FILL IN: neighbors("table:x/a.b") -> {concept_id: namespace} contains
    #   "schema::table:x/a.c": "schema" and "sym:m.py#Model": None (AC2, AC3)


@pytest.mark.asyncio
async def test_bare_id_of_unowned_kind_stays_local(tmp_path: Path) -> None:
    """A kind no overlay owns is still answered by the local plane."""
    # FILL IN: get_page("widget:one") -> concept_id == "widget:one" and namespace is None (AC4)


@pytest.mark.asyncio
async def test_bare_id_kind_pattern_ignores_qualified_ids(tmp_path: Path) -> None:
    """Only an unqualified ``<kind>:`` id is considered for overlay routing."""
    # FILL IN: _route_bare_overlay_id returns None for "schema::table:x/a.b" and "class/Players",
    #   and "schema" for "table:x/a.b"
```
**Why**: the tests assert on pages and edges that exist only in the overlay, so they fail on the old pattern.

### FILL IN checklist
- [ ] `test_mcp_mount.py::_schema_federation` — store contents as listed; bounded by AC1–AC4
- [ ] four test bodies — assertions as listed

---

## Acceptance Criteria

- [ ] AC1–AC5 of the spec hold
- [ ] All tests pass: the Validation Commands below
- [ ] `ruff check` clean on both files
- [ ] No list of id kinds remains in `federation.py` for bare-id routing

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_mcp_mount.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_federation_attrs.py -q`

---

## Test Specification

> The four tests named in the blueprint. They must fail on the old pattern and pass on the new one.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug wiki-federation-fixes --feature-id FEAT-945`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/wiki-federation-fixes.json` → `"in-progress"` and commit only that file
6. **Implement** — start from the Implementation Blueprint blocks and complete every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-5940 wiki-federation-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: Claude (`/sdd-fix issue:608c334fe494`, actor `agent:sdd-fix:ae3d48eb`)
**Date**: 2026-12-03
**Notes**: `_BARE_ID_KIND_RE` now captures the kind of any unqualified id (commit `17924a91f4`). Four
regression tests added to `test_mcp_mount.py`; they fail on the old pattern (5 failures: 3 parametrized
`get_page` cases, the neighbours test and the pattern test) and pass on the new one. Validation Contract:
21 passed. Wider federation set (schema tools/service, wiki tools, store meta, decisions, standup): 94 passed.
`ruff check` reports the same 5 findings on `federation.py` as on the base commit (ASYNC240, 4x B905), none
on changed lines; they were left alone.

**Deviations from spec**: two, both recorded in spec rev 0.2.
1. With correct routing, `test_two_overlays_cross_kind_neighbors` failed: local pages reference an overlay
   page by its bare id, and `neighbors` only looked up references to the qualified seed. `neighbors` now also
   asks the local plane for references to the bare seed when the seed's namespace is an overlay (AC8).
2. `test_no_schema_plane_keeps_tool_surface_unchanged` was already red on `dev`: `BASE_TOOLS` lacked
   `wiki_spec_consequences`. Added that name, because the file is in the Validation Contract.
