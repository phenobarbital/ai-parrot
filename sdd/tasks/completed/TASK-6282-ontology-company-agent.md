# TASK-6282: Agente empresarial sobre el router ontológico

**Feature**: FEAT-998 — Ontology Agent empresarial
**Spec**: `sdd/specs/ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6281
**Assigned-to**: unassigned

## Context

Implementar M5 de la especificación aprobada: Agente empresarial sobre el router ontológico. Esta tarea produce únicamente los archivos declarados y respeta los contratos de §2/§3/§6.

## Scope

**Ladder**: R7 · reuses IntentRouterMixin:130, OntologyRAGMixin:83, BasicAgent:41, DNE-5 · est. 220 LOC

- Registrar ontology-agent y respetar MRO/signatures exactos M5. __init__ no conecta; configure prepara base SQLite ready, tenant, skills internas, capabilities y router sin embeddings obligatorios.
- Config desde COMPANY_ONTOLOGY_ROOT/TENANT, COMPANY_AGENT_MODE/LLM; defaults root artifacts/ontology-agent, tenant demo-company y demo. Secretos permanecen fuera del grafo/config serializada.
- Usar principal ambiente real; sin identidad o con tenant distinto devolver denied. Catalogar solo operaciones autorizables por rol/self sin leer registros sensibles.
- Selección cerrada por get_client().invoke(output_type=CompanySelection,use_tools=False) y validar InvokeResult.output. Ambigua/inventada/múltiple/incompleta produce aclaración sin business calls.
- ContextVar guarda selección/argumentos/original_query por llamada y se restaura finally. Llamar super.ontology_process con token único del patrón; _ont_llm_client=None evita completion legacy. _run_graph_query añade binds tipados y delega.
- _build_and_dispatch valida exactamente una política/revisión/referencias/conocimiento y llama CompanyPolicyExecutor. Adaptar CompanyExecution a ContextEnvelope/EnrichedContext preservando sources y tool_result.
- Solo GRAPH_PAGEINDEX; _fast_path no cascada; exhaustive_mode=False. Síntesis sin herramientas empresariales. SkillFileToolkit interno learned_dir=None; no vector skill registry ni Redis. Deshabilitar solo caché del ejemplo.
- Convertir fallback vacío/vector_only/disabled/not_configured en resultado terminal con indisponibilidad: nunca PageIndex, vector o fuentes alternativas. No introducir estado vector_only en ContextEnvelope.
- Shutdown delega al bot y libera recursos; no nuevas APIs públicas ni cambios a mixins/framework/clients/base.py.

**NOT in scope**: funcionalidades fuera de §6, nuevos drivers/dependencias, backend PostgreSQL del grafo, escrituras empresariales, administración de políticas en caliente, Workday real y orquestación multicapítulo automática.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent.py` | CREATE | M5: entrega declarada |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | CREATE | M5: pruebas |

## Codebase Contract (Anti-Hallucination)

Revalidado al planificar contra `5df2c0673f26fff58b9394bb8c8c6679fc332c2f` mediante lectura/AST de fuentes y conteo de anchors. Los contratos futuros se distinguen expresamente de símbolos existentes.

### Verified Imports

```python
from __future__ import annotations
from pathlib import Path
from contextvars import ContextVar
from typing import Any
from aiohttp import web
from parrot.bots.agent import BasicAgent
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.knowledge.ontology.mixin import OntologyRAGMixin
from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.knowledge.ontology.cache import OntologyCache
from parrot.knowledge.ontology.schema import ContextEnvelope, EnrichedContext, ResolvedIntent
from parrot.registry import register_agent
from parrot.registry.capabilities.registry import CapabilityRegistry
from parrot.registry.capabilities.models import IntentRouterConfig, RoutingDecision, RoutingType, RouterCandidate, RoutingTrace, CapabilityEntry, ResourceType
from parrot.tools.ambient_context import ambient_permission_context
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.tools import SkillFileToolkit
from ontology_agent_support.models import CompanyAgentConfig, CompanySelection, CompanyPolicy
from ontology_agent_support.bootstrap import bootstrap_company_graph
from ontology_agent_support.policy import CompanyPolicyExecutor
import pytest
from unittest.mock import AsyncMock
from parrot.knowledge.ontology.schema import ContextEnvelope
```

