"""Ontology-governed, request-scoped tool materialization and policy guardrails."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, ClassVar

from parrot.knowledge.ontology.guarded_tools import (
    GuardFactory,
    SourceUnavailable,
    ToolBuildRequest,
    ToolkitFactory,
)
from parrot.knowledge.ontology.policy import GraphPolicy
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import ToolGrant
from parrot.tools.abstract import AbstractTool
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.manager import ToolManager
from parrot_tools.demo_workforce import DemoWorkforceToolkit

from .bootstrap import configure_finance_datasets
from .models import CompanyAgentConfig, CompanyPolicy

_LOGGER = logging.getLogger(__name__)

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


class PolicyGuardedTool(AbstractTool):
    """Wrap one read-only toolkit tool with ontology policy enforcement."""

    access: ClassVar[str] = "read"

    def __init__(
        self,
        inner: AbstractTool,
        guard: Callable[[dict[str, Any]], None] | None = None,
        *,
        policy_note: str | None = None,
    ) -> None:
        """Preserve the inner tool's name, schema, and metadata while attaching a pre-call guard."""
        description = inner.description or f"Tool: {inner.name}"
        if policy_note:
            description = f"{description}\n\nOntology policy: {policy_note}"
        super().__init__(name=inner.name, description=description)
        self._inner = inner
        self._guard = guard
        self.args_schema = inner.args_schema
        if hasattr(inner, "input_schema"):
            self.input_schema = inner.input_schema
        self.return_direct = getattr(inner, "return_direct", False)
        if hasattr(inner, "bound_method"):
            self.bound_method = inner.bound_method

    def get_schema(self) -> dict[str, Any]:
        """Return the inner tool's JSON schema with this wrapper's name and policy-annotated description."""
        schema = dict(self._inner.get_schema())
        schema["name"] = self.name
        schema["description"] = self.description
        return schema

    async def _execute(self, **kwargs: Any) -> Any:
        """Enforce the ontology policy guard before delegating to the inner tool."""
        if self._guard is not None:
            self._guard(kwargs)
        self._inner._current_pctx = getattr(self, "_current_pctx", None)
        try:
            return await self._inner._execute(**kwargs)
        finally:
            self._inner._current_pctx = None


@dataclass
class OntologyToolBundle:
    """Request-local tools and toolkits authorized by the company ontology plane."""

    tools: list[AbstractTool] = field(default_factory=list)
    toolkits: list[Any] = field(default_factory=list)
    local_managers: list[ToolManager] = field(default_factory=list)
    source_status: dict[str, str] = field(default_factory=dict)
    authorized_tool_names: list[str] = field(default_factory=list)

    async def cleanup(self) -> None:
        """Release request-local toolkits and local tool managers safely."""
        managers = list(self.local_managers)
        toolkits = list(self.toolkits)
        self.tools.clear()
        self.local_managers.clear()
        self.toolkits.clear()

        async def _release() -> None:
            for manager in managers:
                try:
                    await manager.cleanup_toolkits()
                except Exception:  # noqa: BLE001
                    _LOGGER.warning("Failed to clean up local ontology ToolManager", exc_info=True)
            for toolkit in toolkits:
                for hook_name in ("cleanup", "close"):
                    hook = getattr(toolkit, hook_name, None)
                    if not callable(hook):
                        continue
                    try:
                        outcome = hook()
                        if inspect.isawaitable(outcome):
                            await outcome
                    except Exception:  # noqa: BLE001
                        _LOGGER.warning(
                            "Failed to clean up ontology toolkit %s",
                            type(toolkit).__name__,
                            exc_info=True,
                        )
                    break

        cleanup_task = asyncio.create_task(_release())
        await asyncio.shield(cleanup_task)


def _index_toolkit_tools(toolkit: Any) -> dict[str, AbstractTool]:
    """Map toolkit method names to their generated ``AbstractTool`` instances."""
    return {getattr(tool, "_method_name", tool.name): tool for tool in toolkit.get_tools()}


def _finance_guard(allowed_datasets: frozenset[str], *, check_sql: bool) -> Callable[[dict[str, Any]], None]:
    """Build a dataset-allowlist and read-only SQL guardrail for finance tools."""

    def _check(kwargs: dict[str, Any]) -> None:
        dataset_name = kwargs.get("name")
        if not isinstance(dataset_name, str) or dataset_name not in allowed_datasets:
            allowed_list = ", ".join(sorted(allowed_datasets))
            raise PermissionError(
                f"Access denied: dataset {dataset_name!r} is outside policy scope (allowed: {allowed_list})."
            )
        if check_sql:
            sql = kwargs.get("sql")
            if sql is not None:
                if not isinstance(sql, str):
                    raise ValueError("sql must be a string.")
                _validate_readonly_sql(sql)

    return _check


