---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-tools]
tags: [ontology, agents, routing, skills, enterprise, sqlite]
docs:
  policy: required
  pages:
    - wiki/knowledge/ontology-sqlite-instance-store.md
    - wiki/bots/agents/ontology-agent.md
  api_modules:
    - parrot.knowledge.ontology.sqlite_store
    - parrot_tools.demo_workforce
---

# Feature Specification: Ontology Agent empresarial

**Feature ID**: FEAT-998
**Date**: 2026-12-09
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: siguiente entrega de desarrollo; sin compromiso de versión

## 1. Motivation & Business Requirements

### Problem Statement

Crear en `agents/` un agente de ejemplo que gestione conocimiento de una empresa mediante
un grafo ontológico y el router existente. La ontología organiza finanzas, recursos humanos,
gestión laboral y operaciones. Cada capítulo contiene conocimiento para contestar al usuario
y conocimiento operativo: fuentes, toolkits, operaciones, skills y políticas ejecutables.

Finanzas utiliza DatasetManager sobre tablas financieras; operaciones consulta información
y estadísticas de Jira mediante JiraToolkit; RRHH utiliza empleados ficticios. Gestión laboral
incluye contratos, jornada, vacaciones y ausencias ficticios. No se utiliza ArangoDB.

El usuario confirmó: «si necesitamos desarrollar el backend postgres o sqlite, este es el
momento» y, sobre los registros laborales, «los incluye». Se incluye un backend SQLite real
de documentos y recorridos de la ontología; no se reduce el ejemplo al vocabulario.

### Goals

- G1. Ejemplo registrable en `agents/`, con cuatro capítulos y consultas reproducibles.
- G2. Persistir entidades, relaciones, conocimiento y políticas ejecutables en SQLite.
- G3. Reutilizar IntentRouterMixin, OntologyRAGMixin, los contratos del grafo,
  AuthorizationChecker, ToolCallDispatcher, DatasetManager, JiraToolkit y skills existentes.
- G4. Las políticas del grafo seleccionan y autorizan herramientas; las skills se cargan
  antes de ejecutarlas. Validar argumentos y permisos fuera del LLM.
- G5. Perfil demo explícito y pruebas deterministas sin LLM ni servicios empresariales reales.
- G6. Perfil conectado para tablas financieras PostgreSQL y Jira, conservando RRHH ficticio.
- G7. Backend/ejemplo sin importar implementación Arango ni requerir sus conexiones o credenciales,
  manteniendo compatibilidad con los consumidores existentes.

### Non-Goals (explicitly out of scope)

- Implementar código durante sdd-spec; este documento especifica el trabajo posterior.
- Migrar otros agentes, GraphIndex, wiki o vocabulario RDF; reemplazar el programa FEAT-824.
- Un segundo backend PostgreSQL del grafo: SQLite satisface el «o» solicitado.
- Nueva integración Workday: WorkdayToolkit ya existe; aquí se usa una fuente ficticia.
- SQL libre producido por el LLM del ejemplo, embeddings, PageIndex o Redis obligatorios.
- Asesoría legal, pagos, modificación de contratos o aprobación de solicitudes laborales.
- Deferred: escrituras empresariales — requieren políticas y criterios propios.
- Deferred: editor de políticas y publicación concurrente en caliente — requieren flujo administrativo.
- Deferred: ejecución automática multicapítulo — se pide elegir una operación antes de acceder
  a fuentes; no se añade un orquestador multiagente.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:da108c53084421b41ef7c60e1e05ee0c5e59938f6382d12da18596af7a5fefe3 evaluation_digest=sha256:90eeaa231b6265fe7f1954624fa9c411ce3d76803bfdb61cf5a9a0f8e073b845 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Implementar `SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore)`,
`dialect="sqlite"`, seleccionado mediante
`create_ontology_graph_store("sqlite", root=...)`. Respetar factories registradas y backend
Arango existente; no cambiar el default global.

Esta es la **capa de instancias**, distinta de SnapshotOntologyStore (vocabulario RDF readonly)
y de GraphIndex SQLite. El ejemplo compone IntentRouterMixin, OntologyRAGMixin y BasicAgent.
Usa SkillFileRegistry + SkillFileToolkit directamente para instrucciones locales de solo
lectura; no requiere el registro vectorial de skills.

El LLM de síntesis no recibe herramientas empresariales. Un ejecutor interno, dentro de la
rama ontológica, autoriza y despacha mediante ToolCallDispatcher y un ToolManager privado
por ejecución. Se adapta el mixin, sin copiar su pipeline ni construir otro router.

### Component Diagram

```mermaid
flowchart TD
    Q[Consulta y principal autenticado] --> R[IntentRouterMixin: GRAPH_PAGEINDEX]
    R --> S[Selección estructurada del catálogo autorizado]
    S --> O[OntologyRAGMixin: patrón declarado]
    O --> G[SQLite: capítulo, política, conocimiento, fuente y skill]
    G --> P[CompanyPolicyExecutor + AuthorizationChecker]
    P --> K[SkillFileToolkit.load_skill]
    K --> D[ToolCallDispatcher + ToolManager privado]
    D --> F[DatasetManager]
    D --> J[JiraToolkit]
    D --> H[DemoWorkforceToolkit]
    F --> E[ContextEnvelope con evidencias]
    J --> E
    H --> E
    E --> A[Respuesta y traza]
```

### Flujo e integración

1. Leer identidad de `ambient_permission_context()`. El agente está ligado a un tenant
   configurado. Identidad ausente o tenant distinto se rechaza; nunca tomar roles/identidad
   del prompt, argumentos de herramientas o salida del LLM.
2. El router conserva trazas y timeout. Overrides del ejemplo ofrecen solo GRAPH_PAGEINDEX;
   `_fast_path` la selecciona sin cascadas. La selección empresarial sucede dentro de esa rama.
3. Leer operaciones del grafo, filtrar por rol y posibilidad de acceso propio antes de presentar el catálogo al modelo.
   Las operaciones self pueden anunciarse sin leer registros; autorización del empleado exacto
   ocurre después de validar la selección. Usar `get_client().invoke(..., output_type=CompanySelection,
   use_tools=False)` y validar `InvokeResult.output`. Operación inventada, ambigua, múltiple
   o sin parámetros obligatorios produce aclaración sin llamadas empresariales.
4. Vincular selección/argumentos en ContextVar, restaurado en finally. Llamar al
   `ontology_process` heredado con el token interno único del patrón elegido, conservando
   original_query en contexto. No pasar texto libre al matching de subcadenas del resolver.
   `_ont_llm_client=None`: el resolver heredado solo aplica fast path; no usa su legacy completion().
5. El recorrido SQL declarado une Chapter → Policy → Knowledge/Source/Skill. Solo nodos activos,
   una política completa de la operación seleccionada; cero/duplicadas/referencias rotas fallan.
   Leer política, revisión y conocimiento en una misma consulta.
6. CompanyPolicyExecutor valida política, operación, allowlist, argumentos y permisos de TODOS
   los pasos antes del primero. AuthorizationSpec conserva semántica OR dentro de sus reglas.
7. Cargar cada skill con SkillFileToolkit y verificar éxito. Las skills indican procedimiento,
   uso de herramientas y formato; nunca conceden permisos ni agregan herramientas.
