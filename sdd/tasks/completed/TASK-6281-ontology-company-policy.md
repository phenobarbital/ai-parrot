# TASK-6281: Ejecutor autorizado de políticas y toolkits

**Feature**: FEAT-998 — Ontology Agent empresarial
**Spec**: `sdd/specs/ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6279, TASK-6280
**Assigned-to**: unassigned

## Context

Implementar M4 de la especificación aprobada: Ejecutor autorizado de políticas y toolkits. Esta tarea produce únicamente los archivos declarados y respeta los contratos de §2/§3/§6.

## Scope

**Ladder**: R7 · reuses AuthorizationChecker.check (authorization.py:91), ToolCallDispatcher.dispatch (tool_dispatcher.py:280), DNE-4 · est. 280 LOC

- Validar CompanyPolicy/selección y TODOS los pasos antes del primero: activa, operación coincide, credenciales requesting_user, argumentos tipados, allowlist estática, datasets/proyectos/columnas/periodo permitidos. Cero llamadas empresariales ante rechazo.
- Allowlist: DatasetManager.get_metadata/fetch_dataset; JiraToolkit.jira_search_issues/jira_count_issues/jira_aggregate_data; tres métodos DemoWorkforceToolkit. Nunca importar clase por cadena del grafo ni exponer admin tools.
- Autorizar con AuthorizationChecker preservando OR/default deny. Laboral self requiere mapear principal autenticado a employees/ID solo para autorización; conservar user_id original y tenant/roles/channel para dispatcher/credenciales.
- Cargar skills nombradas mediante SkillFileToolkit.load_skill antes de herramientas; comprobar ToolResult y conservar cuerpo en contexto operativo/síntesis. Skills y resultados no alteran política, permisos ni allowlist.
- Crear ToolManager/toolkits/dataframes por request_id; aliases ToolkitClass.method; ToolCallDispatcher usa graph.rows/graph.team y extras, no graph[0]. Pasos posteriores solo consumen resultados aprobados.
- Finanzas: configurar manager por petición, SQL conectado de templates confiables y agregación pushdown; demo acotado y Decimal por moneda/periodo/fuente. No fusionar resultados incompatibles.
- Jira: import lazy y construcción solo connected, proyecto permitido y ventana <=31 días, tiempo/filas acotados, paginación/completitud explícita; search→aggregate usa dataframe_name único. Demo informa no conectado sin instanciar Jira.
- Traducir errores/OAuth a CompanyExecution sin secretos, mantener auth_prompt seguro, fuentes y policy revision; cleanup_toolkits en finally incluso cancelación (propagar CancelledError). No seguir pasos tras fallo.

**NOT in scope**: funcionalidades fuera de §6, nuevos drivers/dependencias, backend PostgreSQL del grafo, escrituras empresariales, administración de políticas en caliente, Workday real y orquestación multicapítulo automática.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent_support/policy.py` | CREATE | M4: entrega declarada |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` | MODIFY | M4: pruebas |

## Codebase Contract (Anti-Hallucination)

Revalidado al planificar contra `5df2c0673f26fff58b9394bb8c8c6679fc332c2f` mediante lectura/AST de fuentes y conteo de anchors. Los contratos futuros se distinguen expresamente de símbolos existentes.

### Verified Imports

```python
from __future__ import annotations
import logging
import asyncio
from pathlib import Path
from typing import Any
from decimal import Decimal
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.authorization import AuthorizationChecker
from parrot.knowledge.ontology.tool_dispatcher import ToolCallDispatcher
from parrot.knowledge.ontology.schema import ToolCallSpec
from parrot.skills.tools import SkillFileToolkit
from parrot.tools.manager import ToolManager
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.demo_workforce import DemoWorkforceToolkit
from .models import CompanyAgentConfig, CompanyPolicy, CompanySelection, CompanyExecution
from .bootstrap import configure_finance_datasets
```

Procedencia: stdlib para utilidades Python; pydantic/PyYAML/pandas/sqlglot/aiosqlite/aiohttp y pytest ya declarados en pyproject.toml. Imports `parrot.*`/`parrot_tools.*` existentes se verifican en las firmas siguientes. Imports a archivos nuevos de esta tarea o sus predecesoras son **contratos planificados**, no símbolos existentes. Revisar el módulo completo antes de añadir cualquier import no listado.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py:82` — `AuthorizationChecker.__init__`: `def __init__(self, graph_store: OntologyTraversalStore, reports_to_collection: str='reports_to') -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py:91` — `AuthorizationChecker.check`: `async def check(self, spec: AuthorizationSpec, user_context: dict[str, Any], resolved_entities: dict[str, str], tenant_id: str) -> tuple[bool, str | None]`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py:266` — `ToolCallDispatcher.__init__`: `def __init__(self, tool_manager: ToolManager) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py:280` — `ToolCallDispatcher.dispatch`: `async def dispatch(self, spec: ToolCallSpec, graph_result: list[dict[str, Any]], user_context: dict[str, Any], extras: dict[str, Any] | None=None) -> dict[str, Any]`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:212` — `AuthorizationSpec`: `class AuthorizationSpec(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:229` — `ToolCallSpec`: `class ToolCallSpec(BaseModel)`.
- `packages/ai-parrot/src/parrot/skills/tools.py:412` — `SkillFileToolkit.__init__`: `def __init__(self, file_registry: 'SkillFileRegistry', learned_dir: Optional[Path]=None, max_asset_bytes: int=64 * 1024, *, view_provider: Optional[Callable[[], Any]]=None, on_saved: Optional[Callable[[], Awaitable[None]]]=None, **kwargs) -> None`.
- `packages/ai-parrot/src/parrot/skills/tools.py:477` — `SkillFileToolkit.load_skill`: `async def load_skill(self, name: str) -> ToolResult`.
- `packages/ai-parrot/src/parrot/tools/manager.py:931` — `ToolManager.add_tool`: `def add_tool(self, tool: Union[ToolDefinition, AbstractTool], name: Optional[str]=None) -> None`.
- `packages/ai-parrot/src/parrot/tools/manager.py:3184` — `ToolManager.cleanup_toolkits`: `async def cleanup_toolkits(self) -> None`.
- `packages/ai-parrot/src/parrot/tools/toolkit.py:544` — `AbstractToolkit.get_tools`: `def get_tools(self, permission_context: Optional['PermissionContext']=None, resolver: Optional['AbstractPermissionResolver']=None) -> list[AbstractTool]`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:772` — `DatasetManager.__init__`: `def __init__(self, df_prefix: str='df', generate_guide: bool=True, include_summary_stats: bool=False, auto_detect_types: bool=True, policy_guard: Optional['DatasetPolicyGuard']=None, dataplane_guard: Optional['DataPlanePolicyGuard']=None, usage_rules: Optional[str]=None, expose_admin_tools: bool=False, contexts: Optional[Dict[str, List[Any]]]=None, data_catalog: Any=None, **kwargs)`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3437` — `DatasetManager.get_metadata`: `async def get_metadata(self, name: str, include_eda: bool=False, include_samples: bool=True, include_column_stats: bool=False, include_metrics_guide: bool=False, column: Optional[str]=None) -> Dict[str, Any]`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3787` — `DatasetManager.fetch_dataset`: `async def fetch_dataset(self, name: str, sql: Optional[str]=None, conditions: Optional[Dict[str, Any]]=None, force_refresh: bool=False) -> Dict[str, Any]`.
- `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:878` — `JiraToolkit.__init__`: `def __init__(self, server_url: Optional[str]=None, auth_type: Optional[str]=None, username: Optional[str]=None, password: Optional[str]=None, token: Optional[str]=None, oauth_consumer_key: Optional[str]=None, oauth_key_cert: Optional[str]=None, oauth_access_token: Optional[str]=None, oauth_access_token_secret: Optional[str]=None, default_project: Optional[str]=None, credential_resolver: Any=None, workflow_paths: Optional[Dict[str, Union[str, List[str]]]]=None, verify_credentials: bool=True, templates_dir: Optional[Union[str, Path]]=None, templates: Optional[Mapping[str, str]]=None, knowledge_base: Optional[Union[str, Path, JiraKnowledgeBase]]=None, **kwargs)`.
- `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:3720` — `JiraToolkit.jira_search_issues`: `async def jira_search_issues(self, jql: str, start_at: int=0, max_results: Optional[int]=100, fields: Optional[str]=None, expand: Optional[str]=None, json_result: bool=True, store_as_dataframe: bool=False, dataframe_name: Optional[str]=None, summary_only: bool=False, structured: Optional[StructuredOutputOptions]=None) -> JiraToolEnvelope`.
- `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:3941` — `JiraToolkit.jira_count_issues`: `async def jira_count_issues(self, jql: str, group_by: Optional[List[str]]=None) -> Dict[str, Any]`.
- `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:4151` — `JiraToolkit.jira_aggregate_data`: `async def jira_aggregate_data(self, dataframe_name: str='jira_issues', group_by: List[str]=None, aggregations: Dict[str, str]=None, sort_by: Optional[str]=None, ascending: bool=False) -> Dict[str, Any]`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py:72` — `AuthorizationChecker`: `class AuthorizationChecker()`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py:247` — `ToolCallDispatcher`: `class ToolCallDispatcher()`.
- `packages/ai-parrot/src/parrot/skills/tools.py:381` — `SkillFileToolkit`: `class SkillFileToolkit(AbstractToolkit)`.
- `packages/ai-parrot/src/parrot/tools/manager.py:303` — `ToolManager`: `class ToolManager(MCPToolManagerMixin)`.
- `packages/ai-parrot/src/parrot/tools/toolkit.py:232` — `AbstractToolkit`: `class AbstractToolkit(ServerManagedToolkit, ABC)`.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693` — `DatasetManager`: `class DatasetManager(AbstractToolkit)`.
- `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:775` — `JiraToolkit`: `class JiraToolkit(AbstractToolkit)`.

