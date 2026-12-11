---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [ontology, agents, tools, policy, identity]
docs:
  policy: required
  pages:
    - wiki/knowledge/ontology-governed-operations.md
    - wiki/bots/agents/ontology-agent.md
  api_modules:
    - parrot.bots.ontology
    - parrot.bots.mixins.ontology_tools
    - parrot.knowledge.ontology.policy
    - parrot.knowledge.ontology.guarded_tools
    - parrot.knowledge.ontology.governed
    - parrot.knowledge.ontology.principal
    - parrot.knowledge.ontology.seed
---

# Feature Specification: OntologyAgent declarativo

**Feature ID**: FEAT-1007
**Date**: 2026-12-10
**Author**: Jesus Lara / Claude
**Status**: approved
**Specification revision**: 0.7 — code-review corrections and reuse contracts
**Target version**: siguiente entrega de desarrollo; sin compromiso de versión

---

## 1. Motivation & Business Requirements

### Problem Statement

`agents/ontology_agent.py` (`CompanyOntologyAgent`) es el ejemplo de un agente gobernado por un
grafo ontológico. Desde el commit `1809203688` funciona con **herramientas guardadas por turno**:
en cada petición lee del grafo las policies que el llamante puede usar, construye solo las
herramientas que esas policies autorizan, envuelve cada una con una guarda que aplica el alcance
de la policy, y se las entrega al LLM para ese turno. El LLM elige y llama herramientas con
function calling normal; al terminar el turno las herramientas se liberan.

Construirlo cuesta 2.676 líneas de Python (601 en el agente y 2.075 en
`agents/ontology_agent_support/`), y casi todo es maquinaria que cualquier agente ontológico
necesita:

- El ámbito de turno: un `ContextVar` por instancia, un gestor de contexto, y los overrides de
  `ask`, `conversation`, `ask_stream`, `execute_llm_call` y `_prepare_stream_request`.
  `invoke()` no está envuelto en el ejemplo; este spec lo añade (decisión de Jesus Lara,
  2026-12-10).
- `PolicyGuardedTool` y `OntologyToolBundle`, que no tienen nada de "empresa demo".
- El catálogo de policies autorizadas, con el filtro por rol y por autoservicio escrito a mano.
- La identidad del llamante, proyectada a mano desde `ambient_permission_context()` y cruzada con
  el fichero de seed en vez de con el grafo.
- El contexto que recibe el modelo (llamante, capítulos, conocimiento, skills, operaciones),
  armado en un `ontology_process` de 130 líneas.
- La siembra del grafo, en un `bootstrap.py` de 778 líneas.

Lo que sí es de dominio está mezclado con lo anterior: qué herramientas da cada capítulo y con qué
guarda está escrito en un `build_ontology_tools` de 180 líneas con una rama por capítulo, y las
descripciones de capítulos y operaciones viven en dos diccionarios de Python.

Además quedan restos del modelo anterior (selector tipado más ejecutor de pasos): 648 líneas de
`CompanyPolicyExecutor` que el agente ya no usa, los modelos `CompanySelection` /
`CompanyArguments` / `CompanyExecution`, nueve patrones de traversal con triggers artificiales
(`__company_op_<op>_<hash>__`) y plantillas de parámetros en cada policy del seed.

Construir un segundo agente ontológico hoy significa copiar ese código.

### Goals

- G1: Qué herramientas concede cada operación, y con qué guardas, se declara una sola vez en el
  YAML de la ontología.
- G2: Una clase `OntologyAgent` en core hace el ciclo completo — identidad, catálogo autorizado,
  herramientas guardadas del turno, contexto para el modelo, liberación — sin código por agente.
- G3: El ámbito de turno es un mixin reutilizable por cualquier bot.
- G4: La identidad del llamante sale solo de la sesión autenticada y de la entidad principal
  declarada en la ontología, resuelta contra el grafo.
- G5: `CompanyOntologyAgent` se migra a `OntologyAgent` conservando su comportamiento observable;
  sirve de prueba de regresión. El código muerto del modelo anterior se elimina.
- G6: Los componentes nuevos hablan solo con el contrato `GraphDocumentStore`; ninguno importa un
  backend concreto.
- G7: Un agente siembra su grafo desde un fichero de seed validado contra la ontología, sin código
  de siembra propio.

### Non-Goals (explicitly out of scope)

- El modelo de selector tipado más ejecutor de pasos. Se sustituyó por herramientas guardadas
  (decisión de Jesus Lara, 2026-12-10); este spec no lo lleva a core.
- Lectura federada desde varios planos de conocimiento. Va en FEAT-1008, que entrega un store
  federado sobre los mismos contratos.
- Cambiar el pipeline no gobernado de `OntologyRAGMixin.ontology_process`.
- Herramientas de escritura: toda herramienta guardada es de solo lectura.
- Impersonación en core: los aliases de identidad quedan exclusivamente en el ejemplo y solo
  en modo demo. El resolver de core nunca sustituye tenant, usuario ni roles de la sesión.
- Ejecutores remotos para herramientas guardadas: las guardas y los recursos pertenecen al
  proceso y al turno; un executor que evite la guarda local se rechaza.
- Deferred: un indicador en `OntologyRAGMixin` para que la sesión gane a `user_context` en su
  pipeline — `OntologyAgent` ya ignora `user_context`; lo justificaría un agente que use el
  pipeline del mixin con identidad gobernada.
- Deferred: recrear una base de datos sembrada con otra revisión — borrar el fichero del tenant es
  propio de SQLite y se queda en el ejemplo; lo justificaría una operación `drop_tenant` en el
  contrato del store.
- Deferred: lenguaje de guardas general — entran tres guardas declarativas y un punto de extensión
  con nombre; lo justificaría una cuarta guarda repetida en dos agentes.
- Deferred: un validador de SQL de solo lectura en core — el del ejemplo se queda como guarda con
  nombre; lo justificaría un segundo agente que exponga SQL.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:4d5ea0990be87793688a5be5b8c8f26901cfaddac4682e5e0bde3c0dd7bfb2ff evaluation_digest=sha256:acbebe11a1914c8f6679b052c76667093245ad0e35a68fb1f68d55190690caad rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

El YAML de la ontología gana dos secciones:

- `governance`: qué entidad guarda las policies, cuál el conocimiento, cuál es la entidad
  principal (el llamante), y qué grupos de operaciones hay.
- `operations`: por operación, su grupo, su descripción, su skill y las herramientas que concede,
  cada una con sus guardas.

El YAML es la única fuente del contrato. El nodo Policy del grafo guarda solo estado de instancia:
identidad, revisión, `enabled`, autorización, referencias de conocimiento, alcance (`scope`) y
`max_rows`. La skill se obtiene exclusivamente de `OperationDef.skill`, nunca de `skill_names`
en el grafo. `governance.group_entity` identifica opcionalmente los documentos de títulos.

Ciclo de un turno:

1. `ask`, `conversation`, `ask_stream` o `invoke` abren un ámbito de turno
   (`OntologyTurnToolsMixin`). `BaseBot.invoke` no pasa por el router ni enlaza la identidad
   del llamante: el mixin es el único propietario de `invoke` y llama al hook protegido
   `OntologyAgent._invoke_in_turn` dentro del ámbito. El hook enlaza la identidad, resuelve el
   contexto y delega a `super()._invoke_in_turn`, que llega a `BaseBot.invoke` sin abrir otro ámbito.
2. El router llama a `OntologyAgent.ontology_process`. `principal_from_ambient()` proyecta la
   sesión autenticada y `PrincipalResolver` la cruza con la entidad principal del grafo. Sin
   identidad válida o con otro tenant: envelope `denied`.
3. `PolicyCatalog.authorized()` lee las policies y devuelve las que el llamante puede usar.
4. `OntologyToolBuilder.build()` construye, solo para esas policies, las herramientas declaradas,
   cada una envuelta en `PolicyGuardedTool`. El resultado es un `OntologyToolBundle`, que queda
   en el ámbito de turno.
5. `build_governed_context()` arma el contexto que recibe el modelo: llamante, fecha, grupos
   autorizados con su conocimiento, skills y operaciones, y la lista de herramientas del turno.
6. Los hooks del mixin entregan al cliente LLM exactamente las herramientas del bundle. El modelo
   elige y llama; cada llamada pasa por su guarda antes de ejecutarse.
7. Al salir del ámbito, el bundle se libera, también si el turno falla o se cancela.

Ningún fallo del camino gobernado degrada a vector o PageIndex: termina en un envelope `denied` o
`tool_failed`. `OntologyAgent._run_graph_pageindex` formatea ese envelope directamente y nunca
delega al fallback del router base. La clasificación interna usa `_invoke_router_llm`, no el
`invoke` público, y llama al cliente por `execute_llm_call` con herramientas e historial vacíos.

Reparto de confianza:

| Dato | Fuente | Quién lo cambia |
|---|---|---|
| Herramientas de cada operación y sus guardas, grupo, descripción, skill | YAML `operations` | Revisión de código |
| Estado de la policy (`enabled`, `revision`, reglas de autorización, `scope`, `max_rows`) | Nodo Policy del grafo | Operación del grafo |
| Identidad, tenant, roles | Sesión autenticada (`ambient_permission_context`) | Host |
| Qué herramienta llamar y con qué argumentos | LLM, comprobado por la guarda en cada llamada | — |

**Guardas.** Tres son declarativas y una es un punto de extensión:

| Guarda | Declaración en la herramienta | Regla al llamar |
|---|---|---|
| alcance | `allowed_from: {<argumento>: <clave de scope>}` | el valor del argumento está en `scope[<clave>]` de las policies que conceden la herramienta |
| autoservicio | `principal_argument: <argumento>` | el valor es la clave de la entidad del llamante, salvo que una policy que concede la herramienta lo autorice por rol |
| tope de filas | `max_rows_argument: <argumento>` | el valor, si viene, no supera `max_rows` |
| con nombre | `guards: [<nombre>]` | la función registrada por el agente para ese nombre |

Cuando varias operaciones autorizadas conceden la misma herramienta, su guarda usa la unión de los
`scope` y el mayor `max_rows`. Antes, el merger comprueba que todos los grants del mismo
`(toolkit, method)` tienen exactamente el mismo `allowed_from`, `principal_argument`,
`max_rows_argument` y lista ordenada de `guards`. Mezclar un grant guardado con otro sin guarda
también es incompatible. Se valida toda la ontología fusionada, no solo las policies del turno;
las diferencias fallan en `configure()` y nunca se resuelven por orden de iteración.

### Component Diagram

```
ask / conversation / ask_stream / invoke
        │  OntologyTurnToolsMixin: abre el ámbito de turno
        ▼
OntologyAgent._run_graph_pageindex (sin fallback)
        ▼
OntologyAgent.ontology_process
        ├─→ principal_from_ambient ─→ PrincipalResolver ──→ GraphDocumentStore.query_documents
        ├─→ PolicyCatalog.authorized / .knowledge ────────→ GraphDocumentStore.get_all_nodes
        ├─→ OntologyToolBuilder.build ──→ toolkit factories ──→ PolicyGuardedTool × N
        │                                  └─→ OntologyToolBundle  (guardado en el ámbito)
        └─→ build_governed_context ──→ ContextEnvelope(state="ok")
        ▼
execute_llm_call / _prepare_stream_request   (OntologyTurnToolsMixin: tools = bundle.tools)
        ▼
LLM ──→ PolicyGuardedTool._execute ──→ guarda ──→ herramienta interna
        ▼
salida del ámbito ──→ OntologyToolBundle.cleanup()
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `OntologyDefinition` / `MergedOntology` | modifies | campos `operations` y `governance`, vacíos por defecto |
| `OntologyMerger` | modifies | fusiona `operations` y `governance` en sus tres puntos de entrada |
| `OntologyRAGMixin` | extends | `OntologyAgent` sobreescribe `ontology_process`; el mixin no cambia |
| `IntentRouterMixin` | modifies / extends | M7 añade `_invoke_router_llm`; el agente sobreescribe ese hook, `_run_graph_pageindex`, `_discover_strategies`, `_fast_path` y `_build_fallback_prompt` |
| `AbstractBot.execute_llm_call` | extends | el mixin de turno fija `tools` y `use_tools` |
| `BaseBot._prepare_stream_request` | extends | el mixin de turno devuelve `RequestToolPreparation(request_tools=…)` |
| `BasicAgent._get_default_tools` | extends | no se cargan herramientas por defecto en el `tool_manager` global |
| `AbstractTool` / `ToolkitTool` | extends / uses | preserva los gates, metadatos de permisos y credenciales, schema y hooks del toolkit; rechaza herramientas de escritura |
| `ToolManager.cleanup_toolkits` | uses | libera los `ToolkitTool` originales en managers locales, incluyendo `_close`; los wrappers no son los propietarios de recursos |
| `AbstractBot._describe_caller` | extends | añade el registro de la entidad principal |
| `IdentityMixin` | extends | rol, objetivo y capacidades salen de ficheros `identity/` |
| `SkillFileToolkit` | uses | carga las skills declaradas en las operaciones YAML autorizadas |
| `CompanyOntologyAgent` (ejemplo) | migrates | pasa a heredar de `OntologyAgent` |

### Data Models

```python
class ToolGrant(BaseModel):
    toolkit: str                              # nombre de una fábrica registrada en el agente
    method: str                               # método del toolkit
    allowed_from: dict[str, str] = {}         # argumento -> clave de GraphPolicy.scope
    principal_argument: str | None = None     # argumento que debe ser la clave del llamante
    max_rows_argument: str | None = None      # argumento acotado por GraphPolicy.max_rows
    guards: list[str] = []                    # guardas con nombre, registradas por el agente

