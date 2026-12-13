# TASK-6026: Declared foreign keys survive a targeted refresh

**Feature**: FEAT-961 — Graph database follow-ups — targeted refresh keys, no sampling, comment-aware hash, PostgreSQL limits
**Spec**: `sdd/specs/schema-graph-service-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:7cfd471a090d`

---

## Context

Spec §2 M1 / §3 Module 1. A targeted refresh (`DatabaseGraphService.refresh(table_ids=...)`) scans only the selected
tables. Both adapters drop every foreign key whose target table was not scanned in the same pass, and
`_merged_relations` only trusts a rescan of *both* ends, so a still-declared key on a changed source becomes `stale`
and a new key to an unscanned table is never recorded (ledger `issue:7cfd471a090d`, bug, major).

---

## Scope

- In `PgGraphAdapter._scan`, emit a declared-key relation for every foreign key whose referenced schema is one of
  `self.connection.schemas`, whether or not the target was scanned in this pass. Remove the now-unused `by_ref`.
- In `BigQueryGraphAdapter.scan`, do the same with `target.schema_name in self.connection.schemas`. Remove the
  now-unused `known`.
- In `DatabaseGraphService._merged_relations`, drop a previous `declared-key` relation when its **source** was
  rescanned (`source in accepted`) with a `verified` `foreign_keys` facet; the scan overlay re-adds it when it is
  still declared. Leave every other branch and the final column filter unchanged.
- Add an adapter test for targeted scans on both engines and rewrite the targeted part of
  `test_partial_and_targeted_refresh_keep_facts`.

**NOT in scope**: sampling (TASK-6027), structural hashes (TASK-6028), PostgreSQL execution (TASK-6029), docs
(TASK-6030). No change to `_merge_scan`, `_physical_signature`, or the final filter in `_merged_relations`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | MODIFY | Two relation filters |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | Declared-key branch of `_merged_relations` |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` | MODIFY | New targeted-scan test |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | Rewrite the targeted-refresh test |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified at `09b26ad738` (origin/dev). Use these exact names. Verify anything else before using it.

### Verified Imports
```python
# test_graph_adapters.py already imports (lines 16-31):
from parrot.knowledge.wiki.schema.graph_adapters import BigQueryGraphAdapter, PgGraphAdapter
from parrot.knowledge.wiki.schema.graph_models import TableRef, encode_table_id  # among others
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py
class PgGraphAdapter:
    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:  # line 285
    async def _scan(self, raw: Any, targets: set[TableRef] | None) -> CatalogScan:  # line 412
        by_ref = {table.ref: table for table in tables}  # line 445
        # relations list comprehension lines 446-458; filter line 457:
        #     if self._reference(schema, name) in by_ref
class BigQueryGraphAdapter:
    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:  # line 685
        known = {table.ref for table in tables}  # line 724
        # relations list comprehension lines 725-738; filter line 737:
        #     if target in known
    def _bq_table(self, reference, raw):  # line 938 — already skips keys to other projects (line 952)

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py
class DatabaseGraphService:
    async def refresh(self, connection_id: str, *, table_ids: tuple[str, ...] = (), sample_policy, access)  # line 77
    @staticmethod
    def _merged_relations(previous, scan, accepted, changed, preserved, tables) -> tuple[RelationRecord, ...]:  # line 208
        # declared-key branch, lines 225-231:
        #     elif relation.kind == "declared-key":
        #         # Only a rescan of both ends with verified keys proves a declaration was dropped.
        #         if source in accepted and target in accepted:
        #             facet = accepted[source].facets.get("foreign_keys")
        #             if facet is not None and facet.state == "verified":
        #                 continue
        #         records[relation.relation_id] = relation.model_copy(update={"state": "stale"}) if incident else relation

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py
def _pg_spec() -> ConnectionSpec  # line 57: connection_id "pg", database "db", schemas ("public", "other")
def _bq_spec(schemas=("d1",)) -> ConnectionSpec  # line 68: connection_id "bq", database "project"
class _PgConnection  # line 122: FK only on public.t001 -> other.parent (fetch, lines 169-180)
def _pg(monkeypatch, tables) -> tuple[adapter, raw, toolkit]  # line 215
class _BigQueryClient  # line 228: tables.get gives d1.two a key to d1.one (lines 257-277)
def _bq(client, schemas=("d1",), **limits) -> BigQueryGraphAdapter  # line 300

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
def _table(name, columns, *, structural_hash=None) -> TableNode  # line 74 (all four facets verified)
def _relation(source, target, pairs, *, relation_id="orders-customers", kind="declared-key", evidence_kind="constraint")  # line 113
def _scan(tables, relations=(), *, complete=("public",), failures=None) -> CatalogScan  # line 139
def _access(tables, ...) -> GraphAccess  # line 180
def _sample_policy(*columns, enabled=False) -> SamplePolicy  # line 216
class _Enricher  # line 221
class _BuildAdapter  # line 242: returns its scans in order
async def test_partial_and_targeted_refresh_keep_facts(store: SchemaStore) -> None:  # line 738
```

### Does NOT Exist
- ~~`CatalogScan.targeted`~~ — no flag says a scan was targeted; `complete_schemas == ()` is how targeted scans look.
- ~~an adapter-side lookup of the previous snapshot~~ — adapters never see the snapshot during `scan`.
- ~~`PgGraphAdapter._resolve_target`~~ — targets are not re-resolved; the referenced schema/table from the catalog
  row is used as is.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._scan",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter.scan",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._merged_relations",
    "sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_partial_and_targeted_refresh_keep_facts"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- A foreign key is declared on its source table, so a verified rescan of the source alone proves which keys exist.
- The final filter of `_merged_relations` (both ends and all paired columns present in the merged tables) stays as
  is: a key to a table that is not in the snapshot is still left out.
- Keep lines at 120 columns or fewer (black, line-length 120).

---

## Implementation Blueprint

### Steps (in order)
1. Change the PostgreSQL filter and delete `by_ref` — *why*: the target needs no scan in this pass.
2. Change the BigQuery filter and delete `known` — *why*: same rule on both engines.
3. Change the declared-key branch to `if source in accepted:` and rewrite its comment — *why*: the source's facet is
   the authority; the scan overlay re-adds surviving keys.
4. Add the adapter test, rewrite the runtime test, run the validation commands.

### `graph_adapters.py` (MODIFY, PostgreSQL)
```python
# occurrences: 1 (verified: grep -c 'if self._reference(schema, name) in by_ref' graph_adapters.py)
# REPLACE line 457 (verified: graph_adapters.py:457):
            if schema in self.connection.schemas
