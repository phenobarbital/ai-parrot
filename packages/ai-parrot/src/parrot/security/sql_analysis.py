"""Shared physical-column usage and output-lineage analysis."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlglot import exp, parse
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope


class SqlAnalysisError(ValueError):
    """Stable SQL-analysis failure translated by domain adapters."""

    def __init__(self, code: str, message: str) -> None:
        """Initialize an error without retaining SQL or query values.

        Args:
            code: Stable machine-readable error code.
            message: Sanitized human-readable message.
        """
        super().__init__(message)
        self.code = code


class PhysicalColumnUse(BaseModel):
    """Structured physical-column reference and its consuming SQL context."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    table_parts: tuple[str, ...]
    column_path: tuple[str, ...]
    context: str


class SqlAnalysis(BaseModel):
    """Qualified AST together with physical uses and root-output lineage."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    tree: Any
    uses: tuple[PhysicalColumnUse, ...]
    outputs: dict[str, tuple[PhysicalColumnUse, ...]]


def _fail(message: str) -> SqlAnalysisError:
    """Return a sanitized fail-closed lineage error."""
    return SqlAnalysisError("unresolved_lineage", message)


def _table_parts(table: exp.Table) -> tuple[str, ...]:
    """Return catalog, schema, and table identifiers as separate components."""
    parts = tuple(part for part in (table.catalog, table.db, table.name) if part)
    if not parts:
        raise _fail("A physical table has no resolvable identity")
    return parts


def _table_columns(schema: dict[str, Any], table_parts: tuple[str, ...]) -> dict[str, Any]:
    """Look up one table in a nested SQLGlot schema without splitting identifiers."""
    current: Any = schema
    for part in table_parts:
        if not isinstance(current, dict) or part not in current:
            current = None
            break
        current = current[part]
    if current is None:
        # SQLGlot also accepts legacy flat maps. This fallback preserves that
        # input form while the structured path above remains authoritative.
        current = schema.get(".".join(table_parts))
    if not isinstance(current, dict):
        raise _fail("A physical table is absent from the schema map")
    return current


def _projection(scope: Scope, name: str) -> exp.Expression:
    """Find exactly one named projection in a derived source."""
    matches = [selection for selection in scope.expression.selects if selection.alias_or_name == name]
    if len(matches) != 1:
        raise _fail("A derived column cannot be resolved uniquely")
    selection = matches[0]
    return selection.this if isinstance(selection, exp.Alias) else selection


def _expression_columns(expression: exp.Expression) -> list[exp.Column]:
    """Return distinct columns from an expression, including a column root."""
    columns = list(expression.find_all(exp.Column))
    if isinstance(expression, exp.Column):
        columns.insert(0, expression)
    return list(dict.fromkeys(columns))


def _deny_whole_row(tree: exp.Expression) -> None:
    """Fail closed on whole-row references, which expose columns without naming them."""
    if tree.find(exp.TableColumn) is not None:
        raise _fail("A whole-row reference has no safe column lineage")


def _deny_renamed_sources(tree: exp.Expression) -> None:
    """Fail closed on physical tables whose alias list renames columns by position."""
    for table in tree.find_all(exp.Table):
        alias = table.args.get("alias")
        if isinstance(alias, exp.TableAlias) and alias.columns:
            raise _fail("A physical table alias cannot rename columns")


def _resolve_references(
    expression: exp.Expression,
    scope: Scope,
    schema: dict[str, Any],
    active: set[tuple[int, int]],
) -> set[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Resolve each column of a projection in the scope that owns it.

    A nested subquery may reuse an alias of the enclosing scope, so its columns
    must never be looked up in that enclosing scope.
    """
    scopes = _scope_index(scope)
    resolved: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
    for reference in _expression_columns(expression):
        owner = _scope_for_column(reference, scope, scopes)
        resolved.update(_resolve_column(reference, owner, schema, active))
    return resolved


