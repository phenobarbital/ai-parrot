# TASK-6328: OntologyAgent I — construction, configure, routing and identity

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6323, TASK-6324, TASK-6326, TASK-6327
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 (first half; TASK-6329 adds the turn methods to the same files). The agent class
wires M1–M6 and M10 into the bot lifecycle and the router. This task creates
`parrot/bots/ontology.py` with everything that is **not** the per-turn flow: construction,
`configure` (ontology, graph store, seed, skills, resolver/catalog/builder, capability registry,
router), seeding hook, identity/presentation hooks, the governed-only routing overrides, the
classification callback and `shutdown`. It generalizes `CompanyOntologyAgent.__init__` /
`configure` / `shutdown` / routing overrides (agents/ontology_agent.py:105-208, :373-394, :554-596)
without the company literals.

M7 is **not delegation-eligible**: MRO and lifecycle interplay with `IdentityMixin` /
`IntentRouterMixin` / `BasicAgent` (spec §3).

---

## Scope

**Ladder**: R7 · `IntentRouterMixin` hooks (bots/mixins/intent_router.py:514, :568, :1258); `BasicAgent` (bots/agent.py:63); `IdentityMixin` (bots/mixins/identity.py:40); `TenantOntologyManager` (tenant.py:29); `create_ontology_graph_store` (contracts.py:187); `assets_dir` / `skills_dir` (bots/abstract.py:1602, :1618) · est. ~330 LOC for all of M7 (this half ~200)

- Create `packages/ai-parrot/src/parrot/bots/ontology.py` with `OntologyAgent` and these members:
  class attributes, `__init__`, `configure`, `seed_graph`, `context_extra`,
  `_get_permission_context`, `_resolve_principal`, `_describe_caller`, `_is_ontology_enabled`,
  `_discover_strategies`, `_fast_path`, `_build_fallback_prompt`, `_invoke_router_llm`, `shutdown`.
- Create `packages/ai-parrot/tests/bots/test_ontology_agent.py` with the shared fixtures of spec §4
  (`governed_ontology_dir`, `bound_principal`, `recording_toolkit`) and the configure / routing /
  identity tests listed below.

**NOT in scope**: `_invoke_in_turn`, `ontology_process`, `_run_graph_pageindex` (TASK-6329); the
end-to-end SQLite test (TASK-6330); exporting `OntologyAgent` from `parrot.bots` (not declared).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/ontology.py` | CREATE | `OntologyAgent` (non-turn members) |
| `packages/ai-parrot/tests/bots/test_ontology_agent.py` | CREATE | fixtures + configure/routing/identity tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from aiohttp import web
from parrot.bots.agent import BasicAgent                                  # bots/agent.py:63
from parrot.bots.mixins import IdentityMixin                              # bots/mixins/identity.py:40
from parrot.bots.mixins.intent_router import IntentRouterMixin            # intent_router.py:133
from parrot.bots.mixins.ontology_tools import OntologyTurnToolsMixin      # TASK-6324
from parrot.knowledge.ontology.cache import OntologyCache                 # cache.py:38; __init__(self, redis_client=None) :49
from parrot.knowledge.ontology.contracts import GraphDocumentStore, create_ontology_graph_store  # :31, :187
from parrot.knowledge.ontology.mixin import OntologyRAGMixin              # mixin.py:83
from parrot.knowledge.ontology.schema import TenantContext                # schema.py:531
from parrot.knowledge.ontology.tenant import TenantOntologyManager        # tenant.py:29
from parrot.knowledge.ontology.guarded_tools import GuardFactory, OntologyToolBuilder, ToolkitFactory  # TASK-6323
from parrot.knowledge.ontology.policy import PolicyCatalog                # TASK-6321
from parrot.knowledge.ontology.principal import Principal, PrincipalResolver, principal_from_ambient  # TASK-6320
from parrot.knowledge.ontology.seed import GraphSeedLoader                # TASK-6326
from parrot.registry.capabilities.models import (CapabilityEntry, IntentRouterConfig, ResourceType,
    RouterCandidate, RoutingDecision, RoutingTrace, RoutingType)          # used by agents/ontology_agent.py:27
from parrot.registry.capabilities.registry import CapabilityRegistry      # used by agents/ontology_agent.py:36
from parrot.skills.file_registry import SkillFileRegistry                 # used by agents/ontology_agent.py:37
from parrot.skills.tools import SkillFileToolkit                          # skills/tools.py:381
```

