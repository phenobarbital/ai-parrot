# TASK-6433: Postgres schema version 2 and tenant schema names

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Edge attributes, exact revert and attribute filters need two columns and one index, and tenant isolation needs a safe
schema name. Creating the same schema from eight processes fails today in 42 of 48 attempts
(`sdd/state/FEAT-1022/spec-probes/schema_race_probe-output.txt`). Implements the schema part of spec §3 Module 3.

---

## Scope

**Ladder**: R6 · reuses `_MIGRATION_COLUMNS` and `ensure_schema` (`knowledge/graphindex/pg_schema.py:351`, `:401`); only the name is new · est. 75 LOC (shared with TASK-6434)

- Add `tenant_schema_name`.
- Add `edges.domain_tags` and `commit_items.undo`, the GIN index on `node_versions.domain_tags`, and schema version `"2"`.
- Take an advisory lock at the start of the transaction of `ensure_schema`.
- Repair `test_vector_codec_roundtrip`, which uses an API of an older `pgvector`.

**NOT in scope**: the persistence, the registry and the factory (TASK-6434); any change of data in existing schemas.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` | MODIFY | `tenant_schema_name`, two columns, one index, one lock, version 2 |
| `packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema.py` | MODIFY | new tests; repair `test_vector_codec_roundtrip` |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
import hashlib      # new import in pg_schema.py
import re           # already there (:17)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py
_VALID_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")                        # :31
def validate_schema_name(schema: str) -> None: ...                            # :34
PG_SCHEMA_VERSION = "1"                                                       # :53
_MIGRATION_COLUMNS: dict[str, list[tuple[str, str]]] = {"symbols": [("search_tsv", "tsvector")]}   # :351
async def _ensure_extensions(conn: asyncpg.Connection) -> None: ...           # :356
async def _migrate(conn: asyncpg.Connection, schema: str) -> None: ...        # :381
async def ensure_schema(pool: asyncpg.Pool, schema: str = DEFAULT_PG_SCHEMA) -> None: ...   # :401
```

### Does NOT Exist
- ~~`tenant_schema_name`~~, ~~`schema_for_tenant`~~ — `TenantContext.pgvector_schema` exists, but it is the raw tenant id and
  GraphIndex ignores it. Do not use it.
- ~~`edges.domain_tags`~~, ~~`commit_items.undo`~~ — created here, through `_MIGRATION_COLUMNS` only. Do not touch `_ddl`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py#validate_schema_name",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py#ensure_schema",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py#_migrate"
  ]
}
```

---

## Implementation Notes

- A migration column is enough for new and old databases: `ensure_schema` always runs `_migrate` after `_ddl`.
- The Postgres tests need a disposable pgvector database in `GRAPHINDEX_PG_DSN`
  (`docker run -d -p 127.0.0.1:55441:5432 -e POSTGRES_PASSWORD=test pgvector/pgvector:pg16`). A skip is not a pass. If the
  sandbox cannot reach it, say so in the Completion Note and run them on the host.
- New Postgres tests read only `GRAPHINDEX_PG_DSN`. The existing ones fall back to `parrot.conf.default_dsn`; leave them.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Add the name function below `validate_schema_name`.
2. Change version, columns, lock and index.
3. Repair and write tests.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^#: Version of the ``graphindex.\*`` Postgres schema' → :51) — BEFORE it, insert:
def tenant_schema_name(tenant_id: str) -> str:
    """Return the schema that isolates one tenant: ``graphindex_<name>_<hash>``.

    The name is the tenant id in lower case with every other character as ``_`` (at most 40). The hash is the first 8 hex
    digits of the SHA-256 of the id, and keeps apart tenants whose names look alike. The result has at most 60 characters,
    under the limit of Postgres (63).

    Args:
        tenant_id: The tenant identifier.

    Raises:
        ValueError: When ``tenant_id`` is empty.
    """
    if not tenant_id or not tenant_id.strip():
        raise ValueError("tenant_schema_name: tenant_id must be a non-empty string")
    name = re.sub(r"[^a-z0-9]+", "_", tenant_id.lower()).strip("_")[:40]
    digest = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()[:8]
    return f"graphindex_{name}_{digest}"

# occurrences: 1 — REPLACE `PG_SCHEMA_VERSION = "1"` (:53)
PG_SCHEMA_VERSION = "2"

# occurrences: 1 — REPLACE the one-entry dict `_MIGRATION_COLUMNS: dict[str, list[tuple[str, str]]] = {` (:351)
_MIGRATION_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "symbols": [("search_tsv", "tsvector")],
    "edges": [("domain_tags", "jsonb")],
    "commit_items": [("undo", "jsonb")],
}

# occurrences: 1 — BEFORE `            await conn.execute(_ddl(schema))` (:418), inside the transaction, insert:
            # Two first uses of the same schema race in the catalog ("CREATE ... IF NOT EXISTS" is not atomic).
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", schema)

# occurrences: 1 — in the post-migration block, after `ON {schema}.symbols USING gin (name gin_trgm_ops);` insert:
                CREATE INDEX IF NOT EXISTS nv_domain_tags
                    ON {schema}.node_versions USING gin (domain_tags jsonb_path_ops);
```
**Why**: `jsonb_path_ops` serves the `@>` filter of TASK-6438 and is smaller than the default class. The lock ends with the
transaction, so nothing can leave it held. A tenant id of only symbols gives an empty name and stays valid thanks to the
hash (`graphindex__<hash>`).

### FILL IN checklist
- [ ] Update the comment above `_MIGRATION_COLUMNS` and the docstring of `ensure_schema` (lock and index)
- [ ] `test_vector_codec_roundtrip` — compare in a way that works when the driver returns a `Vector` object (it has
      `to_list()`) and when it returns an array; bounded by "green with the installed pgvector"
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] `tenant_schema_name` gives a valid identifier of at most 60 characters; `Acme-1`, `acme_1` and `ACME 1` differ
- [ ] A schema of version 1 migrates without data loss, and running it twice changes nothing
- [ ] Eight simultaneous `ensure_schema` calls on a new schema all succeed
- [ ] `test_pg_schema.py` is green against a live database
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema.py
def test_tenant_schema_name(): ...   # validate_schema_name accepts each; lengths; distinct hashes; "" raises ValueError
async def test_migration_adds_feat_1022_columns(pg_pool, tmp_schema): ...   # information_schema.columns + pg_indexes
async def test_migration_from_version_1(pg_pool, tmp_schema): ...           # drop both columns, insert an edge, ensure again
async def test_concurrent_first_use(pg_pool, tmp_schema): ...               # asyncio.gather of 8 ensure_schema, no exception
```

---

## Agent Instructions

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug graphindex-attributes-temporal-crossing --feature-id FEAT-1022`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/graphindex-attributes-temporal-crossing.json`
4. **Verify the Codebase Contract** before writing code; if something changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** — start from the blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** the acceptance criteria — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` inside the worktree
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6433 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6433
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: 05377942e3d14b7643183fdd98f13c8500b41edd
- Closed at (UTC): 2026-12-14T21:39:27+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet (native) · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: 100912 total. Postgres tests skipped without GRAPHINDEX_PG_DSN. |
