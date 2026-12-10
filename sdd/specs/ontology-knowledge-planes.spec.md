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
el mismo SQLite, Postgres o Arango, así que:

- quien mantiene el conocimiento de un dominio necesita acceso de escritura al store de todos;
- un tenant no puede añadir o ajustar conocimiento sin copiar el grafo base;
- el conocimiento que ya existe como plano construido de wikitoolkit (`wiki.db`, el plano de
  esquema de FEAT-600, el plano de procedimientos de FEAT-891, planos de otros repositorios)
  no es alcanzable desde el grafo: hay que duplicarlo como texto dentro de nodos.

Se quiere que el conocimiento se distribuya por dueño — un plano base compartido y planos propios
de cada equipo o tenant, superpuestos como capas — y que cada dueño construya y publique el suyo
por separado.

Este spec es hermano de FEAT-1007 (`declarative-ontology-agent`), que reservó
`OperationDef.plane` sin efecto y dejó abierta su §8 Q5.

### Goals

- G1: Los planos de un agente se declaran en el YAML de la ontología, y cada capa YAML
  (base, dominio, cliente) puede añadir los suyos.
- G2: Un store federado compone varios stores ontológicos como capas por dueño: el plano de mayor
  precedencia tapa al inferior documento a documento. Cumple `GraphDocumentStore` y
  `OntologyTraversalStore` sin cambiar sus firmas.
- G3: Un patrón de traversal o una operación gobernada puede fijar el plano del que lee.
- G4: Un documento del grafo puede apuntar a una página de un plano wikitoolkit y recibir su
  contenido al leerse.
- G5: Un plano no disponible nunca relaja el gobierno: las lecturas de policies fallan cerradas.
- G6: Las escrituras van a un único plano declarado como escribible; los demás son de solo lectura.
- G7: Un agente sin planos declarados se comporta exactamente como hoy.

### Non-Goals (explicitly out of scope)

- Unir datos de dos planos dentro de una misma consulta de patrón. Un patrón se ejecuta en un plano.
- Autorización por plano y por usuario. La autorización sigue siendo la de la policy (FEAT-1007);
  un plano es visible para un tenant cuando su capa YAML lo declara.
- Planos para el store vectorial (`pgvector_schema` sigue siendo uno por tenant).
- Herramientas para construir o publicar un plano; cada dueño usa su flujo actual.
- Deferred: ocultar desde un plano superior un documento del inferior (lápidas) — lo justificaría
  un tenant que necesite retirar conocimiento base, no solo sustituirlo.
- Deferred: escritura repartida entre planos — lo justificaría un segundo plano escribible por agente.
- Deferred: componer los planos wiki con `FederatedWikiStore` — exige un plano local escribible
  que un agente desplegado no tiene; lo justificaría necesitar búsqueda, no solo lectura por id.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:16a8772a6bb10a0860d3b171a3d0774e772a5540a17b1cdaffef22df3628be8a evaluation_digest=sha256:cf4c0122948f83a884bf3546a194bbe7a436fca7c24b8dc4d3ced2fcbe475d48 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

El YAML de la ontología gana una sección `planes`. Hay dos clases de plano:

- **`graph`**: un store ontológico (`sqlite`, `arangodb` o un backend registrado) que contiene
  documentos y aristas. Varios planos `graph` forman capas: `precedence` decide quién tapa a quién.
- **`wiki`**: un plano wikitoolkit ya construido, de solo lectura, direccionado con la misma
  declaración que un namespace (`WikiNamespaceConfig`).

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
| `is_reachable` | un solo dueño de la colección de aristas: se delega; varios: recorrido en anchura sobre `edges_incident` |
| `execute_pattern` | `pattern.plane` fijado: solo ese plano; si no: de mayor a menor precedencia, gana el primer resultado no vacío (no se mezclan filas) |
| `execute_query` | planos cuyo dialecto coincide con el de la consulta, misma regla que `execute_pattern` |
| escrituras | al único plano `writable`; sin él, `PlaneReadOnlyError` |

**Tenant por plano.** Cada plano declara con qué tenant se le pregunta (`tenant`, una plantilla
sobre el tenant de la petición; un plano compartido usa un literal como `shared`). El store
federado deriva el `TenantContext` de cada plano; los stores no cambian.

