"""Ontology-governed agent: business tools granted per turn by the ontology (FEAT-1007 M7)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import date
from typing import Any, Optional
from uuid import uuid4

from aiohttp import web

from parrot.bots.agent import BasicAgent
from parrot.bots.mixins import IdentityMixin
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.bots.mixins.ontology_tools import OntologyTurnToolsMixin
from parrot.knowledge.ontology.cache import OntologyCache
from parrot.knowledge.ontology.contracts import GraphDocumentStore, create_ontology_graph_store
from parrot.knowledge.ontology.federated_store import FederatedGraphStore
from parrot.knowledge.ontology.governed import build_governed_context
from parrot.knowledge.ontology.guarded_tools import GuardFactory, OntologyToolBuilder, ToolkitFactory
from parrot.knowledge.ontology.mixin import OntologyRAGMixin
from parrot.knowledge.ontology.pages import PlanePageResolver
from parrot.knowledge.ontology.policy import PolicyCatalog
from parrot.knowledge.ontology.principal import Principal, PrincipalResolver, principal_from_ambient
from parrot.knowledge.ontology.schema import ContextEnvelope, MergedOntology, TenantContext
from parrot.knowledge.ontology.seed import GraphSeedLoader
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.models import AIMessage
from parrot.registry.capabilities.models import (
    CapabilityEntry,
    IntentRouterConfig,
    ResourceType,
    RoutedContext,
    RouterCandidate,
    RoutingDecision,
    RoutingTrace,
    RoutingType,
)
from parrot.registry.capabilities.registry import CapabilityRegistry
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.tools import SkillFileToolkit

_UNAVAILABLE = "Ontology information is unavailable; no operation was executed."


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
            ValueError: No governance or no operations; graph options combined with declared graph planes;
                an unknown/rejected operation skill; or a grant naming an unregistered toolkit or guard
                (from OntologyToolBuilder).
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
        store = self._build_graph_store(ontology, manager)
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
                raise ValueError(f"Operation {operation_name!r} names unknown or rejected skill {operation.skill!r}")
        skill_toolkit = SkillFileToolkit(skill_registry, learned_dir=None)

        if any(plane.kind in ("wiki", "schema") for plane in ontology.planes.values()) and self._ont_pages is None:
            self._ont_pages = PlanePageResolver(ontology, base_dir=self.assets_dir)

        principal_resolver = PrincipalResolver(store, tenant_ctx)
        policy_catalog = PolicyCatalog(store, tenant_ctx, pages=self._ont_pages)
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

    def _build_graph_store(self, merged: MergedOntology, manager: TenantOntologyManager) -> GraphDocumentStore:
        """Build the legacy single store or the federation declared by graph planes."""
        graph_planes = {name: plane for name, plane in merged.planes.items() if plane.kind == "graph"}
        if not graph_planes:
            return create_ontology_graph_store(self.graph_backend, **dict(self._graph_options or {}))
        if self._graph_options:
            raise ValueError("graph_options cannot be combined with graph planes declared in the ontology")

        governance = merged.governance
        if governance is None:
            raise ValueError("OntologyAgent requires an ontology with governance and operations")
        strict_collections = {merged.entities[governance.policy_entity].collection}
        if governance.principal is not None:
            strict_collections.add(merged.entities[governance.principal.entity].collection)
        return create_ontology_graph_store(
            "federated",
            planes=merged.planes,
            strict_collections=strict_collections,
            database_template=manager._db_template,
        )

    async def seed_graph(self, store: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        """Run GraphSeedLoader on ``seed_file`` (under assets_dir) when set; StaleSeedError propagates."""
        if self.seed_file is None:
            return
        if isinstance(store, FederatedGraphStore):
            store = store.writable_scope()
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

    async def _execute_strategy(
        self, strategy: RoutingType, prompt: str, candidates: list[RouterCandidate]
    ) -> Optional[str]:
        """Make a graph strategy that produced nothing (it timed out) terminal.

        The base router returns None on timeout and then cascades, which would answer a governed
        failure from vector or PageIndex retrieval.
        """
        context = await super()._execute_strategy(strategy, prompt, candidates)
        if strategy is RoutingType.GRAPH_PAGEINDEX and not context:
            await self._drop_turn_bundle()
            return _UNAVAILABLE
        return context

    async def _execute_exhaustive(
        self, strategies: list[RoutingType], prompt: str, candidates: list[RouterCandidate]
    ) -> tuple[str, RoutingTrace]:
        """Run only the graph strategy when it is available, even in exhaustive mode.

        Exhaustive mode would mix other retrieval into a governed denial or failure.
        """
        if RoutingType.GRAPH_PAGEINDEX in strategies:
            strategies = [RoutingType.GRAPH_PAGEINDEX]
        return await super()._execute_exhaustive(strategies, prompt, candidates)

    async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str:
        """Return a terminal ontology availability message for governed-only routing."""
        if not self.governed_only:
            return await super()._build_fallback_prompt(prompt, trace)
        return _UNAVAILABLE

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

    async def conversation(self, prompt: str, **kwargs: Any) -> Any:
        """Apply the input guardrail before routing, then run the routed conversation turn."""
        refusal = await self._refuse_blocked_input(prompt, "conversation", kwargs)
        if refusal is not None:
            return refusal
        return await super().conversation(prompt, **kwargs)

    async def _refuse_blocked_input(self, question: str, method: str, kwargs: dict[str, Any]) -> Optional[AIMessage]:
        """Return the security refusal when the INPUT guardrail blocks ``question``, else None.

        ``ask()`` (and ``invoke()``, which delegates to it) applies the guardrail before routing;
        ``conversation()`` routes first, so a rejected prompt would still read the graph and
        materialize tools.
        """
        user_id = kwargs.get("user_id") or "anonymous"
        session_id = kwargs.get("session_id") or str(uuid4())
        outcome = await self._run_input_pipeline(
            question=question,
            user_id=user_id,
            session_id=session_id,
            method=method,
            _trusted_source=kwargs.get("_trusted_source", False),
        )
        if not outcome.blocked:
            return None
        reply = self._build_direct_skill_response(
            question=question,
            content="Your request could not be processed due to security concerns.",
            user_id=user_id,
            session_id=session_id,
            turn_id=kwargs.get("turn_id") or str(uuid4()),
        )
        reply.provider = "guardrail"
        reply.metadata = {"error": "security_block"}
        return reply

    async def _invoke_in_turn(self, question: str, **kwargs: Any) -> AIMessage:
        """Governed invoke inside the scope opened by OntologyTurnToolsMixin.invoke.

        ``BaseBot.invoke`` delegates to ``ask()``, which applies the input guardrail, binds the
        caller identity and routes exactly once. A caller-supplied ``vector_context`` is dropped:
        the only context of a governed turn is the routed one.
        """
        kwargs.pop("vector_context", None)
        return await super()._invoke_in_turn(question, **kwargs)

    async def _resolve_routed_context(self, question: str) -> Optional[RoutedContext]:
        """Route the turn and make an empty outcome terminal.

        ``ask()`` falls back to ordinary retrieval when routing yields no context; a governed turn
        gets the unavailable message instead. A clarification (``direct_reply``) passes unchanged.

        Args:
            question: The user question with any ``/trigger`` command already stripped.

        Returns:
            The routing outcome, never ``None`` and never without context or direct reply.
        """
        routed = await super()._resolve_routed_context(question)
        if routed is None:
            return RoutedContext(context=_UNAVAILABLE)
        if routed.direct_reply is None and not routed.context:
            return routed.model_copy(update={"context": _UNAVAILABLE})
        return routed

    async def _run_graph_pageindex(self, prompt: str, candidates: list[RouterCandidate]) -> str:
        """Run the terminal governed graph branch without graph or PageIndex fallback."""
        del candidates
        try:
            envelope = await self.ontology_process(prompt, user_context={}, tenant_id=self._tenant_id)
            if not isinstance(envelope, ContextEnvelope):
                await self._drop_turn_bundle()
                return _UNAVAILABLE
            if envelope.state == "ok":
                if envelope.context is None or not envelope.context.graph_context:
                    await self._drop_turn_bundle()
                    return _UNAVAILABLE
                return self._format_envelope_context(envelope) or _UNAVAILABLE
            if envelope.state in {"disabled", "not_configured"}:
                await self._drop_turn_bundle()
                return _UNAVAILABLE
            await self._drop_turn_bundle()
            return self._format_non_ok_envelope(envelope) or _UNAVAILABLE
        except Exception as exc:  # noqa: BLE001 - terminal boundary; cancellation still propagates
            self.logger.warning("Governed ontology graph branch failed: %s", type(exc).__name__)
            await self._drop_turn_bundle()
            return _UNAVAILABLE

    async def ontology_process(
        self,
        query: str,
        user_context: dict[str, Any],
        tenant_id: str,
        domain: str | None = None,
    ) -> ContextEnvelope:
        """Resolve the caller's authorized operations and build this turn's guarded tools."""
        del query, user_context, domain
        state = self._current_turn_state()
        if state is not None:
            state.principal = None
        try:
            tenant_ctx = self._ontology_tenant_ctx
            catalog = self._policy_catalog
            builder = self._tool_builder
            if (
                not self._ontology_configured
                or tenant_ctx is None
                or catalog is None
                or builder is None
                or self._skill_toolkit is None
            ):
                await self._drop_turn_bundle()
                return ContextEnvelope(state="tool_failed", error="Ontology information is unavailable.")

            projection = principal_from_ambient()
            if not projection:
                await self._drop_turn_bundle()
                return ContextEnvelope(state="denied", denial_reason="Authenticated identity is required.")
            if tenant_id != self._tenant_id or projection.get("tenant_id") != self._tenant_id:
                await self._drop_turn_bundle()
                return ContextEnvelope(state="denied", denial_reason="Tenant identity is missing or mismatched.")

            principal = await self._resolve_principal(projection)
            if principal is None:
                await self._drop_turn_bundle()
                return ContextEnvelope(state="denied", denial_reason="Authenticated identity is required.")
            if principal.tenant_id != self._tenant_id:
                await self._drop_turn_bundle()
                return ContextEnvelope(state="denied", denial_reason="Tenant identity is missing or mismatched.")
            if state is not None:
                state.principal = principal

            policies = await catalog.authorized(principal)
            if not policies:
                await self._drop_turn_bundle()
                return ContextEnvelope(state="denied", denial_reason="No operation is authorized.")

            ontology = tenant_ctx.ontology
            knowledge = await catalog.knowledge(policies.values())
            groups = await catalog.groups()
            governance = ontology.governance
            title_field = governance.group_title_field if governance is not None else "title"
            group_titles: dict[str, str] = {}
            for group_name, row in groups.items():
                raw_title = row.get(title_field)
                if not isinstance(raw_title, str) or not raw_title.strip():
                    raw_title = row.get("title")
                if isinstance(raw_title, str) and raw_title.strip():
                    group_titles[group_name] = raw_title

            skill_names = sorted(
                {
                    skill
                    for policy in policies.values()
                    if (skill := ontology.operations[policy.operation_id].skill) is not None
                }
            )
            skills = await self._load_operation_skills(skill_names)
            bundle = await builder.build(
                policies,
                principal,
                materialize=state is not None and self.enable_tools,
            )
            if state is not None:
                await self._set_turn_bundle(bundle)
            return build_governed_context(
                ontology=ontology,
                tenant_id=self._tenant_id,
                principal=principal,
                policies=policies,
                knowledge=knowledge,
                group_titles=group_titles,
                skills=skills,
                bundle=bundle,
                today=date.today(),
                extra=self.context_extra(),
            )
        except Exception as exc:  # noqa: BLE001 - terminal boundary; cancellation still propagates
            self.logger.warning("Governed ontology turn failed: %s", type(exc).__name__)
            await self._drop_turn_bundle()
            return ContextEnvelope(state="tool_failed", error="Ontology information is unavailable.")

    async def _drop_turn_bundle(self) -> None:
        """Release and clear the current turn's bundle, if any."""
        state = self._current_turn_state()
        if state is None or state.bundle is None:
            return
        bundle, state.bundle = state.bundle, None
        await bundle.cleanup()

    async def _load_operation_skills(self, names: list[str]) -> dict[str, str]:
        """Load every named skill, raising when a required body is unavailable."""
        if self._skill_toolkit is None:
            raise RuntimeError("Ontology skill toolkit is unavailable")
        loaded: dict[str, str] = {}
        for name in names:
            result = await self._skill_toolkit.load_skill(name)
            if result.status != "done" or not result.success or not isinstance(result.result, str) or not result.result:
                raise RuntimeError("Required ontology skill is unavailable")
            loaded[name] = result.result
        return loaded

    async def shutdown(self, **kwargs: Any) -> None:
        """Close page and skill resources, deactivate routing, and delegate to ``super()``."""
        pages, self._ont_pages = self._ont_pages, None
        if pages is not None:
            await pages.close()
        if self._skill_toolkit is not None:
            await self._skill_toolkit.cleanup()
        self._skill_toolkit = None
        self._ontology_configured = False
        self._router_active = False
        await super().shutdown(**kwargs)
