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
    - parrot.knowledge.ontology.contracts
---

# Feature Specification: Planos de conocimiento para agentes ontológicos

**Feature ID**: FEAT-1008
**Date**: 2026-12-10
**Author**: Jesus Lara / Claude
**Status**: approved
**Specification revision**: 0.5 — open questions closed; approved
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

<!-- decision-audit: input_digest=sha256:e7454344d843b303abeb0c81db77f390a2975a8bcb5b7ddd38d13d7dc70c8824 evaluation_digest=sha256:220198ad4e81b987ab10c4faaf1d56051d39bf43c14969f3f992a881a8ecf3aa rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

El YAML de la ontología gana una sección `planes`. Hay tres clases de plano:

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
tal cual y se resuelve por el store federado. Las colecciones de aristas se unen. La federación
valida los extremos externos y usa una capacidad optativa del escritor (M2); no copia nodos al
plano escribible ni elimina la validación local del backend.

**Reglas de lectura del store federado:**

| Operación | Regla |
|---|---|
| `get_document`, `get_document_by_id` | planos dueños de la colección, de mayor a menor precedencia; primer acierto |
| `get_all_nodes`, `query_documents`, `find_by_field`, `search_by_name` | selección compartida de documentos ganadores por `_id`, sin filtros ni límites por plano; después coincidencias sobre esos ganadores, orden global y `limit` final (algoritmo M2) |
| `get_all_edges`, `edges_incident` | unión, sin duplicados por (`_from`, `_to`, `kind`) |
| `is_reachable` | recorrido en anchura sobre `edges_incident` y resolución de nodos activos por `get_document_by_id`; también con un solo dueño de aristas, porque sus extremos pueden vivir en otro plano |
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
opcional se omite y queda anotado. Excepción: las colecciones estrictas — policies y la entidad
principal configurada en `governance.principal` — tratan todo plano dueño como obligatorio. Se
derivan de las entidades del YAML, no de nombres de colección fijos. Si el plano de un tenant
que endurece una policy o cambia el vínculo de identidad del principal está caído, usar el registro
base sería abrir el acceso. Conforme a FEAT-1007 v0.7, los roles siguen viniendo de la sesión
autenticada; este spec no restaura aliases ni roles del grafo en el core. Una lectura estricta
comprueba todos sus dueños antes de devolver
un resultado; un acierto temprano no puede ocultar un fallo de otro dueño.

**Policies por tenant.** Un plano de tenant puede tapar una policy base reutilizando su
`policy_id`; es el comportamiento buscado.

**Referencias a planos.** Una entidad declara una propiedad de tipo `plane_ref`. Su valor es
`"<plano>::<referencia>"`, el formato de id cualificado que ya usa el wiki. Un documento con esa
propiedad y sin `body` recibe `title`, `body` y `source` del plano al leerse, en los dos puntos
donde el conocimiento sale hacia el modelo: el contexto del pipeline no gobernado y el
conocimiento de una policy. Un documento sin propiedad `plane_ref` declarada no se toca.

La hidratación tiene un único resultado explícito (`HydrationResult`): filas y estado degradado.
El pipeline no gobernado puede mostrar filas sin hidratar, pero no las cachea. El catálogo
gobernado rechaza cualquier resultado degradado antes de reducir campos y antes de materializar
herramientas, aunque el plano de páginas sea opcional.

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
                 │                │        └────→ SchemaPlaneService.from_dir ──→ store.get_page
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
| `ExternalEndpointEdgeStore` | adds | capacidad optativa separada para escribir aristas cuyos extremos externos ya validó la federación |
| `SQLiteOntologyGraphStore.create_edges` | refactors | un escritor transaccional privado compartido por la API existente y la nueva capacidad; validación local por defecto intacta |
| `open_namespace_store` | uses | abre cada plano wiki en solo lectura |
| `OntologyRAGMixin._build_and_dispatch` | modifies | consume `HydrationResult`; conserva también el fallo de hidratación capturado; no escribe en caché una lectura degradada |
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
store = create_ontology_graph_store("federated", planes=merged.planes, strict_collections=strict_collections,
                                    database_template=None)   # plantilla del manager, si el backend la usa