**Disponibilidad.** Un plano `required` (por defecto) que falla lanza `PlaneUnavailableError`. Uno
opcional se omite y queda anotado. Excepción: las colecciones estrictas — la de policies — tratan
todo plano dueño como obligatorio. Si el plano de un tenant que endurece o desactiva una policy
base está caído, usar la policy base sería abrir el acceso.

**Páginas wiki.** Un documento del grafo con el campo `page: "<plano>::<id de página>"` y sin
`body` recibe `title`, `body` y `source` de esa página al leerse en los dos puntos donde el
conocimiento sale hacia el modelo: el contexto del pipeline no gobernado y el conocimiento de una
policy.

**Relación con FEAT-1007.** Ninguna firma de FEAT-1007 cambia. Este spec añade un argumento
opcional (`pages`) a `PolicyCatalog` y hace que `PolicyCatalog.resolve` pase `OperationDef.plane`
al patrón. Depende de que FEAT-1007 esté fusionado.

### Component Diagram

```
company.ontology.yaml ──┐ (capas base → dominio → cliente)
                        ▼
              MergedOntology.planes
                 │                │
        kind: graph          kind: wiki
                 ▼                ▼
   FederatedOntologyStore    PlanePageResolver ──→ open_namespace_store ──→ BaseWikiStore.get_page
     │   │   │  (precedence)        ▲
     ▼   ▼   ▼                      │ hydrate(rows)
  store store store          ┌──────┴────────────────────┐
 (shared)(team)(tenant)      │                           │
     ▲                OntologyRAGMixin            PolicyCatalog.resolve
     └── GraphDocumentStore / OntologyTraversalStore ── PolicyCatalog, PolicyExecutor,
                                                        GraphSeedLoader (FEAT-1007, sin cambios)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `OntologyDefinition` / `MergedOntology` | modifies | campo `planes`, vacío por defecto |
| `TraversalPattern` | modifies | campo opcional `plane` |
| `OntologyMerger` | modifies | fusiona `planes`; valida referencias a planos |
| `create_ontology_graph_store` | modifies | rama `"federated"` con import diferido, como `sqlite` y `arangodb` |
| `GraphDocumentStore`, `OntologyTraversalStore` | implements | firmas sin cambios |
| `open_namespace_store` | uses | abre cada plano wiki en solo lectura |
| `OntologyRAGMixin._build_and_dispatch` | modifies | hidrata `graph_result` cuando hay resolver |
| `PolicyCatalog` (FEAT-1007) | modifies | `pages` opcional; `plane` de la operación al patrón |
| `OntologyAgent` (FEAT-1007) | modifies | construye store federado y resolver cuando hay `planes` |

### Data Models

```python
class PlaneDef(BaseModel):
    kind: Literal["graph", "wiki"]
    owner: str                               # equipo o tenant que lo mantiene; aparece en avisos
    required: bool = True
    # kind == "graph"
    backend: str | None = None               # nombre para create_ontology_graph_store
    options: dict[str, Any] = {}             # kwargs del backend; nunca secretos
    tenant: str = "{tenant}"                 # tenant con el que se consulta este plano
    database: str | None = None              # plantilla para TenantContext.arango_db; None lo conserva
    precedence: int = 0                      # mayor tapa a menor
    collections: list[str] | None = None     # None = todas
    writable: bool = False
    # kind == "wiki"
    wiki: dict[str, Any] | None = None       # forma de WikiNamespaceConfig, validada al abrir

class PlaneSkip(BaseModel):
    name: str
    owner: str
    detail: str
```

Ejemplo (capa base y capa de cliente):

```yaml
# base.ontology.yaml
planes:
  shared:  {kind: graph, owner: platform, backend: sqlite, options: {root: /var/parrot/planes/shared}, tenant: shared}
  handbook: {kind: wiki, owner: people-team, wiki: {store: /var/parrot/planes/handbook}}

# clients/acme.ontology.yaml
planes:
  acme: {kind: graph, owner: acme, backend: sqlite, options: {root: /var/parrot/planes/tenants},
         precedence: 10, writable: true}