Procedencia: stdlib para utilidades Python; pydantic/PyYAML/pandas/sqlglot/aiosqlite/aiohttp y pytest ya declarados en pyproject.toml. Imports `parrot.*`/`parrot_tools.*` existentes se verifican en las firmas siguientes. Imports a archivos nuevos de esta tarea o sus predecesoras son **contratos planificados**, no símbolos existentes. Revisar el módulo completo antes de añadir cualquier import no listado.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/agent.py:87` — `BasicAgent.__init__`: `def __init__(self, name: str='Agent', agent_id: str='agent', use_llm: str='google', llm: str=None, tools: List[AbstractTool]=None, system_prompt: str=None, human_prompt: str=None, use_tools: bool=True, instructions: Optional[str]=None, dataframes: Optional[Dict[str, pd.DataFrame]]=None, **kwargs)`.
- `packages/ai-parrot/src/parrot/bots/agent.py:188` — `BasicAgent.configure`: `async def configure(self, app=None) -> None`.
- `packages/ai-parrot/src/parrot/bots/agent.py:1285` — `BasicAgent.shutdown`: `async def shutdown(self, **kwargs)`.
- `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:166` — `IntentRouterMixin.configure_router`: `def configure_router(self, config: IntentRouterConfig, registry: CapabilityRegistry) -> None`.
- `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:485` — `IntentRouterMixin._discover_strategies`: `def _discover_strategies(self, prompt: str) -> list[RoutingType]`.
- `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:541` — `IntentRouterMixin._fast_path`: `def _fast_path(self, prompt: str, strategies: list[RoutingType], candidates: list[RouterCandidate]) -> Optional[RoutingDecision]`.
- `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:1190` — `IntentRouterMixin._build_fallback_prompt`: `async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:121` — `OntologyRAGMixin.__init__`: `def __init__(self, tenant_manager: TenantOntologyManager | None=None, graph_store: OntologyTraversalStore | None=None, vector_store: Any=None, cache: OntologyCache | None=None, llm_client: Any=None, tool_manager: Any=None, **kwargs: Any) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:144` — `OntologyRAGMixin._get_permission_context`: `def _get_permission_context(self) -> dict[str, Any]`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:168` — `OntologyRAGMixin.ontology_process`: `async def ontology_process(self, query: str, user_context: dict[str, Any], tenant_id: str, domain: str | None=None) -> ContextEnvelope`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:509` — `OntologyRAGMixin._run_graph_query`: `async def _run_graph_query(self, tenant_ctx: Any, intent: ResolvedIntent, pattern: Any, params: dict[str, Any]) -> list[dict[str, Any]]`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:547` — `OntologyRAGMixin._build_and_dispatch`: `async def _build_and_dispatch(self, *, query: str, intent: Any, pattern: Any, tenant_id: str, tenant_ctx: Any, merged_ctx: dict[str, Any], graph_result: list[dict[str, Any]], graph_source: str, cache_key: str) -> ContextEnvelope`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py:48` — `TenantOntologyManager.__init__`: `def __init__(self, ontology_dir: Path | str | None=None, base_file: str | None=None, domains_dir: str | None=None, clients_dir: str | None=None, db_template: str | None=None, pgvector_schema_template: str | None=None, concept_catalog_service: 'ConceptCatalogService | None'=None, schema_overlay_service: 'SchemaOverlayService | None'=None) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py:92` — `TenantOntologyManager.resolve`: `def resolve(self, tenant_id: str, domain: str | None=None) -> TenantContext`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py:49` — `OntologyCache.__init__`: `def __init__(self, redis_client: Any=None) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:629` — `ContextEnvelope`: `class ContextEnvelope(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:549` — `ResolvedIntent`: `class ResolvedIntent(BaseModel)`.
- `packages/ai-parrot/src/parrot/bots/abstract.py:1496` — `AbstractBot.get_client`: `def get_client(self) -> AbstractClient`.
- `packages/ai-parrot/src/parrot/clients/base.py:2112` — `AbstractClient.invoke`: `async def invoke(self, prompt: str, *, output_type: Optional[type]=None, structured_output: Optional[StructuredOutputConfig]=None, model: Optional[str]=None, system_prompt: Optional[str]=None, max_tokens: Optional[int]=None, temperature: float=0.0, use_tools: bool=False, tools: Optional[list]=None) -> InvokeResult`.
- `packages/ai-parrot/src/parrot/registry/capabilities/registry.py:38` — `CapabilityRegistry.__init__`: `def __init__(self, not_for_penalty: float=0.5) -> None`.
- `packages/ai-parrot/src/parrot/registry/capabilities/registry.py:51` — `CapabilityRegistry.register`: `def register(self, entry: CapabilityEntry) -> None`.
- `packages/ai-parrot/src/parrot/registry/capabilities/models.py:37` — `RoutingType`: `class RoutingType(str,Enum)`.
- `packages/ai-parrot/src/parrot/registry/capabilities/models.py:75` — `RouterCandidate`: `class RouterCandidate(BaseModel)`.
- `packages/ai-parrot/src/parrot/registry/capabilities/models.py:89` — `RoutingDecision`: `class RoutingDecision(BaseModel)`.
- `packages/ai-parrot/src/parrot/registry/capabilities/models.py:133` — `RoutingTrace`: `class RoutingTrace(BaseModel)`.
- `packages/ai-parrot/src/parrot/registry/capabilities/models.py:147` — `IntentRouterConfig`: `class IntentRouterConfig(BaseModel)`.
- `packages/ai-parrot/src/parrot/tools/ambient_context.py:32` — `ambient_permission_context`: `def ambient_permission_context() -> Any`.
- `packages/ai-parrot/src/parrot/skills/file_registry.py:28` — `SkillFileRegistry.__init__`: `def __init__(self, skills_dir: Path, learned_dir: Optional[Path]=None, *, max_tokens: Optional[int]=None) -> None`.
- `packages/ai-parrot/src/parrot/skills/file_registry.py:58` — `SkillFileRegistry.load`: `async def load(self) -> None`.
- `packages/ai-parrot/src/parrot/skills/tools.py:412` — `SkillFileToolkit.__init__`: `def __init__(self, file_registry: 'SkillFileRegistry', learned_dir: Optional[Path]=None, max_asset_bytes: int=64 * 1024, *, view_provider: Optional[Callable[[], Any]]=None, on_saved: Optional[Callable[[], Awaitable[None]]]=None, **kwargs) -> None`.
- `packages/ai-parrot/src/parrot/bots/agent.py:41` — `BasicAgent`: `class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin)`.
- `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:130` — `IntentRouterMixin`: `class IntentRouterMixin()`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:83` — `OntologyRAGMixin`: `class OntologyRAGMixin()`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py:29` — `TenantOntologyManager`: `class TenantOntologyManager()`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/cache.py:38` — `OntologyCache`: `class OntologyCache()`.
- `packages/ai-parrot/src/parrot/bots/abstract.py:283` — `AbstractBot`: `class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC)`.
- `packages/ai-parrot/src/parrot/clients/base.py:304` — `AbstractClient`: `class AbstractClient(EventEmitterMixin, ABC)`.
- `packages/ai-parrot/src/parrot/registry/capabilities/registry.py:21` — `CapabilityRegistry`: `class CapabilityRegistry()`.
- `packages/ai-parrot/src/parrot/skills/file_registry.py:16` — `SkillFileRegistry`: `class SkillFileRegistry()`.
- `packages/ai-parrot/src/parrot/skills/tools.py:381` — `SkillFileToolkit`: `class SkillFileToolkit(AbstractToolkit)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:182` — `create_ontology_graph_store`: `def create_ontology_graph_store(backend: str, **options: Any)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:586` — `EnrichedContext`: `class EnrichedContext(BaseModel)`.
- `packages/ai-parrot/src/parrot/registry/__init__.py:12` — `register_agent`: `register_agent = agent_registry.register_bot_decorator`.
- `packages/ai-parrot/src/parrot/registry/capabilities/models.py:50` — `CapabilityEntry`: `class CapabilityEntry(BaseModel)`.
- `packages/ai-parrot/src/parrot/registry/capabilities/models.py:26` — `ResourceType`: `class ResourceType(str, Enum)`.

### Planned dependency contracts

Los imports ontology_agent_support y SQLite vienen de las dependencias. register_agent alias verificado en registry/__init__.py:12; EnrichedContext en schema.py:586; CapabilityEntry/ResourceType en capabilities/models.py:50/:25.

### Does NOT Exist

- CompanyOntologyAgent no existe, ni ontology/router.py. ContextEnvelope no acepta state=vector_only. No ofrecer herramientas libres ni SkillRegistryMixin.
- No se permite añadir un símbolo público fuera de los skeletons aprobados para resolver un hueco; informar el gap.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "agents/ontology_agent.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_ontology_company_agent.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent.configure",
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent.shutdown",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin.configure_router",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._discover_strategies",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._fast_path",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin._build_fallback_prompt",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin._get_permission_context",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin.ontology_process",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin._run_graph_query",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin._build_and_dispatch",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager.resolve",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/cache.py#OntologyCache.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#ContextEnvelope",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#ResolvedIntent",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.get_client",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient.invoke",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/registry.py#CapabilityRegistry.__init__",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/registry.py#CapabilityRegistry.register",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#RoutingType",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#RouterCandidate",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#RoutingDecision",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#RoutingTrace",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#IntentRouterConfig",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#ambient_permission_context",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry.__init__",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry.load",
    "sym:packages/ai-parrot/src/parrot/skills/tools.py#SkillFileToolkit.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent",
    "sym:packages/ai-parrot/src/parrot/bots/mixins/intent_router.py#IntentRouterMixin",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py#TenantOntologyManager",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/cache.py#OntologyCache",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/registry.py#CapabilityRegistry",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry",
    "sym:packages/ai-parrot/src/parrot/skills/tools.py#SkillFileToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#EnrichedContext",
    "sym:packages/ai-parrot/src/parrot/registry/__init__.py#register_agent",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#CapabilityEntry",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/models.py#ResourceType"
  ]
}
```