class OperationDef(BaseModel):
    group: str
    description: str
    skill: str | None = None
    tools: list[ToolGrant] = []               # vacío = operación solo de conocimiento

class PrincipalDef(BaseModel):
    entity: str
    user_field: str = "user_id"
    display_fields: list[str] = []

class GovernanceDef(BaseModel):
    policy_entity: str
    knowledge_entity: str
    group_entity: str | None = None           # entidad de títulos; sin inferencia por nombre
    group_title_field: str = "title"
    principal: PrincipalDef | None = None
    groups: dict[str, str] = {}               # grupo -> descripción

class GraphPolicy(BaseModel):                 # documento del nodo Policy
    policy_id: str
    operation_id: str
    revision: int
    enabled: bool
    knowledge_ids: list[str]
    authorization: AuthorizationSpec
    scope: dict[str, list[str]] = {}
    max_rows: int

class Principal(BaseModel):
    user_id: str
    tenant_id: str
    roles: list[str]
    channel: str | None = None
    entity_key: str | None = None             # clave de la entidad principal
    record: dict[str, Any] | None = None      # display_fields de la entidad
    login: dict[str, str] = {}
```

Todos con `model_config = ConfigDict(extra="forbid")`.

Ejemplo de YAML resultante (fragmento):

```yaml
governance:
  policy_entity: Policy
  knowledge_entity: Knowledge
  group_entity: Chapter
  group_title_field: title
  principal: {entity: Employee, user_field: user_id, display_fields: [name, department]}
  groups:
    finance: Read-only finance summaries and budget comparisons by period and currency.
    labor: Self-service or HR-authorized fictional labor records.
    operations: Read-only Jira issue searches within authorized projects.
operations:
  finance_monthly_summary:
    group: finance
    description: actual revenue and expenses per currency for a period
    skill: finance-analysis
    tools:
      - {toolkit: DatasetManager, method: get_metadata, allowed_from: {name: datasets}}
      - {toolkit: DatasetManager, method: fetch_dataset, allowed_from: {name: datasets}, guards: [readonly_sql]}
  labor_records:
    group: labor
    description: contracts, time entries, leave balances or absences of one employee
    skill: labor-management
    tools:
      - {toolkit: DemoWorkforceToolkit, method: labor_records, principal_argument: employee_id}
  jira_search:
    group: operations
    description: lists the Jira issues of a project in a period
    skill: jira-operations
    tools:
      - {toolkit: JiraToolkit, method: jira_search_issues, max_rows_argument: max_results, guards: [jql_projects]}
```

### New Public Interfaces

```python
from parrot.bots.ontology import OntologyAgent

@register_agent(name="ontology-agent")
class CompanyOntologyAgent(OntologyAgent):
    agent_id = "ontology_agent"
    enable_identity = True
    ontology_file = "company.ontology.yaml"
    seed_file = "company.seed.json"
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Operation schema | R7 | `AuthorizationSpec` — verified: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:212`; `OntologyMerger._merge_search_views` as merge model — `merger.py:403`. Does NOT Exist `OperationDef` (query: `git grep -n "class OperationDef" origin/dev -- packages agents`) | G1, AC1, AC2, AC40, AC41 | 4 models, 2 fields ×2, 1 merge method | ~150 |
| M2: Principal | R3 | moves `_get_permission_context` and `_caller_identity` — verified: `agents/ontology_agent.py:337`, `:308`; `ambient_permission_context` — `packages/ai-parrot/src/parrot/tools/ambient_context.py:32`; `GraphDocumentStore.query_documents` — `contracts.py:81`. Does NOT Exist `PrincipalResolver` (query: `git grep -n "class PrincipalResolver" origin/dev -- packages agents`) | G4, AC3, AC4 | 1 model, 1 function, 1 class | ~110 |
| M3: Policy catalog | R3 | moves `_authorized_policies` and `_load_ontology_plane_nodes` — verified: `agents/ontology_agent.py:575`, `:528`; `GraphDocumentStore.get_all_nodes` — `contracts.py:57`. Does NOT Exist `PolicyCatalog` (query: `git grep -n "class PolicyCatalog" origin/dev -- packages agents`) | G2, G6, AC5, AC6, AC39, AC41, AC42 | 1 model, 1 class, 1 exception | ~150 |
| M4: Guarded tools | R3 | adapts `PolicyGuardedTool` and `OntologyToolBundle` — verified: `agents/ontology_agent_support/tools.py:71`, `:116`; `AbstractTool` — `packages/ai-parrot/src/parrot/tools/abstract.py:423`; `AbstractToolkit.get_tools` — `packages/ai-parrot/src/parrot/tools/toolkit.py:544`. `ToolManager.cleanup_toolkits` — `packages/ai-parrot/src/parrot/tools/manager.py:3184` owns resource cleanup; `ToolkitTool` metadata — `toolkit.py:734`. The builder replaces the per-chapter branches of `build_ontology_tools` (`tools.py:248`) with one loop over declared grants | G1, G2, AC7–AC13, AC37, AC40 | 2 adapted classes, 1 builder class, 3 guard builders, 2 type aliases, 1 exception | ~330 |
| M5: Turn scope | R3 | moves `_OntologyTurnState`, `_OntologyTurnScope` and five overrides — verified: `agents/ontology_agent.py:66`, `:72`, `:209`, `:214`, `:219`, `:225`, `:235`; `RequestToolPreparation` — `packages/ai-parrot/src/parrot/bots/base.py:116`; `execute_llm_call` — `packages/ai-parrot/src/parrot/bots/abstract.py:1650` | G3, AC13–AC15, AC33, AC34, AC36 | 1 mixin with protected invoke hook, 2 adapted helpers | ~145 |
| M6: Governed context | R3 | moves the context assembly of `ontology_process` — verified: `agents/ontology_agent.py:446-526`; `EnrichedContext` / `ContextEnvelope` — `schema.py:586`, `:629` | G2, AC16, AC39, AC41 | 1 function | ~100 |
| M7: OntologyAgent | R7 | `IntentRouterMixin` hooks — `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:514`, `:568`, `:1258`; `BasicAgent` — `packages/ai-parrot/src/parrot/bots/agent.py:63`; `IdentityMixin` — `packages/ai-parrot/src/parrot/bots/mixins/identity.py:40`; `TenantOntologyManager` — `tenant.py:29`; `create_ontology_graph_store` — `contracts.py:187`; `assets_dir` / `skills_dir` — `packages/ai-parrot/src/parrot/bots/abstract.py:1602`, `:1618`. Does NOT Exist `OntologyAgent` (query: `git grep -n -E "class OntologyAgent\b" origin/dev -- packages agents`) | G2, G4, AC17–AC21, AC31, AC33–AC36, AC38, AC39, AC43, AC44 | 1 class, 1 protected router hook | ~330 |
| M8: Example migration | R2 | M1–M7 and M10 of this spec | G5, AC4, AC22–AC25, AC43 | YAML sections, agent subclass, toolkit factories and two named guards kept from the example | net −1,850 |
| M9: Documentation | R7 | `wiki/bots/agents/ontology-agent.md` (existing page) | AC26 | 1 new page, 1 updated page | docs |
| M10: Graph seed loader | R7 | `GraphDocumentStore.initialize_tenant` / `ensure_collection` / `upsert_nodes` / `create_edges` / `get_document` / `upsert_document` / `get_all_edges` — verified: `contracts.py:35`, `:39`, `:43`, `:53`, `:65`, `:69`, `:92`. Does NOT Exist `GraphSeedLoader` (query: `git grep -n -E "class GraphSeedLoader\|def load_graph_seed" origin/dev -- packages agents`) | G7, AC27–AC30 | 1 exception, 1 class | ~220 |

Totals: 10 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · moved 5 · new 4 · deferred 4 · est. core implementation LOC ~1,535 (including adapted code), example net −1,850

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | models and fields in §2 Data Models; merge rule in the skeleton | — |
| M2 | yes | projection rules in the skeleton docstrings | — |
| M3 | yes | filter rules in the skeleton docstrings | — |
| M4 | no | — | guard composition across several granting policies is security-relevant |
| M5 | yes | one-scope invoke hook, explicit cancellation completion and ambient marker contracts | — |
| M6 | yes | payload shape in the skeleton | — |
| M7 | no | — | MRO and lifecycle interplay with `IdentityMixin` / `IntentRouterMixin` / `BasicAgent` |
| M8 | no | — | behaviour-preserving migration needs judgement on each ported test |
| M9 | yes | page list in §10 | — |
| M10 | yes | seed layout, validation list and marker protocol in the skeleton docstrings | — |

### Module 1: Operation schema
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py`, `merger.py`
- **Responsibility**: declare operations and governance in the ontology and carry them through the merge.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # schema.py  (modifies; new models placed after ToolCallSpec — verified: schema.py:229)
  class ToolGrant(BaseModel):
      """One tool an operation grants, with its guards. Fields: §2 Data Models.

      Raises ValueError when the same argument appears in more than one of allowed_from,
      principal_argument and max_rows_argument.
      """

  class OperationDef(BaseModel):
      """Contract of one governed operation. Raises ValueError on a duplicate
      (toolkit, method) pair in `tools`."""

  class PrincipalDef(BaseModel):
      """Which entity represents the authenticated caller and how to find it."""

  class GovernanceDef(BaseModel):
      """Entities for policies, knowledge and optional group titles, plus operation groups.
      group_entity=None means titles fall back to the YAML group id. When set, its entity's
      key_field stores that id and group_title_field names the declared title property."""

  class OntologyDefinition(BaseModel):  # verified: schema.py:421
      operations: dict[str, OperationDef] = Field(default_factory=dict)
      governance: GovernanceDef | None = None

  class MergedOntology(BaseModel):  # verified: schema.py:454
      operations: dict[str, OperationDef] = Field(default_factory=dict)
      governance: GovernanceDef | None = None

  # merger.py  (modifies; next to _merge_search_views — verified: merger.py:403)
  class OntologyMerger:
      def _merge_operations(
          self, result: dict[str, OperationDef], layer: dict[str, OperationDef], source: str
      ) -> None:
          """A later layer replaces an operation of the same name whole; no field-level merge."""
      # merge(), merge_definitions(), merge_with_overlay() — all three — pass operations= and
      # governance= (last non-None governance wins) to MergedOntology
      #   — verified: merger.py:84, :136, :252
      # _validate_integrity (verified: merger.py:419) additionally raises OntologyIntegrityError
      # when governance is set and: policy_entity, knowledge_entity, group_entity (if set), or principal.entity is not
      # a declared entity; an operation's group is missing from governance.groups; or when
      # operations is non-empty and governance is None.
      # Also reject an undeclared group_title_field / missing group entity key_field, and
      # incompatible grants for the same (toolkit, method) across the merged operations (§2).
      # Check the final merged ontology, so an overlay replacing a grant cannot bypass this.
  ```

### Module 2: Principal
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/principal.py`
- **Responsibility**: turn the authenticated session into a validated principal bound to its graph entity.
- **Depends on**: M1
- **Interface Skeleton**:
  ```python
  # principal.py  (new)
  class Principal(BaseModel):
      """Authenticated caller. Built only from host-provided facts, never from the query."""

  def principal_from_ambient() -> dict[str, Any]:
      """Project ambient_permission_context() (verified: tools/ambient_context.py:32).

      Returns user_id, tenant_id, sorted roles, channel and login (user_id, username, email
      from session.metadata, non-empty str values only). Returns {} when no context is
      bound, user_id is blank, tenant_id is not a str, or roles is not a collection of str.
      Accepts a context with a .session attribute or a plain dict. Behaviour moved from
      agents/ontology_agent.py:337 and :308.
      """

  class PrincipalResolver:
      def __init__(
          self,
          documents: GraphDocumentStore,       # verified: contracts.py:31
          tenant_ctx: TenantContext,           # verified: schema.py:531
      ) -> None:
          """No aliases or impersonation configuration; uses the authenticated projection."""

      async def resolve(self, projection: Mapping[str, Any]) -> Principal | None:
          """Return the principal, or None for an empty projection or mismatched tenant.

          Validate the projection tenant against tenant_ctx before any graph read. Preserve
          its user_id, tenant_id and roles unchanged. With governance.principal set, read
          the entity with query_documents(collection,
          filters={user_field: user_id}, limit=2) (verified: contracts.py:81); exactly one
          match fills entity_key from the entity's key_field and record (display_fields only),
          otherwise both stay None. Graph roles never replace session roles. Read errors
          propagate to OntologyAgent's terminal failure boundary. Presentation is separate:
          AbstractBot._describe_caller coerces roles to strings and must not validate auth.
          """
  ```

