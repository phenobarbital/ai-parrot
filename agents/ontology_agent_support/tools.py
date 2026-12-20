"""Request-owned toolkit factories and named guards for the company ontology example."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any, Callable

import sqlglot
from sqlglot import exp

from parrot.knowledge.ontology.guarded_tools import (
    GuardFactory,
    NamedGuard,
    SourceUnavailable,
    ToolBuildRequest,
    ToolkitFactory,
)
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import ToolGrant
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.manager import ToolManager
from parrot_tools.demo_workforce import DemoWorkforceToolkit

from .bootstrap import _FINANCE_COLUMNS, configure_finance_datasets
from .models import CompanyAgentConfig

_SQL_MUTATING_PATTERN = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|COPY|EXECUTE|ATTACH|DETACH|PRAGMA)\b",
    re.IGNORECASE,
)
_JQL_PROJECT_EQ = re.compile(
    r"""\bproject\s*(?:=|!=)\s*(?:"([^"]+)"|'([^']+)'|([A-Za-z][A-Za-z0-9_]*))""",
    re.IGNORECASE,
)
_JQL_PROJECT_IN = re.compile(
    r"""\bproject\s+(?:not\s+)?in\s*\(([^)]+)\)""",
    re.IGNORECASE,
)
_JQL_NEGATED_PROJECT = re.compile(
    r"""\bproject\s*(?:!=|not\s+in\b)""",
    re.IGNORECASE,
)


