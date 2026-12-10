"""Example company agent governed by its SQLite ontology with file-based identity and ontology-scoped tools."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncGenerator
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from aiohttp import web

from parrot.bots.agent import BasicAgent
from parrot.bots.base import RequestToolPreparation
from parrot.bots.mixins import IdentityMixin
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.knowledge.ontology.cache import OntologyCache
from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.knowledge.ontology.mixin import OntologyRAGMixin
from parrot.knowledge.ontology.schema import ContextEnvelope, EnrichedContext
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
from ontology_agent_support.models import CompanyAgentConfig, CompanyPolicy
from ontology_agent_support.tools import OntologyToolBundle, build_ontology_tools

_POLICY_FIELDS = frozenset(CompanyPolicy.model_fields)
_CHAPTER_DESCRIPTIONS = {
    "finance": "Read-only finance summaries and budget comparisons by period and currency.",
    "hr": "Fictional employee directory lookups.",
    "labor": "Self-service or HR-authorized fictional labor records.",
    "operations": "Bounded read-only Jira searches and aggregations.",
}
_OPERATION_DESCRIPTIONS = {
    "finance_overview": "what the finance chapter covers and how to read its figures; needs no period",
    "finance_monthly_summary": "actual revenue and expenses per currency for a period",
    "finance_budget_variance": "actual figures compared against the budget for a period",
    "employee_profile": "the public profile of one employee (name, department, role), looked up by employee id",
    "employees_by_department": "the employees of one department",
    "labor_records": "contracts, time entries, leave balances or absences of one employee (record_kind)",
    "jira_search": "lists the Jira issues of a project in a period",
    "jira_count_by_status": "counts the Jira issues of a project per status in a period",
    "jira_search_aggregate": "searches the Jira issues of a project in a period and aggregates them by status",
}


@dataclass
class _OntologyTurnState:
    """Per-request holder for ontology-authorized tools materialized during one turn."""

    bundle: OntologyToolBundle | None = None


class _OntologyTurnScope:
    """Explicit async context manager binding and cleaning up one turn's ontology tools."""

    def __init__(self, scope_var: ContextVar[_OntologyTurnState | None]) -> None:
        """Bind to the agent's per-instance turn ContextVar."""
        self._scope_var = scope_var
        self._state: _OntologyTurnState | None = None
        self._token: Token[_OntologyTurnState | None] | None = None

    async def __aenter__(self) -> _OntologyTurnState:
        """Install a fresh per-turn state in the active async context."""
        self._state = _OntologyTurnState()
        self._token = self._scope_var.set(self._state)
        return self._state

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        """Reset the ContextVar and always release request-local toolkits."""
        del exc_type, exc, tb
        if self._token is not None:
            self._scope_var.reset(self._token)
            self._token = None
        if self._state is not None and self._state.bundle is not None:
            await self._state.bundle.cleanup()
            self._state.bundle = None