### Module 3: Policy catalog
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py`
- **Responsibility**: list the policies a principal may use and read the knowledge they reference.
- **Depends on**: M1, M2
- **Interface Skeleton**:
  ```python
  # policy.py  (new)
  class PolicyGraphError(ValueError):
      """The policy graph is missing or inconsistent with the YAML contract."""

  class GraphPolicy(BaseModel):
      """Persisted policy document. extra='forbid'; identifiers must be non-blank;
      revision >= 1; 1 <= max_rows <= 1000. Strip only backend-owned underscore metadata
      (_key, _id, _rev, _active, etc.) before validation, not arbitrary business fields.
      skill_names is obsolete and rejected. Reuse AuthorizationSpec, with an additional
      validator allowing only has_role, always and target_is_self; reject same_department
      and target_in_management_chain instead of silently ignoring them. The existing
      AuthorizationChecker requires resolved targets / OntologyTraversalStore and is not
      a catalog-eligibility evaluator. Do not copy its traversal engine into this module."""

  class PolicyCatalog:
      def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
          """Raises PolicyGraphError when the merged ontology has no governance section."""

      async def authorized(self, principal: Principal) -> dict[str, GraphPolicy]:
          """Policies the principal may use, keyed by operation_id.

          Reads get_all_nodes(policy collection) (verified: contracts.py:57). Keeps a policy
          when it is enabled, default_deny is True, its operation_id is a declared operation,
          and at least one rule is: has_role with one of the principal's roles; always; or
          target_is_self while principal.entity_key is set. Raises PolicyGraphError on a
          duplicate operation_id among the kept policies.
          """

      def role_authorized(self, policy: GraphPolicy, principal: Principal) -> bool:
          """True when a has_role or always rule, not target_is_self, authorizes the principal."""

      async def knowledge(self, policies: Iterable[GraphPolicy]) -> dict[str, dict[str, Any]]:
          """Knowledge documents referenced by the policies, keyed by _key, each reduced to
          id, title, body, source. A referenced id with no document is omitted."""

      async def groups(self) -> dict[str, dict[str, Any]]:
          """With governance.group_entity set, read exactly its declared collection via
          get_all_nodes and key rows by its key_field, restricted to governance.groups ids.
          Otherwise return {} without a read. No collection-name heuristics. The context
          reads group_title_field; a missing/blank title or absent row falls back to the
          YAML group id. Titles never affect authorization."""
  ```

### Module 4: Guarded tools
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py`
- **Responsibility**: build, for one turn, the tools the authorized policies grant, each behind its guard.
- **Depends on**: M1, M2, M3
- **Interface Skeleton**:
  ```python
  # guarded_tools.py  (new; adapts agents/ontology_agent_support/tools.py:71 and :116
  #                    to preserve framework gates and use the full toolkit lifecycle)
  Guard = Callable[[dict[str, Any]], None]
  """Raises PermissionError to deny a call, ValueError for a malformed argument."""

  class SourceUnavailable(RuntimeError):
      """Raised by a toolkit factory; str(exc) is a safe, user-visible reason."""

  @dataclass
  class ToolBuildRequest:
      principal: Principal
      policies: Mapping[str, GraphPolicy]      # authorized policies that grant this toolkit
      local_managers: list[ToolManager]        # register resource ownership before an await can fail

  ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]
  """Returns a request-owned AbstractToolkit, never a pooled/shared toolkit. A factory
  registers its resource-owning manager in local_managers before fallible setup awaits;
  it cleans partial acquisitions that cannot yet be registered. No manual lifecycle clone."""

  GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]
  """Builds a named guard for one tool from the policies that grant it."""

  class PolicyGuardedTool(AbstractTool):   # AbstractTool verified: tools/abstract.py:423
      """Wraps a local read-only ToolkitTool; appends 'Ontology policy: <note>'.

      Retain name, args_schema, input_schema when present, return_direct, bound_method,
      _method_name, _from_prefixed_toolkit, _required_permissions, credential_provider and
      an independent copy of routing_meta (including confirmation flags). Keep bound_method
      so the existing server-parameter / tenant-scope gates still find the toolkit owner.
      Reject known write access from inner.access, routing_meta['access'] or effective_access
      of the owning toolkit; never relabel a write operation as read. For legacy built-ins
      without access metadata, the registered factory is the reviewed read-only allowlist.

      Use inherited AbstractTool.execute once for permission checks, credential brokerage,
      schema validation, events and result normalization. _execute runs ontology guards,
      forwards task-local _current_pctx to inner, awaits inner._execute (retaining toolkit
      pre/post hooks and lazy open), and resets the inner context in finally. Do not call
      inner.execute a second time or duplicate the framework gate implementations.
      Preserve the effective tool-output guard configuration. Factory-created inner tools
      with a remote execution route are rejected; the wrapper must also reject a route
      applied later by a dispatching manager, before a remote executor can bypass guards.
      """

      def __init__(self, inner: AbstractTool, guards: Sequence[Guard] = (), *, policy_note: str | None = None) -> None: ...

      def _execution_route(self) -> Any:
          """Delegate to super; raise ValueError for any non-None route. Guarded execution
          is local-only; this hook already runs before execution in AbstractTool.execute."""

  @dataclass
  class OntologyToolBundle:
      tools: list[AbstractTool]
      toolkits: list[AbstractToolkit]
      local_managers: list[ToolManager]
      source_status: dict[str, str]            # group -> 'available' | 'overview_only' | 'unavailable: <reason>'
      authorized_tool_names: list[str]

      async def cleanup(self) -> None:
          """Idempotently await cleanup_toolkits() on each distinct owning local manager.
          Managers own the original ToolkitTools, not PolicyGuardedTool wrappers; each
          toolkit belongs to exactly one manager. Reuse its _close/_opened reset and
          cleanup handling (manager.py:3184), with no separate cleanup()/close() loop.
          Keep a strong reference to one cleanup task. Shield it; if the caller is cancelled
          while awaiting, keep awaiting that same task (also across repeated cancellation)
          until release attempts finish, then re-raise CancelledError. Ordinary cleanup
          errors are logged and isolated; all managers are attempted. Cleanup does not
          suppress cancellation or replace an existing turn exception with a cleanup error.
          Clear resource references after cleanup finishes. Concurrent cleanup callers join
          the same task; managers and toolkits are never closed twice."""

  class OntologyToolBuilder:
      def __init__(
          self,
          ontology: MergedOntology,
          catalog: PolicyCatalog,
          *,
          toolkit_factories: Mapping[str, ToolkitFactory],
          guard_factories: Mapping[str, GuardFactory] | None = None,
      ) -> None:
          """Raises ValueError when a declared ToolGrant names a toolkit with no factory or
          a guard with no factory, or shared grants have incompatible guard declarations
          (§2), including when constructed directly without the merger."""

      async def build(
          self, policies: Mapping[str, GraphPolicy], principal: Principal, *, materialize: bool = True
      ) -> OntologyToolBundle:
          """Tools granted by the authorized policies.

          Grants are grouped by (toolkit, method) across the operations of `policies`. With
          materialize=False no factory is called: authorized_tool_names lists
          '<toolkit>.<method>' and every group with a grant is 'available'.

          Otherwise each needed toolkit is built once through its factory with only the
          policies that grant it. Retain its original ToolkitTools in a local ToolManager
          for lifecycle ownership before publishing wrappers. If the factory already
          registered that owner, reuse it; never register a toolkit in two owners. Only
          wrappers enter bundle.tools and the LLM request, never the originals or owners.
          SourceUnavailable marks the groups of those operations
          'unavailable: <reason>'; any other exception marks them
          'unavailable: source is currently unavailable.' and is logged by type name only.
          A method the toolkit does not expose (matched on the tool's _method_name, else its
          name — verified: tools/toolkit.py:636) is a configuration error, not a silent skip.
          A declared write tool, remote route, or duplicate exposed tool name is also an
          error. Clean all partially built resources before propagating an error or cancellation;
          the agent converts ordinary build errors into a terminal tool_failed envelope.

          Guards of one tool, in order: allowed_from (value in the union of
          policy.scope[key] over granting policies); principal_argument (value ==
          principal.entity_key unless catalog.role_authorized holds for a granting policy);
          max_rows_argument (value absent, or an int that is not a bool and <= the largest
          max_rows); then each named guard. The policy note states the allowed values, the
          self-service rule and the row cap. A group whose authorized operations grant no
          tool is 'overview_only'.
          Guard factories receive the single compatible grant declaration and only policies
          granting that exact (toolkit, method), not every policy sharing its toolkit/group.
          """
  ```

### Module 5: Turn scope
- **Path**: `packages/ai-parrot/src/parrot/bots/mixins/ontology_tools.py`
- **Responsibility**: bind request-local tools to one turn and hand exactly those to the LLM client.
- **Depends on**: M4
- **Interface Skeleton**:
  ```python
  # bots/mixins/ontology_tools.py  (new; moved from agents/ontology_agent.py:66-264)
  @dataclass
  class OntologyTurnState:
      bundle: OntologyToolBundle | None = None
      principal: Principal | None = None
      use_tools: bool = True

  class OntologyTurnScope:
      """Explicit async context manager (__aenter__ / __aexit__): installs a fresh state in
      the ContextVar; on exit resets it and always awaits bundle.cleanup(). Ordinary cleanup
      errors never mask the turn error; cancellation propagates only after release completes.
      Fresh scopes still isolate genuine nested public turns; do not make all scopes reentrant
      merely to work around invoke's MRO. One public invoke opens exactly one scope."""

  class OntologyTurnToolsMixin:
      """Place before the bot class in the MRO. One ContextVar per instance."""

      def _ontology_turn_scope(self) -> OntologyTurnScope: ...
      def _current_turn_state(self) -> OntologyTurnState | None: ...
      async def _set_turn_bundle(self, bundle: OntologyToolBundle) -> None:
          """Store the bundle in the active state, cleaning a previous one; no-op with no state."""

      async def ask(self, *args: Any, **kwargs: Any) -> Any:                    # verified: bots/base.py:1544
      async def conversation(self, *args: Any, **kwargs: Any) -> Any:           # verified: bots/base.py:456
      async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:  # verified: bots/base.py:2515
          """Run super() inside _ontology_turn_scope(). ask_stream keeps the scope open
          until exhaustion or close and explicitly closes the delegated generator in finally."""

      @scoped_permission_context
      async def invoke(self, *args: Any, **kwargs: Any) -> Any:
          """The sole public invoke override: open a fresh scope, capture caller use_tools
          on its state (BaseBot.invoke does not forward that flag to execute_llm_call), then
          await self._invoke_in_turn(*args, **kwargs). Restore identity after cleanup."""

      async def _invoke_in_turn(self, *args: Any, **kwargs: Any) -> Any:
          """Protected extension point; default is await super().invoke(*args, **kwargs).
          M7 overrides this hook, calls super()._invoke_in_turn after routing, and never
          overrides public invoke. That cooperative call skips this mixin's public wrapper
          and reaches BaseBot.invoke with the original scope and bundle still active."""

      async def execute_llm_call(self, client: Any, method: str = "ask", **llm_kwargs: Any) -> Any:
          """verified: bots/abstract.py:1650. Inside a turn: tools = bundle tools,
          use_tools = enable_tools and state.use_tools and the caller's use_tools and bool(tools);
          with no tools, tools = [] and use_tools = False. Set client._permission_context to
          bind_ambient_permission_context(None), the existing ambient marker protocol used
          by BaseBot.ask at :2010; never store the caller object on a shared client. This
          supplies the missing invoke client binding. Outside a turn: unchanged."""

      async def _prepare_stream_request(self, question, *, llm, rendered_history, output_mode,
                                        use_tools, structured_output, ctx=None) -> RequestToolPreparation:
          """verified: bots/base.py:2496. Inside a turn returns RequestToolPreparation(
          use_tools=…, structured_output=structured_output, request_tools=…) by the same
          rule; outside a turn delegates to super()."""

      def _get_default_tools(self, tools, *, use_tools: bool = True) -> list[Any]:
          """verified: bots/agent.py:572. Returns only the tools passed in; the global
          tool_manager gets no default tools."""
  ```

