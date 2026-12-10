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
**Status**: draft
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

<!-- decision-audit: input_digest=sha256:2592c5ac46cdbefe535ebd8fef76ff98bd2e93f07d23e8e16956cf910c924b29 evaluation_digest=sha256:7a926c40df6a24921f37fce451c0585d82d7dccf33a758eb15b7d07ebd091daa rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

El YAML de la ontología gana dos secciones:

- `governance`: qué entidad guarda las policies, cuál el conocimiento, cuál es la entidad
  principal (el llamante), y qué grupos de operaciones hay.
- `operations`: por operación, su grupo, su descripción, su skill y las herramientas que concede,
  cada una con sus guardas.

El YAML es la única fuente del contrato. El nodo Policy del grafo guarda solo estado de instancia:
identidad, revisión, `enabled`, autorización, alcance (`scope`) y `max_rows`.

Ciclo de un turno:

1. `ask`, `conversation`, `ask_stream` o `invoke` abren un ámbito de turno
   (`OntologyTurnToolsMixin`). `BaseBot.invoke` no pasa por el router ni enlaza la identidad
   del llamante, así que `OntologyAgent.invoke` hace ambas cosas antes de delegar.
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
`tool_failed`.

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
`scope` y el mayor `max_rows`.

### Component Diagram

```
ask / conversation / ask_stream / invoke
        │  OntologyTurnToolsMixin: abre el ámbito de turno
        ▼
IntentRouterMixin._run_graph_pageindex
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
| `IntentRouterMixin` | extends | `OntologyAgent` sobreescribe `_discover_strategies`, `_fast_path`, `_build_fallback_prompt` |
| `AbstractBot.execute_llm_call` | extends | el mixin de turno fija `tools` y `use_tools` |
| `BaseBot._prepare_stream_request` | extends | el mixin de turno devuelve `RequestToolPreparation(request_tools=…)` |
| `BasicAgent._get_default_tools` | extends | no se cargan herramientas por defecto en el `tool_manager` global |
| `AbstractTool` | extends | `PolicyGuardedTool` envuelve una herramienta de un toolkit |
| `AbstractBot._describe_caller` | extends | añade el registro de la entidad principal |
| `IdentityMixin` | extends | rol, objetivo y capacidades salen de ficheros `identity/` |
| `SkillFileToolkit` | uses | carga las skills de las policies autorizadas |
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
    roles_field: str | None = None            # solo lo usa principal_aliases
    display_fields: list[str] = []

class GovernanceDef(BaseModel):
    policy_entity: str
    knowledge_entity: str
    principal: PrincipalDef | None = None
    groups: dict[str, str] = {}               # grupo -> descripción

class GraphPolicy(BaseModel):                 # documento del nodo Policy
    policy_id: str
    operation_id: str
    revision: int
    enabled: bool
    knowledge_ids: list[str]
    skill_names: list[str]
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
  principal: {entity: Employee, user_field: user_id, roles_field: roles, display_fields: [name, department]}
  groups:
    finance: Read-only finance summaries and budget comparisons by period and currency.
    labor: Self-service or HR-authorized fictional labor records.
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
| M1: Operation schema | R7 | `AuthorizationSpec` — verified: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:212`; `OntologyMerger._merge_search_views` as merge model — `merger.py:403`. Does NOT Exist `OperationDef` (query: `git grep -n "class OperationDef" origin/dev -- packages agents`) | G1, AC1, AC2 | 4 models, 2 fields ×2, 1 merge method | ~120 |
| M2: Principal | R3 | moves `_get_permission_context` and `_caller_identity` — verified: `agents/ontology_agent.py:337`, `:308`; `ambient_permission_context` — `packages/ai-parrot/src/parrot/tools/ambient_context.py:32`; `GraphDocumentStore.query_documents` — `contracts.py:81`. Does NOT Exist `PrincipalResolver` (query: `git grep -n "class PrincipalResolver" origin/dev -- packages agents`) | G4, AC3, AC4 | 1 model, 1 function, 1 class | ~110 |
| M3: Policy catalog | R3 | moves `_authorized_policies` and `_load_ontology_plane_nodes` — verified: `agents/ontology_agent.py:575`, `:528`; `GraphDocumentStore.get_all_nodes` — `contracts.py:57`. Does NOT Exist `PolicyCatalog` (query: `git grep -n "class PolicyCatalog" origin/dev -- packages agents`) | G2, G6, AC5, AC6 | 2 models, 1 class, 1 exception | ~130 |
| M4: Guarded tools | R3 | moves `PolicyGuardedTool` and `OntologyToolBundle` — verified: `agents/ontology_agent_support/tools.py:71`, `:116`; `AbstractTool` — `packages/ai-parrot/src/parrot/tools/abstract.py:423`; `AbstractToolkit.get_tools` — `packages/ai-parrot/src/parrot/tools/toolkit.py:544`. The builder replaces the per-chapter branches of `build_ontology_tools` (`tools.py:248`) with one loop over declared grants | G1, G2, AC7–AC12 | 2 moved classes, 1 builder class, 3 guard builders, 2 type aliases, 1 exception | ~260 |
| M5: Turn scope | R3 | moves `_OntologyTurnState`, `_OntologyTurnScope` and five overrides — verified: `agents/ontology_agent.py:66`, `:72`, `:209`, `:214`, `:219`, `:225`, `:235`; `RequestToolPreparation` — `packages/ai-parrot/src/parrot/bots/base.py:116`; `execute_llm_call` — `packages/ai-parrot/src/parrot/bots/abstract.py:1650` | G3, AC13–AC15 | 1 mixin, 2 moved helpers | ~115 |
| M6: Governed context | R3 | moves the context assembly of `ontology_process` — verified: `agents/ontology_agent.py:446-526`; `EnrichedContext` / `ContextEnvelope` — `schema.py:586`, `:629` | G2, AC16 | 1 function | ~100 |
| M7: OntologyAgent | R7 | `IntentRouterMixin` hooks — `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:514`, `:568`, `:1258`; `BasicAgent` — `packages/ai-parrot/src/parrot/bots/agent.py:63`; `IdentityMixin` — `packages/ai-parrot/src/parrot/bots/mixins/identity.py:40`; `TenantOntologyManager` — `tenant.py:29`; `create_ontology_graph_store` — `contracts.py:187`; `assets_dir` / `skills_dir` — `packages/ai-parrot/src/parrot/bots/abstract.py:1602`, `:1618`. Does NOT Exist `OntologyAgent` (query: `git grep -n -E "class OntologyAgent\b" origin/dev -- packages agents`) | G2, G4, AC17–AC21 | 1 class | ~270 |
| M8: Example migration | R2 | M1–M7 and M10 of this spec | G5, AC22–AC25 | YAML sections, agent subclass, toolkit factories and two named guards kept from the example | net −1,950 |
| M9: Documentation | R7 | `wiki/bots/agents/ontology-agent.md` (existing page) | AC26 | 1 new page, 1 updated page | docs |
| M10: Graph seed loader | R7 | `GraphDocumentStore.initialize_tenant` / `ensure_collection` / `upsert_nodes` / `create_edges` / `get_document` / `upsert_document` — verified: `contracts.py:35`, `:39`, `:43`, `:53`, `:65`, `:69`. Does NOT Exist `GraphSeedLoader` (query: `git grep -n -E "class GraphSeedLoader\|def load_graph_seed" origin/dev -- packages agents`) | G7, AC27–AC30 | 1 exception, 1 class | ~160 |

