# TASK-6438: Exhaustive entity crossing on Postgres

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6437
**Assigned-to**: unassigned

---

## Context

"All the emails where Steven talked about Pokemon" needs every match and the exact total. The hybrid query ranks and cuts at
20. This task adds the query that intersects relations, attributes, text and dates. Implements spec §3 Module 6 (G5).

---

## Scope

**Ladder**: R7 · reuses the placeholder style of `hybrid_retrieve` (`knowledge/graphindex/persist_postgres.py:1564`) and `_row_to_node` (`:456`); no crossing operation exists · est. 80 LOC

- `find_by_entities` after `hybrid_retrieve`, and its private `_text_condition`.
- Connect `CROSSING_CASES`.
- Extend `test_two_tenants_one_pool` with text, vector and crossing.

**NOT in scope**: ranking, fuzzy matching, any option that the models of TASK-6430 do not have.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | MODIFY | `find_by_entities` and `_text_condition` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py` | MODIFY | add `CROSSING_CASES` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_tenant_isolation.py` | MODIFY | text, vector and crossing in the two-tenant test |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
from collections.abc import Callable                                       # add to the existing import
from parrot.knowledge.graphindex.crossing import (
    EntityHit, EntityPage, EntityQuery, decode_cursor, encode_cursor,      # from TASK-6430; fts_document is already there
)
from parrot.knowledge.graphindex.pg_schema import GRAPHINDEX_FTS_REGCONFIG # add to the existing import of pg_schema
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py
GRAPHINDEX_FTS_REGCONFIG: dict[str, str]    # namespace -> text search configuration; nodes.lang holds the one used
# packages/ai-parrot/src/parrot/knowledge/graphindex/crossing.py (from TASK-6430)
def decode_cursor(cursor: str) -> tuple[datetime, str]: ...    # ValueError on anything else
def encode_cursor(date: datetime, node_id: str) -> str: ...
# packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py
def _row_to_node(row) -> Optional[UniversalNode]: ...          # None when the category is unknown
```

### Does NOT Exist
- ~~`nv.lang`~~ — the language is a column of `nodes`.
- ~~`jsonb_path_query` or `->>` filters~~ — they do not use the GIN index; use `@>`.
- ~~`OFFSET`~~ — pages use the cursor, so an insert between two pages does not repeat or lose a row.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_tenant_isolation.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.hybrid_retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py#GRAPHINDEX_FTS_REGCONFIG"
  ]
}
```

---

## Implementation Notes