### Module 6: Governed context
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/governed.py`
- **Responsibility**: assemble what the model is told about the caller's authorized ontology.
- **Depends on**: M1, M2, M3, M4
- **Interface Skeleton**:
  ```python
  # governed.py  (new; assembly moved from agents/ontology_agent.py:446-526)
  def build_governed_context(
      *,
      ontology: MergedOntology,
      tenant_id: str,
      principal: Principal,
      policies: Mapping[str, GraphPolicy],
      knowledge: Mapping[str, dict[str, Any]],
      group_titles: Mapping[str, str],
      skills: Mapping[str, str],
      bundle: OntologyToolBundle,
      today: date,
      extra: Mapping[str, Any] | None = None,
  ) -> ContextEnvelope:
      """state='ok', context.source='ontology'.

      graph_context[0] = {caller: {tenant, roles, entity key and record when bound, login
      when present}, today, authorized_groups, **extra}. Then one row per authorized group,
      sorted: group, title, description (governance.groups), source_status, knowledge,
      skills, operations — each operation with policy_id, operation_id, revision,
      description (OperationDef), scope, max_rows and allowed_tools ('<toolkit>.<method>').
      Skill names are the distinct non-None OperationDef.skill values of authorized
      operations; GraphPolicy supplies no skill list. Group titles come from the explicit
      governance.group_entity mapping; a missing title uses the group id. extra must not
      overwrite caller, today or authorized_groups (raise ValueError for reserved keys).
      tool_hint names bundle.authorized_tool_names, or states that no business tool is
      available. metadata: tenant, groups, policy_ids, revisions, operations, skills,
      authorized_tools, source_status.
      """
  ```

### Module 7: OntologyAgent
- **Path**: `packages/ai-parrot/src/parrot/bots/ontology.py`, `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py`
- **Responsibility**: the agent class that wires M1–M6 and M10 into the router and the bot lifecycle.
- **Depends on**: M1–M6, M10
- **Interface Skeleton**:
  ```python
  # bots/ontology.py  (new)
  class OntologyAgent(OntologyTurnToolsMixin, IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent):
      # IdentityMixin verified: bots/mixins/identity.py:40 · IntentRouterMixin: bots/mixins/intent_router.py:133
      # OntologyRAGMixin: knowledge/ontology/mixin.py:83 · BasicAgent: bots/agent.py:63
      """Agent whose business tools are granted per turn by its ontology."""

      ontology_file: str = "ontology.yaml"     # under assets_dir (verified: bots/abstract.py:1602)
      seed_file: str | None = None             # under assets_dir; None seeds nothing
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
          """use_tools defaults to True and drives enable_tools / auto_tool_detection.
          Sets _tenant_id (read by the router — verified: intent_router.py:899). Role, goal
          and capabilities follow IdentityMixin's order; none is set here. Preserve the
          inherited prompt stack: no default rag preset, no duplicate capabilities layer.
          Core accepts no principal_aliases option (reject that key in kwargs explicitly)."""

      async def configure(self, app: web.Application | None = None) -> None:
          """Idempotent. After super().configure() calls _configure_identity() (verified:
          bots/mixins/identity.py:151). Builds TenantOntologyManager over assets_dir, the
          graph store (create_ontology_graph_store — verified: contracts.py:187), calls
          seed_graph, loads skills from skills_dir (verified: bots/abstract.py:1618; a rejected
          skill raises ValueError), builds resolver / catalog / tool builder, registers one
          CapabilityEntry per governance group and calls configure_router (verified:
          intent_router.py:169). Raises ValueError when the merged ontology has no governance
          or no operations. Validate each OperationDef.skill against the loaded registry;
          an absent or rejected named skill is a configuration error. Reuse one internal
          SkillFileToolkit and load only authorized operations' skills per turn; do not
          register its discovery/write tools as global business tools.
          Logs one warning per (operation, toolkit, method) whose ToolGrant
          declares no guard of any kind and no named guard; the grant stays valid."""

      async def _invoke_in_turn(self, question: str, *, permission_context: Any = None, **kwargs: Any) -> AIMessage:
          """Governed hook inside the scope already opened by M5; no second scope and no
          public invoke override. Bind the caller with bind_ambient_permission_context(
          permission_context) (as ask does — bots/base.py:1763); None preserves an enclosing
          identity under the existing protocol. The decorator on M5 restores it on exit.
          Await _resolve_routed_context(question) (verified: intent_router.py:415); return
          the direct reply through _build_direct_skill_response (verified: bots/base.py:1347)
          when there is one; otherwise calls super()._invoke_in_turn(question,
          vector_context=<routed context>, **kwargs) — BaseBot.invoke forwards kwargs to create_system_prompt (verified:
          bots/base.py:1157; vector_context parameter — bots/abstract.py:5033). A caller-supplied
          vector_context is discarded. Without a bound identity the envelope is `denied` and
          the call runs with no tools. Unconfigured routing returns a terminal unavailable
          context, never an unrouted prompt. BaseBot retains history, input/output guardrails
          and finalization; do not duplicate that turn implementation."""

      async def _invoke_router_llm(self, prompt: str) -> Any:
          """Classification-only callback. Enter get_client(), then execute_llm_call(client,
          'ask', prompt=prompt, history=[], tools=[], use_tools=False). Do not invoke the
          public agent, run ontology_process, load/persist conversation history, or bind a
          second turn scope. Reuse the parent router's prompt, timeout, isolated_skill_scope
          and _parse_invoke_response; this hook only changes how the classification is called."""

      async def seed_graph(self, store: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
          """Runs GraphSeedLoader (M10) on seed_file when set; StaleSeedError propagates."""

      def context_extra(self) -> dict[str, Any]:
          """Extra keys for graph_context[0]; {} by default."""

      def _get_permission_context(self) -> dict[str, Any]:
          """principal_from_ambient() without the login mapping."""

      async def _resolve_principal(self, projection: Mapping[str, Any]) -> Principal | None:
          """Delegate to PrincipalResolver.resolve. Called only after the agent validates
          the authenticated projection and tenant. Core never rewrites identity/roles;
          the example may override this hook for explicitly enabled demo impersonation."""

      def _describe_caller(self) -> dict[str, Any]:   # verified: bots/abstract.py:5208
          """super() plus the principal entity record from the current turn state when
          bound. Keep authenticated user/tenant/roles from super; a demo assumed principal
          is separately labeled. This is presentation only, never authorization input."""

      @staticmethod
      def _is_ontology_enabled() -> bool:   # overrides mixin.py:747
          """Always True: the class is ontology-governed by definition."""

      def _discover_strategies(self, prompt: str) -> list[RoutingType]:   # verified: intent_router.py:514
          """[RoutingType.GRAPH_PAGEINDEX] when governed_only, else super()."""

      def _fast_path(self, prompt, strategies, candidates) -> RoutingDecision:  # verified: intent_router.py:568
          """Confidence-1.0 graph decision when governed_only, else super()."""

      async def _build_fallback_prompt(self, prompt, trace) -> str:   # verified: intent_router.py:1258
          """Fixed 'information unavailable; no operation was executed' text when governed_only."""

      async def _run_graph_pageindex(self, prompt: str, candidates: list[RouterCandidate]) -> str:
          """Call ontology_process once and reuse _format_envelope_context /
          _format_non_ok_envelope for rendering. Catch ordinary exceptions across projection,
          principal resolution, catalog, skills, building and rendering; log type only and
          return a fixed terminal tool_failed context. Empty/disabled/not_configured results
          are terminal unavailable results too. Never call super()._run_graph_pageindex,
          direct graph.query or PageIndex. CancelledError propagates after scope cleanup.
          This boundary applies even when governed_only=False selects the graph strategy;
          terminal results must be nonempty so the router cannot cascade after a denial."""

      async def ontology_process(
          self, query: str, user_context: dict[str, Any], tenant_id: str, domain: str | None = None
      ) -> ContextEnvelope:   # overrides mixin.py:168
          """Steps 2–5 of §2 Overview. query, user_context and domain are ignored. Denies
          when no authenticated projection is bound, when tenant_id or the original session
          tenant differ from the agent tenant (before resolving aliases or reading graphs),
          or when no policy is authorized. Validate the resolved principal tenant again;
          store principal in the current turn state for presentation. Catch ordinary errors
          from every stage, including resolver/skills/named guards and context construction,
          and return state='tool_failed' with a fixed message. Clear and release any bundle
          on denied/failed outcomes so tools cannot survive a previous successful route.
          Tools are materialized only
          inside an active turn scope with enable_tools; otherwise the bundle is built with
          materialize=False. Never returns a vector-sourced context."""

      async def shutdown(self, **kwargs: Any) -> None:
          """Clean the skill toolkit, deactivate routing, delegate to super()."""

  # bots/mixins/intent_router.py  (small modification owned by M7)
  class IntentRouterMixin:
      async def _invoke_router_llm(self, prompt: str) -> Any:
          """New protected hook: default delegates to the existing self.invoke(prompt),
          returning None if invoke is absent. _llm_route uses this hook instead of capturing
          self.invoke; all prompt building, timeout, error handling and parsing stay in place.
          Non-ontology agents retain current behavior; OntologyAgent overrides only the call."""
  ```

### Module 8: Example migration
- **Path**: `agents/ontology_agent.py`, `agents/ontology_agent/company.ontology.yaml`,
  `agents/ontology_agent/company.seed.json`, `agents/ontology_agent_support/`,
  `examples/ontology_agent/run_test_script.py`
- **Responsibility**: express the company example with M1–M7 and M10 and delete what they replace.
- **Depends on**: M7
- **Interface Skeleton**:
  ```python
  # agents/ontology_agent.py  (rewritten)
  @register_agent(name="ontology-agent")
  class CompanyOntologyAgent(OntologyAgent):
      """Keeps: env-driven CompanyAgentConfig; seed_file; a seed_graph override that recreates
      a stale demo database and retries; context_extra() returning {'mode': …}; toolkit and
      guard factories from tools.py. COMPANY_DEMO_PRINCIPALS stays example-only and is still
      rejected by CompanyAgentConfig outside mode='demo' (models.py:58)."""

      async def _resolve_principal(self, projection: Mapping[str, Any]) -> Principal | None:
          """Use super for normal requests. Only mode='demo' + channel='http' + configured
          demo_principals may use _resolve_demo_principal. The core caller already checked
          the original session tenant; repeat that check in the helper for direct calls.
          No alias may change tenants. Log a warning for demo impersonation, retain original
          login for attribution, and label the assumed identity separately in caller output."""

  # agents/ontology_agent_support/bootstrap.py (keeps domain-only demo identity handling)
  async def _resolve_demo_principal(
      config: CompanyAgentConfig, resolver: PrincipalResolver,
      documents: GraphDocumentStore, tenant_ctx: TenantContext,
      projection: Mapping[str, Any],
  ) -> Principal | None:
      """Validate demo mode, HTTP channel and original tenant; resolve the mapped Employee
      by key or user_id against the graph, rejecting missing/ambiguous matches. Only this
      example helper may assume the employee's user_id/roles; never change tenant_id.
      Delegate normal entity binding to resolver.resolve with the derived demo projection.
      No seed-file identity lookup, no core aliases/roles_field. Non-demo requests use the
      original projection. Invalid aliases fail terminally before tools are built."""

  # agents/ontology_agent_support/tools.py  (rewritten; PolicyGuardedTool, OntologyToolBundle
  #                                          and build_ontology_tools are removed)
  def company_toolkit_factories(config: CompanyAgentConfig, assets_dir: Path) -> dict[str, ToolkitFactory]:
      """DatasetManager (configure_finance_datasets), DemoWorkforceToolkit (workforce fixture)
      and JiraToolkit; the Jira factory raises SourceUnavailable outside connected mode and
      appends its local ToolManager to the request."""

  def company_guard_factories() -> dict[str, GuardFactory]:
      """'readonly_sql' (kept: _validate_readonly_sql) and 'jql_projects' (kept:
      _extract_jql_projects and the negated-project rule; allowed projects = the union of
      scope['projects'])."""
  ```
  - YAML: add `governance` and `operations`; remove the nine `traversal_patterns` and their
    `__company_op_*__` triggers.
  - Seed: policies drop `steps`, `chapter`, `dataset_names`, `projects` and `skill_names`; scopes
    become `scope.datasets` / `scope.projects`, and `OperationDef.skill` is the sole skill
    selector. Remove obsolete policy-to-skill edges as runtime selectors; unrelated Skill
    documents may remain as knowledge. Seed `revision` is bumped.
  - Deleted: `agents/ontology_agent_support/policy.py` (the unused `CompanyPolicyExecutor`);
    `CompanyArguments`, `CompanySelection`, `CompanyPolicy` and `CompanyExecution` in `models.py`;
    `packages/ai-parrot/tests/bots/test_ontology_company_policy.py`, whose 11 tests exercise only
    the deleted executor — each denial it covers is re-expressed as a guard test in M4.
  - `bootstrap.py` drops the seed models, `_validate_seed`, `_validate_step_parameters`,
    `_validate_policy_authorization` and `_seed_company_graph`; it keeps the finance fixture
    validation, `configure_finance_datasets` and the SQLite stale-database removal, and passes its
    finance/skill digest to the loader as `extra_checksum`.
  - YAML: `governance.group_entity: Chapter`, `group_title_field: title`; core never hardcodes
    `chapters`. Identical shared grants are explicit across operations and checked by M1.
  - Preserve the inherited tools-bearing prompt stack and identity hot reload. Do not select
    `rag`, duplicate prompt layers, or move company descriptions into core.
  - Intended safety corrections to demo parity: reject cross-tenant aliases, preserve inner
    tool gates, and finish resource cleanup before cancellation returns. Keep the existing
    demo-mode rejection test and add the tenant-mismatch regression.
  - `examples/ontology_agent/run_test_script.py` stops importing `CompanySelection`.

### Module 9: Documentation
- **Path**: `wiki/knowledge/ontology-governed-operations.md`, `wiki/bots/agents/ontology-agent.md`
- **Responsibility**: document the YAML sections, the turn cycle, the guards and how to build an agent.
- **Depends on**: M7, M8

### Module 10: Graph seed loader
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/seed.py`
- **Responsibility**: validate a seed file against the merged ontology and write it to the graph idempotently.
- **Depends on**: M1, M3
- **Interface Skeleton**:
  ```python
  # seed.py  (new)
  class StaleSeedError(ValueError):
      """The tenant graph was seeded from another revision or checksum."""

  class GraphSeedLoader:
      def __init__(self, documents: GraphDocumentStore, tenant_ctx: TenantContext) -> None: ...
      # GraphDocumentStore verified: contracts.py:31

      async def load(self, seed_path: Path, *, extra_checksum: str | None = None) -> bool:
          """Seed the tenant graph; return False when this seed was already published.

          Seed layout (JSON object): `revision` (int >= 1), `relations` (edge collection ->
          list of {_from, _to, ...}), and every other key a node collection -> list of
          documents. Read off the event loop.

          Validation, all before the first write, each failure a ValueError:
          - every node key is the `collection` of a declared entity, every relations key the
            `edge_collection` of a declared relation;
          - each document has its entity's key_field, unique within the collection, and
            every property declared `required`;
          - each edge endpoint `<collection>/<key>` names a seeded document of the
            relation's from/to entity;
          - when governance is set, each document of the policy entity validates as
            GraphPolicy, its operation_id is a declared operation and unique in the seed,
            and every scope key an operation's allowed_from names is present in its policy;
          - reject conflicting edge payloads for the same (collection, _from, _to), because
            Arango deduplicates by endpoints while SQLite also considers kind. Normalize
            exact duplicate edges once. Reject seed business data in reserved bootstrap_state.

          Protocol: checksum = sha256 over canonical seed JSON, the merged ontology (without
          layers and merge_timestamp) and extra_checksum. A state document in collection
          `bootstrap_state`, key `seed`, holds {revision, checksum, ready}.
          After complete validation, initialize_tenant and ensure_collection(bootstrap_state)
          provide the existing backends' prerequisites for get_document. These idempotent
          storage-provisioning calls may run on repeated/stale loads; no seed document or
          edge is mutated until the marker has been checked. Same revision and
          checksum with ready=True → return False. Different revision or checksum →
          StaleSeedError, no seed/state document or edge changed. Otherwise write ready=False
          and read it back; if not confirmed, abort. Ensure entity/relation collections,
          upsert nodes by key_field, and create edges.

          Awaiting writes is insufficient: Arango upsert_nodes and create_edges can return
          after partial failure (graph_store.py:564-584, :648-667). Before publication, read
          back each expected node via get_document and edges via get_all_edges, matching
          endpoint identity and every seed-supplied payload field (ignore only additional
          backend metadata). Existing edges count as success, so created-count equality is
          not a valid replay check. Missing or divergent persisted data raises ValueError;
          keep ready=False and permit retry of the same checksum. Then write ready=True as
          the last write and read back its revision/checksum/ready to confirm publication.
          Any read/verification failure aborts; never infer readiness from a return count.
          All checks use GraphDocumentStore only. No transaction or multi-writer atomicity
          is claimed: the host serializes loads for a tenant, and the example retains its
          existing cross-process demo seed lock. Runtime edits after publication are allowed;
          a matching ready marker does not overwrite subsequently edited policies.
          """
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_tool_grant_rejects_argument_in_two_guards` | M1 | one argument, two guard kinds |
| `test_operation_def_rejects_duplicate_grant` | M1 | same toolkit and method twice |
| `test_merge_operation_later_layer_replaces` | M1 | same-name operation replaced whole; all three merge entry points |
| `test_merge_rejects_unknown_group_or_entity` | M1 | integrity errors for each dangling reference |
| `test_ontology_without_operations_loads_unchanged` | M1 | existing YAML files parse as before |
| `test_principal_from_ambient_rejects_malformed` | M2 | blank user, non-str tenant, bad roles → `{}` |
| `test_principal_resolver_binds_unique_entity` | M2 | one match fills `entity_key` and `record`; zero or two leave them `None` |
| `test_principal_preserves_session_identity` | M2 | graph roles never replace session roles; no core aliases |
| `test_principal_tenant_mismatch_before_graph_read` | M2 | no resolver query for a mismatched original tenant |
| `test_catalog_filters_disabled_and_unauthorized` | M3 | disabled, not default-deny, undeclared and role-less policies excluded |
| `test_catalog_target_is_self_needs_entity` | M3 | listed with a bound entity, excluded without |
| `test_catalog_duplicate_operation_raises` | M3 | `PolicyGraphError` |
| `test_policy_rejects_unsupported_authorization_rules` | M3 | reject same_department and target_in_management_chain; preserve OR semantics for supported rules |
| `test_policy_rejects_obsolete_skill_names` | M3 | backend metadata stripped; business fields are not silently discarded |
| `test_catalog_groups_use_declared_entity` | M3 | renamed collection/key/title fields; no entity means no read; absent title falls back to group id |
| `test_guarded_tool_keeps_name_and_schema` | M4 | name, schema, policy note in description |
| `test_guarded_tool_preserves_execution_gates` | M4 | actual execute/ToolManager path retains required permissions, credential provider, confirmation metadata, server-managed parameters and output guards |
| `test_guarded_tool_rejects_write_and_remote_execution` | M4 | known write access rejected; factory and later manager remote routes cannot bypass guards |
| `test_guard_allowed_from_denies_outside_scope` | M4 | `PermissionError`; inner tool not called |
| `test_guard_principal_argument_self_only` | M4 | own key allowed; another key denied; role-authorized caller allowed |
| `test_guard_max_rows` | M4 | above the cap, bool and non-int denied; absent allowed |
| `test_shared_tool_unions_scope_and_takes_largest_cap` | M4 | one tool granted by two policies |
| `test_merge_rejects_incompatible_shared_grants` | M1 | each guard-field mismatch, guarded/unguarded pair, and overlay conflict; reject before any factory runs |
| `test_builder_rejects_incompatible_shared_grants` | M4 | direct builder construction enforces the same contract; unrelated policies do not contribute scope |
| `test_named_guard_runs_after_declared_guards` | M4 | order; unknown name rejected at construction |
| `test_builder_materialize_false_calls_no_factory` | M4 | names as `Toolkit.method` |
| `test_builder_source_unavailable_and_factory_error` | M4 | both statuses; no exception text in the generic one |
| `test_builder_only_builds_granted_toolkits` | M4 | an unauthorized operation's toolkit factory is never called |
| `test_bundle_cleanup_survives_errors_and_cancel` | M4 | every owner attempted; ordinary errors isolated; cancellation re-raised only after cleanup finishes |
| `test_bundle_cleanup_uses_original_toolkit_tools` | M4 | auto_open toolkit with inherited no-op cleanup still has _close called and _opened reset; one owner per toolkit |
| `test_bundle_cleanup_repeated_cancellation_and_idempotence` | M4 | cancel during cleanup twice; one cleanup task completes, no double close on concurrent/repeated cleanup |
| `test_builder_cleans_partial_resources` | M4 | factory/guard/missing-method/name-collision failure and cancellation release resources before propagating |
| `test_turn_scope_releases_on_success_error_cancel` | M5 | cleanup awaited in each case |
| `test_turn_scopes_isolated_between_concurrent_asks` | M5 | two tasks, two bundles |
| `test_execute_llm_call_passes_only_bundle_tools` | M5 | tools set inside a turn; disabled with none; untouched outside |
| `test_stream_request_uses_request_tools_overlay` | M5 | `RequestToolPreparation.request_tools` |
| `test_ask_stream_scope_open_until_exhausted` | M5 | bundle alive during iteration, released after |
| `test_invoke_runs_inside_turn_scope` | M5 | scope open during `super().invoke`, released after, also on error |
| `test_invoke_hook_uses_one_scope` | M5/M7 | bundle and state identity are unchanged from _invoke_in_turn through the BaseBot LLM call; genuine nested turns remain isolated |
| `test_invoke_disabled_tools_and_ambient_client_marker` | M5/M7 | use_tools=False survives BaseBot; shared client receives marker, concurrent callers keep distinct identities |
| `test_governed_context_shape` | M6 | caller row, group rows, tool hint, metadata |
| `test_governed_context_skills_from_operations` | M6 | only authorized YAML operation skills loaded/rendered; reserved extra keys rejected |
| `test_agent_denies_without_principal_or_tenant` | M7 | both denials |
| `test_agent_governed_only_routing` | M7 | single strategy, fixed fallback text |
| `test_agent_graph_failures_never_retrieve_elsewhere` | M7 | resolver, skill, guard factory and rendering exceptions; malformed/empty/unconfigured envelopes; PageIndex/direct graph spies never called, no cascade, no surviving bundle |
| `test_agent_mixed_routing_classifies_without_recursive_invoke` | M7 | governed_only=False with no fast match: one classification call, empty tools/history, no public invoke recursion or classification persistence |
| `test_router_llm_hook_preserves_default_behavior` | M7 | non-ontology default calls invoke once; absent invoke, timeouts and parsing behavior unchanged |
| `test_agent_configure_requires_governance` | M7 | `ValueError` |
| `test_agent_configure_rejects_unknown_operation_skill` | M7 | missing/rejected YAML skill is an error; no duplicate graph selector |
| `test_agent_no_tools_outside_turn` | M7 | `ontology_process` called directly materializes nothing |
| `test_agent_invoke_routes_and_grants_tools` | M7 | `invoke` with a permission context: routed context in the system prompt, only bundle tools reach the client |
| `test_agent_invoke_without_identity_denied` | M7 | `invoke` with no permission context: `denied` envelope, no tools |
| `test_agent_invoke_restores_ambient_identity` | M7 | ambient permission context after `invoke` equals the one before |
| `test_agent_warns_on_unguarded_grant` | M7 | one warning per unguarded grant; `configure` succeeds; guarded grants log nothing |
| `test_agent_identity_from_files` | M7 | role/goal/capabilities read from `identity_dir` |
| `test_agent_identity_prompt_stack_and_reload` | M7/M8 | tools and capabilities layers retained, no automatic rag/knowledge_scope; explicit kwargs and file hot reload still work |
| `test_agent_rejects_core_alias_configuration` | M7 | principal_aliases cannot disappear into **kwargs |
| `test_demo_alias_requires_demo_http_and_same_tenant` | M8 | preserves CompanyAgentConfig demo gate, resolves graph entity, rejects mismatched tenant before lookup; original login retained |
| `test_demo_alias_missing_or_ambiguous_is_terminal` | M8 | no tool or retrieval fallback; assumed identity labeled separately |
| `test_agent_always_ontology_enabled` | M7 | enabled with the global flag off |
| `test_seed_rejects_unknown_collection_and_dangling_edge` | M10 | one case per validation rule; store receives no write |
| `test_seed_rejects_policy_missing_scope_key` | M10 | governance cross-check |
| `test_seed_is_idempotent` | M10 | second `load` returns False and writes nothing |
| `test_seed_stale_revision_or_checksum_raises` | M10 | `StaleSeedError` for each; `extra_checksum` change counts |
| `test_seed_interrupted_run_resumes` | M10 | `ready=False` marker with same checksum seeds again |
| `test_seed_verifies_persisted_nodes_and_edges` | M10 | contract fake silently drops/changes writes like partial Arango failures; no ready=True, repeat succeeds only after verified persistence |
| `test_seed_confirms_markers_and_accepts_existing_edges` | M10 | failed ready=False/True marker writes detected; zero newly-created edges is valid on replay when expected edges exist |
| `test_seed_rejects_conflicting_endpoint_payloads` | M10 | portable identity across backends; fail before provisioning or writes |

### Integration Tests
| Test | Description |
|---|---|
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | port applicable behaviours to the new base, SQLite store and fake client; replace deleted selector-only assertions with guard/validation regressions |
| `test_ontology_agent_end_to_end_sqlite` | minimal two-operation ontology: denied without identity; role-gated tool present only with the role; self-service guard denies another employee; tools released after the turn |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py
- packages/ai-parrot/tests/knowledge/ontology/test_principal.py
- packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py
- packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py
- packages/ai-parrot/tests/knowledge/ontology/test_governed_context.py
- packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py
- packages/ai-parrot/tests/bots/test_ontology_turn_tools.py
- packages/ai-parrot/tests/bots/test_ontology_agent.py
- packages/ai-parrot/tests/bots/test_ontology_company_agent.py
- packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py
- packages/ai-parrot/tests/bots/test_intent_router.py
- packages/ai-parrot/tests/knowledge/test_ontology_mixin.py
- packages/ai-parrot/tests/knowledge/test_ontology_merger.py
- packages/ai-parrot/tests/knowledge/test_ontology_schema.py
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def governed_ontology_dir(tmp_path) -> Path:
    """Two-operation ontology (one role-gated with allowed_from, one target_is_self with
    principal_argument) plus its SQLite seed."""

@pytest.fixture
def bound_principal():
    """Binds a PermissionContext-like object with bind_ambient_permission_context for the test."""

@pytest.fixture
def recording_toolkit():
    """Toolkit double whose tools record their calls; its factory counts constructions."""
```

---

## 5. Acceptance Criteria

- [ ] AC1: an ontology YAML with `governance` and `operations` parses into `MergedOntology`; one without them parses exactly as before.
- [ ] AC2: the merger rejects a dangling group or entity reference, and operations without governance.
- [ ] AC3: `principal_from_ambient()` returns `{}` for every malformed session shape listed in M2.
- [ ] AC4: core principal resolution preserves authenticated user/tenant/roles and checks tenant before graph lookup; only the demo example may assume a configured HTTP identity, after the original tenant matches, with a warning and original-login attribution.
- [ ] AC5: `PolicyCatalog.authorized` never returns a disabled, non-default-deny, undeclared or duplicated operation.
- [ ] AC6: a `target_is_self` rule authorizes only a principal bound to its graph entity.
- [ ] AC7: a tool reaches the LLM only when an authorized policy grants it.
- [ ] AC8: every guard denial happens before the inner tool runs.
- [ ] AC9: a tool granted by several policies is guarded with the union of their scopes and the largest `max_rows`.
- [ ] AC10: a `ToolGrant` naming an unregistered toolkit or guard fails at `configure()`, not at call time.
- [ ] AC11: a toolkit factory is called only for toolkits an authorized policy grants, at most once per turn.
- [ ] AC12: a `source_status` reason never contains provider or driver exception text unless a factory raised `SourceUnavailable`.
- [ ] AC13: the turn's resources are released through owning ToolManagers on success, failure, timeout and cancellation, including lazy _close; cancellation propagates only after all release attempts finish, even if it arrives during cleanup.
- [ ] AC14: two concurrent turns on one agent instance never see each other's tools.
- [ ] AC15: inside a turn the LLM client receives exactly the bundle's tools; with none, tools are disabled; the global `tool_manager` holds no business tool.
- [ ] AC16: the governed context lists, per authorized group, its knowledge, skills, operations and source status, and names the turn's tools in `tool_hint`.
- [ ] AC17: `OntologyAgent` denies when no principal is bound or tenants differ.
- [ ] AC18: no governed ontology outcome carries a vector-sourced context; the graph strategy never falls back to vector/PageIndex. With governed_only=False, other strategies may be selected initially, but never as recovery from a governed denial/failure.
- [ ] AC19: with `governed_only`, the router offers only `GRAPH_PAGEINDEX` and the fallback prompt is the fixed text.
- [ ] AC20: `ontology_process` called outside a turn scope instantiates no toolkit.
- [ ] AC21: no module created by this spec under `parrot/knowledge/ontology/` or `parrot/bots/` imports `sqlite_store` or `graph_store`.
- [ ] AC22: port the applicable company-agent behaviours, preserving identity rendering/reload, guarded-tool and lifecycle assertions; replace obsolete selector/executor-only assertions with equivalent guard/validation coverage. The intentional demo tenant restriction is covered explicitly.
- [ ] AC23: `agents/ontology_agent.py` has at most 110 lines; `agents/ontology_agent_support/policy.py` does not exist; the strings `__company_op_`, `CompanyPolicyExecutor` and `CompanySelection` appear nowhere in the repository outside `sdd/`.
- [ ] AC24: which tools each operation grants appears in exactly one file (`company.ontology.yaml`).
- [ ] AC25: the migrated example sets no `role`, `goal`, `capabilities`, group description or operation description in Python.
- [ ] AC26: documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] AC27: `GraphSeedLoader.load` writes nothing when any validation rule in M10 fails.
- [ ] AC28: loading the same seed twice leaves the graph unchanged and returns `False` the second time.
- [ ] AC29: a changed revision, seed, ontology or `extra_checksum` raises `StaleSeedError` without mutating seed/state documents or edges; idempotent storage provisioning is permitted only after complete validation as required by the existing store APIs.
- [ ] AC30: ready=True is published only after verifying all expected persisted nodes and edges, is the last write, and is read back to confirm revision/checksum/readiness; silent partial writes never count as a successful load.
- [ ] AC31: `OntologyAgent` grants tools with the global ontology flag off.
- [ ] AC32: `ruff check` passes on every touched file.
- [ ] AC33: `OntologyAgent.invoke` with an authorized caller hands the LLM client exactly the tools of that turn and releases them on return or error.
- [ ] AC34: `OntologyAgent.invoke` with no bound identity runs with no tools and leaves the ambient permission context as it found it.
- [ ] AC35: a `ToolGrant` with no guard is accepted and logs one warning at `configure()` naming the operation, toolkit and method.
- [ ] AC36: one public invoke has one M5-owned scope; its routed bundle survives delegation to BaseBot, and internal router classification never calls the public invoke or receives tools/history.
- [ ] AC37: guarded wrappers retain the original framework permission, credential, confirmation, tenant/server-parameter and output-guard contracts; known write tools and remote execution routes are rejected before execution.
- [ ] AC38: every governed failure, including principal resolution, skills, building and rendering, is terminal even with PageIndex/direct graph services attached; no failed route retains a previous bundle.
- [ ] AC39: OperationDef.skill is the sole skill selector, unknown skills fail configure, and obsolete GraphPolicy.skill_names is rejected rather than ignored.
- [ ] AC40: all grants sharing (toolkit, method) have identical guard declarations in the merged ontology; incompatible declarations fail before materialization, including overlay and guarded/unguarded conflicts.
- [ ] AC41: group titles use the optional declared group_entity/key_field/group_title_field contract only; missing titles fall back to the YAML group id and cannot influence authorization.
- [ ] AC42: unsupported authorization rule kinds fail GraphPolicy validation; supported rules retain OR semantics without importing a traversal backend.
- [ ] AC43: default prompt construction preserves tools and adds capabilities through IdentityMixin; explicit identity kwargs and file hot reload keep their current behavior.
- [ ] AC44: non-ontology router callers retain invoke-based classification, timeout and parsing behavior after introducing the protected classification hook.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

Original anchors verified against `origin/dev` at `cd3245831c`; review additions checked against
checkout `502d7e6136`. Paths below are relative to
`packages/ai-parrot/src/parrot/` unless they start with `agents/`, `examples/`, `packages/` or `wiki/`.

### Verified Imports
```python
from parrot.knowledge.ontology.mixin import OntologyRAGMixin            # knowledge/ontology/mixin.py:83
from parrot.knowledge.ontology.schema import (                           # knowledge/ontology/schema.py
    AuthorizationSpec, ToolCallSpec, OntologyDefinition, MergedOntology,
    TenantContext, EnrichedContext, ContextEnvelope,                     # :212 :229 :421 :454 :531 :586 :629
)
from parrot.knowledge.ontology.contracts import (                        # knowledge/ontology/contracts.py
    GraphDocumentStore, create_ontology_graph_store,                     # :31 :187
)
from parrot.knowledge.ontology.exceptions import OntologyIntegrityError  # knowledge/ontology/exceptions.py:18
from parrot.knowledge.ontology.tenant import TenantOntologyManager       # knowledge/ontology/tenant.py:29
from parrot.knowledge.ontology.cache import OntologyCache                # used by agents/ontology_agent.py:21
from parrot.bots.agent import BasicAgent                                 # bots/agent.py:63
from parrot.bots.base import RequestToolPreparation                      # bots/base.py:116
from parrot.bots.mixins import IdentityMixin                             # bots/mixins/identity.py:40
from parrot.bots.mixins.intent_router import IntentRouterMixin           # bots/mixins/intent_router.py:133
from parrot.registry import register_agent                               # used by agents/ontology_agent.py:26
from parrot.registry.capabilities.models import (                        # used by agents/ontology_agent.py:27
    CapabilityEntry, IntentRouterConfig, ResourceType, RouterCandidate,
    RoutingDecision, RoutingTrace, RoutingType,
)
from parrot.registry.capabilities.registry import CapabilityRegistry     # used by agents/ontology_agent.py:36
from parrot.skills.file_registry import SkillFileRegistry                # used by agents/ontology_agent.py:37
from parrot.skills.tools import SkillFileToolkit                         # skills/tools.py:381
from parrot.tools.abstract import AbstractTool                           # tools/abstract.py:423
from parrot.tools.toolkit import AbstractToolkit, ToolkitTool, effective_access  # tools/toolkit.py:232, :39, :221
from parrot.tools.ambient_context import (                                # tools/ambient_context.py:22, :32, :37
    bind_ambient_permission_context, ambient_permission_context, scoped_permission_context,
)
from parrot.tools.manager import ToolManager                             # tools/manager.py:303
```

### Existing Class Signatures
```python
# bots/base.py
class RequestToolPreparation:                                             # :116 (dataclass)
    use_tools: bool; structured_output: Any = None; request_tools: Optional[List[Any]] = None
async def conversation(...)                                               # :456
async def invoke(self, question, session_id=None, user_id=None, use_conversation_history=True, memory=None, ctx=None, response_model=None, **kwargs)  # :1005 — no permission_context, no router call
async def ask(...)                                                        # :1544
async def _prepare_stream_request(self, question: str, *, llm, rendered_history, output_mode,
                                  use_tools: bool, structured_output, ctx=None) -> RequestToolPreparation  # :2496
async def ask_stream(...)                                                 # :2515 — async generator
#   if _prep.request_tools is not None: llm_kwargs["tools"] = _prep.request_tools   # :2877

# bots/abstract.py
expose_caller_identity: bool = False                                      # :336
def assets_dir(self) -> Path                                              # :1602 (property)
def skills_dir(self) -> Path                                              # :1618 (property)
async def execute_llm_call(self, client: AbstractClient, method: str = "ask", **llm_kwargs: Any) -> Any  # :1650
async def configure(self, app=None) -> None                               # :2245
def _describe_caller(self) -> Dict[str, Any]                              # :5208
async def shutdown(self, **kwargs) -> None                                # :6136

# bots/agent.py
class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin):          # :63
    def _get_default_tools(...)                                           # :572 — called as (tools, *, use_tools=True)