def _labor_guard(*, is_hr_reader: bool, caller_employee_id: str | None) -> Callable[[dict[str, Any]], None]:
    """Enforce ``target_is_self`` on ``labor_records`` unless the caller has ``hr_reader``."""

    def _check(kwargs: dict[str, Any]) -> None:
        if is_hr_reader:
            return
        target = kwargs.get("employee_id")
        if not caller_employee_id or target != caller_employee_id:
            raise PermissionError(
                "Access denied: without the hr_reader role you may only access your own labor records."
            )

    return _check


def _jira_guard(
    allowed_projects: frozenset[str], max_rows: int, *, check_max_results: bool
) -> Callable[[dict[str, Any]], None]:
    """Enforce allowed Jira projects and row caps on JQL read queries."""
    normalized_projects = frozenset(project.upper() for project in allowed_projects)
    allowed_label = ", ".join(sorted(normalized_projects))

    def _check(kwargs: dict[str, Any]) -> None:
        jql = kwargs.get("jql")
        if not isinstance(jql, str) or not jql.strip():
            raise ValueError("jql must be a non-empty string.")
        if _JQL_NEGATED_PROJECT.search(jql):
            raise PermissionError(
                f"Access denied: negated Jira project filters are not allowed (allowed projects: {allowed_label})."
            )
        referenced = _extract_jql_projects(jql)
        if not referenced or not referenced <= normalized_projects:
            raise PermissionError(
                f"Access denied: Jira JQL must filter strictly to authorized projects ({allowed_label})."
            )
        if check_max_results:
            requested = kwargs.get("max_results")
            if requested is not None and (
                isinstance(requested, bool) or not isinstance(requested, int) or requested > max_rows
            ):
                raise PermissionError(f"Access denied: max_results exceeds the policy limit of {max_rows} rows.")

    return _check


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


