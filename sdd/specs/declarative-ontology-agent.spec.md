---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [ontology, agents, routing, policy, identity]
docs:
  policy: required
  pages:
    - wiki/knowledge/ontology-governed-operations.md
    - wiki/bots/agents/ontology-agent.md
  api_modules:
    - parrot.bots.ontology
    - parrot.knowledge.ontology.policy
    - parrot.knowledge.ontology.selection
    - parrot.knowledge.ontology.executor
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

FEAT-998 entregó `agents/ontology_agent.py` (`CompanyOntologyAgent`) como ejemplo de un agente
gobernado por un grafo ontológico. Para construirlo hicieron falta unas 2.470 líneas de Python
(824 en el agente y 1.643 en `agents/ontology_agent_support/`), y la mayor parte no es del dominio
"empresa demo": es la maquinaria que cualquier agente ontológico gobernado necesita.

- El ejemplo rodea a `OntologyRAGMixin` en lugar de usarlo: declara triggers artificiales
  (`__company_op_<op>_<hash>__`) para forzar el patrón, sobreescribe `ontology_process`,
  `_run_graph_query` y `_build_and_dispatch`, y pasa el estado de la petición por un `ContextVar`
  propio.
- El contrato de cada operación está declarado tres veces: `_ARGUMENT_CONTRACTS` en el agente,
  `_OPERATION_CONTRACTS` / `_ARGUMENT_CONTRACTS` / `_expected_parameters` en
  `ontology_agent_support/policy.py`, y las policies de `company.seed.json`. Descripciones, ejemplos
  e hints viven en cuatro diccionarios más.
- La autorización se evalúa dos veces (filtro manual por rol en `_authorized_policies` y
  `AuthorizationChecker` en el ejecutor).
- La identidad del llamante se proyecta a mano desde `ambient_permission_context()` y se cruza con
  el seed JSON en vez de con el grafo.
- `OntologyRAGMixin.ontology_process` mezcla `{**pctx, **user_context}`: el contexto que pasa el
  llamador pisa al de la sesión autenticada. El ejemplo lo esquiva con `del user_context`.

Construir un segundo agente ontológico gobernado hoy significa copiar ese código.

### Goals

- G1: Las operaciones gobernadas se declaran una sola vez, en el YAML de la ontología
  (descripción, ejemplo, argumentos, pasos, restricciones).
- G2: Una clase `OntologyAgent` en core ejecuta el ciclo completo — identidad, catálogo autorizado,
  selección, validación del Policy Graph, ejecución, envelope — sin código por agente.
- G3: La identidad del llamante sale solo de la sesión autenticada y de la entidad principal
  declarada en la ontología, resuelta contra el grafo.
- G4: Selección, catálogo y ejecución son componentes de `parrot/knowledge/ontology/` utilizables
  desde `OntologyRAGMixin` sin heredar de `OntologyAgent`.
- G5: `CompanyOntologyAgent` se migra a `OntologyAgent` conservando su comportamiento observable;
  sirve de prueba de regresión.
- G6: Los componentes nuevos hablan solo con los contratos `GraphDocumentStore` y
  `OntologyTraversalStore`; ninguno importa un backend concreto.
- G7: Un agente siembra su grafo desde un fichero de seed validado contra la ontología, sin código
  de siembra propio.

### Non-Goals (explicitly out of scope)

- Lectura federada desde varios planos de conocimiento en `OntologyRAGMixin`. Va en un spec
  hermano que entregará un store federado sobre los mismos contratos. Este spec solo reserva el
  campo `OperationDef.plane`, que se valida y no se usa.
- Cambiar el pipeline no gobernado de `OntologyRAGMixin.ontology_process` (intent resolver,
  extracción de entidades, cadena de degradación, caché).
- Operaciones de escritura: todas las operaciones siguen siendo de solo lectura.
- Deferred: recrear una base de datos sembrada con otra revisión — borrar el fichero del tenant es
  propio de SQLite y se queda en el ejemplo; lo justificaría una operación `drop_tenant` en el
  contrato del store.
- Deferred: lenguaje de restricciones general — solo entran `max_period_days` y `allowed_from`;
  una tercera restricción que no sea expresable con ellas lo justificaría.
- Deferred: más de tres pasos por operación — el límite de FEAT-998 se conserva.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:02d61fbeb26f277eb9b789c9abbe4193b4db7da085b243d2e285e928e1c6dc98 evaluation_digest=sha256:01ee7072debadadbbe3047c8596197aeb93f6f0dceaef971711ae201f98990d1 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

El YAML de la ontología gana dos secciones: `governance` (qué entidad guarda las policies, con qué
patrón se resuelve una policy, cuál es la entidad principal, qué grupos de operaciones hay) y
`operations` (el contrato de cada operación). El YAML es la única fuente del contrato; el nodo
Policy del grafo guarda solo el estado de instancia: identidad, revisión, `enabled`, autorización y
alcance (`scope`).

Ciclo de una petición en `OntologyAgent.ontology_process`:

1. `principal_from_ambient()` proyecta la sesión autenticada; `PrincipalResolver` la cruza con la
   entidad principal del grafo. Sin identidad válida o con tenant distinto: envelope `denied`.
2. `PolicyCatalog.authorized()` lee las policies y devuelve las que el llamante puede pedir.
3. `OperationSelector.select()` pide al cliente LLM una selección tipada sobre ese catálogo. El
   resultado es una operación, o una de tres salidas sin ejecución: capacidades, identidad,
   aclaración.
4. `OntologyRAGMixin.run_operation()` resuelve la policy con el patrón declarado
   (`execute_pattern`), la valida contra el contrato YAML y la entrega a `PolicyExecutor`.
5. `PolicyExecutor.execute()` autoriza una vez con `AuthorizationChecker`, aplica restricciones,
   despacha los pasos con `ToolCallDispatcher` sobre un `ToolManager` por petición y devuelve un
   resultado acotado que se adapta a `ContextEnvelope`.

Ningún fallo del camino gobernado degrada a vector o PageIndex: todos terminan en un envelope
`denied`, `ambiguous`, `auth_required` o `tool_failed`.

Reparto de confianza:

| Dato | Fuente | Quién lo cambia |
|---|---|---|
| Contrato de la operación (argumentos, pasos, plantillas de parámetros, skill, source) | YAML `operations` | Revisión de código |
| Estado de la policy (`enabled`, `revision`, reglas de autorización, `scope`, `max_rows`) | Nodo Policy del grafo | Operación del grafo |
| Identidad, tenant, roles | Sesión autenticada (`ambient_permission_context`) | Host |
| Operación elegida y valores de argumentos | LLM, validados contra el contrato | — |

### Component Diagram

```
IntentRouterMixin._run_graph_pageindex
        │
        ▼
OntologyAgent.ontology_process
        │
        ├─→ principal_from_ambient ─→ PrincipalResolver ──→ OntologyTraversalStore.find_by_field
        ├─→ PolicyCatalog.authorized ─────────────────────→ GraphDocumentStore.get_all_nodes
        ├─→ OperationSelector.select ─────────────────────→ AbstractClient.invoke
        │        └─→ capabilities / identity / clarification envelopes
        └─→ OntologyRAGMixin.run_operation
                 ├─→ PolicyCatalog.resolve ───────────────→ OntologyTraversalStore.execute_pattern
                 └─→ PolicyExecutor.execute
                          ├─→ AuthorizationChecker.check
                          ├─→ ToolCallDispatcher.dispatch (ToolManager por petición)
                          └─→ result normalizers (hook de dominio)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `OntologyRAGMixin` | modifies | añade `run_operation` y `trust_session_identity`; el pipeline existente no cambia con el valor por defecto |
| `OntologyDefinition` / `MergedOntology` | modifies | campos `operations` y `governance` con valor por defecto vacío |
| `OntologyMerger` | modifies | fusiona `operations` y `governance` entre capas |
| `IntentRouterMixin` | extends | `OntologyAgent` sobreescribe `_discover_strategies`, `_fast_path`, `_build_fallback_prompt` |
| `AuthorizationChecker` | uses | una sola evaluación, dentro de `PolicyExecutor` |
| `ToolCallDispatcher` | uses | render Jinja2 con `extras.arguments`, `extras.request_id`, `extras.policy` |
| `SkillFileToolkit` | uses | carga la skill declarada por la operación |
| `AbstractBot._describe_caller` | extends | prerrequisito: llega a `dev` antes de M7 (§8 Q1) |
| `IdentityMixin` | extends | `OntologyAgent` lo incluye en sus bases; rol, objetivo y capacidades salen de ficheros `identity/` |
| `CompanyOntologyAgent` (ejemplo) | migrates | pasa a heredar de `OntologyAgent` |

### Data Models

```python
class OperationArgument(BaseModel):
    type: Literal["string", "date", "enum"] = "string"
    required: bool = True
    enum: list[str] | None = None          # obligatorio cuando type == "enum"
    hint: str | None = None                # texto para la aclaración
    entity: str | None = None              # entidad cuya clave contiene el argumento
    allowed_from: str | None = None        # clave de GraphPolicy.scope a la que debe pertenecer el valor

