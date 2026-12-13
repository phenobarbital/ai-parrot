# TASK-6153: Graph SQL subset — reject table modifiers, resolve CTE references by scope

**Feature**: FEAT-978 — Schema graph — FEAT-938 review gaps: SQL subset, column rights, legacy origin, demo and search_path proof
**Spec**: `sdd/specs/schema-graph-runtime-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:da8bcf2c5f6c`

---

## Context

`GraphQueryRuntime` accepts `TABLESAMPLE`, `FOR SYSTEM_TIME AS OF` and `ONLY` (all reach the engine), and
resolves CTE names with one global set, so `validate` accepts a query the adapter denies and BigQuery skips
catalog qualification for a schema-qualified table that shares a CTE's name (`issue:da8bcf2c5f6c` items 1 and 2).
Implements spec §3 Module 1, rules **R-Q1** and **R-Q2**.

---

## Scope

**Ladder**: R2 · reuses `build_scope` (`graph_runtime.py:15`) and the `unsupported_sql` pattern · est. ~35 LOC

- Add `_TABLE_ARGS` and the table-modifier check to `_parse_subset` (R-Q1).
- Add `exp.TableSample, exp.Version` to the adapter's `_normalize_sql` deny list (R-Q1).
- Rewrite the CTE skip in `_check_sources` with a scope walk (R-Q2) and drop the global CTE set from the BigQuery
  block of `_parse_subset`.
- Tests: extend the review-attack list; add three runtime tests and one adapter test.

**NOT in scope**: column rights (TASK-6154), legacy origin (TASK-6155), any change to `_referenced_tables`,
`_check_ast`, `_check_joins` or the allowed function list.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py` | MODIFY | `_TABLE_ARGS`, `_parse_subset`, `_check_sources` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | MODIFY | deny list in `_normalize_sql` |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | attack list + three tests (mid-file, see blueprint) |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` | MODIFY | one test appended at end of file |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# graph_runtime.py already imports (verified):
from sqlglot import exp                                  # used throughout graph_runtime.py
from sqlglot.optimizer.scope import Scope, build_scope  # graph_runtime.py:15
# graph_adapters.py already imports `exp` from sqlglot (used at :142).
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py
_DENIED_NODES = tuple(...)   # :40-61 (generator over exp names); _SAFE_TYPES starts :62
class GraphQueryRuntime:
    @staticmethod
    def _parse_subset(sql: str, dialect: str, connection: ConnectionSpec) -> exp.Select  # :392
        # :403-404  if _DENIED_NODES and tree.find(*_DENIED_NODES) ...: raise GraphError("unsupported_sql", ...)
        # :420-424  BigQuery block with the global `ctes` set
    def _check_sources(self, analysis: SqlAnalysis, snapshot: GraphSnapshot,
                       connection: ConnectionSpec, access: GraphAccess) -> None  # :533
        # :541 known = {...}; :542 physical = []; :543 ctes = {...}; :544 for source in ...; :545-546 skip