```

### New Public Interfaces

```python
store = create_ontology_graph_store("federated", planes=merged.planes, strict_collections={"policies"})
rows = await store.get_all_nodes(ctx, "policies")        # capas fusionadas
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Plane schema | R7 | `OntologyMerger._merge_search_views` as merge model — verified: `packages/ai-parrot/src/parrot/knowledge/ontology/merger.py:403`; `TraversalPattern` — `schema.py:261`. Does NOT Exist `PlaneDef` (query: `git grep -n -E "class PlaneDef\|planes: dict" origin/dev -- packages/ai-parrot/src/parrot/knowledge/ontology`) | G1, G3, AC1–AC3 | 1 model, 2 fields, 1 pattern field, 1 merge method | ~80 |
| M2: Federated graph store | R7 | `GraphDocumentStore`, `OntologyTraversalStore` — verified: `contracts.py:31`, `:111`; `create_ontology_graph_store` — `contracts.py:187`; layering rules modelled on `FederatedWikiStore` — `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py:632`. Does NOT Exist `FederatedOntologyStore` (query: `git grep -n -E "class Federated[A-Za-z]*Store" origin/dev -- packages` → only `FederatedWikiStore`) | G2, G5, G6, G7, AC4–AC12 | 2 exceptions, 1 model, 1 class, 1 registry branch | ~340 |
| M3: Plane selection | R6 | `PolicyCatalog.resolve` (FEAT-1007 M3); `TraversalPattern.plane` from M1 | G3, AC13 | 1 changed call | ~15 |
| M4: Wiki page planes | R7 | `open_namespace_store` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py:368`; `WikiNamespaceConfig` — `packages/ai-parrot/src/parrot/knowledge/wiki/project.py:188`; `BaseWikiStore.get_page` — `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:940`. Does NOT Exist a page reader under `knowledge/ontology/` (query: `git grep -n -E "get_page\|BaseWikiStore" origin/dev -- packages/ai-parrot/src/parrot/knowledge/ontology` → empty) | G4, G5, AC14–AC17 | 1 class, 2 call sites | ~140 |
| M5: Agent wiring | R6 | `OntologyAgent.configure` / `shutdown` (FEAT-1007 M7) | G1, G7, AC18, AC19 | 1 branch in `configure`, 1 line in `shutdown` | ~50 |
| M6: Documentation | R7 | — | AC20 | 1 page | docs |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 3 · est. new LOC ~625

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | model in §2; validation list in the skeleton | — |
| M2 | no | — | merge, limit and failure semantics across heterogeneous backends need judgement per method |
| M3 | yes | one call | — |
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

      Raises ValueError when: kind == 'graph' and backend is missing or `wiki` is set;
      kind == 'wiki' and `wiki` is missing or any graph-only field differs from its default;
      `tenant` or `database` contains a placeholder other than {tenant}.
      """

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
          """A later layer replaces a plane of the same name whole."""
      # merge(), merge_definitions(), merge_with_overlay() pass planes= to MergedOntology
      #   — verified: merger.py:89, :141, :257
      # _merge_patterns (verified: merger.py:380) also carries `plane` when the later layer sets it.
      # _validate_integrity (verified: merger.py:419) additionally raises when:
      #   more than one graph plane is writable; two graph planes share a precedence;
      #   a TraversalPattern.plane or OperationDef.plane does not name a declared graph plane;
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
      """An optional plane omitted from the last read, and why."""

  class FederatedOntologyStore(GraphDocumentStore, OntologyTraversalStore):
      # GraphDocumentStore verified: contracts.py:31 · OntologyTraversalStore: contracts.py:111
      """Layered view over graph planes. Rules: the table in §2 Overview."""

      def __init__(
          self,
          planes: Mapping[str, PlaneDef],
          *,
          strict_collections: Collection[str] = (),
          stores: Mapping[str, GraphDocumentStore] | None = None,
      ) -> None:
          """Use the `kind == 'graph'` entries of `planes`; wiki entries are ignored.

          Each store comes from `stores[name]` when given (tests), else
          create_ontology_graph_store(def.backend, **def.options) (verified: contracts.py:187).
          No connection is opened here. Raises ValueError with no graph plane, or when a
          plane's store does not implement both contracts.
          """

      @property
      def dialect(self) -> str:
          """Dialect of the highest-precedence plane."""

      @property
      def last_skipped(self) -> list[PlaneSkip]:
          """Optional planes omitted by the most recent read on this task."""

      def scoped(self, plane: str) -> "FederatedOntologyStore":
          """A federation over that single plane. Raises KeyError for an unknown name."""

      # The 14 GraphDocumentStore methods (verified: contracts.py:35-100) and the 6
      # OntologyTraversalStore methods (verified: contracts.py:117-170) keep their signatures.
      # Every call maps `ctx` per plane: ctx.model_copy(update={tenant_id: def.tenant.format(
      # tenant=ctx.tenant_id), arango_db: def.database.format(...) when set}).
      # Reads: an exception from a plane raises PlaneUnavailableError (chained) when the plane
      # is required or the collection is in strict_collections; otherwise it is recorded as a
      # PlaneSkip and logged at warning level with the plane's owner.
      # execute_pattern treats every graph plane as an owner unless pattern.plane is set.
      # Writes go to the writable plane; a collection outside its `collections` raises
      # PlaneReadOnlyError.

  # contracts.py  (modifies create_ontology_graph_store — verified: contracts.py:187)
  #   if backend == "federated": lazy import, return FederatedOntologyStore(**options)
  ```