class OperationDef(BaseModel):
    group: str
    description: str
    example: str
    arguments: dict[str, OperationArgument] = {}
    skill: str | None = None
    source: str | None = None              # _key del nodo Source enlazado; None = no debe haber
    steps: list[ToolCallSpec] = []         # máximo 3
    max_period_days: int | None = None     # requiere argumentos start_date y end_date
    plane: str | None = None               # reservado; validado, sin efecto

class PrincipalDef(BaseModel):
    entity: str
    user_field: str = "user_id"
    roles_field: str | None = None         # solo lo usa principal_aliases
    display_fields: list[str] = []

class GovernanceDef(BaseModel):
    policy_entity: str
    policy_pattern: str                    # nombre de un traversal_pattern
    principal: PrincipalDef | None = None
    groups: dict[str, str] = {}            # grupo -> descripción

class GraphPolicy(BaseModel):              # documento del nodo Policy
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
    entity_id: str | None = None           # "<collection>/<key>" de la entidad principal
    record: dict[str, Any] | None = None   # display_fields de la entidad
    login: dict[str, str] = {}

class OperationSelection(BaseModel):
    decision: Literal["operation", "clarification", "capabilities", "identity"]
    operation_id: str | None = None
    arguments: dict[str, Any] = {}
    clarification: str | None = None

class PolicyExecution(BaseModel):
    state: Literal["ok", "denied", "ambiguous", "auth_required", "tool_failed"]
    policy_id: str | None
    revision: int | None
    sources: list[str]
    result: dict[str, Any]
    error: str | None = None
    auth_prompt: dict[str, Any] | None = None
```

Todos con `model_config = ConfigDict(extra="forbid")`.

Ejemplo de YAML resultante (fragmento):

```yaml
governance:
  policy_entity: Policy
  policy_pattern: policy_by_operation
  principal: {entity: Employee, user_field: user_id, roles_field: roles, display_fields: [name, department]}
  groups:
    labor: Self-service or HR-authorized fictional labor records.
operations:
  labor_records:
    group: labor
    description: contracts, time entries, leave balances or absences of one employee
    example: Show the contracts of E001 for 2026.
    skill: labor-management
    source: demo-workforce
    arguments:
      employee_id: {entity: Employee, hint: an employee id such as E001}
      record_kind: {type: enum, enum: [contracts, time_entries, leave_balances, absences]}
      start_date: {type: date, required: false}
      end_date: {type: date, required: false}
    steps:
      - toolkit: DemoWorkforceToolkit
        method: labor_records
        result_binding: labor_records
        empty_team_behavior: fail
        parameters:
          employee_id: "{{ extras.arguments.employee_id }}"
          record_kind: "{{ extras.arguments.record_kind }}"
          start_date: "{{ extras.arguments.start_date }}"
          end_date: "{{ extras.arguments.end_date }}"
```

### New Public Interfaces

```python
from parrot.bots.ontology import OntologyAgent

@register_agent(name="ontology-agent")
class CompanyOntologyAgent(OntologyAgent):
    ontology_dir = _ASSETS_DIR
    ontology_file = "company.ontology.yaml"
    graph_backend = "sqlite"
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Operation schema | R7 | `ToolCallSpec`, `AuthorizationSpec` — verified: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:229`, `:212`; `OntologyMerger._merge_search_views` as merge model — `merger.py:403`. Nothing declares operations: Does NOT Exist `OperationDef` (query: `git grep -n "class OperationDef" origin/dev -- packages agents`) | G1, AC1, AC2 | 4 models, 2 fields ×2, 1 merge method | ~130 |
| M2: Principal | R7 | `ambient_permission_context` — verified: `packages/ai-parrot/src/parrot/tools/ambient_context.py:32`; `OntologyTraversalStore.find_by_field` — `contracts.py:134`. Does NOT Exist `principal_entity` / `PrincipalResolver` (query: `git grep -n -E "principal_entity\|class PrincipalResolver" origin/dev -- packages agents`) | G3, AC3, AC4 | 1 model, 1 function, 1 class | ~110 |
| M3: Policy catalog | R7 | `GraphDocumentStore.get_all_nodes` — `contracts.py:57`; `OntologyTraversalStore.execute_pattern` — `contracts.py:160`. Does NOT Exist `PolicyCatalog` (query: `git grep -n "class PolicyCatalog" origin/dev -- packages agents`) | G2, G6, AC5, AC6 | 2 models, 1 class, 1 exception | ~170 |
| M4: Operation selector | R7 | `AbstractClient.invoke(output_type=…)` — verified: `packages/ai-parrot/src/parrot/clients/base.py:2112`; `ContextEnvelope` / `EnrichedContext` — `schema.py:629`, `:586`. Does NOT Exist `OperationSelector` (query: `git grep -n "class OperationSelector" origin/dev -- packages agents`) | G2, AC7, AC8, AC9 | 1 model, 1 function, 1 class, 3 envelope builders | ~260 |
| M5: Policy executor | R7 | `AuthorizationChecker.check` — `authorization.py:91`; `ToolCallDispatcher.dispatch` — `tool_dispatcher.py:280`; `ToolManager.add_tool` / `cleanup_toolkits` — `packages/ai-parrot/src/parrot/tools/manager.py:931`, `:3184`; `SkillFileToolkit.load_skill` — `packages/ai-parrot/src/parrot/skills/tools.py:477`. Does NOT Exist `PolicyExecutor` (query: `git grep -n "class PolicyExecutor" origin/dev -- packages agents`) | G2, G6, AC10–AC13 | 1 model, 1 class, 2 type aliases | ~240 |
| M6: Mixin entry | R6 | `OntologyRAGMixin.ontology_process` — `mixin.py:168`, merge line `mixin.py:207` | G4, AC14, AC15 | 1 attribute, 1 method, 1 changed line | ~60 |
| M7: OntologyAgent | R7 | `IntentRouterMixin` hooks — `packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:514`, `:568`, `:1258`; `BasicAgent` — `packages/ai-parrot/src/parrot/bots/agent.py:63`; `TenantOntologyManager` — `tenant.py:29`; `create_ontology_graph_store` — `contracts.py:187`; `extra_rag_rules` — `packages/ai-parrot/src/parrot/bots/abstract.py:1966`. Does NOT Exist `OntologyAgent` (query: `git grep -n -E "class OntologyAgent\b" origin/dev -- packages agents`) | G2, G3, AC16–AC19 | 1 class | ~230 |
| M8: Example migration | R2 | M1–M7 and M10 of this spec | G5, AC20–AC22 | YAML sections, agent subclass, normalizers + toolkit factories kept from the example | net −1,300 |
| M9: Documentation | R7 | `wiki/bots/agents/ontology-agent.md` (existing page) | AC23 | 1 new page, 1 updated page | docs |
| M10: Graph seed loader | R7 | `GraphDocumentStore.initialize_tenant` / `ensure_collection` / `upsert_nodes` / `create_edges` / `get_document` / `upsert_document` — verified: `contracts.py:35`, `:39`, `:43`, `:53`, `:65`, `:69`. Does NOT Exist `GraphSeedLoader` (query: `git grep -n -E "class GraphSeedLoader\|def load_graph_seed" origin/dev -- packages agents`) | G7, AC25–AC28 | 1 exception, 1 class | ~160 |

Totals: 10 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 1 · new 8 · deferred 3 · est. new LOC ~1,360 (core), example net −1,450

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | models and fields in §2 Data Models; merge rule in the skeleton | — |
| M2 | yes | projection rules in the skeleton docstrings | — |
| M3 | yes | row shape and checks in the skeleton docstrings | — |
| M4 | no | — | prompt wording drives live selection quality |
| M5 | yes | preflight order and failure mapping in the skeleton docstrings | — |
| M6 | yes | one method, one line | — |
| M7 | no | — | MRO and lifecycle interplay with `IntentRouterMixin` / `BasicAgent` |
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
  class OperationArgument(BaseModel):
      """One declared argument. Raises ValueError when type == 'enum' and enum is empty."""

  class OperationDef(BaseModel):
      """Contract of one governed operation.

      Raises ValueError when: steps has more than 3 items; max_period_days is set and
      'start_date'/'end_date' are not both declared as type 'date'; a step's
      credential_mode is not 'requesting_user'.
      """

  class PrincipalDef(BaseModel):
      """Which entity represents the authenticated caller and how to find it."""

  class GovernanceDef(BaseModel):
      """Where policies live and how one is resolved."""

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
      # merge(), merge_definitions(), merge_with_overlay() pass operations= and governance=
      # (last non-None governance wins) to MergedOntology — verified: merger.py:89, :141, :257
      # _validate_integrity (verified: merger.py:419) additionally raises when governance is set and:
      #   policy_entity or principal.entity is not a declared entity; policy_pattern is not a
      #   declared traversal pattern; an operation's group is missing from governance.groups;
      #   an argument's entity is not a declared entity.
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
      from session.metadata). Returns {} when no context is bound, user_id is blank,
      tenant_id is not a str, or roles is not a collection of str. Accepts a context with a
      .session attribute or a plain dict.
      """

  class PrincipalResolver:
      def __init__(
          self,
          traversal: OntologyTraversalStore,   # verified: contracts.py:111
          tenant_ctx: TenantContext,           # verified: schema.py:531
          aliases: Mapping[str, str] | None = None,
      ) -> None:
          """aliases maps a host user id to a principal entity key or user_field value."""

      async def resolve(self, projection: Mapping[str, Any]) -> Principal | None:
          """Return the principal, or None for an empty projection.

          With governance.principal set, looks the entity up with find_by_field(limit=2) on
          user_field; exactly one match fills entity_id and record, otherwise both stay None.
          An alias applies only when channel == 'http': the principal then takes the aliased
          entity's user_field value, roles_field roles and the agent tenant, and a warning is
          logged. Raises ValueError at first use when an alias names no entity.
          """
  ```

