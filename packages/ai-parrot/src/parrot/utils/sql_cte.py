"""Scope-aware resolution of SQL common table expression references."""

from __future__ import annotations

import string

from sqlglot import exp

#: Dialects that fold unquoted identifiers to lower case.
FOLDING_DIALECTS = frozenset({"postgres", "redshift"})
_UPPER_FOLDING_DIALECTS = frozenset({"oracle", "snowflake"})
# Dialects where a CTE recurses without the RECURSIVE keyword.
_IMPLICIT_RECURSION_DIALECTS = frozenset({"tsql", "oracle", "snowflake", "sqlite"})
# Servers fold only ASCII letters; anything else is compared as written.
_TO_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
_TO_UPPER = str.maketrans(string.ascii_lowercase, string.ascii_uppercase)


def identifier_key(node: exp.Expression, dialect: str) -> str:
    """Return the name as the database compares it."""
    name = node.name
    if node.args.get("quoted"):
        return name
    if dialect in FOLDING_DIALECTS:
        return name.translate(_TO_LOWER)
    if dialect in _UPPER_FOLDING_DIALECTS:
        return name.translate(_TO_UPPER)
    return name


def _in_recursive_term(table: exp.Table, cte: exp.Expression) -> bool:
    """True when ``table`` sits in the recursive term: the right arm of the body's top-level UNION."""
    body = cte.this
    if not isinstance(body, exp.Union):
        return False
    node: exp.Expression | None = table
    while node is not None and node.parent is not body:
        node = node.parent
    return node is not None and node is body.expression


def is_cte_reference(table: exp.Table, dialect: str) -> bool:
    """True when ``table`` names a CTE that is in scope where it appears.

    A qualified name is never a CTE, and a CTE defined elsewhere in the statement does not
    hide a real table of the same name.
    """
    if table.args.get("db") or table.args.get("catalog") or not isinstance(table.this, exp.Identifier):
        return False
    name = identifier_key(table.this, dialect)

    def _defines(ctes: list[exp.Expression]) -> bool:
        # ClickHouse ``WITH <expr> AS name`` names a value, not a relation.
        return any(
            not cte.args.get("scalar") and identifier_key(cte.args["alias"].this, dialect) == name for cte in ctes
        )

    node: exp.Expression = table
    parent = node.parent
    while parent is not None:
        if isinstance(parent, exp.With):
            # Inside a CTE body only earlier CTEs are visible, plus itself in a recursive term.
            # Elsewhere in its own body the name is the real table (DuckDB reads it that way).
            ctes = parent.expressions
            index = next(position for position, cte in enumerate(ctes) if cte is node)
            if _defines(ctes[:index]):
                return True
            recursion = parent.args.get("recursive") or dialect in _IMPLICIT_RECURSION_DIALECTS
            if recursion and _defines(ctes[index : index + 1]) and _in_recursive_term(table, node):
                return True
        else:
            clause = next((value for value in parent.args.values() if isinstance(value, exp.With)), None)
            if clause is not None and clause is not node and _defines(clause.expressions):
                return True
        node, parent = parent, parent.parent
    return False