### Module 3: Plane selection
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/policy.py` (created by FEAT-1007)
- **Responsibility**: make `OperationDef.plane` choose the plane a policy is resolved in.
- **Depends on**: M1, FEAT-1007 M3
- **Interface Skeleton**:
  ```python
  # policy.py  (modifies PolicyCatalog.resolve)
  #   when the operation declares `plane`, the policy pattern is executed as
  #   pattern.model_copy(update={"plane": operation.plane}); a single store ignores the field.
  ```

### Module 4: Wiki page planes
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/pages.py`, `mixin.py`, `policy.py`
- **Responsibility**: fill graph documents that reference a wiki-plane page.
- **Depends on**: M1, FEAT-1007 M3
- **Interface Skeleton**:
  ```python
  # pages.py  (new)
  class PlanePageResolver:
      def __init__(self, planes: Mapping[str, PlaneDef], *, base_dir: Path) -> None:
          """Use the `kind == 'wiki'` entries. Relative `store`/`path`/`vault` values resolve
          against base_dir. Each `wiki` mapping is validated as WikiNamespaceConfig
          (verified: wiki/project.py:188); an invalid one raises ValueError here."""

      async def hydrate(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
          """Return rows with page content filled in; input rows are not mutated.

          Applies to a row whose `page` is a str '<plane>::<page id>' and whose `body` is
          absent or empty. Reads the page with get_page(page_id, include_body=True)
          (verified: wiki/store.py:940) from a store opened once, read-only, with
          open_namespace_store (verified: wiki/federation.py:368). Sets title and body from
          the page, source = the `page` reference, and never overwrites a non-empty field.
          Unknown plane name, missing page, or a failing required plane →
          PlaneUnavailableError. A failing optional plane leaves the row unchanged and adds
          page_unavailable=True.
          """

      async def close(self) -> None:
          """Close every opened wiki store."""

  # mixin.py  (modifies)
  class OntologyRAGMixin:  # verified: mixin.py:83
      _ont_pages: PlanePageResolver | None = None
      # _build_and_dispatch (verified: mixin.py:547): graph_result is hydrated before the
      # EnrichedContext is built; PlaneUnavailableError is logged and the rows are used
      # unhydrated.

  # policy.py  (modifies; FEAT-1007)
  class PolicyCatalog:
      def __init__(self, documents, traversal, tenant_ctx, *, pages: PlanePageResolver | None = None) -> None: ...
      # resolve(): the knowledge document is hydrated before its title/body/source check;
      # PlaneUnavailableError becomes PolicyGraphError.
  ```

### Module 5: Agent wiring
- **Path**: `packages/ai-parrot/src/parrot/bots/ontology.py` (created by FEAT-1007)
- **Responsibility**: build the federated store and the page resolver from the merged ontology.
- **Depends on**: M2, M4, FEAT-1007 M7
- **Interface Skeleton**:
  ```python
  # bots/ontology.py  (modifies OntologyAgent.configure and shutdown)
  #   configure(): when the merged ontology has graph planes, the store is
  #     create_ontology_graph_store("federated", planes=..., strict_collections={<policy collection>})
  #     and passing graph_options raises ValueError; with wiki planes, a PlanePageResolver
  #     (base_dir=ontology_dir) is set on _ont_pages and passed to PolicyCatalog(pages=...).
  #     With no planes, nothing changes.
  #   shutdown(): closes the resolver.
  ```