### Module 3: Policy catalog
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py`
- **Responsibility**: list the policies a principal may request and resolve one policy with its graph references.
- **Depends on**: M1, M2
- **Interface Skeleton**:
  ```python
  # policy.py  (new)
  class PolicyGraphError(ValueError):
      """The policy graph is missing, not unique or inconsistent with the YAML contract."""

  class GraphPolicy(BaseModel):
      """Persisted policy document. extra='forbid'; identifiers must be non-blank."""

  class ResolvedPolicy(BaseModel):
      policy: GraphPolicy
      knowledge: dict[str, Any]
      skill: dict[str, Any] | None
      source: dict[str, Any] | None

  class PolicyCatalog:
      def __init__(
          self,
          documents: GraphDocumentStore,       # verified: contracts.py:31
          traversal: OntologyTraversalStore,   # verified: contracts.py:111
          tenant_ctx: TenantContext,
      ) -> None:
          """Raises PolicyGraphError when the merged ontology has no governance section."""

      async def authorized(self, principal: Principal) -> dict[str, GraphPolicy]:
          """Policies the principal may plausibly request, keyed by operation_id.

          Reads get_all_nodes(policy collection). Keeps a policy when it is enabled,
          default_deny is True, its operation is declared, and at least one rule is
          has_role with one of the principal's roles, target_is_self, or always.
          Raises PolicyGraphError on a duplicate operation_id.
          """

      async def resolve(self, expected: GraphPolicy) -> ResolvedPolicy:
          """Resolve one policy through governance.policy_pattern with bind operation_id.

          The pattern returns exactly one row with policy_id, revision, policy (JSON),
          knowledge (JSON), skill (JSON or null), source (JSON or null). Raises
          PolicyGraphError when: the row is not unique; policy_id/revision differ from the
          row or from `expected`; knowledge is missing or lacks title/body/source; the
          skill key differs from OperationDef.skill; the source key differs from
          OperationDef.source (including presence).
          """
  ```

### Module 4: Operation selector
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/selection.py`
- **Responsibility**: obtain one typed, validated selection from the LLM and build the three no-execution envelopes.
- **Depends on**: M1, M2, M3
- **Interface Skeleton**:
  ```python
  # selection.py  (new)
  class OperationSelection(BaseModel):
      """decision == 'operation' requires operation_id; 'clarification' requires none."""

  def build_selection_model(operations: Mapping[str, OperationDef]) -> type[BaseModel]:
      """Structured-output model for the given catalog (pydantic.create_model).

      operation_id is a Literal of the catalog keys; arguments is a model with the union
      of declared argument names, all optional, typed str / date / Literal[enum].
      """

  class OperationSelector:
      def __init__(self, ontology: MergedOntology) -> None: ...

      async def select(
          self,
          client: AbstractClient,              # verified: clients/base.py (invoke at :2112)
          query: str,
          authorized: Mapping[str, GraphPolicy],
          principal: Principal,
          today: date,
      ) -> OperationSelection | None:
          """Ask for one selection over the authorized catalog only.

          Calls client.invoke(prompt, output_type=<model>, use_tools=False). The prompt lists
          each authorized operation (description, group, required, optional), states today's
          date, and states the caller's principal key for first-person references when
          entity_id is set. Returns None when the call fails or returns another type.
          Arguments the chosen operation does not declare are dropped, except those of type
          'date', which are kept so the completeness check reports them as unsupported.
          """

      def check_arguments(self, selection: OperationSelection) -> tuple[list[str], list[str]]:
          """Return (missing required, unsupported) argument names for the selected operation."""

  def capabilities_envelope(ontology: MergedOntology, authorized: Mapping[str, GraphPolicy]) -> ContextEnvelope:
      """state='ok', context.source='ontology-capabilities', one row per authorized operation."""

  def identity_envelope(principal: Principal, ontology: MergedOntology, authorized: Mapping[str, GraphPolicy]) -> ContextEnvelope:
      """state='ok', context.source='ontology-identity'; roles, tenant, record, login, groups, operations."""

  def clarification_envelope(
      query: str,
      ontology: MergedOntology,
      authorized: Mapping[str, GraphPolicy],
      *,
      selection: OperationSelection | None = None,
      note: str | None = None,
  ) -> ContextEnvelope:
      """state='ambiguous'; candidates with description and example; with a selection, also
      operation, missing, unsupported and hints."""
  ```

