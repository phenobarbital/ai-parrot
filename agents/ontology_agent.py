"""Example company agent governed by its SQLite ontology."""

from __future__ import annotations

import asyncio
import json
import os
from contextvars import ContextVar
from datetime import date
from pathlib import Path
from typing import Any

from aiohttp import web

from parrot.bots.agent import BasicAgent
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.knowledge.ontology.cache import OntologyCache
from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.knowledge.ontology.mixin import OntologyRAGMixin
from parrot.knowledge.ontology.schema import ContextEnvelope, EnrichedContext, ResolvedIntent
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.registry import register_agent
from parrot.registry.capabilities.models import (
    CapabilityEntry,
    IntentRouterConfig,
    ResourceType,
    RouterCandidate,
    RoutingDecision,
    RoutingTrace,
    RoutingType,
)
from parrot.registry.capabilities.registry import CapabilityRegistry
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.tools import SkillFileToolkit
from parrot.tools.ambient_context import ambient_permission_context

from ontology_agent_support.bootstrap import bootstrap_company_graph
from ontology_agent_support.models import CompanyAgentConfig, CompanyArguments, CompanyPolicy, CompanySelection
from ontology_agent_support.policy import CompanyPolicyExecutor

_ASSETS_DIR = Path(__file__).with_name("ontology_agent")
_POLICY_FIELDS = frozenset(CompanyPolicy.model_fields)
_ARGUMENT_CONTRACTS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "finance_overview": (frozenset(), frozenset()),
    "finance_monthly_summary": (frozenset({"start_date", "end_date"}), frozenset()),
    "finance_budget_variance": (frozenset({"start_date", "end_date"}), frozenset()),
    "employee_profile": (frozenset({"employee_id"}), frozenset()),
    "employees_by_department": (frozenset({"department"}), frozenset()),
    "labor_records": (
        frozenset({"employee_id", "record_kind"}),
        frozenset({"start_date", "end_date"}),
    ),
    "jira_search": (frozenset({"project", "start_date", "end_date"}), frozenset()),
    "jira_count_by_status": (frozenset({"project", "start_date", "end_date"}), frozenset()),
    "jira_search_aggregate": (frozenset({"project", "start_date", "end_date"}), frozenset()),
}
_PERIOD_ARGUMENTS = frozenset({"start_date", "end_date"})
_ARGUMENT_HINTS = {
    "employee_id": "an employee id such as E001",
    "department": "a department name",
    "start_date": "the first day of the period",
    "end_date": "the last day of the period",
    "project": "a Jira project key",
    "record_kind": "one of contracts, time_entries, leave_balances, absences",
}
_OPERATION_DESCRIPTIONS = {
    "finance_overview": "what the finance chapter covers and how to read its figures; needs no period",
    "finance_monthly_summary": "actual revenue and expenses per currency for a period",
    "finance_budget_variance": "actual figures compared against the budget for a period",
    "employee_profile": "the public profile of one employee (name, department, role), looked up by employee id",
    "employees_by_department": "the employees of one department",
    "labor_records": "contracts, time entries, leave balances or absences of one employee (record_kind)",
    "jira_search": "lists the Jira issues of a project in a period",
    "jira_count_by_status": "only counts the Jira issues of a project per status in a period, without listing them",
    "jira_search_aggregate": "searches the Jira issues of a project in a period and then aggregates them (for example by status); use it when the query asks to search or list AND aggregate",
}
_OPERATION_EXAMPLES = {
    "finance_overview": "What does the finance chapter cover?",
    "finance_monthly_summary": "Summarize the finances of January 2026.",
    "finance_budget_variance": "Compare actuals against the budget for February 2026.",
    "employee_profile": "Show the profile of employee E002.",
    "employees_by_department": "List the employees of the Finance department.",
    "labor_records": "Show the contracts of E001 for 2026.",
    "jira_search": "List the Jira issues of project DEMO in January 2026.",
    "jira_count_by_status": "How many Jira issues per status did project DEMO have in January 2026?",
    "jira_search_aggregate": "Search the Jira issues of project OPS in January 2026 and aggregate them by status.",
}
_CHAPTER_DESCRIPTIONS = {
    "finance": "Read-only finance summaries and budget comparisons by period and currency.",
    "hr": "Fictional employee directory lookups.",
    "labor": "Self-service or HR-authorized fictional labor records.",
    "operations": "Bounded read-only Jira searches and aggregations.",
}

