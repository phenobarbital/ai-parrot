"""Ontology-governed agent: business tools granted per turn by the ontology (FEAT-1007 M7)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from aiohttp import web

from parrot.bots.agent import BasicAgent
from parrot.bots.mixins import IdentityMixin
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.bots.mixins.ontology_tools import OntologyTurnToolsMixin
from parrot.knowledge.ontology.cache import OntologyCache
from parrot.knowledge.ontology.contracts import GraphDocumentStore, create_ontology_graph_store
from parrot.knowledge.ontology.guarded_tools import GuardFactory, OntologyToolBuilder, ToolkitFactory
from parrot.knowledge.ontology.mixin import OntologyRAGMixin
from parrot.knowledge.ontology.policy import PolicyCatalog
from parrot.knowledge.ontology.principal import Principal, PrincipalResolver, principal_from_ambient
from parrot.knowledge.ontology.schema import TenantContext
from parrot.knowledge.ontology.seed import GraphSeedLoader
from parrot.knowledge.ontology.tenant import TenantOntologyManager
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


class OntologyAgent(OntologyTurnToolsMixin, IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent):
    """Agent whose business tools are granted per turn by its ontology."""

    ontology_file: str = "ontology.yaml"
    seed_file: str | None = None
    graph_backend: str = "sqlite"
    governed_only: bool = True

    def __init__(
        self,
        *,
        tenant_id: str,
        graph_options: Mapping[str, Any] | None = None,
        toolkit_factories: Mapping[str, ToolkitFactory] | None = None,
        guard_factories: Mapping[str, GuardFactory] | None = None,
        **kwargs: Any,
    ) -> None:
        """Construct an inert agent; ``configure`` loads the ontology and graph."""
        if "principal_aliases" in kwargs:
            raise ValueError("OntologyAgent does not support principal_aliases; identity comes from the session")
        use_tools = bool(kwargs.setdefault("use_tools", True))
        kwargs["cache"] = OntologyCache(redis_client=None)
        kwargs["llm_client"] = None
        kwargs["vector_store"] = None
        kwargs["from_database"] = False
        super().__init__(**kwargs)
        self._tenant_id = tenant_id
        self._graph_options = dict(graph_options or {})
        self._toolkit_factories = dict(toolkit_factories or {})
        self._guard_factories = dict(guard_factories or {})
        self._ontology_configured = False
        self._ontology_tenant_ctx: TenantContext | None = None
        self._principal_resolver: PrincipalResolver | None = None
        self._policy_catalog: PolicyCatalog | None = None
        self._tool_builder: OntologyToolBuilder | None = None
        self._skill_toolkit: SkillFileToolkit | None = None
        self.enable_tools = use_tools
        self.auto_tool_detection = use_tools

    async def configure(self, app: web.Application | None = None) -> None:
        """Idempotently load identity, ontology, graph seed, skills, tool builder and router.

        Raises:
            ValueError: No governance or no operations; an unknown/rejected operation skill; a grant
                naming an unregistered toolkit or guard (from OntologyToolBuilder).
        """
        await super().configure(app)
        if self._ontology_configured:
            return
        await self._configure_identity()
        manager = TenantOntologyManager(
            ontology_dir=self.assets_dir,
            base_file=self.ontology_file,
            domains_dir="__no_domains__",
            clients_dir="__no_clients__",
        )
        tenant_ctx = await asyncio.to_thread(manager.resolve, self._tenant_id)
        ontology = tenant_ctx.ontology
        if ontology.governance is None or not ontology.operations:
            raise ValueError("OntologyAgent requires an ontology with governance and operations")
        store = create_ontology_graph_store(self.graph_backend, **self._graph_options)
        await self.seed_graph(store, tenant_ctx)

        skill_registry = SkillFileRegistry(self.skills_dir)
        await skill_registry.load()
        for reject in skill_registry.rejects:
            self.logger.warning(
                "Ontology skill rejected: %s (%s)",
                reject.name,
                reject.reason,
            )
        available_skills = {skill.name for skill in skill_registry.list_skills()}
        for operation_name, operation in ontology.operations.items():
            if operation.skill is not None and operation.skill not in available_skills:
                raise ValueError(
                    f"Operation {operation_name!r} names unknown or rejected skill {operation.skill!r}"
                )
        skill_toolkit = SkillFileToolkit(skill_registry, learned_dir=None)

        principal_resolver = PrincipalResolver(store, tenant_ctx)
        policy_catalog = PolicyCatalog(store, tenant_ctx)
        tool_builder = OntologyToolBuilder(
            ontology,
            policy_catalog,
            toolkit_factories=self._toolkit_factories,
            guard_factories=self._guard_factories,
        )

        for operation_name, operation in ontology.operations.items():
            for grant in operation.tools:
                if (
                    not grant.allowed_from
                    and grant.principal_argument is None
                    and grant.max_rows_argument is None
                    and not grant.guards
                ):
                    self.logger.warning(
                        "Ontology operation %s grants unguarded tool %s.%s",
                        operation_name,
                        grant.toolkit,
                        grant.method,
                    )

        capability_registry = CapabilityRegistry()
        for group, description in ontology.governance.groups.items():
            capability_registry.register(
                CapabilityEntry(
                    name=f"ontology-{group}",
                    description=description,
                    resource_type=ResourceType.GRAPH_NODE,
                    metadata={"group": group, "tenant_id": self._tenant_id},
                )
            )

        self._ont_tenant_manager = manager
        self._ont_graph_store = store
        self._ont_vector_store = None
        self._ont_cache = OntologyCache(redis_client=None)
        self._ont_llm_client = None
        self._ont_tool_manager = self.tool_manager
        self._principal_resolver = principal_resolver
        self._policy_catalog = policy_catalog
        self._tool_builder = tool_builder
        self._skill_toolkit = skill_toolkit
        self.configure_router(
            IntentRouterConfig(
                confidence_threshold=0.1,
                hitl_threshold=0.0,
                exhaustive_mode=False,
                max_cascades=1,
            ),
            capability_registry,
        )
        self._ontology_tenant_ctx = tenant_ctx
        self._ontology_configured = True

    async def seed_graph(self, store: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        """Run GraphSeedLoader on ``seed_file`` (under assets_dir) when set; StaleSeedError propagates."""
        if self.seed_file is None:
            return
        await GraphSeedLoader(store, tenant_ctx).load(self.assets_dir / self.seed_file)

    def context_extra(self) -> dict[str, Any]:
        """Extra keys for ``graph_context[0]``; ``{}`` by default."""
        return {}

    def _get_permission_context(self) -> dict[str, Any]:
        """Return ``principal_from_ambient()`` without the ``login`` mapping."""
        projection = principal_from_ambient()
        projection.pop("login", None)
        return projection

    async def _resolve_principal(self, projection: Mapping[str, Any]) -> Principal | None:
        """Delegate to PrincipalResolver.resolve; subclasses may add explicitly enabled demo identities."""
        if self._principal_resolver is None:
            return None
        return await self._principal_resolver.resolve(projection)

    def _describe_caller(self) -> dict[str, Any]:
        """Return the session caller plus the bound principal entity (presentation only)."""
        described = super()._describe_caller()
        state = self._current_turn_state()
        principal = state.principal if state is not None else None
        if principal is None or principal.entity_key is None:
            return described
        entity = {"entity_key": principal.entity_key, "record": principal.record}
        if principal.user_id != described.get("user_id"):
            described["assumed_principal"] = {
                "user_id": principal.user_id,
                "roles": list(principal.roles),
                **entity,
            }
        else:
            described["principal"] = entity
        return described

    @staticmethod
    def _is_ontology_enabled() -> bool:
        """Always return True: the class is ontology-governed by definition."""
        return True

    def _discover_strategies(self, prompt: str) -> list[RoutingType]:
        """Return only the ontology graph strategy when governed-only routing is active."""
        if self.governed_only:
            return [RoutingType.GRAPH_PAGEINDEX]
        return super()._discover_strategies(prompt)

    def _fast_path(
        self,
        prompt: str,
        strategies: list[RoutingType],
        candidates: list[RouterCandidate],
    ) -> RoutingDecision | None:
        """Select the ontology graph directly when governed-only routing is active."""
        if not self.governed_only:
            return super()._fast_path(prompt, strategies, candidates)
        return RoutingDecision(
            routing_type=RoutingType.GRAPH_PAGEINDEX,
            confidence=1.0,
            reasoning="Governed ontology agents always use the ontology graph.",
            candidates=candidates,
            cascades=[],
        )

    async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str:
        """Return a terminal ontology availability message for governed-only routing."""
        if not self.governed_only:
            return await super()._build_fallback_prompt(prompt, trace)
        return "Ontology information is unavailable; no operation was executed."

    async def _invoke_router_llm(self, prompt: str) -> Any:
        """Run classification through the base LLM call with no tools or history."""
        client = self.get_client()
        async with client as llm:
            return await super(OntologyTurnToolsMixin, self).execute_llm_call(
                llm,
                method="ask",
                prompt=prompt,
                history=[],
                tools=[],
                use_tools=False,
            )

    async def shutdown(self, **kwargs: Any) -> None:
        """Clean the skill toolkit, deactivate routing, and delegate to ``super()``."""
        if self._skill_toolkit is not None:
            await self._skill_toolkit.cleanup()
        self._skill_toolkit = None
        self._ontology_configured = False
        self._router_active = False
        await super().shutdown(**kwargs)
