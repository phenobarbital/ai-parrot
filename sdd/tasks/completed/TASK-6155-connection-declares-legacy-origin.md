# TASK-6155: A graph connection declares the legacy origin it replaces

**Feature**: FEAT-978 — Schema graph — FEAT-938 review gaps: SQL subset, column rights, legacy origin, demo and search_path proof
**Spec**: `sdd/specs/schema-graph-runtime-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6153, TASK-6154
**Assigned-to**: unassigned

**Discovered-from**: `issue:da8bcf2c5f6c`

---

## Context

On a connection's first publication, `SchemaStore.publish_graph` looks for legacy pages only under
`schema:<connection_id>`. Legacy pages of the same database stored under another origin name are missed; the new
connection takes the slot and the later migration of those pages is refused (`issue:da8bcf2c5f6c` item 5). The user
chose an explicit declaration on `ConnectionSpec`. Implements spec §3 Module 3, rules **R-L1**, **R-L2**, **R-L3**.
Depends on TASK-6154 (same `graph_models.py`) and TASK-6153 (same `test_graph_runtime.py`).

---

## Scope

**Ladder**: R2 · reuses the first-publish guard (`store.py:225`), `_validate_mapping` and `_mapping_digest` · est. ~45 LOC

- `ConnectionSpec.legacy_origin: str | None = Field(default=None, min_length=1)` (R-L1).
- `publish_graph(..., legacy_origin: str | None = None)` with the first-publish and later-publish rules (R-L2).
- The service passes `connection.legacy_origin` at both `publish_graph` calls (R-L1).
- Migration rejects a mismatched declaration and keeps the digest of undeclared specs unchanged (R-L3).
- Tests in `test_graph_store.py`, `test_graph_migration.py` and one service test in `test_graph_runtime.py`.

**NOT in scope**: automatic origin discovery; blocking publications on unrelated legacy origins; any change to the
legacy projection code below the guard, or to `_legacy_origins` / `_owned_origins`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` | MODIFY | `ConnectionSpec.legacy_origin` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py` | MODIFY | `publish_graph` parameter and checks |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | pass `legacy_origin` at `:208`, `:258` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py` | MODIFY | `_validate_mapping`, `_mapping_digest` |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py` | MODIFY | two tests appended at end of file |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py` | MODIFY | two tests appended at end of file |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | one service test (mid-file) + one import |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pydantic import Field                                         # graph_models.py already uses Field (e.g. ConnectionSpec.schemas)
from parrot.knowledge.wiki.store import WikiPageRecord             # test_graph_store.py:16, test_graph_migration.py:16
from parrot.knowledge.wiki.schema.graph_migration import migrate_schema_graph, _mapping_digest  # graph_migration.py:31, :157
```

### Existing Signatures to Use
```python
# graph_models.py
class ConnectionSpec(BaseModel):  # :37 — ..., billing_project: str | None = None, location: str | None = None (:49, only occurrence)

# store.py
class SchemaStore:
    async def publish_graph(self, snapshot: GraphSnapshot, *, expected_revision: int) -> RefreshReport:  # :193, docstring :194
        # :207-211 SELECT revision, legacy_origin FROM graph_connections WHERE connection_id = ?  → current
        # :225-233 first-publish guard on f"schema:{snapshot.connection_id}" → GraphError("migration_required", ...)
        # :234 old_legacy_origin = current["legacy_origin"] if current is not None else snapshot.connection_id
    # graph_connections.legacy_origin TEXT NOT NULL UNIQUE  (:41)

# graph_service.py
class DatabaseGraphService:
    async def annotate_table(...)   # holds `connection = self._connection(connection_id)` (:133); publishes at :208
    async def _refresh(self, ..., connection: ConnectionSpec, ...)  # parameter (:227); publishes at :258

# graph_migration.py
def _validate_mapping(mapping: dict[str, ConnectionSpec]) -> None  # :142; loop ends with `connection_ids.add(spec.connection_id)` (:154)
def _mapping_digest(mapping: dict[str, ConnectionSpec]) -> str     # :157; payload line :159
# the digest is stored as graph_connections.enrichment_digest = f"migration:{digest}" (:105) and compared on rerun

