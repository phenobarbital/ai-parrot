---
id: F004
query_id: Q016
type: read
intent: "sqlite_validation.py: how much of the sqlglot validator is dialect-specific vs generic."
executed_at: 2026-12-11T21:28:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-005]
---

# F004 — The SQLite ontology validator is ~95% dialect-neutral, and it rejects recursive CTEs outright

## Summary

`sqlite_validation.py` (273 lines) is an allowlist AST walker over sqlglot. The only dialect-bound pieces are
the literal `read="sqlite"` in `validate_sqlite_query` (L267), the word "SQLite" in error messages, and the
contents of two frozensets (`_ALLOWED_RELATIONS`, `_ALLOWED_FUNCTIONS`). Table checks already reject any
qualified reference (`table.db or table.catalog`), which is the "no cross-dataset / cross-project escape" rule
the brainstorm wants for `bqsql`. Two facts contradict the brainstorm: (1) the validator is NOT depth-bounded —
`max_depth` is deleted and "recursive CTEs are always rejected" (`_validate_with` is documented as
"non-recursive WITH"; `_validate_cte_cycles` rejects recursion among aliases); (2) a second, unrelated sqlglot
validator already exists with a `dialect` parameter: `parrot.security.query_validator.QueryValidator.validate_sql_ast`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py`
  lines: 11-27
  symbol: `_ALLOWED_FUNCTIONS`
  excerpt: |
    _ALLOWED_RELATIONS: frozenset[str] = frozenset({"documents", "edges"})
    _ALLOWED_FUNCTIONS: frozenset[str] = frozenset({"avg", "cast", "coalesce", "count", "json_extract",
        "json_extract_scalar", "length", "lower", "max", "min", "sum", "upper"})

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py`
  lines: 103-117
  symbol: `_validate_table`
  excerpt: |
    if table.db or table.catalog or not isinstance(table.this, exp.Identifier):
        raise QueryValidationError("SQLite query contains a qualified or computed table reference")
    name = _normalized_identifier(table.name)
    if name not in _ALLOWED_RELATIONS and name not in visible_ctes:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py`
  lines: 120-145
  symbol: `_validate_cte_cycles`
  excerpt: |
    """Reject direct or indirect recursion among CTE aliases."""

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py`
  lines: 180-220
  symbol: `_validate_with`
  excerpt: |
    """Validate a non-recursive WITH clause and return its visible aliases."""

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py`
  lines: 252-273
  symbol: `validate_sqlite_query`
  excerpt: |
    max_depth: Ignored for user SQL; recursive CTEs are always rejected.
    ...
    del max_depth
    statements = sqlglot.parse(text, read="sqlite")
    if len(statements) != 1 or statements[0] is None:
        raise QueryValidationError("Exactly one SQLite query is required")

- path: `packages/ai-parrot/src/parrot/security/query_validator.py`
  lines: 165-235
  symbol: `QueryValidator.validate_sql_ast`
  excerpt: |
    dialect: Optional sqlglot dialect name (e.g. ``"postgres"``, ``"bigquery"``, ``"mysql"``).
    read_only: Whether to reject any write operation.
    ...
    statements = [s for s in sqlglot.parse(query, dialect=dialect) if s is not None]

- path: `packages/ai-parrot/src/parrot/knowledge/common/sql_dialects.py`
  lines: 1-24
  symbol: `SQLGLOT_DIALECT_MAP`
  excerpt: |
    """SQL dialect alias map shared by wiki schema and tools (FEAT-540 M4)."""
    SQLGLOT_DIALECT_MAP = {"postgresql": "postgres", ..., "bigquery": "bigquery", ..., "duckdb": "duckdb", ...}

## Notes

- Refactor seam: turn the module into `sql_validation.py` with
  `make_sql_validator(*, read: str, label: str, relations: frozenset[str], functions: frozenset[str])`
  returning the `async (text, max_depth) -> str` validator; `sqlite_validation.py` keeps
  `validate_sqlite_query = make_sql_validator(read="sqlite", ...)`. `bqsql` then costs one call plus its
  function allowlist (`json_value`, `json_extract_scalar`, …), not a second 270-line walker.
- If `bqsql` must allow depth-bounded `WITH RECURSIVE`, that is NEW validation logic with no SQLite precedent
  (the brainstorm says "mirroring `sqlite_validation.py`" — it does not mirror this part). Multi-hop
  reachability in SQLite is served by the fixed-API `is_reachable` (sqlite_store.py L1077-1158), not by user SQL.
- `QueryValidator.validate_sql_ast` is a deny-list/read-only checker returning `{is_safe, message}` — weaker
  than the ontology allowlist; it is a reuse candidate for `BigQueryStore` filter SQL, not for `bqsql`.
- `_ALLOWED_EXPRESSION_TYPES` (L28-69) has no `exp.Window`/`exp.Qualify`/`exp.Unnest`/`exp.Array`: BigQuery
  idioms such as `QUALIFY ROW_NUMBER()` or `UNNEST` would be rejected unless the allowlist becomes a parameter too.
