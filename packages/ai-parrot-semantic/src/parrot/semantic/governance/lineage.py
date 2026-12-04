"""Column-usage lineage: projection rights are distinct from usage rights."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel
from sqlglot import exp

from parrot.security.sql_analysis import SqlAnalysisError, resolve_qualified_uses

from ..errors import SemanticAccessError
from ..loader import PhysicalSchema
from ..policy import ModelPolicy


class ColumnUse(BaseModel):
    """One physical column use and the SQL context that consumes it."""

    column: str
    table: str
    context: Literal["projection", "where", "having", "join", "group_by", "order_by", "window", "derived"]


def resolve_column_uses(tree: exp.Expression, schema: PhysicalSchema) -> list[ColumnUse]:
    """Resolve aliases, CTEs, subqueries, and expressions to physical columns.

    Args:
        tree: A qualified sqlglot query AST.
        schema: Model-owned physical schema map.

    Returns:
        Deterministic, de-duplicated physical column uses.

    Raises:
        SemanticAccessError: If any column cannot be traced safely.
    """
    try:
        uses = resolve_qualified_uses(tree, schema=schema.sqlglot_schema())
    except SqlAnalysisError as exc:
        raise SemanticAccessError(exc.code, str(exc)) from exc
    return [
        ColumnUse(
            column=".".join(use.column_path),
            table=".".join(use.table_parts),
            context=use.context,
        )
        for use in uses
    ]


def enforce_usage_rights(
    uses: list[ColumnUse],
    policy: ModelPolicy,
    roles: frozenset[str],
    *,
    trusted_nodes: set[int],
) -> None:
    """Deny non-projection physical-column use without an explicit grant.

    ``trusted_nodes`` is intentionally not interpreted as caller-controlled
    column labels. The pipeline resolves usage before its own RLS and masking
    nodes are injected, and retains strong references to those nodes for later
    passes.

    Args:
        uses: Resolved physical column uses from the unmodified query.
        policy: Model governance policy.
        roles: Trusted roles from the permission context.
        trusted_nodes: Pipeline-owned AST identities; never column names.

    Raises:
        SemanticAccessError: If a non-projection use lacks permission.
    """
    del trusted_nodes
    for use in uses:
        qualified_column = f"{use.table}.{use.column}"
        if use.context != "projection" and not policy.usage_allowed(roles, qualified_column):
            raise SemanticAccessError(
                "usage_denied",
                "A physical column lacks non-projection usage rights",
                details={"column": qualified_column},
            )