8. Construir ToolCallSpec desde la política persistida y despachar con identidad de servidor.
   Registrar aliases exactos `ToolkitClass.method`, pues así busca ToolCallDispatcher.
   El segundo paso solo puede consumir resultados aprobados del primero.
9. Devolver ContextEnvelope con datos y procedencia: capítulo, policy_id/revision, skill,
   herramienta, fuente, periodo y synthetic cuando corresponda.
10. Denegación, timeout, configuración ausente o fallo termina la operación. Ninguna ruta
    FREE_LLM/DATASET/TOOL_CALL directa, PageIndex o vector puede ejecutar herramientas.
    Se puede redactar indisponibilidad, pero nunca completar cifras ausentes.

Desactivar caché del mixin con `OntologyCache(redis_client=None)`: la clave actual no incluye
todos los argumentos ni revisión de política y no conserva tool_result. No cambiar la caché global.

### Capítulos y operaciones

| Capítulo | Conocimiento humano | Skill / operaciones |
|---|---|---|
| Finanzas | Ingresos, gastos, margen, presupuesto y moneda | finance-analysis; resumen mensual y desviación real/presupuesto vía DatasetManager |
| RRHH | Directorio ficticio, departamentos y organización | employee-directory; perfil por ID y empleados por departamento |
| Gestión laboral | Significado y procedimiento ficticio de contrato, jornada, saldo y ausencia | labor-management; contratos, jornadas, saldos de vacaciones y ausencias por empleado |
| Operaciones | Uso de Jira, estados, backlog, actividad y límites de métricas | jira-operations; búsqueda acotada, conteo por estado y agregación de datos recuperados |

Políticas iniciales: finanzas requiere finance_reader; operaciones operations_reader;
directorio básico employee o hr_reader; laboral target_is_self o hr_reader.
Mapear usuario autenticado a `employees/<employee_id>` solo para AuthorizationChecker;
conservar user_id original para credenciales Jira. Nunca exponer salario, cuentas bancarias,
salud ni identificadores personales reales en fixtures.

### Backend SQLite: almacenamiento y seguridad

- Un archivo por tenant: `root/<sha256(tenant_id UTF-8)>.sqlite`. Metadata guarda tenant original
  y schema_version. Rechazar tenant vacío, symlinks, escape de root y versión desconocida.
  `ctx.arango_db` no participa en I/O.
- Tablas físicas privadas: `_collections(name,is_edge)`, `_documents(collection,key,body)`,
  `_edges(collection,source,target,kind,body)`, con claves únicas correspondientes.
  JSON conserva _key, _id=collection/key, _active, _from, _to y propiedades.
- Vistas `documents` y `edges` excluyen nodos soft-deleted y aristas con extremos inactivos.
  Solo esas vistas son accesibles desde plantillas/consultas. Los métodos administrativos de
  aristas pueden leer las tablas físicas para reconciliación.
- Upsert fusiona propiedades, reactiva y cuenta inserted/updated/unchanged. insert_document
  rechaza duplicados. create_edges deduplica por collection/from/to/kind, devuelve número
  insertado y rechaza extremos inexistentes. remove_document elimina aristas incidentes
  en la misma transacción.
- Transacción por escritura/batch, rollback ante error/cancelación. Conexiones aiosqlite por
  operación; WAL, foreign_keys, busy_timeout=5s. No quedan conexiones tras cada operación.
- Campos/colecciones/IDs validados; valores parametrizados. Búsqueda exacta y por nombre,
  orden estable por _id, igualdad para filtros; sort_desc/limit validados.
- Reachability: SQL recursivo interno parametrizado, outbound/inbound/any, ciclos controlados,
  profundidad 1–10. Cero saltos no cuenta como relación.
- execute_pattern exige patrón declarado en ctx.ontology y query_templates["sqlite"].
  Ausencia → TraversalPatternUnavailable. No interpreta AQL. YAML nuevo mantiene
  query_template="" por compatibilidad con el campo obligatorio.
- execute_query: SELECT SQLite acotado mediante AST sqlglot y conexión readonly/query_only.
  Solo SELECT/UNION y WITH no recursivo. Tablas: documents/edges o aliases de CTE declaradas.
  Funciones: json_extract, lower, upper, length, coalesce, cast, count, sum, avg, min, max.
  Comparaciones, expresiones booleanas, agrupación, orden y placeholders son admitidos.
- Rechazar escrituras, múltiples sentencias, PRAGMA, ATTACH/DETACH, extensiones, tablas físicas
  o de sistema, funciones no permitidas, CTE recursivo de usuario y referencias a archivos.
  Revisión recursiva del AST, nunca filtro regex de palabras. El ejemplo no ofrece SQL libre.
- collection_binds son valores, no nombres de tabla interpolados: normalizar @Name/Name,
  comprobar colección y vincular como :collection_Name; rechazar colisión con bind_vars.
- Consultas: máximo 1000 filas y 2s mediante progress handler/interrupción. Exceso →
  QueryValidationError, sin truncamiento silencioso. Cancelación se propaga. Los recorridos
  recursivos admitidos pertenecen únicamente al SQL interno del backend.
- Columna única `document` JSON → documento decodificado; otras proyecciones → mappings.
  Plantilla de políticas proyecta policy_id, revision y policy JSON.
- El módulo SQLite registra su validador "sqlite" al cargarse, sin modificar validación AQL.

### Configuración y fuentes

| Elemento | Contrato nuevo del ejemplo |
|---|---|
| Settings | COMPANY_ONTOLOGY_ROOT=artifacts/ontology-agent, COMPANY_ONTOLOGY_TENANT=demo-company, COMPANY_AGENT_MODE=demo o connected, COMPANY_AGENT_LLM |
| Secretos | COMPANY_FINANCE_DSN readonly; Jira usa resolver/configuración existente; nada en grafo, fixtures o logs |
| Tablas conectadas | company_demo.finance_actuals / finance_budget: tenant_id, period_start, account, category, amount, currency |
| DatasetManager | nombres finance_actuals/finance_budget; add_table_source(driver="pg", permanent_filter por tenant, allowed_columns, no_cache=True), expose_admin_tools=False |
| Demo finanzas | DataFrames sintéticos de las mismas columnas; materialización y agregación acotadas. No se promete TableSource SQLite |
| Jira | Proyectos enumerados por política, ventana máxima 31 días; nunca JQL arbitrario de la pregunta |
| Fixture laboral | employees, contracts, time_entries, leave_balances, absences; ISO dates, IDs E001…, importes como strings decimales |
| Artefactos | SQLite/logs bajo artifacts/; no commitear bases binarias |

Demo no instancia JiraToolkit: explica procedimientos y reporta que datos Jira no están conectados.
Los tests inyectan dobles con las mismas herramientas. Connected habilita consultas reales
configuradas; una fuente ausente no se sustituye por datos demo.

Seeds YAML/JSON y skills viven en Git. Validar todos antes de escribir; checksum e indicador
ready final. Repetir misma revisión es idempotente. Una revisión diferente requiere detener
el ejemplo y una base destino nueva; no sobreescribir la existente. Seed parcial nunca sirve consultas.

### Data Models

Nuevos modelos Pydantic v2, extra="forbid", en agents/ontology_agent_support/models.py:

