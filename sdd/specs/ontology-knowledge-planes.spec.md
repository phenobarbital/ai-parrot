---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [ontology, knowledge-planes, federation, multi-tenant, wiki]
docs:
  policy: required
  pages:
    - wiki/knowledge/ontology-knowledge-planes.md
  api_modules:
    - parrot.knowledge.ontology.federated_store
    - parrot.knowledge.ontology.pages
---

# Feature Specification: Planos de conocimiento para agentes ontológicos

**Feature ID**: FEAT-1008
**Date**: 2026-12-10
**Author**: Jesus Lara / Claude
**Status**: draft
**Target version**: siguiente entrega de desarrollo; sin compromiso de versión

---

## 1. Motivation & Business Requirements

### Problem Statement

Un agente ontológico lee hoy todo su conocimiento de un único store: `OntologyRAGMixin` guarda un
solo `_ont_graph_store` y `TenantContext` apunta a una sola base (`arango_db`) y un solo esquema
(`pgvector_schema`). Policies, conocimiento, fuentes y entidades de todos los equipos conviven en
el mismo store, así que:

- quien mantiene el conocimiento de un dominio necesita acceso de escritura al store de todos;
- un tenant no puede añadir o ajustar conocimiento sin copiar el grafo base;
- el conocimiento que ya existe como plano construido de wikitoolkit (`wiki.db`, el plano de
  esquema de FEAT-600, el plano de procedimientos de FEAT-891, planos de otros repositorios)
  no es alcanzable desde el grafo: hay que duplicarlo como texto dentro de nodos.

**Foco.** Lo que este spec define y prueba es la lógica de federación: capas, precedencia,
disponibilidad, referencias a otros planos. El backend es una pieza intercambiable. Los planos de
grafo se construyen y prueban sobre `sqlite`, que ya existe; nada de este spec apunta a ArangoDB.
El store de servidor que lo sustituya (FEAT-824 D-P3 nombra SurrealDB, todavía sin spec) entra
después por el registro de backends, sin tocar este diseño.

Se quiere que el conocimiento se distribuya por dueño — un plano base compartido y planos propios
de cada equipo o tenant, superpuestos como capas — y que cada dueño construya y publique el suyo
por separado.

Este spec es hermano de FEAT-1007 (`declarative-ontology-agent`), cuyo agente lee policies y
conocimiento como documentos (`get_all_nodes`) y concede herramientas guardadas por turno.

### Goals

- G1: Los planos de un agente se declaran en el YAML de la ontología, y cada capa YAML
  (base, dominio, cliente) puede añadir los suyos.
- G2: Un store federado compone varios stores ontológicos como capas por dueño: el plano de mayor
  precedencia tapa al inferior documento a documento. Cumple `GraphDocumentStore` y
  `OntologyTraversalStore` sin cambiar sus firmas.
- G3: Un patrón de traversal puede fijar el plano del que lee.
- G4: Una entidad declara una propiedad tipada que apunta a una página de un plano wikitoolkit
  (de páginas, de procedimientos o de esquema), y el documento recibe su contenido al leerse.
- G5: Un plano no disponible nunca relaja el gobierno: las lecturas de policies fallan cerradas.
- G6: Las escrituras van a un único plano declarado como escribible; los demás son de solo lectura.
- G7: Un agente sin planos declarados se comporta exactamente como hoy.
- G8: Ningún campo, valor por defecto ni test de este spec es específico de un backend.

### Non-Goals (explicitly out of scope)

- Unir datos de dos planos dentro de una misma consulta de patrón. Un patrón se ejecuta en un plano.
- Autorización por plano y por usuario. La autorización sigue siendo la de la policy (FEAT-1007);
  un plano es visible para un tenant cuando su capa YAML lo declara.
- Planos para el store vectorial (`pgvector_schema` sigue siendo uno por tenant).
- Herramientas para construir o publicar un plano; cada dueño usa su flujo actual.
- Un backend de grafo nuevo. Los registrados hoy son `sqlite` y `arangodb`; no existe uno sobre
  Postgres. Este spec usa `sqlite`.
- Federar planos de grafo de dialectos distintos. Todos los planos de grafo de un agente comparten
  dialecto.
- Deferred: un candado por policy para que un plano de tenant no pueda tapar una policy base
  (modelo: `global_only` en skills, FEAT-707) — lo justificaría una policy base que ningún tenant
  deba relajar.
- Deferred: un canal de invalidación de caché por plano — lo justificaría un plano compartido
  republicado con frecuencia.
- Deferred: ocultar desde un plano superior un documento del inferior (lápidas) — lo justificaría
  un tenant que necesite retirar conocimiento base, no solo sustituirlo.
- Deferred: escritura repartida entre planos — lo justificaría un segundo plano escribible por agente.
- Deferred: componer los planos wiki con `FederatedWikiStore` — exige un plano local escribible
  que un agente desplegado no tiene; lo justificaría necesitar búsqueda, no solo lectura por id.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:fb941b17c608d44dd138a83e099935432042b361e3ac30dc94b8e51200e77433 evaluation_digest=sha256:eb936a11c85ef2e93a864d07d100775a96c6006959bd332c37c351f90eb65ba1 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

El YAML de la ontología gana una sección `planes`. Hay dos clases de plano:

- **`graph`**: un store ontológico (un backend registrado; `sqlite` por defecto) que contiene
  documentos y aristas. Varios planos `graph` forman capas: `precedence` decide quién tapa a quién.
  Todos comparten dialecto.
- **`wiki`**: un plano wikitoolkit de páginas ya construido, de solo lectura, direccionado con la
  misma declaración que un namespace (`WikiNamespaceConfig`). El plano de procedimientos es de
  esta clase: su store es un `wiki.db`.
- **`schema`**: el plano de esquema (FEAT-600), de solo lectura, leído por su propio servicio
  (`SchemaPlaneService.from_dir`).

**Capas YAML.** Una capa posterior añade planos; no puede redeclarar un plano de una capa
anterior. Así una capa de cliente no reapunta el plano base a otro store.

**Capas por dueño.** La identidad de un nodo es su `_id` (`<collection>/<key>`) en todos los
planos. El mismo `_id` en dos planos es el mismo nodo y gana el de mayor precedencia, entero (no
se mezclan campos). Una arista de un plano puede apuntar a un `_id` que vive en otro; se guarda
tal cual y se resuelve por el store federado. Las colecciones de aristas se unen.

**Reglas de lectura del store federado:**

| Operación | Regla |
|---|---|
| `get_document`, `get_document_by_id` | planos dueños de la colección, de mayor a menor precedencia; primer acierto |
| `get_all_nodes`, `query_documents`, `find_by_field`, `search_by_name` | consulta concurrente a los dueños; fusión por `_id` (gana la mayor precedencia); orden y `limit` aplicados tras la fusión |
| `get_all_edges`, `edges_incident` | unión, sin duplicados por (`_from`, `_to`, `kind`) |
| `is_reachable` | un solo dueño de la colección de aristas: se delega; varios: recorrido en anchura sobre `edges_incident`, que devuelve aristas entrantes y salientes |
| `execute_pattern` | `pattern.plane` fijado: solo ese plano; si no: de mayor a menor precedencia, gana el primer resultado no vacío (no se mezclan filas) |
| `execute_query` | misma regla que `execute_pattern` |
| escrituras | al único plano `writable`; sin él, `PlaneReadOnlyError` |

**Tenant por plano.** Cada plano declara con qué tenant se le pregunta (`tenant`, una plantilla
sobre el tenant de la petición; un plano compartido usa un literal como `shared`). El store
federado deriva el `TenantContext` de cada plano a partir de ese tenant, nunca del contexto de la
petición: `tenant_id` y, cuando el agente pasa su plantilla de base de datos, el nombre de base
que esa plantilla da para el tenant del plano. Los stores no cambian.