# test_graph_store.py
def _snapshot(revision: int, *, table: str = "orders", ...) -> GraphSnapshot  # :30 — connection "warehouse"
@pytest.fixture def store(tmp_path) -> SchemaStore                             # :87
async def test_first_publication_never_replaces_unmigrated_legacy_metadata(store)  # :303-313 (end of file)

# test_graph_migration.py (220 lines; FEAT-976 does not touch it)
def _connection() -> ConnectionSpec          # :19 — connection_id "navigator"
async def _seed_table(store, body, *, table_id=...) -> None   # :45 — source_id "schema:legacy"
def _table_body(...) -> str                  # :31

# test_graph_runtime.py
def _connection() -> ConnectionSpec   # :63 — "warehouse"
def _table(name, columns, *, structural_hash=None) -> TableNode  # :75
def _scan(...)                        # :140
def _sample_policy(*columns, enabled=False) -> SamplePolicy  # :217
class _Enricher                       # :222
class _BuildAdapter                   # :243 — _BuildAdapter([_scan((table,))])
def store(tmp_path) -> SchemaStore    # :308 (fixture)
async def test_sampling_is_refused_before_any_io(store)  # :349 — insert the new test above it
```

### Does NOT Exist
- ~~`ConnectionSpec.legacy_origin`~~ and ~~`publish_graph(..., legacy_origin=...)`~~ — new in this task.
- ~~`WikiPageRecord` import in `test_graph_runtime.py`~~ — add it (`from parrot.knowledge.wiki.store import WikiPageRecord`).
- ~~A `test_graph_service.py`~~ — graph service tests live in `test_graph_runtime.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#ConnectionSpec",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.publish_graph",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py#_validate_mapping",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py#_mapping_digest"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Digest compatibility is mandatory**: completed migrations store `migration:<digest>`; an undeclared spec must hash
  exactly as before (`billing_project`/`location` stay in the dump; only `legacy_origin` is dropped when `None`).
  `test_restart_provenance_and_rebuild` and `test_postgres_demo_migration_runs_twice` must stay green.
- All checks raise before any write in `publish_graph` (they run inside the same transaction, before the insert).
- `legacy_origin=None` on a later publication keeps the recorded origin (connections migrated under another name).
- graph_service.py is also edited by FEAT-976 (unmerged), in `annotate_table`'s validation and `_refresh`'s currency
  check — keep this change to the two `publish_graph(...)` lines.
- Do NOT append to the end of `test_graph_runtime.py` (FEAT-976 appends there).

---

## Implementation Blueprint

### `graph_models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    location: str | None = None' graph_models.py → :49)
# AFTER — insert below that line (inside ConnectionSpec):
    # Legacy schema origin (`schema:<origin>` pages) this connection replaces; None means connection_id.
    legacy_origin: str | None = Field(default=None, min_length=1)
```

### `store.py` (MODIFY)
```python
# occurrences: 1 (verified: :193)
# REPLACE the signature line with:
    async def publish_graph(
        self, snapshot: GraphSnapshot, *, expected_revision: int, legacy_origin: str | None = None
    ) -> RefreshReport:
```
Docstring (:194) becomes a multi-line Google docstring: summary unchanged; `Args:` snapshot, expected_revision,
legacy_origin ("Legacy origin the connection replaces. On the first publication it defaults to the connection id,
is checked for unmigrated legacy pages and recorded; afterwards it must match the recorded origin, and None keeps
it."); `Raises:` GraphError with `revision_conflict`, `graph_not_built`, `migration_required`, `invalid_config`.
```python
# REPLACE the guard and origin lines :225-234 with:
            if current is None:
                origin = legacy_origin or snapshot.connection_id
                # Ownership first: an owned origin also has graph projection pages under schema:<origin>.
                cursor = await conn.execute(
                    "SELECT 1 FROM graph_connections WHERE legacy_origin = ? LIMIT 1", (origin,)
                )
                if await cursor.fetchone() is not None:
                    raise GraphError("invalid_config", "Another graph connection already owns this legacy origin.")
                cursor = await conn.execute("SELECT 1 FROM pages WHERE source_id = ? LIMIT 1", (f"schema:{origin}",))
                if await cursor.fetchone() is not None:
                    raise GraphError(
                        "migration_required",
                        "Legacy schema metadata exists for this origin; run migrate_schema_graph first.",
                    )
            elif legacy_origin is not None and legacy_origin != current["legacy_origin"]:
                raise GraphError("invalid_config", "The legacy origin of a published connection cannot change.")
            old_legacy_origin = current["legacy_origin"] if current is not None else origin