### Module 5: Policy executor
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/executor.py`
- **Responsibility**: authorize once and run the declared steps of one resolved policy.
- **Depends on**: M1, M2, M3
- **Interface Skeleton**:
  ```python
  # executor.py  (new)
  ToolkitFactory = Callable[[OperationDef, GraphPolicy], Awaitable[Any]]
  ResultNormalizer = Callable[[OperationDef, GraphPolicy, ToolCallSpec, dict[str, Any], Any], Any]

  class PolicyExecution(BaseModel):
      """Bounded result; error text never carries provider or driver exception text."""

  class PolicyExecutor:
      def __init__(
          self,
          traversal: OntologyTraversalStore,
          tenant_ctx: TenantContext,
          *,
          skills: SkillFileToolkit | None = None,           # verified: skills/tools.py:381
          toolkit_factories: Mapping[str, ToolkitFactory],  # keyed by ToolCallSpec.toolkit
          normalizers: Mapping[str, ResultNormalizer] | None = None,  # keyed by ToolCallSpec.toolkit
          timeout_seconds: float = 30.0,
      ) -> None: ...

      async def execute(
          self,
          operation_id: str,
          resolved: ResolvedPolicy,
          arguments: dict[str, Any],
          principal: Principal,
      ) -> PolicyExecution:
          """Run one operation. Order, each failure ending before any tool call:

          1. Preflight → 'denied': policy disabled or not default_deny; operation_id mismatch;
             principal tenant != tenant_ctx.tenant_id; required argument missing or undeclared
             argument present; enum value outside enum; allowed_from value outside
             policy.scope[<key>]; max_period_days exceeded or end before start.
          2. Authorization → 'denied': AuthorizationChecker.check (verified: authorization.py:91)
             called once, with user_id = principal.entity_id when set (else principal.user_id)
             and resolved_entities built from arguments that declare `entity`.
          3. Under asyncio.timeout(timeout_seconds): load the declared skill, build a
             request-local ToolManager, register only `Toolkit.method` names the steps use
             (via toolkit_factories; a missing factory or method → 'tool_failed'), then
             dispatch each step with ToolCallDispatcher (verified: tool_dispatcher.py:280),
             extras = {arguments, request_id, skills, policy, approved_results}. A parameter
             whose template references an absent optional argument is omitted.
          4. Each step result is unwrapped (ToolResult failure → 'tool_failed'), passed to the
             toolkit's normalizer when one is registered, and stored under result_binding.

          AuthorizationRequired / CredentialRequired → 'auth_required'. TimeoutError and any
          other exception → 'tool_failed' with a fixed message. CancelledError propagates.
          Toolkit cleanup always runs (shielded).
          """
  ```

### Module 6: Mixin entry
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py`
- **Responsibility**: let any `OntologyRAGMixin` agent run an already selected operation and trust the session over caller-supplied context.
- **Depends on**: M3, M5
- **Interface Skeleton**:
  ```python
  # mixin.py  (modifies)
  class OntologyRAGMixin:  # verified: mixin.py:83
      trust_session_identity: bool = False
      """True makes _get_permission_context() win over user_context in ontology_process
      (merge at mixin.py:207 becomes {**user_context, **pctx}). Default keeps today's order."""

      async def run_operation(
          self,
          *,
          catalog: PolicyCatalog,
          executor: PolicyExecutor,
          expected: GraphPolicy,
          arguments: dict[str, Any],
          principal: Principal,
          query: str,
      ) -> ContextEnvelope:
          """Resolve, validate and execute one selected operation; never falls back to vector.

          PolicyGraphError → tool_failed. 'ok' → ContextEnvelope(state='ok',
          context=EnrichedContext(source='ontology', graph_context=[knowledge], metadata=
          {tenant, operation_id, group, policy_id, revision, skills, sources, original_query}),
          tool_result=execution.result). Other states map one to one; 'ambiguous' carries
          {'mention': query, 'candidates': []}.
          """
  ```

### Module 7: OntologyAgent
- **Path**: `packages/ai-parrot/src/parrot/bots/ontology.py`
- **Responsibility**: the agent class that wires M1–M6 into the router and the bot lifecycle.
- **Depends on**: M1–M6, M10
- **Interface Skeleton**:
  ```python
  # bots/ontology.py  (new)
  GOVERNED_OUTCOME_RULES: str
  """Default extra_rag_rules: how to read ok / denied / ambiguous / auth_required /
  tool_failed results and the 'ontology-capabilities' and 'ontology-identity' sources."""

  class OntologyAgent(IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent):
      # IdentityMixin verified: bots/mixins/identity.py:40 · IntentRouterMixin: bots/mixins/intent_router.py:133
      # BasicAgent: bots/agent.py:63
      """Agent whose business answers come only from governed ontology operations."""

      ontology_dir: Path | None = None
      ontology_file: str = "ontology.yaml"
      graph_backend: str = "sqlite"
      governed_only: bool = True
      trust_session_identity: bool = True
      extra_rag_rules: str = GOVERNED_OUTCOME_RULES

      def __init__(
          self,
          *,
          tenant_id: str,
          graph_options: Mapping[str, Any] | None = None,
          skills_dir: Path | None = None,
          toolkit_factories: Mapping[str, ToolkitFactory] | None = None,
          result_normalizers: Mapping[str, ResultNormalizer] | None = None,
          principal_aliases: Mapping[str, str] | None = None,
          **kwargs: Any,
      ) -> None:
          """Forces use_tools=False; defaults prompt_preset='rag' when no system_prompt is given.
          Role, goal and capabilities follow IdentityMixin's order (kwarg, then identity file,
          then class attribute); no company-specific default is set here. When none of them
          gives `capabilities`, configure() derives it from governance.groups."""

      async def configure(self, app: web.Application | None = None) -> None:
          """Idempotent. After super().configure() calls _configure_identity() (verified:
          bots/mixins/identity.py:130; inert unless enable_identity). Builds TenantOntologyManager, the graph store
          (create_ontology_graph_store — verified: contracts.py:187), calls seed_graph, loads
          skills (a rejected skill raises ValueError), builds resolver / catalog / selector /
          executor, registers one CapabilityEntry per group and calls configure_router
          (verified: intent_router.py:169). Raises ValueError when the merged ontology has no
          governance or no operations."""

      seed_file: str | None = None
      """Seed file name under ontology_dir; None seeds nothing."""

      async def seed_graph(self, store: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
          """Called once before the catalog is built. Runs GraphSeedLoader (M10) on seed_file
          when it is set; StaleSeedError propagates."""

      def _get_permission_context(self) -> dict[str, Any]:
          """principal_from_ambient() without the login mapping."""

      def _describe_caller(self) -> dict[str, Any]:
          """super() plus the principal entity record. Requires the AbstractBot caller-identity
          change on dev (§8 Q1)."""

      @staticmethod
      def _is_ontology_enabled() -> bool:   # overrides mixin.py:747
          """Always True: the class is ontology-governed by definition (§8 Q4)."""

      def _discover_strategies(self, prompt: str) -> list[RoutingType]:   # verified: intent_router.py:514
          """[RoutingType.GRAPH_PAGEINDEX] when governed_only, else super()."""

      def _fast_path(self, prompt, strategies, candidates) -> RoutingDecision:  # verified: intent_router.py:568
          """Confidence-1.0 graph decision when governed_only, else super()."""

      async def _build_fallback_prompt(self, prompt, trace) -> str:   # verified: intent_router.py:1258
          """Fixed 'information unavailable; no operation was executed' text when governed_only."""

      async def ontology_process(
          self, query: str, user_context: dict[str, Any], tenant_id: str, domain: str | None = None
      ) -> ContextEnvelope:   # overrides mixin.py:168
          """The cycle in §2 Overview. user_context is ignored. Denies when no principal is
          bound, when tenant_id or the principal tenant differ from the agent tenant, or when
          no operation is authorized. Never returns a vector-sourced context."""

      async def shutdown(self, **kwargs: Any) -> None:
          """Clean the skill toolkit, deactivate routing, delegate to super()."""
  ```

### Module 8: Example migration
- **Path**: `agents/ontology_agent.py`, `agents/ontology_agent/company.ontology.yaml`,
  `agents/ontology_agent/company.seed.json`, `agents/ontology_agent_support/`