_GOVERNED_OUTCOME_RULES = """Governed company operations:
- <knowledge_context> holds the result of exactly one authorized company operation, or the reason none ran. It is the only source of company facts.
- "Access denied: ..." means the user is not authorized for that request: say so, give no data, do not guess it.
- "[Source: company-capabilities]" lists the operations this user may run and ran none: it answers "what can you do" or a greeting. Describe them in plain language grouped by chapter, say what each one needs, give each operation's example question in the user's language, and do not present it as an error.
- "[Source: company-identity]" is the authenticated user's own identity as the host provided it and ran no operation: answer "who am I" with the name, employee id, department, login, roles and the chapters they can use. It is not an error; when it has no employee record, say the login is not linked to a company employee.
- "Ambiguous reference ..." means no operation ran because the request was incomplete, not that the user did something wrong: never answer with only that fact. Help the user finish the request: say in plain words what is missing or not accepted for the closest operation, show its example question, then offer the other operations this user may run with one example question each, grouped by chapter. Give the examples in the user's language, keeping ids, project keys and dates as written. Relative periods such as "this year" are understood, so never ask to restate one.
- "Authorization required for ..." means the user must authenticate first: relay the link exactly.
- An unavailability or error message means the company source is unavailable now: say so, never answer from memory.
- Quote amounts, currencies, dates and ids exactly as given; never merge currencies.
- Never state or infer identity, roles or authorization rules beyond what the context says."""