| Backend | Qué identifica un plano |
|---|---|
| `sqlite` | (`root` del plano, fichero del `tenant_id` del plano) |
| backend de servidor | (base de datos derivada del tenant del plano, grafo del `tenant_id` del plano) |

**Disponibilidad.** Un plano `required` (por defecto) que falla lanza `PlaneUnavailableError`. Uno
opcional se omite y queda anotado. Excepción: las colecciones estrictas — la de policies — tratan
todo plano dueño como obligatorio. Si el plano de un tenant que endurece o desactiva una policy
base está caído, usar la policy base sería abrir el acceso.

**Policies por tenant.** Un plano de tenant puede tapar una policy base reutilizando su
`policy_id`; es el comportamiento buscado.

**Referencias a planos.** Una entidad declara una propiedad de tipo `plane_ref`. Su valor es
`"<plano>::<referencia>"`, el formato de id cualificado que ya usa el wiki. Un documento con esa
propiedad y sin `body` recibe `title`, `body` y `source` del plano al leerse, en los dos puntos
donde el conocimiento sale hacia el modelo: el contexto del pipeline no gobernado y el
conocimiento de una policy. Un documento sin propiedad `plane_ref` declarada no se toca.

Es una convención distinta de `Document.pageindex_tree_id` (FEAT-159), que nombra el árbol de
PageIndex sobre el que una herramienta busca. Una entidad puede llevar las dos; la hidratación no
lee ni modifica `pageindex_tree_id`.

**Relación con FEAT-1007.** Ninguna firma de FEAT-1007 cambia. Su `PolicyCatalog` lee policies y
conocimiento con `get_all_nodes`, así que al recibir el store federado las ve ya en capas, sin
cambio de código. Este spec solo le añade un argumento opcional (`pages`) para hidratar el
conocimiento. Las operaciones de FEAT-1007 no fijan plano: no ejecutan patrones. Depende de que
FEAT-1007 esté fusionado.

### Component Diagram

```
company.ontology.yaml ──┐ (capas base → dominio → cliente)
                        ▼
              MergedOntology.planes
                 │                │
        kind: graph          kind: wiki | schema
                 ▼                ▼
   FederatedGraphStore    PlanePageResolver ──→ open_namespace_store ──→ BaseWikiStore.get_page
                 │                │        └────→ SchemaPlaneService.from_dir ──→ lookup
     │   │   │  (precedence)        ▲
     ▼   ▼   ▼                      │ hydrate(rows)
  store store store          ┌──────┴────────────────────┐
 (shared)(team)(tenant)      │                           │
     ▲                OntologyRAGMixin            PolicyCatalog.knowledge
     └── GraphDocumentStore / OntologyTraversalStore ── PolicyCatalog, PrincipalResolver,
                                                        GraphSeedLoader (FEAT-1007, sin cambios)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `OntologyDefinition` / `MergedOntology` | modifies | campo `planes`, vacío por defecto |
| `TraversalPattern` | modifies | campo opcional `plane` |
| `PropertyDef` | modifies | valor `plane_ref` en `type` |
| `OntologyMerger` | modifies | fusiona `planes` en sus tres puntos de entrada; valida referencias a planos |
| `split_namespaced_id` | uses | separa `<plano>::<referencia>` |
| `SchemaPlaneService.from_dir` | uses | abre el plano de esquema sin repositorio |
| `resolve_setting` | uses | resuelve `options_env` |
| `create_ontology_graph_store` | modifies | rama `"federated"` con import diferido, como `sqlite` y `arangodb` |
| `GraphDocumentStore`, `OntologyTraversalStore` | implements | firmas sin cambios |
| `open_namespace_store` | uses | abre cada plano wiki en solo lectura |
| `OntologyRAGMixin._build_and_dispatch` | modifies | hidrata `graph_result` cuando hay resolver; no escribe en caché una lectura degradada |
| `PolicyCatalog` (FEAT-1007) | modifies | `pages` opcional; el conocimiento se hidrata al leerse |
| `OntologyAgent` (FEAT-1007) | modifies | construye store federado y resolver cuando hay `planes` |

### Data Models

```python
class PlaneDef(BaseModel):
    kind: Literal["graph", "wiki", "schema"]
    owner: str                               # equipo o tenant que lo mantiene; aparece en avisos
    required: bool = True
    # kind == "graph"
    backend: str = "sqlite"                  # nombre para create_ontology_graph_store
    options: dict[str, Any] = {}             # kwargs del backend; nunca secretos
    options_env: dict[str, str] = {}         # opción -> NOMBRE de variable de entorno
    tenant: str = "{tenant}"                 # tenant con el que se consulta este plano
    precedence: int = 0                      # mayor tapa a menor
    collections: list[str] | None = None     # None = todas
    writable: bool = False
    # kind == "wiki"
    wiki: dict[str, Any] | None = None       # forma de WikiNamespaceConfig, validada al abrir
    # kind == "schema"
    path: str | None = None                  # directorio del plano (contiene schema.db)

class PlaneSkip(BaseModel):                  # mismos campos que NamespaceSkip, más owner
    name: str
    owner: str
    reason: Literal["unbuilt", "unreachable", "invalid"]
    detail: str = ""
    hint: str = ""
```

`PlaneSkip` no reutiliza `NamespaceSkip` (`wiki/federation.py:81`) a propósito: importarlo en
`federated_store.py` cargaría el paquete wiki al importar la ontología, y le falta `owner`.

Ejemplo (capa base y capa de cliente):

```yaml
# base.ontology.yaml
planes:
  shared:  {kind: graph, owner: platform, options_env: {root: PLANES_SHARED_ROOT}, tenant: shared}
  handbook: {kind: wiki, owner: people-team, wiki: {store: /var/parrot/planes/handbook}}
  runbooks: {kind: wiki, owner: ops, wiki: {store: /var/parrot/planes/procedure}}
  catalog:  {kind: schema, owner: data, path: /var/parrot/planes/schema}
entities:
  Knowledge:
    properties:
      - page: {type: plane_ref}          # valor en el grafo: "handbook::page:vacation-policy"

# clients/acme.ontology.yaml
planes:
  acme: {kind: graph, owner: acme, options: {root: /var/parrot/planes/tenants},
         precedence: 10, writable: true}
```

### New Public Interfaces

```python
store = create_ontology_graph_store("federated", planes=merged.planes, strict_collections={"policies"},
                                    database_template=None)   # plantilla del manager, si el backend la usa