### Module 6: Documentation
- **Path**: `wiki/knowledge/ontology-knowledge-planes.md`
- **Responsibility**: the `planes` YAML reference, layering rules, availability rules, page references.
- **Depends on**: M2, M4, M5

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_plane_def_kind_field_rules` | M1 | each invalid graph/wiki field combination fails |
| `test_merge_planes_later_layer_replaces` | M1 | same-name plane replaced whole |
| `test_merge_rejects_two_writable_or_equal_precedence` | M1 | integrity errors |
| `test_merge_rejects_unknown_plane_reference` | M1 | pattern and operation references |
| `test_ontology_without_planes_unchanged` | M1 | existing YAML parses as before |
| `test_get_document_prefers_higher_precedence` | M2 | first hit top-down |
| `test_get_all_nodes_shadows_by_id` | M2 | same `_id` returned once, from the upper plane |
| `test_limit_applies_after_merge` | M2 | `find_by_field` / `search_by_name` / `query_documents` |
| `test_edges_union_dedup` | M2 | union across planes without duplicates |
| `test_is_reachable_across_planes` | M2 | path whose edges live in two planes |
| `test_execute_pattern_first_non_empty_and_explicit_plane` | M2 | both selection rules |
| `test_plane_tenant_mapping` | M2 | shared plane queried with its literal tenant |
| `test_required_plane_failure_raises` | M2 | `PlaneUnavailableError` |
| `test_optional_plane_failure_is_skipped` | M2 | result from the rest; `last_skipped` filled |
| `test_strict_collection_failure_always_raises` | M2 | optional plane, strict collection |
| `test_writes_go_to_writable_plane_only` | M2 | routing, and `PlaneReadOnlyError` without one or outside `collections` |
| `test_resolve_passes_operation_plane` | M3 | pattern executed with the operation's plane |
| `test_hydrate_fills_title_body_source` | M4 | page content copied; non-empty fields kept; input not mutated |
| `test_hydrate_unknown_plane_or_missing_page_raises` | M4 | `PlaneUnavailableError` |
| `test_hydrate_optional_plane_marks_unavailable` | M4 | `page_unavailable=True` |
| `test_catalog_resolve_fails_closed_on_missing_page` | M4 | `PolicyGraphError` |
| `test_agent_builds_federation_from_planes` | M5 | federated store and resolver wired; `graph_options` rejected |

### Integration Tests
| Test | Description |
|---|---|
| `test_two_sqlite_planes_layered` | shared + tenant SQLite planes: a tenant policy with the same `policy_id` replaces the shared one; shared knowledge still readable |
| `test_tenant_plane_down_denies_governed_operation` | governed operation ends `tool_failed`, never with the shared policy |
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
    """Store double whose reads raise, injected through FederatedOntologyStore(stores=...)."""
```

---

## 5. Acceptance Criteria

- [ ] AC1: an ontology YAML with `planes` parses into `MergedOntology`; one without parses exactly as before.
- [ ] AC2: a client layer adds a plane to those of the base layer; a same-name plane replaces the base one.
- [ ] AC3: the merger rejects two writable graph planes, equal precedences and dangling plane references.
- [ ] AC4: `FederatedOntologyStore` implements every abstract method of both contracts with unchanged signatures.
- [ ] AC5: a document present in two planes is returned once, from the higher precedence.
- [ ] AC6: `limit` and ordering hold over the merged result, not per plane.
- [ ] AC7: reachability holds across a path whose edges live in different planes.
- [ ] AC8: `execute_pattern` never mixes rows from two planes.
- [ ] AC9: each plane is queried with its own tenant id.
- [ ] AC10: a failing required plane raises; a failing optional plane is skipped, logged with its owner and listed in `last_skipped`.
- [ ] AC11: a read of a strict collection raises when any owning plane fails, required or not.
- [ ] AC12: every write reaches only the writable plane; without one, or outside its collections, it raises.
- [ ] AC13: an operation with `plane` resolves its policy only in that plane.
- [ ] AC14: a graph document with a `page` reference and no body is returned with the page's title and body.
- [ ] AC15: hydration never overwrites a non-empty field and never mutates its input.
- [ ] AC16: a governed operation whose knowledge page cannot be read ends `tool_failed`.
- [ ] AC17: wiki planes are opened read-only.
- [ ] AC18: with no `planes` declared, `OntologyAgent` builds the same single store as before this spec.
- [ ] AC19: with a tenant plane down, no governed operation runs under a shared-plane policy.
- [ ] AC20: documentation page declared in §10 exists under `wiki/` (`parrot sdd techwiki check`).
- [ ] AC21: `ruff check` passes on every touched file; `federated_store.py` and `pages.py` import no concrete backend module at import time.
- [ ] No signature of `GraphDocumentStore`, `OntologyTraversalStore`, or a FEAT-1007 constructor changes other than the optional `pages` keyword.
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.