- **Responsibility**: express the company example with M1–M7 and delete what they replace.
- **Depends on**: M7
- **Interface Skeleton**:
  ```python
  # agents/ontology_agent.py  (rewritten)
  @register_agent(name="ontology-agent")
  class CompanyOntologyAgent(OntologyAgent):
      """Keeps: env-driven CompanyAgentConfig, seed_file = 'company.seed.json', a seed_graph
      override that recreates a stale demo database and retries, enable_identity = True with
      identity_dir = agents/ontology_agent/identity (role.md, goal.md, capabilities.md),
      demo principal_aliases from COMPANY_DEMO_PRINCIPALS."""

  # agents/ontology_agent_support/policy.py  (modifies; CompanyPolicyExecutor and its contract tables are removed)
  def company_toolkit_factories(config: CompanyAgentConfig, assets_dir: Path) -> dict[str, ToolkitFactory]:
      """DatasetManager, DemoWorkforceToolkit and JiraToolkit (connected mode only) factories."""

  def company_result_normalizers() -> dict[str, ResultNormalizer]:
      """The finance, workforce and Jira normalizers, kept from the current policy.py."""
  ```
  - YAML: the nine identical policy patterns collapse into one `policy_by_operation`; add
    `governance` and `operations`. The `__company_op_*__` triggers are removed.
  - Seed: policies drop `steps`, `chapter`, `dataset_names`, `projects` in favour of `scope`
    (`projects`, `datasets`); seed `revision` is bumped.
  - `models.py` keeps `CompanyAgentConfig` only. `policy.py` keeps only the two functions above. `bootstrap.py` drops
    `_SKILL_METHODS`, `_ALLOWED_METHODS`, `_validate_step_parameters`, the seed models, `_validate_seed`
    and `_seed_company_graph`; it keeps the finance fixture validation, `configure_finance_datasets`
    and the SQLite stale-database removal, and passes its finance/skill digest to the loader as
    `extra_checksum`.

### Module 9: Documentation
- **Path**: `wiki/knowledge/ontology-governed-operations.md`, `wiki/bots/agents/ontology-agent.md`
- **Responsibility**: document the YAML sections, the request cycle and how to build an agent.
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
            GraphPolicy and its operation_id is a declared operation, unique in the seed.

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
| `test_operation_def_rejects_fourth_step` | M1 | more than 3 steps fails validation |
| `test_operation_def_period_requires_date_arguments` | M1 | `max_period_days` without both date arguments fails |
| `test_operation_step_requires_requesting_user` | M1 | another `credential_mode` fails |
| `test_merge_operation_later_layer_replaces` | M1 | same-name operation replaced whole |
| `test_merge_rejects_unknown_group_entity_or_pattern` | M1 | integrity errors for each dangling reference |
| `test_ontology_without_operations_loads_unchanged` | M1 | existing YAML files parse as before |
| `test_principal_from_ambient_rejects_malformed` | M2 | blank user, non-str tenant, bad roles → `{}` |
| `test_principal_resolver_binds_unique_entity` | M2 | one match fills `entity_id` and `record`; zero or two leave them `None` |
| `test_principal_alias_only_on_http` | M2 | alias applied on `http`, ignored on other channels |
| `test_catalog_filters_disabled_and_unauthorized` | M3 | disabled, not default-deny and role-less policies excluded |
| `test_catalog_keeps_target_is_self_policy` | M3 | self-service policy listed without the role |
| `test_catalog_duplicate_operation_raises` | M3 | `PolicyGraphError` |
| `test_resolve_rejects_revision_skill_source_mismatch` | M3 | one case per check in `resolve` |
| `test_selection_model_limits_operation_ids` | M4 | Literal holds only authorized operations |
| `test_select_prunes_undeclared_keeps_dates` | M4 | filler arguments dropped; undeclared dates kept |
| `test_select_returns_none_on_client_failure` | M4 | exception and wrong output type |
| `test_check_arguments_reports_missing_and_unsupported` | M4 | both lists |
| `test_envelope_builders_shapes` | M4 | capabilities, identity, clarification payloads |
| `test_executor_preflight_denials` | M5 | one case per preflight rule; no toolkit factory called |
| `test_executor_authorizes_once_with_entity_id` | M5 | single `check` call; `target_is_self` on entity id |
| `test_executor_omits_absent_optional_parameter` | M5 | parameter dropped from the dispatched step |
| `test_executor_maps_failures` | M5 | auth required, timeout, tool failure, sanitized message |
| `test_executor_cleans_up_on_cancel` | M5 | cleanup runs; `CancelledError` propagates |
| `test_trust_session_identity_precedence` | M6 | session wins when True; old order when False |
| `test_run_operation_maps_states` | M6 | each `PolicyExecution.state` → envelope |
| `test_agent_denies_without_principal_or_tenant` | M7 | both denials |
| `test_agent_governed_only_routing` | M7 | single strategy, fixed fallback text |
| `test_agent_configure_requires_governance` | M7 | `ValueError` |
| `test_agent_identity_from_files` | M7 | role/goal/capabilities read from `identity_dir`; capabilities fall back to governance groups |
| `test_agent_always_ontology_enabled` | M7 | enabled with the global flag off |
| `test_seed_rejects_unknown_collection_and_dangling_edge` | M10 | one case per validation rule; store receives no write |
| `test_seed_rejects_policy_for_undeclared_operation` | M10 | governance cross-check |
| `test_seed_is_idempotent` | M10 | second `load` returns False and writes nothing |
| `test_seed_stale_revision_or_checksum_raises` | M10 | `StaleSeedError` for each; `extra_checksum` change counts |
| `test_seed_interrupted_run_resumes` | M10 | `ready=False` marker with same checksum seeds again |

### Integration Tests
| Test | Description |
|---|---|
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` (17 ported) | the example's behaviours on the new base, SQLite store, fake client |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` (11 ported) | policy denials and results, now through `PolicyExecutor` |
| `test_ontology_agent_end_to_end_sqlite` | minimal two-operation ontology: capabilities, identity, clarification, denied, ok |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py
- packages/ai-parrot/tests/knowledge/ontology/test_principal.py
- packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py
- packages/ai-parrot/tests/knowledge/ontology/test_operation_selection.py
- packages/ai-parrot/tests/knowledge/ontology/test_policy_executor.py
- packages/ai-parrot/tests/knowledge/ontology/test_mixin_run_operation.py
- packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py
- packages/ai-parrot/tests/bots/test_ontology_agent.py
- packages/ai-parrot/tests/bots/test_ontology_company_agent.py
- packages/ai-parrot/tests/bots/test_ontology_company_policy.py
- packages/ai-parrot/tests/knowledge/test_ontology_mixin.py
- packages/ai-parrot/tests/knowledge/test_ontology_merger.py
- packages/ai-parrot/tests/knowledge/test_ontology_schema.py
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def governed_ontology_dir(tmp_path) -> Path:
    """Two-operation ontology (one role-gated, one target_is_self) plus its SQLite seed."""

@pytest.fixture
def bound_principal():
    """Binds a PermissionContext-like object with bind_ambient_permission_context for the test."""