```
**Why**: R-L2. The `current is None` branch already ran both checks; `origin` is bound there. The ownership check
runs first because a published connection projects its tables as pages under `schema:<origin>`, so the pages
check alone would report `migration_required` for an origin another connection already owns.

### `graph_service.py` (MODIFY)
```python
# occurrences: 1 (verified: :208)
        return await self.store.publish_graph(
            snapshot, expected_revision=previous.revision, legacy_origin=connection.legacy_origin
        )
# occurrences: 1 (verified: :258)
        return await self.store.publish_graph(
            enriched, expected_revision=old_revision, legacy_origin=connection.legacy_origin
        )
```

### `graph_migration.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '        connection_ids.add(spec.connection_id)' → :154)
# BEFORE — insert above that line (inside the loop of _validate_mapping):
        if spec.legacy_origin is not None and spec.legacy_origin != origin:
            raise GraphError("migration_mapping_required", "A declared legacy origin must match its mapping origin.")
```
```python
# occurrences: 1 (verified: :159)
# REPLACE:
    payload = {origin: spec.model_dump(mode="json") for origin, spec in sorted(mapping.items())}
# WITH:
    # An undeclared legacy_origin is omitted so mappings recorded before the field existed keep their digest.
    payload = {
        origin: spec.model_dump(mode="json", exclude={"legacy_origin"} if spec.legacy_origin is None else None)
        for origin, spec in sorted(mapping.items())
    }
```

### `test_graph_store.py` (MODIFY — append at end of file, after :313)
```python
async def test_declared_legacy_origin_guards_first_publication(store: SchemaStore) -> None:
    """A declared origin is checked on first publication; without a declaration the connection id is used."""
    await store.initialize_graph()
    alias = WikiPageRecord(concept_id="table:legacy_alias/public.orders", category="table", source_id="schema:legacy_alias")
    await store.upsert_pages([alias])

    with pytest.raises(GraphError) as caught:
        await store.publish_graph(_snapshot(1), expected_revision=0, legacy_origin="legacy_alias")
    assert caught.value.code == "migration_required"

    # FILL IN: publish _snapshot(1) with expected_revision=0 and no declaration → succeeds;
    #          the alias page is untouched (store.get_page(...) is not None) — bounded by AC5


async def test_legacy_origin_cannot_change_or_be_shared(store: SchemaStore) -> None:
    """A published origin is fixed, a None declaration keeps it, and two connections cannot share one."""
    await store.initialize_graph()
    await store.publish_graph(_snapshot(1), expected_revision=0, legacy_origin="shared")
    # FILL IN:
    #  - publish_graph(_snapshot(2), expected_revision=1, legacy_origin="other") → GraphError code "invalid_config",
    #    and store.read_graph("warehouse").revision is still 1
    #  - publish_graph(_snapshot(2), expected_revision=1) (no declaration) → succeeds (revision 2)
    #  - an empty snapshot of connection "other" (GraphSnapshot.model_validate(_snapshot(1).model_dump(mode="python")
    #    | {"connection_id": "other", "tables": (), "relations": (), "categories": (), "communities": ()}))
    #    published with legacy_origin="shared" → GraphError code "invalid_config" — bounded by AC6
```
(Wrap long lines to 120 columns.)

### `test_graph_migration.py` (MODIFY — append at end of file)
```python
async def test_mapping_rejects_a_mismatched_declared_origin(tmp_path: Path) -> None:
    """A spec that declares another legacy origin cannot be mapped to this one."""
    store = SchemaStore(tmp_path / "schema.db")
    await _seed_table(store, _table_body())
    spec = _connection().model_copy(update={"legacy_origin": "other"})

    with pytest.raises(GraphError) as caught:
        await migrate_schema_graph(store, {"legacy": spec}, backup_path=tmp_path / "backup.sqlite")

    assert caught.value.code == "migration_mapping_required"
    assert not (tmp_path / "backup.sqlite").exists()