rows = await store.get_all_nodes(ctx, "policies")        # capas fusionadas
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Plane schema | R6 | `OntologyMerger._merge_search_views` as merge model — verified: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py:403`; `TraversalPattern` — `schema.py:261`; `PropertyDef.type` — `schema.py:30`; `OntologyIntegrityError` — `exceptions.py:18`; the `*_env` naming of `WikiNamespaceConfig.credentials_env` — `packages/ai-parrot/src/parrot/knowledge/wiki/project.py:188`. Does NOT Exist `PlaneDef` (query: `git grep -n -E "class PlaneDef\|planes: dict" origin/dev -- packages/ai-parrot/src/parrot/knowledge/ontology`) | G1, G3, G8, AC1–AC3 | 1 model, 2 fields, 1 pattern field, 1 property type, 1 merge method | ~100 |
| M2: Federated graph store | R7 | `GraphDocumentStore`, `OntologyTraversalStore` — verified: `contracts.py:31`, `:111`; `create_ontology_graph_store` — `contracts.py:187`; `resolve_setting` — `packages/ai-parrot/src/parrot/knowledge/wiki/project.py:883`; `make_stub_tenant_context` for fixtures; fan-out and per-task skip recording modelled on `FederatedWikiStore` — `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py:632` (methods of that class, not importable). Does NOT Exist a composite store over the graph contracts (query: `git grep -n -E "class (Federated\|Layered\|Composite\|Routing)[A-Za-z]*Store" origin/dev -- packages` → only `FederatedWikiStore`) | G2, G5, G6, G7, AC4–AC12 | 2 exceptions, 1 model, 1 class, 1 registry branch | ~320 |
| M3: Catalog knowledge | R6 | `PolicyCatalog.knowledge` (FEAT-1007 M3); `PlanePageResolver.hydrate` from M4 | G4, AC13, AC16 | 1 keyword, 1 changed method | ~20 |
| M4: Plane references | R6 | `open_namespace_store` (opening, stale-schema probe) — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py:368`; `split_namespaced_id` — `packages/ai-parrot/src/parrot/knowledge/wiki/context.py:55`; `WikiNamespaceConfig` — `packages/ai-parrot/src/parrot/knowledge/wiki/project.py:188`; `BaseWikiStore.get_page` — `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:940`; `SchemaPlaneService.from_dir`, `.lookup` — `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:72`, `:247`. The procedure plane needs no reader of its own: its store is a `SQLiteWikiStore` over `wiki.db` — `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/plane.py:141`. Does NOT Exist a page reader under `knowledge/ontology/` (query: `git grep -n -E "get_page\|BaseWikiStore" origin/dev -- packages/ai-parrot/src/parrot/knowledge/ontology` → empty) | G4, G5, AC14–AC17, AC22 | 1 class, 2 call sites | ~120 |
| M5: Agent wiring | R6 | `OntologyAgent.configure` / `shutdown` (FEAT-1007 M7); `OntologyCache.set` call site — `mixin.py:655` | G1, G7, AC18, AC19, AC23 | 1 branch in `configure`, 1 line in `shutdown`, 1 guard | ~55 |
| M6: Documentation | R6 | `OntologyCache.subscribe_invalidation` — `cache.py:177`; publishers of `ontology:invalidate:<tenant>` — `concept_catalog/worker.py:277`, `schema_overlay/worker.py:124` | AC20 | 1 page | docs |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 2 · deferred 5 · est. new LOC ~615

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | model in §2; validation list in the skeleton | — |
| M2 | no | — | merge, limit and failure semantics across heterogeneous backends need judgement per method |
| M3 | yes | one keyword, one call | — |
| M4 | yes | reference syntax, hydration fields and failure rules in the skeleton | — |
| M5 | yes | branch conditions in the skeleton | — |
| M6 | yes | page in §10 | — |

### Module 1: Plane schema
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py`, `merger.py`
- **Responsibility**: declare planes in the ontology and carry them through the layer merge.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # schema.py  (modifies)
  class PlaneDef(BaseModel):
      """One knowledge plane. extra='forbid'.

      Raises ValueError when: a field of another kind differs from its default;
      kind == 'wiki' and `wiki` is missing; kind == 'schema' and `path` is missing;
      `tenant` contains a placeholder other than {tenant}; a key appears in both
      `options` and `options_env`.
      """

  class PropertyDef(BaseModel):  # verified: schema.py:18
      type: Literal["string", "int", "float", "boolean", "date", "list", "dict", "plane_ref"]
      """'plane_ref': a str '<plane>::<reference>' naming a wiki or schema plane."""

  class TraversalPattern(BaseModel):  # verified: schema.py:261
      plane: str | None = None
      """Graph plane this pattern runs in; None lets the federated store choose by precedence."""

  class OntologyDefinition(BaseModel):  # verified: schema.py:421
      planes: dict[str, PlaneDef] = Field(default_factory=dict)

  class MergedOntology(BaseModel):  # verified: schema.py:454
      planes: dict[str, PlaneDef] = Field(default_factory=dict)

  # merger.py  (modifies; next to _merge_search_views — verified: merger.py:403)
  class OntologyMerger:
      def _merge_planes(self, target: dict[str, PlaneDef], source: dict[str, PlaneDef]) -> None:
          """A later layer adds planes. Redeclaring a name from an earlier layer raises
          OntologyMergeError (verified: exceptions.py:8)."""
      # All three entry points — merge(), merge_definitions(), merge_with_overlay() — call
      #   _merge_planes and pass planes= to MergedOntology (verified: merger.py:89, :141, :257).
      #   Both TenantOntologyManager.resolve and resolve_with_overlay therefore carry planes;
      #   the Postgres overlays declare none.
      # _merge_patterns (verified: merger.py:380) also carries `plane` when the later layer sets it.
      # _validate_integrity (verified: merger.py:419) additionally raises when:
      #   (raising OntologyIntegrityError — verified: exceptions.py:18)
      #   more than one graph plane is writable; two graph planes share a precedence;
      #   a `plane_ref` property is declared and no wiki or schema plane exists;
      #   a TraversalPattern.plane does not name a declared graph plane;
      #   a plane's `collections` entry is not the collection of a declared entity or relation.
  ```

### Module 2: Federated graph store
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py`, `contracts.py`
- **Responsibility**: serve the two store contracts over layered graph planes.
- **Depends on**: M1
- **Interface Skeleton**:
  ```python
  # federated_store.py  (new)
  class PlaneUnavailableError(RuntimeError):
      """A required plane, or an owner of a strict collection, could not be read."""

  class PlaneReadOnlyError(RuntimeError):
      """A write reached a federation with no writable plane, or a collection outside it."""

  class PlaneSkip(BaseModel):
      """An optional plane omitted from the last read, and why. Fields: §2 Data Models."""

  class FederatedGraphStore(GraphDocumentStore, OntologyTraversalStore):
      # GraphDocumentStore verified: contracts.py:31 · OntologyTraversalStore: contracts.py:111
      """Layered view over graph planes. Rules: the table in §2 Overview."""

      def __init__(
          self,
          planes: Mapping[str, PlaneDef],
          *,
          strict_collections: Collection[str] = (),
          database_template: str | None = None,
          stores: Mapping[str, GraphDocumentStore] | None = None,
      ) -> None:
          """Use the `kind == 'graph'` entries of `planes`; other kinds are ignored.

          Each store comes from `stores[name]` when given (tests), else
          create_ontology_graph_store(def.backend, **options) (verified: contracts.py:187),
          where options = def.options plus one entry per def.options_env item, read with
          resolve_setting (verified: wiki/project.py:883; imported inside the function).
          A missing environment value raises ValueError naming the variable.
          No connection is opened here. Raises ValueError with no graph plane, when a plane's
          store is not an instance of both contracts (duck-typed stores are out of scope),
          or when the planes do not all share one `dialect`.
          """

      @property
      def dialect(self) -> str:
          """The dialect every plane shares."""

      @property
      def last_skipped(self) -> list[PlaneSkip]:
          """Optional planes omitted by the most recent read on this task."""

      def scoped(self, plane: str) -> "FederatedGraphStore":
          """A federation over that single plane. Raises KeyError for an unknown name."""

      # The 14 GraphDocumentStore methods (verified: contracts.py:35-100) and the 6
      # OntologyTraversalStore methods (verified: contracts.py:117-170) keep their signatures.
      # Every call maps `ctx` per plane: plane_tenant = def.tenant.format(tenant=ctx.tenant_id);
      # ctx.model_copy(update={"tenant_id": plane_tenant}), plus the context's database-name
      # field set to database_template.format(tenant=plane_tenant) when a template was given.
      # The caller's database name is never kept for a plane whose tenant differs.
      # Reads: an exception from a plane raises PlaneUnavailableError (chained) when the plane
      # is required or the collection is in strict_collections; otherwise it is recorded as a
      # PlaneSkip and logged at warning level with the plane's owner. Skips are held in a
      # ContextVar, so they are local to the running task.
      # edges_incident and get_all_edges compare edges on the fields the shared backend
      # returns; with one dialect no id translation is needed.
      # execute_pattern treats every graph plane as an owner unless pattern.plane is set.
      # Writes go to the writable plane; a collection outside its `collections` raises
      # PlaneReadOnlyError.

  # contracts.py  (modifies create_ontology_graph_store — verified: contracts.py:187)
  #   if backend == "federated": lazy import, return FederatedGraphStore(**options)
  ```

### Module 3: Catalog knowledge
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` (created by FEAT-1007)
- **Responsibility**: hydrate the knowledge a governed agent shows from plane references.
- **Depends on**: M4, FEAT-1007 M3
- **Interface Skeleton**:
  ```python
  # policy.py  (modifies; FEAT-1007)
  class PolicyCatalog:
      def __init__(self, documents, tenant_ctx, *, pages: PlanePageResolver | None = None) -> None: ...
      # knowledge(): each referenced knowledge document is hydrated before it is reduced to
      # id/title/body/source; PlaneUnavailableError becomes PolicyGraphError, which
      # OntologyAgent.ontology_process turns into state='tool_failed'.
      # authorized() and groups() need no change: they read get_all_nodes through whatever
      # store the agent holds, so a federated store gives them layered policies, and the
      # strict policy collection makes that read fail closed.
  ```

