---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [graphindex, postgres, concurrency, bugfix]
docs:
  policy: required
  pages: [wiki/knowledge/graphindex.md]
  api_modules: [parrot.knowledge.graphindex.pg_schema]
---

# Feature Specification: GraphIndex Postgres extension bootstrap is race-safe across tenants

**Feature ID**: FEAT-1062
**Date**: 2026-12-20
**Author**: Jesus Lara (via /sdd-fix, actor agent:sdd-fix:322eaae3)
**Status**: approved
**Target version**: next ai-parrot release

---

## 1. Motivation & Business Requirements

> Source: ledger `issue:7186647f01ef` (major bug), fix group `fixgroup:309f6cff2a71`, SDD lane, and
> `issue:5434d346ef14` (minor bug in the same function, found while researching the first one and claimed by the same
> actor). The task of this feature carries one `**Discovered-from**:` line per issue.

### Problem Statement

`pg_schema._ensure_extensions(conn)` runs `CREATE EXTENSION IF NOT EXISTS` for `vector`, `btree_gist` and `pg_trgm`
(`pg_schema.py:219`, `:384`). Two callers run it without any lock:

- `ensure_schema()` (`:448`), before it takes the per-schema session lock `pg_advisory_lock(hashtext(schema))`
  (`:455`). The lock key is the schema name, so it only serialises first uses of the same schema.
- `create_pg_pool()` (`:577`), on a bootstrap connection, before the pool exists.

`CREATE EXTENSION IF NOT EXISTS` is not atomic. When two sessions both find an extension missing, both insert it into
`pg_extension`. The second fails with a unique violation on `pg_extension_name_index`. On a fresh database, two tenants
(tenant schemas, FEAT-1022) whose first uses overlap can therefore fail to start. `test_concurrent_first_use`
(`test_pg_schema.py:211`) runs 8 callers on one schema only, and the dev database already has the extensions, so it
cannot catch this.

The failure is also reported wrongly (`issue:5434d346ef14`). `asyncpg` is imported only under `if TYPE_CHECKING:`
(`:22-23`), so the handler `except asyncpg.PostgresError` (`:398`) raises
`NameError: name 'asyncpg' is not defined` at runtime instead of the documented `RuntimeError` that names the
extension. Reproduced on `21df5cc1bf` with a fake connection whose `execute` raises
`asyncpg.exceptions.InsufficientPrivilegeError`. This hits every extension failure, not only the race: a missing
privilege, or an extension the server does not ship.

### Goals
- G1. Overlapping first uses on one database never fail on extension creation, whatever the mix: `ensure_schema()`
  calls on different schemas, `create_pg_pool()` bootstraps, or both.
- G2. When an extension cannot be created, `_ensure_extensions` raises the documented `RuntimeError` naming the
  extension, with the asyncpg error as its cause. It never raises `NameError`.
- G3. Importing `pg_schema` still does not import `asyncpg` (`test_pg_schema_import_clean.py` stays green).

### Non-Goals (explicitly out of scope)
- No change to the per-schema lock in `ensure_schema()` or to its transaction: commit `bdc47c8c77` fixed that path.
- No change to the other modules that run `CREATE EXTENSION IF NOT EXISTS vector`
  (`memory/episodic/backends/pgvector.py:112`, `stores/postgres.py:385`, `stores/multimodal_schema.py:197`,
  `advisors/catalog/schema.py:13`, ontology `vocabulary/pg_schema.py:134`). They do not take the new lock; the retry
  of §2 step 3 covers a race with them on the GraphIndex side only.
- No fast path that skips `CREATE EXTENSION` when `pg_extension` already lists the extension: `IF NOT EXISTS` is a
  no-op then.
- Deferred: a live-Postgres regression test. CI starts Postgres only for the ontology vocabulary job
  (`.github/workflows/ci.yml:389`), and a database that already has the extensions cannot reproduce the race. Revisit
  when the graphindex Postgres tests get a CI database.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:fb64ea6daafe8c059d3fbf4c9f8fa1e01de5695b7385b64556c9727b6a4225e7 evaluation_digest=sha256:7effceeef12dcac392736a1adbab9df49c61bd2bb4fb05ac40d7a419e8aa527d rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Every change is inside `_ensure_extensions`, so both callers get it. `ensure_schema()` and `create_pg_pool()` keep
their code.

1. **One lock for the whole database.** A new module constant `_EXTENSIONS_LOCK_KEY = "parrot-graphindex:extensions"`.
   `_ensure_extensions` runs `SELECT pg_advisory_lock(hashtext($1))` with that key, bound as `$1`, before the first
   `CREATE EXTENSION`, and `SELECT pg_advisory_unlock(hashtext($1))` in a `finally` block. It is a session-level
   lock, the kind `ensure_schema()` already uses (`:455`, `:479`). The key contains `:`, which
   `validate_schema_name` rejects, so it never equals a schema name, the input of the per-schema key.