# sqlglot 30.30.0 (venv): Scope.traverse(), Scope.sources (name -> exp.Table | Scope),
# Scope.selected_sources (name -> (node, source)); build_scope(tree) -> Scope | None.
# A CTE reference: selected_sources value whose source is a Scope; a physical table: source is exp.Table.

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py
def _normalize_sql(request: QueryRequest, dialect: str) -> tuple[exp.Select, tuple[Any, ...]]  # :130 (deny :142)

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
def _access(...) -> GraphAccess                           # :181 (functions=frozenset({...}) keyword)
def _request(sql: str) -> QueryRequest                    # :519
def _pg_runtime(store, access, monkeypatch) -> tuple[GraphQueryRuntime, list[str]]   # :524
async def _governed(store) -> tuple[TableNode, ...]       # :539 — orders(id, customer_id, tenant_id, secret), customers(id, tenant_id), vault(id)
async def test_review_attacks_never_reach_the_engine(store, monkeypatch, sql)  # :580, list ends with "SHOW search_path" :577
async def test_governed_queries_still_run(store, monkeypatch, sql)             # :608
async def _bigquery_runtime(store, monkeypatch, **limits) -> tuple[GraphQueryRuntime, _BigQueryTransport]  # :674 — table proj.ds.pub, column `a`; transport.queries
# ValidationReport has .valid and .code (await runtime.validate(_request(sql)))

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py
def _pg(monkeypatch, tables) -> tuple[adapter, raw, toolkit]   # :244 — raw.calls records SQL sent
def _snapshot(connection, scan=None) -> GraphSnapshot          # :82
async def _code(awaitable) -> str                              # :347
# last test (EOF, :621-631) shows the pattern: QueryRequest(connection_id="pg", sql=..., revision=1, generation=1)
```

### Does NOT Exist
- ~~`_TABLE_ARGS`~~ — new in this task.
- ~~A shared CTE helper between runtime and adapter~~ — do not add one (spec decision).
- ~~`exp.TableSample` / `exp.Version` anywhere in `graph_runtime.py` or `graph_adapters.py`~~ — added here.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._parse_subset",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._check_sources",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#_normalize_sql"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Every denial happens before I/O: tests assert `sent == []` / `transport.queries == []` / `raw.calls == []`.
- Fixed, sanitized messages; never echo SQL.
- Do NOT append to the end of `test_graph_runtime.py`: FEAT-976 (unmerged) appends there. Insert mid-file as below.
- Every existing case of `test_governed_queries_still_run` and `test_alias_column_lists_never_reach_the_engine`
  must keep its result (the latter asserts only `GraphError`; a parenthesized join's code becomes `unsupported_sql`).

---

## Implementation Blueprint

### `graph_runtime.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '_SAFE_TYPES = frozenset(' graph_runtime.py → :62)
# BEFORE — insert above `_SAFE_TYPES = frozenset(`:
# A table reference may carry only these parts; sampling, time travel, ONLY, hints and partitions are refused.
_TABLE_ARGS = frozenset({"this", "db", "catalog", "alias"})
```
```python
# occurrences: 1 (verified: grep -cF 'raise GraphError("unsupported_sql", "The query contains an unsupported SQL operation.")' graph_runtime.py → :404)
# AFTER — insert below that line (inside _parse_subset):
        if tree.find(exp.TableSample, exp.Version) is not None or any(
            value for table in tree.find_all(exp.Table) for key, value in table.args.items() if key not in _TABLE_ARGS
        ):
            raise GraphError("unsupported_sql", "The query contains an unsupported SQL source or clause.")
```
```python
# occurrences: 1 each (verified: :421 and :423)
# REPLACE the BigQuery block (:420-424):
        if dialect == "bigquery":
            # A schema-qualified table is never a CTE reference.
            for table in tree.find_all(exp.Table):
                if table.db and not table.catalog:
                    table.set("catalog", exp.to_identifier(connection.database, quoted=True))
```
```python
# occurrences: 1 (verified: :543-546)
# REPLACE in _check_sources:
#        ctes = {cte.alias_or_name for cte in analysis.tree.find_all(exp.CTE)}
#        for source in analysis.tree.find_all(exp.Table):
#            if not source.db and source.name in ctes:
#                continue
# WITH:
        root = build_scope(analysis.tree)
        if root is None:
            raise GraphError("unresolved_lineage", "The query lineage could not be resolved.")
        scopes = list(root.traverse())
        physical_ids = {
            id(source) for scope in scopes for source in scope.sources.values() if isinstance(source, exp.Table)
        }
        cte_ids = {
            id(node)
            for scope in scopes
            for node, source in scope.selected_sources.values()
            if not isinstance(source, exp.Table)
        }
        for source in analysis.tree.find_all(exp.Table):
            if id(source) in cte_ids and id(source) not in physical_ids:
                continue  # a CTE reference visible in its own scope
            if id(source) not in physical_ids:
                raise GraphError("unsupported_source", "The query reads an unsupported physical source.")
```
**Why**: the existing body after the skip (`table = known.get(...)` …) stays unchanged and rejects an unqualified
physical table with `unsupported_source`. Keep the local name `physical` (the list of validated tables) as is.
Update the `_check_sources` docstring: "CTE references are resolved by scope; every other table must be a
configured, verified, granted base table."

### `graph_adapters.py` (MODIFY)
```python
# occurrences: 1 (verified: :142)
# REPLACE:
    if tree.find(exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Into, exp.Lock):
# WITH:
    if tree.find(exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Into, exp.Lock, exp.TableSample, exp.Version):
```

### `test_graph_runtime.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        "SHOW search_path",' → :577)
# AFTER — insert below that line, inside the parametrize list of test_review_attacks_never_reach_the_engine:
        "SELECT id FROM public.orders TABLESAMPLE SYSTEM (10)",
        "SELECT id FROM public.orders TABLESAMPLE BERNOULLI (5) REPEATABLE (1)",
        "SELECT id FROM public.orders FOR SYSTEM_TIME AS OF '2024-01-01'",
        "SELECT id FROM ONLY public.orders",
        "SELECT t.id FROM (SELECT id FROM public.orders) AS t TABLESAMPLE SYSTEM (10)",