# bots/mixins/identity.py
class IdentityMixin:                                                      # :40
    enable_identity: bool = False                                         # :59
    identity_dir: Union[str, Path, None] = None                           # :60
    async def _configure_identity(self) -> None                           # :151 — called by agents/ontology_agent.py:148

# bots/mixins/intent_router.py
class IntentRouterMixin:                                                  # :133
    def configure_router(...)                                             # :169
    def _discover_strategies(self, prompt: str) -> list[RoutingType]      # :514
    def _fast_path(...)                                                   # :568
    async def _run_graph_pageindex(...)                                   # :861 — calls self.ontology_process(prompt,
    #   user_context=self._get_permission_context(), tenant_id=getattr(self, "_tenant_id", "default"))
    def _format_envelope_context(self, envelope) -> str                   # :968 — renders ctx.tool_hint (:998)
    async def _build_fallback_prompt(...)                                 # :1258
    async def _llm_route(...)                                             # :609 — calls self.invoke at :630/:661; M7 replaces only the callback with a protected hook
    def _format_non_ok_envelope(envelope) -> str                           # :1007 (staticmethod), reuse terminal rendering
    # _run_graph_pageindex catches ontology exceptions at :940 and tries graph/PageIndex.
    # M7 overrides that boundary; changing only _build_fallback_prompt is insufficient.