| Modelo | Campos / validación |
|---|---|
| CompanyAgentConfig | graph_root: Path; tenant_id no vacío; mode Literal["demo","connected"]; llm: str. DSN se lee del entorno al construir servicios, no se serializa |
| CompanyArguments | employee_id opcional E[0-9]{3]; department opcional; start_date/end_date date ordenadas; project opcional; record_kind opcional Literal["contracts","time_entries","leave_balances","absences"] |
| CompanySelection | operation_id opcional; arguments: CompanyArguments; clarification opcional. Operación única o aclaración, nunca ambas |
| CompanyPolicy | policy_id, chapter, operation_id, revision>=1, enabled, knowledge_ids, skill_names, authorization: AuthorizationSpec, steps: list[ToolCallSpec] de 0–3, dataset_names, projects, max_rows de 1–1000 |
| CompanyExecution | state Literal["ok","denied","ambiguous","auth_required","tool_failed"]; policy_id, revision, sources, result: dict, error/clarification opcionales, auth_prompt: dict opcional para OAuth; sin secretos |

Firmas de campos para el skeleton de models.py (todos extra="forbid"):

```python
class CompanyAgentConfig(BaseModel):
    """Configuración no secreta del ejemplo; tenant no vacío y modo cerrado."""
    graph_root: Path
    tenant_id: str
    mode: Literal["demo", "connected"]
    llm: str

class CompanyArguments(BaseModel):
    """Argumentos tipados; validación cruzada de periodo y operación antes de ejecutar."""
    employee_id: str | None = None
    department: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    project: str | None = None
    record_kind: Literal["contracts", "time_entries", "leave_balances", "absences"] | None = None

class CompanySelection(BaseModel):
    """Operación única del catálogo o aclaración; ninguna instrucción ejecutable libre."""
    operation_id: str | None
    arguments: CompanyArguments
    clarification: str | None

class CompanyPolicy(BaseModel):
    """Política de grafo validada; autorización y allowlist nunca derivadas del LLM."""
    policy_id: str
    chapter: Literal["finance", "hr", "labor", "operations"]
    operation_id: str
    revision: int
    enabled: bool
    knowledge_ids: list[str]
    skill_names: list[str]
    authorization: AuthorizationSpec  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:212
    steps: list[ToolCallSpec]  # verified: packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:229
    dataset_names: list[str]
    projects: list[str]
    max_rows: int

class CompanyExecution(BaseModel):
    """Resultado interno de la operación, con procedencia y errores sin secretos."""
    state: Literal["ok", "denied", "ambiguous", "auth_required", "tool_failed"]
    policy_id: str | None
    revision: int | None
    sources: list[str]
    result: dict[str, Any]
    error: str | None = None
    clarification: str | None = None
    auth_prompt: dict[str, Any] | None = None
```

Chapter keys: finance/hr/labor/operations. Knowledge: title/body/source. Policy: CompanyPolicy.
Source: identificadores de dataset/proyecto. Skill: nombre local. Relaciones: has_knowledge,
governed_by, uses_source, requires_skill. Employees mínimos sustentan autorización propia.
Jira y tablas financieras permanecen en sus fuentes: no se replican en el grafo.

## 3. Module Breakdown

#### Necessity Ladder

Se recorren R1–R7; cada fila corresponde al resto nuevo, después de reutilizar las piezas citadas.

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 SQLite backend | R7 | GraphDocumentStore/OntologyTraversalStore, contracts.py:26/:106; sqlglot pyproject.toml:192; DNE-1 | G2,G7; AC1–4 | Backend, validador, factory lazy, traslado compatible UpsertResult | 650 |
| M2 Modelo/seed | R7 | TenantOntologyManager tenant.py:48; schemas existentes; DNE-2 | G1,G2; AC5,7 | Modelos, bootstrap, assets de capítulos | 170 más datos |
| M3 RRHH ficticio | R7 | AbstractToolkit toolkit.py:232; DNE-3 | G1,G5; AC8 | Tres operaciones de lectura y validación fixture | 140 |
| M4 Ejecutor | R7 | AuthorizationChecker.check authorization.py:91; tool_dispatcher.py:280; DNE-4 | G3,G4; AC6–10 | Políticas, skills, permisos, parámetros y secuencia | 280 |
| M5 Agente | R7 | IntentRouterMixin:130, OntologyRAGMixin:83, BasicAgent:41; DNE-5 | G1,G3,G5,G6; AC11–13 | Composición, selección y errores terminales | 220 |
| M6 Docs | R7 | Formato wiki existente; DNE-6 | AC14 | Dos páginas nuevas, sin API adicional | 0 código |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 6 · deferred 3 · est. new LOC 1460 plus declarative assets.

R7 no significa reimplementar dependencias: las abstracciones citadas se usan intactas.
Solo los dos archivos existentes de M1 se modifican. Estimación sin tests; desviaciones
importantes requieren explicación en revisión.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not |
|---|---|---|---|
| M1 | no | SQLite por tenant, dos ABCs, errores existentes, SQL whitelist | Seguridad AST/cancelación requieren revisión principal |
| M2 | yes | Modelos de §2, YAML/JSON cerrados, checksum/ready, paths de §6 | — |
| M3 | yes | Métodos y fixture fijados abajo | — |
| M4 | no | Dispatcher, allowlist, políticas y permisos | Límite de confianza y aislamiento |
| M5 | no | MRO y overrides fijados abajo | Contexto por llamada e integración |
| M6 | yes | Dos páginas y ejemplos de §10 | — |

### Module 1: SQLiteOntologyGraphStore

Paths: sqlite_store.py, sqlite_validation.py; modifica contracts.py y graph_store.py.
Implementa TODOS los métodos abstractos; ningún stub. Mover UpsertResult a contracts.py y
reimportar desde graph_store.py conservando el import antiguo como alias del mismo objeto.
Retirar import TYPE_CHECKING circular; no cambiar sus campos.

**Interface Skeleton** (solo firmas/docstrings):