async def build_ontology_tools(
    config: CompanyAgentConfig,
    policies: dict[str, CompanyPolicy],
    principal: dict[str, Any],
    caller: dict[str, Any],
    assets_dir: Path,
    *,
    materialize: bool = True,
) -> OntologyToolBundle:
    """Materialize only the policy-guarded tools authorized by the ontology for this caller.

    Args:
        config: Company agent configuration (mode, tenant, graph root).
        policies: Enabled ontology policies authorized for the caller.
        principal: Authenticated principal projection (``user_id``, ``tenant_id``, ``roles``).
        caller: Host-provided caller identity (may include ``employee_id``).
        assets_dir: Path to ``agents/ontology_agent``.
        materialize: When ``False``, compute ``authorized_tool_names`` and ``source_status``
            without instantiating live toolkits.

    Returns:
        An ``OntologyToolBundle`` whose ``tools`` can be passed directly as Gemini ``tools=``
        request overlays and whose ``cleanup()`` releases all request-local resources.
    """
    bundle = OntologyToolBundle()
    roles = set(principal.get("roles") or ())
    is_hr_reader = "hr_reader" in roles
    caller_employee_id = caller.get("employee_id") if isinstance(caller.get("employee_id"), str) else None

    finance_policies = [p for p in policies.values() if p.chapter == "finance"]
    hr_policies = [p for p in policies.values() if p.chapter == "hr"]
    labor_policies = [p for p in policies.values() if p.chapter == "labor"]
    ops_policies = [p for p in policies.values() if p.chapter == "operations"]

    # ── Finance chapter (DatasetManager) ──────────────────────────────────────
    finance_datasets = frozenset(name for p in finance_policies for name in p.dataset_names)
    if finance_datasets:
        finance_methods = ["get_metadata", "fetch_dataset"]
        if not materialize:
            bundle.authorized_tool_names.extend(f"dataset_{method}" for method in finance_methods)
            bundle.source_status["finance"] = "available"
        else:
            try:
                datasets = DatasetManager(generate_guide=False, expose_admin_tools=False)
                await configure_finance_datasets(datasets, config, assets_dir)
                tool_map = _index_toolkit_tools(datasets)
                allowed_label = ", ".join(sorted(finance_datasets))
                note = f"Authorized datasets: {allowed_label}. Read-only SELECT only; never merge currencies."
                for method in finance_methods:
                    inner = tool_map.get(method)
                    if inner is not None:
                        guarded = PolicyGuardedTool(
                            inner,
                            _finance_guard(finance_datasets, check_sql=method == "fetch_dataset"),
                            policy_note=note,
                        )
                        bundle.tools.append(guarded)
                        bundle.authorized_tool_names.append(guarded.name)
                bundle.toolkits.append(datasets)
                bundle.source_status["finance"] = "available"
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("Finance dataset setup unavailable: %s", type(exc).__name__)
                bundle.source_status["finance"] = "unavailable: Finance data source is currently unavailable."
    elif finance_policies:
        bundle.source_status["finance"] = "overview_only"

    # ── HR & Labor chapters (DemoWorkforceToolkit) ───────────────────────────
    workforce_methods_set: set[str] = set()
    for policy in hr_policies:
        for step in policy.steps:
            if step.toolkit == "DemoWorkforceToolkit":
                workforce_methods_set.add(step.method)

    labor_authorized = False
    if labor_policies:
        if is_hr_reader or caller_employee_id is not None:
            labor_authorized = True
            for policy in labor_policies:
                for step in policy.steps:
                    if step.toolkit == "DemoWorkforceToolkit":
                        workforce_methods_set.add(step.method)
        else:
            bundle.source_status["labor"] = (
                "unavailable: Caller login is not linked to a company employee and lacks hr_reader."
            )
    workforce_methods = sorted(workforce_methods_set)

    if workforce_methods:
        if not materialize:
            bundle.authorized_tool_names.extend(workforce_methods)
            if hr_policies:
                bundle.source_status["hr"] = "available"
            if labor_authorized:
                bundle.source_status["labor"] = "available"
        else:
            try:
                fixture = await _read_json_asset(assets_dir, "workforce.fixture.json")
                workforce = DemoWorkforceToolkit(fixture)
                tool_map = _index_toolkit_tools(workforce)
                for method in workforce_methods:
                    inner = tool_map.get(method)
                    if inner is None:
                        continue
                    if method == "labor_records":
                        scope_note = (
                            "Any employee_id (hr_reader role)."
                            if is_hr_reader
                            else f"Self-service only: employee_id must be {caller_employee_id}."
                        )
                        guarded = PolicyGuardedTool(
                            inner,
                            _labor_guard(is_hr_reader=is_hr_reader, caller_employee_id=caller_employee_id),
                            policy_note=scope_note,
                        )
                    else:
                        guarded = PolicyGuardedTool(inner, policy_note="Read-only fictional employee directory.")
                    bundle.tools.append(guarded)
                    bundle.authorized_tool_names.append(guarded.name)
                bundle.toolkits.append(workforce)
                if hr_policies:
                    bundle.source_status["hr"] = "available"
                if labor_authorized:
                    bundle.source_status["labor"] = "available"
            except Exception as exc:  # noqa: BLE001
                _LOGGER.warning("Workforce toolkit setup unavailable: %s", type(exc).__name__)
                if hr_policies:
                    bundle.source_status["hr"] = "unavailable: Workforce source is unavailable."
                if labor_authorized:
                    bundle.source_status["labor"] = "unavailable: Workforce source is unavailable."

    # ── Operations chapter (JiraToolkit) ──────────────────────────────────────
    if ops_policies:
        jira_methods_set: set[str] = set()
        allowed_projects = frozenset(project for p in ops_policies for project in p.projects)
        max_rows = max((p.max_rows for p in ops_policies), default=100)
        for policy in ops_policies:
            for step in policy.steps:
                if step.toolkit == "JiraToolkit":
                    jira_methods_set.add(step.method)
        jira_methods = sorted(jira_methods_set)
        if config.mode != "connected":
            bundle.source_status["operations"] = "unavailable: Jira is not connected in demo mode."
        elif jira_methods and allowed_projects:
            if not materialize:
                bundle.authorized_tool_names.extend(jira_methods)
                bundle.source_status["operations"] = "available"
            else:
                try:
                    from parrot_tools.jiratoolkit import JiraToolkit

                    local_manager = ToolManager(include_search_tool=False)
                    jira = JiraToolkit(verify_credentials=False)
                    jira.set_tool_manager(local_manager)
                    tool_map = _index_toolkit_tools(jira)
                    projects_label = ", ".join(sorted(allowed_projects))
                    note = f"Read-only Jira policy. Allowed projects: {projects_label}. " f"Maximum rows: {max_rows}."
                    for method in jira_methods:
                        inner = tool_map.get(method)
                        if inner is None:
                            continue
                        if method in {"jira_search_issues", "jira_count_issues"}:
                            guard = _jira_guard(
                                allowed_projects,
                                max_rows,
                                check_max_results=method == "jira_search_issues",
                            )
                        else:
                            guard = None
                        guarded = PolicyGuardedTool(inner, guard, policy_note=note)
                        bundle.tools.append(guarded)
                        bundle.authorized_tool_names.append(guarded.name)
                    bundle.toolkits.append(jira)
                    bundle.local_managers.append(local_manager)
                    bundle.source_status["operations"] = "available"
                except Exception as exc:  # noqa: BLE001
                    _LOGGER.warning("Jira toolkit setup unavailable: %s", type(exc).__name__)
                    bundle.source_status["operations"] = "unavailable: Jira integration is currently unavailable."

    return bundle


def company_toolkit_factories(config: CompanyAgentConfig, assets_dir: Path) -> dict[str, ToolkitFactory]:
    """Request-owned toolkit factories for the company ontology's ToolGrants."""

    async def _datasets(request: ToolBuildRequest) -> DatasetManager:
        datasets = DatasetManager(generate_guide=False, expose_admin_tools=False)
        await configure_finance_datasets(datasets, config, assets_dir)
        return datasets

    async def _workforce(request: ToolBuildRequest) -> DemoWorkforceToolkit:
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
    "OntologyToolBundle",
    "PolicyGuardedTool",
    "build_ontology_tools",
    "company_guard_factories",
    "company_toolkit_factories",
]