# DELETE line 445 (`by_ref = {table.ref: table for table in tables}`) — no other use in _scan.
```

### `graph_adapters.py` (MODIFY, BigQuery)
```python
# occurrences: 1 (verified: grep -c 'if target in known' graph_adapters.py)
# REPLACE line 737 (verified: graph_adapters.py:737):
            if target.schema_name in self.connection.schemas
# DELETE line 724 (`known = {table.ref for table in tables}`) — no other use in scan.
```

### `graph_service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'if source in accepted and target in accepted:' graph_service.py)
# REPLACE lines 226-227 (verified: graph_service.py:226-227):
                # Keys are declared on the source: its verified rescan is authoritative, and the scan re-adds survivors.
                if source in accepted:
```
**Why**: lines 228-231 stay as they are; only the condition and its comment change.

### `test_graph_adapters.py` (MODIFY)
```python
# AFTER — append below test_complete_catalog_and_facets (ends at line 357)
@pytest.mark.asyncio
async def test_targeted_scans_keep_keys_to_unscanned_tables(monkeypatch: pytest.MonkeyPatch) -> None:
    """A targeted scan records keys whose target is configured but not scanned in this pass."""
    adapter, _raw, _toolkit = _pg(monkeypatch, (("public", "t001", "BASE TABLE"), ("other", "parent", "BASE TABLE")))
    source = TableRef(connection_id="pg", driver="pg", database="db", schema_name="public", table="t001")
    scan = await adapter.scan((source,))
    # FILL IN: assert only t001 was scanned and scan.relations is exactly one relation t001 -> other.parent
    # FILL IN: BigQuery — targeted scan of d1.two through _bq(_BigQueryClient()) records one relation two -> one
```

### `test_graph_runtime.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_partial_and_targeted_refresh_keep_facts(' test_graph_runtime.py)
# Keep the first two scans and their assertions (lines 740-760). Replace the third scan and the targeted part:
#   scans: [_scan((orders, customers), (relation,)), _scan((broken, customers)),
#           _scan((changed,), (relation_on_changed,), complete=()), _scan((again,), (new_key,), complete=())]
#   relation_on_changed = _relation(changed, customers, (("customer_id", "id"),))           # same id "orders-customers"
#   again = _table("orders", ("id", "customer_id"), structural_hash="again")
#   new_key = _relation(again, customers, (("id", "id"),), relation_id="orders-id-customers")
# FILL IN: after the first targeted refresh, the relation is still "eligible" and orders has no failure entry
# FILL IN: after the second targeted refresh, relation ids are exactly ("orders-id-customers",)
# FILL IN: update the docstring: a targeted rescan keeps live keys, drops removed ones and adds new ones
```

### FILL IN checklist
- [ ] adapter test assertions for both engines
- [ ] runtime test: four scans, eligible-after-targeted, dropped-and-added after the second targeted refresh

---

## Acceptance Criteria

- [ ] AC1 of the spec: a targeted refresh keeps a still-declared key `eligible`, removes a dropped one and adds a
  new key whose target is in the snapshot.
- [ ] Both validation commands pass with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `ruff check` reports nothing on the four files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`

---

## Test Specification

See the blueprint blocks for `test_targeted_scans_keep_keys_to_unscanned_tables` and the rewritten
`test_partial_and_targeted_refresh_keep_facts`. Existing tests in both files must keep passing.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug schema-graph-service-tech-debt --feature-id FEAT-961`).
2. Read the spec; verify the Codebase Contract; mark the task `in-progress` in the per-spec index.
3. Implement from the blueprint; run the validation commands; commit only the four files.
4. Close with `scripts/sdd/close_task.sh TASK-6026 schema-graph-service-tech-debt verified` from the worktree, then
   fill in the Completion Note and commit the SDD state.

---

## Completion Note

**Completed by**: Claude Opus 5.5 (/sdd-fix, agent:sdd-fix:8e62c18e)
**Date**: 2026-12-04
**Notes**: Implemented as blueprinted in 812bcd9926. Both adapter relation filters now test the target schema against connection.schemas (by_ref / known removed, with a one-line comment). _merged_relations drops a previous declared key when its source was rescanned with a verified foreign_keys facet; the scan overlay re-adds survivors. test_partial_and_targeted_refresh_keep_facts now asserts the relation stays eligible after a targeted rescan that still declares it, and that a second targeted rescan replaces it with the newly declared key. Validation: test_graph_adapters.py + test_graph_runtime.py, 62 passed; ruff and black clean. No deviations.