- Two containment tests for each attribute: `{"to": "x"}` finds a scalar, `{"to": ["x"]}` finds a list that contains it.
- The index of a node was built with the configuration in `nodes.lang`, so the query uses the same one for each node.
- `plainto_tsquery` joins the words with AND and has no operators, so text of the agent cannot break the query.
- Count and page run in one `REPEATABLE READ` transaction, so they agree.
- `::text` and `::timestamptz` in the placeholders are needed: asyncpg cannot infer the type in those places.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Add the method — *why*: the conformance cases describe it completely.
2. Connect the cases and extend the tenant test.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY)
```python
# AFTER the end of `hybrid_retrieve`, the last method of the class, insert:
    async def find_by_entities(self, ctx: TenantContext, query: EntityQuery) -> EntityPage:
        """Return the current nodes that satisfy every part of ``query``, newest first, with the exact total.

        Args:
            ctx: Tenant context.
            query: The validated request. Every value travels as a parameter.

        Raises:
            ValueError: When ``query.cursor`` is not valid.
        """
        after = decode_cursor(query.cursor) if query.cursor else None
        params: list[Any] = []

        def ph(value: Any) -> str:
            params.append(value)
            return f"${len(params)}"

        def has(column: str, attributes: Mapping[str, Any]) -> list[str]:
            """A scalar equal to the value, or a list that contains it. Both forms use the GIN index."""
            return [
                f"({column} @> {ph(orjson.dumps({name: value}).decode())}::jsonb"
                f" OR {column} @> {ph(orjson.dumps({name: [value]}).decode())}::jsonb)"
                for name, value in attributes.items()
            ]

        where = ["upper_inf(nv.validity)"]
        for condition in query.entities:
            ids = ph(condition.any_of)
            tail = [f"e.rel = {ph(condition.relation.value)}"] if condition.relation else []
            extra = "".join(f" AND {part}" for part in tail + has("e.domain_tags", condition.attributes))
            where.append(f"""nv.concept_id IN (
                    SELECT e.src FROM {self._schema}.edges e
                    WHERE e.dst = ANY({ids}::text[]) AND upper_inf(e.validity){extra}
                    UNION
                    SELECT e.dst FROM {self._schema}.edges e
                    WHERE e.src = ANY({ids}::text[]) AND upper_inf(e.validity){extra})""")
        where += has("nv.domain_tags", query.attributes)
        if query.text:
            where.append(self._text_condition(query.text, ph))
        if query.since:
            where.append(f"lower(nv.validity) >= {ph(query.since)}")
        if query.until:
            where.append(f"lower(nv.validity) < {ph(query.until)}")
        matches = f"""
            FROM {self._schema}.node_versions nv JOIN {self._schema}.nodes n USING (concept_id)
            WHERE {" AND ".join(where)}"""
        count_params = list(params)
        page = (
            f" AND (lower(nv.validity), nv.concept_id) < ({ph(after[0])}::timestamptz, {ph(after[1])}::text)"
            if after
            else ""
        )
        limit = ph(query.limit + 1)

        pool = await self._ensure_pool(ctx)
        async with pool.acquire() as conn, conn.transaction(isolation="repeatable_read", readonly=True):
            total = await conn.fetchval(f"SELECT count(*) {matches}", *count_params)
            rows = await conn.fetch(
                f"""
                SELECT nv.concept_id, n.category, nv.title, nv.summary, nv.body, nv.body_ref, nv.source_id,
                       nv.provenance, nv.assertion, nv.domain_tags, lower(nv.validity) AS date
                {matches}{page}
                ORDER BY lower(nv.validity) DESC, nv.concept_id DESC LIMIT {limit}::int
                """,
                *params,
            )
        more, rows = len(rows) > query.limit, rows[: query.limit]
        hits = [EntityHit(node=node, date=row["date"]) for row in rows if (node := self._row_to_node(row)) is not None]
        cursor = encode_cursor(rows[-1]["date"], rows[-1]["concept_id"]) if more else None
        return EntityPage(total=total, hits=hits, next_cursor=cursor)

    @staticmethod
    def _text_condition(text: str, ph: Callable[[Any], str]) -> str:
        """Every word of ``text``, as written or without accents, in the language each node was indexed with."""
        from parrot.knowledge.retrieval.lexicon import normalize_text  # its package loads about 200 modules

        raw, folded = ph(text), ph(normalize_text(text))
        legs = []
        for language in sorted({"simple", *GRAPHINDEX_FTS_REGCONFIG.values()}):
            name = f"{ph(language)}::text"
            legs.append(
                f"(n.lang = {name} AND nv.fts @@ (plainto_tsquery(({name})::regconfig, {raw}::text)"
                f" || plainto_tsquery(({name})::regconfig, {folded}::text)))"
            )
        return f"({' OR '.join(legs)})"
```
**Why**: `count_params` is copied before the cursor and the limit are added, because the total ignores the page. Two
subqueries with `UNION` use one index each; `src = ANY(..) OR dst = ANY(..)` reads the whole table.

### `packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py` (MODIFY)
```python
CASES = [*ALL_CASES, *DATED_CASES, *CROSSING_CASES, *EMBEDDING_CASES]
```
**Why**: the last list that was missing.

### FILL IN checklist
- [ ] `test_two_tenants_one_pool`: `hybrid_retrieve` by text and by vector, and `find_by_entities`, in both tenants

---

## Acceptance Criteria

- [ ] `CROSSING_CASES` pass on Postgres
- [ ] The total does not depend on the page, and the pages add up to it without repetitions
- [ ] No value of the request is part of the SQL text
- [ ] `isinstance(persistence, EntityCrossingPersistence)` is true
- [ ] A tenant never sees text, vectors or relations of another one
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_tenant_isolation.py -q`

---

## Test Specification

The cases of TASK-6431 are the specification. In `test_tenant_isolation.py` load "Pokemon" in one tenant and "Pikachu" in the
other with the same node ids; each search must return only its own titles.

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
9. **Close the task** with `parrot sdd task close TASK-6438 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6438
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: 8b121e17a1f88577b26de292585074449446fbcc
- Closed at (UTC): 2026-12-14T22:47:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 412.69s · Tokens: n/a |