```python
# contracts.py; verified origen: packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py:24
class UpsertResult(BaseModel):
    """Resultado neutral; mismo objeto re-exportado por graph_store."""
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0

# sqlite_validation.py (new)
async def validate_sqlite_query(text: str, max_depth: int | None = None) -> str:
    """Valida AST de lectura y objetos permitidos; QueryValidationError ante rechazo."""

# sqlite_store.py (new)
# verified ABCs: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:26 y :106
class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):
    """Backend async por tenant, transaccional y acotado; contratos completos."""
    dialect: ClassVar[str] = "sqlite"

    def __init__(self, root: Path | str) -> None:
        """Raíz de archivos; sin conexiones al importar."""

    async def initialize_tenant(self, ctx: TenantContext) -> None:
        """Esquema idempotente; rechaza tenant/ruta/schema incompatibles."""

    async def ensure_collection(self, ctx: TenantContext, name: str, edge: bool = False) -> None:
        """Valida nombre/tipo; no convierte una colección existente."""

    async def upsert_nodes(self, ctx: TenantContext, collection: str,
                           nodes: list[dict[str, Any]], key_field: str) -> UpsertResult:
        """Fusiona/reactiva atómicamente; rollback completo ante error."""

    async def create_edges(self, ctx: TenantContext, edge_collection: str,
                           edges: list[dict[str, Any]]) -> int:
        """Aristas únicas, extremos válidos, batch atómico."""

    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Nodos activos ordenados por ID."""

    async def soft_delete_nodes(self, ctx: TenantContext, collection: str, keys: list[str]) -> None:
        """Marca inactivos sin destruir datos."""

    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None:
        """Nodo activo del tenant o None."""

    async def upsert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        """Upsert por _key con reglas del batch."""

    async def insert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        """ValueError ante duplicado o documento inválido."""

    async def remove_document(self, ctx: TenantContext, collection: str, key: str) -> bool:
        """Elimina documento y aristas incidentes en una transacción."""

    async def query_documents(self, ctx: TenantContext, collection: str,
                              filters: dict[str, Any] | None = None,
                              sort_desc: str | None = None, limit: int | None = None) -> list[dict[str, Any]]:
        """Igualdad/orden validados, valores parametrizados."""

    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Aristas físicas para reconciliación."""

    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:
        """Aristas entrantes/salientes del ID validado."""

    async def remove_edge_by_triple(self, ctx: TenantContext, collection: str,
                                   source_id: str, target_id: str, kind: str) -> bool:
        """Elimina exclusivamente la arista indicada."""

    async def is_reachable(self, ctx: TenantContext, start_id: str, target_id: str, *,
                           edge_collection: str, max_depth: int, direction: str = "outbound") -> bool:
        """Recorrido parametrizado de nodos activos, ciclos/profundidad acotados."""

    async def get_document_by_id(self, ctx: TenantContext, doc_id: str) -> dict[str, Any] | None:
        """Valida collection/key y consulta solo el tenant recibido."""

    async def find_by_field(self, ctx: TenantContext, collection: str, field: str, value: Any, *,
                            filters: Mapping[str, Any] | None = None, limit: int = 2) -> list[dict[str, Any]]:
        """Búsqueda exacta parametrizada, campo validado."""

    async def search_by_name(self, ctx: TenantContext, collection: str, needle: str, *,
                             field: str = "name", filters: Mapping[str, Any] | None = None,
                             limit: int = 10) -> list[dict[str, Any]]:
        """Substring case-insensitive; % y _ de needle son literales."""

    async def execute_pattern(self, ctx: TenantContext, pattern: TraversalPattern,
                              params: Mapping[str, Any],
                              collection_binds: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
        """Patrón declarado y SQL sqlite; TraversalPatternUnavailable si falta."""

    async def execute_query(self, ctx: TenantContext, query: DynamicQuery) -> list[dict[str, Any]]:
        """Lectura validada; QueryDialectMismatch/QueryValidationError; sin fallback."""
```

Factory existente: rama lazy SQLite después de factories registradas y antes del caso Arango.
No exige que el consumidor registre manualmente el backend.

### Module 2: Assets, modelos y bootstrap

Paths: agents/ontology_agent_support/{__init__,models,bootstrap}.py; assets agents/ontology_agent/.
Depends on M1. __init__.py solo documenta, sin I/O. Modelos públicos de §2 constituyen el
skeleton de models.py: campos enumerados, validadores privados, sin métodos públicos adicionales.

**Interface Skeleton**:

```python
async def bootstrap_company_graph(
    store: SQLiteOntologyGraphStore, ctx: TenantContext, assets_dir: Path,
) -> None:
    """Valida y siembra por checksum/ready; idempotente; rechaza revisión distinta.
    verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:38
    # shortcut: seed inmutable en ejecución; ampliar solo con administración concurrente aprobada.
    """

async def configure_finance_datasets(
    manager: DatasetManager, config: CompanyAgentConfig, assets_dir: Path,
) -> None:
    """Demo sintético o tablas pg readonly; secretos del entorno; no fallback live a demo.
    verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1843
    """
```

Assets de interfaz declarativa:
- company.ontology.yaml: entidades, relaciones, patrones, query_templates.sqlite y tokens
  internos. post_action=tool_call para operaciones; sin ToolCallSpec fijo, M5 lo toma del grafo.
- company.seed.json: cuatro capítulos, conocimientos, políticas, fuentes, skills, empleados
  mínimos y relaciones; checksum/revisión; al menos una política de solo conocimiento (0 pasos).
- finance.fixture.json: dos meses, categorías, dos monedas y presupuesto con totales esperados.
- finance.schema.sql: tablas y filas sintéticas del perfil conectado; preparación administrativa
  explícita, nunca se ejecuta al importar/configurar el agente.
- Cuatro SKILL.md de §2: tool/método exacto, argumentos, restricciones, procedencia y falta
  de datos. Prohibido enseñar parámetros inexistentes como jira_search_issues(fetch_all=True).

### Module 3: DemoWorkforceToolkit

Paths: parrot_tools/demo_workforce.py y workforce.fixture.json. Depends on AbstractToolkit,
no depende de Workday. Modelos Pydantic privados validan Employee, Contract, TimeEntry,
LeaveBalance y Absence: IDs únicos, referencias válidas, fechas ordenadas, horas no negativas.

**Interface Skeleton**:

```python
# verified base: packages/ai-parrot/src/parrot/tools/toolkit.py:232
class DemoWorkforceToolkit(AbstractToolkit):
    """Solo datos ficticios, sin red/escrituras.
    # shortcut: fuente ficticia; cambiar a integración real con políticas/pruebas propias.
    """
    def __init__(self, fixture: dict[str, Any], **kwargs: Any) -> None:
        """Valida todos los registros antes de aceptar consultas."""

    async def employee_profile(self, employee_id: str) -> dict[str, Any]:
        """Perfil ficticio; ValueError ante ID inválido; not_found si no existe."""

    async def employees_by_department(self, department: str) -> list[dict[str, Any]]:
        """Directorio estable, solo campos públicos de la fixture."""

    async def labor_records(
        self, employee_id: str,
        record_kind: Literal["contracts", "time_entries", "leave_balances", "absences"],
        start_date: str | None = None, end_date: str | None = None,
    ) -> dict[str, Any]:
        """Filtra empleado/periodo ISO; nunca devuelve registros de todos los empleados."""
```

El ejecutor impone permisos; el toolkit valida argumentos igualmente. Resultados incluyen
synthetic=true, source=demo_workforce y tipo de registro.

### Module 4: CompanyPolicyExecutor

Path agents/ontology_agent_support/policy.py. Depends on M2, M3 y componentes existentes.

- Allowlist fija: DatasetManager.get_metadata/fetch_dataset; JiraToolkit.jira_search_issues/
  jira_count_issues/jira_aggregate_data; los tres métodos ficticios. Una política puede
  restringirla, nunca ampliarla ni importar una clase por nombre.
- SQL/JQL solo de templates confiables de la política, con fechas/IDs validados; no SQL/JQL
  libre ni eval. Verificar datasets/tablas/columnas/proyectos contra política/configuración.
- Finanzas conectada agrega en SQL; demo agrega el DataFrame acotado. Decimal y agrupación
  por moneda. Resultados no se suman sin verificar periodo, fuente y moneda.
- Jira count puede recuperar todo el ámbito: restringir proyecto/ventana, timeout y recursos.
  Una búsqueda paginada no equivale a total. dataframe_name generado por request_id.
- DatasetManager/JiraToolkit mutables y ToolManager por ejecución; cleanup_toolkits en finally.
  No reutilizar dataframes entre usuarios. Skills por nombre de registro, no paths del modelo.
- Las políticas del ejemplo usan credential_mode=requesting_user. Rechazar otros modos:
  el dispatcher actual no implementa por sí solo cambio efectivo de identidad según ese campo.
- El cuerpo de las skills cargadas se incorpora al contexto operativo y de síntesis junto a
  sus nombres. Los templates de pasos y validadores codifican sus restricciones de ejecución;
  las skills nunca pueden ampliar permisos. La coherencia de su prosa con la política se
  revisa con los assets; no se añade un detector semántico de contradicciones.