```

---

## 5. Acceptance Criteria

- [ ] AC1: an ontology YAML with `governance` and `operations` parses into `MergedOntology`; one without them parses exactly as before.
- [ ] AC2: the merger rejects a dangling group, entity, or policy pattern reference.
- [ ] AC3: `principal_from_ambient()` returns `{}` for every malformed session shape listed in M2.
- [ ] AC4: a principal alias takes effect only on the `http` channel and logs a warning.
- [ ] AC5: `PolicyCatalog.authorized` never returns a disabled, non-default-deny, undeclared or duplicated operation.
- [ ] AC6: `PolicyCatalog.resolve` raises on every mismatch listed in M3.
- [ ] AC7: the selection model cannot represent an operation outside the authorized catalog.
- [ ] AC8: capabilities, identity and clarification outcomes execute no tool and no pattern other than the catalog read.
- [ ] AC9: an incomplete or over-specified selection yields an `ambiguous` envelope naming missing and unsupported arguments.
- [ ] AC10: every preflight denial in M5 ends before any toolkit factory is called.
- [ ] AC11: `AuthorizationChecker.check` is called exactly once per executed operation.
- [ ] AC12: `PolicyExecution.error` never contains provider or driver exception text.
- [ ] AC13: toolkit cleanup runs on success, failure, timeout and cancellation.
- [ ] AC14: with `trust_session_identity = False`, `OntologyRAGMixin.ontology_process` behaves as on `origin/dev` (`packages/ai-parrot/tests/knowledge/test_ontology_mixin.py` unchanged and green).
- [ ] AC15: with `trust_session_identity = True`, a `user_context` key cannot override a session key.
- [ ] AC16: `OntologyAgent` denies when no principal is bound or tenants differ.
- [ ] AC17: no `OntologyAgent` outcome carries a vector-sourced context.
- [ ] AC18: with `governed_only`, the router offers only `GRAPH_PAGEINDEX` and the fallback prompt is the fixed text.
- [ ] AC19: no module under `parrot/knowledge/ontology/` created by this spec (M10's `seed.py` included), nor `parrot/bots/ontology.py`, imports `sqlite_store` or `graph_store`.
- [ ] AC20: the 28 behaviours covered by the two existing example test files pass on the migrated example (assertions on the `company-capabilities` / `company-identity` source labels move to `ontology-*`).
- [ ] AC21: `agents/ontology_agent.py` has at most 90 lines; `agents/ontology_agent_support/policy.py` defines no `CompanyPolicyExecutor`, `_OPERATION_CONTRACTS` or `_ARGUMENT_CONTRACTS`; the string `__company_op_` appears nowhere in the repository.
- [ ] AC22: each operation's argument names, steps and parameter templates appear in exactly one file (`company.ontology.yaml`).
- [ ] AC23: documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] AC29: the migrated example sets no `role`, `goal` or `capabilities` in Python; they come from `agents/ontology_agent/identity/`.
- [ ] AC30: `OntologyAgent` runs governed operations with the global ontology flag off.
- [ ] AC24: `ruff check` passes on every touched file.
- [ ] AC25: `GraphSeedLoader.load` writes nothing when any validation rule in M10 fails.
- [ ] AC26: loading the same seed twice leaves the graph unchanged and returns `False` the second time.
- [ ] AC27: a changed revision, seed, ontology or `extra_checksum` raises `StaleSeedError` without writing.
- [ ] AC28: the `ready=True` marker is the last write of a successful load.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

Verified against `origin/dev` at `3043d74dfb`. Paths below are relative to
`packages/ai-parrot/src/parrot/` unless they start with `agents/`, `packages/` or `wiki/`.

### Verified Imports
```python
from parrot.knowledge.ontology.mixin import OntologyRAGMixin            # knowledge/ontology/mixin.py:83
from parrot.knowledge.ontology.schema import (                           # knowledge/ontology/schema.py
    AuthorizationSpec, ToolCallSpec, TraversalPattern, OntologyDefinition,
    MergedOntology, TenantContext, EnrichedContext, ContextEnvelope,     # :212 :229 :261 :421 :454 :531 :586 :629
)
from parrot.knowledge.ontology.contracts import (                        # knowledge/ontology/contracts.py
    GraphDocumentStore, OntologyTraversalStore, create_ontology_graph_store,  # :31 :111 :187
)
from parrot.knowledge.ontology.authorization import AuthorizationChecker # knowledge/ontology/authorization.py:72
from parrot.knowledge.ontology.tool_dispatcher import ToolCallDispatcher # knowledge/ontology/tool_dispatcher.py:247
from parrot.knowledge.ontology.tenant import TenantOntologyManager       # knowledge/ontology/tenant.py:29
from parrot.knowledge.ontology.cache import OntologyCache                # used by agents/ontology_agent.py:17
from parrot.bots.agent import BasicAgent                                 # bots/agent.py:63
from parrot.bots.mixins.intent_router import IntentRouterMixin           # bots/mixins/intent_router.py:133
from parrot.bots.mixins.identity import IdentityMixin                    # bots/mixins/identity.py:40
from parrot.registry import register_agent                               # used by agents/ontology_agent.py:22
from parrot.registry.capabilities.models import (                        # registry/capabilities/models.py
    CapabilityEntry, IntentRouterConfig, ResourceType, RouterCandidate,
    RoutingDecision, RoutingTrace, RoutingType,                          # :50 :174 :26 :75 :89 :133 :37
)
from parrot.registry.capabilities.registry import CapabilityRegistry     # used by agents/ontology_agent.py:32
from parrot.skills.file_registry import SkillFileRegistry                # skills/file_registry.py:16
from parrot.skills.tools import SkillFileToolkit                         # skills/tools.py:381
from parrot.tools.ambient_context import ambient_permission_context      # tools/ambient_context.py:32
from parrot.tools.manager import ToolManager                             # tools/manager.py:303
from parrot.clients.base import AbstractClient                           # clients/base.py
```

### Existing Class Signatures
```python
# knowledge/ontology/mixin.py
class OntologyRAGMixin:                                                   # :83
    _ont_tenant_manager, _ont_graph_store, _ont_vector_store,
    _ont_cache, _ont_llm_client, _ont_tool_manager                        # :133-138
    def _get_permission_context(self) -> dict[str, Any]                   # :144 (returns {})
    async def ontology_process(self, query: str, user_context: dict[str, Any],
                               tenant_id: str, domain: str | None = None) -> ContextEnvelope  # :168
    #   merged_ctx: dict[str, Any] = {**pctx, **user_context}             # :207
    async def _run_graph_query(self, tenant_ctx, intent, pattern, params) -> list[dict[str, Any]]  # :509
    async def _build_and_dispatch(self, *, query, intent, pattern, tenant_id, tenant_ctx,
                                  merged_ctx, graph_result, graph_source, cache_key) -> ContextEnvelope  # :547
    @staticmethod
    def _is_ontology_enabled() -> bool                                    # :747

# knowledge/ontology/schema.py
class AuthorizationRule(BaseModel):                                       # :176
    rule: Literal["target_is_self", "target_in_management_chain", "has_role", "same_department", "always"]
    role: str | None = None
class AuthorizationSpec(BaseModel):                                       # :212
    rules: list[AuthorizationRule]; default_deny: bool = True
class ToolCallSpec(BaseModel):                                            # :229
    toolkit: str; method: str
    credential_mode: Literal["requesting_user", "service_account", "agent_owner"] = "requesting_user"
    parameters: dict[str, Any]; result_binding: str
    empty_team_behavior: Literal["short_circuit", "call_anyway", "fail"] = "short_circuit"
class OntologyDefinition(BaseModel):                                      # :421, extra="forbid"
    name; version; extends; description; entities; relations; traversal_patterns (:445); search_views (:446)
class MergedOntology(BaseModel):                                          # :454
    name; version; entities; relations; traversal_patterns (:478); search_views (:479); layers; merge_timestamp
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
    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None  # :65
    async def upsert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None  # :69
    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]  # :57
class OntologyTraversalStore(ABC):                                        # :111
    async def find_by_field(self, ctx, collection: str, field: str, value: Any, *,
                            filters: Mapping[str, Any] | None = None, limit: int = 2) -> list[dict[str, Any]]  # :134
    async def execute_pattern(self, ctx, pattern: TraversalPattern, params: Mapping[str, Any],
                              collection_binds: Mapping[str, str] | None = None) -> list[dict[str, Any]]  # :160
def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore  # :187

# knowledge/ontology/authorization.py
class AuthorizationChecker:                                               # :72
    def __init__(self, graph_store: OntologyTraversalStore, reports_to_collection: str = "reports_to")  # :82
    async def check(self, spec: AuthorizationSpec, user_context: dict[str, Any],
                    resolved_entities: dict[str, str], tenant_id: str) -> tuple[bool, str | None]  # :91
    #   target_is_self: user_context["user_id"] in resolved_entities.values()   # :200

# knowledge/ontology/tool_dispatcher.py
class ToolCallDispatcher:                                                 # :247
    def __init__(self, tool_manager: ToolManager)                         # :266
    async def dispatch(self, spec: ToolCallSpec, graph_result: list[dict[str, Any]],
                       user_context: dict[str, Any], extras: dict[str, Any] | None = None) -> dict[str, Any]  # :280
    #   resolves ToolManager.get_tool(f"{toolkit}.{method}")

# knowledge/ontology/merger.py
class OntologyMerger:                                                     # :29
    def merge_definitions(self, definitions: list[OntologyDefinition]) -> MergedOntology  # :106
    def _merge_patterns(...)                                              # :380
    def _merge_search_views(...)                                          # :403
    def _validate_integrity(self, merged: MergedOntology) -> None         # :419
    # MergedOntology(...) constructed at :89, :141, :257

