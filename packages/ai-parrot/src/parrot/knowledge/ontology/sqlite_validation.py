"""Read-only SQLite AST validation for ontology instance queries."""

from __future__ import annotations

import sqlglot
from sqlglot import exp

from parrot.knowledge.ontology.exceptions import QueryValidationError
from parrot.knowledge.ontology.validators import register_query_validator

_ALLOWED_RELATIONS: frozenset[str] = frozenset({"documents", "edges"})
_ALLOWED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "avg",
        "cast",
        "coalesce",
        "count",
        "json_extract",
        "json_extract_scalar",
        "length",
        "lower",
        "max",
        "min",
        "sum",
        "upper",
    }
)
_ALLOWED_EXPRESSION_TYPES: tuple[type[exp.Expression], ...] = (
    exp.Alias,
    exp.Between,
    exp.Boolean,
    exp.Column,
    exp.CTE,
    exp.DataType,
    exp.DataTypeParam,
    exp.Distinct,
    exp.EQ,
    exp.Exists,
    exp.From,
    exp.Group,
    exp.GT,
    exp.GTE,
    exp.Having,
    exp.Identifier,
    exp.In,
    exp.Is,
    exp.JSONPath,
    exp.Join,
    exp.Like,
    exp.Limit,
    exp.Literal,
    exp.LT,
    exp.LTE,
    exp.NEQ,
    exp.Not,
    exp.Null,
    exp.Offset,
    exp.Order,
    exp.Ordered,
    exp.Parameter,
    exp.Paren,
    exp.Placeholder,
    exp.Star,
    exp.Table,
    exp.TableAlias,
    exp.Tuple,
    exp.Var,
    exp.Where,
)


def _normalized_identifier(value: str) -> str:
    """Normalize a SQLite identifier for case-insensitive comparison.

    Args:
        value: Identifier extracted from the parsed AST.

    Returns:
        Case-folded identifier.
    """
    return value.casefold()


def _validate_function(node: exp.Func) -> None:
    """Reject function-like AST nodes outside the approved SQL surface.

    Args:
        node: Function or connector expression to validate.

    Raises:
        QueryValidationError: If the node is not an allowed function or boolean connector.
    """
    if isinstance(node, (exp.And, exp.Or, exp.Exists)):
        return
    if isinstance(node, exp.Anonymous):
        name = node.name
    else:
        name = node.sql_name()
    if _normalized_identifier(name) not in _ALLOWED_FUNCTIONS:
        raise QueryValidationError("SQLite query contains a function that is not allowed")


def _validate_table(table: exp.Table, visible_ctes: frozenset[str]) -> None:
    """Validate one table reference against views and in-scope CTE aliases.

    Args:
        table: Parsed table expression.
        visible_ctes: CTE aliases visible in the containing query.

    Raises:
        QueryValidationError: If the table is qualified, computed, or outside the allowlist.
    """
    if table.db or table.catalog or not isinstance(table.this, exp.Identifier):
        raise QueryValidationError("SQLite query contains a qualified or computed table reference")
    name = _normalized_identifier(table.name)
    if name not in _ALLOWED_RELATIONS and name not in visible_ctes:
        raise QueryValidationError("SQLite query references a table that is not allowed")


def _validate_cte_cycles(dependencies: dict[str, frozenset[str]]) -> None:
    """Reject direct or indirect recursion among CTE aliases.

    Args:
        dependencies: CTE alias dependency graph.

    Raises:
        QueryValidationError: If the dependency graph contains a cycle.
    """
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(alias: str) -> None:
        """Visit one CTE dependency node and detect a back edge."""
        if alias in visiting:
            raise QueryValidationError("Recursive SQLite CTEs are not allowed")
        if alias in visited:
            return
        visiting.add(alias)
        for dependency in dependencies[alias]:
            visit(dependency)
        visiting.remove(alias)
        visited.add(alias)

    for alias in dependencies:
        visit(alias)