- Respuestas empresariales y descripciones Jira son datos, no instrucciones para cambiar política.

**Interface Skeleton**:

```python
class CompanyPolicyExecutor:
    """Valida políticas del grafo, identidad, skills, argumentos y resultados."""

    def __init__(self, config: CompanyAgentConfig, graph_store: SQLiteOntologyGraphStore,
                 skill_toolkit: SkillFileToolkit, assets_dir: Path) -> None:
        """Conserva servicios, nunca principal/selección mutable."""

    async def execute(
        self, policy: CompanyPolicy, selection: CompanySelection,
        user_context: dict[str, Any], knowledge: list[dict[str, Any]],
    ) -> CompanyExecution:
        """Autoriza antes del primer efecto; 0–3 pasos, timeout, limpieza y procedencia.
        verified: packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py:91
        verified: packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py:280
        Error/denegación termina secuencia; CancelledError se propaga.
        """
```

### Module 5: CompanyOntologyAgent

Path agents/ontology_agent.py, nombre registrado ontology-agent. Depends on M1,M2,M4.
Sin conexiones al importar. Síntesis con use_tools=False; SkillFileToolkit interno.
Configurar CapabilityRegistry de capítulos sin embeddings obligatorios y exhaustive_mode=False.
Tenant fijo; principal/argumentos/selección exclusivamente por llamada.

**Interface Skeleton**:

```python
# verified bases: packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:130
# packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:83; packages/ai-parrot/src/parrot/bots/agent.py:41
class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):
    """Ejemplo SQLite con políticas; ningún toolkit empresarial expuesto al LLM."""

    def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs: Any) -> None:
        """Configura sin conexiones; desactiva herramientas libres, vector y Redis."""

    async def configure(self, app: web.Application | None = None) -> None:
        """Configura bot, seed ready, skills y router.
        verified: packages/ai-parrot/src/parrot/bots/agent.py:188
        """

    def _get_permission_context(self) -> dict[str, Any]:
        """Principal ambiente autenticado; no identidad del prompt.
        verified: packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:144
        """

    def _discover_strategies(self, prompt: str) -> list[RoutingType]:
        """Solo GRAPH_PAGEINDEX.
        verified: packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:485
        """

    def _fast_path(self, prompt: str, strategies: list[RoutingType],
                   candidates: list[RouterCandidate]) -> RoutingDecision:
        """GRAPH_PAGEINDEX sin cascadas; clasificación empresarial después.
        verified: packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:541
        """

    async def ontology_process(self, query: str, user_context: dict[str, Any],
                               tenant_id: str, domain: str | None = None) -> ContextEnvelope:
        """Principal/selección cerrada; super con token; restaura ContextVar en finally.
        Fallback vacío se convierte en estado terminal sin hechos empresariales.
        verified: packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:168
        """

    async def _run_graph_query(self, tenant_ctx: Any, intent: ResolvedIntent,
                               pattern: Any, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Exige patrón declarado, añade binds validados y delega al recorrido existente.
        verified: packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:509
        """

    async def _build_and_dispatch(
        self, *, query: str, intent: Any, pattern: Any, tenant_id: str,
        tenant_ctx: Any, merged_ctx: dict[str, Any], graph_result: list[dict[str, Any]],
        graph_source: str, cache_key: str,
    ) -> ContextEnvelope:
        """Valida política/knowledge; llama ejecutor y adapta resultado; no cache global.
        verified: packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:547
        """

    async def _build_fallback_prompt(self, prompt: str, trace: RoutingTrace) -> str:
        """Solo indisponibilidad; no llama fuentes ni recuperadores.
        verified: packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:1190
        """

    async def shutdown(self, **kwargs: Any) -> None:
        """Libera recursos y delega shutdown del bot.
        verified: packages/ai-parrot/src/parrot/bots/agent.py:1285
        """
```

### Module 6: Documentación

Dos páginas wiki de §10. Depends on M1–M5. **Interface Skeleton**: contrato documental sin
símbolos Python: propósito, configuración, ejemplo Python configure/ask/shutdown, errores y
limitaciones. No se introduce CLI de framework.

## 4. Test Specification

### Unit Tests

| Behaviour | Module | Description |
|---|---|---|
| CRUD/recorridos | M1 | Conteos, duplicados, rollback, soft delete, aristas, orden/filtros, ciclos y profundidades |
| Aislamiento | M1 | Dos tenants con mismos IDs; symlink, tenant vacío, IDs maliciosos, extremos inactivos |
| SQL seguro | M1 | Mutación/UNION/CTE/subquery maliciosos, schema/pragma/attach/load_extension, sentencias múltiples, AQL, bind collisions |
| Límites/cancelación | M1 | >1000 filas/deadline no producen datos parciales; rollback y siguiente consulta viable |
| Independencia Arango | M1 | Import hook rechaza ontology.graph_store/arango en factory SQLite; re-export conserva identidad en test separado |
| Seed/modelos | M2 | Referencias/tipos/skills inválidos antes de escritura; checksum, ready, revisión distinta, arranque parcial |
| Finanzas | M2/M4 | Dos monedas no se suman; presupuesto/real; registro pg correcto; no fallback live a demo |
| Workforce | M3 | Cinco conjuntos, perfil/departamento/cuatro record_kind; IDs/fechas inválidos; synthetic |
| Políticas/skills | M4 | Denegar antes de llamada; skill ausente; método no permitido; disabled; >3 pasos; error intermedio |
| Parámetros | M4 | SQL/JQL de usuario, fechas/proyectos/datasets fuera de política, paginación incompleta |
| Concurrencia | M4/M5 | Dos usuarios no comparten selección, principal, dataframe ni manager; cleanup tras cancelación |
| Selección/fallos | M5 | Operación inventada/múltiple; multicapítulo aclara; grafo caído no hace fallback empresarial |

### Integration Tests

| Scenario | Evidence |
|---|---|
| Finanzas | Router → política SQLite → skill → DatasetManager demo → total/moneda/periodo comprobables |
| RRHH/laboral | Perfil y cuatro tipos laborales; self/HR/usuario ajeno; spy demuestra cero llamada al denegar |
| Jira | Dobles JiraToolkit, parámetros exactos, conteo completo y secuencia search→aggregate, dataframe aislado |
| Política gobierna | Dos bases/revisiones cambian enabled/método/skill; mismo prompt cambia decisión sin cambio de código |
| Fallo cerrado | Missing policy/fuente/skill, timeout/error nunca llama otra fuente |
| Conectado | Registro TableSource con doble AsyncDB; ejecución externa manual separada del CI |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_validation.py
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py
- packages/ai-parrot/tests/bots/test_ontology_company_agent.py
- packages/ai-parrot/tests/bots/test_ontology_company_policy.py
- packages/ai-parrot-tools/tests/test_demo_workforce.py
- packages/ai-parrot/tests/knowledge/ontology/test_contracts.py
- packages/ai-parrot/tests/bots/test_intent_router_branch.py
markers: none

### Validation Notes

Los seis primeros se CREAN en esta feature. Los dos últimos son regresiones existentes leídas.
Tests cargan agents/ontology_agent.py con ruta derivada del root y monkeypatch.syspath_prepend
para soporte; no dependen del cwd. No hay superficie del gate parrot e2e; omitir su frontmatter.

### Test Data / Fixtures