---

## 6. Codebase Contract

Verified against `origin/dev` at `66ed6aff51`. Paths are relative to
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
class TraversalPattern(BaseModel):                                        # :261, extra="forbid"
class TenantContext(BaseModel):                                           # :531
    tenant_id: str; arango_db: str; pgvector_schema: str; ontology: MergedOntology

# knowledge/ontology/sqlite_store.py
class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):  # :183
    dialect: ClassVar[str] = "sqlite"
    def __init__(self, root: Path | str) -> None       # one SQLite file per ctx.tenant_id under root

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
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `FederatedOntologyStore` | each plane's store | `create_ontology_graph_store(backend, **options)` | `knowledge/ontology/contracts.py:187` |
| `"federated"` backend | `create_ontology_graph_store` | built-in branch with lazy import | `knowledge/ontology/contracts.py:187` |
| `PlanePageResolver` | wiki planes | `open_namespace_store(..., read_only=True)` then `get_page` | `knowledge/wiki/federation.py:368`, `knowledge/wiki/store.py:940` |
| `OntologyRAGMixin._ont_pages` | `_build_and_dispatch` | `hydrate(graph_result)` before `EnrichedContext` | `knowledge/ontology/mixin.py:547` |
| `PolicyCatalog(pages=…)` | FEAT-1007 `PolicyCatalog.resolve` | hydrate before validation | FEAT-1007 spec, Module 3 |

### Does NOT Exist (Anti-Hallucination)
- ~~`PlaneDef`~~, ~~`OntologyDefinition.planes`~~, ~~`TraversalPattern.plane`~~ — created by M1
- ~~`parrot.knowledge.ontology.federated_store`~~ / ~~`FederatedOntologyStore`~~ — created by M2
- ~~`parrot.knowledge.ontology.pages`~~ / ~~`PlanePageResolver`~~ — created by M4
- ~~a `"federated"` ontology backend~~ — `create_ontology_graph_store` knows only registered names, `sqlite` and `arangodb`
- ~~a `plane` or `namespace` argument on any store contract method~~ — none; this spec adds none
- ~~`TenantContext.plane`~~ — the context carries no plane
- ~~`parrot.knowledge.ontology.policy` / `PolicyCatalog` / `OperationDef` / `parrot.bots.ontology`~~ on `origin/dev` at `66ed6aff51` — specified by FEAT-1007, not merged
- ~~a drop-tenant or close method on the store contracts~~ — stores open a connection per call
- The key names of a `get_page` row (title, body) are (unverified — check `knowledge/wiki/store.py:2920` before use)
- Whether `edges_incident` returns inbound as well as outbound edges is (unverified — check before writing the cross-plane traversal)

### Edit Sites (Blueprint Anchors)

Verified against: `66ed6aff51`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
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
- `schema.py` stays free of `parrot.knowledge.wiki` imports; `PlaneDef.wiki` is a mapping validated in `pages.py`.
- `self.logger`; a skip logs the plane name and owner, never document contents.

### Known Risks / Gotchas
- **Fail-open by shadowing.** The reason for strict collections: a tenant plane that disables a shared policy must not disappear silently. Any new collection that carries governance state must be added to `strict_collections` by the agent.
- **Override by `policy_id`.** Layers merge by `_id`. A tenant policy replaces a shared one only when it reuses its `policy_id`; a different `policy_id` for the same operation makes FEAT-1007's catalog raise on the duplicate operation, which denies it.
- **`limit` per plane.** Backends apply `limit` before the federation sees the rows; a shadowed row can consume a slot. Ask each plane for `limit` rows, merge, then cut — and accept that a merged page may be shorter than a single-store one when many rows are shadowed.
- **Dynamic queries.** `execute_query` carries one dialect. In a federation with mixed backends only the planes of that dialect answer; the intent resolver uses `store.dialect`, the highest-precedence plane's.
- **Edge direction.** The cross-plane `is_reachable` depends on what `edges_incident` returns (see §6 unverified entry).
- **Ontology cache.** `OntologyCache` keys do not include plane state; a plane republished by its owner is not seen until the cache entry expires. The governed path of FEAT-1007 does not use the cache.
- **Request-local skips.** `last_skipped` must not leak between concurrent requests on a shared agent instance; hold it in a `ContextVar`, as `FederatedWikiStore` does for its own.
- **Paths in `options`.** They are passed to the backend as written; relative paths resolve against the process working directory, which `import parrot` may change. Use absolute paths in graph plane options.