### Planned dependency contracts

Modelos/bootstrap de TASK-6279, backend transitivo y DemoWorkforceToolkit de TASK-6280 son contratos futuros. El test MODIFY se crea por TASK-6279: su anchor es planificado, debe verificarse al ejecutar.

### Does NOT Exist

- CompanyPolicyExecutor no existe. credential_mode del dispatcher no implementa por sí mismo cambio de identidad; rechazar service_account/agent_owner. Jira search no tiene fetch_all.
- No se permite añadir un símbolo público fuera de los skeletons aprobados para resolver un hueco; informar el gap.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "agents/ontology_agent_support/policy.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_ontology_company_policy.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py#AuthorizationChecker.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py#AuthorizationChecker.check",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py#ToolCallDispatcher.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py#ToolCallDispatcher.dispatch",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#AuthorizationSpec",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#ToolCallSpec",
    "sym:packages/ai-parrot/src/parrot/skills/tools.py#SkillFileToolkit.__init__",
    "sym:packages/ai-parrot/src/parrot/skills/tools.py#SkillFileToolkit.load_skill",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.add_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.cleanup_toolkits",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.__init__",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_metadata",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit.__init__",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit.jira_search_issues",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit.jira_count_issues",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit.jira_aggregate_data",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py#AuthorizationChecker",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py#ToolCallDispatcher",
    "sym:packages/ai-parrot/src/parrot/skills/tools.py#SkillFileToolkit",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit"
  ]
}
```

## Implementation Notes

Async-first, Pydantic v2, logging, tipos/docstrings y helpers privados. No conexiones al importar ni secretos en logs/fixtures. El blueprint es un punto de partida documental: completar todos los FILL IN y no dejar stubs en el código final. Usar Black/ruff para Python tocado.

**Parallel**: true. TASK-6279 crea CompanyPolicy/CompanySelection/CompanyExecution, configure_finance_datasets y el archivo de tests compartido; TASK-6280 crea DemoWorkforceToolkit y workforce.fixture.json que el ejecutor consume.

## Implementation Blueprint

### Steps (in order)

1. Implementar preflight de política, identidad y argumentos de todos los pasos — porque denegar después de una lectura ya puede filtrar datos.
2. Cargar skills y construir servicios por petición — porque las instrucciones deben preceder la operación y los managers son mutables.
3. Despachar aliases exactos mediante ToolCallDispatcher — porque ya implementa renderizado y PermissionContext.
4. Normalizar resultados y limpiar en finally — porque errores/cancelación no deben dejar conexiones, dataframes o credenciales reutilizables.
5. Ampliar test compartido tras verificar el anchor del predecesor — porque esa dependencia controla la propiedad del archivo.

### `agents/ontology_agent_support/policy.py` (CREATE)

```python
"""Graph policies authorize bounded company operations."""
from __future__ import annotations
import logging
import asyncio
from pathlib import Path
from typing import Any
from decimal import Decimal
from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
from parrot.knowledge.ontology.authorization import AuthorizationChecker
from parrot.knowledge.ontology.tool_dispatcher import ToolCallDispatcher
from parrot.knowledge.ontology.schema import ToolCallSpec
from parrot.skills.tools import SkillFileToolkit
from parrot.tools.manager import ToolManager
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.demo_workforce import DemoWorkforceToolkit
from .models import CompanyAgentConfig, CompanyPolicy, CompanySelection, CompanyExecution
from .bootstrap import configure_finance_datasets