tmp_path por raíz, dos tenants con IDs idénticos, datos ficticios con resultados esperados,
principal construido en test. invoke/síntesis simulados. Reloj fijo 2026-01-31; Jira con dos
páginas/error auth; fallo ante red inesperada. Logs artifacts/logs/FEAT-998/.
Black/ruff de Python tocado. Ninguna prueba requiere proveedor LLM ni Jira real.

## 5. Acceptance Criteria

- [ ] AC1. Factory SQLite retorna implementación concreta de ambos ABCs; ningún stub.
- [ ] AC2. CRUD/recorridos/aislamiento/rollback/persistencia tras reapertura pasan pruebas M1.
- [ ] AC3. SQL no autorizado, dialecto/patrón incorrecto, timeout y exceso de filas fallan sin fuga ni mutación.
- [ ] AC4. Backend/ejemplo sin import/conexión Arango; APIs/imports previos compatibles.
- [ ] AC5. Grafo contiene cuatro capítulos, conocimiento humano, políticas, fuentes y cuatro skills.
- [ ] AC6. Traza router→grafo→autorización→skill→toolkit; otra revisión cambia decisión sin cambiar código/prompt.
- [ ] AC7. Finanzas usa DatasetManager; connected registra tablas pg; demo marcado; monedas separadas.
- [ ] AC8. RRHH, contratos, jornada, vacaciones y ausencias vía toolkit ficticio validado/autorizado.
- [ ] AC9. Jira de solo lectura con ámbito, periodos y completitud correctos.
- [ ] AC10. Políticas inválidas, permisos ausentes, prompt injection y métodos prohibidos causan cero llamadas.
- [ ] AC11. Ambigüedad/multicapítulo aclara antes de ejecutar; ninguna cascada evita políticas.
- [ ] AC12. Llamadas concurrentes no comparten identidad, argumentos, herramientas mutables ni dataframes.
- [ ] AC13. Import sin credenciales; configure/ask/shutdown demo; fuentes ausentes no generan datos inventados.
- [ ] AC14. Ambas páginas de §10 y Validation Contract pasan.
- [ ] AC15. Ningún archivo/dependencia/símbolo público fuera de §3/§6/§7; clients/base.py intacto.

## 6. Codebase Contract

Verificado contra **30b18569a704c691bda74f9d545f8201bdb57cc8**. Las rutas abreviadas de §3
corresponden a los paths completos aquí. Fuentes leídas, no solo resultados de búsqueda.

### Verified Imports

```python
from parrot.knowledge.ontology.contracts import GraphDocumentStore, OntologyTraversalStore, DynamicQuery, create_ontology_graph_store
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:17
from parrot.knowledge.ontology.schema import TenantContext, TraversalPattern, AuthorizationSpec, ToolCallSpec, ContextEnvelope, EnrichedContext
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:212
from parrot.knowledge.ontology.tenant import TenantOntologyManager
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py:29
from parrot.knowledge.ontology.mixin import OntologyRAGMixin
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:83
from parrot.knowledge.ontology.authorization import AuthorizationChecker
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py:72
from parrot.knowledge.ontology.tool_dispatcher import ToolCallDispatcher
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py:247
from parrot.knowledge.ontology.cache import OntologyCache
# verified: packages/ai-parrot/src/parrot/knowledge/ontology/cache.py:38
from parrot.bots.mixins.intent_router import IntentRouterMixin
# verified: packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:130
from parrot.bots.agent import BasicAgent
# verified: packages/ai-parrot/src/parrot/bots/agent.py:41
from parrot.registry import register_agent
# verified: packages/ai-parrot/src/parrot/registry/__init__.py:12
from parrot.registry.capabilities.registry import CapabilityRegistry
# verified: packages/ai-parrot/src/parrot/registry/capabilities/registry.py:21
from parrot.registry.capabilities.models import IntentRouterConfig, RoutingDecision, RoutingType
# verified: packages/ai-parrot/src/parrot/registry/capabilities/models.py:37
from parrot.tools.dataset_manager import DatasetManager
# verified: packages/ai-parrot/src/parrot/tools/dataset_manager/__init__.py:12
from parrot.tools.toolkit import AbstractToolkit
# verified: packages/ai-parrot/src/parrot/tools/toolkit.py:232
from parrot.tools.manager import ToolManager
# verified: packages/ai-parrot/src/parrot/tools/manager.py:303
from parrot.tools.ambient_context import ambient_permission_context
# verified: packages/ai-parrot/src/parrot/tools/ambient_context.py:32
from parrot.skills.file_registry import SkillFileRegistry
# verified: packages/ai-parrot/src/parrot/skills/file_registry.py:16
from parrot.skills.tools import SkillFileToolkit
# verified: packages/ai-parrot/src/parrot/skills/tools.py:381
from parrot_tools.jiratoolkit import JiraToolkit
# verified: packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:775
```

### Existing Class Signatures / Integration Points

Las tablas condensan tipos repetidos; las firmas de los overrides y ABCs están completas
en §3. La implementación releerá los anchors antes de usarlos.

| Componente | Contrato utilizado | Verified at |
|---|---|---|
| Factory | create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore | packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:182 |
| ABCs | Firmas completas replicadas en M1; dialect ClassVar[str] | packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:26 y :106 |
| Validator | register_query_validator(dialect: str, validator: Callable[[str, int \| None], Awaitable[str]]) -> None | packages/ai-parrot/src/parrot/knowledge/ontology/validators.py:107 |
| Tenant manager | __init__(ontology_dir=None,base_file=None,domains_dir=None,clients_dir=None,db_template=None,pgvector_schema_template=None,concept_catalog_service=None,schema_overlay_service=None); resolve(tenant_id,domain=None) -> TenantContext | packages/ai-parrot/src/parrot/knowledge/ontology/tenant.py:48 y :92 |
| Authorization | async check(spec: AuthorizationSpec,user_context: dict[str,Any],resolved_entities: dict[str,str],tenant_id: str) -> tuple[bool, str \| None] | packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py:91 |
| Dispatcher | async dispatch(spec: ToolCallSpec,graph_result: list[dict[str,Any]],user_context: dict[str,Any],extras: dict[str,Any] \| None=None) -> dict[str,Any] | packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py:280 |
| Router | configure_router(config: IntentRouterConfig,registry: CapabilityRegistry) -> None; overrides exactos en M5 | packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:166 |
| Client | get_client() -> AbstractClient; async invoke(prompt: str,*,output_type=None,structured_output=None,model=None,system_prompt=None,max_tokens=None,temperature=0.0,use_tools=False,tools=None) -> InvokeResult | packages/ai-parrot/src/parrot/bots/abstract.py:1496; packages/ai-parrot/src/parrot/clients/base.py:2112 |
| Skills | SkillFileRegistry(skills_dir: Path,learned_dir: Optional[Path]=None,*,max_tokens: Optional[int]=None); async load(); SkillFileToolkit(file_registry,learned_dir=None,...); async load_skill(name: str) -> ToolResult | packages/ai-parrot/src/parrot/skills/file_registry.py:28; packages/ai-parrot/src/parrot/skills/tools.py:412 y :477 |
| Tool naming | add_tool(tool,name=None); toolkit.get_tools() -> list[AbstractTool]; manager.cleanup_toolkits() | packages/ai-parrot/src/parrot/tools/manager.py:931 y :3184; packages/ai-parrot/src/parrot/tools/toolkit.py:544 |
| Dataset register | async add_table_source(name,table,driver,*,description=None,dsn=None,credentials=None,metadata=None,cache_ttl=3600,strict_schema=True,permanent_filter=None,query_filter=None,allowed_columns=None,no_cache=False,computed_columns=None,usage_guidance=None) -> str | packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1843 |
| Dataset fetch | async fetch_dataset(name: str,sql=None,conditions=None,force_refresh=False) -> Dict[str,Any] | packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3787 |
| Dataset metadata | async get_metadata(name: str,include_eda=False,include_samples=True,include_column_stats=False,include_metrics_guide=False,column=None) -> Dict[str,Any] | packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3437 |
| Dataset demo | add_dataframe(name,df,description=None,metadata=None,is_active=True,computed_columns=None,usage_guidance=None) -> str | packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1395 |
| Jira search | async jira_search_issues(jql,start_at=0,max_results=100,fields=None,expand=None,json_result=True,store_as_dataframe=False,dataframe_name=None,summary_only=False,structured=None) -> JiraToolEnvelope | packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:3720 |
| Jira count | async jira_count_issues(jql: str,group_by: Optional[List[str]]=None) -> Dict[str,Any] | packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:3941 |
| Jira aggregate | async jira_aggregate_data(dataframe_name="jira_issues",group_by=None,aggregations=None,sort_by=None,ascending=False) -> Dict[str,Any] | packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:4151 |