# knowledge/ontology/mixin.py
class OntologyRAGMixin:                                                   # :83
    _ont_tenant_manager, _ont_graph_store, _ont_vector_store,
    _ont_cache, _ont_llm_client, _ont_tool_manager                        # set by agents/ontology_agent.py:185-190
    def _get_permission_context(self) -> dict[str, Any]                   # :144 (returns {})
    async def ontology_process(self, query: str, user_context: dict[str, Any],
                               tenant_id: str, domain: str | None = None) -> ContextEnvelope  # :168
    @staticmethod
    def _is_ontology_enabled() -> bool                                    # :747

# knowledge/ontology/schema.py
class AuthorizationRule(BaseModel):                                       # :176
    rule: Literal["target_is_self", "target_in_management_chain", "has_role", "same_department", "always"]
    role: str | None = None
class AuthorizationSpec(BaseModel):                                       # :212
    rules: list[AuthorizationRule]; default_deny: bool = True
class OntologyDefinition(BaseModel):                                      # :421, extra="forbid"
class MergedOntology(BaseModel):                                          # :454
class EnrichedContext(BaseModel):                                         # :586 — source, graph_context, tool_hint (:604), metadata
class ContextEnvelope(BaseModel):                                         # :629, extra="forbid"
    state: Literal["ok", "disabled", "not_configured", "ambiguous", "entity_not_found",
                   "denied", "auth_required", "render_error", "tool_failed"]
    context; clarification; denial_reason; auth_prompt; tool_result; error

# knowledge/ontology/contracts.py
class GraphDocumentStore(ABC):                                            # :31
    async def initialize_tenant(self, ctx: TenantContext) -> None         # :35
    async def ensure_collection(self, ctx: TenantContext, name: str, edge: bool = False) -> None  # :39
    async def upsert_nodes(...)                                           # :43 — called as upsert_nodes(ctx, collection, documents, key_field)
    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int  # :53
    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]  # :57
    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None  # :65
    async def upsert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None  # :69
    async def query_documents(self, ctx, collection: str, filters: dict[str, Any] | None = None,
                              sort_desc: str | None = None, limit: int | None = None) -> list[dict[str, Any]]  # :81
    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]  # :92 — verify seed persistence
def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore  # :187

