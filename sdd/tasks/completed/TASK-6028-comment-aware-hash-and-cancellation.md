# TASK-6028: Comment-aware structural hash and runtime cancellation test

**Feature**: FEAT-961 — Graph database follow-ups — targeted refresh keys, no sampling, comment-aware hash, PostgreSQL limits
**Spec**: `sdd/specs/schema-graph-service-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6027
**Assigned-to**: unassigned
**Discovered-from**: `issue:3b0d93cd73bc`

---

## Context

Spec §2 M3 + M4 / §3 Module 3. Ledger `issue:3b0d93cd73bc` (tech_debt, minor) lists: (a) separate service/runtime
adapters let BigQuery sampling jobs escape runtime capacity; (b) the structural hash omits comments; (c) an authorized
sample request on an unchanged catalog is ignored; and no runtime caller-cancellation test exists. TASK-6027 removed
sampling, which settles (a) and (c). This task settles (b) and adds the cancellation test.

Today a `COMMENT ON` change keeps the structural hash, so `_deterministic_tables` carries the old description over
and `_tables_needing_enrichment` skips the table.

---

## Scope

- In both `_stable_hash([...])` calls of `graph_adapters.py`, add `c.comment` to each column tuple and append the
  table comment as the last element (PostgreSQL: the `comment` parameter of `_read_pg_table`; BigQuery:
  `raw.get("description")`).
- Extend the PostgreSQL and BigQuery test doubles so a test can set a table comment / column comment / description,
  and add a hash-sensitivity test.
- Add `test_cancelled_execution_releases_capacity` to `test_graph_runtime.py`.

**NOT in scope**: no shared adapter registry; no change to `graph_runtime.py`, `graph_enrichment.py` or
`graph_service.py`; docs are TASK-6030.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | MODIFY | Comments in both structural hashes |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` | MODIFY | Comment knobs on doubles; hash test |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | Cancellation test |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified at `09b26ad738` (origin/dev). TASK-6026 changes other lines of these files first.

### Verified Imports
```python
# test_graph_runtime.py already imports asyncio, pytest, GraphQueryRuntime, SchemaStore and the helpers below.
# test_graph_adapters.py already imports TableRef and pytest.
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py
def _stable_hash(value: Any) -> str:  # line 107 — json.dumps(default=str, sort_keys=True); None is fine
class PgGraphAdapter:
    async def _read_pg_table(self, raw, reference, object_kind: str, comment: str | None):  # line 490
        # structural_hash = _stable_hash([...])  lines 556-565; column tuple line 559:
        #     [(c.ref.path, c.data_type, c.nullable, c.ordinal, c.default) for c in columns],
        # last element line 563: sorted(key for key, facet in facets.items() if facet.state == "failed"),
    async def _live_signature(self, raw, tables):  # line 582 — recomputes the hash with the live comment
class BigQueryGraphAdapter:
    def _bq_columns(...):  # line 913 — ColumnFact.comment = field.get("description")
    def _bq_table(self, reference, raw):  # line 938
        # structural_hash = _stable_hash([...])  lines 955-962; column tuple line 958 (same text as line 559)
        # last element line 960: [(encode_table_id(target), source, destination) for target, source, destination in keys],
        # comment=raw.get("description")  line 975

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py
class _PgConnection:  # line 122
    def __init__(self, tables): ...  # line 125 — sets tables, calls, data_type, drift_on_read, deny_primary
    def _row(self, schema, name) -> dict  # line 142 — "comment": None
    async def fetch(self, sql, *args):  # line 155 — "format_type" branch returns column rows without column_comment
class _BigQueryClient:  # line 228 — tables.get response dict lines 267-277 (no "description")

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
class _ExecutionAdapter:  # line 276 — started/release events, block flag
async def test_capacity_and_unknown_job(store):  # line 470 — pattern to copy
async def _return(access) -> GraphAccess  # line 489
def _request(sql) -> QueryRequest  # line 494
async def _publish(store, snapshot) -> None  # line 312
# GraphQueryRuntime._active: dict[str, int] (graph_runtime.py:219); capacity released in `finally` (graph_runtime.py:277-278)
```

### Does NOT Exist
- ~~a separate "metadata hash" field on `TableNode`~~ — comments go into the existing `structural_hash`.
- ~~`GraphQueryRuntime.active_count()`~~ — read `runtime._active["warehouse"]` in the test.
- ~~`_PgConnection.comment` / `_BigQueryClient.description`~~ — this task adds them.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._read_pg_table",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._bq_table",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.execute"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The anchor line for the column tuple occurs twice; edit both (PostgreSQL first, BigQuery second).
- Side effect to keep: governed queries now fail with `schema_changed` after a comment edit until a refresh, and
  snapshots built before this change need one refresh per connection. TASK-6030 documents it.

---

## Implementation Blueprint

### Steps (in order)
1. Edit both hashes — *why*: comment edits must re-enrich and must be seen by freshness checks.
2. Add the comment knobs to the doubles, then the hash test — *why*: prove the hash moves on both engines.
3. Add the cancellation test — *why*: pins the `finally` release in `GraphQueryRuntime.execute`.