### Existing Signatures to Use
```python
# bots/abstract.py
def assets_dir(self) -> Path            # :1602 (property)
def skills_dir(self) -> Path            # :1618 (property)
def get_client(self) -> AbstractClient  # :1637 — sync; enter it with `async with` (as bots/base.py:1168 does)
async def execute_llm_call(self, client, method: str = "ask", **llm_kwargs) -> Any   # :1650
async def configure(self, app=None) -> None                                       # :2245
def _describe_caller(self) -> Dict[str, Any]                                      # :5208 — {user_id, username, email, tenant, roles, groups, programs}, non-empty only
async def shutdown(self, **kwargs) -> None                                        # :6136

# bots/mixins/identity.py
class IdentityMixin:  enable_identity: bool = False (:59); identity_dir (:60)
    async def _configure_identity(self) -> None                                   # :151

# bots/mixins/intent_router.py
_router_active: bool = False                                                      # :147
def configure_router(self, config: IntentRouterConfig, registry: CapabilityRegistry) -> None   # :169
def _discover_strategies(self, prompt: str) -> list[RoutingType]                  # :514
def _fast_path(self, prompt: str, strategies: list[RoutingType], candidates: list[RouterCandidate]) -> Optional[RoutingDecision]  # :568
async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str   # :1258
async def _invoke_router_llm(self, prompt: str) -> Any                            # TASK-6327
# _run_graph_pageindex reads getattr(self, "_tenant_id", "default") at :899

# knowledge/ontology/mixin.py
class OntologyRAGMixin:                                                           # :83
    def __init__(self, tenant_manager=None, graph_store=None, vector_store=None, cache=None,
                 llm_client=None, tool_manager=None, **kwargs)                    # cooperative; cache defaults to OntologyCache()
    def _get_permission_context(self) -> dict[str, Any]                           # :144
    @staticmethod
    def _is_ontology_enabled() -> bool                                            # :747

# knowledge/ontology/tenant.py
TenantOntologyManager(ontology_dir=..., base_file=..., domains_dir=..., clients_dir=...)   # __init__ :48
def resolve(self, tenant_id: str, domain: str | None = None) -> TenantContext     # :92 (sync, reads files)

# skills/file_registry.py — SkillFileRegistry(path); async load() :58; list_skills() :187 (.name); rejects (property) :50
# skills/tools.py — SkillFileToolkit(file_registry, learned_dir=None, ...) :412; async load_skill(name) -> ToolResult :477

# Behaviour being generalized (read, do not import): agents/ontology_agent.py:105-135 (__init__),
#   :142-203 (configure), :373-389 (routing overrides), :554-596 (fallback, shutdown, enabled flag).
```

### Does NOT Exist
- ~~`parrot.bots.ontology`~~ / ~~`OntologyAgent`~~ — created here
- ~~a `principal_aliases` constructor option~~ — must be **rejected** explicitly, not swallowed by `**kwargs` (Q13, AC4)
- ~~a `rag` preset or a duplicate capabilities layer~~ — preserve the inherited prompt stack (AC43)
- ~~`"chapters"` / `company.ontology.yaml` / `_CHAPTER_DESCRIPTIONS` in core~~ — use `ontology_file` and `governance.groups`
- ~~`get_client()` as an async context manager on the bot~~ — it returns a client; enter the **client** with `async with`
- ~~`invoke` override in this file~~ — the public `invoke` belongs only to `OntologyTurnToolsMixin` (TASK-6324)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/ontology.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_agent.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/mixins/identity.py#IdentityMixin._configure_identity",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin.configure_router",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._discover_strategies",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._fast_path",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._build_fallback_prompt",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._describe_caller",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.execute_llm_call",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin._is_ontology_enabled",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager.resolve",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- MRO: `class OntologyAgent(OntologyTurnToolsMixin, IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent)`.
- `__init__`: reject `principal_aliases` in kwargs (`TypeError`-free `ValueError`); `use_tools =
  bool(kwargs.setdefault("use_tools", True))`; pass `cache=OntologyCache(redis_client=None)`,
  `llm_client=None`, `vector_store=None`, `from_database=False` as the example does; after
  `super().__init__(**kwargs)` set `self._tenant_id`, `self.enable_tools = self.auto_tool_detection = use_tools`.
- `configure` is idempotent and changes nothing on failure (set the configured flag last). Resolve
  the tenant with `await asyncio.to_thread(manager.resolve, tenant_id)` — it reads files.
- Unguarded grant = a `ToolGrant` with empty `allowed_from`, no `principal_argument`, no
  `max_rows_argument` and no `guards` → exactly one `self.logger.warning` naming operation,
  toolkit and method; guarded grants log nothing (AC35).
- One `CapabilityEntry` per `governance.groups` item: `name=f"ontology-{group}"`,
  `description=<group description>`, `resource_type=ResourceType.GRAPH_NODE`,
  `metadata={"group": group, "tenant_id": tenant_id}`. Router config as the example (:186-191).