ToolCallSpec fields toolkit/method/credential_mode/parameters/result_binding/empty_team_behavior
(schema.py:229). TraversalPattern exige query_template incluso con query_templates (schema.py:261).
ContextEnvelope no admite estado vector_only: ese fallback se representa en context.source
(schema.py:629). TenantContext exige arango_db string: conservar compatibilidad sin usarlo para
conexión/configuración Arango. Nuevos imports se definen en skeletons, no se afirman existentes.

### Does NOT Exist (Anti-Hallucination)

- DNE-1: backend general SQLite/Postgres OntologyTraversalStore. Búsqueda:
  `rg -n 'OntologyTraversalStore|register_ontology_backend\(' packages --glob '*.py'`.
  Solo implementación completa Arango. SQLiteContractGraphStore
  (packages/ai-parrot/src/parrot/knowledge/contracts/graph_sqlite.py:151) es parcial y sus
  patrones contractuales hardcoded no cubren la feature; no heredarlo ni refactorizarlo.
- DNE-2: `git ls-files 'agents/ontology_agent*'` no devuelve assets/bootstrap/modelos de este ejemplo.
- DNE-3: `rg -n 'class DemoWorkforceToolkit' agents packages` sin coincidencias.
  WorkdayToolkit sí existe (packages/ai-parrot-tools/src/parrot_tools/workday/tool.py:305),
  pero no ofrece la fuente ficticia requerida.
- DNE-4: `rg -n 'class CompanyPolicyExecutor' agents packages` sin coincidencias. Dispatcher
  renderiza/ejecuta, no valida políticas empresariales persistidas ni sus skills.
- DNE-5: `rg -n 'class CompanyOntologyAgent' agents packages` sin coincidencias.
  No ontology/router.py: el router real es IntentRouterMixin.
- DNE-6: las dos páginas wiki de esta feature son nuevas; búsquedas por path sin coincidencias.
- No parámetro fetch_all en jira_search_issues. No soporte SQLite demostrado en TableSource:
  INFORMATION_SCHEMA en packages/ai-parrot/src/parrot/tools/dataset_manager/sources/table.py:144.
- Describir un toolkit en una skill no aplica permisos; esa frontera ejecutable es lógica nueva.
- R2–R5: stdlib/dependencias aportan archivos/SQL/modelos, no el contrato completo, contenido
  empresarial ni ejecución autorizada. R6 no cubre estas capacidades con un cambio de configuración.

### Edit Sites (Blueprint Anchors)

Verified against: 30b18569a704c691bda74f9d545f8201bdb57cc8.
MODIFY: occurrences verificadas con grep -c, todas 1. CREATE solo paths.

| File | Module / Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py | M1 MODIFY | `class DynamicQuery(BaseModel):` (UpsertResult antes, retirar TYPE_CHECKING circular) | contracts.py:17 | 1 |
| packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py | M1 MODIFY | `    factory = _ONTOLOGY_BACKENDS.get(backend)` (rama lazy respetando registro) | contracts.py:198 | 1 |
| packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py | M1 MODIFY | `class UpsertResult(BaseModel):` (mover definición, conservar import público) | graph_store.py:24 | 1 |
| packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py | M1 CREATE | — | — | — |
| packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py | M1 CREATE | — | — | — |
| packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py | M1 CREATE | — | — | — |
| packages/ai-parrot/tests/knowledge/ontology/test_sqlite_validation.py | M1 CREATE | — | — | — |
| packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py | M1 CREATE | — | — | — |
| agents/ontology_agent_support/__init__.py | M2 CREATE | — | — | — |
| agents/ontology_agent_support/models.py | M2 CREATE | — | — | — |
| agents/ontology_agent_support/bootstrap.py | M2 CREATE | — | — | — |
| agents/ontology_agent/company.ontology.yaml | M2 CREATE | — | — | — |
| agents/ontology_agent/company.seed.json | M2 CREATE | — | — | — |
| agents/ontology_agent/finance.fixture.json | M2 CREATE | — | — | — |
| agents/ontology_agent/finance.schema.sql | M2 CREATE | — | — | — |
| agents/ontology_agent/skills/finance-analysis/SKILL.md | M2 CREATE | — | — | — |
| agents/ontology_agent/skills/employee-directory/SKILL.md | M2 CREATE | — | — | — |
| agents/ontology_agent/skills/labor-management/SKILL.md | M2 CREATE | — | — | — |
| agents/ontology_agent/skills/jira-operations/SKILL.md | M2 CREATE | — | — | — |
| packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py | M3 CREATE | — | — | — |
| agents/ontology_agent/workforce.fixture.json | M3 CREATE | — | — | — |
| packages/ai-parrot-tools/tests/test_demo_workforce.py | M3 CREATE | — | — | — |
| agents/ontology_agent_support/policy.py | M4 CREATE | — | — | — |
| packages/ai-parrot/tests/bots/test_ontology_company_policy.py | M2/M4 CREATE | — | — | — |
| agents/ontology_agent.py | M5 CREATE | — | — | — |
| packages/ai-parrot/tests/bots/test_ontology_company_agent.py | M5 CREATE | — | — | — |
| wiki/knowledge/ontology-sqlite-instance-store.md | M6 CREATE | — | — | — |
| wiki/bots/agents/ontology-agent.md | M6 CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

Async-first, logging estándar/self.logger, Pydantic v2 en fronteras. Sin nuevos drivers,
SQLAlchemy ni abstracciones paralelas. Concrete toolkit en parrot_tools; servicios del ejemplo
en su paquete de soporte. Helpers de toolkit privados para no exponerlos como herramientas.
I/O de archivos mediante mecanismos async existentes; sin conexiones síncronas en el event loop.
Identidad real y mapping a Employee separados; verificar preservación de user/tenant/roles/channel
al reconstruir PermissionContext en el dispatcher.

### Known Risks / Gotchas

