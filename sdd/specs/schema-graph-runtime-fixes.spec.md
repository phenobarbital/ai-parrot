---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [knowledge-wiki, schema-graph, sql-governance, ledger-fix]
docs:
  policy: none
---

# Feature Specification: Schema graph — FEAT-938 review gaps: SQL subset, column rights, legacy origin, demo and search_path proof

**Feature ID**: FEAT-978
**Date**: 2026-12-05
**Author**: Claude (`/sdd-fix --top 3`, group `fixgroup:89760f405b50`, `agent:sdd-fix:c2e484d1`)
**Status**: approved
**Target version**: next dev release

---

## 1. Motivation & Business Requirements

> Ledger group `fixgroup:89760f405b50` (2 issues). `issue:8238a5496fe8` (major feature_gap) had already shipped
> in FEAT-962 (PR #2273) and was closed by `/sdd-fix` on `commit:238bf56394` after a mutation check. This spec
> covers the one that remains: `issue:da8bcf2c5f6c` (minor tech_debt, from the FEAT-938 final review), whose six
> items were each re-checked against `origin/dev` (`a436cbe9e1`, unchanged for these files at `eb4e2d4ec4`) and
> all still hold.

### Problem Statement

1. **Two read clauses outside the declared subset are accepted (item 1).** `GraphQueryRuntime._parse_subset`
   (`graph_runtime.py:392`) and the adapter's `_normalize_sql` (`graph_adapters.py:130`) deny neither
   `TABLESAMPLE` (sqlglot `exp.TableSample` in `Table.args["sample"]`, or on a `Subquery`) nor BigQuery
   `FOR SYSTEM_TIME AS OF` (`exp.Version` in `Table.args["version"]`). Reproduced: PostgreSQL `TABLESAMPLE SYSTEM`,
   `BERNOULLI … REPEATABLE`, `FOR SYSTEM_TIME AS OF`, and BigQuery `TABLESAMPLE SYSTEM (10 PERCENT)` and
   `FOR SYSTEM_TIME AS OF …` all return `validate → (True, "ok")` and reach the engine. `FROM ONLY public.t`
   (`Table.args["only"]`) passes the same way.
2. **A global CTE-name set masks real tables (item 2).** `_check_sources` (`graph_runtime.py:533`) builds
   `ctes = {cte.alias_or_name …}` over the whole tree (`:543`) and skips every unqualified table with a CTE's name,
   whatever its scope. Reproduced:
   `SELECT (SELECT count(*) FROM vault) AS n, x.id FROM (WITH vault AS (SELECT id FROM public.orders) SELECT id FROM vault) AS x`
   → `validate` says `ok`, `execute` is denied by the adapter (`unsupported_source`). The BigQuery block of
   `_parse_subset` (`:420-424`) uses the same global set and skips adding the catalog to a `db`-qualified table that
   shares a CTE's name: `WITH pub AS (SELECT a FROM ds.pub) SELECT a FROM ds.pub` → `unresolved_lineage`, while
   `SELECT a FROM ds.pub` → `ok`. A `db`-qualified table is never a CTE reference.
3. **`describe_table` hides which columns may be projected (item 3).** `_build_view`/`_filter_table`
   (`graph_retrieval.py:345`, `:496`) keep a column when it has `project` or `use`, then discard the grant: a
   use-only column looks the same as a projectable one, and the model learns the difference only from a
   `projection_denied` failure.
4. **The demo reports "verified" on substring counts (item 4).** `_contains_expected`
   (`examples/database/navigator_graph_agent.py:99`) requires `answer.count(name) >= count`: extra people pass, and
   `"Alex Smithson"` counts as `"Alex Smith"`.
5. **The legacy guard checks only `schema:<connection_id>` (item 5).** On a connection's first publication,
   `SchemaStore.publish_graph` (`store.py:193`, guard `:225-233`) looks for legacy pages under
   `schema:{snapshot.connection_id}` only, then records `legacy_origin = connection_id` (`:234`). When the legacy
   pages of the same database live under another origin name, the new connection takes that slot and a later
   `migrate_schema_graph(store, {"<origin>": spec}, …)` is refused ("A graph connection already owns one migration
   origin", `graph_migration.py:80-82`), leaving duplicate legacy projections. Nothing on `ConnectionSpec` can
   name the origin.
6. **The `search_path` pin is proven only with a fake connection (item 6).** `PgGraphAdapter.scan` and
   `_execute_session` pin `search_path` to `pg_catalog` (`graph_adapters.py:299`, `:617`) so that `format_type()`
   and `pg_get_expr()` render schema-qualified text in structural hashes. The only test,
   `test_pg_scan_and_execution_share_search_path_and_deny_alias_columns` (`test_graph_adapters.py:621`), checks the
   SQL text sent to a fake.

### Goals

- G1: The runtime accepts only plain table references — name, schema, catalog and alias — and rejects
  `TABLESAMPLE`, time travel, `ONLY` and every other table modifier before any I/O (item 1).
- G2: `validate` resolves CTE references by scope, so it agrees with `execute`, and a schema-qualified BigQuery
  table is always qualified with its catalog (item 2).
- G3: Every column of a filtered table view states whether the caller may project it and use it (item 3).
- G4: The demo reports success only when the people it lists match the operator's expected people exactly (item 4).
- G5: A host can declare the legacy origin a connection replaces; the first publication checks that origin, and a
  published connection's origin cannot change silently (item 5).
- G6: A real PostgreSQL contract test proves the `search_path` pin with a user enum type and a serial default in
  `public` (item 6).

### Non-Goals (explicitly out of scope)

- Changing the declared SQL subset beyond table modifiers (joins, functions, subquery rules stay as they are).
- Sharing one CTE-resolution helper between the runtime and the adapter: the adapter's per-scope rule
  (`_referenced_tables`, `graph_adapters.py:160`) stays as defence in depth.
- Exposing `ColumnGrant.sample` to the model.
- Verifying the demo's implicit (superuser) list.
- Discovering a legacy origin automatically: it is declared by the host or defaults to the connection id.
- Provisioning a CI PostgreSQL DSN with `CREATEDB`: the new contract test skips without one, like its siblings.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:0a893cc0427042419ff057ce6c70f0a096c0e2454ac5ffdd76d04390668cc2d4 evaluation_digest=sha256:33384c2e7c41fd7e91f27b49c88d5f3c0a54a004719bc7a88ac2669e3d0c032d rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

- `graph_runtime.py`: `_parse_subset` rejects table modifiers by an allow-list and drops the global CTE set from
  its BigQuery block; `_check_sources` resolves CTE references through `build_scope`.
- `graph_adapters.py`: `_normalize_sql` also rejects `exp.TableSample` and `exp.Version` (defence in depth).
- `graph_models.py`: `ColumnFact` gains `project`/`use` (filtered views only); `ConnectionSpec` gains
  `legacy_origin`.
- `graph_retrieval.py`: `_filter_table` sets the two flags.
- `store.py`, `graph_service.py`, `graph_migration.py`: the declared legacy origin flows from `ConnectionSpec`
  through the service into `publish_graph`; migration validates and hashes it compatibly.
- `examples/database/navigator_graph_agent.py`: structured answer, exact multiset check.
- `tests/integration/knowledge/wiki/test_graph_connector_contracts.py`: a scratch-database contract test.

### Component Diagram

```
validate/execute ──► _parse_subset (table allow-list) ──► _check_ast ──► _check_sources (scope CTE refs)
                                                     └─► adapter _normalize_sql (TableSample/Version deny)
describe/context ──► _build_view ──► _filter_table (+project/use)
service.build/refresh/annotate ──► publish_graph(…, legacy_origin=connection.legacy_origin)
migrate_schema_graph ──► _validate_mapping (legacy_origin == origin) ──► _mapping_digest (None key omitted)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `GraphQueryRuntime` (`graph_runtime.py`) | modify | `_parse_subset`, `_check_sources` |
| `_normalize_sql` (`graph_adapters.py:130`) | modify | deny list |
| `ColumnFact`, `ConnectionSpec` (`graph_models.py:92`, `:37`) | modify | new optional fields |
| `_filter_table` (`graph_retrieval.py:496`) | modify | sets the flags |
| `SchemaStore.publish_graph` (`store.py:193`) | modify | new keyword-only parameter |
| `DatabaseGraphService` (`graph_service.py`) | modify | passes `legacy_origin` at `:208` and `:258` |
| `_validate_mapping`, `_mapping_digest` (`graph_migration.py:142`, `:157`) | modify | validation and stable digest |
| `GraphDatabaseToolkit.describe_table` (`parrot_tools/graph_database.py:41`) | modify | docstring only |
| demo `main` (`navigator_graph_agent.py:146`) | modify | structured answer and check |

### Data Models

```python
# graph_models.py — both models stay extra="forbid", frozen=True
class ColumnFact(BaseModel):
    ...
    default: str | None = None
    project: bool | None = None  # caller may return the column; None outside a filtered view
    use: bool | None = None      # caller may filter, join or group on it; None outside a filtered view


class ConnectionSpec(BaseModel):
    ...
    location: str | None = None
    legacy_origin: str | None = Field(default=None, min_length=1)
    # Legacy schema origin (`schema:<origin>` pages) this connection replaces; None means connection_id.
```

Published snapshots never carry the flags: adapters never set them, and only `_filter_table` (a per-caller view)
does.

### New Public Interfaces

```python
# store.py
async def publish_graph(
    self, snapshot: GraphSnapshot, *, expected_revision: int, legacy_origin: str | None = None
) -> RefreshReport: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: SQL subset (`graph_runtime.py`, `graph_adapters.py`) | R2 | `build_scope` — verified: `graph_runtime.py:15`; `GraphError("unsupported_sql"…)` pattern — verified: `graph_runtime.py:433` | G1, G2, AC1–AC3 | one allow-list check, scope walk in `_check_sources`, one deny-list entry | ~35 |
| M2: column rights (`graph_models.py`, `graph_retrieval.py`, toolkit docstring) | R2 | `_filter_table` `model_copy` — verified: `graph_retrieval.py:509`; `ColumnGrant` — verified: `graph_models.py:399` | G3, AC4 | two fields, one update dict | ~15 |
| M3: legacy origin (`graph_models.py`, `store.py`, `graph_service.py`, `graph_migration.py`) | R2 | first-publish guard — verified: `store.py:225`; `_validate_mapping` — verified: `graph_migration.py:142`; `_mapping_digest` — verified: `graph_migration.py:157` | G5, AC5–AC7 | one field, one parameter, two checks, digest compatibility | ~45 |
| M4: demo verification (`navigator_graph_agent.py`) | R2 | `Counter` — verified: `navigator_graph_agent.py:23`; `AIMessage.structured_output` — verified: `parrot/models/responses.py:191`; `DatabaseAgent.ask(structured_output=…)` — verified: `bots/database/agent.py:598` | G4, AC8 | one pydantic model, one check | ~30 |
| M5: real `search_path` proof (test only) | R1 | `disposable` fixture pattern — verified: `test_graph_connector_contracts.py:61`; scratch database pattern — verified: `tests/storage/backends/test_postgres_durable_contract.py:37-53` | G6, AC9 | one fixture, one test | ~70 |

Totals: 5 modules — reuse 5 · stdlib/platform 0 · dependency 0 · single change 0 · new 0 · deferred 0 · est. new LOC ~195

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not
  here goes back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | rules R-Q1, R-Q2 | — |
| M2 | yes | rule R-C1 | — |
| M3 | yes | rules R-L1…R-L3 | — |
| M4 | yes | rule R-D1 | — |
| M5 | yes | rule R-P1 | — |

### Module 1: SQL subset

- **R-Q1 Plain table references only.** In `_parse_subset`, right after the `_DENIED_NODES` check, raise
  `GraphError("unsupported_sql", "The query contains an unsupported SQL source or clause.")` when
  `tree.find(exp.TableSample, exp.Version) is not None` (catches a sample on a derived table too) or when any
  `exp.Table` in the tree has a truthy arg outside the new module constant
  `_TABLE_ARGS = frozenset({"this", "db", "catalog", "alias"})`
  (`any(value for key, value in table.args.items() if key not in _TABLE_ARGS)`). This rejects `TABLESAMPLE`,
  `FOR SYSTEM_TIME AS OF`, `ONLY`, hints, partitions and parenthesized joins (already denied today with
  `unresolved_lineage`; the code becomes `unsupported_sql`). `_parse_subset` runs on the raw and the normalized
  SQL, so both are covered. In `graph_adapters.py:142`, add `exp.TableSample, exp.Version` to the
  `tree.find(...)` deny list.
- **R-Q2 CTE references by scope.**
  - `_check_sources`: build `root = build_scope(analysis.tree)`; when it is `None` raise
    `GraphError("unresolved_lineage", "The query lineage could not be resolved.")`. Let
    `physical = {id(source) for scope in root.traverse() for source in scope.sources.values() if isinstance(source, exp.Table)}`
    and
    `cte_refs = {id(node) for scope in root.traverse() for node, source in scope.selected_sources.values() if not isinstance(source, exp.Table)}`.
    For each `exp.Table` of the tree: skip it when `id(table) in cte_refs and id(table) not in physical`; raise
    `GraphError("unsupported_source", "The query reads an unsupported physical source.")` when it is in neither
    set; otherwise validate it exactly as today (an unqualified physical table fails the `known` lookup with the
    same `unsupported_source`). Line `:543` and its skip go away.
  - `_parse_subset` BigQuery block: delete the `ctes` set (`:421`) and the `and table.name not in ctes`
    condition; every `db`-qualified table without a catalog gets the connection's database as catalog.
  - Every query of `test_governed_queries_still_run` (`test_graph_runtime.py:608`) keeps validating.

### Module 2: Column rights

- **R-C1 Flags in filtered views.** `ColumnFact` gains `project: bool | None = None` and `use: bool | None = None`
  (docstring: caller rights in a filtered view, `None` in stored facts). `_filter_table` adds
  `"project": grants[column.ref].project, "use": grants[column.ref].use` to the existing per-column
  `model_copy` update (`graph_retrieval.py:509`), so `describe`, `search_tables` and `plan_join` all carry them.
  `sample` is never exposed. Structural hashes are unaffected (built from explicit tuples,
  `graph_adapters.py:558-569`, `:975-984`). The `describe_table` docstring
  (`parrot_tools/graph_database.py:41`) states: `project` true means the column may be returned in the SELECT
  list; `use` true means it may be used in WHERE, JOIN ON, GROUP BY and ORDER BY; a column with `use` but not
  `project` must never be selected.

### Module 3: Legacy origin

- **R-L1 Declared origin.** `ConnectionSpec.legacy_origin: str | None = Field(default=None, min_length=1)`.
  `DatabaseGraphService` passes `legacy_origin=connection.legacy_origin` at both `publish_graph` calls
  (`graph_service.py:208`, `:258`), with `connection` the `ConnectionSpec` that method resolved through
  `self._connection(...)` (resolve it there when the method does not already hold it).
- **R-L2 Publication.** `publish_graph(snapshot, *, expected_revision, legacy_origin=None)`:
  - first publication (`current is None`): `origin = legacy_origin or snapshot.connection_id`. First raise
    `GraphError("invalid_config", "Another graph connection already owns this legacy origin.")` when a
    `graph_connections` row already has `legacy_origin = origin` (instead of an `IntegrityError` from the
    `UNIQUE` constraint, `store.py:41`; it runs first because an owned origin also has graph projection pages under
    `schema:<origin>`). Then raise `GraphError("migration_required", …)` (message unchanged) when a page has
    `source_id = f"schema:{origin}"`. Record `origin` as `legacy_origin`.
  - later publications: when `legacy_origin` is given and differs from the recorded value, raise
    `GraphError("invalid_config", "The legacy origin of a published connection cannot change.")` before writing;
    `None` keeps the recorded value (so connections migrated under another origin name keep working without a
    declaration).
  - the docstring states both rules.
- **R-L3 Migration.** `_validate_mapping` raises `GraphError("migration_mapping_required", "A declared legacy
  origin must match its mapping origin.")` when `spec.legacy_origin is not None and spec.legacy_origin != origin`.
  `_mapping_digest` omits the `legacy_origin` key when it is `None`, so the digest of every mapping written before
  this change is unchanged and a completed migration still reruns idempotently
  (`test_postgres_demo_migration_runs_twice`, `test_restart_provenance_and_rebuild`). `billing_project` and
  `location` stay in the dump exactly as today.

### Module 4: Demo verification

- **R-D1 Exact, structured check.** The demo defines
  `class _AccessAnswer(BaseModel)` with `explicit: list[str]`, `implicit: list[str]` and
  `clarification: str | None = None`, and calls `agent.ask(prompt, structured_output=_AccessAnswer)`. The answer is
  `response.structured_output` when it is an `_AccessAnswer`, else `response.output` when that is one; otherwise
  there is no structured answer. stdout receives `answer.model_dump_json()` when there is one, else
  `str(response.output)`. The run is verified only when there are no blocking failures, a structured answer
  exists, `answer.clarification is None`, and
  `Counter(name.strip() for name in answer.explicit) == Counter(expected)`; anything else (including a provider
  that returns no structured answer) is NOT verified and exits 1 when `expected_people` is configured.
  `_contains_expected` is removed. Logs never contain names or values (unchanged). The prompt text is unchanged.

### Module 5: Real `search_path` proof

- **R-P1 Scratch-database contract.** In `test_graph_connector_contracts.py`, a new `pytest_asyncio` fixture
  `public_scratch` reads `GRAPH_DATABASE_TEST_PG_DSN` (skip when unset; `pytest.fail` when
  `GRAPH_DATABASE_REQUIRE_PG` is set, exactly like `disposable`), connects as admin, and runs
  `CREATE DATABASE "graph_sp_<12 hex>"` (`pytest.skip` on `asyncpg.InsufficientPrivilegeError`, or `pytest.fail`
  when `GRAPH_DATABASE_REQUIRE_PG` is set). In that database it runs
  `CREATE TYPE public.mood AS ENUM ('ok', 'bad')` and
  `CREATE TABLE public.items (id serial PRIMARY KEY, mood public.mood NOT NULL DEFAULT 'ok')`, sets
  `GRAPH_TEST_QUERY_DSN` (monkeypatch) to the scratch DSN (same URL with the database path replaced), and yields
  the scratch connection plus `ConnectionSpec(connection_id="graph-test-pg-public", driver="pg",
  database=<scratch name>, schemas=("public",), credentials_env="GRAPH_TEST_QUERY_DSN", generation=1)`. It always
  closes its connections and runs `DROP DATABASE IF EXISTS "<name>" WITH (FORCE)` from the admin connection.
- The test `test_postgres_search_path_pin_qualifies_public_types_and_defaults`:
  - control: on the scratch connection (default `search_path`), the catalog query
    `SELECT format_type(a.atttypid, a.atttypmod), pg_get_expr(d.adbin, d.adrelid) FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum WHERE a.attrelid = 'public.items'::regclass AND a.attname = $1`
    returns `mood` (unqualified) for `mood` and a default without `public.` for `id`, proving the test can tell a
    missing pin;
  - `PgGraphAdapter(connection, _limits()).scan()` returns the `items` table whose `mood` column has
    `data_type == "public.mood"` and whose `id` column default contains `public.items_id_seq`;
  - `adapter.execute(QueryRequest(... sql="SELECT id FROM public.items", revision=1, generation=1), _snapshot(connection, scan.tables, scan.relations))`
    succeeds (no `schema_changed`); the adapter is closed in `finally`.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_review_attacks_never_reach_the_engine` | M1 | existing; parametrize list gains PG `TABLESAMPLE SYSTEM (10)`, `TABLESAMPLE BERNOULLI (5) REPEATABLE (1)`, `FOR SYSTEM_TIME AS OF '2024-01-01'`, `FROM ONLY public.orders`, and a sample on a derived table |
| `test_bigquery_table_modifiers_are_denied` | M1 | `_bigquery_runtime`: `TABLESAMPLE SYSTEM (10 PERCENT)` and `FOR SYSTEM_TIME AS OF TIMESTAMP '2024-01-01'` → `validate` code `unsupported_sql`, `transport.queries == []` |
| `test_cte_in_another_scope_does_not_mask_a_real_table` | M1 | the item-2 query with `functions={"count"}` → `(valid, code) == (False, "unsupported_source")`, `sent == []` |
| `test_bigquery_qualified_table_named_like_a_cte_is_catalog_qualified` | M1 | `WITH pub AS (SELECT a FROM ds.pub) SELECT a FROM ds.pub` → `validate` ok |
| `test_adapter_denies_table_sample_and_time_travel` | M1 | adapter level (`_pg`, `_code`; both clauses parse in the PostgreSQL dialect): both node kinds → `unsupported_sql`, `raw.calls == []` |
| `test_hidden_support_never_leaks` | M2 | existing; the use-only column has `project is False and use is True`, a projectable one `project is True` |
| `test_published_facts_carry_no_caller_rights` | M2 | `store.read_graph(...)` columns have `project is None and use is None` after a describe/context call |
| `test_describe_table_docstring_explains_column_rights` | M2 | the toolkit docstring names `project` and `use` |
| `test_first_publication_never_replaces_unmigrated_legacy_metadata` | M3 | existing; still passes |
| `test_declared_legacy_origin_guards_first_publication` | M3 | legacy page under `schema:legacy_alias`; `publish_graph(..., legacy_origin="legacy_alias")` → `migration_required`; with no declaration it publishes and records `warehouse` |
| `test_legacy_origin_cannot_change_or_be_shared` | M3 | a second publication with another declared origin → `invalid_config`; a second connection declaring an owned origin → `invalid_config`; `None` keeps the recorded origin |
| `test_service_passes_the_declared_legacy_origin` | M3 | `DatabaseGraphService` with `_connection().model_copy(update={"legacy_origin": "legacy_alias"})` and a legacy page under `schema:legacy_alias` → `build` raises `migration_required` |
| `test_mapping_rejects_a_mismatched_declared_origin` | M3 | `migrate_schema_graph(store, {"legacy": spec(legacy_origin="other")}, …)` → `migration_mapping_required` |
| `test_mapping_digest_is_unchanged_without_a_declared_origin` | M3 | `_mapping_digest` of a spec without `legacy_origin` equals the sha256 of the pre-change payload (dump without the key) |
| `test_demo_main_reports_only_verified_success` | M4 | existing; `_Boundary` returns structured answers; new cases `extra-person`, `substring`, `missing-structured-output` → failed |

### Integration Tests

| Test | Description |
|---|---|
| `test_postgres_search_path_pin_qualifies_public_types_and_defaults` | M5; skips without `GRAPH_DATABASE_TEST_PG_DSN` |
| `packages/ai-parrot/tests/bots/database/test_graph_agent.py` (existing) | the database agent still runs through the runtime |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py
- packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py
- packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py
- packages/ai-parrot/tests/bots/database/test_graph_agent.py
- packages/ai-parrot-tools/tests/test_graph_database.py
markers: none

### Validation Notes

> Inside a worktree run the contract with `PYTHONPATH` set to every `packages/*/src` of the worktree (the shared
> venv is editable-installed against the main checkout). On `origin/dev` (`a436cbe9e1`) the two `annotate_table`
> tests of `test_graph_runtime.py` fail with `NameError` (fixed by FEAT-976, not yet merged); every other
> contract test passes (250 passed). Adding the two `ColumnFact` fields changed no result in these suites
> (measured on `a436cbe9e1`). The M5 test skips without `GRAPH_DATABASE_TEST_PG_DSN`.

### Test Data / Fixtures

```python
# Reuse: test_graph_runtime.py _connection (:63), _table (:75), _scan (:140), _Enricher (:222), _BuildAdapter (:243),
# store (:308), _access (:181), _request (:519), _pg_runtime (:524), _governed (:539), _bigquery_runtime (:674);
# test_graph_adapters.py _pg (:244), _bq (:331), _bq_request (:337), _code (:347);
# test_graph_store.py store (:87), _snapshot (:30); test_graph_migration.py _connection (:19), _seed_table (:45);
# test_graph_navigator.py _load_demo (:503), _Boundary (:527), _host_policy (:572);
# test_graph_connector_contracts.py _limits (:25), _snapshot (:44), disposable (:61).
```

---

## 5. Acceptance Criteria

- [ ] AC1: PostgreSQL and BigQuery queries with `TABLESAMPLE`, `FOR SYSTEM_TIME AS OF` or `ONLY` are denied with `unsupported_sql` by `validate` and `execute`, and nothing reaches the engine; the adapter denies `TableSample`/`Version` on its own.
- [ ] AC2: An unqualified table that is a CTE name only in another scope is denied by `validate` with `unsupported_source`, matching `execute`; every query of `test_governed_queries_still_run` still validates.
- [ ] AC3: A BigQuery `db`-qualified table that shares a CTE's name validates and is executed with the connection's catalog.
- [ ] AC4: Every column of `describe_table`, `search_tables` and `plan_join` results carries `project` and `use` from the caller's grant; published snapshots carry `None`; `sample` is not exposed.
- [ ] AC5: With `ConnectionSpec.legacy_origin` declared, the first publication raises `migration_required` when legacy pages exist under that origin and records it as the connection's legacy origin otherwise; undeclared connections behave as today.
- [ ] AC6: A published connection's legacy origin cannot change through a different declaration, and two connections cannot own one origin (`invalid_config`, nothing written).
- [ ] AC7: A mapping whose spec declares a different legacy origin is rejected; the migration digest of undeclared specs is unchanged and completed migrations rerun idempotently.
- [ ] AC8: The demo reports "verified" only for an exact multiset match of the structured explicit list with `expected_people` and no clarification; extra people, substrings, missing structured output or a clarification exit 1.
- [ ] AC9: A real-PostgreSQL contract test (skipped without a DSN) proves scans render `public.mood` and `public.items_id_seq` while the default `search_path` would not, and execution after the scan raises no `schema_changed`.
- [ ] AC10: All Validation Contract tests pass (apart from the two FEAT-976 `annotate_table` failures while FEAT-976 is unmerged); `ruff check` is clean on changed files.

---

## 6. Codebase Contract

### Verified Imports

```python
from sqlglot import exp                                    # graph_runtime.py, graph_adapters.py (already imported)
from sqlglot.optimizer.scope import Scope, build_scope    # graph_runtime.py:15
from parrot.knowledge.wiki.schema.graph_models import ColumnFact, ColumnGrant, ConnectionSpec, GraphError
from parrot.knowledge.wiki.schema.graph_migration import migrate_schema_graph, _mapping_digest
from parrot.knowledge.wiki.schema.store import SchemaStore
from collections import Counter                            # navigator_graph_agent.py:23
from pydantic import BaseModel                             # pydantic v2, already a dependency
```

### Existing Class Signatures

```python
# graph_runtime.py
class GraphQueryRuntime:
    def describe(self, table_id: str) -> TableNode: ...                               # :236
    async def validate(self, request: QueryRequest) -> ValidationReport: ...          # :252
    @staticmethod
    def _parse_subset(sql: str, dialect: str, connection: ConnectionSpec) -> exp.Select: ...   # :392
    def _check_ast(self, analysis: SqlAnalysis, request: QueryRequest, access: GraphAccess, dialect: str) -> None: ...  # :427
    def _check_sources(self, analysis: SqlAnalysis, snapshot: GraphSnapshot, connection: ConnectionSpec, access: GraphAccess) -> None: ...  # :533

# graph_adapters.py
def _normalize_sql(request: QueryRequest, dialect: str) -> tuple[exp.Select, tuple[Any, ...]]: ...   # :130 (deny list :142)
def _referenced_tables(...)  # :160, per-scope rule via traverse_scope (:165) — unchanged

# graph_models.py
class ConnectionSpec(BaseModel):   # :37 — connection_id, driver, database, schemas, credentials_env, generation, billing_project, location (:49)
class ColumnFact(BaseModel):       # :92 — ref, data_type, nullable, ordinal, comment, default
class TableNode(BaseModel):        # :142
class ColumnGrant(BaseModel):      # :399 — project, use, sample
class GraphAccess(BaseModel):      # :409 — table_grants: dict[str, dict[str, ColumnGrant]]

# graph_retrieval.py
def _filter_table(table: TableNode, grants: dict[ColumnRef, ColumnGrant], category_ids: frozenset[str], *, preserve_prose: bool, preserve_comment: bool) -> TableNode: ...  # :496 (update dict :509)

# store.py
class SchemaStore:
    async def publish_graph(self, snapshot: GraphSnapshot, *, expected_revision: int) -> RefreshReport: ...   # :193 (guard :225-233, origin :234)

# graph_service.py
class DatabaseGraphService:
    def _connection(self, connection_id: str) -> ConnectionSpec: ...   # :470
    # publish_graph calls: :208 (annotate_table), :258 (_refresh)

# graph_migration.py
async def migrate_schema_graph(store: SchemaStore, mapping: dict[str, ConnectionSpec], *, backup_path: Path) -> MigrationReport: ...  # :31
def _validate_mapping(mapping: dict[str, ConnectionSpec]) -> None: ...   # :142
def _mapping_digest(mapping: dict[str, ConnectionSpec]) -> str: ...      # :157

# parrot_tools/graph_database.py
class GraphDatabaseToolkit:                                            # :19
    async def describe_table(self, table_id: str) -> TableNode: ...     # :41

# examples/database/navigator_graph_agent.py
def _contains_expected(answer: str, expected: tuple[str, ...]) -> bool: ...   # :99 (used :190)
async def main() -> None: ...                                                  # :146 (runtime :176, ask :185)

# parrot/models/responses.py
class AIMessage:  # output: Any (:99); structured_output: Optional[Any] (:191)
# parrot/bots/database/agent.py
class DatabaseAgent:
    async def ask(self, question, ..., structured_output: Optional[Any] = None, output_mode=None, **kwargs): ...  # :598, graph mode forwards it (:643)
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_TABLE_ARGS` check | `_parse_subset` | after `_DENIED_NODES` check | `graph_runtime.py:403` |
| scope walk | `_check_sources` | `build_scope` | `graph_runtime.py:15`, `:543` |
| `ColumnFact.project/use` | `_filter_table` | `model_copy` update | `graph_retrieval.py:509` |
| `legacy_origin` | `publish_graph` | service call sites | `graph_service.py:208`, `:258` |

### Does NOT Exist (Anti-Hallucination)

- `ColumnFact.project`, `ColumnFact.use`, `ConnectionSpec.legacy_origin`, `_TABLE_ARGS` — new in this spec.
- A `legacy_origin` parameter of `publish_graph` — new in this spec.
- A `test_graph_service.py` for the graph service — the graph service tests live in `test_graph_runtime.py`
  (`test_service.py` covers the legacy schema service).
- `pg_isready` on the dev host; any default PostgreSQL DSN in the environment — the M5 test must skip cleanly.
- `_AccessAnswer` — new in this spec (demo-local).

### Edit Sites (Blueprint Anchors)

| File | Action | Anchor |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py` | MODIFY | `_parse_subset` :392 (BigQuery block :420-424), `_check_sources` :533 (`ctes` :543) |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | MODIFY | `_normalize_sql` deny list :142 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` | MODIFY | `ConnectionSpec` :37-49, `ColumnFact` :92-102 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | MODIFY | `_filter_table` :509 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py` | MODIFY | `publish_graph` :193, :225-234 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | :208, :258 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py` | MODIFY | `_validate_mapping` :142, `_mapping_digest` :157 |
| `packages/ai-parrot-tools/src/parrot_tools/graph_database.py` | MODIFY | `describe_table` docstring :41 |
| `packages/ai-parrot/examples/database/navigator_graph_agent.py` | MODIFY | `_contains_expected` :99, `main` :146-200 |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | parametrize list :557-578, new M1 tests, new M3 service test |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` | MODIFY | new M1 adapter test |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | MODIFY | `test_hidden_support_never_leaks` :216, new M2 test |
| `packages/ai-parrot-tools/tests/test_graph_database.py` | MODIFY | new M2 docstring test |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py` | MODIFY | new M3 tests after :303 |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py` | MODIFY | new M3 tests |
| `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py` | MODIFY | `_Boundary` :527, test :597-640 |
| `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py` | MODIFY | new fixture + test |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Sanitized `GraphError(code, message)` with fixed messages; never echo SQL, names or values.
- Frozen Pydantic v2 models; `model_copy(update=...)`.
- Deny before any I/O; `sent == []` / `transport.queries == []` in every denial test.

### Decisions taken in this spec

- **Allow-list, not deny-list, for table modifiers (item 1).** sqlglot's `exp.Table` has many optional args
  (`sample`, `version`, `only`, `hints`, `partition`, `system_time`, `changes`, `when`, `rows_from`, …); a
  four-name allow-list rejects every current and future modifier. Plain queries in both dialects set only
  `this`, `db`, `catalog` and `alias` (checked with sqlglot 30.30.0). `FROM ONLY` becomes unsupported.
- **The adapter keeps its own rule (item 2).** The runtime gets a scope-aware rule; the adapter's existing
  per-scope check stays as an independent second gate rather than a shared helper.
- **Rights on `ColumnFact` (item 3).** Two optional fields on the existing model keep every tool's return type;
  a wrapper type would change the toolkit contract. Measured: no existing test result changes; the context grows
  by two short keys per column, inside the existing character budget.
- **Declared legacy origin (item 5, decided by the user).** An optional `ConnectionSpec.legacy_origin` instead of
  blocking every first publication while any legacy origin is unmigrated: unrelated legacy pages keep blocking
  nothing; a forgotten declaration falls back to today's behaviour.
- **Structured demo answer (item 4).** An exact multiset of a structured list catches extra, missing, merged and
  substring names; a provider that cannot return the structure fails closed instead of passing.

### Known Risks / Gotchas

- `graph_models.py` is edited by M2 and M3, and `test_graph_runtime.py` by M1 and M3: the M3 task runs after both.
- `_mapping_digest` is stored in `graph_connections.enrichment_digest` (`migration:<digest>`) by completed
  migrations: any change to the digest of an undeclared spec breaks their idempotent rerun.
- `build_scope` returns `None` for some unsupported shapes; that path must raise, never skip validation.
- Merge hazard (see `fce3580dcceb`): FEAT-976 also edits `graph_retrieval.py` and `test_graph_runtime.py`.
  Rebase on `origin/dev` and re-run the contract before `/sdd-done`.

### External Dependencies

None.

### Known Shortcuts

| Shortcut | Limit | When to upgrade |
|---|---|---|
| Implicit (superuser) list of the demo is not verified | a wrong superuser list still passes | if the demo gains `expected_superusers` |

---

## Decisions

```yaml
schema_version: 1
document_id: schema-graph-runtime-fixes
entries:
  - id: graph-sql-plain-table-references-only
    statement: The governed graph runtime accepts a table reference only with a name, schema, catalog and alias; any other table modifier, including TABLESAMPLE, FOR SYSTEM_TIME AS OF and ONLY, is rejected as unsupported_sql before I/O.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._parse_subset
    contradicts: []
    supersedes: []
    rationale: Sampling and time travel are outside the declared read subset and reached the engine; an allow-list also closes future sqlglot table args.
    rejected_alternatives:
      - Deny only TableSample and Version (leaves ONLY and later table args open).
  - id: graph-cte-references-resolve-by-scope
    statement: The runtime treats an unqualified table as a CTE reference only when its own scope selects a CTE of that name; schema-qualified tables are always physical.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._check_sources
    contradicts: []
    supersedes: []
    rationale: A global CTE-name set let validate accept queries the adapter denies and made BigQuery skip catalog qualification.
    rejected_alternatives:
      - Share one helper with the adapter (removes the independent second gate).
  - id: filtered-columns-carry-caller-rights
    statement: Columns of a caller's filtered table view carry project and use flags from that caller's grant; stored facts carry none and sample is never exposed.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#ColumnFact
    contradicts: []
    supersedes: []
    rationale: A use-only column looked projectable, so the model learned the rule only from a projection_denied failure.
    rejected_alternatives:
      - A wrapper return type for describe_table (changes the toolkit contract).
  - id: connection-declares-its-legacy-origin
    statement: A graph connection may declare the legacy schema origin it replaces; the first publication guards and records that origin, a published origin cannot change, and two connections cannot share one.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.publish_graph
    contradicts: []
    supersedes: []
    rationale: The guard checked only the connection id, so a connection could take the slot of legacy pages stored under another origin name and block their migration.
    rejected_alternatives:
      - Block every first publication while any legacy origin is unmigrated (blocks unrelated connections).
      - Document the limit only.
```

## Consequences

<!-- decision-audit: input_digest=sha256:0a893cc0427042419ff057ce6c70f0a096c0e2454ac5ffdd76d04390668cc2d4 evaluation_digest=sha256:33384c2e7c41fd7e91f27b49c88d5f3c0a54a004719bc7a88ac2669e3d0c032d rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-runtime-fixes#filtered-columns-carry-caller-rights@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#ColumnFact; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#ColumnFact impacts 9 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._bq_columns, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._bq_table, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._live_signature, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._read_pg_table, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._scan, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_runtime, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_table, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_snapshot, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_table
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-runtime-fixes#connection-declares-its-legacy-origin@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.publish_graph; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.publish_graph impacts 25 dependent(s): sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_runtime, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_caller_options_cannot_widen_the_governed_turn, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_cleanup_during_configure_leaves_nothing_live, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_cleanup_owns_runtime_once, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_configure_after_failure_does_not_report_success, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_configure_exact_tools_and_ask_routes, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_failed_setup_never_leaks_or_double_closes, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_foreign_tool_manager_is_neither_used_nor_wiped, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_prompt_text_and_role_grant_nothing, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_unconfigured_cleanup_closes_runtime_once, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_runtime, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_each_inactive_flag_excludes, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_explicit_access_with_and_without_foreign_keys, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_identity_is_use_only, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_implicit_superusers_are_separate, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_indistinguishable_destinations_clarify, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_repeated_slug_exposes_both_contexts, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_cas_rejects_stale_writer, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_ddl_fold_guard_uses_the_page_source, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_first_publication_never_replaces_unmigrated_legacy_metadata, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_graph_schema_version_is_independent_and_round_trips, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_publication_is_atomic, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_publication_keeps_annotations_alias_and_views, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_reader_pins_revision, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_unbuilt_graph_is_unavailable_and_authored_attrs_survive
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-runtime-fixes#graph-cte-references-resolve-by-scope@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._check_sources; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._check_sources impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._validate_boundary, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._validate_or_raise
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-runtime-fixes#graph-sql-plain-table-references-only@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._parse_subset; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._parse_subset impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._validate_boundary, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._validate_or_raise

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: knowledge-wiki, ledger-fix, schema-graph, sql-governance
- Targets resolved: 4/4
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
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 4,
    "targets_total": 4,
    "unmapped_tags": [
      "knowledge-wiki",
      "ledger-fix",
      "schema-graph",
      "sql-governance"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:33384c2e7c41fd7e91f27b49c88d5f3c0a54a004719bc7a88ac2669e3d0c032d",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:53462cd5d138ff42bf7af660b2b094db3baae99e46e120205739928b58b71feb",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#ColumnFact impacts 9 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._bq_columns, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._bq_table, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._live_signature, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._read_pg_table, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._scan, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_runtime, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_table, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_snapshot, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_table",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-runtime-fixes#filtered-columns-carry-caller-rights",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#ColumnFact"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:5d92be59eccbccb6091452207383b8d2e295a63ac34d6a82b8bf5de7f692eb7d",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.publish_graph impacts 25 dependent(s): sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_runtime, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_caller_options_cannot_widen_the_governed_turn, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_cleanup_during_configure_leaves_nothing_live, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_cleanup_owns_runtime_once, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_configure_after_failure_does_not_report_success, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_configure_exact_tools_and_ask_routes, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_failed_setup_never_leaks_or_double_closes, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_foreign_tool_manager_is_neither_used_nor_wiped, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_prompt_text_and_role_grant_nothing, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#test_unconfigured_cleanup_closes_runtime_once, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_runtime, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_each_inactive_flag_excludes, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_explicit_access_with_and_without_foreign_keys, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_identity_is_use_only, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_implicit_superusers_are_separate, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_indistinguishable_destinations_clarify, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#test_repeated_slug_exposes_both_contexts, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_cas_rejects_stale_writer, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_ddl_fold_guard_uses_the_page_source, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_first_publication_never_replaces_unmigrated_legacy_metadata, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_graph_schema_version_is_independent_and_round_trips, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_publication_is_atomic, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_publication_keeps_annotations_alias_and_views, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_reader_pins_revision, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py#test_unbuilt_graph_is_unavailable_and_authored_attrs_survive",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-runtime-fixes#connection-declares-its-legacy-origin",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.publish_graph"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:774547ae4ed3b7115242cc2f360f555095c893528fc76db48539724e9b929bea",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._check_sources impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._validate_boundary, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._validate_or_raise",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-runtime-fixes#graph-cte-references-resolve-by-scope",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._check_sources"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:f5a0545ba5776adb7b513362a5ea86f14f55a221bf657391da501c1654586819",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._parse_subset impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._validate_boundary, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._validate_or_raise",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-runtime-fixes#graph-sql-plain-table-references-only",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime._parse_subset"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:0a893cc0427042419ff057ce6c70f0a096c0e2454ac5ffdd76d04390668cc2d4",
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
    "structural_revision": "sha256:1ab12d9d030c225b83838e3bc8ed96829682b6a1bc409a5133d278a7bab056b4",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```