class CompanyPolicyExecutor():
    """Valida políticas del grafo, identidad, skills, argumentos y resultados."""
    def __init__(self, config: CompanyAgentConfig, graph_store: SQLiteOntologyGraphStore, skill_toolkit: SkillFileToolkit, assets_dir: Path) -> None:
        """Conserva servicios, nunca principal/selección mutable."""
        self.logger = logging.getLogger(__name__)
        self._config = config
        self._graph_store = graph_store
        self._skill_toolkit = skill_toolkit
        self._assets_dir = assets_dir
    async def execute(self, policy: CompanyPolicy, selection: CompanySelection, user_context: dict[str, Any], knowledge: list[dict[str, Any]]) -> CompanyExecution:
        """Autoriza antes del primer efecto; 0–3 pasos, timeout, limpieza y procedencia."""
        ...  # FILL IN: execute conforme a Scope y AC de esta tarea.
```

**Why**: El ejecutor es la frontera determinista: el modelo selecciona una operación, pero nunca concede permisos. Importar JiraToolkit lazy únicamente en modo conectado.

### `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` (MODIFY)

```python
# AFTER module docstring (planned dependency anchor):
# `"""Company seed, finance setup and policy execution tests."""`
# Planned occurrences: 1 in TASK-6279's CREATE blueprint. File does not yet exist at planning time.
# Mandatory execution check after TASK-6279 lands: grep -c 'Company seed, finance setup and policy execution tests.' packages/ai-parrot/tests/bots/test_ontology_company_policy.py
# Preserve existing imports/tests. Add imports after `from __future__ import annotations`;
# append these cases at EOF. Reverify anchor before editing; no invented current line number.