# knowledge/ontology/merger.py
class OntologyMerger:                                                     # :29
    def merge(self, yaml_paths: list[Path]) -> MergedOntology             # :54
    def merge_definitions(self, definitions: list[OntologyDefinition]) -> MergedOntology  # :106
    def merge_with_overlay(...)                                           # :150
    def _merge_search_views(...)                                          # :403
    def _validate_integrity(self, merged: MergedOntology) -> None         # :419
    # MergedOntology(...) constructed at :84, :136, :252

# knowledge/ontology/tenant.py
class TenantOntologyManager:                                              # :29
    def __init__(self, ontology_dir=None, base_file=None, domains_dir=None, clients_dir=None, ...)  # :48
    def resolve(self, tenant_id: str, domain: str | None = None) -> TenantContext  # :92

# tools/abstract.py
class AbstractTool(EventEmitterMixin, ABC):                               # :423
    args_schema: Type[BaseModel] = AbstractToolArgsSchema                 # :440
    _current_pctx                                                         # :511 (property) — forwarded to the inner tool
    async def _execute(self, **kwargs) -> Any                             # :771

# tools/toolkit.py
class AbstractToolkit(...):                                               # :232
    def get_tools(...)                                                    # :544 — each tool carries _method_name (:636)
    async def cleanup(self) -> None                                       # :427 — optional no-op, does not call _close
    async def _close(self) -> None                                        # :451 — lazy resource release
class ToolkitTool(AbstractTool):                                          # :39 — executes toolkit pre/post hooks and lazy open
def effective_access(cls: type, method_name: str) -> str | None            # :221 — known read/write metadata
# _create_tool_from_method copies permissions/credential/confirmation/access at :734-759.

# tools/manager.py
class ToolManager(MCPToolManagerMixin):                                   # :303
    async def cleanup_toolkits(self) -> None                              # :3184
    # Finds parents through actual ToolkitTool instances (:3213), calls _close and forces
    # _opened=False (:3230-3240); PolicyGuardedTool is not a ToolkitTool.

# skills/tools.py
class SkillFileToolkit(AbstractToolkit):                                  # :381
    async def load_skill(self, name: str) -> ToolResult                   # :477

# agents/ontology_agent.py  (601 lines)
class _OntologyTurnState                                                  # :66
class _OntologyTurnScope                                                  # :72
class CompanyOntologyAgent(IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent)  # :99
    async def ask / conversation / ask_stream                             # :209 :214 :219
    async def execute_llm_call(...)                                       # :225
    async def _prepare_stream_request(...)                                # :235
    def _caller_identity(...) / _get_permission_context(...)              # :308 :337
    async def ontology_process(...)                                       # :395
    async def _load_ontology_plane_nodes(...)                             # :528
    async def _authorized_policies(...)                                   # :575

# agents/ontology_agent_support/tools.py  (433 lines)
class PolicyGuardedTool(AbstractTool)                                     # :71
class OntologyToolBundle                                                  # :116 (dataclass)
async def build_ontology_tools(config, policies, principal, caller, assets_dir, *, materialize=True)  # :248