2. **No nesting.** The lock is released before `_ensure_extensions` returns, and `ensure_schema()` takes its
   per-schema lock only afterwards (`:448`, then `:455`). No session holds both locks, so there is no lock-order
   deadlock. Both callers run it outside a transaction; the docstring states that precondition.
3. **One retry on a unique violation.** Sessions outside this module (other parrot stores that create `vector`) do not
   take the lock. When `CREATE EXTENSION IF NOT EXISTS <ext>` raises `asyncpg.exceptions.UniqueViolationError`, the same
   statement runs once more: by then the other creator has committed and `IF NOT EXISTS` sees it. A second
   `UniqueViolationError` becomes the `RuntimeError` of step 4.
4. **Errors.** `asyncpg` is imported inside `_ensure_extensions`, as `create_pg_pool()` already does (`:564`). Any other
   `asyncpg.PostgresError` from a `CREATE EXTENSION` raises the existing `RuntimeError` message, unchanged,
   `from exc`. Errors of the lock and unlock statements propagate unchanged, as in `ensure_schema()`.

### Component Diagram
```
create_pg_pool() ── bootstrap conn ──┐
                                     ├─→ _ensure_extensions(conn)
ensure_schema() ──── pool conn ──────┘      import asyncpg  (local)
                                            pg_advisory_lock(hashtext(_EXTENSIONS_LOCK_KEY))
                                            CREATE EXTENSION IF NOT EXISTS vector / btree_gist / pg_trgm
                                                UniqueViolationError → run once more
                                            finally: pg_advisory_unlock(hashtext(_EXTENSIONS_LOCK_KEY))
ensure_schema() then: pg_advisory_lock(hashtext(schema)) → transaction → unlock      (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `ensure_schema` (`pg_schema.py:429`) | caller, unchanged | Calls `_ensure_extensions` at `:448`, before its per-schema lock at `:455`. |
| `create_pg_pool` (`pg_schema.py:527`) | caller, unchanged | Calls it at `:577` on the bootstrap connection, then closes that connection (`:579`). |
| `asyncpg.exceptions.UniqueViolationError` | uses | Subclass of `asyncpg.PostgresError`, SQLSTATE `23505` (checked in the shared venv). |

### Data Models

None.

### New Public Interfaces

None. `_EXTENSIONS_LOCK_KEY` and `_ensure_extensions` are private.

### Worktree Strategy
- Isolation: one feature worktree. The `sdd-coder` engine gives each task its own sub-worktree.
- Module dependency graph: one module, no edges.
- Shared files: none.
- Exclusive resources: none.
- Cross-feature dependencies: none.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: race-safe extension bootstrap | R7 | session advisory-lock statements — verified: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py:455`; local `import asyncpg` — verified: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py:564`; `asyncpg.exceptions.UniqueViolationError` from the declared `asyncpg` (`packages/ai-parrot/pyproject.toml:305`). No shared advisory-lock helper and no database-wide lock in graphindex: see Does NOT Exist; query: `rg -n "def \w*advisory\w*\(" packages/ --glob '*.py'` | G1, G2, G3; AC1–AC8 | 1 constant, lock and unlock around the loop, a one-retry branch, a local import, one doc bullet | ~25 |

Totals: 1 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 1 · est. new LOC ~25

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: race-safe extension bootstrap | yes | Lock key, lock and unlock statements, retry count, error type and message, import placement and test names are fixed in §2, §4 and the skeleton below | — |

### Module 1: Race-safe extension bootstrap
- **Path**: `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py`; tests in
  `packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py` (new); docs in
  `wiki/knowledge/graphindex.md`
- **Responsibility**: serialise `CREATE EXTENSION` across every GraphIndex schema of one database, retry once on a
  unique violation, raise the documented `RuntimeError` on failure, and document the behaviour.
- **Depends on**: nothing new. `asyncpg` is already a declared dependency.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py  (modifies pg_schema.py:219, :384-404)

  #: Key of the session-level advisory lock that serialises CREATE EXTENSION across every GraphIndex schema of one
  #: database. It contains ":", which validate_schema_name() rejects, so it never equals a schema name, the input of
  #: the per-schema lock key in ensure_schema().
  _EXTENSIONS_LOCK_KEY = "parrot-graphindex:extensions"


  async def _ensure_extensions(conn: asyncpg.Connection) -> None:  # verified: pg_schema.py:384
      """Create the Postgres extensions this schema requires, serialised database-wide.

      ``CREATE EXTENSION IF NOT EXISTS`` is not atomic: two sessions that both find an extension missing both
      insert it, and the second fails with a unique violation on ``pg_extension_name_index``. This function holds
      the session-level advisory lock ``pg_advisory_lock(hashtext(_EXTENSIONS_LOCK_KEY))`` around every
      ``CREATE EXTENSION`` and releases it in a ``finally`` block before returning, so it never nests inside the
      per-schema lock of ``ensure_schema()``. A session that does not take this lock (another parrot store creating
      ``vector``) can still race, so a ``UniqueViolationError`` is retried once, when ``IF NOT EXISTS`` sees the
      committed extension. ``asyncpg`` is imported here, not at module level, so importing this module stays free
      of it.

      Args:
          conn: An open asyncpg connection with sufficient privilege, outside any transaction.

      Raises:
          RuntimeError: When an extension cannot be created (missing privilege, extension not available on the
              server, or a second unique violation), with the existing actionable message and the asyncpg error as
              ``__cause__``. Errors of the lock and unlock statements propagate unchanged.
      """
  ```
  Docs: the `- **Cost.**` bullet of "One Schema per Tenant" (`wiki/knowledge/graphindex.md:321`) also says that
  overlapping first uses, of one tenant or of several, are safe: the extensions (`vector`, `btree_gist`, `pg_trgm`) are
  created under one lock for the whole database and each schema's tables under a lock of their own, and an extension
  that cannot be created raises `RuntimeError` naming it.