## Implementation Notes

Async-first, Pydantic v2, logging, tipos/docstrings y helpers privados. No conexiones al importar ni secretos en logs/fixtures. El blueprint es un punto de partida documental: completar todos los FILL IN y no dejar stubs en el código final. Usar Black/ruff para Python tocado.

**Parallel**: true. TASK-6281 crea CompanyPolicyExecutor; su cadena aporta CompanyAgentConfig/CompanySelection/bootstrap (TASK-6279), SQLiteOntologyGraphStore (TASK-6277) y workforce (TASK-6280). Dependencias transitivas no se duplican.

## Implementation Blueprint

### Steps (in order)

1. Componer configuración/servicios e inicializar router — porque la infraestructura ya ofrece traza y ejecución ontológica.
2. Implementar identidad y selección cerrada antes de super — porque el resolver legacy acepta substrings y no es una frontera de autorización.
3. Adaptar recorrido/despacho y todos los fallbacks — porque ninguna salida puede saltar la política.
4. Añadir integración real de cuatro capítulos, dos revisiones y concurrencia — porque el resultado debe depender del grafo y aislar peticiones.

### `agents/ontology_agent.py` (CREATE)

```python
"""Example company agent governed by its SQLite ontology."""
from __future__ import annotations
from pathlib import Path
from contextvars import ContextVar
from typing import Any
from aiohttp import web
from parrot.bots.agent import BasicAgent
from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.knowledge.ontology.mixin import OntologyRAGMixin
from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.knowledge.ontology.cache import OntologyCache
from parrot.knowledge.ontology.schema import ContextEnvelope, EnrichedContext, ResolvedIntent
from parrot.registry import register_agent
from parrot.registry.capabilities.registry import CapabilityRegistry
from parrot.registry.capabilities.models import IntentRouterConfig, RoutingDecision, RoutingType, RouterCandidate, RoutingTrace, CapabilityEntry, ResourceType
from parrot.tools.ambient_context import ambient_permission_context
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.tools import SkillFileToolkit
from ontology_agent_support.models import CompanyAgentConfig, CompanySelection, CompanyPolicy
from ontology_agent_support.bootstrap import bootstrap_company_graph
from ontology_agent_support.policy import CompanyPolicyExecutor

@register_agent("ontology-agent")
class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):
    """Ejemplo SQLite con políticas; ningún toolkit empresarial expuesto al LLM."""
    def __init__(self, company_config: CompanyAgentConfig | None=None, **kwargs: Any) -> None:
        """Configura sin conexiones; desactiva herramientas libres, vector y Redis."""
        kwargs["use_tools"] = False
        kwargs["cache"] = OntologyCache(redis_client=None)
        kwargs["llm_client"] = None
        super().__init__(**kwargs)
        self._company_config = company_config
        # FILL IN: validate/default config from env; no I/O, principal or selection stored on self.
    async def configure(self, app: web.Application | None=None) -> None:
        """Configura bot, seed ready, skills y router."""
        ...  # FILL IN: configure conforme a Scope y AC de esta tarea.
    def _get_permission_context(self) -> dict[str, Any]:
        """Principal ambiente autenticado; no identidad del prompt."""
        ...  # FILL IN: _get_permission_context conforme a Scope y AC de esta tarea.
    def _discover_strategies(self, prompt: str) -> list[RoutingType]:
        """Solo GRAPH_PAGEINDEX."""
        ...  # FILL IN: _discover_strategies conforme a Scope y AC de esta tarea.
    def _fast_path(self, prompt: str, strategies: list[RoutingType], candidates: list[RouterCandidate]) -> RoutingDecision:
        """GRAPH_PAGEINDEX sin cascadas; clasificación empresarial después."""
        ...  # FILL IN: _fast_path conforme a Scope y AC de esta tarea.
    async def ontology_process(self, query: str, user_context: dict[str, Any], tenant_id: str, domain: str | None=None) -> ContextEnvelope:
        """Principal/selección cerrada; super con token; restaura ContextVar en finally."""
        ...  # FILL IN: ontology_process conforme a Scope y AC de esta tarea.
    async def _run_graph_query(self, tenant_ctx: Any, intent: ResolvedIntent, pattern: Any, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Exige patrón declarado, añade binds validados y delega al recorrido existente."""
        ...  # FILL IN: _run_graph_query conforme a Scope y AC de esta tarea.
    async def _build_and_dispatch(self, *, query: str, intent: Any, pattern: Any, tenant_id: str, tenant_ctx: Any, merged_ctx: dict[str, Any], graph_result: list[dict[str, Any]], graph_source: str, cache_key: str) -> ContextEnvelope:
        """Valida política/knowledge; llama ejecutor y adapta resultado; no cache global."""
        ...  # FILL IN: _build_and_dispatch conforme a Scope y AC de esta tarea.
    async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str:
        """Solo indisponibilidad; no llama fuentes ni recuperadores."""
        ...  # FILL IN: _build_fallback_prompt conforme a Scope y AC de esta tarea.
    async def shutdown(self, **kwargs: Any) -> None:
        """Libera recursos y delega shutdown del bot."""
        ...  # FILL IN: shutdown conforme a Scope y AC de esta tarea.
```