- `_invoke_router_llm`: `client = self.get_client()`; `async with client as llm:` then call the
  **base** `execute_llm_call` with `prompt=prompt, history=[], tools=[], use_tools=False` — it must
  not receive a turn bundle's tools even when one is installed (call
  `super(OntologyTurnToolsMixin, self).execute_llm_call(...)` to skip the turn overlay). It must
  not call public `invoke`, `ontology_process`, or touch memory (AC36).
- `_describe_caller`: `super()._describe_caller()`; when the current turn state holds a principal
  with `entity_key`: add `principal = {entity_key, record}`; if the principal's `user_id` differs
  from the session `user_id`, put `{user_id, roles, entity_key, record}` under `assumed_principal`
  instead and leave the session keys untouched (presentation only, AC4).

---

## Implementation Blueprint

### Steps (in order)
1. Write the class header, attributes, `__init__` and `configure` (block A) — *why*: lifecycle first.
2. Write the remaining members (block B) — *why*: small overrides fixed by the spec.
3. Write the fixtures and tests — *why*: AC10, AC19, AC31, AC35, AC36, AC39, AC43.

### `packages/ai-parrot/src/parrot/bots/ontology.py` (CREATE) — block A
```python
"""Ontology-governed agent: business tools granted per turn by the ontology (FEAT-1007 M7)."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from aiohttp import web

# FILL IN: the Verified Imports above (only those used)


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
        # FILL IN: skills — SkillFileRegistry(self.skills_dir).load(); every non-None OperationDef.skill must be
        #          in {s.name for s in registry.list_skills()} else ValueError (AC39); log registry.rejects;
        #          self._skill_toolkit = SkillFileToolkit(registry, learned_dir=None) — never registered as a tool
        # FILL IN: resolver, catalog, builder (OntologyToolBuilder raises ValueError — AC10)
        # FILL IN: unguarded-grant warnings (Key Constraints, AC35)
        # FILL IN: capability registry + configure_router (Key Constraints)
        # FILL IN: _ont_tenant_manager/_ont_graph_store/_ont_vector_store/_ont_llm_client/_ont_tool_manager as the example (:184-190)
        self._ontology_tenant_ctx = tenant_ctx
        self._ontology_configured = True
```

### `packages/ai-parrot/src/parrot/bots/ontology.py` (CREATE) — block B (same class, continue)
```python
    async def seed_graph(self, store: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        """Run GraphSeedLoader on ``seed_file`` (under assets_dir) when set; StaleSeedError propagates."""
        if self.seed_file is None:
            return
        await GraphSeedLoader(store, tenant_ctx).load(self.assets_dir / self.seed_file)

    def context_extra(self) -> dict[str, Any]:
        """Extra keys for ``graph_context[0]``; ``{}`` by default."""
        return {}

    def _get_permission_context(self) -> dict[str, Any]:
        """``principal_from_ambient()`` without the ``login`` mapping."""
        projection = principal_from_ambient()
        projection.pop("login", None)
        return projection

    async def _resolve_principal(self, projection: Mapping[str, Any]) -> Principal | None:
        """Delegate to PrincipalResolver.resolve; subclasses may add explicitly enabled demo identities."""
        if self._principal_resolver is None:
            return None
        return await self._principal_resolver.resolve(projection)

    def _describe_caller(self) -> dict[str, Any]:
        """Session caller plus the bound principal entity (presentation only)."""
        described = super()._describe_caller()
        # FILL IN — Key Constraints (`principal` / `assumed_principal`)
        return described

    @staticmethod
    def _is_ontology_enabled() -> bool:
        """Always True: the class is ontology-governed by definition."""
        return True

    def _discover_strategies(self, prompt: str) -> list[RoutingType]:
        if self.governed_only:
            return [RoutingType.GRAPH_PAGEINDEX]
        return super()._discover_strategies(prompt)

    def _fast_path(self, prompt: str, strategies: list[RoutingType], candidates: list[RouterCandidate]) -> RoutingDecision | None:
        if not self.governed_only:
            return super()._fast_path(prompt, strategies, candidates)
        return RoutingDecision(
            routing_type=RoutingType.GRAPH_PAGEINDEX, confidence=1.0,
            reasoning="Governed ontology agents always use the ontology graph.", candidates=candidates, cascades=[],
        )

    async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str:
        if not self.governed_only:
            return await super()._build_fallback_prompt(prompt, trace)
        return "Ontology information is unavailable; no operation was executed."

    async def _invoke_router_llm(self, prompt: str) -> Any:
        """Classification only: base execute_llm_call with no tools and no history."""
        # FILL IN — Key Constraints (_invoke_router_llm); AC36
        raise NotImplementedError

    async def shutdown(self, **kwargs: Any) -> None:
        """Clean the skill toolkit, deactivate routing, delegate to super()."""
        if self._skill_toolkit is not None:
            await self._skill_toolkit.cleanup()
        self._skill_toolkit = None
        self._ontology_configured = False
        self._router_active = False
        await super().shutdown(**kwargs)
```
**Why this shape**: every signature is fixed by the spec skeleton. `seed_graph` is the extension
point the example overrides for stale demo databases. The fallback text is terminal on purpose: it
must not invite the model to answer from general knowledge.