---

## 4. Test Specification

### Unit Tests

All in the new `test_pg_schema_extensions.py`. No database: a fake connection records every statement.

| Test | Module | Description |
|---|---|---|
| `test_lock_wraps_every_create_extension` | M1 | The statements are exactly: lock, `CREATE EXTENSION IF NOT EXISTS` for `vector`, `btree_gist`, `pg_trgm`, unlock. Lock and unlock bind `_EXTENSIONS_LOCK_KEY`. |
| `test_lock_key_is_not_a_schema_name` | M1 | `validate_schema_name(_EXTENSIONS_LOCK_KEY)` raises `ValueError`. |
| `test_failure_raises_runtime_error_and_unlocks` | M1 | `CREATE EXTENSION IF NOT EXISTS btree_gist` raises `asyncpg.exceptions.InsufficientPrivilegeError`: `RuntimeError` naming `btree_gist`, `__cause__` is that error, `pg_trgm` is never attempted, unlock is the last statement. Guards `issue:5434d346ef14`. |
| `test_unique_violation_retried_once` | M1 | The first `CREATE EXTENSION IF NOT EXISTS vector` raises `UniqueViolationError`, the second succeeds: no error, `vector` attempted twice, the others once, unlock last. |
| `test_second_unique_violation_raises_runtime_error` | M1 | `vector` raises `UniqueViolationError` twice: `RuntimeError` naming `vector`, unlock last. |
| `test_concurrent_first_use_of_two_schemas_on_fresh_database` | M1 | A fake server with no extensions, an `asyncio.Lock` per advisory key, and a non-atomic `CREATE EXTENSION IF NOT EXISTS` (check, yield to the event loop, insert, `UniqueViolationError` when the name was taken meanwhile). `asyncio.gather` of `ensure_schema()` on two different schemas, through two fake pools on that server: both succeed and each extension is created once. Fails on the current code. |
| `test_ensure_schema_releases_extension_lock_before_schema_lock` | M1 | In the statement log of `ensure_schema(pool, "graphindex_t")`, the extension unlock comes before `pg_advisory_lock` with the schema name. |
| `test_create_pg_pool_bootstrap_takes_extension_lock` | M1 | `asyncpg.connect` and `asyncpg.create_pool` monkeypatched: the bootstrap connection runs lock, the three `CREATE EXTENSION`, unlock, and is closed. |

### Integration Tests

| Test | Description |
|---|---|
| `packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py` (whole file) | Drives `ensure_schema()` and `create_pg_pool()` end to end against a fake server. |
| `packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_import_clean.py` (whole file, existing) | Importing `pg_schema` loads no forbidden module; guards the local `asyncpg` import. |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py
- packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_import_clean.py
markers: none

### Validation Notes

`test_pg_schema.py` stays out of the contract: its fixtures need a reachable Postgres. Locally they error with
`ConnectionRefusedError`, and CI starts no database for it.