@register_agent(name="ontology-agent")
class CompanyOntologyAgent(IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent):
    """SQLite company example whose identity lives in ``identity/`` and whose tools are governed by ontology."""

    agent_id: str = "ontology_agent"
    enable_identity: bool = True

    def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs: Any) -> None:
        """Configure inert services; identity loads from ``identity/*.md`` and tools are scoped per request."""
        config = company_config or CompanyAgentConfig(
            graph_root=Path(os.environ.get("COMPANY_ONTOLOGY_ROOT", "artifacts/ontology-agent")),
            tenant_id=os.environ.get("COMPANY_ONTOLOGY_TENANT", "demo-company"),
            mode=os.environ.get("COMPANY_AGENT_MODE", "demo"),
            llm=os.environ.get("COMPANY_AGENT_LLM", "google:gemini-4-hydrogen"),
            demo_principals=os.environ.get("COMPANY_DEMO_PRINCIPALS"),
        )
        use_tools = bool(kwargs.setdefault("use_tools", True))
        kwargs["cache"] = OntologyCache(redis_client=None)
        kwargs["llm_client"] = None
        kwargs["vector_store"] = None
        kwargs["from_database"] = False
        kwargs.setdefault("llm", config.llm)
        kwargs.setdefault("name", "Company Ontology Agent")
        super().__init__(**kwargs)
        self._company_config = config
        self._tenant_id = config.tenant_id
        self._turn_tool_scope: ContextVar[_OntologyTurnState | None] = ContextVar(
            f"company_ontology_turn_{id(self)}",
            default=None,
        )
        self._company_tenant_context: Any = None
        self._company_skill_registry: SkillFileRegistry | None = None
        self._company_skill_toolkit: SkillFileToolkit | None = None
        self._company_configured = False
        self._demo_identities: dict[str, dict[str, Any]] = {}
        self._company_employees: dict[str, dict[str, Any]] = {}
        self.enable_tools = use_tools
        self.auto_tool_detection = use_tools

    def _get_default_tools(self, tools: list[Any] | None, *, use_tools: bool = True) -> list[Any]:
        """Keep global ``tool_manager`` free of default tools; business tools are materialized per ontology turn."""
        del use_tools
        return list(tools) if tools else []

    async def configure(self, app: web.Application | None = None) -> None:
        """Configure the bot, identity layers, SQLite ontology graph, skills, and intent router."""
        await super().configure(app)
        if self._company_configured:
            return

        await self._configure_identity()

        assets_dir = self.assets_dir
        manager = TenantOntologyManager(
            ontology_dir=assets_dir,
            base_file="company.ontology.yaml",
            domains_dir="__no_domains__",
            clients_dir="__no_clients__",
        )
        tenant_context = manager.resolve(self._company_config.tenant_id)
        graph_store = create_ontology_graph_store("sqlite", root=self._company_config.graph_root)
        await bootstrap_company_graph(
            graph_store,
            tenant_context,
            assets_dir,
            recreate_stale=self._company_config.mode == "demo",
        )
        self._company_employees = await asyncio.to_thread(self._load_company_employees)
        self._demo_identities = self._resolve_demo_identities()

        skill_registry = SkillFileRegistry(self.skills_dir)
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
        self._ont_tool_manager = self.tool_manager
        self._company_tenant_context = tenant_context
        self._company_skill_registry = skill_registry
        self._company_skill_toolkit = skill_toolkit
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

    def _ontology_turn_scope(self) -> _OntologyTurnScope:
        """Return an async context manager that binds and cleans up request-local ontology tools."""
        return _OntologyTurnScope(self._turn_tool_scope)

    async def ask(self, *args: Any, **kwargs: Any) -> Any:
        """Run one turn with ontology-scoped tools bound and released on exit."""
        async with self._ontology_turn_scope():
            return await super().ask(*args, **kwargs)

    async def conversation(self, *args: Any, **kwargs: Any) -> Any:
        """Run one conversation turn with ontology-scoped tools bound and released on exit."""
        async with self._ontology_turn_scope():
            return await super().conversation(*args, **kwargs)

    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:
        """Stream one turn with ontology-scoped tools bound and released on exit."""
        async with self._ontology_turn_scope():
            async for chunk in super().ask_stream(*args, **kwargs):
                yield chunk

    async def execute_llm_call(self, client: Any, method: str = "ask", **llm_kwargs: Any) -> Any:
        """Attach ontology-authorized request tools to ``ask()`` calls and disable tools when none are authorized."""
        turn_state = self._turn_tool_scope.get()
        if turn_state is not None:
            tools = list(turn_state.bundle.tools) if turn_state.bundle is not None else []
            allow_tools = bool(self.enable_tools and llm_kwargs.get("use_tools", True) and tools)
            llm_kwargs["use_tools"] = allow_tools
            llm_kwargs["tools"] = tools if allow_tools else []
        return await super().execute_llm_call(client, method, **llm_kwargs)

    async def _prepare_stream_request(
        self,
        question: str,
        *,
        llm: Any,
        rendered_history: Any,
        output_mode: Any,
        use_tools: bool,
        structured_output: Any,
        ctx: Any = None,
    ) -> RequestToolPreparation:
        """Attach ontology-authorized request tools to ``ask_stream()`` calls."""
        turn_state = self._turn_tool_scope.get()
        if turn_state is None:
            return await super()._prepare_stream_request(
                question,
                llm=llm,
                rendered_history=rendered_history,
                output_mode=output_mode,
                use_tools=use_tools,
                structured_output=structured_output,
                ctx=ctx,
            )
        tools = list(turn_state.bundle.tools) if turn_state.bundle is not None else []
        allow_tools = bool(self.enable_tools and use_tools and tools)
        return RequestToolPreparation(
            use_tools=allow_tools,
            structured_output=structured_output,
            request_tools=tools if allow_tools else [],
        )

    def _load_company_employees(self) -> dict[str, dict[str, Any]]:
        """Read the committed seed employees keyed by their ``user_id``."""
        seed = json.loads((self.assets_dir / "company.seed.json").read_text(encoding="utf-8"))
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
            if login := {name: value for name, value in login.items() if isinstance(value, str) and value}:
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
        del prompt
        return [RoutingType.GRAPH_PAGEINDEX]

    def _fast_path(
        self,
        prompt: str,
        strategies: list[RoutingType],
        candidates: list[RouterCandidate],
    ) -> RoutingDecision:
        """Select the graph branch without a cascade or a free-LLM routing decision."""
        del prompt, strategies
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
        """Resolve the caller's authorized ontology plane and materialize its policy-guarded tools."""
        del query, user_context, domain
        if not self._company_configured or self._company_tenant_context is None:
            return self._unavailable("Company ontology is not configured.")

        principal = self._get_permission_context()
        if not principal:
            return ContextEnvelope(state="denied", denial_reason="Authenticated identity is required.")
        if tenant_id != self._company_config.tenant_id or principal["tenant_id"] != self._company_config.tenant_id:
            return ContextEnvelope(state="denied", denial_reason="Tenant identity is missing or mismatched.")

        try:
            policies = await self._authorized_policies(principal)
        except Exception:  # noqa: BLE001
            self.logger.warning("Company operation catalog is unavailable", exc_info=True)
            return self._unavailable("Company operation catalog is unavailable.")
        if not policies:
            return ContextEnvelope(state="denied", denial_reason="No company operation is authorized.")

        caller = self._caller_identity(principal)
        try:
            chapter_nodes, knowledge_nodes = await self._load_ontology_plane_nodes()
        except Exception:  # noqa: BLE001
            self.logger.warning("Company ontology graph is unavailable", exc_info=True)
            return self._unavailable("Company ontology graph is unavailable.")

        skill_names = sorted({name for policy in policies.values() for name in policy.skill_names})
        loaded_skills = await self._load_skills(skill_names)

        turn_state = self._turn_tool_scope.get()
        materialize = turn_state is not None and self.enable_tools
        bundle = await build_ontology_tools(
            self._company_config,
            policies,
            principal,
            caller,
            self.assets_dir,
            materialize=materialize,
        )
        if turn_state is not None:
            if turn_state.bundle is not None:
                await turn_state.bundle.cleanup()
            turn_state.bundle = bundle

        authorized_chapters = sorted({policy.chapter for policy in policies.values()})
        chapter_entries: list[dict[str, Any]] = []
        for chapter in authorized_chapters:
            chapter_policies = sorted(
                (policy for policy in policies.values() if policy.chapter == chapter),
                key=lambda policy: policy.operation_id,
            )
            chapter_knowledge = [
                {
                    "id": knowledge_id,
                    "title": knowledge_nodes[knowledge_id].get("title"),
                    "body": knowledge_nodes[knowledge_id].get("body"),
                    "source": knowledge_nodes[knowledge_id].get("source"),
                }
                for knowledge_id in sorted({kid for policy in chapter_policies for kid in policy.knowledge_ids})
                if knowledge_id in knowledge_nodes
            ]
            chapter_skills = {
                skill_name: loaded_skills[skill_name]
                for skill_name in sorted({sname for policy in chapter_policies for sname in policy.skill_names})
                if skill_name in loaded_skills
            }
            chapter_entries.append(
                {
                    "chapter": chapter,
                    "title": chapter_nodes.get(chapter, {}).get("title", chapter),
                    "description": _CHAPTER_DESCRIPTIONS.get(chapter, ""),
                    "source_status": bundle.source_status.get(chapter, "overview_only"),
                    "knowledge": chapter_knowledge,
                    "skills": chapter_skills,
                    "operations": [
                        {
                            "policy_id": policy.policy_id,
                            "operation_id": policy.operation_id,
                            "revision": policy.revision,
                            "description": _OPERATION_DESCRIPTIONS.get(policy.operation_id, ""),
                            "datasets": list(policy.dataset_names),
                            "projects": list(policy.projects),
                            "max_rows": policy.max_rows,
                            "allowed_tools": [f"{step.toolkit}.{step.method}" for step in policy.steps],
                        }
                        for policy in chapter_policies
                    ],
                }
            )

        graph_context: list[dict[str, Any]] = [
            {
                "caller": caller,
                "today": date.today().isoformat(),
                "mode": self._company_config.mode,
                "authorized_chapters": authorized_chapters,
            },
            *chapter_entries,
        ]
        if bundle.authorized_tool_names:
            tool_hint = (
                f"Authorized ontology tools for this request: {', '.join(bundle.authorized_tool_names)}. "
                "Select and invoke only the tools required to answer the user's question, following each "
                "chapter's skill instructions and policy boundaries."
            )
        else:
            tool_hint = "No business tools are available for this request. Answer strictly from the ontology context."

        enriched = EnrichedContext(
            source="ontology",
            graph_context=graph_context,
            tool_hint=tool_hint,
            metadata={
                "tenant": tenant_id,
                "mode": self._company_config.mode,
                "chapters": authorized_chapters,
                "policy_ids": sorted(policy.policy_id for policy in policies.values()),
                "revisions": {policy.policy_id: policy.revision for policy in policies.values()},
                "operations": sorted(policies),
                "skills": sorted(loaded_skills),
                "authorized_tools": list(bundle.authorized_tool_names),
                "source_status": dict(bundle.source_status),
            },
        )
        return ContextEnvelope(state="ok", context=enriched)

    async def _load_ontology_plane_nodes(self) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        """Read chapter and knowledge documents from the live SQLite ontology graph."""
        chapters = await self._ont_graph_store.get_all_nodes(self._company_tenant_context, "chapters")
        knowledge = await self._ont_graph_store.get_all_nodes(self._company_tenant_context, "knowledge")
        chapter_map = {
            str(row["_key"]): dict(row)
            for row in chapters
            if isinstance(row, dict) and isinstance(row.get("_key"), str)
        }
        knowledge_map = {
            str(row["_key"]): dict(row)
            for row in knowledge
            if isinstance(row, dict) and isinstance(row.get("_key"), str)
        }
        return chapter_map, knowledge_map

    async def _load_skills(self, skill_names: list[str]) -> dict[str, str]:
        """Load the markdown bodies for the ontology-authorized skills."""
        if self._company_skill_toolkit is None:
            return {}
        loaded: dict[str, str] = {}
        for name in skill_names:
            result = await self._company_skill_toolkit.load_skill(name)
            if result.status == "done" and result.success and isinstance(result.result, str) and result.result:
                loaded[name] = result.result
        return loaded

    async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str:
        """Return a terminal availability message without facts or alternate retrieval instructions."""
        del prompt, trace
        return "Company information is unavailable; no business operation was executed."

    async def shutdown(self, **kwargs: Any) -> None:
        """Release internal toolkit state and delegate the bot shutdown lifecycle."""
        if self._company_skill_toolkit is not None:
            await self._company_skill_toolkit.cleanup()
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
        """Read enabled policy nodes and return operations the principal is authorized to use."""
        rows = await self._ont_graph_store.get_all_nodes(self._company_tenant_context, "policies")
        roles = set(principal["roles"])
        has_employee_record = principal["user_id"] in self._company_employees
        policies: dict[str, CompanyPolicy] = {}
        for row in rows:
            payload = {name: row[name] for name in _POLICY_FIELDS if name in row}
            policy = CompanyPolicy.model_validate(payload)
            if not policy.enabled or not policy.authorization.default_deny:
                continue
            role_allowed = any(rule.rule == "has_role" and rule.role in roles for rule in policy.authorization.rules)
            self_service = (
                policy.chapter == "labor"
                and has_employee_record
                and any(rule.rule == "target_is_self" for rule in policy.authorization.rules)
            )
            if role_allowed or self_service:
                if policy.operation_id in policies:
                    raise ValueError("Duplicate operation policy in catalog.")
                policies[policy.operation_id] = policy
        return policies

    @staticmethod
    def _unavailable(message: str) -> ContextEnvelope:
        """Build a terminal failure envelope that cannot trigger PageIndex or vector fallback."""
        return ContextEnvelope(state="tool_failed", error=message)