### Module 4: Plane references
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/pages.py`, `mixin.py`
- **Responsibility**: fill graph documents whose entity declares a `plane_ref` property.
- **Depends on**: M1
- **Interface Skeleton**:
  ```python
  # pages.py  (new; every parrot.knowledge.wiki import is inside a function)
  class PlanePageResolver:
      def __init__(self, ontology: MergedOntology, *, base_dir: Path) -> None:
          """Use the `kind in ('wiki', 'schema')` planes of `ontology.planes`, and build the map
          collection -> names of its entity's `plane_ref` properties.

          Relative `store`/`path`/`vault` values resolve against base_dir. Each `wiki` mapping
          is validated as WikiNamespaceConfig (verified: wiki/project.py:188); an invalid one
          raises ValueError here. Nothing is opened here.
          """

      async def hydrate(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
          """Return rows with plane content filled in; input rows are not mutated.

          A row is considered when its `_id` ('<collection>/<key>') belongs to a collection
          with a `plane_ref` property, that property holds a str, and `body` is absent or
          empty. The value is split with split_namespaced_id (verified: wiki/context.py:55);
          a value with no plane part is an error.

          kind 'wiki': the plane is opened once, read-only, with open_namespace_store
            (verified: wiki/federation.py:368) and read with get_page(ref, include_body=True)
            (verified: wiki/store.py:940). `title` and `body` are read with row.get(); when
            body is empty, `summary` is used.
          kind 'schema': the plane is opened once with SchemaPlaneService.from_dir(path,
            read_only=True) (verified: wiki/schema/service.py:72) and read with lookup(ref)
            (verified: :247). The result's shape is (unverified — read LookupResult before
            use); a list result (ambiguous reference) is a missing page.

          Sets title and body, and source = the reference; never overwrites a non-empty
          field. Unknown plane name, missing page, or a failing required plane →
          PlaneUnavailableError. FileNotFoundError and StalePlaneError from the opener count
          as a failing plane. A failing optional plane leaves the row unchanged and adds
          page_unavailable=True.
          """

      async def close(self) -> None:
          """Close every opened plane store."""

  # mixin.py  (modifies)
  class OntologyRAGMixin:  # verified: mixin.py:83
      _ont_pages: PlanePageResolver | None = None
      # _build_and_dispatch (verified: mixin.py:547): graph_result is hydrated before the
      # EnrichedContext is built; PlaneUnavailableError is logged and the rows are used
      # unhydrated.

  ```

### Module 5: Agent wiring
- **Path**: `packages/ai-parrot/src/parrot/bots/ontology.py` (created by FEAT-1007)
- **Responsibility**: build the federated store and the page resolver from the merged ontology.
- **Depends on**: M2, M4, FEAT-1007 M7
- **Interface Skeleton**:
  ```python
  # bots/ontology.py  (modifies OntologyAgent.configure and shutdown)
  #   configure(): when the merged ontology has graph planes, the store is
  #     create_ontology_graph_store("federated", planes=..., strict_collections={<policy collection>},
  #     database_template=<the tenant manager's template>) and passing graph_options raises
  #     ValueError; with wiki or schema planes, a PlanePageResolver(merged, base_dir=ontology_dir)
  #     is set on _ont_pages and passed to PolicyCatalog(pages=...). With no planes, nothing changes.
  #   shutdown(): closes the resolver.
  # knowledge/ontology/mixin.py  (modifies _build_and_dispatch — cache write verified: mixin.py:655)
  #   the cache write is skipped when getattr(store, "last_skipped", None) is non-empty or any
  #   hydrated row carries page_unavailable.
  ```

### Module 6: Documentation
- **Path**: `wiki/knowledge/ontology-knowledge-planes.md`
- **Responsibility**: the `planes` YAML reference, layering rules, availability rules, `plane_ref`
  properties, and the republish step: the owner publishes `ontology:invalidate:<tenant>` (one message
  per tenant for a shared plane), which `OntologyCache.subscribe_invalidation` consumes when the host
  application runs it.
- **Depends on**: M2, M4, M5

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_plane_def_kind_field_rules` | M1 | each invalid graph/wiki field combination fails |
| `test_merge_planes_later_layer_adds_and_cannot_redeclare` | M1 | new name added; same name raises `OntologyMergeError` |
| `test_planes_survive_all_merge_entry_points` | M1 | `merge`, `merge_definitions`, `merge_with_overlay` |
| `test_plane_ref_property_type` | M1 | accepted; rejected with no wiki or schema plane declared |
| `test_plane_def_has_no_backend_specific_field` | M1 | field set is exactly the one in §2 |
| `test_merge_rejects_two_writable_or_equal_precedence` | M1 | integrity errors |
| `test_merge_rejects_unknown_plane_reference` | M1 | pattern and operation references |
| `test_ontology_without_planes_unchanged` | M1 | existing YAML parses as before |
| `test_get_document_prefers_higher_precedence` | M2 | first hit top-down |
| `test_get_all_nodes_shadows_by_id` | M2 | same `_id` returned once, from the upper plane |
| `test_limit_applies_after_merge` | M2 | `find_by_field` / `search_by_name` / `query_documents` |
| `test_edges_union_dedup` | M2 | union across planes without duplicates |
| `test_is_reachable_across_planes` | M2 | path whose edges live in two planes |
| `test_execute_pattern_first_non_empty_and_explicit_plane` | M2 | both selection rules |
| `test_plane_tenant_mapping` | M2 | shared plane queried with its literal tenant; database name from the template, never the caller's |
| `test_options_env_resolved_and_missing_raises` | M2 | environment indirection |
| `test_mixed_dialects_rejected` | M2 | constructor raises |
| `test_required_plane_failure_raises` | M2 | `PlaneUnavailableError` |
| `test_optional_plane_failure_is_skipped` | M2 | result from the rest; `last_skipped` filled |
| `test_strict_collection_failure_always_raises` | M2 | optional plane, strict collection |
| `test_writes_go_to_writable_plane_only` | M2 | routing, and `PlaneReadOnlyError` without one or outside `collections` |
| `test_catalog_knowledge_is_hydrated` | M3 | knowledge body filled from a plane reference |
| `test_hydrate_fills_title_body_source` | M4 | page content copied; non-empty fields kept; input not mutated |
| `test_hydrate_only_declared_plane_ref_properties` | M4 | a `page` key on an entity without the property is ignored |
| `test_hydrate_from_schema_plane` | M4 | table reference filled from a schema plane built in `tmp_path` |
| `test_hydrate_from_procedure_plane` | M4 | procedure page read through a `wiki` plane |
| `test_hydrate_unknown_plane_or_missing_page_raises` | M4 | `PlaneUnavailableError` |
| `test_hydrate_optional_plane_marks_unavailable` | M4 | `page_unavailable=True` |
| `test_catalog_knowledge_fails_closed_on_missing_page` | M3 | `PolicyGraphError` |
| `test_agent_builds_federation_from_planes` | M5 | federated store and resolver wired; `graph_options` rejected |
| `test_degraded_read_is_not_cached` | M5 | skipped plane or unavailable page → no cache write |

### Integration Tests
| Test | Description |
|---|---|
| `test_two_sqlite_planes_layered` | shared + tenant SQLite planes: a tenant policy with the same `policy_id` replaces the shared one; shared knowledge still readable |
| `test_tenant_plane_down_denies_governed_turn` | the turn ends `tool_failed` and grants no tool, never under the shared policy |
| `test_knowledge_from_wiki_plane` | policy knowledge hydrated from a SQLite wiki plane built in `tmp_path` |
| `test_seed_into_writable_plane` | `GraphSeedLoader` through the federation writes only the writable plane |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py
- packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py
- packages/ai-parrot/tests/knowledge/ontology/test_plane_pages.py
- packages/ai-parrot/tests/knowledge/ontology/test_planes_integration.py
- packages/ai-parrot/tests/knowledge/ontology/test_contracts.py
- packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py
- packages/ai-parrot/tests/knowledge/test_ontology_merger.py
- packages/ai-parrot/tests/knowledge/test_ontology_schema.py
- packages/ai-parrot/tests/knowledge/test_ontology_mixin.py
- packages/ai-parrot/tests/bots/test_ontology_agent.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def layered_planes(tmp_path) -> dict[str, PlaneDef]:
    """'shared' (tenant literal, precedence 0) and 'tenant' (precedence 10, writable) SQLite planes."""

@pytest.fixture
def failing_store() -> GraphDocumentStore:
    """Store double whose reads raise, injected through FederatedGraphStore(stores=...)."""
```

---

## 5. Acceptance Criteria

- [ ] AC1: an ontology YAML with `planes` parses into `MergedOntology`; one without parses exactly as before.
- [ ] AC2: a client layer adds a plane to those of the base layer; redeclaring an earlier layer's plane is rejected; `planes` survive `merge`, `merge_definitions` and `merge_with_overlay`.
- [ ] AC3: the merger rejects two writable graph planes, equal precedences and dangling plane references.
- [ ] AC4: `FederatedGraphStore` implements every abstract method of both contracts with unchanged signatures.
- [ ] AC5: a document present in two planes is returned once, from the higher precedence.
- [ ] AC6: `limit` and ordering hold over the merged result, not per plane.
- [ ] AC7: reachability holds across a path whose edges live in different planes.
- [ ] AC8: `execute_pattern` never mixes rows from two planes.
- [ ] AC9: each plane is queried with its own tenant id, and with a database name derived from that tenant when a template is given.
- [ ] AC10: a failing required plane raises; a failing optional plane is skipped, logged with its owner and listed in `last_skipped`.
- [ ] AC11: a read of a strict collection raises when any owning plane fails, required or not.
- [ ] AC12: every write reaches only the writable plane; without one, or outside its collections, it raises.
- [ ] AC13: a governed agent over a federated store sees a tenant policy in place of the shared policy with the same `policy_id`, with no change to `PolicyCatalog.authorized`.
- [ ] AC14: a graph document whose entity declares a `plane_ref` property, with a reference and no body, is returned with the page's title and body; a document of an entity without that property is returned unchanged.
- [ ] AC15: hydration never overwrites a non-empty field and never mutates its input.
- [ ] AC16: a governed turn whose knowledge page cannot be read ends `tool_failed` and grants no tool.
- [ ] AC17: wiki and schema planes are opened read-only.
- [ ] AC18: with no `planes` declared, `OntologyAgent` builds the same single store as before this spec.
- [ ] AC19: with a tenant plane down, no tool is granted under a shared-plane policy.
- [ ] AC20: documentation page declared in §10 exists under `wiki/` (`parrot sdd techwiki check`).
- [ ] AC21: `ruff check` passes on every touched file; `federated_store.py` and `pages.py` import no concrete backend module at import time.
- [ ] AC22: a `plane_ref` resolves against a page plane, a procedure plane and a schema plane.
- [ ] AC23: a read that skipped a plane or left a page unavailable is not written to `OntologyCache`.
- [ ] AC24: every test of this spec runs on the `sqlite` backend; no source or test file created by this spec names ArangoDB.
- [ ] No signature of `GraphDocumentStore`, `OntologyTraversalStore`, or a FEAT-1007 constructor changes other than the optional `pages` keyword.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

Verified against `origin/dev` at `4c580fc5a6`. Paths are relative to
`packages/ai-parrot/src/parrot/` unless they start with `packages/` or `wiki/`.
FEAT-1007 symbols are specified in `sdd/specs/declarative-ontology-agent.spec.md` and do not exist yet.

### Verified Imports
```python
from parrot.knowledge.ontology.contracts import (                        # knowledge/ontology/contracts.py
    GraphDocumentStore, OntologyTraversalStore, DynamicQuery,            # :31 :111 :22
    create_ontology_graph_store, register_ontology_backend,              # :187 :177
)
from parrot.knowledge.ontology.schema import (                           # knowledge/ontology/schema.py
    TraversalPattern, OntologyDefinition, MergedOntology, TenantContext, # :261 :421 :454 :531
)
from parrot.knowledge.ontology.mixin import OntologyRAGMixin             # knowledge/ontology/mixin.py:83
from parrot.knowledge.wiki.federation import open_namespace_store        # knowledge/wiki/federation.py:368
from parrot.knowledge.wiki.project import WikiNamespaceConfig            # knowledge/wiki/project.py:188
from parrot.knowledge.wiki.store import BaseWikiStore                    # knowledge/wiki/store.py:872
from parrot.knowledge.wiki.context import split_namespaced_id            # knowledge/wiki/context.py:55
from parrot.knowledge.wiki.project import resolve_setting                # knowledge/wiki/project.py:883
from parrot.knowledge.wiki.schema.service import SchemaPlaneService      # knowledge/wiki/schema/service.py
from parrot.knowledge.ontology.exceptions import OntologyMergeError, OntologyIntegrityError  # :8 :18
```

### Existing Class Signatures
```python
# knowledge/ontology/contracts.py
class GraphDocumentStore(ABC):                                            # :31
    async def initialize_tenant(self, ctx: TenantContext) -> None         # :35
    async def ensure_collection(self, ctx, name: str, edge: bool = False) -> None  # :39
    async def upsert_nodes(self, ctx, collection: str, nodes: list[dict[str, Any]], key_field: str, ...)  # :43
    async def create_edges(self, ctx, edge_collection: str, edges: list[dict[str, Any]]) -> int  # :53
    async def get_all_nodes(self, ctx, collection: str) -> list[dict[str, Any]]  # :57
    async def soft_delete_nodes(self, ctx, collection: str, keys: list[str]) -> None  # :61
    async def get_document(self, ctx, collection: str, key: str) -> dict[str, Any] | None  # :65
    async def upsert_document(self, ctx, collection: str, doc: dict[str, Any]) -> None  # :69
    async def insert_document(self, ctx, collection: str, doc: dict[str, Any]) -> None  # :73
    async def remove_document(self, ctx, collection: str, key: str) -> bool  # :77
    async def query_documents(self, ctx, collection: str, filters: dict[str, Any] | None = None,
                              sort_desc: str | None = None, limit: int | None = None) -> list[dict[str, Any]]  # :81
    async def get_all_edges(self, ctx, collection: str) -> list[dict[str, Any]]  # :92
    async def edges_incident(self, ctx, collection: str, node_id: str) -> list[dict[str, Any]]  # :96
    async def remove_edge_by_triple(self, ctx, collection: str, source_id: str, target_id: str, kind: str) -> bool  # :100
class OntologyTraversalStore(ABC):                                        # :111
    dialect: ClassVar[str]
    async def is_reachable(self, ctx, start_id: str, target_id: str, *, edge_collection: str,
                           max_depth: int, direction: str = "outbound") -> bool  # :117
    async def get_document_by_id(self, ctx, doc_id: str) -> dict[str, Any] | None  # :130
    async def find_by_field(self, ctx, collection: str, field: str, value: Any, *,
                            filters: Mapping[str, Any] | None = None, limit: int = 2) -> list[dict[str, Any]]  # :134
    async def search_by_name(self, ctx, collection: str, needle: str, *, field: str = "name",
                             filters: Mapping[str, Any] | None = None, limit: int = 10) -> list[dict[str, Any]]  # :147
    async def execute_pattern(self, ctx, pattern: TraversalPattern, params: Mapping[str, Any],
                              collection_binds: Mapping[str, str] | None = None) -> list[dict[str, Any]]  # :160
    async def execute_query(self, ctx, query: DynamicQuery) -> list[dict[str, Any]]  # :170
def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore  # :187
#   registered factories first, then built-in "sqlite" and "arangodb" with lazy imports

# knowledge/ontology/schema.py
class PropertyDef(BaseModel):                                             # :18, extra="forbid"
    type: Literal["string", "int", "float", "boolean", "date", "list", "dict"]   # :30
class TraversalPattern(BaseModel):                                        # :261, extra="forbid"
class TenantContext(BaseModel):                                           # :531
    tenant_id: str; arango_db: str; pgvector_schema: str; ontology: MergedOntology

# knowledge/ontology/sqlite_store.py
class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):  # :183
    dialect: ClassVar[str] = "sqlite"
    def __init__(self, root: Path | str) -> None       # one SQLite file per ctx.tenant_id under root;
                                                       # reads only ctx.tenant_id
    async def edges_incident(...)                      # :973 — inbound and outbound, matched on _from / _to