# knowledge/ontology/tenant.py
class TenantOntologyManager:                                              # :29
    def __init__(self, ontology_dir=None, base_file=None, domains_dir=None, clients_dir=None, ...)  # :48
    def resolve(self, tenant_id: str, domain: str | None = None) -> TenantContext  # :92

# bots/mixins/intent_router.py
class IntentRouterMixin:                                                  # :133
    def configure_router(...)                                             # :169
    def _discover_strategies(self, prompt: str) -> list[RoutingType]      # :514
    def _fast_path(...)                                                   # :568
    async def _run_graph_pageindex(self, prompt, candidates) -> Optional[str]  # :861
    #   calls self.ontology_process(prompt, user_context=self._get_permission_context(),
    #                               tenant_id=getattr(self, "_tenant_id", "default"))   # :899
    def _format_envelope_context(self, envelope) -> str                   # :968
    def _format_non_ok_envelope(envelope) -> str                          # :1007
    async def _build_fallback_prompt(...)                                 # :1258

# bots/mixins/identity.py
class IdentityMixin:                                                      # :40
    enable_identity: bool = False                                         # :59
    identity_dir: Union[str, Path, None] = None                           # :60 (default <module_dir>/identity)
    async def _configure_identity(self) -> None                           # :130 — call after super().configure()
    # loads role.md, goal.md, capabilities.md, backstory.md, rationale.md

# bots/abstract.py
def get_client(self) -> AbstractClient                                    # :1504
async def configure(self, app=None) -> None                               # :2112
async def shutdown(self, **kwargs) -> None                                # :5948
#   "extra_rag_rules": _resolve(getattr(self, "extra_rag_rules", ""))     # :1966

# clients/base.py
async def invoke(...)                                                     # :2112 — called as invoke(prompt, output_type=Model, use_tools=False); result.output

# tools/manager.py
class ToolManager(MCPToolManagerMixin):                                   # :303
    def add_tool(self, tool, name: Optional[str] = None) -> None          # :931
    def get_tool(self, tool_name: str) -> Optional[Any]                   # :1496
    async def cleanup_toolkits(self) -> None                              # :3184

# skills/tools.py
class SkillFileToolkit(AbstractToolkit):                                  # :381
    async def load_skill(self, name: str) -> ToolResult                   # :477
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `OntologyAgent.ontology_process` | `IntentRouterMixin._run_graph_pageindex` | called as `ontology_process(prompt, user_context=…, tenant_id=self._tenant_id)` | `bots/mixins/intent_router.py:899` |
| `OntologyAgent._tenant_id` | router tenant lookup | attribute read with `getattr(self, "_tenant_id", "default")` | `bots/mixins/intent_router.py:899` |
| `PolicyCatalog.authorized` | `GraphDocumentStore.get_all_nodes` | method call | `knowledge/ontology/contracts.py:57` |
| `PolicyCatalog.resolve` | `OntologyTraversalStore.execute_pattern` | method call, bind `operation_id` | `knowledge/ontology/contracts.py:160` |
| `PrincipalResolver.resolve` | `OntologyTraversalStore.find_by_field` | method call | `knowledge/ontology/contracts.py:134` |
| `PolicyExecutor.execute` | `AuthorizationChecker.check`, `ToolCallDispatcher.dispatch` | method calls | `authorization.py:91`, `tool_dispatcher.py:280` |
| `OperationSelector.select` | `AbstractClient.invoke` | `output_type=` structured output | `clients/base.py:2112` |
| `GOVERNED_OUTCOME_RULES` | RAG prompt layer | `extra_rag_rules` attribute | `bots/abstract.py:1966` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.bots.ontology`~~ / ~~`OntologyAgent`~~ — created by M7
- ~~`OperationDef`~~, ~~`OperationArgument`~~, ~~`GovernanceDef`~~, ~~`PrincipalDef`~~ — created by M1
- ~~`OntologyDefinition.operations`~~, ~~`MergedOntology.governance`~~ — created by M1
- ~~`parrot.knowledge.ontology.policy`~~, ~~`.selection`~~, ~~`.executor`~~, ~~`.principal`~~ — created by M2–M5
- ~~`PolicyCatalog`~~, ~~`PolicyExecutor`~~, ~~`OperationSelector`~~, ~~`PrincipalResolver`~~ — created by M2–M5
- ~~`OntologyRAGMixin.run_operation`~~, ~~`trust_session_identity`~~, ~~`governed_only`~~ — created by M6/M7
- ~~`AbstractBot.expose_caller_identity`~~, ~~`AbstractBot._describe_caller`~~ — NOT on `origin/dev` at `3043d74dfb`; they exist only as unpushed local work (see §8 Q1)
- ~~`parrot.knowledge.ontology.seed`~~ / ~~`GraphSeedLoader`~~ / ~~`StaleSeedError`~~ in core — created by M10 (the example has a private `_StaleSeedError`)
- ~~a drop-tenant method on `GraphDocumentStore`~~ — the example deletes the SQLite file through `store._tenant_path(ctx)`
- ~~`OntologyTraversalStore.get_all_nodes`~~ — `get_all_nodes` is on `GraphDocumentStore` only
- ~~`ContextEnvelope` states `capabilities` / `identity`~~ — those outcomes use `state="ok"` with a `context.source` label
- ~~a `UserInfoToolkit` class~~ — `parrot/auth/userinfo.py` holds `UserInfoService` (`:89`); this spec does not use it

### Edit Sites (Blueprint Anchors)

Verified against: `3043d74dfb`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class TraversalPattern(BaseModel):` | `schema.py:261` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class OntologyDefinition(BaseModel):` | `schema.py:421` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class MergedOntology(BaseModel):` | `schema.py:454` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def _merge_search_views(` | `merger.py:403` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def _validate_integrity(self, merged: MergedOntology) -> None:` | `merger.py:419` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py` | MODIFY | `        merged_ctx: dict[str, Any] = {**pctx, **user_context}` | `mixin.py:207` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py` | MODIFY | `    async def _run_graph_query(` | `mixin.py:509` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/principal.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/selection.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/executor.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/seed.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/ontology.py` | CREATE | — | — | — |
| `agents/ontology_agent.py` | MODIFY | `class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):` | `ontology_agent.py:108` | 1 |
| `agents/ontology_agent/company.ontology.yaml` | MODIFY | `traversal_patterns:` | `company.ontology.yaml:48` | 1 |
| `agents/ontology_agent/identity/role.md` | CREATE | — | — | — |
| `agents/ontology_agent/identity/goal.md` | CREATE | — | — | — |
| `agents/ontology_agent/identity/capabilities.md` | CREATE | — | — | — |
| `agents/ontology_agent/company.seed.json` | MODIFY | `"policies"` | `company.seed.json:35` | 1 |
| `agents/ontology_agent_support/models.py` | MODIFY | `class CompanyArguments(BaseModel):` | `models.py:76` | 1 |
| `agents/ontology_agent_support/bootstrap.py` | MODIFY | `def _validate_step_parameters(policy: CompanyPolicy) -> None:` | `bootstrap.py:322` | 1 |
| `agents/ontology_agent_support/policy.py` | MODIFY | `class CompanyPolicyExecutor:` | `policy.py:113` | 1 |
| `packages/ai-parrot/tests/knowledge/ontology/test_operation_schema.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_principal.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_operation_selection.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_policy_executor.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_mixin_run_operation.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_graph_seed.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/bots/test_ontology_agent.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | `from parrot.knowledge.ontology.schema import ContextEnvelope` | `test_ontology_company_agent.py:17` | 1 |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` | MODIFY | `from parrot.auth.exceptions import AuthorizationRequired` | `test_ontology_company_policy.py:17` | 1 |
| `wiki/knowledge/ontology-governed-operations.md` | CREATE | — | — | — |
| `wiki/bots/agents/ontology-agent.md` | MODIFY | `# Ontology company agent` | `ontology-agent.md:6` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Cooperative `__init__(**kwargs)` across `IntentRouterMixin`, `OntologyRAGMixin`, `BasicAgent`, as `CompanyOntologyAgent.__init__` does today.
- Pydantic v2 models with `extra="forbid"` for everything parsed from YAML, the graph or the LLM.
- `self.logger` / module `logging.getLogger(__name__)`; never log argument values of a denied request above debug level.
- Behaviour is moved, not redesigned: each rule in M2–M5 is taken from the example code it replaces. Where the example has a company-specific literal (chapter names, toolkit names, the 31-day Jira window), the moved rule reads the declared value instead.
- Request state travels as arguments. No `ContextVar` for the selected operation.