@pytest.mark.asyncio
async def test_preflight_has_zero_business_calls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabled policy, denied user, invalid args, forbidden method/mode or missing skill call no business tool."""
    ...  # FILL IN: parameterized invalid policies and spies; AC10.

@pytest.mark.asyncio
async def test_finance_and_labor_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Known totals per currency, self/HR/other access and four record kinds retain provenance."""
    ...  # FILL IN: real demo DatasetManager/workforce and known independent expectations; AC7/8.

@pytest.mark.asyncio
async def test_jira_scope_and_completeness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Read-only bounded JQL, two pages, complete counts and search→aggregate isolated dataframe."""
    ...  # FILL IN: exact Jira tool doubles and captured args; AC9.

@pytest.mark.asyncio
async def test_cleanup_concurrency_and_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent users have distinct managers/dataframes; error, OAuth and cancel stop later steps and clean up."""
    ...  # FILL IN: barriers, cancellation and finally spies; AC12.
```

**Why**: Serializar con el creador del archivo conserva pruebas de seed y permite ampliar los casos de ejecución sin un segundo archivo fuera de §6.

### FILL IN checklist

- [ ] `agents/ontology_agent_support/policy.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.

## Acceptance Criteria

- [ ] AC6/10: policy→authorization→skill→tool en ese orden; todo rechazo preflight implica cero business calls.
- [ ] AC7–9: finanzas por moneda, laboral propio/HR y Jira acotado/completo con firmas reales.
- [ ] AC12: dos usuarios no comparten manager, principal ni dataframe; cleanup verificado con cancelación.
- [ ] OAuth/error intermedio se devuelve sin ejecutar paso siguiente ni cambiar fuente.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_company_policy.py -q`

## Test Specification

Usar toolkit financiero/workforce reales en demo y Jira doble con métodos exactos. Spies de dispatcher/skills prueban orden, cero llamadas y stop-after-error. Barreras async, no sleeps, para concurrencia; revisar datos de sources/result sin secretos.

En worktree, activar el venv compartido y usar `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` para las pruebas declaradas; no ejecutar `uv sync`. Guardar logs bajo `artifacts/logs/FEAT-998/`. Los nuevos tests se crean con esta tarea o proceden de una dependencia explícita; no interpretar su ausencia actual como un skip.

## Agent Instructions

1. Trabajar en el worktree de FEAT-998 con el flujo sdd-start; leer spec y verificar dependencias done en `sdd/tasks/index/ontology-agent.json`.
2. Revalidar contratos y anchors antes de editar. Para archivo creado por dependencia, comprobar el anchor planificado tras su aterrizaje. Informar drift, no inventar APIs.
3. Implementar solo archivos declarados; completar blueprint y Acceptance Criteria. No revertir cambios de otros agentes; adaptar las ediciones al estado de dependencias.
4. Ejecutar Validation Commands, Black/ruff aplicables y registrar evidencia. Commit solo archivos de tarea y estado SDD propio.
5. Cerrar mediante `parrot sdd task close TASK-6281 ontology-agent verified`; no mover task files manualmente.

## Completion Note


- Task: TASK-6281
- Feature: ontology-agent
- Implementation SHA: a295ed29064c77a62760715e156b7a0990f36e06
- Closed at (UTC): 2026-12-09T15:39:51+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 851s · Tokens: n/a |