### `graph_adapters.py` (MODIFY — two sites)
```python
# occurrences: 2 (verified: grep -c '[(c.ref.path, c.data_type, c.nullable, c.ordinal, c.default) for c in columns],' graph_adapters.py)
# FILL IN: disambiguate — site 1 is inside PgGraphAdapter._read_pg_table, directly above
#   `[ref.path for ref in primary],` and `[[ref.path for ref in key] for key in unique],`;
#   site 2 is inside BigQueryGraphAdapter._bq_table, directly above
#   `[ref.path for ref in primary],` and `[(encode_table_id(target), source, destination) ...`.
# At both sites the column line becomes:
                [(c.ref.path, c.data_type, c.nullable, c.ordinal, c.default, c.comment) for c in columns],
# PostgreSQL: append `comment,` after the `sorted(key for key, facet in facets.items() if facet.state == "failed"),` line.
# BigQuery:   append `raw.get("description"),` after the `[(encode_table_id(target), ...) for ... in keys],` line.
```

### `test_graph_adapters.py` (MODIFY)
```python
# _PgConnection.__init__: add `self.comment: str | None = None` and `self.column_comment: str | None = None`
# _PgConnection._row: "comment": self.comment
# _PgConnection.fetch, "format_type" branch: add "column_comment": self.column_comment to each column row
# _BigQueryClient.__init__: add `self.description: str | None = None`;
#   tables.get response: include "description": self.description when it is not None

@pytest.mark.asyncio
async def test_comments_change_the_structural_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Table and column comments are part of the structural hash on both engines."""
    adapter, raw, _toolkit = _pg(monkeypatch, (("public", "t001", "BASE TABLE"),))
    target = (TableRef(connection_id="pg", driver="pg", database="db", schema_name="public", table="t001"),)
    # FILL IN: hashes with no comment, with raw.comment set, then with raw.column_comment set are all different
    # FILL IN: BigQuery — hash of d1.one changes when client.description is set
```

### `test_graph_runtime.py` (MODIFY)
```python
# AFTER — append below test_capacity_and_unknown_job (ends at line 486)
async def test_cancelled_execution_releases_capacity(store: SchemaStore) -> None:
    """Cancelling an in-flight execution frees its capacity slot for the next request."""
    orders = _table("orders", ("id",))
    await _publish(store, _snapshot((orders,)))
    access = _access((orders,))
    runtime = GraphQueryRuntime(store, (_connection(),), _limits(max_concurrency=1), lambda: _return(access))
    adapter = _ExecutionAdapter()
    adapter.block = True
    runtime._adapters["warehouse"] = adapter  # type: ignore[assignment]
    task = asyncio.create_task(runtime.execute(_request("SELECT id FROM public.orders")))
    await adapter.started.wait()
    # FILL IN: cancel the task; awaiting it raises asyncio.CancelledError; runtime._active["warehouse"] == 0
    # FILL IN: with adapter.block = False, a new execute returns rows ((1,),)
```

### FILL IN checklist
- [ ] both hash sites edited
- [ ] doubles extended without changing their default output
- [ ] hash test and cancellation test bodies

---

## Acceptance Criteria

- [ ] AC3: a comment-only change yields a new structural hash on both engines.
- [ ] AC4: a cancelled runtime execution frees its capacity slot.
- [ ] Both validation commands pass with `PYTHONPATH=packages/ai-parrot/src`; `ruff check` is clean on the 3 files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`

---

## Test Specification

`test_comments_change_the_structural_hash` and `test_cancelled_execution_releases_capacity` as in the blueprint.

---

## Agent Instructions

1. Work in the feature worktree; TASK-6027 must be `done`.
2. Verify the Codebase Contract; mark the task `in-progress`.
3. Implement; run the validation commands; commit only the three files.
4. Close with `scripts/sdd/close_task.sh TASK-6028 schema-graph-service-tech-debt verified`, fill in the Completion
   Note, commit the SDD state.

---

## Completion Note

**Completed**: 2026-12-04 · implementation commit `b64face529` · verification: verified

- Both `_stable_hash([...])` sites in `graph_adapters.py` now include `c.comment` in each column tuple and the
  table comment as the last element (PostgreSQL `comment`; BigQuery `raw.get("description")`).
- Test doubles gained `comment` / `column_comment` (`_PgConnection`) and `description` (`_BigQueryClient`), all
  defaulting to the previous output. New `test_comments_change_the_structural_hash` covers both engines.
- New `test_cancelled_execution_releases_capacity` asserts `_active["warehouse"]` goes 1 → 0 on cancel and a
  follow-up execution succeeds.
- Validation: `test_graph_adapters.py` + `test_graph_runtime.py` 64 passed; every graph test in the schema suite
  111 passed (`PYTHONPATH=packages/ai-parrot/src`); ruff and black clean on the 3 files.
- Side effect (documented by TASK-6030): snapshots built before this change report `schema_changed` until one
  refresh per connection.