### Known Risks / Gotchas
- **Selection quality.** The example prompt carries company-specific disambiguation hints (Jira search vs count vs aggregate, finance overview). They move into each operation's `description`. Deterministic tests use a fake client and will not see a regression; run `examples/ontology_agent/run_test_script.py` against a live model before closing M8.
- **Structured-output filler.** Models fill unrelated optional fields; the pruning rule in M4 (drop undeclared, keep undeclared dates) is what turns an impossible period into a clarification instead of a wrong answer. Do not simplify it.
- **`target_is_self` needs graph ids.** `AuthorizationChecker` compares `user_context["user_id"]` with resolved entity `_id`s, so M5 must pass `principal.entity_id` (`<collection>/<key>`), and a principal without an entity gets a value that matches nothing.
- **Seed layout.** The loader accepts the current file shape (top-level keys are collection names), so `company.seed.json` changes only in its policy documents.
- **Stale demo database.** The loader raises `StaleSeedError` and stops; only the example knows it may delete its SQLite file and retry, under the existing cross-process lock.
- **Seed revision.** Changing the persisted policy shape invalidates existing demo databases; `bootstrap_company_graph(recreate_stale=True)` handles demo mode, connected mode needs the bumped revision.
- **Ported tests reach into internals.** The two example test files load `agents/ontology_agent.py` by path and call private methods (`_select_operation`, `CompanyPolicyExecutor`). Port each test to the public surface of M3–M7 keeping its assertion; do not delete a behaviour because its entry point moved.
- **Identity and the `rag` preset.** `IdentityMixin` adds `CAPABILITIES_LAYER` to a clone of the prompt builder and hot-reloads it on `_build_prompt`. Check that the `rag` preset does not already render capabilities, so the block appears once.
- **`OntologyCache`.** The governed path does not read or write the ontology cache: a cached `EnrichedContext` has no `tool_result` and would bypass authorization.
- **Shared file.** M1 and M6 both live in `knowledge/ontology/`; only `schema.py`/`merger.py` (M1) and `mixin.py` (M6) are modified, and by one module each.

### External Dependencies

None. `pydantic.create_model`, `jinja2` (through `ToolCallDispatcher`) and `asyncio.timeout` are already in use.

---

## Decisions

```yaml
schema_version: 1
document_id: declarative-ontology-agent
entries:
  - id: operation-contract-in-yaml
    statement: The contract of a governed ontology operation is declared only in the ontology YAML; the graph Policy node carries instance state only.
    relation: constrains
    about: [bots]
    targets: ["file:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py"]
    contradicts: []
    supersedes: []
    rationale: "FEAT-998 declared each contract in three places (agent, executor, seed) and compared them at runtime; one reviewed source removes the comparison and the drift."
    rejected_alternatives:
      - "Keep step templates in the graph and compare them with a Python table"
      - "Extend TraversalPattern with arguments and multi-step tool calls"
  - id: governed-identity-from-session
    statement: A governed ontology agent takes identity, tenant and roles only from the authenticated session; caller-supplied context never overrides them.
    relation: requires
    about: [bots, auth]
    targets: ["sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin"]
    contradicts: []
    supersedes: []
    rationale: "ontology_process merges user_context over the session hook; a governed agent must not let a call site impersonate."
    rejected_alternatives:
      - "Flip the merge order for every OntologyRAGMixin agent"
```

## Consequences

<!-- decision-audit: input_digest=sha256:02d61fbeb26f277eb9b789c9abbe4193b4db7da085b243d2e285e928e1c6dc98 evaluation_digest=sha256:01ee7072debadadbbe3047c8596197aeb93f6f0dceaef971711ae201f98990d1 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: agents, identity, ontology, policy, routing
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
      "identity",
      "ontology",
      "policy",
      "routing"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:01ee7072debadadbbe3047c8596197aeb93f6f0dceaef971711ae201f98990d1",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:02d61fbeb26f277eb9b789c9abbe4193b4db7da085b243d2e285e928e1c6dc98",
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
    "structural_revision": "sha256:d2780cf0a1069497945e21600733f74fe0780e4b7ee35d6e6a7743b03bb1a222",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1: Caller identity in `AbstractBot` — *Resolved by Jesus Lara, 2026-12-10*: `expose_caller_identity` / `_describe_caller` land on `dev` before M7 is implemented; M7 extends `_describe_caller`. In addition, the agent's own identity (role, goal, capabilities) comes from `IdentityMixin` files, not from constructor defaults.
- [x] Q2: Step templates leave the graph Policy node — *Resolved by Jesus Lara, 2026-12-10*: confirmed. FEAT-998's choice is what forced the contract into Python; the YAML is the single source.
- [x] Q3: `OperationDef.plane` — *Resolved by Jesus Lara, 2026-12-10*: it is the right hook; the federated knowledge planes spec is to be written as a sibling.
- [x] Q4: Global ontology flag — *Resolved by Jesus Lara, 2026-12-10*: an `OntologyAgent` is ontology-enabled by being one; `_is_ontology_enabled` returns `True` in the class and the example drops its override.
- [x] Q5: Does the sibling planes spec change a constructor signature of M3, M5 or M10? — *Resolved by the FEAT-1008 design (`ontology-knowledge-planes`), 2026-12-10*: no. Planes sit behind the two store contracts; FEAT-1008 later adds one optional keyword (`pages`) to `PolicyCatalog` and gives `OperationDef.plane` its effect.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (no accepted exploration document; spec written from user notes)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/ontology-governed-operations.md` — create: `governance` and `operations` YAML reference, trust split, request cycle, constraints.
  - `wiki/bots/agents/ontology-agent.md` — update: building an agent on `OntologyAgent`; the company example after migration.
- **API modules**:
  - `parrot.bots.ontology`
  - `parrot.knowledge.ontology.policy`
  - `parrot.knowledge.ontology.selection`
  - `parrot.knowledge.ontology.executor`
  - `parrot.knowledge.ontology.principal`
  - `parrot.knowledge.ontology.seed`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (reads `GovernanceDef.principal`, `MergedOntology.governance`)
  - M3 → M1, M2 (imports `OperationDef`, `Principal`)
  - M4 → M1, M2, M3 (imports `GraphPolicy`, `Principal`)
  - M5 → M1, M2, M3 (imports `ResolvedPolicy`, `Principal`)
  - M6 → M3, M5 (imports `PolicyCatalog`, `PolicyExecutor`)
  - M10 → M1, M3 (reads entity/relation definitions, imports `GraphPolicy`)
  - M7 → M1–M6, M10
  - M8 → M7
  - M9 → M7, M8
  - M4, M5 and M10 have no edge between them and run concurrently.
- **Shared files**: none across modules (`schema.py` + `merger.py` belong to M1, `mixin.py` to M6).
- **Exclusive resources**: none (no lockfile, migration or native build).
- **Cross-feature dependencies**: the caller-identity change to `bots/abstract.py` (§8 Q1) must be on `dev` before M7. The sibling knowledge-planes spec is designed before `/sdd-task` (§8 Q5) and implemented after M1. FEAT-998 is already merged.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | Jesus Lara / Claude | Initial draft |
| 0.2 | 2026-12-10 | Jesus Lara / Claude | Add M10 graph seed loader (was deferred) |
| 0.3 | 2026-12-10 | Jesus Lara / Claude | Resolve Q1–Q4; agent identity through IdentityMixin; always-enabled class |
| 0.4 | 2026-12-10 | Jesus Lara / Claude | Resolve Q5 from the FEAT-1008 design |