# knowledge/ontology/merger.py
class OntologyMerger:                                                     # :29
    def _merge_patterns(self, target, source) -> None                     # :380 — field-by-field override
    def _merge_search_views(self, target, source) -> None                 # :403
    def _validate_integrity(self, merged: MergedOntology) -> None         # :419
    # MergedOntology(...) constructed at :89, :141, :257

# knowledge/ontology/mixin.py
class OntologyRAGMixin:                                                   # :83
    _ont_graph_store                                                      # :134
    def _graph_dialect(self) -> str                                       # reads getattr(store, "dialect")
    async def _build_and_dispatch(self, *, query, intent, pattern, tenant_id, tenant_ctx,
                                  merged_ctx, graph_result, graph_source, cache_key) -> ContextEnvelope  # :547

# knowledge/wiki/federation.py
async def open_namespace_store(name: str, cfg: WikiNamespaceConfig, *, base_dir: Path,
                               read_only: bool = True, arango_timeout: float = ...) -> tuple[BaseWikiStore, Path | None]  # :368
class FederatedWikiStore(BaseWikiStore):                                  # :632 — needs a local writable plane (__init__ :648)

# knowledge/wiki/project.py
class WikiNamespaceConfig(BaseModel):                                     # :188, extra="forbid"
    path; store; backend = "sqlite"; database; credentials_env = "ARANGODB"; vault; description; weight; overlay_prefixes

