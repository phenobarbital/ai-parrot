"""Confine model-written requests to what one catalog entry grants."""

from __future__ import annotations

import copy
import importlib
import re
from collections.abc import Collection, Iterable, Mapping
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
# Parquet column names may hold spaces, dots and hyphens, but no quotes, commas or brackets.
_FILE_COLUMN_RE = re.compile(r"^\w[\w .\-]*$")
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


# Providers whose QuerySource SQL can be rendered and checked: parser module, class, sqlglot dialect.
_PARSERS = {
    "bigquery": ("querysource.parsers.bigquery", "BigQueryParser", "bigquery"),
    "db": ("querysource.parsers.pgsql", "pgSQLParser", "postgres"),
    "pg": ("querysource.parsers.pgsql", "pgSQLParser", "postgres"),
    "postgres": ("querysource.parsers.pgsql", "pgSQLParser", "postgres"),
    "sql": ("querysource.parsers.sql", "SQLParser", "postgres"),
}
# Parser options that shape the result but are not row predicates.
_OPTION_KEYS = ("fields", "grouping", "group_by", "ordering", "order_by", "querylimit", "limit", "offset")
_NON_PREDICATE_KEYS = frozenset({*_OPTION_KEYS, "refresh", "paged", "page"})


def applies_filters(definition: Any) -> bool:
    """Return True when this slug definition is of a kind whose forced filters can be checked.

    Raw definitions skip the parser, and other providers may ignore a condition silently. Passing
    this does not prove the filter applies: use :func:`assert_filters_applied` before running.
    """
    provider = str(getattr(definition, "provider", None) or "db").lower()
    return not getattr(definition, "is_raw", False) and provider in _PARSERS


def _is_value(node: exp.Expression, value: Any) -> bool:
    """True when ``node`` is the literal form of ``value``."""
    if isinstance(value, bool):
        return isinstance(node, exp.Boolean) and node.this is value
    return isinstance(node, exp.Literal) and str(node.this) == str(value)


def _constrains(node: exp.Expression, column: str, value: Any) -> bool:
    """True when ``node`` restricts ``column`` to the forced value (or one of the forced values)."""
    allowed = list(value) if isinstance(value, (list, tuple, set)) else [value]
    target = node.this
    if not isinstance(target, exp.Column) or target.name.lower() != column.lower():
        return False
    if isinstance(node, exp.EQ):
        return len(allowed) == 1 and _is_value(node.expression, allowed[0])
    if isinstance(node, exp.In) and node.expressions and not node.args.get("query"):
        return all(any(_is_value(item, entry) for entry in allowed) for item in node.expressions)
    return False


def _required_predicates(source: Any, forced: Mapping[str, Any], tenant_keys: Collection[str] | None) -> dict:
    """Return the forced entries that must appear as predicates in the rendered statement.

    Tenant columns always must. Other entries are exempt when they are parser options or fill a
    ``{placeholder}`` of the stored SQL. ``tenant_keys=None`` means the tenant columns are unknown,
    so only parser options are exempt.
    """
    template = str(getattr(source, "query_raw", None) or "")
    required: dict = {}
    for key, value in forced.items():
        if tenant_keys is None or key not in tenant_keys:
            if key.lower() in _NON_PREDICATE_KEYS:
                continue
            if tenant_keys is not None and f"{{{key}}}" in template:
                continue
            if key in ("filter", "where_cond") and isinstance(value, Mapping):
                required.update(value)
                continue
        required[key] = value
    return required


async def assert_filters_applied(
    definition: Any,
    conditions: Mapping[str, Any],
    forced: Mapping[str, Any],
    *,
    tenant_keys: Collection[str] | None = None,
) -> None:
    """Render the statement QuerySource would run and require every forced filter on all of its rows.

    Args:
        definition: The stored slug definition (or a record exposing it as ``definition``).
        conditions: The conditions that will be sent to QuerySource.
        forced: Column to value filters that must restrict the result.
        tenant_keys: The tenant columns within ``forced``, when known.

    Raises:
        CatalogAccessDenied: The statement cannot be rendered and checked, or any forced filter is
            missing, sits under ``OR``, covers only part of a set operation or was swallowed.
    """
    source = getattr(definition, "definition", None) or definition
    predicates = _required_predicates(source, forced, tenant_keys)
    if not predicates:
        return
    denied = CatalogAccessDenied("Query slug denied by data catalog: the forced filter would not apply")
    if not applies_filters(source):
        raise denied
    module, name, dialect = _PARSERS[str(getattr(source, "provider", None) or "db").lower()]
    try:
        parser = getattr(importlib.import_module(module), name)(
            query=source.query_raw,
            definition=copy.deepcopy(source),
            # QuerySource runs the stored conditions underneath the request's.
            conditions=copy.deepcopy({**(getattr(source, "conditions", None) or {}), **conditions}),
        )
        await parser.set_options()
        statements = sqlglot.parse(await parser.build_query(), dialect=dialect)
    except Exception:  # noqa: BLE001 - what cannot be rendered cannot be shown to filter
        raise denied from None
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise denied
    where = statements[0].args.get("where")
    if where is None:
        raise denied
    clause = where.this.unnest()
    conjuncts = list(clause.flatten()) if isinstance(clause, exp.And) else [clause]
    for column, value in predicates.items():
        if not any(_constrains(node, column, value) for node in conjuncts):
            raise denied


def check_file_source_params(params: Mapping[str, Any]) -> None:
    """Refuse model-written expressions against a catalog Delta or Iceberg dataset.

    Raises:
        CatalogAccessDenied: ``sql`` or ``filter`` was given, or ``columns`` holds more than names.
    """
    columns = params.get("columns") or []
    if (
        params.get("sql")
        or params.get("filter")
        or not all(isinstance(column, str) and _FILE_COLUMN_RE.match(column) for column in columns)
    ):
        raise CatalogAccessDenied("Request denied by data catalog: only column selection is allowed here")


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
    # ``FROM t AS a(x, y)`` renames columns, so the filter would restrict a different physical column.
    if any(alias.columns for alias in tree.find_all(exp.TableAlias)):
        raise CatalogAccessDenied("SQL denied by data catalog: a table alias cannot rename columns")
    # PIVOT / UNPIVOT and LATERAL build new columns, which could take a filtered column's name.
    if next(tree.find_all(exp.Pivot, exp.Lateral), None) is not None:
        raise CatalogAccessDenied("SQL denied by data catalog: tenant isolation is unsafe for this query shape")
    for column, value in filters.items():
        if isinstance(value, (list, tuple)):
            condition: exp.Expression = exp.column(column).isin(*[exp.convert(item) for item in value])
        else:
            condition = exp.EQ(this=exp.column(column), expression=exp.convert(value))
        tree = tree.where(condition, dialect=dialect)
    return tree.sql(dialect=dialect)