rows = await store.get_all_nodes(ctx, "policies")        # capas fusionadas
# strict_collections se deriva de governance.policy_entity y, cuando existe,
# governance.principal.entity mediante merged.entities[entity_name].collection.
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Plane schema | R6 | Existing field merge helpers (`merger.py:278-416`), consolidated accumulation/finalization (`:67-99`, `:114-146`, `:204-268`); `TraversalPattern` (`schema.py:261`), `PropertyDef.type` (`:30`), existing integrity exceptions. `PlaneDef` is new. | G1, G3, G8, AC1–AC3, AC29 | 1 model, schema fields, 1 plane merge rule; shared private orchestration replaces repetition | ~100 |
| M2: Federated graph store | R7 | `GraphDocumentStore`, `OntologyTraversalStore`, backend factory (`contracts.py:31`, `:111`, `:187`); backend predicates (`sqlite_store.py:807`, `:1168`, `:1215`); existing edge transaction (`:863-940`); `resolve_setting` (`wiki/project.py:883`); task-local fan-out precedent (`wiki/federation.py:625-629`, `:785`). No existing graph composite or external-endpoint capability. | G2, G5–G7, AC4–AC12, AC25–AC26 | 2 exceptions, 1 model, 1 adapter, 1 opt-in ABC, 1 registry branch; reuse one SQLite edge writer | ~450 |
| M3: Catalog knowledge | R6 | `PolicyCatalog.knowledge` / `PolicyGraphError` (FEAT-1007 M3); `PlanePageResolver.hydrate` from M4 | G4, G5, AC13, AC16 | 1 keyword, 1 changed method with explicit degradation check | ~25 |
| M4: Plane references | R6 | `open_namespace_store` (`wiki/federation.py:368`), `split_namespaced_id` (`wiki/context.py:55`), `WikiNamespaceConfig` (`wiki/project.py:188`), `BaseWikiStore.get_page` (`wiki/store.py:940`); `SchemaPlaneService.from_dir` / `.store` / `.lookup` (`wiki/schema/service.py:72`, `:85`, `:247`); existing rendered schema pages (`schema/render.py:142-160`). Procedures already use `SQLiteWikiStore` (`procedure/plane.py:141`). No existing ontology page hydrator. | G4, G5, AC14–AC17, AC22, AC28 | 1 resolver, 1 result model, shared page projection, 2 consumers; no new renderer | ~130 |
| M5: Agent wiring | R6 | `OntologyAgent.configure` / `shutdown` and principal entity configuration (FEAT-1007 M7/M2); `OntologyCache.set` call site (`mixin.py:655`) | G1, G5, G7, AC18–AC19, AC23, AC27 | 1 configure branch deriving strict collections, resolver shutdown, 1 cache eligibility decision | ~65 |
| M6: Documentation | R6 | `OntologyCache.subscribe_invalidation` — `cache.py:177`; publishers of `ontology:invalidate:<tenant>` — `concept_catalog/worker.py:277`, `schema_overlay/worker.py:124` | AC20 | 1 page | docs |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 2 · deferred 5 · est. new LOC ~770 (excluding tests/docs; estimates, not a cap that permits omitted behavior).

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | model/validation and shared orchestration invariants in the skeleton | — |
| M2 | no | — | merge, limit and failure semantics across heterogeneous backends need judgement per method |
| M3 | yes | one keyword, one batch hydration, fail-closed outcome check | — |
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
      #   one private layer-application/finalization path, which calls _merge_planes and
      #   constructs MergedOntology once. Replace the repeated accumulation/construction
      #   blocks (verified: merger.py:67-99, :114-146, :204-268); do not add a fourth merge loop.
      #   Keep public signatures, source-path/name provenance, ordering, last-name rules,
      #   merge timestamp and final integrity validation unchanged. The PG overlay guard
      #   still runs BEFORE applying each overlay and protects first-YAML framework keys;
      #   normal YAML layers and merge_definitions do not acquire that extra restriction.
      #   An empty overlay list remains equivalent to merge(yaml_paths), apart from timestamp.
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
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py`, `contracts.py`, `sqlite_store.py`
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

  # contracts.py (new opt-in capability; neither existing ABC changes)
  class ExternalEndpointEdgeStore(ABC):
      @abstractmethod
      async def create_edges_with_external_endpoints(
          self,
          ctx: TenantContext,
          edge_collection: str,
          edges: list[dict[str, Any]],
          *,
          external_endpoint_ids: frozenset[str],
      ) -> int:
          """Atomically create edges, accepting the explicitly verified external endpoints.

          The caller has resolved these ids through the federation. Every endpoint not in
          this set must pass the backend's ordinary local-existence check. No placeholder
          vertices are inserted. Collection, shape, duplicate and rollback rules remain
          those of create_edges. This is a trusted writer capability, not a YAML bypass.
          """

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
      # ContextVar, so they are local to the running task. A top-level read resets its notes;
      # nested reads (including BFS) accumulate into that read, never erase earlier skips.
      # Gather outcomes are collected in the calling task before notes are published.
      # A strict collection read checks ALL owning planes, including point reads and reads
      # used to bind a principal; first-hit short-circuiting applies only to non-strict reads.
      # edges_incident and get_all_edges compare edges on the fields the shared backend
      # returns; with one dialect no id translation is needed.
      # execute_pattern treats every graph plane as an owner unless pattern.plane is set.
      # Writes go to the writable plane; a collection outside its `collections` raises
      # PlaneReadOnlyError.

  # sqlite_store.py (modifies; verified: create_edges at :863, endpoint checks :907-915)
  # SQLiteOntologyGraphStore also implements ExternalEndpointEdgeStore. Both entry points
  # call ONE private transactional writer. Ordinary create_edges passes an empty external
  # id set, preserving its existing endpoint checks, atomicity, counts and deduplication.
  # The capability bypasses only a failed local-existence check for an explicitly supplied
  # id. No second insertion loop, local schema change or placeholder document is introduced.

  # contracts.py  (modifies create_ontology_graph_store — verified: contracts.py:187)
  #   if backend == "federated": lazy import, return FederatedGraphStore(**options)
  ```

**One document-selection path.** Private helpers in `federated_store.py` own plane selection,
tenant mapping, availability handling and winner selection. They are shared by all four list
methods and point reads; no generic federation framework or inheritance from `FederatedWikiStore`.

1. Read each owning plane's complete active collection through `get_all_nodes`, without filters
   or per-plane limits. Build one `_id -> (plane, document)` winner map in precedence order.
2. `get_all_nodes` returns these winners ordered by `_id`. For filtered methods, reuse each
   backend's existing predicate implementation: `query_documents(..., limit=None)`, or
   `find_by_field` / `search_by_name` with `limit=max(1, active_row_count_for_that_plane)`.
   This count is the complete collection size from step 1, **not** the caller's requested limit.
   This avoids a new Python implementation of SQL equality, null, JSON or name-match semantics.
3. Keep a candidate only if its `_id` is owned by that candidate's plane in the winner map.
   A lower-plane match never resurfaces when its replacement fails the predicate. Apply the
   method's global order, then the caller's limit exactly once. `query_documents` / `find_by_field`
   use `_id` order by default; `sort_desc` orders descending with `_id` as tie-breaker;
   `search_by_name` orders by field length then `_id`. Retain the single-store handling of
   missing/null sort values and invalid arguments, verified by parity tests.

A plane failing in either pass is handled once by the availability helper. For an optional
plane, discard both its documents and candidates and recompute winners from successful planes;
never combine a failed plane's first-pass rows with another plane's second-pass matches.

These are ordinary reads, not a distributed snapshot; concurrently republished planes have the
same consistency limitation as other multi-call graph operations. The two-pass baseline favors
existing backend predicate behavior over a second query engine. Optimize only with evidence and
the same winner/filter/order/limit contract. For example, shared `employees/1:user_id=alice` and
tenant `employees/1:user_id=bob` must never return the shared document for `alice`. With scores
shared `A=100,B=90,C=80`, tenant `A=0,D=-1`, descending `limit=2` returns `B,C`, not `B,A`.

**External endpoint writes and traversal.** `create_edges` first validates the complete batch's
endpoint ids through the layered active-document view. An absent endpoint aborts before any
write. Determine which verified endpoints are absent from the writable plane (a collection it
does not own is non-local); these alone form `external_endpoint_ids`. With none, delegate the
ordinary `create_edges`. Otherwise require `isinstance(writer, ExternalEndpointEdgeStore)` and
call the capability once for the whole batch. An unsupported writer raises `NotImplementedError`
before mutation; unavailable endpoint owners follow the usual required/strict availability rule.
Local collection/storage errors are not mistaken for an externally owned endpoint.

`is_reachable` uses one BFS over `edges_incident` plus `get_document_by_id` for active endpoints,
even when one plane owns all edges. It validates direction/depth, supports inbound/outbound/any,
bounds hops by `max_depth`, and tracks visited ids to terminate cycles. An absent/inactive node
cannot bridge a path. This avoids delegating a foreign endpoint to SQLite's local-node CTE
(`sqlite_store.py:1102-1105`). Endpoint verification and insertion are not a cross-plane
transaction; a later deleted endpoint is treated as absent during traversal.