@register_agent(name="ontology-agent")
class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):
    """SQLite company example whose business calls are governed by graph policy."""

    extra_rag_rules: str = _GOVERNED_OUTCOME_RULES

    def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs: Any) -> None:
        """Configure inert services; the prompt comes from the PromptBuilder ``rag`` preset."""
        config = company_config or CompanyAgentConfig(
            graph_root=Path(os.environ.get("COMPANY_ONTOLOGY_ROOT", "artifacts/ontology-agent")),
            tenant_id=os.environ.get("COMPANY_ONTOLOGY_TENANT", "demo-company"),
            mode=os.environ.get("COMPANY_AGENT_MODE", "demo"),
            llm=os.environ.get("COMPANY_AGENT_LLM", "google:gemini-4-hydrogen"),
            demo_principals=os.environ.get("COMPANY_DEMO_PRINCIPALS"),
        )
        kwargs["use_tools"] = False
        kwargs["cache"] = OntologyCache(redis_client=None)
        kwargs["llm_client"] = None
        kwargs["vector_store"] = None
        kwargs["from_database"] = False
        kwargs.setdefault("llm", config.llm)
        kwargs.setdefault("name", "Company Ontology Agent")
        if kwargs.get("system_prompt") is None:
            # FEAT-1003: the rag preset renders identity, <knowledge_scope> and <rag_policy>, so the routed
            # governed result lands in <knowledge_context>. A caller-supplied system_prompt keeps the legacy path.
            kwargs.setdefault("prompt_preset", "rag")
        kwargs.setdefault(
            "role",
            "the governed assistant for the demo company's finance, HR directory, labor records and Jira operations",
        )
        kwargs.setdefault(
            "goal",
            "Answer company questions only from the governed operation result provided for each request.",
        )
        kwargs.setdefault(
            "capabilities",
            "\n".join(f"- {chapter}: {description}" for chapter, description in _CHAPTER_DESCRIPTIONS.items()),
        )
        super().__init__(**kwargs)
        self._company_config = config
        self._tenant_id = config.tenant_id
        self._company_context: ContextVar[dict[str, Any] | None] = ContextVar(
            f"company_ontology_context_{id(self)}",
            default=None,
        )
        self._company_tenant_context: Any = None
        self._company_skill_registry: SkillFileRegistry | None = None
        self._company_skill_toolkit: SkillFileToolkit | None = None
        self._company_executor: CompanyPolicyExecutor | None = None
        self._company_configured = False
        self._demo_identities: dict[str, dict[str, Any]] = {}
        self._company_employees: dict[str, dict[str, Any]] = {}
        self.enable_tools = False
        self.auto_tool_detection = False

    async def configure(self, app: web.Application | None = None) -> None:
        """Configure the bot, seed the ready graph, load internal skills, and activate routing."""
        await super().configure(app)
        if self._company_configured:
            return

        manager = TenantOntologyManager(
            ontology_dir=_ASSETS_DIR,
            base_file="company.ontology.yaml",
            domains_dir="__no_domains__",
            clients_dir="__no_clients__",
        )
        tenant_context = manager.resolve(self._company_config.tenant_id)
        graph_store = create_ontology_graph_store("sqlite", root=self._company_config.graph_root)
        await bootstrap_company_graph(
            graph_store,
            tenant_context,
            _ASSETS_DIR,
            recreate_stale=self._company_config.mode == "demo",
        )
        self._company_employees = await asyncio.to_thread(self._load_company_employees)
        self._demo_identities = self._resolve_demo_identities()

        skill_registry = SkillFileRegistry(_ASSETS_DIR / "skills")
        await skill_registry.load()
        if skill_registry.rejects:
            raise ValueError("Company skills could not be loaded.")
        skill_toolkit = SkillFileToolkit(skill_registry, learned_dir=None)

        capability_registry = CapabilityRegistry()
        for chapter, description in _CHAPTER_DESCRIPTIONS.items():
            capability_registry.register(
                CapabilityEntry(
                    name=f"company-{chapter}",
                    description=description,
                    resource_type=ResourceType.GRAPH_NODE,
                    metadata={"chapter": chapter, "tenant_id": self._company_config.tenant_id},
                )
            )

        self._ont_tenant_manager = manager
        self._ont_graph_store = graph_store
        self._ont_vector_store = None
        self._ont_cache = OntologyCache(redis_client=None)
        self._ont_llm_client = None
        self._ont_tool_manager = None
        self._company_tenant_context = tenant_context
        self._company_skill_registry = skill_registry
        self._company_skill_toolkit = skill_toolkit
        self._company_executor = CompanyPolicyExecutor(
            self._company_config,
            graph_store,
            skill_toolkit,
            _ASSETS_DIR,
        )
        self.configure_router(
            IntentRouterConfig(
                confidence_threshold=0.1,
                hitl_threshold=0.0,
                exhaustive_mode=False,
                max_cascades=1,
            ),
            capability_registry,
        )
        self._company_configured = True

    @staticmethod
    def _load_company_employees() -> dict[str, dict[str, Any]]:
        """Read the committed seed employees keyed by their ``user_id``."""
        seed = json.loads((_ASSETS_DIR / "company.seed.json").read_text(encoding="utf-8"))
        return {
            employee["user_id"]: {
                "employee_id": employee["_key"],
                "user_id": employee["user_id"],
                "name": employee["name"],
                "department": employee["department"],
                "roles": sorted(set(employee["roles"])),
            }
            for employee in seed.get("employees", [])
        }

    def _resolve_demo_identities(self) -> dict[str, dict[str, Any]]:
        """Resolve the configured demo principals against the seed employees.

        Returns:
            For each mapped host user id, the seed employee's ``user_id`` and sorted
            ``roles``; empty when no demo principal is configured.

        Raises:
            ValueError: If a configured demo principal is not a seed employee.
        """
        by_reference: dict[str, dict[str, Any]] = {}
        for employee in self._company_employees.values():
            by_reference[employee["employee_id"]] = employee
            by_reference[employee["user_id"]] = employee
        identities: dict[str, dict[str, Any]] = {}
        for host_user_id, principal in self._company_config.demo_principals.items():
            employee = by_reference.get(principal)
            if employee is None:
                raise ValueError("COMPANY_DEMO_PRINCIPALS names an employee that is not in the company seed.")
            identities[host_user_id] = {"user_id": employee["user_id"], "roles": list(employee["roles"])}
            self.logger.warning(
                "Demo identity mapping is active: HTTP user %s acts as %s (%s)",
                host_user_id,
                employee["user_id"],
                ", ".join(employee["roles"]),
            )
        return identities

    def _caller_identity(self, principal: dict[str, Any]) -> dict[str, Any]:
        """Describe the authenticated caller from host-provided facts only.

        Args:
            principal: The projection returned by ``_get_permission_context()``.

        Returns:
            Roles and tenant, the caller's seed employee record when one matches the
            principal, and the host login (user id, username, email) when the bound
            permission context carries it.
        """
        identity: dict[str, Any] = {"tenant": principal["tenant_id"], "roles": list(principal["roles"])}
        employee = self._company_employees.get(principal["user_id"])
        if employee is not None:
            identity.update(
                employee_id=employee["employee_id"], name=employee["name"], department=employee["department"]
            )
        session = getattr(ambient_permission_context(), "session", None)
        if session is not None:
            metadata = getattr(session, "metadata", None) or {}
            login = {
                "user_id": getattr(session, "user_id", None),
                "username": metadata.get("username"),
                "email": metadata.get("email"),
            }
            login = {name: value for name, value in login.items() if isinstance(value, str) and value}
            if login:
                identity["login"] = login
        return identity

    def _get_permission_context(self) -> dict[str, Any]:
        """Project only the authenticated ambient principal into ontology policy fields."""
        permission_context = ambient_permission_context()
        if permission_context is None:
            return {}
        session = getattr(permission_context, "session", None)
        if session is not None:
            user_id = getattr(session, "user_id", None)
            tenant_id = getattr(session, "tenant_id", None)
            roles = getattr(session, "roles", None)
            channel = getattr(permission_context, "channel", None)
        elif isinstance(permission_context, dict):
            user_id = permission_context.get("user_id")
            tenant_id = permission_context.get("tenant_id")
            roles = permission_context.get("roles")
            channel = permission_context.get("channel")
        else:
            return {}
        if not isinstance(user_id, str) or not user_id.strip() or not isinstance(tenant_id, str):
            return {}
        if not isinstance(roles, (list, tuple, set, frozenset)) or not all(isinstance(role, str) for role in roles):
            return {}
        demo_identity = self._demo_identities.get(user_id) if channel == "http" else None
        if demo_identity is not None:
            # Demo mode only: an authenticated HTTP session carries its host's tenant and roles,
            # which never match the fictional seed, so a mapped user acts as its seed employee.
            return {
                "user_id": demo_identity["user_id"],
                "tenant_id": self._company_config.tenant_id,
                "roles": list(demo_identity["roles"]),
                "channel": channel,
            }
        return {
            "user_id": user_id,
            "tenant_id": tenant_id,
            "roles": sorted(set(roles)),
            "channel": channel,
        }

    def _discover_strategies(self, prompt: str) -> list[RoutingType]:
        """Expose only the governed graph branch, regardless of attached bot services."""
        return [RoutingType.GRAPH_PAGEINDEX]

    def _fast_path(
        self,
        prompt: str,
        strategies: list[RoutingType],
        candidates: list[RouterCandidate],
    ) -> RoutingDecision:
        """Select the graph branch without a cascade or a free-LLM routing decision."""
        return RoutingDecision(
            routing_type=RoutingType.GRAPH_PAGEINDEX,
            confidence=1.0,
            reasoning="Company operations always use the governed ontology graph.",
            candidates=candidates,
            cascades=[],
        )

    async def ontology_process(
        self,
        query: str,
        user_context: dict[str, Any],
        tenant_id: str,
        domain: str | None = None,
    ) -> ContextEnvelope:
        """Validate ambient identity and a closed selection before running one graph pattern."""
        del user_context
        if not self._company_configured or self._company_tenant_context is None:
            return self._unavailable("Company ontology is not configured.")

        principal = self._get_permission_context()
        if not principal:
            return ContextEnvelope(state="denied", denial_reason="Authenticated identity is required.")
        if tenant_id != self._company_config.tenant_id or principal["tenant_id"] != self._company_config.tenant_id:
            return ContextEnvelope(state="denied", denial_reason="Tenant identity is missing or mismatched.")

        try:
            policies = await self._authorized_policies(principal)
        except Exception:
            self.logger.warning("Company operation catalog is unavailable", exc_info=True)
            return self._unavailable("Company operation catalog is unavailable.")
        if not policies:
            return ContextEnvelope(state="denied", denial_reason="No company operation is authorized.")

        caller = self._caller_identity(principal)
        selection = await self._select_operation(query, policies, caller)
        if selection is None:
            return self._clarification(query, policies)
        if selection.decision == "capabilities":
            return self._capabilities(policies)
        if selection.decision == "identity":
            return self._identity(caller, policies)
        if selection.decision == "clarification":
            return self._clarification(query, policies, note=selection.clarification)
        policy = policies.get(selection.operation_id or "")
        if policy is None:
            return self._clarification(query, policies)
        if not self._selection_arguments_complete(selection):
            return self._clarification(query, policies, selection=selection)

        pattern = self._company_tenant_context.ontology.traversal_patterns.get(policy.operation_id)
        triggers = list(getattr(pattern, "trigger_intents", []) or []) if pattern is not None else []
        if len(triggers) != 1 or not triggers[0].startswith("__company_op_") or not triggers[0].endswith("__"):
            return self._unavailable("Company operation is not configured.")

        context_token = self._company_context.set(
            {
                "selection": selection,
                "arguments": selection.arguments.model_dump(mode="json", exclude_none=True),
                "original_query": query,
                "principal": principal,
                "policy": policy,
            }
        )
        try:
            envelope = await super().ontology_process(
                triggers[0],
                user_context={},
                tenant_id=self._company_config.tenant_id,
                domain=domain,
            )
        except Exception:
            self.logger.warning("Company ontology execution failed", exc_info=True)
            return self._unavailable("Company operation is unavailable.")
        finally:
            self._company_context.reset(context_token)

        if envelope.state in {"disabled", "not_configured"}:
            return self._unavailable("Company ontology is unavailable.")
        if envelope.state == "ok" and (envelope.context is None or envelope.context.source.startswith("vector")):
            return self._unavailable("Company graph returned no governed result.")
        return envelope

    async def _run_graph_query(
        self,
        tenant_ctx: Any,
        intent: ResolvedIntent,
        pattern: Any,
        params: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Require the selected declared pattern and add its typed operation bind."""
        request = self._company_context.get()
        if request is None or pattern is None:
            raise ValueError("Company request context or traversal pattern is missing.")
        selection = request["selection"]
        if not isinstance(selection, CompanySelection) or intent.pattern != selection.operation_id:
            raise ValueError("Resolved ontology intent does not match the selected operation.")
        declared = tenant_ctx.ontology.traversal_patterns.get(selection.operation_id or "")
        if declared is None or declared != pattern:
            raise ValueError("Selected company traversal pattern is not declared.")
        bound_params = dict(params)
        if "operation_id" in bound_params and bound_params["operation_id"] != selection.operation_id:
            raise ValueError("Operation bind conflicts with the selected company operation.")
        bound_params["operation_id"] = selection.operation_id
        try:
            rows = await super()._run_graph_query(tenant_ctx, intent, pattern, bound_params)
        except Exception as exc:
            self.logger.warning("Company graph traversal failed: %s", type(exc).__name__)
            return [{"_company_graph_unavailable": True}]
        return rows or [{"_company_graph_unavailable": True}]

    async def _build_and_dispatch(
        self,
        *,
        query: str,
        intent: Any,
        pattern: Any,
        tenant_id: str,
        tenant_ctx: Any,
        merged_ctx: dict[str, Any],
        graph_result: list[dict[str, Any]],
        graph_source: str,
        cache_key: str,
    ) -> ContextEnvelope:
        """Validate one complete graph policy, execute it, and adapt its terminal result."""
        del query, pattern, tenant_ctx, merged_ctx, cache_key
        request = self._company_context.get()
        executor = self._company_executor
        if request is None or executor is None or tenant_id != self._company_config.tenant_id:
            return self._unavailable("Company execution context is unavailable.")
        if len(graph_result) != 1:
            return self._unavailable("Company policy resolution was not unique.")

        row = graph_result[0]
        selection = request["selection"]
        expected_policy = request["policy"]
        principal = request["principal"]
        if not isinstance(row, dict) or not isinstance(selection, CompanySelection):
            return self._unavailable("Company policy result is invalid.")
        if row.get("_company_graph_unavailable") is True:
            return self._unavailable("Company graph returned no governed result.")
        try:
            policy_value = row.get("policy")
            if not isinstance(policy_value, str):
                raise ValueError("policy document is missing")
            policy = CompanyPolicy.model_validate_json(policy_value)
            knowledge = self._decode_graph_document(row.get("knowledge"), "knowledge")
            skill = self._decode_graph_document(row.get("skill"), "skill")
            source = self._decode_optional_graph_document(row.get("source"), "source")
            self._validate_graph_policy(row, policy, expected_policy, selection, knowledge, skill, source)
        except (TypeError, ValueError):
            self.logger.warning("Company graph returned an invalid policy envelope", exc_info=True)
            return self._unavailable("Company policy graph is incomplete.")

        execution = await executor.execute(policy, selection, principal, [knowledge])
        if execution.state == "ok":
            metadata = {
                "tenant": tenant_id,
                "operation_id": policy.operation_id,
                "chapter": policy.chapter,
                "policy_id": execution.policy_id,
                "revision": execution.revision,
                "skills": list(policy.skill_names),
                "sources": list(execution.sources),
                "original_query": request["original_query"],
                "intent_source": getattr(intent, "source", None),
            }
            enriched = EnrichedContext(
                source=graph_source,
                graph_context=[knowledge],
                intent=intent,
                metadata=metadata,
            )
            return ContextEnvelope(state="ok", context=enriched, tool_result=execution.result)
        if execution.state == "denied":
            return ContextEnvelope(state="denied", denial_reason=execution.error or "Access denied.")
        if execution.state == "ambiguous":
            return ContextEnvelope(
                state="ambiguous",
                clarification={"mention": request["original_query"], "candidates": []},
            )
        if execution.state == "auth_required":
            return ContextEnvelope(state="auth_required", auth_prompt=execution.auth_prompt, error=execution.error)
        return ContextEnvelope(state="tool_failed", error=execution.error or "Company operation failed.")

    async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str:
        """Return a terminal availability message without facts or alternate retrieval instructions."""
        del prompt, trace
        return "Company information is unavailable; no business operation was executed."

    async def shutdown(self, **kwargs: Any) -> None:
        """Release internal toolkit state and delegate the bot shutdown lifecycle."""
        if self._company_skill_toolkit is not None:
            await self._company_skill_toolkit.cleanup()
        self._company_executor = None
        self._company_skill_toolkit = None
        self._company_skill_registry = None
        self._company_configured = False
        self._router_active = False
        await super().shutdown(**kwargs)

    @staticmethod
    def _is_ontology_enabled() -> bool:
        """Enable the self-contained example independently of the global feature flag."""
        return True

    async def _authorized_policies(self, principal: dict[str, Any]) -> dict[str, CompanyPolicy]:
        """Read policy metadata only and return operations the principal may plausibly request."""
        rows = await self._ont_graph_store.get_all_nodes(self._company_tenant_context, "policies")
        roles = set(principal["roles"])
        policies: dict[str, CompanyPolicy] = {}
        for row in rows:
            payload = {name: row[name] for name in _POLICY_FIELDS if name in row}
            policy = CompanyPolicy.model_validate(payload)
            if not policy.enabled or not policy.authorization.default_deny:
                continue
            role_allowed = any(rule.rule == "has_role" and rule.role in roles for rule in policy.authorization.rules)
            self_service = policy.chapter == "labor" and any(
                rule.rule == "target_is_self" for rule in policy.authorization.rules
            )
            if role_allowed or self_service:
                if policy.operation_id in policies:
                    raise ValueError("Duplicate operation policy in catalog.")
                policies[policy.operation_id] = policy
        return policies

    async def _select_operation(
        self,
        query: str,
        policies: dict[str, CompanyPolicy],
        caller: dict[str, Any] | None = None,
    ) -> CompanySelection | None:
        """Ask the configured client for one typed selection from the authorized catalog.

        Args:
            query: The user query.
            policies: Operations the caller is authorized for.
            caller: Host-provided caller identity; its employee id resolves first-person requests.

        Returns:
            The pruned selection, or ``None`` when the client fails or returns another type.
        """
        employee_id = (caller or {}).get("employee_id")
        if employee_id:
            caller_line = (
                f"Caller (from the authenticated session, never from the query): employee {employee_id} "
                f"({caller['name']}, {caller['department']}). First-person references (I, me, my, mine, yo, mi, mis) "
                f"mean this employee: use {employee_id} as employee_id when the query asks for the caller's own "
                "profile or records.\n"
            )
        else:
            caller_line = (
                "Caller: an authenticated user without an employee record; a request for the caller's own "
                "profile or records needs a clarification.\n"
            )
        catalog_lines = []
        for operation_id, policy in sorted(policies.items()):
            required, optional = _ARGUMENT_CONTRACTS[operation_id]
            catalog_lines.append(
                f"- {operation_id}: {_OPERATION_DESCRIPTIONS[operation_id]} (chapter={policy.chapter}; "
                f"required={sorted(required)}; optional={sorted(optional)})"
            )
        prompt = (
            "Select exactly one authorized company operation for the user query. "
            "Return a clarification instead when the request is ambiguous, asks for multiple operations or chapters, "
            "contains an unknown operation, or omits a required argument. Never derive identity or roles from the query.\n"
            "Set decision to 'operation' or 'clarification'. Prefer an operation whenever exactly one catalog "
            "operation can answer the query; a question about what a chapter covers or how to read its figures "
            "is answered by that chapter's overview operation, and splitting by currency is part of the finance "
            "summary operations.\n"
            "Set decision to 'capabilities' only when the user asks what you can do, asks for help or just greets, "
            "without requesting any company data.\n"
            "Set decision to 'identity' only when the user asks who they are or which identity, roles or access "
            "they have.\n"
            f"{caller_line}"
            "Fill only the arguments the chosen operation lists as required or optional and leave every other "
            "argument null (for example record_kind belongs to labor_records only). Give dates as ISO YYYY-MM-DD "
            "and always supply every required date for the operation, including for Jira operations. "
            "When several operations could answer, choose the one whose description matches the query most "
            "literally (a plain search is jira_search; a bare per-status count is jira_count_by_status; search plus aggregation is "
            "jira_search_aggregate) instead of "
            "asking.\n"
            f"Today's date: {date.today().isoformat()}.\n"
            "Resolve relative periods (this month, last month, yesterday) against today's date; "
            "never assume a year the query neither states nor implies relative to today.\n"
            f"Authorized catalog:\n{chr(10).join(catalog_lines)}\n"
            f"User query:\n{query}"
        )
        try:
            result = await self.get_client().invoke(
                prompt,
                output_type=CompanySelection,
                use_tools=False,
            )
        except Exception:
            self.logger.warning("Company operation selection failed", exc_info=True)
            return None
        output = getattr(result, "output", None)
        if not isinstance(output, CompanySelection):
            return None
        self.logger.debug("Company selection (before pruning): %s", output.model_dump_json())
        return self._prune_undeclared_arguments(output)

    def _prune_undeclared_arguments(self, selection: CompanySelection) -> CompanySelection:
        """Drop force-filled filler arguments the chosen operation does not declare.

        The structured-output schema makes the model fill unrelated fields (``record_kind``, ``project``,
        ``department``, ``employee_id``). Those are discarded. A period (``start_date``/``end_date``) the
        operation does not declare is the user stating a constraint the operation cannot honour: it is kept,
        so the strict completeness check fails and the user gets a clarification instead of a wrong answer.
        """
        contract = _ARGUMENT_CONTRACTS.get(selection.operation_id or "")
        if contract is None:
            return selection
        declared = contract[0] | contract[1]
        supplied = selection.arguments.model_dump(exclude_none=True)
        kept = {name: value for name, value in supplied.items() if name in declared or name in _PERIOD_ARGUMENTS}
        pruned = sorted(set(supplied) - set(kept))
        if pruned:
            self.logger.info("Company selection: pruned undeclared arguments %s for %s", pruned, selection.operation_id)
        return selection.model_copy(update={"arguments": CompanyArguments.model_validate(kept)})

    @staticmethod
    def _selection_arguments_complete(selection: CompanySelection) -> bool:
        """Require exactly the declared argument set before any graph traversal or source call."""
        operation_id = selection.operation_id
        if operation_id not in _ARGUMENT_CONTRACTS:
            return False
        supplied = frozenset(selection.arguments.model_dump(mode="json", exclude_none=True))
        required, optional = _ARGUMENT_CONTRACTS[operation_id]
        return required <= supplied <= required | optional

    @staticmethod
    def _decode_graph_document(value: Any, label: str) -> dict[str, Any]:
        """Decode one required JSON object returned by the declared SQLite pattern."""
        if not isinstance(value, str):
            raise ValueError(f"{label} document is missing")
        decoded = json.loads(value)
        if not isinstance(decoded, dict):
            raise ValueError(f"{label} document is invalid")
        return decoded

    @classmethod
    def _decode_optional_graph_document(cls, value: Any, label: str) -> dict[str, Any] | None:
        """Decode an optional JSON object returned by the declared SQLite pattern."""
        if value is None:
            return None
        return cls._decode_graph_document(value, label)

    @staticmethod
    def _validate_graph_policy(
        row: dict[str, Any],
        policy: CompanyPolicy,
        expected_policy: CompanyPolicy,
        selection: CompanySelection,
        knowledge: dict[str, Any],
        skill: dict[str, Any],
        source: dict[str, Any] | None,
    ) -> None:
        """Cross-check graph row, persisted references, and the request-local selection."""
        if (
            row.get("policy_id") != policy.policy_id
            or row.get("revision") != policy.revision
            or policy.policy_id != expected_policy.policy_id
            or policy.revision != expected_policy.revision
            or policy.operation_id != selection.operation_id
        ):
            raise ValueError("policy identity or revision mismatch")
        if len(policy.knowledge_ids) != 1 or knowledge.get("_key") != policy.knowledge_ids[0]:
            raise ValueError("knowledge reference mismatch")
        if not all(isinstance(knowledge.get(field), str) and knowledge[field] for field in ("title", "body", "source")):
            raise ValueError("knowledge document is incomplete")
        if (
            len(policy.skill_names) != 1
            or skill.get("_key") != policy.skill_names[0]
            or skill.get("name") != policy.skill_names[0]
        ):
            raise ValueError("skill reference mismatch")
        source_required = bool(policy.dataset_names or policy.projects or policy.chapter in {"hr", "labor"})
        if source_required and source is None:
            raise ValueError("source reference is missing")
        if not source_required and source is not None:
            raise ValueError("unexpected source reference")
        if source is not None:
            source_key = source.get("_key")
            if policy.dataset_names and source_key != "finance-datasets":
                raise ValueError("finance source reference mismatch")
            if policy.projects and source_key != "jira":
                raise ValueError("Jira source reference mismatch")
            if policy.chapter in {"hr", "labor"} and source_key != "demo-workforce":
                raise ValueError("workforce source reference mismatch")

    @staticmethod
    def _clarification(
        query: str,
        policies: dict[str, CompanyPolicy],
        *,
        selection: CompanySelection | None = None,
        note: str | None = None,
    ) -> ContextEnvelope:
        """Build a bounded clarification envelope without executing a business source.

        Args:
            query: The user query that could not be resolved.
            policies: Operations the caller is authorized for.
            selection: An authorized operation whose arguments are incomplete or not accepted.
            note: The selector's own reason for asking, when it returned a clarification.

        Returns:
            An ``ambiguous`` envelope naming the offered operations and, when known, the
            closest operation with its missing and unsupported arguments.
        """
        clarification: dict[str, Any] = {
            "mention": query,
            "candidates": [{"name": operation_id} for operation_id in sorted(policies)],
        }
        if selection is not None and selection.operation_id in _ARGUMENT_CONTRACTS:
            required, optional = _ARGUMENT_CONTRACTS[selection.operation_id]
            supplied = frozenset(selection.arguments.model_dump(mode="json", exclude_none=True))
            clarification["operation"] = selection.operation_id
            clarification["missing"] = sorted(required - supplied)
            clarification["unsupported"] = sorted(supplied - required - optional)
        if note:
            clarification["note"] = note
        return ContextEnvelope(state="ambiguous", clarification=clarification)

    @staticmethod
    def _format_non_ok_envelope(envelope: ContextEnvelope) -> str:
        """Render a clarification with every offered operation and what the closest one lacks.

        The inherited formatter lists five candidates and no reason, which hides operations
        and leaves the user guessing; every other state keeps the inherited rendering.
        """
        if envelope.state != "ambiguous":
            return IntentRouterMixin._format_non_ok_envelope(envelope)
        clarification = envelope.clarification or {}
        parts = [f"Ambiguous reference '{clarification.get('mention', '')}'. No operation ran."]
        operation = clarification.get("operation")
        if operation:
            parts.append(f"Closest operation: {operation} ({_OPERATION_DESCRIPTIONS[operation]}).")
            missing = clarification.get("missing") or []
            if missing:
                needs = "; ".join(f"{name} ({_ARGUMENT_HINTS[name]})" for name in missing)
                parts.append(f"It still needs: {needs}.")
            unsupported = clarification.get("unsupported") or []
            if unsupported:
                parts.append(f"It does not accept: {', '.join(unsupported)}.")
            parts.append(f'Example question for it: "{_OPERATION_EXAMPLES[operation]}"')
        if clarification.get("note"):
            parts.append(f"Selector note: {clarification['note']}")
        offered = [candidate["name"] for candidate in clarification.get("candidates", [])]
        if offered:
            described = "; ".join(
                f'{name} ({_OPERATION_DESCRIPTIONS.get(name, name)}; example: "{_OPERATION_EXAMPLES.get(name, "")}")'
                for name in offered
            )
            parts.append(f"Operations this user may run: {described}.")
        return " ".join(parts)

    @staticmethod
    def _capabilities(policies: dict[str, CompanyPolicy]) -> ContextEnvelope:
        """List the caller's authorized operations without executing a business source."""
        operations = []
        for operation_id, policy in sorted(policies.items()):
            required, optional = _ARGUMENT_CONTRACTS[operation_id]
            operations.append(
                {
                    "chapter": policy.chapter,
                    "operation": operation_id,
                    "description": _OPERATION_DESCRIPTIONS[operation_id],
                    "needs": sorted(required),
                    "optional": sorted(optional),
                    "example": _OPERATION_EXAMPLES[operation_id],
                }
            )
        return ContextEnvelope(
            state="ok",
            context=EnrichedContext(source="company-capabilities", graph_context=operations),
        )

    @staticmethod
    def _identity(caller: dict[str, Any], policies: dict[str, CompanyPolicy]) -> ContextEnvelope:
        """Return the caller's own host-provided identity without executing a business source."""
        identity = {
            **caller,
            "chapters": sorted({policy.chapter for policy in policies.values()}),
            "operations": sorted(policies),
        }
        return ContextEnvelope(
            state="ok",
            context=EnrichedContext(source="company-identity", graph_context=[identity]),
        )

    @staticmethod
    def _unavailable(message: str) -> ContextEnvelope:
        """Build a terminal failure envelope that cannot trigger PageIndex or vector fallback."""
        return ContextEnvelope(state="tool_failed", error=message)