_JQL_QUOTED = re.compile(r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""")
_JQL_KEY = r"""(?:"[A-Za-z][A-Za-z0-9_]*"|'[A-Za-z][A-Za-z0-9_]*'|[A-Za-z][A-Za-z0-9_]*)"""
_JQL_PROJECT_CLAUSE = re.compile(
    rf"\s*project\s*(?:=\s*({_JQL_KEY})|\s+in\s*\(\s*({_JQL_KEY}(?:\s*,\s*{_JQL_KEY})*)\s*\))\s*",
    re.IGNORECASE,
)
_JQL_STRUCTURE = re.compile(r"\(|\)|\b(?:and|or|order\s+by)\b", re.IGNORECASE)
_JQL_ORDERING = re.compile(r"[\w\s,.\[\]~]*")
_JQL_DATE_BOUND = re.compile(
    r"""\s*(updated|created|resolved|resolutiondate)\s*(>=|>|<=|<)\s*(["']?)(\d{4}-\d{2}-\d{2}|-\d+[dw])\3\s*""",
    re.IGNORECASE,
)
_JQL_MAX_DAYS = 31

_FINANCE_SQL_FUNCTIONS: tuple[type[exp.Func], ...] = (
    exp.Sum,
    exp.Count,
    exp.Avg,
    exp.Min,
    exp.Max,
    exp.Round,
    exp.Abs,
    exp.Coalesce,
    exp.Nullif,
    exp.Cast,
    exp.Extract,
    exp.TimestampTrunc,
    exp.DateTrunc,
    exp.TimeToStr,
    exp.Upper,
    exp.Lower,
    exp.Case,
    exp.If,
    exp.CurrentDate,
)
"""SQL functions a finance summary may use; row-packing aggregates and file/remote readers are refused."""


def _check_sql_functions(tree: exp.Expression) -> None:
    """Refuse every SQL function outside the finance allowlist, including functions sqlglot does not model."""
    for node in tree.find_all(exp.Func):
        if isinstance(node, exp.Connector) or isinstance(node, _FINANCE_SQL_FUNCTIONS):
            continue
        if isinstance(node, exp.Anonymous):
            name = node.name
        else:
            name = node.sql(dialect="postgres").split("(", 1)[0].strip()
        raise PermissionError(f"Access denied: SQL function {name.upper()} is not allowed in finance queries.")


def _check_sql_references(tree: exp.Expression) -> None:
    """Refuse references that hand a whole row to the database.

    PostgreSQL reads ``alias.func`` as ``func(alias)`` and a bare table alias as the row itself, so either one
    packs rows without any function call in the parsed tree.
    """
    denied = PermissionError("Access denied: only finance columns and query aliases may be referenced.")
    if tree.find(exp.Dot):
        raise denied
    sources = {table.name.lower() for table in tree.find_all(exp.Table)}
    sources |= {table.alias.lower() for table in tree.find_all(exp.Table) if table.alias}
    aliases = {node.alias.lower() for node in tree.find_all(exp.Alias)}
    for table_alias in tree.find_all(exp.TableAlias):
        sources.add(table_alias.name.lower())
        aliases |= {column.name.lower() for column in table_alias.columns}
    for star in tree.find_all(exp.Star):
        parent = star.parent.parent if isinstance(star.parent, exp.Column) else star.parent
        if not isinstance(parent, (exp.Select, exp.Count)):
            raise denied
    for column in tree.find_all(exp.Column):
        identifier = column.this
        if isinstance(identifier, exp.Star):
            continue
        name = identifier.name if identifier.quoted else identifier.name.lower()
        if not column.table and name.lower() in sources:
            raise denied
        if name in _FINANCE_COLUMNS or (not column.table and name.lower() in aliases):
            continue
        raise denied


def _jql_conjuncts(jql: str) -> list[str] | None:
    """Split ``jql`` into its top-level AND clauses; None when it is not a plain conjunction."""
    # Mask string literals so their content is never read as syntax. Same length keeps offsets valid, and
    # non-word filler keeps the token boundary a quote creates (`"x"or` holds a real OR).
    masked = _JQL_QUOTED.sub(lambda match: f" {'~' * (len(match.group()) - 2)} ", jql)
    if any(character in masked for character in "\"'\\|"):
        return None
    conjuncts: list[str] = []
    depth = start = 0
    end = len(jql)
    for match in _JQL_STRUCTURE.finditer(masked):
        token = match.group().lower()
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
            if depth < 0:
                return None
        elif depth:
            continue
        elif token == "or":
            return None
        elif token == "and":
            conjuncts.append(jql[start : match.start()])
            start = match.end()
        else:
            if not _JQL_ORDERING.fullmatch(masked[match.end() :]):
                return None
            end = match.start()
            break
    if depth:
        return None
    conjuncts.append(jql[start:end])
    return conjuncts


def _jql_confined_to(jql: str, allowed: frozenset[str]) -> bool:
    """True when every result of ``jql`` must belong to one of the ``allowed`` projects."""
    for conjunct in _jql_conjuncts(jql) or []:
        match = _JQL_PROJECT_CLAUSE.fullmatch(conjunct)
        if match is None:
            continue
        keys = {key.strip().strip("\"'").upper() for key in (match.group(1) or match.group(2)).split(",")}
        if keys <= allowed:
            return True
    return False


def _scope_jql(jql: str, allowed: frozenset[str]) -> str:
    """Wrap a validated conjunction under the allowed projects, so a missed operator cannot widen it."""
    # Slicing by the joined length separates the filter from a trailing ORDER BY.
    end = len("and".join(_jql_conjuncts(jql) or []))
    projects = ", ".join(f'"{key}"' for key in sorted(allowed))
    return f"project in ({projects}) AND ({jql[:end].strip()}) {jql[end:].strip()}".strip()


def _jql_has_bounded_window(jql: str) -> bool:
    """True when top-level clauses limit one date field of ``jql`` to at most ``_JQL_MAX_DAYS`` days."""
    lower: dict[str, date] = {}
    upper: dict[str, date] = {}
    for conjunct in _jql_conjuncts(jql) or []:
        match = _JQL_DATE_BOUND.fullmatch(conjunct)
        if match is None:
            continue
        field, operator, value = match.group(1).lower(), match.group(2), match.group(4)
        if value.startswith("-"):
            # A relative lower bound (`updated >= -30d`) is a window on its own: it ends now.
            days = int(value[1:-1]) * (7 if value[-1].lower() == "w" else 1)
            if operator.startswith(">") and days <= _JQL_MAX_DAYS:
                return True
            continue
        try:
            day = date.fromisoformat(value)
        except ValueError:
            continue
        if operator.startswith(">"):
            lower[field] = max(day, lower.get(field, day))
        else:
            upper[field] = min(day, upper.get(field, day))
    return any(field in upper and (upper[field] - start).days <= _JQL_MAX_DAYS for field, start in lower.items())


def _cap_sql_rows(sql: str, max_rows: int) -> str:
    """Return ``sql`` limited to at most ``max_rows`` rows; unchanged when its LIMIT already is."""
    try:
        tree = sqlglot.parse_one(sql.strip().rstrip(";"), dialect="postgres")
    except sqlglot.errors.SqlglotError:
        raise ValueError("sql could not be parsed.") from None
    if not isinstance(tree, exp.Query):
        raise PermissionError("Access denied: only read-only SELECT queries are allowed.")
    _check_sql_functions(tree)
    _check_sql_references(tree)
    limit = tree.args.get("limit")
    value = limit.expression if isinstance(limit, exp.Limit) else None
    if isinstance(value, exp.Literal) and value.is_int and int(value.this) <= max_rows:
        return sql
    return tree.limit(max_rows).sql(dialect="postgres")


def _extract_jql_projects(jql: str) -> set[str]:
    """Extract referenced Jira project keys from a JQL filter string."""
    projects: set[str] = set()
    for match in _JQL_PROJECT_EQ.finditer(jql):
        key = next((group for group in match.groups() if group), "")
        if key:
            projects.add(key.strip().upper())
    for match in _JQL_PROJECT_IN.finditer(jql):
        raw_items = match.group(1)
        for item in raw_items.split(","):
            cleaned = item.strip().strip("\"'").strip()
            if cleaned:
                projects.add(cleaned.upper())
    return projects


def _validate_readonly_sql(sql: str) -> None:
    """Reject empty, multi-statement, or mutating SQL strings."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("SQL query must be a non-empty SELECT statement.")
    if ";" in cleaned:
        raise PermissionError("Access denied: multiple SQL statements are not allowed.")
    if not re.match(r"^(?:SELECT|WITH)\b", cleaned, re.IGNORECASE):
        raise PermissionError("Access denied: only read-only SELECT queries are allowed.")
    if _SQL_MUTATING_PATTERN.search(cleaned):
        raise PermissionError("Access denied: mutating SQL statements are not allowed.")


def _read_json_asset_sync(assets_dir: Path, relative_path: str) -> dict[str, Any]:
    """Read and validate one JSON asset under ``assets_dir`` synchronously (for ``to_thread``)."""
    root = assets_dir.resolve()
    path = (root / relative_path).resolve()
    if root not in path.parents:
        raise ValueError("Company asset path escapes assets_dir.")
    text = path.read_text(encoding="utf-8")
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("Company asset must be a JSON object.")
    return value


async def _read_json_asset(assets_dir: Path, relative_path: str) -> dict[str, Any]:
    """Read one JSON asset safely under ``assets_dir`` without blocking the event loop."""
    return await asyncio.to_thread(_read_json_asset_sync, assets_dir, relative_path)


def company_toolkit_factories(config: CompanyAgentConfig, assets_dir: Path) -> dict[str, ToolkitFactory]:
    """Request-owned toolkit factories for the company ontology's ToolGrants."""

    async def _datasets(request: ToolBuildRequest) -> DatasetManager:
        del request
        datasets = DatasetManager(generate_guide=False, expose_admin_tools=False)
        try:
            await configure_finance_datasets(datasets, config, assets_dir)
        except BaseException:
            await datasets.cleanup()
            raise
        return datasets

    async def _workforce(request: ToolBuildRequest) -> DemoWorkforceToolkit:
        del request
        return DemoWorkforceToolkit(await _read_json_asset(assets_dir, "workforce.fixture.json"))

    async def _jira(request: ToolBuildRequest) -> Any:
        if config.mode != "connected":
            raise SourceUnavailable("Jira is not connected in demo mode.")
        from parrot_tools.jiratoolkit import JiraToolkit

        local_manager = ToolManager(include_search_tool=False)
        request.local_managers.append(local_manager)
        # The constructor performs synchronous HTTP.
        jira = await asyncio.to_thread(JiraToolkit, verify_credentials=False)
        jira.set_tool_manager(local_manager)
        return jira

    return {"DatasetManager": _datasets, "DemoWorkforceToolkit": _workforce, "JiraToolkit": _jira}


def company_guard_factories() -> dict[str, GuardFactory]:
    """Build the ``readonly_sql``, ``jql_projects`` and ``workforce_scope`` named guards."""

    def _readonly_sql(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> NamedGuard:
        metadata_only = grant.method == "get_metadata"
        max_rows = max((policy.max_rows for policy in policies), default=1)

        def _check(kwargs: dict[str, Any]) -> None:
            if metadata_only:
                # Metadata reads the frame fetch_dataset stored, even one its result guard refused: schema only.
                kwargs.update(
                    include_eda=False,
                    include_samples=False,
                    include_column_stats=False,
                    include_metrics_guide=False,
                    column=None,
                )
                return
            # fetch_dataset merges `conditions` over `sql`, which would replace the statement checked here.
            if kwargs.get("conditions"):
                raise PermissionError("Access denied: 'conditions' is not allowed; put filters in the SQL.")
            sql = kwargs.get("sql")
            if sql is None:
                return
            if not isinstance(sql, str):
                raise ValueError("sql must be a string.")
            _validate_readonly_sql(sql)
            kwargs["sql"] = _cap_sql_rows(sql, max_rows)

        def _check_rows(kwargs: dict[str, Any], result: Any) -> None:
            del kwargs
            if isinstance(result, dict) and "error" in result:
                return
            if not isinstance(result, dict):
                raise PermissionError("Access denied: the finance result has an unexpected shape.")
            shape = result.get("shape")
            total = shape.get("rows") if isinstance(shape, dict) else None
            if isinstance(total, int) and total > max_rows:
                raise PermissionError(f"Access denied: the finance result exceeds the policy limit of {max_rows} rows.")
            rows = result.get("data") if result.get("complete") else result.get("sample_rows")
            for row in rows or []:
                if not isinstance(row, dict):
                    raise PermissionError("Access denied: the finance result has an unexpected row shape.")
                if "tenant_id" in row and row["tenant_id"] != principal.tenant_id:
                    raise PermissionError("Access denied: the finance result holds rows of another tenant.")
                if any(isinstance(value, (list, dict)) for value in row.values()):
                    raise PermissionError("Access denied: the finance result packs rows into one value.")

        return NamedGuard(arguments=_check, result=_check_rows)

    def _jql_projects(
        grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal
    ) -> Callable[[dict[str, Any]], None]:
        del grant, principal
        allowed = frozenset(p.upper() for policy in policies for p in policy.scope.get("projects", []))
        allowed_label = ", ".join(sorted(allowed))

        def _check(kwargs: dict[str, Any]) -> None:
            jql = kwargs.get("jql")
            if not isinstance(jql, str) or not jql.strip():
                raise ValueError("jql must be a non-empty string.")
            if _JQL_NEGATED_PROJECT.search(jql):
                raise PermissionError(
                    f"Access denied: negated Jira project filters are not allowed (allowed projects: {allowed_label})."
                )
            referenced = _extract_jql_projects(jql)
            if not referenced or not referenced <= allowed or not _jql_confined_to(jql, allowed):
                raise PermissionError(
                    f"Access denied: Jira JQL must filter strictly to authorized projects ({allowed_label})."
                )
            if not _jql_has_bounded_window(jql):
                raise PermissionError(
                    f"Access denied: Jira JQL must limit the period to {_JQL_MAX_DAYS} days, for example "
                    'updated >= "2026-01-01" AND updated <= "2026-01-31", or updated >= -30d.'
                )
            kwargs["jql"] = _scope_jql(jql, allowed)

        return _check

    def _workforce_scope(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> NamedGuard:
        del grant, principal
        max_rows = max((policy.max_rows for policy in policies), default=1)

        def _check(kwargs: dict[str, Any], result: Any) -> None:
            records = [result] if isinstance(result, dict) else result
            if not isinstance(records, list) or len(records) > max_rows:
                raise PermissionError(
                    f"Access denied: the workforce result exceeds the policy limit of {max_rows} records."
                )
            employee_id = kwargs.get("employee_id")
            for record in records:
                if (
                    not isinstance(record, dict)
                    or record.get("synthetic") is not True
                    or record.get("source") != "demo_workforce"
                ):
                    raise PermissionError("Access denied: the workforce result lacks synthetic provenance.")
                if employee_id is not None and record.get("employee_id", employee_id) != employee_id:
                    raise PermissionError("Access denied: the workforce result crosses the requested employee.")
                nested = record.get("records")
                if nested is None:
                    continue
                if not isinstance(nested, list) or len(nested) > max_rows:
                    raise PermissionError(
                        f"Access denied: the workforce result exceeds the policy limit of {max_rows} records."
                    )
                if employee_id is not None and any(
                    not isinstance(item, dict) or item.get("employee_id") != employee_id for item in nested
                ):
                    raise PermissionError("Access denied: the workforce result crosses the requested employee.")

        return NamedGuard(result=_check)

    return {"readonly_sql": _readonly_sql, "jql_projects": _jql_projects, "workforce_scope": _workforce_scope}


__all__ = [
    "company_guard_factories",
    "company_toolkit_factories",
]