### Test Data / Fixtures
```python
class FakeServer:
    """Shared state of one fake database: installed extensions and one asyncio.Lock per advisory key."""

class FakeConnection:
    """Records (sql, args); runs advisory locks and a non-atomic CREATE EXTENSION IF NOT EXISTS on a FakeServer."""

class FakePool:
    """``acquire()`` yields a new FakeConnection on the shared FakeServer."""
```

---

## 5. Acceptance Criteria

> This feature is complete when ALL of the following are true:

- [ ] AC1: `_ensure_extensions` holds `pg_advisory_lock(hashtext(_EXTENSIONS_LOCK_KEY))` around every
      `CREATE EXTENSION` and releases it in a `finally` block on every path, success or error.
- [ ] AC2: Two concurrent `ensure_schema()` calls on different schemas against a fresh fake database both succeed,
      and each extension is created once.
- [ ] AC3: A `UniqueViolationError` from `CREATE EXTENSION` is retried exactly once; a second one raises
      `RuntimeError`.
- [ ] AC4: Any `asyncpg.PostgresError` from `CREATE EXTENSION` raises `RuntimeError` naming the extension, with the
      asyncpg error as `__cause__`. `NameError` never escapes (`issue:5434d346ef14`).
- [ ] AC5: In `ensure_schema()` the extension lock is released before the per-schema lock is taken, and the bootstrap
      connection of `create_pg_pool()` takes and releases the extension lock.
- [ ] AC6: `test_pg_schema_import_clean.py` passes: importing `pg_schema` does not import `asyncpg`.
- [ ] AC7: `wiki/knowledge/graphindex.md` "One Schema per Tenant" says that overlapping first uses are safe and how an
      extension failure surfaces.
- [ ] AC8: `pytest packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_import_clean.py`
      passes, and `ruff check` is clean on the changed Python files.