**Why**: Componer los mixins existentes mantiene router/traza; los overrides cierran rutas alternativas. ContextVar por llamada evita identidad o selección mutable en self.

### `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` (CREATE)

```python
"""Company ontology agent routing, policy and isolation integration tests."""
from __future__ import annotations
from pathlib import Path
import pytest
from unittest.mock import AsyncMock
from parrot.knowledge.ontology.schema import ContextEnvelope

@pytest.mark.asyncio
async def test_import_and_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Import sin credenciales/Arango/red; configure/ask/shutdown demo con cliente simulado."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_four_chapters_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Router→SQLite→política→skill→tool produce finanzas, RRHH, cuatro tipos laborales y Jira doble."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_selection_and_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin principal, tenant distinto, operación inventada/múltiple/incompleta o multicapítulo no llama fuentes."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_policy_revision_changes_decision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mismo prompt sobre dos bases/revisiones cambia disabled/método/skill y decisión sin cambiar código."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_terminal_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Caída de grafo, skill/fuente ausente, timeout y errores nunca ejecutan rutas libres/PageIndex/vector."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_concurrent_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dos peticiones intercaladas conservan principal, selección y argumentos propios, restaurando ContextVar."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.
```

**Why**: Aislar cada caso con tmp_path y dobles locales: las pruebas no deben consultar servicios externos.