# knowledge/wiki/store.py
class BaseWikiStore(ABC):                                                 # :872
    async def get_page(self, concept_id: str, include_body: bool = True) -> Optional[dict[str, Any]]  # :940
class SQLiteWikiStore(BaseWikiStore):
    async def get_page(...)   # :2920 — keys: concept_id, node_id, title, category, summary, source_id,
                              #   token_count, created_at, updated_at, origin, asserted_by, content_hash,
                              #   body (when include_body), attrs. The Postgres store selects title,
                              #   summary and body too (postgres_store.py:571).

# knowledge/wiki/context.py
def split_namespaced_id(page_id: str) -> tuple[str | None, str]           # :55 — splits on the first '::'

# knowledge/wiki/schema/service.py
class SchemaPlaneService:
    @classmethod
    def from_dir(cls, plane_dir: Path, *, config: Optional[SchemaPlaneConfig] = None,
                 read_only: bool = True) -> "SchemaPlaneService"          # :72 — no project checkout needed
    async def lookup(self, ref: str, *, annotation_store: Optional[BaseWikiStore] = None) -> LookupResult | list[str]  # :247

# knowledge/wiki/schema/store.py
class SchemaStore(SQLiteWikiStore):                                       # :101

# knowledge/wiki/procedure/plane.py
STORE_FILE = "wiki.db"                                                    # :15
class ProcedurePlane:                                                     # :82 — reads through SQLiteWikiStore(db_path, read_only=True)

# knowledge/ontology/cache.py
class OntologyCache:
    def build_key(tenant_id, user_id, pattern, resolved_entities=None) -> str   # :53 — no plane component
    async def subscribe_invalidation(self, manager) -> None                     # :177 — channel ontology:invalidate:<tenant_id>
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `FederatedGraphStore` | each plane's store | `create_ontology_graph_store(backend, **options)` | `knowledge/ontology/contracts.py:187` |
| `"federated"` backend | `create_ontology_graph_store` | built-in branch with lazy import | `knowledge/ontology/contracts.py:187` |
| `PlanePageResolver` | wiki planes | `open_namespace_store(..., read_only=True)` then `get_page` | `knowledge/wiki/federation.py:368`, `knowledge/wiki/store.py:940` |
| `PlanePageResolver` | schema plane | `SchemaPlaneService.from_dir(...)` then `lookup` | `knowledge/wiki/schema/service.py:72`, `:247` |
| `FederatedGraphStore` | `options_env` | `resolve_setting` | `knowledge/wiki/project.py:883` |
| `OntologyRAGMixin._ont_pages` | `_build_and_dispatch` | `hydrate(graph_result)` before `EnrichedContext` | `knowledge/ontology/mixin.py:547` |
| `PolicyCatalog(pages=…)` | FEAT-1007 `PolicyCatalog.knowledge` | hydrate before the document is reduced | FEAT-1007 spec, Module 3 |

### Does NOT Exist (Anti-Hallucination)
- ~~`PlaneDef`~~, ~~`OntologyDefinition.planes`~~, ~~`TraversalPattern.plane`~~ — created by M1
- ~~`parrot.knowledge.ontology.federated_store`~~ / ~~`FederatedGraphStore`~~ — created by M2
- ~~`parrot.knowledge.ontology.pages`~~ / ~~`PlanePageResolver`~~ — created by M4
- ~~a `"federated"` ontology backend~~ — `create_ontology_graph_store` knows only registered names, `sqlite` and `arangodb`
- ~~a Postgres ontology graph backend~~ — no `register_ontology_backend(` call exists in non-test code; Postgres exists only for wiki planes and for the vocabulary store
- ~~a relation between `FederatedGraphStore` and the vocabulary `OntologyStore` Protocol~~ (`knowledge/ontology/vocabulary/contracts.py`, FEAT-824) — different contract, different registry
- ~~a `plane_ref` value in `PropertyDef.type`~~ — created by M1
- ~~a `from_dir` on `ProcedurePlane`~~ — its constructor takes the plane directory; this spec reads that plane as a `wiki` plane instead
- ~~a caller of `OntologyCache.subscribe_invalidation` in non-test code~~ — none found; the host application must start it
- ~~a `plane` or `namespace` argument on any store contract method~~ — none; this spec adds none
- ~~`TenantContext.plane`~~ — the context carries no plane
- ~~`parrot.knowledge.ontology.policy` / `PolicyCatalog` / `OperationDef` / `parrot.bots.ontology`~~ on `origin/dev` — specified by FEAT-1007 (version 0.5), not merged
- ~~`OperationDef.plane`~~, ~~`PolicyCatalog.resolve`~~, ~~a traversal pattern per policy~~ — dropped from FEAT-1007 in its version 0.5
- ~~a drop-tenant or close method on the store contracts~~ — stores open a connection per call
- `get_page` key parity for `wiki/arango_store.py`, `wiki/file_store.py`, `wiki/remote_cli.py` and `wiki/execution.py` is (unverified — read fields with `row.get`)
- The fields of `LookupResult` are (unverified — read `knowledge/wiki/schema/` before writing the schema reader)