### `packages/ai-parrot/tests/bots/test_ontology_agent.py` (CREATE)
```python
"""FEAT-1007 M7: OntologyAgent (configure, routing, identity). Turn tests are added by TASK-6329."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.bots.ontology import OntologyAgent


@pytest.fixture
def governed_ontology_dir(tmp_path: Path) -> Path:
    """Two-operation ontology (role-gated with allowed_from; target_is_self with principal_argument), seed, skills, identity."""
    # FILL IN: write ontology.yaml, seed.json, skills/<name>/SKILL.md, identity/*.md under tmp_path


@pytest.fixture
def bound_principal():
    """Bind a PermissionContext-like object with bind_ambient_permission_context for the test."""
    # FILL IN


@pytest.fixture
def recording_toolkit():
    """Read-only toolkit double whose tools record calls; its factory counts constructions."""
    # FILL IN


# FILL IN: an agent builder: OntologyAgent subclass with seed_file set, tenant_id, graph_options={"root": tmp_path / "graph"},
#          toolkit_factories={...}, a recording AbstractClient double (see tests/bots/test_intent_router_ask_routing.py:33-79)

async def test_agent_configure_requires_governance(governed_ontology_dir: Path) -> None: ...           # FILL IN: ValueError
async def test_agent_configure_rejects_unknown_operation_skill(governed_ontology_dir: Path) -> None: ...# FILL IN
async def test_agent_warns_on_unguarded_grant(governed_ontology_dir: Path, caplog) -> None: ...         # FILL IN: one warning; guarded grants none
async def test_agent_governed_only_routing(governed_ontology_dir: Path) -> None: ...                    # FILL IN: single strategy; fixed fallback text
async def test_agent_mixed_routing_classifies_without_recursive_invoke(governed_ontology_dir: Path) -> None: ...  # FILL IN: governed_only=False; one classification call, tools=[], history=[], no invoke
def test_agent_always_ontology_enabled(monkeypatch) -> None: ...                                       # FILL IN: global flag off
async def test_agent_identity_from_files(governed_ontology_dir: Path) -> None: ...                     # FILL IN: role/goal/capabilities from identity_dir
async def test_agent_identity_prompt_stack_and_reload(governed_ontology_dir: Path) -> None: ...        # FILL IN: tools + capabilities layers, no rag/knowledge_scope; kwargs and hot reload
def test_agent_rejects_core_alias_configuration() -> None: ...                                         # FILL IN: principal_aliases -> ValueError
```
Reuse the identity assertions of `packages/ai-parrot/tests/bots/test_ontology_company_agent.py:136-212`
(prompt layers at :153-156) as the model for the two identity tests.

### FILL IN checklist
- [ ] skills validation and internal skill toolkit; bounded by AC39
- [ ] resolver/catalog/builder wiring; bounded by AC10
- [ ] unguarded-grant warnings; bounded by AC35
- [ ] capability registry + router; bounded by AC19
- [ ] `_describe_caller`; bounded by AC4 (presentation only)
- [ ] `_invoke_router_llm`; bounded by AC36
- [ ] fixtures and nine tests with real bodies

---

## Acceptance Criteria

- [ ] AC10: a `ToolGrant` naming an unregistered toolkit or guard fails at `configure()`.
- [ ] AC19: with `governed_only`, the router offers only `GRAPH_PAGEINDEX` and the fallback prompt is the fixed text.
- [ ] AC31: `OntologyAgent` is ontology-enabled with the global flag off.
- [ ] AC35: an unguarded grant is accepted with one warning naming operation, toolkit and method.
- [ ] AC36 (classification half): router classification never calls the public invoke or receives tools/history.
- [ ] AC39 (configure half): an unknown `OperationDef.skill` fails `configure`.
- [ ] AC43: tools and capabilities layers kept; explicit identity kwargs and hot reload unchanged.
- [ ] AC21: `bots/ontology.py` imports neither `sqlite_store` nor `graph_store`.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_agent.py -q`

---

## Test Specification

See the CREATE block above (spec §4, M7 configure/routing/identity rows).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug declarative-ontology-agent --feature-id FEAT-1007`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/declarative-ontology-agent.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6328 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6328
- Feature: declarative-ontology-agent
- Implementation SHA: c34ac64a5a7788ec152d3aa58651ffe065ca6bc0
- Closed at (UTC): 2026-12-11T00:43:12+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 717s · Tokens: n/a |