### Module 3: Catalog knowledge
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` (created by FEAT-1007)
- **Responsibility**: hydrate the knowledge a governed agent shows from plane references.
- **Depends on**: M4, FEAT-1007 M3
- **Interface Skeleton**:
  ```python
  # policy.py  (modifies; FEAT-1007)
  class PolicyCatalog:
      def __init__(self, documents, tenant_ctx, *, pages: PlanePageResolver | None = None) -> None: ...
      # knowledge(): hydrate referenced documents as one batch before reducing to
      # id/title/body/source. PlaneUnavailableError becomes PolicyGraphError. A returned
      # HydrationResult with degraded=True or any page_unavailable row also raises
      # PolicyGraphError, even for an optional page plane. Never discard degradation during
      # projection. OntologyAgent.ontology_process turns the error into state='tool_failed'
      # before any tool is materialized. With pages=None, retain FEAT-1007 behavior.
      # authorized() and groups() need no change: they read get_all_nodes through whatever
      # store the agent holds, so a federated store gives them layered policies, and the
      # strict policy collection makes that read fail closed. PrincipalResolver keeps its
      # existing query_documents calls: M5 also makes its configured collection strict.
  ```

### Module 4: Plane references
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/pages.py`, `mixin.py`
- **Responsibility**: fill graph documents whose entity declares a `plane_ref` property.
- **Depends on**: M1, M2 (`PlaneUnavailableError`)
- **Interface Skeleton**:
  ```python
  # pages.py  (new; every parrot.knowledge.wiki import is inside a function)
  class HydrationResult(BaseModel):
      """Hydrated rows and their availability outcome, consumed by both callers."""

      rows: list[dict[str, Any]]
      degraded: bool = False

  class PlanePageResolver:
      def __init__(self, ontology: MergedOntology, *, base_dir: Path) -> None:
          """Use the `kind in ('wiki', 'schema')` planes of `ontology.planes`, and build the map
          collection -> names of its entity's `plane_ref` properties.

          Relative `store`/`path`/`vault` values resolve against base_dir. Each `wiki` mapping
          is validated as WikiNamespaceConfig (verified: wiki/project.py:188); an invalid one
          raises ValueError here. Nothing is opened here.
          """

      async def hydrate(self, rows: list[dict[str, Any]]) -> HydrationResult:
          """Return copied rows with plane content and an explicit degradation flag.

          A row is considered when its `_id` ('<collection>/<key>') belongs to a collection
          with a `plane_ref` property, that property holds a str, and `body` is absent or
          empty. The value is split with split_namespaced_id (verified: wiki/context.py:55);
          a value with no plane part is an error.

          kind 'wiki': open once with open_namespace_store(..., read_only=True)
            (verified: wiki/federation.py:368).
          kind 'schema': open once with SchemaPlaneService.from_dir(path, read_only=True)
            (verified: wiki/schema/service.py:72) and use its PUBLIC .store (:85).

          Both kinds use one get_page(ref, include_body=True) path (wiki/store.py:940).
          Canonical schema page ids need no lookup or rendering. If get_page does not find
          a schema shorthand, call service.lookup(ref) solely to resolve its page_id, then
          get_page(page_id). An ambiguous list or missing page is an error. LookupResult
          has page_id but no title/body (schema/models.py:60); do not render it. The stored
          schema page already contains DDL, columns and relations (schema/render.py:142-160).
          Read title/body with row.get(); use summary when body is empty. Schema, procedure
          and ordinary wiki pages share this field projection and non-overwrite policy.

          Sets title and body, and source = the reference; never overwrites a non-empty
          field. Unknown plane name, missing page, or a failing required plane →
          PlaneUnavailableError. FileNotFoundError and StalePlaneError from the opener count
          as a failing plane. A failing optional plane leaves its content fields unchanged,
          adds page_unavailable=True and sets HydrationResult.degraded=True for the batch.
          A successful batch returns degraded=False. No input row is mutated.
          """

      async def close(self) -> None:
          """Close each opened backing store exactly once, including schema service.store."""

  # mixin.py  (modifies)
  class OntologyRAGMixin:  # verified: mixin.py:83
      _ont_pages: PlanePageResolver | None = None
      # _build_and_dispatch (verified: mixin.py:547): before hydration, snapshot whether the
      # graph read skipped any plane. Hydrate graph_result before EnrichedContext is built.
      # On PlaneUnavailableError, log it and use HydrationResult(rows=graph_result,
      # degraded=True); never turn a caught failure into an apparently healthy result.
      # Use result.rows for context and result.degraded for M5's cache decision. With no
      # resolver, use a healthy result over the existing rows, retaining legacy behavior.

  ```

### Module 5: Agent wiring
- **Path**: `packages/ai-parrot/src/parrot/bots/ontology.py` (created by FEAT-1007)
- **Responsibility**: build the federated store and the page resolver from the merged ontology.
- **Depends on**: M2, M4, FEAT-1007 M7
- **Interface Skeleton**:
  ```python
  # bots/ontology.py  (modifies OntologyAgent.configure and shutdown)
  #   configure(): derive strict_collections from merged.entities[governance.policy_entity]
  #     .collection plus merged.entities[governance.principal.entity].collection when a
  #     principal is configured. Reuse entity-to-collection lookup; no hardcoded names.
  #     When the merged ontology has graph planes, the store is
  #     create_ontology_graph_store("federated", planes=..., strict_collections=strict_collections,
  #     database_template=<the tenant manager's template>) and passing graph_options raises
  #     ValueError; with wiki or schema planes, a PlanePageResolver(merged, base_dir=ontology_dir)
  #     is set on _ont_pages and passed to PolicyCatalog(pages=...). With no planes, nothing changes.
  #   shutdown(): closes the resolver.
  # knowledge/ontology/mixin.py  (modifies _build_and_dispatch — cache write verified: mixin.py:655)
  #   one cache eligibility decision uses the graph degradation snapshot OR
  #   HydrationResult.degraded OR any result row's page_unavailable marker. Any true value
  #   suppresses cache.set, including a caught required-page failure, missing page or bad ref.
  #   A subsequent healthy turn may hydrate and cache normally; status never leaks between
  #   concurrent turns. The governed path remains uncached and rejects degradation in M3.
  ```

### Module 6: Documentation
- **Path**: `wiki/knowledge/ontology-knowledge-planes.md`
- **Responsibility**: the `planes` YAML reference, layering rules, availability rules, `plane_ref`
  properties, and the republish step: the owner publishes `ontology:invalidate:<tenant>` (one message
  per tenant for a shared plane), which `OntologyCache.subscribe_invalidation` consumes when the host
  application runs it. Include principal strictness, external-endpoint writer support, canonical
  schema-page reuse, optional-page behavior in governed turns and the two-pass read cost.