### Edit Sites (Blueprint Anchors)

Verified against: `4c580fc5a6`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class PropertyDef(BaseModel):` | `schema.py:18` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class TraversalPattern(BaseModel):` | `schema.py:261` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class OntologyDefinition(BaseModel):` | `schema.py:421` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class MergedOntology(BaseModel):` | `schema.py:454` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def _merge_search_views(` | `merger.py:403` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def _validate_integrity(self, merged: MergedOntology) -> None:` | `merger.py:419` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | MODIFY | `    if backend == "sqlite":` | `contracts.py:206` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py` | MODIFY | `    async def _build_and_dispatch(` | `mixin.py:547` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/pages.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` | MODIFY | (created by FEAT-1007 — unverified, check before use) | — | — |
| `packages/ai-parrot/src/parrot/bots/ontology.py` | MODIFY | (created by FEAT-1007 — unverified, check before use) | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_plane_pages.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_planes_integration.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py` | MODIFY | (created by FEAT-1007 — unverified, check before use) | — | — |
| `packages/ai-parrot/tests/bots/test_ontology_agent.py` | MODIFY | (created by FEAT-1007 — unverified, check before use) | — | — |
| `wiki/knowledge/ontology-knowledge-planes.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- The rules of `FederatedWikiStore` (`knowledge/wiki/federation.py:632`): foreign planes are read-only, writes go to one plane, a broken optional plane is a note. This spec departs from it in one place only: governance reads fail closed.
- Lazy backend import in `create_ontology_graph_store`, as for `sqlite` and `arangodb`.
- Concurrent fan-out with `asyncio.gather(..., return_exceptions=True)`, then apply the availability rule per plane.
- `schema.py` stays free of `parrot.knowledge.wiki` imports; `PlaneDef.wiki` is a mapping validated in `pages.py`. `federated_store.py` and `pages.py` import wiki helpers inside functions, as `vocabulary/settings.py` does for `resolve_setting`.
- Whole-item shadowing by name, as `SkillView.compose` does for per-tenant skills (FEAT-707).
- An environment-dependent value is stored as the NAME of a variable (`options_env`), as `credentials_env` and `dsn_env` do.
- The `"federated"` backend is a built-in branch, not a `register_ontology_backend` call: a registration needs an import side effect to run, and a registered name is consulted before the built-ins.
- `self.logger`; a skip logs the plane name and owner, never document contents.

### Known Risks / Gotchas
- **Fail-open by shadowing.** The reason for strict collections: a tenant plane that disables a shared policy must not disappear silently. Any new collection that carries governance state must be added to `strict_collections` by the agent.
- **Override by `policy_id`.** Layers merge by `_id`. A tenant policy replaces a shared one only when it reuses its `policy_id`; a different `policy_id` for the same operation makes FEAT-1007's catalog raise on the duplicate operation, which denies it.
- **`limit` per plane.** Backends apply `limit` before the federation sees the rows; a shadowed row can consume a slot. Ask each plane for `limit` rows, merge, then cut — and accept that a merged page may be shorter than a single-store one when many rows are shadowed.
- **One dialect.** `edges_incident` matches on `_from` / `_to` with a full `_id` in the SQLite store and on other fields in the ArangoDB store, and `TraversalPattern.query_templates` is keyed by dialect. A federation over mixed dialects would need id translation and one template per dialect; the constructor rejects it.
- **Backend replacement.** When the server-side store lands (FEAT-824 D-P3), it must honour the tenant mapping of §2: the plane's tenant decides the physical location. FEAT-824 G1-12 asks that store for no cross-tenant read; a shared plane is read by every tenant through its own literal tenant id, which that requirement has to allow.
- **Ontology cache.** `OntologyCache` keys carry no plane component. A republished plane is seen after the owner publishes `ontology:invalidate:<tenant>` or the entry expires; a shared plane needs one message per tenant. M5 keeps degraded reads out of the cache. The governed path of FEAT-1007 does not use the cache.
- **Tenant loosening a base policy.** Allowed by decision: a tenant plane that reuses a `policy_id` replaces the base policy, including with a wider one. The plane owner is trusted; there is no lock in this spec.
- **Schema plane surface.** `knowledge/wiki/schema/` changed 20 times in the week before this spec; use only `SchemaPlaneService.from_dir` and `lookup`, and re-verify both at task time.
- **Request-local skips.** `last_skipped` must not leak between concurrent requests on a shared agent instance; hold it in a `ContextVar`, as `FederatedWikiStore` does for its own.
- **Paths in `options`.** They are passed to the backend as written; relative paths resolve against the process working directory, which `import parrot` may change. Use absolute paths in graph plane options.

### External Dependencies

None.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | cross-plane `is_reachable` walks `edges_incident` one node at a time | fine for the management-chain depths used today (`max_depth` ≤ ~10) | a traversal over multi-plane edge collections shows up in profiling |
| M4 | one plane read per referenced row, no batching | fine for the 1–3 knowledge rows of a governed operation | the non-governed path returns tens of page-referencing rows |

---

## Decisions

```yaml
schema_version: 1
document_id: ontology-knowledge-planes
entries:
  - id: planes-layer-by-owner
    statement: Ontology graph planes compose as owner layers in which a node is identified by its _id in every plane and the higher-precedence plane replaces the lower one whole.
    relation: constrains
    about: [bots]
    targets: ["file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py"]
    contradicts: []
    supersedes: []
    rationale: "Knowledge is partitioned by the team or tenant that owns it; layering needs no id prefix and leaves the store contracts and FEAT-1007 unchanged."
    rejected_alternatives:
      - "Namespace-qualified ids as in FederatedWikiStore"
      - "A plane argument on every store contract method"
      - "Field-level merge of the same document across planes"
  - id: governance-reads-fail-closed
    statement: A read of a governance collection fails when any plane that owns it is unavailable, whether or not that plane is optional.
    relation: requires
    about: [bots, auth]
    targets: ["sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin"]
    contradicts: []
    supersedes: []
    rationale: "An upper plane may disable or tighten a lower policy; skipping it would authorize under the looser one."
    rejected_alternatives:
      - "Treat every broken plane as a note, as the wiki federation does"
  - id: plane-references-are-typed-properties
    statement: A graph document points at a page of a wiki or schema plane only through an entity property declared with the plane_ref type.
    relation: constrains
    about: [bots]
    targets: ["sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#PropertyDef"]
    contradicts: []
    supersedes: []
    rationale: "The ontology schema validates the pointer, as it does for Document.pageindex_tree_id, and documents of other entities are never rewritten on read."
    rejected_alternatives:
      - "A free page key detected on any graph document at read time"
      - "Reuse pageindex_tree_id for wiki pages"
  - id: graph-planes-backend-neutral-sqlite-first
    statement: Graph planes carry no backend-specific field, share one dialect per agent, and are built and tested on the sqlite backend until a server-side graph store is specified.
    relation: constrains
    about: [bots]
    targets: ["file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py"]
    contradicts: []
    supersedes: []
    rationale: "The feature under test is the federation logic; ArangoDB is being retired and its replacement has no spec yet."
    rejected_alternatives:
      - "A Postgres graph store built for this feature"
      - "Federation over mixed dialects with id translation"
```

## Consequences

<!-- decision-audit: input_digest=sha256:fb941b17c608d44dd138a83e099935432042b361e3ac30dc94b8e51200e77433 evaluation_digest=sha256:eb936a11c85ef2e93a864d07d100775a96c6006959bd332c37c351f90eb65ba1 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:ontology-knowledge-planes#plane-references-are-typed-properties@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#PropertyDef; message: sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#PropertyDef impacts 33 dependent(s): sym:packages/ai-parrot/tests/knowledge/fixtures/concept_authority/conftest.py#_make_commissions_ontology, sym:packages/ai-parrot/tests/knowledge/fixtures/concept_authority/conftest.py#acme_ontology, sym:packages/ai-parrot/tests/knowledge/test_concept_authority_e2e.py#_make_commissions_ontology, sym:packages/ai-parrot/tests/knowledge/test_concept_authority_e2e.py#acme_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#_make_authority_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#_make_standard_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#authority_tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#standard_tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_ambiguous_name_returns_clarification, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_auth_required_deep_link, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_cache_isolates_targets, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_denied_cross_department, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_happy_path_returns_ok_with_tool_result, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#_make_ontology, sym:packages/ai-parrot/tests/knowledge/test_entity_resolver.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_graph_store.py#tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_ontology_intent.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_ambiguity_returns_ambiguous_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_auth_required_returns_auth_required_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_cache_key_includes_resolved_entities, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_denied_returns_denied_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_entity_not_found_returns_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_happy_path_with_tool_dispatch, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_render_error_returns_render_error_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#_make_ontology_with_entity_extraction, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_refresh.py#tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestEntityDef.test_basic, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestMergedOntology.merged, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_defaults, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_rejects_extra_fields, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_rejects_unknown_type, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_valid_types
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:ontology-knowledge-planes#graph-planes-backend-neutral-sqlite-first@1, adr:spec:ontology-knowledge-planes#planes-layer-by-owner@1; scope: file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py; message: adr:spec:ontology-knowledge-planes#graph-planes-backend-neutral-sqlite-first and adr:spec:ontology-knowledge-planes#planes-layer-by-owner share targets and about without an explicit link

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: federation, knowledge-planes, multi-tenant, ontology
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
      "federation",
      "knowledge-planes",
      "multi-tenant",
      "ontology"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:eb936a11c85ef2e93a864d07d100775a96c6006959bd332c37c351f90eb65ba1",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:58d8f0656a44b203e83aba0a69015ab179912c4c42c82c74ca0b72a7ee8132c8",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#PropertyDef impacts 33 dependent(s): sym:packages/ai-parrot/tests/knowledge/fixtures/concept_authority/conftest.py#_make_commissions_ontology, sym:packages/ai-parrot/tests/knowledge/fixtures/concept_authority/conftest.py#acme_ontology, sym:packages/ai-parrot/tests/knowledge/test_concept_authority_e2e.py#_make_commissions_ontology, sym:packages/ai-parrot/tests/knowledge/test_concept_authority_e2e.py#acme_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#_make_authority_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#_make_standard_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#authority_tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#standard_tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_ambiguous_name_returns_clarification, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_auth_required_deep_link, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_cache_isolates_targets, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_denied_cross_department, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_happy_path_returns_ok_with_tool_result, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#_make_ontology, sym:packages/ai-parrot/tests/knowledge/test_entity_resolver.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_graph_store.py#tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_ontology_intent.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_ambiguity_returns_ambiguous_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_auth_required_returns_auth_required_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_cache_key_includes_resolved_entities, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_denied_returns_denied_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_entity_not_found_returns_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_happy_path_with_tool_dispatch, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_render_error_returns_render_error_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#_make_ontology_with_entity_extraction, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_refresh.py#tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestEntityDef.test_basic, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestMergedOntology.merged, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_defaults, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_rejects_extra_fields, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_rejects_unknown_type, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_valid_types",
      "participants": [
        {
          "decision_id": "adr:spec:ontology-knowledge-planes#plane-references-are-typed-properties",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#PropertyDef"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:7ae5b9d2889f5db8271dc5c506a66da330d5e7973589398d6175b21308abdd37",
      "kind": "possible-supersession",
      "message": "adr:spec:ontology-knowledge-planes#graph-planes-backend-neutral-sqlite-first and adr:spec:ontology-knowledge-planes#planes-layer-by-owner share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:ontology-knowledge-planes#graph-planes-backend-neutral-sqlite-first",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:ontology-knowledge-planes#planes-layer-by-owner",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:fb941b17c608d44dd138a83e099935432042b361e3ac30dc94b8e51200e77433",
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
    "structural_revision": "sha256:21c2f9dcf6b77d00390bcb7bc9a964ce19081665b51ade81cd79cbbb63adaea3",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] What a "plane" is here — *Resolved by Jesus Lara, 2026-12-10*: both the ontology graph split across several stores and graph nodes that reference pages of the existing wikitoolkit planes.
- [x] How knowledge is partitioned — *Resolved by Jesus Lara, 2026-12-10*: by owning tenant or team — a shared base plane plus each owner's own, layered.
- [x] FEAT-1007 §8 Q5 (does this design change a FEAT-1007 signature?) — *Resolved by this design*: no. This spec adds one optional keyword to `PolicyCatalog` after FEAT-1007 merges.
- [x] Q1: Override granularity — *Resolved by Jesus Lara, 2026-12-10*: whole-document replacement by `_id`; a tenant-specific policy may shadow a base policy.
- [x] Q2: Where graph plane connection options live — *Resolved by research (FEAT-1008 proposal, A10)*: `options_env` names environment variables, the convention `credentials_env` and `dsn_env` already follow.
- [x] Q3: Scope of the page reference — *Resolved by Jesus Lara, 2026-12-10*: a typed property declared per entity.
- [x] Q4: `OntologyCache` invalidation — *Resolved by research (A8)*: the existing `ontology:invalidate:<tenant>` channel, documented as the republish step; degraded reads are not cached.
- [x] Schema and procedure planes — *Resolved by Jesus Lara, 2026-12-10*: in scope. The procedure plane is read as a `wiki` plane; the schema plane has its own kind.
- [x] Backend of graph planes — *Resolved by Jesus Lara, 2026-12-10*: nothing against ArangoDB; `sqlite` now, since the feature under test is the federation logic and the SurrealDB store has no spec.
- [ ] Q5: Should a base policy be lockable against tenant shadowing (a `global_only`-style flag)? Deferred in §1; decide when a base policy must not be relaxed. — *Owner: Jesus Lara*
- [ ] Q6: Does FEAT-824 G1-12 ("no cross-tenant read") allow a shared plane read through its own tenant id? To settle when the server-side store is specified. — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (no accepted exploration document when the spec was written). Version 0.2 applies the reuse research of `sdd/proposals/ontology-knowledge-planes.proposal.md`; no external reviewer ran.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/ontology-knowledge-planes.md` — create: `planes` YAML reference, layering and precedence, tenant mapping, availability and fail-closed rules, `plane_ref` properties, how an owner publishes a plane and invalidates the cache.
- **API modules**:
  - `parrot.knowledge.ontology.federated_store`
  - `parrot.knowledge.ontology.pages`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (imports `PlaneDef`; reads `TraversalPattern.plane`)
  - M3 → M4 (calls `PlanePageResolver.hydrate`)
  - M4 → M1 (imports `PlaneDef`)
  - M5 → M2, M4
  - M6 → M2, M4, M5
  - M2 and M4 have no edge between them and run concurrently.
- **Shared files**: `knowledge/ontology/policy.py` belongs to M3; `mixin.py` is modified by M4 and M5 (serialized). `schema.py` and `merger.py` belong to M1, `contracts.py` to M2.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: FEAT-1007 (`declarative-ontology-agent`) must be merged first: M3 and M5 modify files it creates, and M1 modifies `schema.py` / `merger.py` at the same sites.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | Jesus Lara / Claude | Initial draft |
| 0.3 | 2026-12-10 | Jesus Lara / Claude | Aligned with FEAT-1007 version 0.5 (guarded tools per turn): operation-level plane selection removed; M3 becomes catalog knowledge hydration |
| 0.2 | 2026-12-10 | Jesus Lara / Claude | Reuse research applied (proposal A1–A12): typed `plane_ref` property, schema and procedure planes, plane names locked across layers, tenant-derived location, `options_env`, single dialect on `sqlite`, no ArangoDB-specific field, degraded reads not cached, store renamed `FederatedGraphStore` |