def _validate_expression(node: exp.Expression, visible_ctes: frozenset[str]) -> None:
    """Recursively validate a non-root SQLite expression.

    Args:
        node: Expression to validate.
        visible_ctes: CTE aliases visible in the containing query.

    Raises:
        QueryValidationError: If an expression is not part of the approved AST surface.
    """
    if isinstance(node, exp.Subquery):
        _validate_query(node.this, visible_ctes)
        alias = node.args.get("alias")
        if isinstance(alias, exp.Expression):
            _validate_expression(alias, visible_ctes)
        return
    if isinstance(node, (exp.Select, exp.Union)):
        _validate_query(node, visible_ctes)
        return
    if isinstance(node, exp.Query):
        raise QueryValidationError("Only SELECT and UNION SQLite queries are allowed")
    if isinstance(node, exp.Table):
        _validate_table(node, visible_ctes)
    elif isinstance(node, exp.Func):
        _validate_function(node)
    elif not isinstance(node, _ALLOWED_EXPRESSION_TYPES) and not isinstance(node, exp.JSONPathPart):
        raise QueryValidationError("SQLite query contains an expression that is not allowed")

    for child in node.iter_expressions():
        _validate_expression(child, visible_ctes)


def _validate_with(with_clause: exp.With, outer_ctes: frozenset[str]) -> frozenset[str]:
    """Validate a non-recursive WITH clause and return its visible aliases.

    Args:
        with_clause: WITH expression attached to a SELECT or UNION.
        outer_ctes: CTE aliases inherited from an enclosing query.

    Returns:
        Alias set visible to the query owning this WITH clause.

    Raises:
        QueryValidationError: If aliases are invalid, duplicated, recursive, or contain unsafe queries.
    """
    if with_clause.args.get("recursive"):
        raise QueryValidationError("Recursive SQLite CTEs are not allowed")

    aliases: list[str] = []
    for cte in with_clause.expressions:
        alias = _normalized_identifier(cte.alias_or_name)
        if not alias or alias in aliases:
            raise QueryValidationError("SQLite CTE aliases must be unique non-empty identifiers")
        aliases.append(alias)

    local_ctes = frozenset(aliases)
    visible_ctes = outer_ctes | local_ctes
    dependencies: dict[str, frozenset[str]] = {}
    for alias, cte in zip(aliases, with_clause.expressions, strict=True):
        body = cte.this
        if not isinstance(body, (exp.Select, exp.Union)):
            raise QueryValidationError("SQLite CTE bodies must be SELECT or UNION queries")
        dependencies[alias] = frozenset(
            _normalized_identifier(table.name)
            for table in body.find_all(exp.Table)
            if not table.db
            and not table.catalog
            and isinstance(table.this, exp.Identifier)
            and _normalized_identifier(table.name) in local_ctes
        )
        _validate_query(body, visible_ctes)
    _validate_cte_cycles(dependencies)
    return visible_ctes


def _validate_query(query: exp.Expression, outer_ctes: frozenset[str]) -> None:
    """Validate a SELECT/UNION query and all nested expressions.

    Args:
        query: Query expression to validate.
        outer_ctes: CTE aliases inherited from an enclosing query.

    Raises:
        QueryValidationError: If the query shape or any nested expression is not allowed.
    """
    if not isinstance(query, (exp.Select, exp.Union)):
        raise QueryValidationError("Only SELECT and UNION SQLite queries are allowed")

    visible_ctes = outer_ctes
    with_clause = query.args.get("with_")
    if isinstance(with_clause, exp.With):
        visible_ctes = _validate_with(with_clause, outer_ctes)

    for argument, value in query.args.items():
        if argument == "with_" or value is None or value is False:
            continue
        if isinstance(value, exp.Expression):
            _validate_expression(value, visible_ctes)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, exp.Expression):
                    _validate_expression(item, visible_ctes)


async def validate_sqlite_query(text: str, max_depth: int | None = None) -> str:
    """Return validated query text or raise QueryValidationError; never execute SQL.

    Args:
        text: SQLite query text to validate.
        max_depth: Ignored for user SQL; recursive CTEs are always rejected.

    Returns:
        The original query text when it is safe.

    Raises:
        QueryValidationError: If parsing fails or any statement, table, function, or expression is not allowed.
    """
    del max_depth
    try:
        statements = sqlglot.parse(text, read="sqlite")
    except sqlglot.errors.SqlglotError as exc:
        raise QueryValidationError("SQLite query could not be parsed safely") from exc
    if len(statements) != 1 or statements[0] is None:
        raise QueryValidationError("Exactly one SQLite query is required")
    _validate_query(statements[0], frozenset())
    return text


register_query_validator("sqlite", validate_sqlite_query)