- **Depends on**: M2, M4, M5

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_plane_def_kind_field_rules` | M1 | each invalid graph/wiki field combination fails |
| `test_merge_planes_later_layer_adds_and_cannot_redeclare` | M1 | new name added; same name raises `OntologyMergeError` |
| `test_planes_survive_all_merge_entry_points` | M1 | `merge`, `merge_definitions`, `merge_with_overlay` |
| `test_shared_merge_preserves_provenance_and_overlay_guards` | M1 | common merge path retains names/paths, last-name rules, final validation, framework protection and empty-overlay equivalence, ignoring timestamp |
| `test_plane_ref_property_type` | M1 | accepted; rejected with no wiki or schema plane declared |
| `test_plane_def_has_no_backend_specific_field` | M1 | field set is exactly the one in §2 |
| `test_merge_rejects_two_writable_or_equal_precedence` | M1 | integrity errors |
| `test_merge_rejects_unknown_plane_reference` | M1 | pattern references; operations have no plane field |
| `test_ontology_without_planes_unchanged` | M1 | existing YAML parses as before |
| `test_get_document_prefers_higher_precedence` | M2 | first hit top-down |
| `test_get_all_nodes_shadows_by_id` | M2 | same `_id` returned once, from the upper plane |
| `test_filters_never_resurrect_shadowed_documents` | M2 | parameterize equality, extra filters and name matching: lower matches, replacement does not; lower document is absent |
| `test_limit_applies_after_merge` | M2 | `find_by_field` / `search_by_name` / `query_documents` |
| `test_sort_changing_shadow_preserves_global_top_n` | M2 | shared scores A=100/B=90/C=80, tenant A=0/D=-1; descending limit=2 yields B,C; name-length ranking likewise uses all candidates |
| `test_federated_predicates_match_single_store` | M2 | one-plane parity for equality/null/JSON values, literal percent/underscore and case handling, missing sort values, ties and invalid field/limit inputs |
| `test_optional_failure_in_second_pass_recomputes_winners` | M2 | discard failed plane's first-pass rows too; strict failure raises; successful planes remain eligible |
| `test_edges_union_dedup` | M2 | union across planes without duplicates |
| `test_is_reachable_across_planes` | M2 | path whose edges live in two planes |
| `test_reachability_with_one_edge_owner_and_foreign_node` | M2 | all edges in writable plane, a node only in shared; inbound/outbound/any, depth bounds, cycles and missing/inactive nodes |
| `test_execute_pattern_first_non_empty_and_explicit_plane` | M2 | both selection rules |
| `test_plane_tenant_mapping` | M2 | shared plane queried with its literal tenant; database name from the template, never the caller's |
| `test_options_env_resolved_and_missing_raises` | M2 | environment indirection |
| `test_mixed_dialects_rejected` | M2 | constructor raises |
| `test_required_plane_failure_raises` | M2 | `PlaneUnavailableError` |
| `test_optional_plane_failure_is_skipped` | M2 | result from the rest; `last_skipped` filled |
| `test_strict_collection_failure_always_raises` | M2 | optional plane, strict collection |
| `test_strict_point_read_checks_every_owner` | M2 | upper hit does not hide another owner's failure |
| `test_nested_reads_accumulate_task_local_skips` | M2 | BFS nested reads retain earlier skip notes; concurrent top-level reads do not share them |
| `test_writes_go_to_writable_plane_only` | M2 | routing, and `PlaneReadOnlyError` without one or outside `collections` |
| `test_external_edge_capability_is_opt_in` | M2 | all-local writes use existing method; unsupported writer with foreign endpoint raises before mutation |
| `test_external_edge_batch_reuses_atomic_writer` | M2 | default SQLite create_edges still rejects absent local endpoints; explicit verified external ids allow only those exceptions; dedup/counts/rollback preserved |
| `test_missing_external_endpoint_aborts_batch` | M2 | one missing endpoint prevents the entire batch from reaching the writer; no placeholder node is created |
| `test_catalog_knowledge_is_hydrated` | M3 | knowledge body filled from a plane reference |
| `test_hydrate_fills_title_body_source` | M4 | page content copied; non-empty fields kept; input not mutated |
| `test_hydrate_only_declared_plane_ref_properties` | M4 | a `page` key on an entity without the property is ignored |
| `test_hydrate_from_schema_plane` | M4 | table reference filled from a schema plane built in `tmp_path` |
| `test_schema_hydration_reuses_stored_page` | M4 | title/body exactly match stored page including DDL/columns/relations; canonical id never calls lookup; shorthand resolves page_id then reads same page; ambiguous shorthand raises |
| `test_hydrate_from_procedure_plane` | M4 | procedure page read through a `wiki` plane |
| `test_hydrate_unknown_plane_or_missing_page_raises` | M4 | `PlaneUnavailableError` |
| `test_hydrate_optional_plane_marks_unavailable` | M4 | `HydrationResult.degraded=True` and `page_unavailable=True`; healthy batch has degraded=False |
| `test_catalog_knowledge_fails_closed_on_missing_page` | M3 | `PolicyGraphError` |
| `test_catalog_rejects_optional_hydration_degradation` | M3 | optional plane outage is rejected before projection; no marker is lost |
| `test_resolver_closes_each_backing_store_once` | M4 | wiki and schema handles share lifecycle handling |
| `test_agent_builds_federation_from_planes` | M5 | federated store and resolver wired; `graph_options` rejected |
| `test_agent_derives_strict_principal_collection` | M5 | custom policy/principal collection names resolved from entities; no principal configured adds no extra collection |
| `test_degraded_read_is_not_cached` | M5 | skipped plane or unavailable page → no cache write |
| `test_caught_hydration_error_is_not_cached` | M5 | required outage, unknown reference or missing page with a healthy graph: caught error sets degraded outcome and prevents cache.set; next healthy turn may cache |
| `test_hydration_status_is_turn_local` | M5 | concurrent healthy/degraded turns do not suppress or enable each other's cache writes |

### Integration Tests
| Test | Description |
|---|---|
| `test_two_sqlite_planes_layered` | shared + tenant SQLite planes: a tenant policy with the same `policy_id` replaces the shared one; shared knowledge still readable |
| `test_tenant_plane_down_denies_governed_turn` | the turn ends `tool_failed` and grants no tool, never under the shared policy |
| `test_principal_plane_down_denies_governed_turn` | policies available, optional tenant principal plane unavailable: no fallback to shared entity binding and no self-service tool granted; authenticated session roles remain unchanged |
| `test_knowledge_from_wiki_plane` | policy knowledge hydrated from a SQLite wiki plane built in `tmp_path` |
| `test_optional_page_plane_down_denies_governed_turn` | unavailable optional knowledge page produces `tool_failed` before tool materialization |
| `test_required_page_recovers_without_incomplete_cache` | ungoverned healthy graph + required page outage; after recovery next read hydrates, with no incomplete cached context |
| `test_seed_into_writable_plane` | `GraphSeedLoader` through the federation writes only the writable plane |
| `test_write_and_traverse_foreign_endpoint` | real SQLite shared + tenant stores; endpoint exists only in shared, edge only in tenant; write and reachability succeed without copied vertices |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py
- packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py
- packages/ai-parrot/tests/knowledge/ontology/test_plane_pages.py
- packages/ai-parrot/tests/knowledge/ontology/test_planes_integration.py
- packages/ai-parrot/tests/knowledge/ontology/test_contracts.py
- packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py
- packages/ai-parrot/tests/knowledge/ontology/test_merger_overlay.py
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
- [ ] AC6: filtering applies to winning documents only; a non-matching replacement never exposes the lower version. Ordering and limit apply globally, including sort-changing shadows; no per-plane top-N shortcut loses candidates.
- [ ] AC7: reachability holds across a path whose edges live in different planes.
- [ ] AC8: `execute_pattern` never mixes rows from two planes.
- [ ] AC9: each plane is queried with its own tenant id, and with a database name derived from that tenant when a template is given.
- [ ] AC10: a failing required plane raises; a failing optional plane is skipped, logged with its owner and listed in `last_skipped`.
- [ ] AC11: a read of a strict collection raises when any owning plane fails, required or not, including point reads with an earlier hit; nested reads retain every skip of their top-level read without cross-task leakage.
- [ ] AC12: every write reaches only the writable plane; without one, or outside its collections, it raises.
- [ ] AC13: a governed agent over a federated store sees a tenant policy in place of the shared policy with the same `policy_id`, with no change to `PolicyCatalog.authorized`.
- [ ] AC14: a graph document whose entity declares a `plane_ref` property, with a reference and no body, is returned with the page's title and body; a document of an entity without that property is returned unchanged.
- [ ] AC15: hydration never overwrites a non-empty field and never mutates its input.
- [ ] AC16: a governed turn whose knowledge page cannot be read ends `tool_failed` and grants no tool, including optional-plane outages returned as a degraded hydration result; the outcome is checked before field projection and tool materialization.
- [ ] AC17: wiki and schema planes are opened read-only.
- [ ] AC18: with no `planes` declared, `OntologyAgent` builds the same single store as before this spec.
- [ ] AC19: with a tenant plane down, no tool is granted under a shared-plane policy.
- [ ] AC20: documentation page declared in §10 exists under `wiki/` (`parrot sdd techwiki check`).
- [ ] AC21: `ruff check` passes on every touched file; `federated_store.py` and `pages.py` import no concrete backend module at import time.
- [ ] AC22: a `plane_ref` resolves against a page plane, a procedure plane and a schema plane.
- [ ] AC23: a read that skipped a plane or left a page unavailable is not written to `OntologyCache`, including caught required-page/missing-reference errors; a subsequent healthy turn hydrates and may cache, independently of other concurrent turns.
- [ ] AC24: every test of this spec runs on the `sqlite` backend; no source or test file created by this spec names ArangoDB.
- [ ] AC25: a real two-plane SQLite federation writes an edge with a foreign-only endpoint without copying vertices; absent endpoints or unsupported writer capabilities fail before mutation. Ordinary SQLite create_edges still enforces local endpoints, and both entry points share atomic insertion/deduplication behavior.
- [ ] AC26: federated reachability resolves active nodes across planes even with one edge owner and preserves direction, depth and cycle behavior; absent/inactive endpoints do not bridge paths.
- [ ] AC27: strict collections are derived from configured policy and principal entities; an optional principal-owning plane outage cannot restore a shared entity binding and grants no governed tool. Authenticated session roles remain unchanged, as required by FEAT-1007 v0.7.
- [ ] AC28: schema hydration reuses the stored title/body through the common get_page path; canonical ids need no lookup, shorthand resolution retains page_id behavior, and no new schema renderer is introduced.
- [ ] AC29: the three merger entry points share layer application/finalization while preserving provenance, ordering, final validation, framework overlay protection and no-plane behavior.
- [ ] No signature of `GraphDocumentStore`, `OntologyTraversalStore`, or a FEAT-1007 constructor changes other than the optional `pages` keyword.
- [ ] `ExternalEndpointEdgeStore` is a separate opt-in capability; existing backends need not implement it for local-edge writes. `HydrationResult` is new in this feature and has no legacy caller to migrate.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

Verified against `origin/dev` at `4c580fc5a6`. Paths are relative to
`packages/ai-parrot/src/parrot/` unless they start with `packages/` or `wiki/`.
FEAT-1007 symbols are specified in `sdd/specs/declarative-ontology-agent.spec.md` and do not exist yet.
Integration has been aligned with its concurrent v0.7 revision: principal resolution binds the
graph entity but preserves authenticated session identity/roles; core aliases are rejected.
The v0.4 review additionally verified SQLite endpoint checks/queries, merger orchestration,
schema `store` / rendered pages and the cache write against checkout `502d7e6136`. New capability
and result-model signatures below are proposed by this feature, not claimed as existing imports.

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
    async def create_edges(...)                       # :863 — local endpoint checks at :907-915;
                                                       # batch transaction/dedup/rollback reused by M2
    async def is_reachable(...)                       # :1050 — CTE requires local active nodes;
                                                       # federation uses its own shared BFS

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
    @property
    def store(self) -> SchemaStore                                      # :85 — public backing page reader
    async def lookup(self, ref: str, *, annotation_store: Optional[BaseWikiStore] = None) -> LookupResult | list[str]  # :247

# knowledge/wiki/schema/models.py — :60; no title/body fields
class LookupResult(BaseModel):
    page_id: str
    # also: frontmatter, ddl, columns, relations, annotations, age_days, stale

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
| `PlanePageResolver` | schema plane | `SchemaPlaneService.from_dir(..., read_only=True).store.get_page`; lookup only resolves shorthand page_id | `knowledge/wiki/schema/service.py:72`, `:85`, `:247`; `schema/render.py:142-160` |
| `FederatedGraphStore.create_edges` | optional external-endpoint writer | `ExternalEndpointEdgeStore.create_edges_with_external_endpoints`; one existing transaction beneath both SQLite APIs | new capability M2; local checks verified `sqlite_store.py:907-915` |
| `FederatedGraphStore` | `options_env` | `resolve_setting` | `knowledge/wiki/project.py:883` |
| `OntologyRAGMixin._ont_pages` | `_build_and_dispatch` | `HydrationResult` before `EnrichedContext`; caught failure explicitly degraded; single cache guard | `knowledge/ontology/mixin.py:547`, `:655` |
| `PolicyCatalog(pages=…)` | FEAT-1007 `PolicyCatalog.knowledge` | reject degraded hydration before document projection | FEAT-1007 spec, Module 3 |
| derived strict collections | FEAT-1007 `PrincipalResolver.resolve` | existing query_documents calls receive strict availability through the federation | FEAT-1007 spec, Module 2 |

### Does NOT Exist (Anti-Hallucination)
- ~~`PlaneDef`~~, ~~`OntologyDefinition.planes`~~, ~~`TraversalPattern.plane`~~ — created by M1
- ~~`parrot.knowledge.ontology.federated_store`~~ / ~~`FederatedGraphStore`~~ — created by M2
- ~~`parrot.knowledge.ontology.pages`~~ / ~~`PlanePageResolver`~~ — created by M4
- ~~`HydrationResult`~~ — created in `pages.py` by M4; both callers consume its availability outcome
- ~~`ExternalEndpointEdgeStore`~~ / ~~`create_edges_with_external_endpoints`~~ — opt-in capability created by M2 in `contracts.py`, implemented by SQLite; not a new method on either existing store ABC
- ~~a `"federated"` ontology backend~~ — `create_ontology_graph_store` knows only registered names, `sqlite` and `arangodb`
- ~~a Postgres ontology graph backend~~ — no `register_ontology_backend(` call exists in non-test code; Postgres exists only for wiki planes and for the vocabulary store
- ~~a relation between `FederatedGraphStore` and the vocabulary `OntologyStore` Protocol~~ (`knowledge/ontology/vocabulary/contracts.py`, FEAT-824) — different contract, different registry
- ~~a `plane_ref` value in `PropertyDef.type`~~ — created by M1
- ~~a `from_dir` on `ProcedurePlane`~~ — its constructor takes the plane directory; this spec reads that plane as a `wiki` plane instead
- ~~a caller of `OntologyCache.subscribe_invalidation` in non-test code~~ — none found; the host application must start it
- ~~a `plane` or `namespace` argument on any store contract method~~ — none; this spec adds none
- ~~`TenantContext.plane`~~ — the context carries no plane
- ~~`parrot.knowledge.ontology.policy` / `PolicyCatalog` / `OperationDef` / `parrot.bots.ontology`~~ on `origin/dev` — specified by FEAT-1007 (current reviewed revision 0.7), not merged
- ~~`OperationDef.plane`~~, ~~`PolicyCatalog.resolve`~~, ~~a traversal pattern per policy~~ — dropped from FEAT-1007 in its version 0.5
- ~~a drop-tenant or close method on the store contracts~~ — stores open a connection per call
- `get_page` key parity for `wiki/arango_store.py`, `wiki/file_store.py`, `wiki/remote_cli.py` and `wiki/execution.py` is (unverified — read fields with `row.get`)
- `LookupResult.page_id` is verified at `knowledge/wiki/schema/models.py:60-63`; it has no title/body. Reuse the backing store page instead of adding a renderer.

### Edit Sites (Blueprint Anchors)

Verified against: `4c580fc5a6`
Additional v0.4 anchors verified against: `502d7e6136`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class PropertyDef(BaseModel):` | `schema.py:18` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class TraversalPattern(BaseModel):` | `schema.py:261` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class OntologyDefinition(BaseModel):` | `schema.py:421` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py` | MODIFY | `class MergedOntology(BaseModel):` | `schema.py:454` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def _merge_search_views(` | `merger.py:403` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def merge(self, yaml_paths: list[Path]) -> MergedOntology:` | `merger.py:54`; shared orchestration also replaces blocks in merge_definitions / merge_with_overlay | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py` | MODIFY | `    def _validate_integrity(self, merged: MergedOntology) -> None:` | `merger.py:419` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | MODIFY | `    if backend == "sqlite":` | `contracts.py:206` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | MODIFY | `class OntologyTraversalStore(ABC):` | `contracts.py:111`; add separate ExternalEndpointEdgeStore next to existing ABCs | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` | MODIFY | `class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):` | `sqlite_store.py:183`; add optional capability | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` | MODIFY | `    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:` | `sqlite_store.py:863`; extract one shared transaction | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py` | MODIFY | `    async def _build_and_dispatch(` | `mixin.py:547` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/ontology/federated_store.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/pages.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` | MODIFY | (created by FEAT-1007 — unverified, check before use) | — | — |
| `packages/ai-parrot/src/parrot/bots/ontology.py` | MODIFY | (created by FEAT-1007 — unverified, check before use) | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_plane_schema.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_federated_store.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_plane_pages.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_planes_integration.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py` | MODIFY | `async def test_edges_and_reachability(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:` | `test_sqlite_store.py:148`; atomicity tests at :210 | 1 |
| `packages/ai-parrot/tests/knowledge/ontology/test_contracts.py` | MODIFY | `def test_dynamic_query_defaults_and_custom_backend_registry() -> None:` | `test_contracts.py:37`; add opt-in capability/registry assertions | 1 |
| `packages/ai-parrot/tests/knowledge/ontology/test_merger_overlay.py` | MODIFY | `class TestMergeWithOverlayFrameworkGuard:` | `test_merger_overlay.py:121`; empty-overlay tests at :60 | 1 |
| `packages/ai-parrot/tests/knowledge/test_ontology_merger.py` | MODIFY | `class TestMergedOntologyMetadata:` | `test_ontology_merger.py:327`; provenance regression | 1 |
| `packages/ai-parrot/tests/knowledge/ontology/test_policy_catalog.py` | MODIFY | (created by FEAT-1007 — unverified, check before use) | — | — |
| `packages/ai-parrot/tests/bots/test_ontology_agent.py` | MODIFY | (created by FEAT-1007 — unverified, check before use) | — | — |
| `wiki/knowledge/ontology-knowledge-planes.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Reuse the read-only foreign-plane, single-writer and task-local skip patterns of `FederatedWikiStore` (`knowledge/wiki/federation.py:632`). Do not subclass it: graph `_id` shadowing differs from namespace-qualified wiki identity, and governance reads fail closed. Reuse its opening/id/config helpers where applicable, not its writable-local-plane requirement.
- Lazy backend import in `create_ontology_graph_store`, as for `sqlite` and `arangodb`.
- Concurrent fan-out with `asyncio.gather(..., return_exceptions=True)`, then apply the availability rule per plane.
- `schema.py` stays free of `parrot.knowledge.wiki` imports; `PlaneDef.wiki` is a mapping validated in `pages.py`. `federated_store.py` and `pages.py` import wiki helpers inside functions, as `vocabulary/settings.py` does for `resolve_setting`.
- Whole-item shadowing by name, as `SkillView.compose` does for per-tenant skills (FEAT-707).
- An environment-dependent value is stored as the NAME of a variable (`options_env`), as `credentials_env` and `dsn_env` do.
- The `"federated"` backend is a built-in branch, not a `register_ontology_backend` call: a registration needs an import side effect to run, and a registered name is consulted before the built-ins.
- `self.logger`; a skip logs the plane name and owner, never document contents.
- One private graph selection/availability path, one existing SQLite insertion transaction, one page projection for wiki/procedure/schema, and one merger orchestration path. Add neither a generic federation framework nor a schema renderer.
- `HydrationResult` is the explicit availability outcome shared by the two consumers. Governed reads reject degradation before projection; ungoverned reads retain it through the cache decision, including caught exceptions.

### Known Risks / Gotchas
- **Fail-open by shadowing.** The agent derives strict policy and principal collections from governance entity declarations. An outage must not restore a lower policy or principal binding. Session roles remain authoritative under FEAT-1007 v0.7. Any additional graph authorization input must join this derived set; strict point reads check every owner too.
- **Override by `policy_id`.** Layers merge by `_id`. A tenant policy replaces a shared one only when it reuses its `policy_id`; a different `policy_id` for the same operation makes FEAT-1007's catalog raise on the duplicate operation, which denies it.
- **Predicates and limits.** Filtering/truncating before resolving identity can expose a shadowed document or omit the true global top-N. Use M2's complete winner map and backend predicate reuse; the final requested limit is applied only once. The additional read cost is explicit, never a reason to return an incorrect page.
- **Cross-plane endpoints.** The current SQLite writer rejects missing local endpoints and its native traversal checks local nodes. M2 adds an opt-in external-endpoint writer over the existing transaction and uses one federated BFS, even with one edge owner. Local validation remains the default; no placeholder documents or silent unsupported-backend fallback.
- **One dialect.** `edges_incident` matches on `_from` / `_to` with a full `_id` in the SQLite store and on other fields in the ArangoDB store, and `TraversalPattern.query_templates` is keyed by dialect. A federation over mixed dialects would need id translation and one template per dialect; the constructor rejects it.
- **Backend replacement.** When the server-side store lands (FEAT-824 D-P3), it must honour the tenant mapping of §2: the plane's tenant decides the physical location. FEAT-824 G1-12 (no cross-tenant read) isolates each connection inside its own namespace/database; a shared plane is read through its own literal tenant id and its own context, so no connection reads outside its namespace and G1-12 holds (§8 Q6). That store must therefore let one agent hold a context per plane tenant (its own plus `shared`), with each plane's credentials supplied through `options_env`.
- **Ontology cache.** `OntologyCache` keys carry no plane component. A republished plane is seen after the owner publishes `ontology:invalidate:<tenant>` or the entry expires; a shared plane needs one message per tenant. M5 combines the graph skip snapshot with explicit hydration degradation, including caught required-page/missing-reference failures. The governed path of FEAT-1007 does not use the cache.
- **Tenant loosening a base policy.** Allowed by decision: a tenant plane that reuses a `policy_id` replaces the base policy, including with a wider one. The plane owner is trusted; there is no lock in this spec.
- **Schema plane surface.** Reuse `SchemaPlaneService.from_dir(..., read_only=True).store.get_page` and the existing rendered page. Use `lookup` only for shorthand normalization; `LookupResult` is not a page and has no title/body. Re-verify these public seams at task time.
- **Request-local skips.** `last_skipped` must not leak between concurrent requests on a shared agent instance; hold it in a `ContextVar`, as `FederatedWikiStore` does for its own.
- **Paths in `options`.** They are passed to the backend as written; relative paths resolve against the process working directory, which `import parrot` may change. Use absolute paths in graph plane options.

### External Dependencies

None.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | complete collection winner map plus backend predicate pass | favors existing predicate semantics and correct global limits for small ontology collections; no distributed snapshot | profiling warrants a paginated/candidate-validation optimization with identical semantics |
| M2 | cross-plane `is_reachable` walks `edges_incident` one node at a time | fine for the management-chain depths used today (`max_depth` ≤ ~10) | a traversal over multi-plane edge collections shows up in profiling |
| M4 | one plane read per referenced row, no batching | fine for the 1–3 knowledge rows of a governed operation | the non-governed path returns tens of page-referencing rows |

---

## Decisions

```yaml
schema_version: 1
document_id: ontology-knowledge-planes
entries:
  - id: planes-layer-by-owner
    statement: Ontology graph planes compose as owner layers in which a node is identified by its _id in every plane and the higher-precedence plane replaces the lower one whole before filtering, global ordering and the final limit.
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
    statement: A read of a governance collection, including configured policy and principal collections, fails when any owner is unavailable; governed knowledge hydration also rejects unavailable pages even when their plane is optional.
    relation: requires
    about: [bots, auth]
    targets: ["sym:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py#OntologyRAGMixin"]
    contradicts: []
    supersedes: []
    rationale: "Skipping an upper plane can restore an obsolete policy or principal binding. Session roles remain authoritative. A governed turn must also reject incomplete knowledge before granting tools."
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
  - id: external-endpoints-use-opt-in-writer
    statement: Cross-plane edge writes validate endpoints through the federation and use a separate opt-in backend capability; ordinary local writes retain endpoint validation and both SQLite entry points share one atomic writer.
    relation: requires
    about: [bots]
    targets: ["file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py", "file:packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py"]
    contradicts: []
    supersedes: []
    rationale: "The existing SQLite writer rejects foreign-only endpoints. A narrow capability preserves cross-plane edges without copied vertices or a second persistence implementation."
    rejected_alternatives:
      - "Disable endpoint validation globally"
      - "Copy shared vertices into the writable plane"
  - id: reuse-stored-pages-and-hydration-outcome
    statement: Wiki, procedure and schema references reuse the existing stored page title and body; both consumers use one explicit hydration outcome to deny governed tools or suppress ungoverned caching when content is unavailable.
    relation: constrains
    about: [bots]
    targets: ["file:packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py", "file:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py"]
    contradicts: []
    supersedes: []
    rationale: "Schema pages are already rendered. A shared outcome prevents optional failures and caught exceptions from being lost during projection or cache decisions."
    rejected_alternatives:
      - "Render a second schema body from LookupResult"
      - "Infer successful hydration solely from the absence of an exception"
```

## Consequences

<!-- decision-audit: input_digest=sha256:e7454344d843b303abeb0c81db77f390a2975a8bcb5b7ddd38d13d7dc70c8824 evaluation_digest=sha256:220198ad4e81b987ab10c4faaf1d56051d39bf43c14969f3f992a881a8ecf3aa rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:ontology-knowledge-planes#plane-references-are-typed-properties@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#PropertyDef; message: sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#PropertyDef impacts 33 dependent(s): sym:packages/ai-parrot/tests/knowledge/fixtures/concept_authority/conftest.py#_make_commissions_ontology, sym:packages/ai-parrot/tests/knowledge/fixtures/concept_authority/conftest.py#acme_ontology, sym:packages/ai-parrot/tests/knowledge/test_concept_authority_e2e.py#_make_commissions_ontology, sym:packages/ai-parrot/tests/knowledge/test_concept_authority_e2e.py#acme_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#_make_authority_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#_make_standard_ontology, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#authority_tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_degradation_chain.py#standard_tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_ambiguous_name_returns_clarification, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_auth_required_deep_link, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_cache_isolates_targets, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_denied_cross_department, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#TestE2ETeamWorkInProgress.test_happy_path_returns_ok_with_tool_result, sym:packages/ai-parrot/tests/knowledge/test_entity_extraction_e2e.py#_make_ontology, sym:packages/ai-parrot/tests/knowledge/test_entity_resolver.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_graph_store.py#tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_ontology_intent.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_ambiguity_returns_ambiguous_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_auth_required_returns_auth_required_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_cache_key_includes_resolved_entities, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_denied_returns_denied_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_entity_not_found_returns_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_happy_path_with_tool_dispatch, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#TestOntologyProcessStates.test_render_error_returns_render_error_envelope, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#_make_ontology_with_entity_extraction, sym:packages/ai-parrot/tests/knowledge/test_ontology_mixin.py#ontology, sym:packages/ai-parrot/tests/knowledge/test_ontology_refresh.py#tenant_ctx, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestEntityDef.test_basic, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestMergedOntology.merged, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_defaults, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_rejects_extra_fields, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_rejects_unknown_type, sym:packages/ai-parrot/tests/knowledge/test_ontology_schema.py#TestPropertyDef.test_valid_types
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:ontology-knowledge-planes#graph-planes-backend-neutral-sqlite-first@1, adr:spec:ontology-knowledge-planes#planes-layer-by-owner@1; scope: file:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py; message: adr:spec:ontology-knowledge-planes#graph-planes-backend-neutral-sqlite-first and adr:spec:ontology-knowledge-planes#planes-layer-by-owner share targets and about without an explicit link

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: federation, knowledge-planes, multi-tenant, ontology
- Targets resolved: 6/6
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
    "targets_resolved": 6,
    "targets_total": 6,
    "unmapped_tags": [
      "federation",
      "knowledge-planes",
      "multi-tenant",
      "ontology"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:220198ad4e81b987ab10c4faaf1d56051d39bf43c14969f3f992a881a8ecf3aa",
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
  "input_digest": "sha256:e7454344d843b303abeb0c81db77f390a2975a8bcb5b7ddd38d13d7dc70c8824",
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
    "structural_revision": "sha256:9b4d0794afc4ac9e225df4925e031a2520316f21cae304f15ed81cee116bf041",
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
- [x] Review corrections — *Accepted by Jesus Lara, 2026-12-10*: apply all five findings and reuse recommendations to the spec. v0.4 defines winner-before-filter semantics, opt-in external endpoints and federated BFS, strict principal availability, explicit hydration outcomes, stored schema-page reuse and common merger orchestration. Runtime verification remains pending implementation.
- [x] Schema and procedure planes — *Resolved by Jesus Lara, 2026-12-10*: in scope. The procedure plane is read as a `wiki` plane; the schema plane has its own kind.
- [x] Backend of graph planes — *Resolved by Jesus Lara, 2026-12-10*: nothing against ArangoDB; `sqlite` now, since the feature under test is the federation logic and the SurrealDB store has no spec.
- [x] Q5: Should a base policy be lockable against tenant shadowing (a `global_only`-style flag)? — **Deferred by Jesus Lara, 2026-12-10 — non-blocking follow-up:** no lock in FEAT-1008. The §1 Non-Goal stands: a tenant plane that reuses a `policy_id` replaces the base policy, and the plane owner is trusted (§7 "Tenant loosening a base policy"). Reopen as its own feature, modelled on `global_only` in skills (FEAT-707), when a base policy appears that no tenant may relax. — *Owner: Jesus Lara*
- [x] Q6: Does FEAT-824 G1-12 ("no cross-tenant read") allow a shared plane read through its own tenant id? — *Resolved by Jesus Lara, 2026-12-10*: yes. G1-12 isolates each connection inside its own namespace/database; the spike check (`scripts/spikes/surrealdb_g1/checks/graph.py`, G1-12) proves that a connection opened for tenant B cannot read tenant A's data. A shared plane is a namespace of its own, opened with its own literal tenant id and context (§2, AC9), so no connection reads outside its namespace. Obligation for the future server-side store: allow one agent to hold a context per plane tenant, with each plane's credentials supplied through `options_env` (§7 "Backend replacement").

---

## 9. Design Research Cross-Check

The initial design-research run was skipped (no accepted exploration document); v0.2 applied
`sdd/proposals/ontology-knowledge-planes.proposal.md`. On 2026-12-10, the Codex review checked the
draft against source at `502d7e6136` and used an independent read-only reviewer. The reviewer
confirmed findings 1, 2, 3 and 5 plus the schema-page and merger recommendations; finding 4 was
verified directly against FEAT-1007's principal contract. The user accepted all changes for v0.4.
This is design evidence, not a passing implementation test run; the spec itself was approved in v0.5.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | Resolve shadowing before filtering/order/limit (major; `issue:57d403ddd303`) | CONFIRM | backend predicates can otherwise return a replaced document and per-plane limits lose global winners | M2 shared selection path, AC6, predicate/ranking regressions |
| 2 | Support foreign-only edge endpoints explicitly (major; `issue:d18ff5f6a345`) | CONFIRM | SQLite checks local endpoints and its native traversal checks local nodes | M2 opt-in writer/shared transaction/BFS, edit sites, AC25–AC26 |
| 3 | Reject optional page failures in governed turns (major; `issue:c8537d795c17`) | CONFIRM | a marker can otherwise disappear during projection | M3/M4 HydrationResult, AC16, governed optional-outage regression |
| 4 | Include principal collections in strict availability (major; `issue:fb54f099bb4b`) | CONFIRM | graph principal binding participates in self-service authorization; updated for FEAT-1007 v0.7, where session roles stay authoritative and core aliases are removed | M5 derived strict collections, AC27, principal-outage regression |
| 5 | Preserve caught hydration failures through cache eligibility (major; `issue:5c7ff2aa9065`) | CONFIRM | required-page exceptions otherwise leave unmarked rows cacheable | M4/M5 shared outcome, AC23, outage/recovery regression |
| 6 | Reuse stored schema pages (simplification) | CONFIRM | public service.store already returns rendered title/body; LookupResult does not | M4 shared get_page path, AC28 |
| 7 | Consolidate merger orchestration (simplification) | CONFIRM | three entry points repeat accumulation and construction | M1 shared private path, AC29, provenance/guard regressions |
| 8 | Keep graph and wiki federation separate while reusing helpers (architecture) | CONFIRM | graph shadow identities and wiki namespace identities differ | M2 and §7 patterns; existing factories/openers retained |

Summary: **8** confirmed and addressed in the specification · **0** rejected · **0** escalated.
All five ledger entries describe draft-design defects; their implementation regressions remain
explicit requirements in §4 and unchecked acceptance criteria in §5.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/ontology-knowledge-planes.md` — create: `planes` YAML reference, winner/filter/order/limit behavior, tenant mapping, strict policy/principal availability, opt-in external-edge support and BFS, shared page hydration and degradation, publication/cache invalidation, and the two-pass read cost.
- **API modules**:
  - `parrot.knowledge.ontology.federated_store`
  - `parrot.knowledge.ontology.pages`
  - `parrot.knowledge.ontology.contracts`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (imports `PlaneDef`; reads `TraversalPattern.plane`)
  - M3 → M4 (calls `PlanePageResolver.hydrate`)
  - M4 → M1, M2 (imports `PlaneDef` and the shared `PlaneUnavailableError`)
  - M5 → M2, M4
  - M6 → M2, M4, M5
  - M4 follows M2; the shared exception is defined in `federated_store.py`.
- **Shared files**: `knowledge/ontology/policy.py` belongs to M3; `mixin.py` is modified by M4 and M5 (serialized). `schema.py`, `merger.py` and merge regression tests belong to M1; `contracts.py`, `sqlite_store.py` and backend capability regressions belong to M2. `pages.py` and `HydrationResult` belong to M4. M5 consumes that result and derives strict collections; it does not add another resolver or principal-query implementation.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: FEAT-1007 (`declarative-ontology-agent`) must be merged first: M3 and M5 modify files it creates, and M1 modifies `schema.py` / `merger.py` at the same sites.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.5 | 2026-12-10 | Jesus Lara / Claude | Open questions closed: Q5 deferred as a non-blocking follow-up (no base-policy lock); Q6 resolved (G1-12 compatible with a shared plane read through its own tenant id; server-store obligation added to §7). Spec approved |
| 0.4 | 2026-12-10 | Jesus Lara / Codex | Applied all five review findings and reuse recommendations: correct layered filtering/top-N, opt-in external endpoint writes over shared SQLite transaction and federated BFS, principal fail-closed reads, explicit hydration/cache outcomes, stored schema pages and common merger orchestration; aligned contracts, scope, tests, AC25–AC29 and dependency graph |
| 0.1 | 2026-12-10 | Jesus Lara / Claude | Initial draft |
| 0.3 | 2026-12-10 | Jesus Lara / Claude | Aligned with FEAT-1007 version 0.5 (guarded tools per turn): operation-level plane selection removed; M3 becomes catalog knowledge hydration |
| 0.2 | 2026-12-10 | Jesus Lara / Claude | Reuse research applied (proposal A1–A12): typed `plane_ref` property, schema and procedure planes, plane names locked across layers, tenant-derived location, `options_env`, single dialect on `sqlite`, no ArangoDB-specific field, degraded reads not cached, store renamed `FederatedGraphStore` |