```
```python
# occurrences: 1 (verified: grep -cF 'async def test_revoked_star_column_and_user_type_deny(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:' → :618)
# BEFORE — insert above that line (two blank lines around each test):
async def test_cte_in_another_scope_does_not_mask_a_real_table(
    store: SchemaStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A CTE name visible only in a derived table does not hide an unqualified real table elsewhere."""
    tables = await _governed(store)
    runtime, sent = _pg_runtime(store, _access(tables, functions=frozenset({"count"})), monkeypatch)
    sql = (
        "SELECT (SELECT count(*) FROM vault) AS n, x.id "
        "FROM (WITH vault AS (SELECT id FROM public.orders) SELECT id FROM vault) AS x"
    )

    report = await runtime.validate(_request(sql))

    assert (report.valid, report.code) == (False, "unsupported_source")
    with pytest.raises(GraphError):
        await runtime.execute(_request(sql))
    assert sent == []


async def test_bigquery_table_modifiers_are_denied(store: SchemaStore, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sampling and time travel are outside the BigQuery subset and never reach the transport."""
    runtime, transport = await _bigquery_runtime(store, monkeypatch)
    # FILL IN: for sql in ("SELECT a FROM ds.pub TABLESAMPLE SYSTEM (10 PERCENT)",
    #                      "SELECT a FROM ds.pub FOR SYSTEM_TIME AS OF TIMESTAMP '2024-01-01'"):
    #   report = await runtime.validate(_request(sql)); assert report.code == "unsupported_sql"
    # then assert transport.queries == [] — bounded by AC1


async def test_bigquery_qualified_table_named_like_a_cte_is_catalog_qualified(
    store: SchemaStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A schema-qualified table is physical even when a CTE has the same name."""
    runtime, _transport = await _bigquery_runtime(store, monkeypatch)
    # FILL IN: report = await runtime.validate(_request("WITH pub AS (SELECT a FROM ds.pub) SELECT a FROM ds.pub"))
    #          assert (report.valid, report.code) == (True, "ok") — bounded by AC3
```

### `test_graph_adapters.py` (MODIFY — append at end of file, after the test at :621-631)
```python
async def test_adapter_denies_table_sample_and_time_travel(monkeypatch: pytest.MonkeyPatch) -> None:
    """The adapter refuses sampling and time travel on its own, before any session."""
    adapter, raw, _toolkit = _pg(monkeypatch, (("public", "t", "BASE TABLE"),))
    snapshot = _snapshot(adapter.connection, await adapter.scan())
    raw.calls.clear()
    for sql in ("SELECT a FROM public.t TABLESAMPLE SYSTEM (10)", "SELECT a FROM public.t FOR SYSTEM_TIME AS OF '2024-01-01'"):
        request = QueryRequest(connection_id="pg", sql=sql, revision=1, generation=1)
        assert await _code(adapter.execute(request, snapshot)) == "unsupported_sql"
    assert raw.calls == []
```
(Wrap the tuple to stay within 120 columns.)

### FILL IN checklist
- [ ] `test_bigquery_table_modifiers_are_denied` body — bounded by AC1.
- [ ] `test_bigquery_qualified_table_named_like_a_cte_is_catalog_qualified` body — bounded by AC3.

---

## Acceptance Criteria

- [ ] PG and BigQuery `TABLESAMPLE`, `FOR SYSTEM_TIME AS OF` and `ONLY` are denied with `unsupported_sql`; nothing reaches the engine (spec AC1).
- [ ] The adapter denies `TableSample`/`Version` on its own (AC1).
- [ ] The cross-scope CTE query is denied by `validate` with `unsupported_source` (AC2); `test_governed_queries_still_run` passes unchanged.
- [ ] The BigQuery CTE-named qualified table validates (AC3).
- [ ] `ruff check` clean on the four files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py -q`
  (on `origin/dev` the two `annotate_table` tests fail with `NameError` until FEAT-976 merges; nothing else may fail)

---

## Test Specification

```python
# test_graph_runtime.py
# - test_review_attacks_never_reach_the_engine (existing; five new cases)
# - test_cte_in_another_scope_does_not_mask_a_real_table (new)
# - test_bigquery_table_modifiers_are_denied (new)
# - test_bigquery_qualified_table_named_like_a_cte_is_catalog_qualified (new)
# test_graph_adapters.py
# - test_adapter_denies_table_sample_and_time_travel (new)
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-runtime-fixes --feature-id FEAT-978`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-runtime-fixes.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` set to every `packages/*/src` of the worktree
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6153 schema-graph-runtime-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6153
- Feature: schema-graph-runtime-fixes
- Implementation SHA: 52261cb533faded44c68b67339c5d6f9fa86cb21
- Closed at (UTC): 2026-12-05T21:40:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 268.5s · Tokens: n/a |