# agents/ontology_agent_support/bootstrap.py  (778 lines)
class _StaleSeedError(ValueError)                                         # :596
def _remove_tenant_database(path: Path) -> None                           # :612
async def bootstrap_company_graph(...)                                    # :618
async def configure_finance_datasets(...)                                 # :720
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `OntologyAgent.ontology_process` | `OntologyAgent._run_graph_pageindex` | terminal override, reuses parent envelope formatters; no retrieval fallback | base behavior at `bots/mixins/intent_router.py:861`, `:940` |
| `OntologyAgent._invoke_in_turn` | `OntologyTurnToolsMixin.invoke` | protected hook runs inside the sole invoke scope, then delegates through the hook to BaseBot | `bots/base.py:1005`; new hook in M5 |
| `OntologyAgent._invoke_router_llm` | `IntentRouterMixin._llm_route` | protected classification callback, tools/history empty | current invoke call at `bots/mixins/intent_router.py:630`, `:661`; new hook in M7 |
| `OntologyTurnToolsMixin.execute_llm_call` | `AbstractBot.execute_llm_call` | `tools` / `use_tools` keyword arguments | `bots/abstract.py:1650` |
| `OntologyTurnToolsMixin._prepare_stream_request` | `ask_stream` | `RequestToolPreparation.request_tools` overlay | `bots/base.py:2496`, `:2877` |
| `PolicyCatalog.authorized` | `GraphDocumentStore.get_all_nodes` | method call | `knowledge/ontology/contracts.py:57` |
| `PrincipalResolver.resolve` | `GraphDocumentStore.query_documents` | method call | `knowledge/ontology/contracts.py:81` |
| `OntologyToolBuilder.build` | toolkits | `get_tools()`, matched on `_method_name` | `tools/toolkit.py:544`, `:636` |
| `OntologyToolBundle.cleanup` | `ToolManager.cleanup_toolkits` | original ToolkitTools in distinct owning managers | `tools/manager.py:3184`, `:3213` |
| `GraphSeedLoader.load` | `GraphDocumentStore.get_document` / `get_all_edges` | persistence verification before ready marker | `knowledge/ontology/contracts.py:65`, `:92` |
| governed context `tool_hint` | prompt | rendered by `_format_envelope_context` | `bots/mixins/intent_router.py:998` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.bots.ontology`~~ / ~~`OntologyAgent`~~ — created by M7
- ~~`parrot.bots.mixins.ontology_tools`~~ / ~~`OntologyTurnToolsMixin`~~ — created by M5
- ~~`ToolGrant`~~, ~~`OperationDef`~~, ~~`GovernanceDef`~~, ~~`PrincipalDef`~~ — created by M1
- ~~`parrot.knowledge.ontology.policy`~~, ~~`.guarded_tools`~~, ~~`.governed`~~, ~~`.principal`~~, ~~`.seed`~~ — created by M2–M6 and M10
- ~~`PolicyGuardedTool`~~ / ~~`OntologyToolBundle`~~ in core — they exist only in `agents/ontology_agent_support/tools.py`
- ~~`OperationSelector`~~, ~~`PolicyExecutor`~~, ~~`OntologyRAGMixin.run_operation`~~, ~~`trust_session_identity`~~, ~~`OperationDef.plane`~~, ~~`OperationDef.steps`~~ — specified by versions 0.1–0.4 of this spec, never built, removed in 0.5
- ~~an `invoke()` override in the example~~ — only `ask`, `conversation` and `ask_stream` are wrapped
- ~~a use of `CompanyPolicyExecutor` by the agent~~ — only `packages/ai-parrot/tests/bots/test_ontology_company_policy.py:331` imports it
- ~~a drop-tenant method on `GraphDocumentStore`~~ — the example deletes the SQLite file itself (`bootstrap.py:612`)
- ~~`OntologyTraversalStore` use by any module of this spec~~ — the catalog reads documents only
- ~~a call to `_resolve_routed_context` or a `permission_context` parameter in `BaseBot.invoke`~~ — the router is reached only from `ask` (`bots/base.py:1764`) and `ask_stream` (`:2693`)
- ~~`OntologyTurnToolsMixin._invoke_in_turn`~~ / ~~`IntentRouterMixin._invoke_router_llm`~~ — new protected seams in M5/M7; no existing implementation at review time.
- Prompt contract verified: `PromptBuilder.rag()` (`bots/prompts/builder.py:151-165`) removes
  `tools` and adds knowledge grounding; `_configure_identity()` (`bots/mixins/identity.py:151-189`)
  adds capabilities using the existing builder configuration. Preserve the inherited stack;
  `test_ontology_company_agent.py:153-156` requires tools and excludes knowledge_scope.

### Edit Sites (Blueprint Anchors)

Verified against: `cd3245831c`; new router/lifecycle anchors checked at `502d7e6136`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class TraversalPattern(BaseModel):` | `schema.py:261` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class OntologyDefinition(BaseModel):` | `schema.py:421` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class MergedOntology(BaseModel):` | `schema.py:454` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def _merge_search_views(` | `merger.py:403` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def _validate_integrity(self, merged: MergedOntology) -> None:` | `merger.py:419` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/principal.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/governed.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/seed.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/mixins/ontology_tools.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/ontology.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py` | MODIFY (M7) | `        invoke = getattr(self, "invoke", None)` | `intent_router.py:630` | 1 |
| `agents/ontology_agent.py` | MODIFY | `class CompanyOntologyAgent(IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent):` | `ontology_agent.py:99` | 1 |
| `agents/ontology_agent/company.ontology.yaml` | MODIFY | `traversal_patterns:` | `company.ontology.yaml:48` | 1 |
| `agents/ontology_agent/company.seed.json` | MODIFY | `  "policies": [` | `company.seed.json:35` | 1 |
| `agents/ontology_agent_support/models.py` | MODIFY | `class CompanyArguments(BaseModel):` | `models.py:76` | 1 |
| `agents/ontology_agent_support/tools.py` | MODIFY | `class PolicyGuardedTool(AbstractTool):` | `tools.py:71` | 1 |
| `agents/ontology_agent_support/bootstrap.py` | MODIFY | `async def bootstrap_company_graph(` | `bootstrap.py:618` | 1 |
| `agents/ontology_agent_support/policy.py` | DELETE | — | — | — |
| `examples/ontology_agent/run_test_script.py` | MODIFY | `from ontology_agent_support.models import CompanyAgentConfig, CompanySelection  # noqa: E402` | `run_test_script.py:39` | 1 |
| `packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_principal.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_governed_context.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/bots/test_ontology_turn_tools.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/bots/test_ontology_agent.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/bots/test_intent_router_ask_routing.py` | MODIFY (M7) | existing router regression suite; add protected-callback compatibility coverage | verified existing file at `502d7e6136` | — |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | `import importlib.util` | `test_ontology_company_agent.py:6` | 1 |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` | DELETE | — | — | — |
| `wiki/knowledge/ontology-governed-operations.md` | CREATE | — | — | — |
| `wiki/bots/agents/ontology-agent.md` | MODIFY | `# Ontology company agent` | `ontology-agent.md:6` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Extract the example's proven behavior, with the explicit review corrections in M2–M8 and
  M10. Do not copy PolicyGuardedTool's incomplete metadata transfer or OntologyToolBundle's
  cleanup loop unchanged. Domain literals become declarations; domain impersonation stays
  in the example. There is no second permission engine, prompt assembler or toolkit lifecycle.
- Reuse AuthorizationSpec and its has_role validation, adding only the catalog's supported-rule
  restriction. AuthorizationChecker evaluates already resolved targets and traversal rules;
  it cannot decide whether a self-service tool may be offered before its arguments exist.
- Reuse AbstractBot._describe_caller for presentation only. Its role string coercion is not
  suitable for principal validation; principal_from_ambient retains strict session checks.
- Reuse IntentRouterMixin prompt building/parsing through the small classification callback;
  keep its default behavior for existing agents. The ontology graph branch has its own terminal
  boundary because the base branch deliberately supports unscoped retrieval fallback.
- Reuse ToolManager.cleanup_toolkits with original ToolkitTool instances; wrapping tools must
  not erase resource ownership or permission/credential/confirmation metadata.
- Cooperative `__init__(**kwargs)` across the mixins and `BasicAgent`, as `CompanyOntologyAgent.__init__` does today.
- Explicit `__aenter__` / `__aexit__` for the turn scope, not `@asynccontextmanager` (the example replaced one with the other in `1809203688`).
- Pydantic v2 models with `extra="forbid"` for everything parsed from YAML or the graph.
- `self.logger` / module `logging.getLogger(__name__)`; a failed toolkit is logged by exception type name, never with its message.

### Known Risks / Gotchas
- **Two enforcement layers remain.** Ontology guards limit the policy scope; the existing
  framework gates still enforce host permissions, credentials, tenant scope and confirmation.
  An unguarded grant remains valid with a configure warning, but cannot bypass those gates or
  convert a write tool into a read tool. Test through execute/ToolManager as well as _execute.
- **Self-service needs the graph entity.** `principal_argument` compares with `principal.entity_key`; a principal with no bound entity is not authorized by `target_is_self` at all (M3), so the tool is not granted.
- **Shared tools widen only after compatibility validation.** Identical guard declarations
  use the union of granting policies' scopes and greatest row cap. Different argument maps,
  named guards/order, self-service arguments or guarded/unguarded pairs fail configuration.
  An operator needing distinct constraints must grant a different method.
- **Async generator scope.** `ask_stream` holds the scope open while the consumer iterates. A consumer that abandons the stream without closing it delays cleanup until the generator is collected; tests close the stream explicitly.
- **ContextVar and tasks.** The state is set in the task that runs `ask`; tool calls run in the same context. A tool that spawns its own task still sees the state (context is copied), but must not replace the bundle.
- **MRO.** OntologyTurnToolsMixin precedes the bot base. Public invoke belongs only to it;
  OntologyAgent customizes _invoke_in_turn, so super never enters a second empty scope.
  Internal classification calls _invoke_router_llm, never public invoke. ModelSwitchingMixin
  also overrides execute_llm_call; combining both remains outside this feature's coverage.
- **Cancellation.** asyncio.shield alone keeps a cleanup task alive but does not await its
  completion after caller cancellation. Retain and join the task, then propagate cancellation.
- **Demo identity.** Only CompanyAgentConfig's demo mode permits HTTP aliases. Validate the
  original session tenant before alias resolution; graph roles cannot override core identity.
- **Backend partial success.** Arango writes may return partial results without raising;
  verify expected persisted payloads before ready=True. SQLite-only tests are insufficient;
  a contract fake must exercise silent partial node, edge and marker writes.
- **Seed revision.** Changing the persisted policy shape invalidates existing demo databases; the example's `seed_graph` override recreates them in demo mode, connected mode needs the bumped revision.
- **Ported tests reach into internals.** `test_ontology_company_agent.py` loads `agents/ontology_agent.py` by path and calls private methods. Port each test to the public surface keeping its assertion; do not delete a behaviour because its entry point moved.
- **Live quality.** Deterministic tests use a fake client and will not see a tool-choice regression; run `examples/ontology_agent/run_test_script.py` against a live model before closing M8.
- **Identity and prompts.** IdentityMixin adds capabilities and supports hot reload without
  a new preset. The rag preset removes tools; preserve the current tools-bearing stack.
- **`OntologyCache`.** The governed path neither reads nor writes it: a cached context would outlive the turn's tools and the authorization check.

### External Dependencies

None.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | `authorized()` reads every policy document on each turn | fine for tens of policies | a tenant holds hundreds, or the read shows up in turn latency |
| M4 | toolkits are built on every turn, not pooled | fine for local fixtures and one Jira client | a toolkit's construction dominates turn latency |

---

## Decisions

```yaml
schema_version: 1
document_id: declarative-ontology-agent
entries:
  - id: operation-contract-in-yaml
    statement: The tools a governed ontology operation grants, their compatible guards and its skill are declared only in the ontology YAML; the graph Policy node carries instance state and knowledge references only.
    relation: constrains
    about: [bots]
    targets: ["file:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py"]
    contradicts: []
    supersedes: []
    rationale: "The example declared what each chapter grants in Python branches and repeated it in the seed; one reviewed source removes the drift."
    rejected_alternatives:
      - "Keep tool lists in the graph Policy node"
      - "Keep one Python branch per group in each agent"
  - id: governed-identity-from-session
    statement: Core governed ontology agents preserve authenticated session identity, tenant and roles; graph lookup only binds the entity. Explicit demo-only HTTP impersonation remains in the company example and cannot change the authenticated tenant.
    relation: requires
    about: [bots, auth]
    targets: ["sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin"]
    contradicts: []
    supersedes: []
    rationale: "user_context must not impersonate. The example's existing CompanyAgentConfig demo gate must survive extraction, and original tenant validation must precede any demo alias."
    rejected_alternatives:
      - "Flip the merge order for every OntologyRAGMixin agent"
  - id: governed-tools-per-turn
    statement: An ontology agent gives the model only authorized request-local tools, preserves framework execution gates, enforces declared policy guards, and completes resource release before propagating turn cancellation. Public invoke has one scope; internal classification never re-enters it.
    relation: constrains
    about: [bots, tools]
    targets: ["sym:packages/ai-parrot/src/parrot/bots/base.py#RequestToolPreparation"]
    contradicts: []
    supersedes: []
    rationale: "Reuse ordinary function calling, AbstractTool gates and ToolManager lifecycle; copying the example unchanged loses metadata, misses lazy close and hides invoke bundles behind nested scopes."
    rejected_alternatives:
      - "A typed operation selector followed by a deterministic step executor"
      - "Register every business tool in the global tool manager and filter by prompt"
```

## Consequences

<!-- decision-audit: input_digest=sha256:4d5ea0990be87793688a5be5b8c8f26901cfaddac4682e5e0bde3c0dd7bfb2ff evaluation_digest=sha256:acbebe11a1914c8f6679b052c76667093245ad0e35a68fb1f68d55190690caad rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:declarative-ontology-agent#governed-tools-per-turn@1; scope: sym:packages/ai-parrot/src/parrot/bots/base.py#RequestToolPreparation; message: sym:packages/ai-parrot/src/parrot/bots/base.py#RequestToolPreparation impacts 4 dependent(s): sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._prepare_stream_request, sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_default_hook_returns_caller_options, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_prepare_routed_request_returns_request_tool_preparation

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: agents, identity, ontology, policy
- Targets resolved: 3/3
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
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "agents",
      "identity",
      "ontology",
      "policy"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:acbebe11a1914c8f6679b052c76667093245ad0e35a68fb1f68d55190690caad",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:018e2f66d7fdbfd779ea7c0ac7def6ab57848a68eda9df72bac04aa2eff1447e",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/bots/base.py#RequestToolPreparation impacts 4 dependent(s): sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._prepare_stream_request, sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_default_hook_returns_caller_options, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_prepare_routed_request_returns_request_tool_preparation",
      "participants": [
        {
          "decision_id": "adr:spec:declarative-ontology-agent#governed-tools-per-turn",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/bots/base.py#RequestToolPreparation"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:4d5ea0990be87793688a5be5b8c8f26901cfaddac4682e5e0bde3c0dd7bfb2ff",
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
    "structural_revision": "sha256:a19185eb3e9c6bf65fd7df90680b07f983041c7b0e8dfe7ea7392b4467f252cc",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1: Caller identity in `AbstractBot` — *Resolved*: `expose_caller_identity` / `_describe_caller` are on `dev` (`bots/abstract.py:336`, `:5208`). The agent's own identity comes from `IdentityMixin` files; the example already uses them.
- [x] Q2: Contract out of the graph Policy node — *Resolved by Jesus Lara, 2026-12-10*: confirmed. The YAML is the single source.
- [x] Q3: Global ontology flag — *Resolved by Jesus Lara, 2026-12-10*: an `OntologyAgent` is ontology-enabled by being one.
- [x] Q4: Execution model — *Resolved by Jesus Lara, 2026-12-10*: guarded tools per turn, as the example on `dev` does since `1809203688`. The typed selector and the step executor of versions 0.1–0.4 are dropped.
- [x] Q5: `invoke()` — *Resolved by Jesus Lara, 2026-12-10; implementation corrected by code review*: M5 alone owns public invoke; M7 binds identity and routes through `_invoke_in_turn` inside that scope, then delegates through the hook to BaseBot. Internal classification uses `_invoke_router_llm`, avoiding the self.invoke recursion at intent_router.py:630/:661.
- [x] Q6: FEAT-1008 built on `PolicyCatalog.resolve`, a traversal pattern per policy and `OperationDef.plane`, none of which exist in this version. — *Resolved 2026-12-10*: FEAT-1008 was revised to version 0.3 in the same commit; it now only adds an optional `pages` keyword to `PolicyCatalog`.
- [x] Q7: Unguarded grants — *Resolved by Jesus Lara, 2026-12-10*: allowed, with a warning at `configure()`.
- [x] Q8: Capabilities and the rag preset — *Resolved from code*: IdentityMixin._configure_identity adds CAPABILITIES_LAYER; PromptBuilder.rag removes tools. Preserve the existing prompt stack and identity hot reload; no new preset (identity.py:151-189, builder.py:151-165, company-agent tests :153-156).
- [x] Q9: Shared tools with different guards — *Resolved by accepted review recommendations*: reject incompatible guard declarations across the final merged ontology. Union scopes/largest cap applies only to identical declarations; no first/last-grant precedence.
- [x] Q10: Which entity supplies group titles — *Resolved by accepted review recommendations*: optional governance.group_entity plus group_title_field; use the entity key_field as the group id. No inferred chapters collection; missing titles fall back to the YAML group id.
- [x] Q11: Reuse AuthorizationChecker directly — *Resolved from code*: no; it requires resolved targets and OntologyTraversalStore (authorization.py:82-96). Reuse AuthorizationSpec with a supported-rule validator; catalog eligibility precedes argument-level self-service enforcement.
- [x] Q12: Is awaiting seed writes proof of readiness — *Resolved from code*: no; Arango swallows individual failures (graph_store.py:564-584, :648-667). Verify persisted nodes/edges and read back markers using GraphDocumentStore.
- [x] Q13: Can core keep the example's identity aliases — *Resolved from code and accepted review*: no; CompanyAgentConfig enforces demo-only use (models.py:58-63). Keep that adapter in M8 and validate the original tenant first; core does no impersonation.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (no accepted exploration document; version 0.5 rewrites the spec on the example's current model, from the code on `dev`)

Revision 0.7 also incorporates the user's accepted code review against `502d7e6136`. This is
code-backed review evidence, not an external model exploration run. Existing identity tests
passed (2); isolated probes reproduced nested invoke scope loss, missing lazy _close and
early cancellation return from shielded cleanup. Evidence: `artifacts/logs/declarative_ontology_review_identity.log`
and `artifacts/logs/declarative_ontology_review_probes.log` (local review artifacts).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | One invoke scope and nonrecursive classification | accepted | BaseBot lacks routing; router calls self.invoke | M5, M7, AC36, AC44 |
| 2 | Preserve existing tool gates and reject writes/remote routes | accepted | example wrapper drops framework metadata | M4, AC37 |
| 3 | Reuse ToolManager lifecycle; await cancellation cleanup | accepted | copied bundle misses _close and shield alone returns early | M4, M5, AC13 |
| 4 | Governed failures must be terminal | accepted | base graph strategy catches errors and falls back | M7, AC38 |
| 5 | Demo-only identity aliases and original tenant validation | accepted | existing CompanyAgentConfig gate is domain-specific | M2, M8, AC4 |
| 6 | Verify persisted seed before readiness | accepted | Arango permits silent partial writes | M10, AC30 |
| 7 | YAML-only skill selection | accepted | graph skill_names duplicates OperationDef.skill | M3, M6–M8, AC39 |
| 8 | Preserve identity/prompt reuse | accepted | IdentityMixin adds capabilities; rag removes tools | M7, M8, AC43 |
| 9 | Explicit compatible grants and group title entity | accepted | original interfaces leave composition/discovery ambiguous | M1, M3, M4, AC40, AC41 |
| 10 | Reuse authorization schema, reject unsupported catalog rules | accepted | traversal checker is not catalog eligibility | M3, AC42 |

Summary: **10** accepted code-review recommendations · **0** rejected · **0** unresolved.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/ontology-governed-operations.md` — create: YAML reference (including group entity/title mapping and YAML-only skills), trust split, compatible shared grants, guard kinds, factory ownership, framework gates, terminal errors and verified seed publication.
  - `wiki/bots/agents/ontology-agent.md` — update: building an agent, one-scope invoke and classification hooks, identity/prompt reuse, demo-only aliases with tenant restrictions, and cancellation cleanup.
- **API modules**:
  - `parrot.bots.ontology`
  - `parrot.bots.mixins.ontology_tools`
  - `parrot.knowledge.ontology.policy`
  - `parrot.knowledge.ontology.guarded_tools`
  - `parrot.knowledge.ontology.governed`
  - `parrot.knowledge.ontology.principal`
  - `parrot.knowledge.ontology.seed`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (reads `GovernanceDef.principal`)
  - M3 → M1, M2 (imports `OperationDef`, `Principal`)
  - M4 → M1, M2, M3 (imports `ToolGrant`, `Principal`, `GraphPolicy`, `PolicyCatalog`)
  - M5 → M4 (imports `OntologyToolBundle`)
  - M6 → M1–M4
  - M10 → M1, M3 (reads entity/relation definitions, imports `GraphPolicy`)
  - M7 → M1–M6, M10
  - M8 → M7
  - M9 → M7, M8
  - M4 and M10 have no edge between them and run concurrently; M5 and M6 run concurrently after M4.
- **Shared files**: none across modules (`schema.py` + `merger.py` belong to M1;
  `bots/mixins/intent_router.py` and its callback regression test belong exclusively to M7).
- **Exclusive resources**: none (no lockfile, migration or native build).
- **Cross-feature dependencies**: FEAT-1008 (`ontology-knowledge-planes`, version 0.3) is implemented after this feature. FEAT-998 is already merged.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | Jesus Lara / Claude | Initial draft |
| 0.2 | 2026-12-10 | Jesus Lara / Claude | Add M10 graph seed loader (was deferred) |
| 0.3 | 2026-12-10 | Jesus Lara / Claude | Resolve Q1–Q4; agent identity through IdentityMixin; always-enabled class |
| 0.4 | 2026-12-10 | Jesus Lara / Claude | Resolve Q5 from the FEAT-1008 design |
| 0.5 | 2026-12-10 | Jesus Lara / Claude | Rewritten on the guarded-tools-per-turn model of the example (`1809203688`): operations declare tool grants and guards; new turn-scope mixin, guarded-tool builder and governed context; typed selector, step executor, `run_operation`, `trust_session_identity` and `OperationDef.plane` removed |
| 0.6 | 2026-12-10 | Jesus Lara / Claude | Resolve Q5 and Q7: `invoke()` wrapped and routed by `OntologyAgent`; unguarded grants allowed with a warning |
| 0.7 | 2026-12-10 | Jesus Lara / Codex | Apply accepted code review: one-scope invoke and classification hook; preserve tool gates; reuse full toolkit cleanup; terminal graph failures; demo-only aliases with tenant checks; verified seed publication; YAML-only skills; compatible shared grants and explicit group titles; preserve identity/prompt behavior; align tests, acceptance criteria and module ownership |