- [ ] Regression (outside the Validation Contract): the tests of `test_pg_schema.py` that need no database
      (`test_tenant_schema_name`, `test_resolve_regconfig_mapping`, `test_no_sqlalchemy_imports`,
      `test_default_dsn_fallback`, `test_validate_schema_name_*`) still pass.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies
      (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.
> Implementation agents MUST NOT reference imports, attributes, or methods
> not listed here without first verifying they exist via `grep` or `read`.

### Verified Imports
```python
from parrot.knowledge.graphindex import pg_schema  # verified: packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema.py:11
import asyncpg  # verified: local import at packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py:564; TYPE_CHECKING-only at :22-23
from asyncpg.exceptions import InsufficientPrivilegeError, UniqueViolationError  # verified in the shared venv: both subclass asyncpg.PostgresError
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py
_VALID_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")  # line 32
def validate_schema_name(schema: str) -> None:  # line 35 — ValueError on a non-matching name
DEFAULT_PG_SCHEMA = "graphindex"  # line 84
_REQUIRED_EXTENSIONS = ("vector", "btree_gist", "pg_trgm")  # line 219
def _ddl(schema: str) -> str:  # line 222
async def _ensure_extensions(conn: asyncpg.Connection) -> None:  # line 384 — except asyncpg.PostgresError at :398
async def _migrate(conn: asyncpg.Connection, schema: str) -> None:  # line 407 — conn.fetch(...), then conn.execute(ALTER TABLE ...)
async def ensure_schema(pool: asyncpg.Pool, schema: str = DEFAULT_PG_SCHEMA) -> None:  # line 429
    # pool.acquire() :447; _ensure_extensions(conn) :448; pg_advisory_lock(hashtext($1)) :455;
    # conn.transaction() :457; pg_advisory_unlock(hashtext($1)) :479
async def create_pg_pool(dsn: Optional[str] = None, *, schema: str = DEFAULT_PG_SCHEMA, min_size: int = 1, max_size: int = 10, **kwargs: Any) -> asyncpg.Pool:  # line 527
    # import asyncpg :564; from pgvector.asyncpg import register_vector :565; asyncpg.connect :575;
    # _ensure_extensions(bootstrap_conn) :577; bootstrap_conn.close() :579; asyncpg.create_pool :585
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_ensure_extensions` lock | `pg_advisory_lock(hashtext($1))` / `pg_advisory_unlock(hashtext($1))` | `conn.execute` | `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py:455`, `:479` |
| `ensure_schema` | `_ensure_extensions(conn)` | call (unchanged) | `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py:448` |
| `create_pg_pool` | `_ensure_extensions(bootstrap_conn)` | call (unchanged) | `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py:577` |

### Does NOT Exist (Anti-Hallucination)
- ~~A shared advisory-lock helper~~. Query: `rg -n "def \w*advisory\w*\(" packages/ --glob '*.py'` found only tests and
  `check_spec_consequences._requires_advisory_warning`. `parrot/migrations/runner.py:90` is a private try-lock loop on
  its own key, not reusable here.
- ~~A database-wide lock in graphindex~~. Query: `rg -n "pg_advisory" packages/ai-parrot/src/parrot/knowledge/graphindex`
  found only the per-schema lock at `pg_schema.py:455`, `:479`.
- ~~A runtime module-level `asyncpg` in `pg_schema`~~: it is imported only under `TYPE_CHECKING` (`:22-23`). Do not
  add a module-level import: `test_pg_schema_import_clean.py` forbids it.
- ~~`_EXTENSIONS_LOCK_KEY`~~: added by this feature.

### Edit Sites (Blueprint Anchors)

Verified against: `67f72a1729`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` | MODIFY | `_REQUIRED_EXTENSIONS = ("vector", "btree_gist", "pg_trgm")` (add `_EXTENSIONS_LOCK_KEY` after it) | `pg_schema.py:219` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` | MODIFY | `async def _ensure_extensions(conn: asyncpg.Connection) -> None:` (docstring and body, through `:404`) | `pg_schema.py:384` | 1 |
| `packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_extensions.py` | CREATE | — | — | — |
| `wiki/knowledge/graphindex.md` | MODIFY | `- **Cost.** The first use of a tenant creates its tables.` | `graphindex.md:321` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Write the lock and unlock statements the way `ensure_schema()` does (`:455`, `:479`): the key bound as `$1`, never
  spliced into the SQL, and the unlock in `finally`.
- Import `asyncpg` inside the function, as `create_pg_pool()` does (`:564`).
- Keep the existing `RuntimeError` message text.
- Google-style docstrings, type hints, 120 columns, `logger` and never `print` (`codebase-conventions.md`).

### Known Risks / Gotchas
- **Lock order.** There is no deadlock only because the extension lock is released before the per-schema lock is taken.
  `test_ensure_schema_releases_extension_lock_before_schema_lock` guards that order.
- **Transaction precondition.** Inside an aborted transaction the retry of step 3 would fail with
  "current transaction is aborted". Both callers run outside a transaction; keep it that way.
- **Key collisions.** `hashtext()` returns an `int4`, a key space shared with the other advisory-lock users of the
  database (the ontology vocabulary schema lock, the migrations runner). A collision only adds waiting, never a wrong
  result.
- **Foreign creators.** Other modules do not take the lock; the single retry covers them. Two unique violations in a row
  on one extension would need two foreign creators racing on it, and they raise `RuntimeError`.
- **Dropped connections.** `create_pg_pool()` closes the bootstrap connection, which drops a session lock whose unlock
  could not run. A pool connection relies on asyncpg's reset on release (`pg_advisory_unlock_all`), as
  `ensure_schema()` already does.
- **Tests in a worktree.** `packages/ai-parrot/tests/knowledge/graphindex/conftest.py` puts the main checkout's
  `packages/ai-parrot/src` first on `sys.path` when that path is not already on it. Check that `pg_schema.__file__`
  inside the pytest run is the worktree's before trusting a green run.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | None new. `asyncpg` is already declared (`packages/ai-parrot/pyproject.toml:305`). |

### Known Shortcuts

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:fb64ea6daafe8c059d3fbf4c9f8fa1e01de5695b7385b64556c9727b6a4225e7 evaluation_digest=sha256:7effceeef12dcac392736a1adbab9df49c61bd2bb4fb05ac40d7a419e8aa527d rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/578557292791/scratchpad/dev-clone-pgschema/sdd/specs/graphindex-pg-schema-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: bugfix, concurrency, postgres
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
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "bugfix",
      "concurrency",
      "postgres"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/578557292791/scratchpad/dev-clone-pgschema/sdd/specs/graphindex-pg-schema-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:7effceeef12dcac392736a1adbab9df49c61bd2bb4fb05ac40d7a419e8aa527d",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:fb64ea6daafe8c059d3fbf4c9f8fa1e01de5695b7385b64556c9727b6a4225e7",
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
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

No open questions. Both fixes suggested in `issue:7186647f01ef` are adopted together: a lock with one fixed key around
`_ensure_extensions`, and one retry on `UniqueViolationError` for creators outside this module.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document: the source is a ledger issue routed by /sdd-fix) ·
> Transcript: —

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/graphindex.md` — update: the "Cost." bullet of "One Schema per Tenant" says overlapping first uses
    are safe and how an extension failure surfaces.
- **API modules**:
  - `parrot.knowledge.graphindex.pg_schema`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-20 | Jesus Lara (via /sdd-fix) | Initial spec from issue:7186647f01ef and issue:5434d346ef14 |