### External Dependencies

None.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | cross-plane `is_reachable` walks `edges_incident` one node at a time | fine for the management-chain depths used today (`max_depth` ≤ ~10) | a traversal over multi-plane edge collections shows up in profiling |
| M4 | one `get_page` call per referenced row, no batching | fine for the 1–3 knowledge rows of a governed operation | the non-governed path returns tens of page-referencing rows |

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
```

## Consequences

<!-- decision-audit: input_digest=sha256:16a8772a6bb10a0860d3b171a3d0774e772a5540a17b1cdaffef22df3628be8a evaluation_digest=sha256:cf4c0122948f83a884bf3546a194bbe7a436fca7c24b8dc4d3ced2fcbe475d48 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: federation, knowledge-planes, multi-tenant, ontology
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
      "federation",
      "knowledge-planes",
      "multi-tenant",
      "ontology"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:cf4c0122948f83a884bf3546a194bbe7a436fca7c24b8dc4d3ced2fcbe475d48",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:16a8772a6bb10a0860d3b171a3d0774e772a5540a17b1cdaffef22df3628be8a",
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
    "structural_revision": "sha256:6661ea45a241371d731d0e1b5e893e2152abc56cd448d3525ce02d09926a1baa",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] What a "plane" is here — *Resolved by Jesus Lara, 2026-12-10*: both the ontology graph split across several stores and graph nodes that reference pages of the existing wikitoolkit planes.
- [x] How knowledge is partitioned — *Resolved by Jesus Lara, 2026-12-10*: by owning tenant or team — a shared base plane plus each owner's own, layered.
- [x] FEAT-1007 §8 Q5 (does this design change a FEAT-1007 signature?) — *Resolved by this design*: no. This spec adds one optional keyword to `PolicyCatalog` after FEAT-1007 merges.
- [ ] Q1: Override granularity. A tenant replaces a shared document whole and by `_id`. Is whole-document replacement enough, or does a tenant need to change single fields of a shared policy (for example only `scope`)? — *Owner: Jesus Lara*
- [ ] Q2: Where graph plane connection options live. This spec puts `backend` and `options` in the ontology YAML. If deployments need different locations per environment for the same YAML, they need an environment indirection (`dsn_env`-style names, as the schema plane does). — *Owner: Jesus Lara*
- [ ] Q3: Should a `page` reference be allowed on any graph document (this spec), or only on the knowledge entity declared by `governance`? — *Owner: Jesus Lara*
- [ ] Q4: `OntologyCache` invalidation when an owner republishes a plane — out of scope here; decide whether it needs its own follow-up. — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (no accepted exploration document; spec written from user notes and two clarifying answers)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/ontology-knowledge-planes.md` — create: `planes` YAML reference, layering and precedence, tenant mapping, availability and fail-closed rules, `page` references, how an owner publishes a plane.
- **API modules**:
  - `parrot.knowledge.ontology.federated_store`
  - `parrot.knowledge.ontology.pages`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (imports `PlaneDef`; reads `TraversalPattern.plane`)
  - M3 → M1 (sets `TraversalPattern.plane`)
  - M4 → M1 (imports `PlaneDef`)
  - M5 → M2, M4
  - M6 → M2, M4, M5
  - M2 and M4 have no edge between them and run concurrently.
- **Shared files**: `knowledge/ontology/policy.py` is modified by M3 and M4 (serialized). `schema.py` and `merger.py` belong to M1, `contracts.py` to M2, `mixin.py` to M4.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: FEAT-1007 (`declarative-ontology-agent`) must be merged first: M3, M4 and M5 modify files it creates, and M1 modifies `schema.py` / `merger.py` at the same sites.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-10 | Jesus Lara / Claude | Initial draft |
