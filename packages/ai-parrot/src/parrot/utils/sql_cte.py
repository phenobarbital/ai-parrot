"""Scope-aware resolution of SQL common table expression references."""

from __future__ import annotations

from sqlglot import exp

#: Dialects that fold unquoted identifiers to lower case.
FOLDING_DIALECTS = frozenset({"postgres", "redshift"})


def identifier_key(node: exp.Expression, dialect: str) -> str:
    """Return the name as the database compares it."""
    name = node.name
    return name.lower() if dialect in FOLDING_DIALECTS and not node.args.get("quoted") else name


def is_cte_reference(table: exp.Table, dialect: str) -> bool:
    """True when ``table`` names a CTE that is in scope where it appears.

    A qualified name is never a CTE, and a CTE defined elsewhere in the statement does not
    hide a real table of the same name.
    """
    if table.args.get("db") or table.args.get("catalog") or not isinstance(table.this, exp.Identifier):
        return False
    name = identifier_key(table.this, dialect)

    def _defines(ctes: list[exp.Expression]) -> bool:
        return any(identifier_key(cte.args["alias"].this, dialect) == name for cte in ctes)

    node: exp.Expression = table
    parent = node.parent
    while parent is not None:
        if isinstance(parent, exp.With):
            # Inside a CTE body only earlier CTEs are visible (and itself when RECURSIVE).
            ctes = parent.expressions
            index = next(position for position, cte in enumerate(ctes) if cte is node)
            if _defines(ctes[: index + 1] if parent.args.get("recursive") else ctes[:index]):
                return True
        else:
            clause = next((value for value in parent.args.values() if isinstance(value, exp.With)), None)
            if clause is not None and clause is not node and _defines(clause.expressions):
                return True
        node, parent = parent, parent.parent
    return False