def test_mapping_digest_is_unchanged_without_a_declared_origin() -> None:
    """Mappings recorded before legacy_origin existed keep their digest."""
    spec = _connection()
    legacy_payload = {"legacy": {key: value for key, value in spec.model_dump(mode="json").items() if key != "legacy_origin"}}
    # FILL IN: expected = hashlib.sha256(json.dumps(legacy_payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    #          assert _mapping_digest({"legacy": spec}) == expected
    #          and a spec with legacy_origin="legacy" hashes differently — bounded by AC7
```
(Add `import hashlib` and `_mapping_digest` to the imports.)

### `test_graph_runtime.py` (MODIFY)
```python
# Import: add `from parrot.knowledge.wiki.store import WikiPageRecord` after
# `from parrot.knowledge.wiki.schema.store import SchemaStore` (:40, occurrences: 1).
```
```python
# occurrences: 1 (verified: grep -cF 'async def test_sampling_is_refused_before_any_io(store: SchemaStore) -> None:' → :349)
# BEFORE — insert above that line:
async def test_service_passes_the_declared_legacy_origin(store: SchemaStore) -> None:
    """A connection's declared legacy origin reaches the first publication guard."""
    table = _table("orders", ("id",))
    await store.initialize_graph()
    await store.upsert_pages(
        [WikiPageRecord(concept_id="table:legacy_alias/public.orders", category="table", source_id="schema:legacy_alias")]
    )
    connection = _connection().model_copy(update={"legacy_origin": "legacy_alias"})
    service = DatabaseGraphService(store, (connection,), _limits(), _Enricher())  # type: ignore[arg-type]
    service._adapters["warehouse"] = _BuildAdapter([_scan((table,))])  # type: ignore[assignment]

    # FILL IN: build("warehouse", sample_policy=_sample_policy(), access=_access((table,))) raises GraphError
    #          with code "migration_required" — bounded by AC5
```

### FILL IN checklist
- [ ] `test_declared_legacy_origin_guards_first_publication` tail — AC5.
- [ ] `test_legacy_origin_cannot_change_or_be_shared` body — AC6.
- [ ] `test_mapping_digest_is_unchanged_without_a_declared_origin` body — AC7.
- [ ] `test_service_passes_the_declared_legacy_origin` assertion — AC5.

---

## Acceptance Criteria

- [ ] With `legacy_origin` declared, the first publication raises `migration_required` when legacy pages exist under it, and records it otherwise; undeclared connections behave as today (spec AC5).
- [ ] A different declaration on a published connection, or a second connection declaring an owned origin, raises `invalid_config` and writes nothing (AC6).
- [ ] A mismatched mapping declaration is rejected; undeclared digests are unchanged; existing migration tests pass (AC7).
- [ ] `ruff check` clean on the seven files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py -q`
  (the two `annotate_table` tests fail with `NameError` until FEAT-976 merges; nothing else may fail)

---

## Test Specification

```python
# test_graph_store.py: test_declared_legacy_origin_guards_first_publication, test_legacy_origin_cannot_change_or_be_shared
# test_graph_migration.py: test_mapping_rejects_a_mismatched_declared_origin, test_mapping_digest_is_unchanged_without_a_declared_origin
# test_graph_runtime.py: test_service_passes_the_declared_legacy_origin
# existing, must stay green: test_first_publication_never_replaces_unmigrated_legacy_metadata,
#   test_restart_provenance_and_rebuild, test_exact_unowned_origins_and_incremental_migration,
#   test_postgres_demo_migration_runs_twice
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
9. **Close the task** with `parrot sdd task close TASK-6155 schema-graph-runtime-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6155
- Feature: schema-graph-runtime-fixes
- Implementation SHA: 32fe00fda3081de77c196a8a53959e75a70c9a14
- Closed at (UTC): 2026-12-05T21:50:39+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| integration_note | Added the pre-existing missing import encode_column_id in graph_service.py (commit 32fe00fda3). |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 325.9s · Tokens: n/a |