def _resolve_column(
    column: exp.Column,
    scope: Scope,
    schema: dict[str, Any],
    active: set[tuple[int, int]],
) -> set[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Resolve one scoped column through physical and derived sources."""
    marker = (id(column), id(scope))
    if marker in active:
        raise _fail("Column lineage contains a cycle")
    active.add(marker)
    try:
        if not column.table:
            expression = _projection(scope, column.name)
            if not _expression_columns(expression):
                raise _fail("An output alias has no physical lineage")
            return _resolve_references(expression, scope, schema, active)

        selected = scope.selected_sources.get(column.table)
        if selected is None:
            raise _fail("A column source cannot be resolved")
        _, source = selected
        if isinstance(source, exp.Table):
            _deny_renamed_sources(source)
            table_parts = _table_parts(source)
            columns = _table_columns(schema, table_parts)
            if column.name not in columns:
                raise _fail("A column is absent from the schema map")
            return {(table_parts, (column.name,))}
        if isinstance(source, Scope):
            expression = _projection(source, column.name)
            if not _expression_columns(expression):
                raise _fail("A derived column has no physical lineage")
            return _resolve_references(expression, source, schema, active)
        raise _fail("An unsupported source has no safe column lineage")
    finally:
        active.remove(marker)


def _local_columns(scope: Scope) -> list[exp.Column]:
    """Return columns owned by one scope, including output-alias references."""
    columns: list[exp.Column] = []
    for column in scope.expression.find_all(exp.Column):
        query = column.find_ancestor(exp.Select, exp.Union)
        if query is scope.expression:
            columns.append(column)
    return columns


def _column_context(column: exp.Column, scope: Scope) -> str:
    """Classify a column by the nearest enclosing SQL clause."""
    ancestors: list[exp.Expression] = []
    current = column.parent
    while current is not None and current is not scope.expression:
        ancestors.append(current)
        current = current.parent

    if any(isinstance(node, exp.Window) for node in ancestors):
        return "window"
    clause_types: tuple[tuple[type[exp.Expression], str], ...] = (
        (exp.Where, "where"),
        (exp.Having, "having"),
        (exp.Join, "join"),
        (exp.Group, "group_by"),
        (exp.Order, "order_by"),
    )
    for node in ancestors:
        for clause_type, context in clause_types:
            if isinstance(node, clause_type):
                return context

    selection = next((node for node in ancestors if node.parent is scope.expression), None)
    if isinstance(selection, exp.Alias):
        selection = selection.this
    return "projection" if selection is column else "derived"


def _scope_index(root: Scope) -> dict[int, Scope]:
    """Map every query-expression identity to its SQLGlot scope."""
    return {id(scope.expression): scope for scope in root.traverse()}


def _scope_for_column(column: exp.Column, root: Scope, scopes: dict[int, Scope]) -> Scope:
    """Return the scope that owns a column nested in a root projection."""
    query = column.find_ancestor(exp.Select, exp.Union)
    scope = scopes.get(id(query)) if query is not None else root
    if scope is None:
        raise _fail("A projected column has no resolvable scope")
    return scope


def _output_name(projection: exp.Expression, index: int) -> str:
    """Return a deterministic key for a root projection."""
    return projection.alias_or_name or f"_output_{index}"


def analyze_sql(sql: str, *, dialect: str, schema: dict[str, Any]) -> SqlAnalysis:
    """Parse and qualify exactly one SELECT before resolving physical lineage.

    Args:
        sql: SQL text to analyze.
        dialect: SQLGlot input dialect.
        schema: Explicit SQLGlot schema map.

    Returns:
        Qualified AST, clause uses, and root-output dependencies.

    Raises:
        SqlAnalysisError: If parsing, qualification, or lineage resolution fails.
    """
    try:
        statements = [statement for statement in parse(sql, read=dialect) if statement is not None]
    except Exception as exc:
        raise _fail("The SQL cannot be parsed safely") from exc
    if len(statements) != 1:
        raise SqlAnalysisError("unsupported_sql", "Exactly one SQL statement is required")
    if not isinstance(statements[0], exp.Select):
        raise SqlAnalysisError("unsupported_sql", "SQL analysis requires a SELECT root")
    try:
        tree = qualify(
            statements[0],
            schema=schema,
            dialect=dialect,
            validate_qualify_columns=True,
        )
    except Exception as exc:
        raise _fail("The SQL cannot be qualified against the schema") from exc
    return SqlAnalysis(
        tree=tree,
        uses=resolve_qualified_uses(tree, schema=schema),
        outputs=resolve_output_dependencies(tree, schema=schema),
    )


def resolve_qualified_uses(tree: exp.Expression, *, schema: dict[str, Any]) -> tuple[PhysicalColumnUse, ...]:
    """Resolve physical uses from an already-qualified AST without rewriting it.

    Args:
        tree: Qualified SQLGlot query AST.
        schema: Explicit SQLGlot schema map.

    Returns:
        Deterministic, de-duplicated physical-column uses.

    Raises:
        SqlAnalysisError: If any source or column cannot be resolved safely.
    """
    _deny_whole_row(tree)
    _deny_renamed_sources(tree)
    root = build_scope(tree)
    if root is None:
        raise _fail("The query has no resolvable scope")

    uses: list[PhysicalColumnUse] = []
    seen: set[tuple[tuple[str, ...], tuple[str, ...], str]] = set()
    for scope in root.traverse():
        for column in _local_columns(scope):
            context = _column_context(column, scope)
            for table_parts, column_path in sorted(_resolve_column(column, scope, schema, set())):
                key = (table_parts, column_path, context)
                if key in seen:
                    continue
                seen.add(key)
                uses.append(PhysicalColumnUse(table_parts=table_parts, column_path=column_path, context=context))
    return tuple(uses)


def resolve_output_dependencies(
    tree: exp.Expression,
    *,
    schema: dict[str, Any],
) -> dict[str, tuple[PhysicalColumnUse, ...]]:
    """Resolve physical dependencies for each uniquely named root projection.

    Args:
        tree: Qualified SQLGlot query AST.
        schema: Explicit SQLGlot schema map.

    Returns:
        Projection names mapped to their deterministic physical dependencies.

    Raises:
        SqlAnalysisError: If an output is ambiguous or cannot be resolved safely.
    """
    positional = resolve_positional_dependencies(tree, schema=schema)
    outputs: dict[str, tuple[PhysicalColumnUse, ...]] = {}
    for index, (projection, uses) in enumerate(zip(tree.expressions, positional, strict=True)):
        output_name = _output_name(projection, index)
        if output_name in outputs:
            raise _fail("Root output names must be unique")
        outputs[output_name] = uses
    return outputs


def resolve_positional_dependencies(
    tree: exp.Expression,
    *,
    schema: dict[str, Any],
) -> tuple[tuple[PhysicalColumnUse, ...], ...]:
    """Resolve physical dependencies of each root projection by position.

    Args:
        tree: Qualified SQLGlot query AST.
        schema: Explicit SQLGlot schema map.

    Returns:
        One tuple of dependencies per root projection; output names may repeat.

    Raises:
        SqlAnalysisError: If an output cannot be resolved safely.
    """
    if not isinstance(tree, exp.Select):
        raise _fail("Output lineage requires a single SELECT root")
    _deny_whole_row(tree)
    _deny_renamed_sources(tree)
    root = build_scope(tree)
    if root is None:
        raise _fail("The query has no resolvable scope")
    scopes = _scope_index(root)

    outputs: list[tuple[PhysicalColumnUse, ...]] = []
    for projection in tree.expressions:
        if any(isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count) for node in projection.walk()):
            raise _fail("A star projection must be expanded before output analysis")

        resolved: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
        for column in projection.find_all(exp.Column):
            scope = _scope_for_column(column, root, scopes)
            if not column.table and scope is root:
                raise _fail("A projected column is not qualified")
            resolved.update(_resolve_column(column, scope, schema, set()))
        outputs.append(
            tuple(
                PhysicalColumnUse(table_parts=table_parts, column_path=column_path, context="projection")
                for table_parts, column_path in sorted(resolved)
            )
        )
    return tuple(outputs)
