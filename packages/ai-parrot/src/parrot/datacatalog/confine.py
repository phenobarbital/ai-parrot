"""Confine model-written requests to what one catalog entry grants."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

import sqlglot
from sqlglot import exp

from .catalog import _referenced_tables
from .models import CatalogAccessDenied

# Parser options that rewrite the WHERE clause or the statement itself.
_RAW_OPTION_KEYS = frozenset({"where_cond", "filter_options", "qry_options"})
# Parser options copied into the statement text; under a catalog they may only name columns.
_PROJECTION_KEYS = frozenset({"fields", "grouping", "group_by", "ordering", "order_by"})
_COLUMN_RE = re.compile(r"^[A-Za-z_]\w*(\.[A-Za-z_]\w*)?( +(asc|desc))?$", re.IGNORECASE)
_DIALECTS = {
    "pg": "postgres",
    "postgresql": "postgres",
    "postgres": "postgres",
    "bq": "bigquery",
    "mariadb": "mysql",
    "mssql": "tsql",
    "sqlserver": "tsql",
}


def _bare_column(key: str) -> str:
    """Reduce a filter key to the column it constrains (operator suffixes and qualifiers removed)."""
    return re.sub(r"[^a-z0-9_]", "", key.lower().rsplit(".", 1)[-1])


def _check(value: Any, columns: frozenset[str], *, top: bool) -> None:
    """Walk one level of a model request; see :func:`check_model_conditions`."""
    if isinstance(value, Mapping):
        for key, nested in value.items():
            name = str(key)
            if name in _RAW_OPTION_KEYS and nested:
                raise CatalogAccessDenied(f"Request denied by data catalog: '{name}' is not allowed")
            if name in _PROJECTION_KEYS and nested:
                items = nested.split(",") if isinstance(nested, str) else nested
                if not isinstance(items, (list, tuple)) or not all(
                    isinstance(item, str) and _COLUMN_RE.match(item.strip()) for item in items
                ):
                    raise CatalogAccessDenied(f"Request denied by data catalog: '{name}' accepts only column names")
                continue
            if _bare_column(name) in columns and not (top and name in columns):
                raise CatalogAccessDenied("Request denied by data catalog: the tenant filter cannot be overridden")
            _check(nested, columns, top=False)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            _check(nested, columns, top=False)


def check_model_conditions(request: Mapping[str, Any], forced: Iterable[str]) -> None:
    """Refuse model input that could replace a tenant filter or put SQL into the statement.

    At the top level an exact tenant column is tolerated, because the forced value overwrites it.

    Raises:
        CatalogAccessDenied: The request uses a raw parser option, a non-column projection or
            names a forced column anywhere the forced value would not overwrite it.
    """
    _check(request, frozenset(column.lower() for column in forced), top=True)


# Providers whose QuerySource parser turns conditions into WHERE clauses.
_FILTERING_PROVIDERS = frozenset({"bigquery", "db", "pg", "postgres", "scylladb", "sql"})


def applies_filters(definition: Any) -> bool:
    """Return True when QuerySource applies forced conditions to this slug definition.

    Raw definitions skip the parser, and non-SQL providers may ignore a condition silently.
    """
    provider = str(getattr(definition, "provider", None) or "db").lower()
    return not getattr(definition, "is_raw", False) and provider in _FILTERING_PROVIDERS


def confine_table_sql(sql: str, *, table: str, driver: str, filters: Mapping[str, Any] | None) -> str:
    """Return ``sql`` only if it reads ``table`` and nothing else, with ``filters`` enforced.

    Raises:
        CatalogAccessDenied: The statement reaches another relation, or a filtered table is read
            through a shape where a WHERE clause would not cover every row (joins, subqueries,
            CTEs, set operations).
    """
    dialect = _DIALECTS.get(driver.lower(), driver.lower())
    if _referenced_tables(sql, dialect) != {table.lower()}:
        raise CatalogAccessDenied("SQL denied by data catalog: only the registered table may be read")
    if not filters:
        return sql
    tree = sqlglot.parse_one(sql, dialect=dialect)
    if (
        not isinstance(tree, exp.Select)
        or len(list(tree.find_all(exp.Select))) != 1
        or tree.args.get("joins")
        or next(tree.find_all(exp.With), None) is not None
        or len(list(tree.find_all(exp.Table))) != 1
    ):
        raise CatalogAccessDenied("SQL denied by data catalog: tenant isolation is unsafe for this query shape")
    for column, value in filters.items():
        if isinstance(value, (list, tuple)):
            condition: exp.Expression = exp.column(column).isin(*[exp.convert(item) for item in value])
        else:
            condition = exp.EQ(this=exp.column(column), expression=exp.convert(value))
        tree = tree.where(condition, dialect=dialect)
    return tree.sql(dialect=dialect)
