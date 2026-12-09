"""Graph policies authorize bounded company operations."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from parrot.knowledge.ontology.authorization import AuthorizationChecker
from parrot.knowledge.ontology.schema import ToolCallSpec
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.tool_dispatcher import ToolCallDispatcher
from parrot.skills.tools import SkillFileToolkit
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.manager import ToolManager
from parrot_tools.demo_workforce import DemoWorkforceToolkit

from .bootstrap import configure_finance_datasets
from .models import CompanyAgentConfig, CompanyExecution, CompanyPolicy, CompanySelection

_EXECUTION_TIMEOUT_SECONDS = 30
_TOOL_FAILURE_STATUSES = {
    "authorization_required",
    "denied",
    "error",
    "failed",
    "forbidden",
    "not_found",
}
_OPERATION_CONTRACTS: dict[str, tuple[str, str, tuple[tuple[str, str, str], ...], tuple[str, ...]]] = {
    "finance_overview": ("finance", "finance-analysis", (), ()),
    "finance_monthly_summary": (
        "finance",
        "finance-analysis",
        (("DatasetManager", "fetch_dataset", "finance_actuals"),),
        ("finance_actuals",),
    ),
    "finance_budget_variance": (
        "finance",
        "finance-analysis",
        (
            ("DatasetManager", "fetch_dataset", "finance_actuals"),
            ("DatasetManager", "fetch_dataset", "finance_budget"),
        ),
        ("finance_actuals", "finance_budget"),
    ),
    "employee_profile": (
        "hr",
        "employee-directory",
        (("DemoWorkforceToolkit", "employee_profile", "employee_profile"),),
        (),
    ),
    "employees_by_department": (
        "hr",
        "employee-directory",
        (("DemoWorkforceToolkit", "employees_by_department", "employees"),),
        (),
    ),
    "labor_records": (
        "labor",
        "labor-management",
        (("DemoWorkforceToolkit", "labor_records", "labor_records"),),
        (),
    ),
    "jira_search": (
        "operations",
        "jira-operations",
        (("JiraToolkit", "jira_search_issues", "jira_issues"),),
        (),
    ),
    "jira_count_by_status": (
        "operations",
        "jira-operations",
        (("JiraToolkit", "jira_count_issues", "jira_counts"),),
        (),
    ),
    "jira_search_aggregate": (
        "operations",
        "jira-operations",
        (
            ("JiraToolkit", "jira_search_issues", "jira_page"),
            ("JiraToolkit", "jira_aggregate_data", "jira_aggregate"),
        ),
        (),
    ),
}
_ARGUMENT_CONTRACTS = {
    "finance_overview": frozenset(),
    "finance_monthly_summary": frozenset({"start_date", "end_date"}),
    "finance_budget_variance": frozenset({"start_date", "end_date"}),
    "employee_profile": frozenset({"employee_id"}),
    "employees_by_department": frozenset({"department"}),
    "labor_records": frozenset({"employee_id", "record_kind"}),
    "jira_search": frozenset({"project", "start_date", "end_date"}),
    "jira_count_by_status": frozenset({"project", "start_date", "end_date"}),
    "jira_search_aggregate": frozenset({"project", "start_date", "end_date"}),
}
_OPTIONAL_ARGUMENTS = {"labor_records": frozenset({"start_date", "end_date"})}


class _PolicyDenied(Exception):
    """Internal fail-closed policy rejection with a safe public reason."""


class _ToolFailed(Exception):
    """Internal tool failure with a non-secret public reason."""


class CompanyPolicyExecutor:
    """Validate graph policy, identity, skills, arguments, and results."""

    def __init__(
        self,
        config: CompanyAgentConfig,
        graph_store: SQLiteOntologyGraphStore,
        skill_toolkit: SkillFileToolkit,
        assets_dir: Path,
    ) -> None:
        """Retain immutable services, never a request principal or selection."""
        self.logger = logging.getLogger(__name__)
        self._config = config
        self._graph_store = graph_store
        self._skill_toolkit = skill_toolkit
        self._assets_dir = assets_dir

    async def execute(
        self,
        policy: CompanyPolicy,
        selection: CompanySelection,
        user_context: dict[str, Any],
        knowledge: list[dict[str, Any]],
    ) -> CompanyExecution:
        """Authorize before effects, run at most three steps, and always clean up.

        Cancellation is control flow and is propagated after request-local
        toolkit cleanup. All other failures are translated to a bounded result
        that does not contain provider or driver exception text.
        """
        if selection.clarification is not None:
            return CompanyExecution(
                state="ambiguous",
                policy_id=None,
                revision=None,
                sources=[],
                result={},
                clarification=selection.clarification,
            )

        manager: ToolManager | None = None
        try:
            arguments = self._preflight(policy, selection, user_context, knowledge)
            authorization_context, resolved_entities = await self._authorization_context(
                policy,
                arguments,
                user_context,
            )
            allowed, reason = await AuthorizationChecker(self._graph_store).check(
                policy.authorization,
                authorization_context,
                resolved_entities,
                self._config.tenant_id,
            )
            if not allowed:
                raise _PolicyDenied(reason or "authorization denied")

            async with asyncio.timeout(_EXECUTION_TIMEOUT_SECONDS):
                # Setup is bounded too: connected mode registers live data sources here.
                skills = await self._load_skills(policy.skill_names)
                manager = ToolManager(include_search_tool=False)
                await self._configure_tools(manager, policy)
                dispatcher = ToolCallDispatcher(manager)
                extras: dict[str, Any] = {
                    "arguments": arguments,
                    "request_id": uuid.uuid4().hex,
                    "skills": skills,
                    "approved_results": {},
                }
                step_results: dict[str, Any] = {}
                for step in policy.steps:
                    dispatch_step = self._execution_step(step, arguments)
                    dispatched = await dispatcher.dispatch(dispatch_step, knowledge, user_context, extras)
                    raw_result = self._unwrap_tool_result(dispatched, step.result_binding)
                    normalized = self._normalize_result(policy, selection, step, raw_result)
                    step_results[step.result_binding] = normalized
                    extras["approved_results"] = dict(step_results)

            return CompanyExecution(
                state="ok",
                policy_id=policy.policy_id,
                revision=policy.revision,
                sources=self._sources(policy, arguments),
                result={
                    "knowledge": list(knowledge),
                    "skills": skills,
                    "steps": step_results,
                },
            )
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            return self._failure(policy, "tool_failed", "Company operation timed out.")
        except _PolicyDenied as exc:
            return self._failure(policy, "denied", str(exc))
        except _ToolFailed as exc:
            return self._failure(policy, "tool_failed", str(exc))
        except Exception as exc:  # noqa: BLE001 - boundary deliberately sanitizes provider failures
            if type(exc).__name__ in {"AuthorizationRequired", "CredentialRequired"}:
                return self._auth_required(policy, exc)
            self.logger.warning("Company policy execution failed: %s", type(exc).__name__)
            return self._failure(policy, "tool_failed", "Company operation failed.")
        finally:
            if manager is not None:
                cleanup = asyncio.create_task(manager.cleanup_toolkits())
                await asyncio.shield(cleanup)

    def _preflight(
        self,
        policy: CompanyPolicy,
        selection: CompanySelection,
        user_context: dict[str, Any],
        knowledge: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Validate the complete request and every step before any business call."""
        if not policy.enabled:
            raise _PolicyDenied("Policy is disabled.")
        if selection.operation_id != policy.operation_id:
            raise _PolicyDenied("Selection does not match policy.")
        if not policy.authorization.default_deny:
            raise _PolicyDenied("Policy must be default-deny.")
        if user_context.get("tenant_id") != self._config.tenant_id:
            raise _PolicyDenied("Tenant identity is missing or mismatched.")
        user_id = user_context.get("user_id")
        if not isinstance(user_id, str) or not user_id.strip():
            raise _PolicyDenied("Authenticated user identity is required.")
        roles = user_context.get("roles")
        if not isinstance(roles, (list, set, frozenset)) or not all(isinstance(role, str) for role in roles):
            raise _PolicyDenied("Authenticated roles are invalid.")
        if policy.operation_id not in _OPERATION_CONTRACTS:
            raise _PolicyDenied("Operation is not supported.")
        if policy.steps and not knowledge:
            raise _PolicyDenied("Policy knowledge is missing.")

        chapter, skill_name, step_contract, dataset_contract = _OPERATION_CONTRACTS[policy.operation_id]
        actual_steps = tuple((step.toolkit, step.method, step.result_binding) for step in policy.steps)
        if (
            policy.chapter != chapter
            or policy.skill_names != [skill_name]
            or actual_steps != step_contract
            or tuple(policy.dataset_names) != dataset_contract
            or len(policy.steps) > 3
        ):
            raise _PolicyDenied("Policy does not match its operation contract.")

        arguments = selection.arguments.model_dump(mode="json", exclude_none=True)
        supplied = frozenset(arguments)
        required = _ARGUMENT_CONTRACTS[policy.operation_id]
        allowed = required | _OPTIONAL_ARGUMENTS.get(policy.operation_id, frozenset())
        if not required <= supplied or not supplied <= allowed:
            raise _PolicyDenied("Operation arguments are missing or not allowed.")
        if "department" in arguments and not arguments["department"].strip():
            raise _PolicyDenied("Department must be non-empty.")
        if policy.chapter == "operations":
            if arguments["project"] not in policy.projects:
                raise _PolicyDenied("Jira project is outside policy scope.")
            start_date = selection.arguments.start_date
            end_date = selection.arguments.end_date
            if start_date is None or end_date is None or (end_date - start_date).days > 31:
                raise _PolicyDenied("Jira period must be at most 31 days.")
        elif policy.projects:
            raise _PolicyDenied("Non-Jira policy declares Jira projects.")

        for index, step in enumerate(policy.steps):
            self._validate_step(policy, step, index)
        return arguments

    @staticmethod
    def _execution_step(step: ToolCallSpec, arguments: dict[str, Any]) -> ToolCallSpec:
        """Omit absent optional labor dates so toolkit defaults remain ``None``."""
        if step.toolkit != "DemoWorkforceToolkit" or step.method != "labor_records":
            return step
        parameters = {
            name: value
            for name, value in step.parameters.items()
            if name not in {"start_date", "end_date"} or name in arguments
        }
        return step.model_copy(update={"parameters": parameters})

    def _validate_step(self, policy: CompanyPolicy, step: ToolCallSpec, index: int) -> None:
        """Require exact, static tool templates for the selected operation."""
        if step.credential_mode != "requesting_user" or step.empty_team_behavior != "fail":
            raise _PolicyDenied("Tool credentials or empty-result behavior are not allowed.")
        expected = self._expected_parameters(policy, index)
        if step.parameters != expected:
            raise _PolicyDenied("Tool parameters do not match the trusted template.")

    @staticmethod
    def _expected_parameters(policy: CompanyPolicy, index: int) -> dict[str, Any]:
        """Return the immutable parameter template for one supported step."""
        operation = policy.operation_id
        if operation in {"finance_monthly_summary", "finance_budget_variance"}:
            dataset = policy.dataset_names[index]
            return {
                "name": dataset,
                "sql": (
                    "SELECT period_start, currency, category, SUM(amount) AS amount "
                    f"FROM company_demo.{dataset} "
                    "WHERE period_start >= '{{ extras.arguments.start_date }}' "
                    "AND period_start <= '{{ extras.arguments.end_date }}' "
                    "GROUP BY period_start, currency, category "
                    "ORDER BY period_start, currency, category LIMIT 1000"
                ),
            }
        if operation == "employee_profile":
            return {"employee_id": "{{ extras.arguments.employee_id }}"}
        if operation == "employees_by_department":
            return {"department": "{{ extras.arguments.department }}"}
        if operation == "labor_records":
            return {
                "employee_id": "{{ extras.arguments.employee_id }}",
                "record_kind": "{{ extras.arguments.record_kind }}",
                "start_date": "{{ extras.arguments.start_date }}",
                "end_date": "{{ extras.arguments.end_date }}",
            }
        jql = (
            "project = '{{ extras.arguments.project }}' "
            "AND updated >= '{{ extras.arguments.start_date }}' "
            "AND updated <= '{{ extras.arguments.end_date }}'"
        )
        if operation == "jira_count_by_status":
            return {"jql": jql, "group_by": ["status"]}
        if operation in {"jira_search", "jira_search_aggregate"} and index == 0:
            parameters: dict[str, Any] = {
                "jql": f"{jql} ORDER BY updated DESC",
                "start_at": 0,
                "max_results": 100,
                "fields": "key,summary,status,updated",
            }
            if operation == "jira_search":
                parameters["summary_only"] = True
            else:
                parameters.update(
                    {
                        "store_as_dataframe": True,
                        "dataframe_name": "jira_{{ extras.request_id }}",
                        "summary_only": False,
                    }
                )
            return parameters
        if operation == "jira_search_aggregate" and index == 1:
            return {
                "dataframe_name": "jira_{{ extras.request_id }}",
                "group_by": ["status"],
                "aggregations": {"key": "count"},
                "sort_by": "key",
                "ascending": False,
            }
        raise _PolicyDenied("No trusted tool template exists for the step.")

    async def _authorization_context(
        self,
        policy: CompanyPolicy,
        arguments: dict[str, Any],
        user_context: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Map a labor principal to a graph employee only for authorization."""
        resolved_entities: dict[str, str] = {}
        authorization_context = dict(user_context)
        employee_id = arguments.get("employee_id")
        if employee_id is not None:
            resolved_entities["target_employee"] = f"employees/{employee_id}"
        if policy.chapter != "labor":
            return authorization_context, resolved_entities

        seed = await self._read_json_asset("company.seed.json")
        matches = [
            employee.get("_key")
            for employee in seed.get("employees", [])
            if employee.get("user_id") == user_context["user_id"]
        ]
        if len(matches) == 1 and isinstance(matches[0], str):
            authorization_context["user_id"] = f"employees/{matches[0]}"
        else:
            authorization_context["user_id"] = "unmapped-principal"
        return authorization_context, resolved_entities

    async def _load_skills(self, names: list[str]) -> dict[str, str]:
        """Load every named skill and retain its body for operational context."""
        loaded: dict[str, str] = {}
        for name in names:
            result = await self._skill_toolkit.load_skill(name)
            if result.status != "done" or not result.success or not isinstance(result.result, str) or not result.result:
                raise _ToolFailed("Required skill is unavailable.")
            loaded[name] = result.result
        return loaded

    async def _configure_tools(self, manager: ToolManager, policy: CompanyPolicy) -> None:
        """Create and register only request-local toolkits used by this policy."""
        methods_by_toolkit: dict[str, set[str]] = {}
        for step in policy.steps:
            methods_by_toolkit.setdefault(step.toolkit, set()).add(step.method)

        if "DatasetManager" in methods_by_toolkit:
            datasets = DatasetManager(generate_guide=False, expose_admin_tools=False)
            await configure_finance_datasets(datasets, self._config, self._assets_dir)
            self._register_tools(manager, datasets, "DatasetManager", methods_by_toolkit["DatasetManager"])

        if "DemoWorkforceToolkit" in methods_by_toolkit:
            fixture = await self._read_json_asset("workforce.fixture.json")
            workforce = DemoWorkforceToolkit(fixture)
            self._register_tools(
                manager,
                workforce,
                "DemoWorkforceToolkit",
                methods_by_toolkit["DemoWorkforceToolkit"],
            )

        if "JiraToolkit" in methods_by_toolkit:
            if self._config.mode != "connected":
                raise _ToolFailed("Jira is not connected in demo mode.")
            from parrot_tools.jiratoolkit import JiraToolkit

            jira = JiraToolkit(verify_credentials=False)
            jira.set_tool_manager(manager)
            self._register_tools(manager, jira, "JiraToolkit", methods_by_toolkit["JiraToolkit"])

    @staticmethod
    def _register_tools(manager: ToolManager, toolkit: Any, toolkit_name: str, methods: set[str]) -> None:
        """Register exact ``ToolkitClass.method`` aliases and nothing else."""
        tools = {getattr(tool, "_method_name", tool.name): tool for tool in toolkit.get_tools()}
        if not methods <= tools.keys():
            raise _ToolFailed("Required business tool is unavailable.")
        for method in sorted(methods):
            manager.add_tool(tools[method], name=f"{toolkit_name}.{method}")

    @staticmethod
    def _unwrap_tool_result(dispatched: dict[str, Any], binding: str) -> Any:
        """Unwrap the dispatcher's bound ToolResult and reject tool-level failures."""
        if set(dispatched) != {binding}:
            raise _ToolFailed("Tool result binding is invalid.")
        value = dispatched[binding]
        if hasattr(value, "model_dump"):
            payload = value.model_dump(mode="python")
            if not payload.get("success", True) or payload.get("status") in _TOOL_FAILURE_STATUSES:
                raise _ToolFailed("Business tool execution failed.")
            return payload.get("result")
        return value

    def _normalize_result(
        self,
        policy: CompanyPolicy,
        selection: CompanySelection,
        step: ToolCallSpec,
        result: Any,
    ) -> Any:
        """Validate completeness and attach stable source-specific provenance."""
        if step.toolkit == "DatasetManager":
            return self._normalize_finance(policy, selection, step, result)
        if step.toolkit == "DemoWorkforceToolkit":
            return self._normalize_workforce(policy, selection, step, result)
        return self._normalize_jira(policy, step, result)

    def _normalize_finance(
        self,
        policy: CompanyPolicy,
        selection: CompanySelection,
        step: ToolCallSpec,
        result: Any,
    ) -> dict[str, Any]:
        """Return exact Decimal totals grouped by period, currency, and source."""
        if not isinstance(result, dict) or result.get("complete") is not True:
            raise _ToolFailed("Finance result is incomplete.")
        dataset = step.parameters["name"]
        if result.get("dataset") != dataset or not isinstance(result.get("data"), list):
            raise _ToolFailed("Finance result source is invalid.")
        rows = result["data"]
        if len(rows) > policy.max_rows:
            raise _ToolFailed("Finance result exceeds the policy row limit.")
        start = selection.arguments.start_date
        end = selection.arguments.end_date
        grouped: dict[tuple[str, str, str], Decimal] = {}
        for row in rows:
            if not isinstance(row, dict):
                raise _ToolFailed("Finance result row is invalid.")
            period = str(row.get("period_start", ""))[:10]
            currency = row.get("currency")
            category = row.get("category")
            if (
                start is None
                or end is None
                or period < start.isoformat()
                or period > end.isoformat()
                or currency not in {"EUR", "USD"}
                or category not in {"revenue", "expense"}
            ):
                continue
            tenant_id = row.get("tenant_id")
            if tenant_id is not None and tenant_id != self._config.tenant_id:
                raise _ToolFailed("Finance result tenant is invalid.")
            try:
                amount = Decimal(str(row["amount"]))
            except (InvalidOperation, KeyError) as exc:
                raise _ToolFailed("Finance amount is invalid.") from exc
            if not amount.is_finite():
                raise _ToolFailed("Finance amount is invalid.")
            key = (period, str(currency), str(category))
            grouped[key] = grouped.get(key, Decimal("0.00")) + amount
        normalized_rows = [
            {
                "period_start": period,
                "currency": currency,
                "category": category,
                "amount": f"{amount:.2f}",
            }
            for (period, currency, category), amount in sorted(grouped.items())
        ]
        return {
            "dataset": dataset,
            "source": dataset,
            "synthetic": self._config.mode == "demo",
            "period": {"start": start.isoformat(), "end": end.isoformat()},
            "rows": normalized_rows,
        }

    @staticmethod
    def _normalize_workforce(
        policy: CompanyPolicy,
        selection: CompanySelection,
        step: ToolCallSpec,
        result: Any,
    ) -> Any:
        """Reject cross-employee, non-synthetic, or over-limit workforce output."""
        records = result if isinstance(result, list) else [result]
        if not records or len(records) > policy.max_rows or not all(isinstance(item, dict) for item in records):
            raise _ToolFailed("Workforce result is invalid.")
        target = selection.arguments.employee_id
        for item in records:
            if item.get("synthetic") is not True or item.get("source") != "demo_workforce":
                raise _ToolFailed("Workforce provenance is invalid.")
            item_employee = item.get("employee_id")
            if target is not None and item_employee is not None and item_employee != target:
                raise _ToolFailed("Workforce result crossed the employee boundary.")
            nested = item.get("records", [])
            if not isinstance(nested, list) or len(nested) > policy.max_rows:
                raise _ToolFailed("Workforce records exceed the policy limit.")
            if any(record.get("employee_id") != target for record in nested if isinstance(record, dict)):
                raise _ToolFailed("Workforce records crossed the employee boundary.")
        return result

    @staticmethod
    def _normalize_jira(policy: CompanyPolicy, step: ToolCallSpec, result: Any) -> Any:
        """Require complete bounded Jira envelopes before exposing their data."""
        if not isinstance(result, dict):
            raise _ToolFailed("Jira result is invalid.")
        if result.get("status") in {"error", "failed"} or result.get("error"):
            raise _ToolFailed("Jira operation failed.")
        data = result.get("data") if result.get("status") in {"ok", "empty"} else result
        if not isinstance(data, dict):
            raise _ToolFailed("Jira result data is invalid.")
        pagination = data.get("pagination")
        if step.method == "jira_search_issues":
            if not isinstance(pagination, dict):
                raise _ToolFailed("Jira search completeness is unknown.")
            returned = pagination.get("returned")
            total = pagination.get("total")
            if (
                pagination.get("has_more") is not False
                or isinstance(returned, bool)
                or not isinstance(returned, int)
                or returned != total
                or returned > policy.max_rows
            ):
                raise _ToolFailed("Jira search result is incomplete.")
        total_count = data.get("total_count")
        fetched_count = data.get("fetched_count")
        if step.method == "jira_count_issues" and (
            isinstance(total_count, bool)
            or not isinstance(total_count, int)
            or total_count != fetched_count
            or total_count > policy.max_rows
        ):
            raise _ToolFailed("Jira count result is incomplete.")
        return data

    async def _read_json_asset(self, relative_path: str) -> dict[str, Any]:
        """Read one committed JSON asset without escaping the asset root."""
        root = self._assets_dir.resolve()
        path = (root / relative_path).resolve()
        if root not in path.parents:
            raise _ToolFailed("Company asset path is invalid.")
        text = await asyncio.to_thread(path.read_text, encoding="utf-8")
        value = json.loads(text)
        if not isinstance(value, dict):
            raise _ToolFailed("Company asset is invalid.")
        return value

    @staticmethod
    def _sources(policy: CompanyPolicy, arguments: dict[str, Any]) -> list[str]:
        """Return stable source identifiers without combining incompatible data."""
        if policy.dataset_names:
            return list(policy.dataset_names)
        if policy.chapter in {"hr", "labor"}:
            return ["demo_workforce"]
        project = arguments.get("project")
        return [str(project)] if project is not None else []

    @staticmethod
    def _failure(
        policy: CompanyPolicy,
        state: str,
        error: str,
    ) -> CompanyExecution:
        """Build a sanitized terminal execution result."""
        return CompanyExecution(
            state=state,
            policy_id=policy.policy_id,
            revision=policy.revision,
            sources=[],
            result={},
            error=error,
        )

    @staticmethod
    def _auth_required(policy: CompanyPolicy, exc: Exception) -> CompanyExecution:
        """Expose only bounded OAuth presentation fields, never exception text."""
        prompt: dict[str, Any] = {
            "provider": str(getattr(exc, "provider", "unknown"))[:80],
            "tool_name": str(getattr(exc, "tool_name", "JiraToolkit"))[:120],
            "scopes": [str(scope)[:120] for scope in getattr(exc, "scopes", [])[:20]],
        }
        auth_url = getattr(exc, "auth_url", None)
        if isinstance(auth_url, str) and auth_url.startswith("https://") and "\n" not in auth_url:
            prompt["auth_url"] = auth_url[:2048]
        return CompanyExecution(
            state="auth_required",
            policy_id=policy.policy_id,
            revision=policy.revision,
            sources=[],
            result={},
            error="User authorization is required.",
            auth_prompt=prompt,
        )


__all__ = ["CompanyPolicyExecutor"]