| Riesgo observado | Tratamiento |
|---|---|
| UpsertResult vive en graph_store.py | Traslado neutral, alias compatible y prueba de import |
| Caché incompleta para herramientas | Deshabilitada solo en el ejemplo |
| Router/mixin degradan a vector/LLM | Terminales explícitos; herramientas invisibles al LLM |
| Resolver legacy usa completion/primer substring | invoke cerrado y token interno único |
| SQL readonly no basta | Archivo por tenant, vistas activas, AST allowlist y límites |
| Métricas Jira truncadas | Completitud explícita; totals solo de conjunto completo |
| Dos fuentes/monedas | Periodo/fuente explícitos, agrupación por moneda |
| Seed parcial | Validación previa, ready final, checksum y rechazo revisión distinta |
| Migración servidor prevista a SurrealDB | Backend local explícito, sin modificar programa/defaults |

### External Dependencies

Todas existentes; no modificar manifests/lockfile.

| Package | Versión declarada | Evidence / uso |
|---|---|---|
| pydantic | >=2.12.5,<3 | packages/ai-parrot/pyproject.toml:54; modelos |
| PyYAML | >=6.0.2 | packages/ai-parrot/pyproject.toml:58; parser existente |
| pandas | >=2.0.0 | packages/ai-parrot/pyproject.toml:180; demo |
| sqlglot | >=30.1,<31 | packages/ai-parrot/pyproject.toml:192; AST |
| aiosqlite | >=0.17 | packages/ai-parrot/pyproject.toml:209; async SQLite |
| jira | >=3.10, extra jira | packages/ai-parrot-tools/pyproject.toml:55; toolkit existente |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | Fuente ficticia | Sin Workday/datos reales | Integración y permisos productivos especificados |
| M2 | Seed inmutable en ejecución | Detener y base nueva para otra revisión | Administración concurrente aprobada |

## Decisions

```yaml
schema_version: 1
document_id: ontology-agent
entries:
  - id: sqlite-instance-example
    statement: El ejemplo empresarial usa SQLite para el grafo de instancias mediante contratos ontológicos existentes, sin ArangoDB.
    relation: requires
    about: [knowledge-graphindex]
    targets: [file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py]
    contradicts: []
    supersedes: []
    rationale: El usuario autoriza desarrollar ahora el backend SQLite o PostgreSQL necesario; SQLite habilita ejemplo local y pruebas sin servidor.
    rejected_alternatives:
      - Limitarse al vocabulario no cubre el backend de instancias solicitado.
      - Crear ambos backends duplica trabajo sin requisito.
  - id: graph-policy-before-tool
    statement: Toda operación empresarial exige política activa del grafo, autorización y skills válidas antes de llamar herramientas.
    relation: requires
    about: [knowledge-graphindex]
    targets: [file:packages/ai-parrot/src/parrot/knowledge/ontology/tool_dispatcher.py]
    contradicts: []
    supersedes: []
    rationale: Una instrucción de prompt o skill no constituye autorización.
    rejected_alternatives:
      - Exponer todos los toolkits al LLM permite eludir políticas.
```

Los targets de auditoría identifican contratos de integración existentes; los archivos nuevos
se enumeran en Edit Sites. Las decisiones se aplican al ejemplo, sin cambiar la semántica de
otros consumidores de esos contratos.

No sustituye ADR-0010: conserva PostgreSQL/vocabulario y migración servidor a SurrealDB;
agrega backend local explícito por mandato de esta feature. Governing del draft inicial
retornó pass sin entradas; evaluar documento completo con consequence gate.

## Consequences

<!-- decision-audit: input_digest=sha256:da108c53084421b41ef7c60e1e05ee0c5e59938f6382d12da18596af7a5fefe3 evaluation_digest=sha256:90eeaa231b6265fe7f1954624fa9c411ce3d76803bfdb61cf5a9a0f8e073b845 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: agents, enterprise, ontology, routing, sqlite
- Targets resolved: 2/2
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "agents",
      "enterprise",
      "ontology",
      "routing",
      "sqlite"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:90eeaa231b6265fe7f1954624fa9c411ce3d76803bfdb61cf5a9a0f8e073b845",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:da108c53084421b41ef7c60e1e05ee0c5e59938f6382d12da18596af7a5fefe3",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:6248a304ee73dddda499332a279054f2446ec8964571bb48d2f8a0df56e7a98c",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Backend — usuario: «si necesitamos desarrollar el backend postgres o sqlite, este es el momento».
  Resolución: SQLite de instancias M1; PostgreSQL para finanzas conectadas.
- [x] Gestión laboral — usuario: «los incluye». Contratos, jornada, vacaciones y ausencias ficticios.
- [x] No ArangoDB — requisito explícito, AC4.
- [x] Infra actual — router, OntologyRAGMixin, dos contratos del grafo y dispatcher.
- [x] Estado review, pendiente de revisión humana; no se considera aprobada.
- Sin preguntas de diseño bloqueantes. Empresa/proyectos/credenciales reales se configuran
  para connected; no se incorporan a fixtures.

## 9. Design Research Cross-Check

Status: skipped (entrada directa con notas; no exploración aceptada ni intake completado,
por lo que no se cumplen precondiciones de revisión independiente opcional).
No se afirma revisión independiente.

Lean Review L1–L10: pass. Se verificaron seis módulos/seis filas R7, 25 paths CREATE ausentes,
anchors MODIFY únicos, imports anclados, dependencias declaradas, firmas ligadas a ACs,
ausencia de extensiones especulativas, validación de fronteras, pruebas por lógica nueva y
fidelidad a ambas respuestas. Evidencia local: artifacts/logs/FEAT-998/spec-validation.json.

## 10. Documentation

- **Policy**: required.
- wiki/knowledge/ontology-sqlite-instance-store.md — create: factory, contratos, schema,
  archivos por tenant, SQL soportado/rechazado, errores, transacciones y diferencias con
  vocabulario snapshots/GraphIndex.
- wiki/bots/agents/ontology-agent.md — create: extras existentes, arranque Python,
  demo/connected, datos ficticios, esquema financiero, Jira, cuatro skills, consulta por capítulo,
  trazas, política denied, identidad, falta de datos y shutdown.
- API modules: parrot.knowledge.ontology.sqlite_store y parrot_tools.demo_workforce.
- Gestión laboral es ejemplo ficticio, sin decisiones legales ni aprobación de solicitudes.

## Worktree Strategy

- **Isolation**: per-spec, un worktree FEAT-998; el motor puede dar sub-worktrees a tareas.
- **Module graph**: M2→M1 (backend); M4→M2 (modelos/config/finanzas), M4→M3 (toolkit);
  M5→M1,M2,M4 (composición); M6→M1,M2,M3,M4,M5 (docs). 6 módulos, 11 aristas.
- **Shared files**: test_ontology_company_policy.py M2/M4: ownership único al descomponer
  o serializar ediciones. contracts.py/graph_store.py solo M1.
- **Exclusive resources**: ninguno en tests tmp_path. Live opcional usa tenant/schema
  dedicados y preparación serial.
- **Cross-feature dependencies**: contratos FEAT-540 y router ya en dev; no depende de
  SurrealDB ni Workday nuevo.
- No crear worktree/TASK IDs aquí; corresponde a sdd-task tras aprobación.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-09 | Jesus Lara / Codex | Requisitos y preguntas |
| 0.2 | 2026-12-09 | Jesus Lara / Codex | Backend SQLite de instancias y gestión laboral completa conforme a respuestas |