Totals: 10 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · moved 5 · new 4 · deferred 4 · est. new LOC ~1,265 (core), example net −1,950

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | models and fields in §2 Data Models; merge rule in the skeleton | — |
| M2 | yes | projection rules in the skeleton docstrings | — |
| M3 | yes | filter rules in the skeleton docstrings | — |
| M4 | no | — | guard composition across several granting policies is security-relevant |
| M5 | yes | moved code; hook behaviour in the skeleton | — |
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
      """Which entities hold policies and knowledge, and the operation groups."""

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
      # when governance is set and: policy_entity, knowledge_entity or principal.entity is not
      # a declared entity; an operation's group is missing from governance.groups; or when
      # operations is non-empty and governance is None.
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
          aliases: Mapping[str, str] | None = None,
      ) -> None:
          """aliases maps a host user id to a principal entity key or user_field value."""

      async def resolve(self, projection: Mapping[str, Any]) -> Principal | None:
          """Return the principal, or None for an empty projection.

          With governance.principal set, reads the entity with query_documents(collection,
          filters={user_field: user_id}, limit=2) (verified: contracts.py:81); exactly one
          match fills entity_key and record (display_fields only), otherwise both stay None.
          An alias applies only when channel == 'http': the principal then takes the aliased
          entity's user_field value, its roles_field roles and the agent tenant, and a warning
          is logged. Raises ValueError at first use when an alias names no entity.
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
      revision >= 1; 1 <= max_rows <= 1000. Unknown graph fields (_key, _id, …) are dropped
      before validation, as the example does with _POLICY_FIELDS."""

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
          """Group documents keyed by _key when the ontology declares an entity whose
          collection holds them; {} otherwise. Used only for display titles."""
  ```

### Module 4: Guarded tools
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py`
- **Responsibility**: build, for one turn, the tools the authorized policies grant, each behind its guard.
- **Depends on**: M1, M2, M3
- **Interface Skeleton**:
  ```python
  # guarded_tools.py  (new; PolicyGuardedTool and OntologyToolBundle moved from
  #                    agents/ontology_agent_support/tools.py:71 and :116, behaviour unchanged)
  Guard = Callable[[dict[str, Any]], None]
  """Raises PermissionError to deny a call, ValueError for a malformed argument."""

  class SourceUnavailable(RuntimeError):
      """Raised by a toolkit factory; str(exc) is a safe, user-visible reason."""

  @dataclass
  class ToolBuildRequest:
      principal: Principal
      policies: Mapping[str, GraphPolicy]      # authorized policies that grant this toolkit
      local_managers: list[ToolManager]        # a factory appends managers it creates

  ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[Any]]
  """Returns a toolkit exposing get_tools()."""

  GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]
  """Builds a named guard for one tool from the policies that grant it."""

  class PolicyGuardedTool(AbstractTool):   # AbstractTool verified: tools/abstract.py:423
      """Wraps one toolkit tool; keeps its name, schema and metadata; runs guards before
      delegating; appends 'Ontology policy: <note>' to the description. access = 'read'."""

      def __init__(self, inner: AbstractTool, guards: Sequence[Guard] = (), *, policy_note: str | None = None) -> None: ...

  @dataclass
  class OntologyToolBundle:
      tools: list[AbstractTool]
      toolkits: list[Any]
      local_managers: list[ToolManager]
      source_status: dict[str, str]            # group -> 'available' | 'overview_only' | 'unavailable: <reason>'
      authorized_tool_names: list[str]

      async def cleanup(self) -> None:
          """Release managers and toolkits; shielded; never raises."""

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
          a guard with no factory."""

      async def build(
          self, policies: Mapping[str, GraphPolicy], principal: Principal, *, materialize: bool = True
      ) -> OntologyToolBundle:
          """Tools granted by the authorized policies.

          Grants are grouped by (toolkit, method) across the operations of `policies`. With
          materialize=False no factory is called: authorized_tool_names lists
          '<toolkit>.<method>' and every group with a grant is 'available'.

          Otherwise each needed toolkit is built once through its factory with only the
          policies that grant it. SourceUnavailable marks the groups of those operations
          'unavailable: <reason>'; any other exception marks them
          'unavailable: source is currently unavailable.' and is logged by type name only.
          A method the toolkit does not expose (matched on the tool's _method_name, else its
          name — verified: tools/toolkit.py:636) is skipped.

          Guards of one tool, in order: allowed_from (value in the union of
          policy.scope[key] over granting policies); principal_argument (value ==
          principal.entity_key unless catalog.role_authorized holds for a granting policy);
          max_rows_argument (value absent, or an int that is not a bool and <= the largest
          max_rows); then each named guard. The policy note states the allowed values, the
          self-service rule and the row cap. A group whose authorized operations grant no
          tool is 'overview_only'.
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

  class OntologyTurnScope:
      """Explicit async context manager (__aenter__ / __aexit__): installs a fresh state in
      the ContextVar; on exit resets it and always awaits bundle.cleanup()."""

  class OntologyTurnToolsMixin:
      """Place before the bot class in the MRO. One ContextVar per instance."""

      def _ontology_turn_scope(self) -> OntologyTurnScope: ...
      def _current_turn_state(self) -> OntologyTurnState | None: ...
      async def _set_turn_bundle(self, bundle: OntologyToolBundle) -> None:
          """Store the bundle in the active state, cleaning a previous one; no-op with no state."""

      async def ask(self, *args: Any, **kwargs: Any) -> Any:                    # verified: bots/base.py:1544
      async def conversation(self, *args: Any, **kwargs: Any) -> Any:           # verified: bots/base.py:456
      async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:  # verified: bots/base.py:2515
      async def invoke(self, *args: Any, **kwargs: Any) -> Any:                 # verified: bots/base.py:1005
          """Each runs super() inside _ontology_turn_scope(). ask_stream is an async
          generator: the scope stays open until the stream is exhausted or closed. The
          invoke wrapper only opens the scope: BaseBot.invoke never calls the router, so a
          class that wants tools there binds the bundle itself (OntologyAgent.invoke, M7)."""

      async def execute_llm_call(self, client: Any, method: str = "ask", **llm_kwargs: Any) -> Any:
          """verified: bots/abstract.py:1650. Inside a turn: tools = bundle tools,
          use_tools = enable_tools and the caller's use_tools and bool(tools); with no tools,
          tools = [] and use_tools = False. Outside a turn: unchanged."""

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
      tool_hint names bundle.authorized_tool_names, or states that no business tool is
      available. metadata: tenant, groups, policy_ids, revisions, operations, skills,
      authorized_tools, source_status.
      """
  ```

