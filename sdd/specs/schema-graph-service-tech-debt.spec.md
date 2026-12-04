---
type: feature
base_branch: dev
status: approved
projects: [ai-parrot]
tags: [database, knowledge-graph, access-control]
e2e:
  policy: none
docs:
  policy: required
  pages: [wiki/bots/graph-database-toolkit.md]
---

# Feature Specification: Graph database follow-ups — targeted refresh keys, no sampling, comment-aware hash, PostgreSQL limits

**Feature ID**: FEAT-961
**Date**: 2026-12-04
**Author**: Claude (sdd-fix)
**Status**: approved

## 1. Motivation & Business Requirements

### Problem Statement

Fix the four claimed issues of FixPlan group `fixgroup:9634f4afbcca`, all deferred findings of FEAT-938
(`graph-databasetoolkit`, merged in PR #2259). Authorization is the explicit `/sdd-fix fixgroup:9634f4afbcca`
invocation.

- `issue:7cfd471a090d` (bug, major) — a targeted refresh marks declared foreign keys stale and misses new
  ones. `PgGraphAdapter._scan` (and `BigQueryGraphAdapter.scan`) emit a declared-key relation only when its
  target table was scanned in the same pass, and `DatabaseGraphService._merged_relations` keeps a previous
  declaration only when both ends were rescanned; otherwise an incident change marks it `stale`.
- `issue:8e6ee38b25c2` (tech_debt, major) — when the host enables `SamplePolicy`, `_refresh` reads permitted
  row values, but the enrichment prompt only carries the text `sample support authorized`. Sensitive rows are
  read with no benefit.
- `issue:3b0d93cd73bc` (tech_debt, minor) — (a) the service and the runtime own separate adapters, so BigQuery
  sampling jobs do not count against runtime capacity; (b) the structural hash omits table and column comments,
  so a comment-only change never re-enriches and never invalidates; (c) an authorized sample request on an
  unchanged catalog is silently ignored; no runtime caller-cancellation test exists.
- `issue:b36599b43fb0` (tech_debt, major) — the PostgreSQL adapter's real-server paths lack contract cases for
  lock interleaving, role grant denial and byte-cap truncation; a fetch page is buffered before the byte cap;
  a saturated PostgreSQL adapter ends in `execution_timeout` instead of `capacity_exceeded`. (The CI step that
  sets `GRAPH_DATABASE_TEST_PG_DSN` already exists: `.github/workflows/ci.yml:404`, added by TASK-5895.)

### Goals

- G1. A targeted refresh keeps every declared foreign key that still exists on a rescanned source, removes
  the ones that no longer exist, and adds new ones whose target is already in the snapshot.
- G2. Graph builds never read table rows: `SamplePolicy(enabled=True)` is refused with `sampling_denied`
  before any I/O (decision taken with the user on 2026-12-04: stop sampling in v1).
- G3. A table or column comment change alters the structural hash, so it re-enriches the table and the
  freshness checks see it.
- G4. A cancelled runtime execution releases its capacity slot.
- G5. A second concurrent execution on one PostgreSQL adapter fails at once with `capacity_exceeded`; a role
  without the needed table privilege gets `access_denied`; result paging never fetches more rows than the
  remaining byte budget can plausibly hold.
- G6. Real-PostgreSQL contract cases cover lock interleaving, saturation, grant denial and byte-cap truncation.

### Non-Goals (explicitly out of scope)

- Sample-informed enrichment (sample values in the prompt, description support provenance, visibility
  filtering of sample-derived text). It needs its own spec. `PgGraphAdapter.sample` and
  `BigQueryGraphAdapter.sample` stay as they are; only the service stops calling them.
- `GraphEnricher` is unchanged (it still accepts `samples=`; the service passes none).
- No shared adapter registry between `DatabaseGraphService` and `GraphQueryRuntime`: with sampling refused, the
  service submits no BigQuery jobs (its scans use `tables.list`/`tables.get`), so point (a) has nothing left to
  count. The two classes keep their own adapters.
- A single oversized PostgreSQL row is still materialized by the driver before its size is known; BigQuery is
  still not exercised against a live project (no credentials in CI). Both are filed as a follow-up ledger issue.
- No change to `GraphQueryRuntime` capacity accounting, to the BigQuery adapter's execution path, or to CI.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:4db404c71b62dacfdf1230b65a8e958a352b778c35c04b676167f7002805a64d evaluation_digest=sha256:2246a36966f9fb8d12959eb7dbf60c2ab72e027b81f6ffc37984045ab57e9dec rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — declared keys on targeted refresh** (`graph_adapters.py`, `graph_service.py`).

- `PgGraphAdapter._scan` emits a relation for every foreign key whose referenced schema is one of
  `self.connection.schemas`, scanned in this pass or not (today: `if self._reference(schema, name) in by_ref`).
- `BigQueryGraphAdapter.scan` does the same with `if target.schema_name in self.connection.schemas`
  (today: `if target in known`; `_bq_table` already drops other projects).
- `DatabaseGraphService._merged_relations`: a previous `declared-key` relation whose **source** was rescanned
  (`source in accepted`) with a `verified` `foreign_keys` facet is dropped; the scan overlay re-adds it when the
  declaration still exists. Declarations live on the source table, so the source's facet alone proves presence
  or absence. All other branches are unchanged (human evidence kept; unvisited sources kept, `stale` when an
  end changed or vanished). The final filter, which keeps only relations whose two ends and columns exist in
  the merged tables, is unchanged, so a key to a table outside the snapshot is still left out.

**M2 — refuse sampling** (`graph_service.py`).

- `DatabaseGraphService._authorize` raises `GraphError("sampling_denied", "Sampling is not available in this
  version.")` when `sample_policy.enabled`, after the subject check and before any I/O. The per-column grant
  loop goes away, and so do the `encode_column_id` / `encode_table_id` imports it alone used.
- `_refresh` no longer calls `adapter.sample`; it calls `self.enricher.enrich(candidate, previous)`.
- Point (c) of `issue:3b0d93cd73bc` disappears with it: there is no sample request left to ignore.

**M3 — comment-aware structural hash** (`graph_adapters.py`).

- Both `_stable_hash([...])` calls (PostgreSQL `_read_pg_table`, BigQuery `_bq_table`) add the column comment to
  each column tuple — `(c.ref.path, c.data_type, c.nullable, c.ordinal, c.default, c.comment)` — and append the
  table comment (`comment` / `raw.get("description")`) as the last list element.
- Consequences: `_tables_needing_enrichment` and `_deterministic_tables` re-enrich a table after a comment change;
  `_merge_scan` treats it as changed; `_live_signature` / BigQuery's freshness comparison raise `schema_changed`
  for governed queries until the next `refresh`, exactly as for any other DDL. Snapshots built before this change
  carry the old hashes, so every governed query fails with `schema_changed` until one `refresh` per connection.

**M4 — runtime cancellation test** (`test_graph_runtime.py` only). `GraphQueryRuntime.execute` already releases
capacity in a `finally`; a test pins it.

**M5 — PostgreSQL limits** (`graph_adapters.py`).

- `PgGraphAdapter._execute_session`: if `self._lock.locked()`, raise
  `GraphError("capacity_exceeded", "The connection has no free execution capacity.")` before acquiring it. In
  asyncio the check and the uncontended `acquire()` cannot interleave.
- `PgGraphAdapter.execute`: a new `except pg_errors.InsufficientPrivilegeError` branch, placed before the generic
  `except Exception`, raises `GraphError("access_denied", "The database role cannot read a referenced
  object.")`.
- `PgGraphAdapter._read_pg_rows` replaces the fixed-prefetch iterator with explicit pages:
  `cursor = await statement.cursor(*values)`, then `await cursor.fetch(page)` in a loop. The first page is 1 row;
  each later page is `max(1, min(rows_left + 1, _CURSOR_PREFETCH, budget_left // largest_row + 1))`, where
  `largest_row` is the largest JSON size seen so far. Row and byte caps and the `truncated` flag keep their
  current meaning; a short page ends the read.

### Integration Points

None new. Public signatures are unchanged. Behaviour changes for hosts: `SamplePolicy(enabled=True)` now fails;
a comment edit requires a `refresh` before governed queries on that table succeed; a busy PostgreSQL adapter
rejects instead of queueing; privilege errors surface as `access_denied` instead of `query_failed`.

## 3. Module Breakdown

### Module 1 — Declared keys survive a targeted refresh (`issue:7cfd471a090d`)

- Modify `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` (two relation filters).
- Modify `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` (`_merged_relations`).
- Modify `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py`.
- Modify `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py`
  (`test_partial_and_targeted_refresh_keep_facts`, which asserts today's `stale` outcome).

### Module 2 — Graph builds never sample (`issue:8e6ee38b25c2`)

- Modify `graph_service.py` (`_authorize`, `_refresh`, imports).
- Modify `test_graph_runtime.py` (`test_no_sampling_without_explicit_grants` becomes the refusal test).
- Modify `wiki/bots/graph-database-toolkit.md` (§Sampling and the `sample` grant bullet).

### Module 3 — Comment-aware hash and runtime cancellation (`issue:3b0d93cd73bc`)

- Modify `graph_adapters.py` (both structural hashes).
- Modify `test_graph_adapters.py` (hash sensitivity), `test_graph_runtime.py` (cancellation).
- Modify `wiki/bots/graph-database-toolkit.md` (refresh after comment edits and after upgrading).

### Module 4 — PostgreSQL saturation, grant denial, bounded paging (`issue:b36599b43fb0`)

- Modify `graph_adapters.py` (`_execute_session`, `execute`, `_read_pg_rows`).
- Modify `test_graph_adapters.py` (the `_Statement` double gains an awaitable cursor with `fetch(n)`).
- Modify `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py`.

Modules run in order 1 → 2 → 3 → 4: they share `graph_adapters.py`, `graph_service.py` and the test files.

## 4. Test Specification

### Unit Tests

`test_graph_adapters.py` (PostgreSQL connection double `_PgConnection`, BigQuery double `_BigQueryClient`):

- Targeted PostgreSQL scan of `public.t001` alone emits its key to `other.parent`, which is not scanned.
- Targeted BigQuery scan of `d1.two` alone emits its key to `d1.one`.
- Two PostgreSQL scans that differ only in the table comment, or only in a column comment, give different
  structural hashes; same for a BigQuery `description` change.
- With `adapter._lock` held, `execute` fails with `capacity_exceeded` and issues no query.
- A connection double whose `LOCK TABLE` raises `pg_errors.InsufficientPrivilegeError` gives `access_denied`.
- Paging: the cursor double records each `fetch(n)`; the first is 1 and none exceeds the bound above; row and
  byte caps still set `truncated`.

`test_graph_runtime.py` (`_BuildAdapter`, `_ExecutionAdapter`, real `SchemaStore`):

- Targeted refresh of a structurally changed `orders` whose scan carries the declaration → the relation stays
  `eligible`; a later targeted scan without it → the relation is gone; a new key from `orders` to an unscanned
  table already in the snapshot is added.
- `SamplePolicy(enabled=True)` with full `project`+`sample` grants → `sampling_denied`; `scan_calls`,
  `sample_calls` and the stored revision are unchanged. A disabled policy still builds.
- Cancelling an in-flight `runtime.execute` raises `CancelledError`, leaves `runtime._active["warehouse"] == 0`,
  and a following execution succeeds.

### Integration Tests

`test_graph_connector_contracts.py`, against the disposable schema of the `disposable` fixture:

- Lock interleaving and saturation: while an admin transaction holds `ACCESS EXCLUSIVE` on `parent`, a governed
  query (timeout 1 s) ends in `execution_timeout`, and a second concurrent query on the same adapter ends at
  once in `capacity_exceeded`; after rollback the query succeeds.
- Grant denial: when the query role differs from the admin role, `REVOKE SELECT` on `parent` → `access_denied`.
  Skipped when the server does not allow creating the role.
- Byte cap: rows of a 600-character text column under `max_result_bytes=1024` → one row, `truncated is True`.

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
- packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py
markers: none

### Test Data / Fixtures

Existing doubles only, extended in place. The contract tests skip without `GRAPH_DATABASE_TEST_PG_DSN` (CI sets it
with `GRAPH_DATABASE_REQUIRE_PG=1`).

## 5. Acceptance Criteria

- AC1: A targeted refresh never marks a still-declared key `stale`, removes a dropped one, and adds a new key
  whose target is in the snapshot.
- AC2: No build or refresh reads a row; an enabled `SamplePolicy` fails with `sampling_denied` before any I/O.
- AC3: A comment-only change yields a new structural hash on both engines.
- AC4: A cancelled runtime execution frees its capacity slot.
- AC5: A busy PostgreSQL adapter rejects with `capacity_exceeded`; a privilege error maps to `access_denied`;
  paging follows the bound in §2.
- AC6: The listed tests pass; `ruff check` reports nothing on the changed files; the docs page states the new
  sampling and refresh rules.

## 6. Codebase Contract

Verified at `5860eaa9b8` (origin/dev); source identical to `fda7d46a92`.

### Verified Imports

- `from asyncpg import exceptions as pg_errors` — `graph_adapters.py:21`
- `encode_column_id,` / `encode_table_id,` in the `graph_models` import block — `graph_service.py:21-22`;
  their only use is `graph_service.py:325`.

### Existing Class Signatures

- `PgGraphAdapter._scan(self, raw: Any, targets: set[TableRef] | None) -> CatalogScan` — `graph_adapters.py:412`;
  relation filter `graph_adapters.py:457`.
- `PgGraphAdapter._read_pg_table(self, raw, reference, object_kind, comment)` — `graph_adapters.py:490`; hash
  `graph_adapters.py:556-565`.
- `PgGraphAdapter.execute(self, request, expected) -> ExecutionResult` — `graph_adapters.py:308`; exception chain
  `graph_adapters.py:320-328`.
- `PgGraphAdapter._execute_session(...)` — `graph_adapters.py:600`; `async with self._lock:` at `:604`.
- `PgGraphAdapter._read_pg_rows(self, raw, sql, values)` — `graph_adapters.py:626`; `_CURSOR_PREFETCH = 10` at `:50`.
- `BigQueryGraphAdapter.scan(self, targets=None) -> CatalogScan` — `graph_adapters.py:685`; filter `:737`.
- `BigQueryGraphAdapter._bq_table(self, reference, raw)` — `graph_adapters.py:938`; hash `:955-962`.
- `DatabaseGraphService._refresh(...)` — `graph_service.py:110`; sampling `:134-135`.
- `DatabaseGraphService._merged_relations(...)` — `graph_service.py:208`; declared-key branch `:225-231`.
- `DatabaseGraphService._authorize(connection, sample_policy, access)` — `graph_service.py:313`.
- `GraphQueryRuntime.execute` releases capacity in `finally` — `graph_runtime.py:273-277`.

### Does NOT Exist

- No shared adapter registry between `DatabaseGraphService` and `GraphQueryRuntime`.
- No `except pg_errors.InsufficientPrivilegeError` anywhere in `graph_adapters.py`.
- No runtime test cancels an in-flight `execute`.
- The `_Statement` double in `test_graph_adapters.py` has no awaitable cursor or `fetch`.

### Edit Sites

| File | Action | Anchor | Occurrences |
|---|---|---|---|
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py | MODIFY | `if self._reference(schema, name) in by_ref` | 1 |
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py | MODIFY | `if target in known` | 1 |
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py | MODIFY | `[(c.ref.path, c.data_type, c.nullable, c.ordinal, c.default) for c in columns],` | 2 (PostgreSQL `:559`, BigQuery `:958`) |
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py | MODIFY | `except (pg_errors.UndefinedTableError, pg_errors.UndefinedColumnError):` | 1 |
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py | MODIFY | `async for record in statement.cursor(*values, prefetch=prefetch):` | 1 |
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py | MODIFY | `async with self._lock:` | 3 (the one in `_execute_session`, `:604`) |
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py | MODIFY | `if source in accepted and target in accepted:` | 1 |
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py | MODIFY | `samples = await adapter.sample(candidate, sample_policy, access) if sample_policy.enabled else None` | 1 |
| packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py | MODIFY | `if not sample_policy.enabled:` | 1 |
| packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py | MODIFY | `class _Statement:` | 1 |
| packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py | MODIFY | `async def test_no_sampling_without_explicit_grants(` | 1 |
| packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py | MODIFY | `async def test_partial_and_targeted_refresh_keep_facts(` | 1 |
| packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py | MODIFY | `async def test_postgres_drift_interleavings(` | 1 |
| wiki/bots/graph-database-toolkit.md | MODIFY | `### Sampling` | 1 |

## 7. Implementation Notes & Constraints

No new dependency. Keep the diff inside the files above. Run the unit tests with
`PYTHONPATH=packages/ai-parrot/src`; the contract tests need `GRAPH_DATABASE_TEST_PG_DSN` pointing at a disposable
database (never commit it). The upgrade note (one `refresh` per connection after deploying M3) goes in the docs
page and the PR body.

## Worktree Strategy

One feature worktree, `feat-FEAT-961-schema-graph-service-tech-debt`, off `origin/dev`. The four tasks run
sequentially in it.

## Consequences

<!-- decision-audit: input_digest=sha256:4db404c71b62dacfdf1230b65a8e958a352b778c35c04b676167f7002805a64d evaluation_digest=sha256:2246a36966f9fb8d12959eb7dbf60c2ab72e027b81f6ffc37984045ab57e9dec rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/schema-graph-service-tech-debt.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: access-control, database, knowledge-graph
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
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "access-control",
      "database",
      "knowledge-graph"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/schema-graph-service-tech-debt.spec.md"
    }
  ],
  "evaluation_digest": "sha256:2246a36966f9fb8d12959eb7dbf60c2ab72e027b81f6ffc37984045ab57e9dec",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:4db404c71b62dacfdf1230b65a8e958a352b778c35c04b676167f7002805a64d",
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

- [x] Use samples as FEAT-938 intended, or stop reading them? — Stop sampling in v1 (user, 2026-12-04).
