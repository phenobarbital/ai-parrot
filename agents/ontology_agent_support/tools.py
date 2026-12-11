"""Request-owned toolkit factories and named guards for the company ontology example."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Callable

from parrot.knowledge.ontology.guarded_tools import (
    GuardFactory,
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

from .bootstrap import configure_finance_datasets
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
        await configure_finance_datasets(datasets, config, assets_dir)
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
        jira = JiraToolkit(verify_credentials=False)
        jira.set_tool_manager(local_manager)
        return jira

    return {"DatasetManager": _datasets, "DemoWorkforceToolkit": _workforce, "JiraToolkit": _jira}


def company_guard_factories() -> dict[str, GuardFactory]:
    """Named guards the company ontology references: ``readonly_sql`` and ``jql_projects``."""

    def _readonly_sql(
        grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal
    ) -> Callable[[dict[str, Any]], None]:
        del grant, policies, principal

        def _check(kwargs: dict[str, Any]) -> None:
            sql = kwargs.get("sql")
            if sql is None:
                return
            if not isinstance(sql, str):
                raise ValueError("sql must be a string.")
            _validate_readonly_sql(sql)

        return _check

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
            if not referenced or not referenced <= allowed:
                raise PermissionError(
                    f"Access denied: Jira JQL must filter strictly to authorized projects ({allowed_label})."
                )

        return _check

    return {"readonly_sql": _readonly_sql, "jql_projects": _jql_projects}


__all__ = [
    "company_guard_factories",
    "company_toolkit_factories",
]