### FILL IN checklist

- [ ] `agents/ontology_agent.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.

## Acceptance Criteria

- [ ] AC6: cambiar política/revisión en otra base cambia decisión con mismo prompt; traza completa observable.
- [ ] AC11/13: aclaración temprana, errores terminales e import/lifecycle demo sin servicios externos.
- [ ] AC12: contexto restaurado tras éxito/error/cancelación y managers aislados.
- [ ] AC4/15: no Arango, provider SDK ni modificación de clients/base.py; solo archivos declarados.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_company_agent.py -q`
- `pytest packages/ai-parrot/tests/bots/test_intent_router_branch.py -q`

## Test Specification

Importar agents/ontology_agent.py mediante importlib desde root derivado de __file__, monkeypatch.syspath_prepend(root/agents). LLM invoke/síntesis doubles, grafo real; Jira doble exacto. Reloj fijo 2026-01-31; cancelar con barreras async. No red.

En worktree, activar el venv compartido y usar `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` para las pruebas declaradas; no ejecutar `uv sync`. Guardar logs bajo `artifacts/logs/FEAT-998/`. Los nuevos tests se crean con esta tarea o proceden de una dependencia explícita; no interpretar su ausencia actual como un skip.

## Agent Instructions

1. Trabajar en el worktree de FEAT-998 con el flujo sdd-start; leer spec y verificar dependencias done en `sdd/tasks/index/ontology-agent.json`.
2. Revalidar contratos y anchors antes de editar. Para archivo creado por dependencia, comprobar el anchor planificado tras su aterrizaje. Informar drift, no inventar APIs.
3. Implementar solo archivos declarados; completar blueprint y Acceptance Criteria. No revertir cambios de otros agentes; adaptar las ediciones al estado de dependencias.
4. Ejecutar Validation Commands, Black/ruff aplicables y registrar evidencia. Commit solo archivos de tarea y estado SDD propio.
5. Cerrar mediante `parrot sdd task close TASK-6282 ontology-agent verified`; no mover task files manualmente.

## Completion Note


- Task: TASK-6282
- Feature: ontology-agent
- Implementation SHA: 5ea24a3dc9e64ad38e11159247b34148eeb452a5
- Closed at (UTC): 2026-12-09T16:00:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 830s · Tokens: n/a |