### Module 7: OntologyAgent
- **Path**: `packages/ai-parrot/src/parrot/bots/ontology.py`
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
          principal_aliases: Mapping[str, str] | None = None,
          **kwargs: Any,
      ) -> None:
          """use_tools defaults to True and drives enable_tools / auto_tool_detection.
          Sets _tenant_id (read by the router — verified: intent_router.py:899). Role, goal
          and capabilities follow IdentityMixin's order; none is set here."""

      async def configure(self, app: web.Application | None = None) -> None:
          """Idempotent. After super().configure() calls _configure_identity() (verified:
          bots/mixins/identity.py:151). Builds TenantOntologyManager over assets_dir, the
          graph store (create_ontology_graph_store — verified: contracts.py:187), calls
          seed_graph, loads skills from skills_dir (verified: bots/abstract.py:1618; a rejected
          skill raises ValueError), builds resolver / catalog / tool builder, registers one
          CapabilityEntry per governance group and calls configure_router (verified:
          intent_router.py:169). Raises ValueError when the merged ontology has no governance
          or no operations. Logs one warning per (operation, toolkit, method) whose ToolGrant
          declares no guard of any kind and no named guard; the grant stays valid."""

      @scoped_permission_context   # verified: tools/ambient_context.py, used at bots/base.py:1543
      async def invoke(self, question: str, *, permission_context: Any = None, **kwargs: Any) -> AIMessage:
          """Governed invoke. BaseBot.invoke (verified: bots/base.py:1005) takes no
          permission_context, is not decorated with scoped_permission_context and never calls
          _resolve_routed_context (verified: only bots/base.py:1764 and :2693 do). This
          override therefore, inside one turn scope: binds the caller with
          bind_ambient_permission_context(permission_context) (as ask does — bots/base.py:1763);
          awaits _resolve_routed_context(question) (verified: intent_router.py:415); returns
          the direct reply through _build_direct_skill_response (verified: bots/base.py:1347)
          when there is one; otherwise calls super().invoke(question, vector_context=<routed
          context>, **kwargs) — invoke forwards **kwargs to create_system_prompt (verified:
          bots/base.py:1157; vector_context parameter — bots/abstract.py:5033). A caller-supplied
          vector_context is discarded. Without a bound identity the envelope is `denied` and
          the call runs with no tools."""

      async def seed_graph(self, store: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
          """Runs GraphSeedLoader (M10) on seed_file when set; StaleSeedError propagates."""

      def context_extra(self) -> dict[str, Any]:
          """Extra keys for graph_context[0]; {} by default."""

      def _get_permission_context(self) -> dict[str, Any]:
          """principal_from_ambient() without the login mapping."""

      def _describe_caller(self) -> dict[str, Any]:   # verified: bots/abstract.py:5208
          """super() plus the principal entity record when one is bound."""

      @staticmethod
      def _is_ontology_enabled() -> bool:   # overrides mixin.py:747
          """Always True: the class is ontology-governed by definition."""

      def _discover_strategies(self, prompt: str) -> list[RoutingType]:   # verified: intent_router.py:514
          """[RoutingType.GRAPH_PAGEINDEX] when governed_only, else super()."""

      def _fast_path(self, prompt, strategies, candidates) -> RoutingDecision:  # verified: intent_router.py:568
          """Confidence-1.0 graph decision when governed_only, else super()."""

      async def _build_fallback_prompt(self, prompt, trace) -> str:   # verified: intent_router.py:1258
          """Fixed 'information unavailable; no operation was executed' text when governed_only."""

      async def ontology_process(
          self, query: str, user_context: dict[str, Any], tenant_id: str, domain: str | None = None
      ) -> ContextEnvelope:   # overrides mixin.py:168
          """Steps 2–5 of §2 Overview. query, user_context and domain are ignored. Denies
          when no principal is bound, when tenant_id or the principal tenant differ from the
          agent tenant, or when no policy is authorized. A catalog or graph read failure
          returns state='tool_failed' with a fixed message. Tools are materialized only
          inside an active turn scope with enable_tools; otherwise the bundle is built with
          materialize=False. Never returns a vector-sourced context."""

      async def shutdown(self, **kwargs: Any) -> None:
          """Clean the skill toolkit, deactivate routing, delegate to super()."""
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
      a stale demo database and retries; demo principal_aliases from COMPANY_DEMO_PRINCIPALS;
      context_extra() returning {'mode': …}; toolkit and guard factories from tools.py."""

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
  - Seed: policies drop `steps`, `chapter`, `dataset_names` and `projects` in favour of `scope`
    (`datasets`, `projects`); seed `revision` is bumped.
  - Deleted: `agents/ontology_agent_support/policy.py` (the unused `CompanyPolicyExecutor`);
    `CompanyArguments`, `CompanySelection`, `CompanyPolicy` and `CompanyExecution` in `models.py`;
    `packages/ai-parrot/tests/bots/test_ontology_company_policy.py`, whose 11 tests exercise only
    the deleted executor — each denial it covers is re-expressed as a guard test in M4.
  - `bootstrap.py` drops the seed models, `_validate_seed`, `_validate_step_parameters`,
    `_validate_policy_authorization` and `_seed_company_graph`; it keeps the finance fixture
    validation, `configure_finance_datasets` and the SQLite stale-database removal, and passes its
    finance/skill digest to the loader as `extra_checksum`.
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
            and every scope key an operation's allowed_from names is present in its policy.

          Protocol: checksum = sha256 over canonical seed JSON, the merged ontology (without
          layers and merge_timestamp) and extra_checksum. A state document in collection
          `bootstrap_state`, key `seed`, holds {revision, checksum, ready}. Same revision and
          checksum with ready=True → return False. Different revision or checksum →
          StaleSeedError, nothing written. Otherwise write ready=False, ensure every entity
          and relation collection, upsert nodes by key_field, create edges, then write
          ready=True last.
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
| `test_principal_alias_only_on_http` | M2 | alias applied on `http`, ignored on other channels |
| `test_catalog_filters_disabled_and_unauthorized` | M3 | disabled, not default-deny, undeclared and role-less policies excluded |
| `test_catalog_target_is_self_needs_entity` | M3 | listed with a bound entity, excluded without |
| `test_catalog_duplicate_operation_raises` | M3 | `PolicyGraphError` |
| `test_guarded_tool_keeps_name_and_schema` | M4 | name, schema, policy note in description |
| `test_guard_allowed_from_denies_outside_scope` | M4 | `PermissionError`; inner tool not called |
| `test_guard_principal_argument_self_only` | M4 | own key allowed; another key denied; role-authorized caller allowed |
| `test_guard_max_rows` | M4 | above the cap, bool and non-int denied; absent allowed |
| `test_shared_tool_unions_scope_and_takes_largest_cap` | M4 | one tool granted by two policies |
| `test_named_guard_runs_after_declared_guards` | M4 | order; unknown name rejected at construction |
| `test_builder_materialize_false_calls_no_factory` | M4 | names as `Toolkit.method` |
| `test_builder_source_unavailable_and_factory_error` | M4 | both statuses; no exception text in the generic one |
| `test_builder_only_builds_granted_toolkits` | M4 | an unauthorized operation's toolkit factory is never called |
| `test_bundle_cleanup_survives_errors_and_cancel` | M4 | every toolkit released; no raise |
| `test_turn_scope_releases_on_success_error_cancel` | M5 | cleanup awaited in each case |
| `test_turn_scopes_isolated_between_concurrent_asks` | M5 | two tasks, two bundles |
| `test_execute_llm_call_passes_only_bundle_tools` | M5 | tools set inside a turn; disabled with none; untouched outside |
| `test_stream_request_uses_request_tools_overlay` | M5 | `RequestToolPreparation.request_tools` |
| `test_ask_stream_scope_open_until_exhausted` | M5 | bundle alive during iteration, released after |
| `test_invoke_runs_inside_turn_scope` | M5 | scope open during `super().invoke`, released after, also on error |
| `test_governed_context_shape` | M6 | caller row, group rows, tool hint, metadata |
| `test_agent_denies_without_principal_or_tenant` | M7 | both denials |
| `test_agent_governed_only_routing` | M7 | single strategy, fixed fallback text |
| `test_agent_configure_requires_governance` | M7 | `ValueError` |
| `test_agent_no_tools_outside_turn` | M7 | `ontology_process` called directly materializes nothing |
| `test_agent_invoke_routes_and_grants_tools` | M7 | `invoke` with a permission context: routed context in the system prompt, only bundle tools reach the client |
| `test_agent_invoke_without_identity_denied` | M7 | `invoke` with no permission context: `denied` envelope, no tools |
| `test_agent_invoke_restores_ambient_identity` | M7 | ambient permission context after `invoke` equals the one before |
| `test_agent_warns_on_unguarded_grant` | M7 | one warning per unguarded grant; `configure` succeeds; guarded grants log nothing |
| `test_agent_identity_from_files` | M7 | role/goal/capabilities read from `identity_dir` |
| `test_agent_always_ontology_enabled` | M7 | enabled with the global flag off |
| `test_seed_rejects_unknown_collection_and_dangling_edge` | M10 | one case per validation rule; store receives no write |
| `test_seed_rejects_policy_missing_scope_key` | M10 | governance cross-check |
| `test_seed_is_idempotent` | M10 | second `load` returns False and writes nothing |
| `test_seed_stale_revision_or_checksum_raises` | M10 | `StaleSeedError` for each; `extra_checksum` change counts |
| `test_seed_interrupted_run_resumes` | M10 | `ready=False` marker with same checksum seeds again |

### Integration Tests
| Test | Description |
|---|---|
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` (12 ported) | the example's behaviours on the new base, SQLite store, fake client |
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
- [ ] AC4: a principal alias takes effect only on the `http` channel and logs a warning.
- [ ] AC5: `PolicyCatalog.authorized` never returns a disabled, non-default-deny, undeclared or duplicated operation.
- [ ] AC6: a `target_is_self` rule authorizes only a principal bound to its graph entity.
- [ ] AC7: a tool reaches the LLM only when an authorized policy grants it.
- [ ] AC8: every guard denial happens before the inner tool runs.
- [ ] AC9: a tool granted by several policies is guarded with the union of their scopes and the largest `max_rows`.
- [ ] AC10: a `ToolGrant` naming an unregistered toolkit or guard fails at `configure()`, not at call time.
- [ ] AC11: a toolkit factory is called only for toolkits an authorized policy grants, at most once per turn.
- [ ] AC12: a `source_status` reason never contains provider or driver exception text unless a factory raised `SourceUnavailable`.
- [ ] AC13: the turn's tools are released on success, failure, timeout and cancellation.
- [ ] AC14: two concurrent turns on one agent instance never see each other's tools.
- [ ] AC15: inside a turn the LLM client receives exactly the bundle's tools; with none, tools are disabled; the global `tool_manager` holds no business tool.
- [ ] AC16: the governed context lists, per authorized group, its knowledge, skills, operations and source status, and names the turn's tools in `tool_hint`.
- [ ] AC17: `OntologyAgent` denies when no principal is bound or tenants differ.
- [ ] AC18: no `OntologyAgent` outcome carries a vector-sourced context.
- [ ] AC19: with `governed_only`, the router offers only `GRAPH_PAGEINDEX` and the fallback prompt is the fixed text.
- [ ] AC20: `ontology_process` called outside a turn scope instantiates no toolkit.
- [ ] AC21: no module created by this spec under `parrot/knowledge/ontology/` or `parrot/bots/` imports `sqlite_store` or `graph_store`.
- [ ] AC22: the 12 behaviours covered by `test_ontology_company_agent.py` pass on the migrated example.
- [ ] AC23: `agents/ontology_agent.py` has at most 110 lines; `agents/ontology_agent_support/policy.py` does not exist; the strings `__company_op_`, `CompanyPolicyExecutor` and `CompanySelection` appear nowhere in the repository outside `sdd/`.
- [ ] AC24: which tools each operation grants appears in exactly one file (`company.ontology.yaml`).
- [ ] AC25: the migrated example sets no `role`, `goal`, `capabilities`, group description or operation description in Python.
- [ ] AC26: documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] AC27: `GraphSeedLoader.load` writes nothing when any validation rule in M10 fails.
- [ ] AC28: loading the same seed twice leaves the graph unchanged and returns `False` the second time.
- [ ] AC29: a changed revision, seed, ontology or `extra_checksum` raises `StaleSeedError` without writing.
- [ ] AC30: the `ready=True` marker is the last write of a successful load.
- [ ] AC31: `OntologyAgent` grants tools with the global ontology flag off.
- [ ] AC32: `ruff check` passes on every touched file.
- [ ] AC33: `OntologyAgent.invoke` with an authorized caller hands the LLM client exactly the tools of that turn and releases them on return or error.
- [ ] AC34: `OntologyAgent.invoke` with no bound identity runs with no tools and leaves the ambient permission context as it found it.
- [ ] AC35: a `ToolGrant` with no guard is accepted and logs one warning at `configure()` naming the operation, toolkit and method.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

Verified against `origin/dev` at `cd3245831c`. Paths below are relative to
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
from parrot.tools.ambient_context import ambient_permission_context      # tools/ambient_context.py:32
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

# tools/manager.py
class ToolManager(MCPToolManagerMixin):                                   # :303
    async def cleanup_toolkits(self) -> None                              # :3184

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
| `OntologyAgent.ontology_process` | `IntentRouterMixin._run_graph_pageindex` | called with `tenant_id=self._tenant_id` | `bots/mixins/intent_router.py:861` |
| `OntologyTurnToolsMixin.execute_llm_call` | `AbstractBot.execute_llm_call` | `tools` / `use_tools` keyword arguments | `bots/abstract.py:1650` |
| `OntologyTurnToolsMixin._prepare_stream_request` | `ask_stream` | `RequestToolPreparation.request_tools` overlay | `bots/base.py:2496`, `:2877` |
| `PolicyCatalog.authorized` | `GraphDocumentStore.get_all_nodes` | method call | `knowledge/ontology/contracts.py:57` |
| `PrincipalResolver.resolve` | `GraphDocumentStore.query_documents` | method call | `knowledge/ontology/contracts.py:81` |
| `OntologyToolBuilder.build` | toolkits | `get_tools()`, matched on `_method_name` | `tools/toolkit.py:544`, `:636` |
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
- The `rag` preset's handling of the capabilities layer is (unverified — check before M7 sets a prompt preset)

### Edit Sites (Blueprint Anchors)

Verified against: `cd3245831c`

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
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | `import importlib.util` | `test_ontology_company_agent.py:6` | 1 |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` | DELETE | — | — | — |
| `wiki/knowledge/ontology-governed-operations.md` | CREATE | — | — | — |
| `wiki/bots/agents/ontology-agent.md` | MODIFY | `# Ontology company agent` | `ontology-agent.md:6` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Behaviour is moved, not redesigned. M2, M3, M5 and M6 take each rule from the example code they replace; M4 keeps `PolicyGuardedTool` and `OntologyToolBundle` as they are. Where the example has a company-specific literal (chapter names, `hr_reader`, toolkit names), the moved rule reads the declared value instead.
- Cooperative `__init__(**kwargs)` across the mixins and `BasicAgent`, as `CompanyOntologyAgent.__init__` does today.
- Explicit `__aenter__` / `__aexit__` for the turn scope, not `@asynccontextmanager` (the example replaced one with the other in `1809203688`).
- Pydantic v2 models with `extra="forbid"` for everything parsed from YAML or the graph.
- `self.logger` / module `logging.getLogger(__name__)`; a failed toolkit is logged by exception type name, never with its message.

### Known Risks / Gotchas
- **The guard is the enforcement point.** The LLM chooses tools and arguments freely among those granted. Nothing but the guard stops a call outside the policy scope, so a tool with no guard is limited only by which operations grant it. M4 tests each guard kind against a call the model could plausibly make.
- **Self-service needs the graph entity.** `principal_argument` compares with `principal.entity_key`; a principal with no bound entity is not authorized by `target_is_self` at all (M3), so the tool is not granted.
- **Shared tools widen.** A tool granted by two operations gets the union of their scopes. An operator who needs a narrower scope for one of them must grant a different method.
- **Async generator scope.** `ask_stream` holds the scope open while the consumer iterates. A consumer that abandons the stream without closing it delays cleanup until the generator is collected; tests close the stream explicitly.
- **ContextVar and tasks.** The state is set in the task that runs `ask`; tool calls run in the same context. A tool that spawns its own task still sees the state (context is copied), but must not replace the bundle.
- **MRO.** `OntologyTurnToolsMixin` must come first so its `ask` / `execute_llm_call` wrap every other mixin's. `ModelSwitchingMixin` also overrides `execute_llm_call`; combining both is untested here.
- **Seed revision.** Changing the persisted policy shape invalidates existing demo databases; the example's `seed_graph` override recreates them in demo mode, connected mode needs the bumped revision.
- **Ported tests reach into internals.** `test_ontology_company_agent.py` loads `agents/ontology_agent.py` by path and calls private methods. Port each test to the public surface keeping its assertion; do not delete a behaviour because its entry point moved.
- **Live quality.** Deterministic tests use a fake client and will not see a tool-choice regression; run `examples/ontology_agent/run_test_script.py` against a live model before closing M8.
- **Identity and the `rag` preset.** See the unverified entry in §6.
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
    statement: The tools a governed ontology operation grants, and their guards, are declared only in the ontology YAML; the graph Policy node carries instance state only.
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
    statement: A governed ontology agent takes identity, tenant and roles only from the authenticated session; caller-supplied context never overrides them.
    relation: requires
    about: [bots, auth]
    targets: ["sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin"]
    contradicts: []
    supersedes: []
    rationale: "ontology_process receives a user_context a call site can fill; a governed agent must not let it impersonate."
    rejected_alternatives:
      - "Flip the merge order for every OntologyRAGMixin agent"
  - id: governed-tools-per-turn
    statement: An ontology agent gives the model, for one turn, only the tools its authorized policies grant, each behind a guard that enforces the policy scope on every call, and releases them when the turn ends.
    relation: constrains
    about: [bots, tools]
    targets: ["sym:packages/ai-parrot/src/parrot/bots/base.py#RequestToolPreparation"]
    contradicts: []
    supersedes: []
    rationale: "The example moved to this model on 2026-12-10; the model chooses tools with ordinary function calling and the policy is enforced where the call happens."
    rejected_alternatives:
      - "A typed operation selector followed by a deterministic step executor"
      - "Register every business tool in the global tool manager and filter by prompt"
```

## Consequences

<!-- decision-audit: input_digest=sha256:2592c5ac46cdbefe535ebd8fef76ff98bd2e93f07d23e8e16956cf910c924b29 evaluation_digest=sha256:7a926c40df6a24921f37fce451c0585d82d7dccf33a758eb15b7d07ebd091daa rules_version=1 status=pass -->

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
  "evaluation_digest": "sha256:7a926c40df6a24921f37fce451c0585d82d7dccf33a758eb15b7d07ebd091daa",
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
  "input_digest": "sha256:2592c5ac46cdbefe535ebd8fef76ff98bd2e93f07d23e8e16956cf910c924b29",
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
- [x] Q5: `invoke()` — *Resolved by Jesus Lara, 2026-12-10*: wrapped too. M5 opens the scope; `OntologyAgent.invoke` (M7) binds the caller and runs the router, because `BaseBot.invoke` does neither.
- [x] Q6: FEAT-1008 built on `PolicyCatalog.resolve`, a traversal pattern per policy and `OperationDef.plane`, none of which exist in this version. — *Resolved 2026-12-10*: FEAT-1008 was revised to version 0.3 in the same commit; it now only adds an optional `pages` keyword to `PolicyCatalog`.
- [x] Q7: Unguarded grants — *Resolved by Jesus Lara, 2026-12-10*: allowed, with a warning at `configure()`.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (no accepted exploration document; version 0.5 rewrites the spec on the example's current model, from the code on `dev`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/ontology-governed-operations.md` — create: `governance` and `operations` YAML reference, trust split, turn cycle, the four guard kinds, toolkit and guard factories.
  - `wiki/bots/agents/ontology-agent.md` — update: building an agent on `OntologyAgent`; the company example after migration.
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
- **Shared files**: none across modules (`schema.py` + `merger.py` belong to M1).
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
| 0.6 | 2026-12-10 | Jesus Lara / Claude | Resolve Q5 and Q7: `invoke()` wrapped and routed by `OntologyAgent`; unguarded grants allowed with a warning |
| 0.5 | 2026-12-10 | Jesus Lara / Claude | Rewritten on the guarded-tools-per-turn model of the example (`1809203688`): operations declare tool grants and guards; new turn-scope mixin, guarded-tool builder and governed context; typed selector, step executor, `run_operation`, `trust_session_identity` and `OperationDef.plane` removed |
