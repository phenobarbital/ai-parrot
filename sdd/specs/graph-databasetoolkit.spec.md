---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-tools, ai-parrot-semantic, ci]
tags: [database, knowledge-graph, sqlite, text-to-sql, sqlglot, access-control]
docs:
  policy: required
  pages: [wiki/bots/graph-database-toolkit.md]
  api_modules: [parrot.knowledge.wiki.schema.graph_models, parrot_tools.graph_database]
---

# Feature Specification: DatabaseToolkit con grafo ontológico y SQL gobernado

**Feature ID**: FEAT-938
**Date**: 2026-12-02
**Author**: Jesus Lara + Codex
**Status**: approved
**Target version**: next release
**Source**: `sdd/proposals/graph-databasetoolkit.brainstorm.md`, Option A accepted explicitly by the user on 2026-12-02.

## 1. Motivation & Business Requirements

### Problem Statement

Un agente debe responder preguntas sobre una base de datos sin conocer de antemano sus tablas ni sus joins. La metadata DDL aporta estructura, pero no explica suficientemente el dominio, las tablas puente, las relaciones implícitas ni los conjuntos de tablas que colaboran en una función del sistema. El DBA puede omitir foreign keys: depender exclusivamente de constraints declaradas deja sin resolver el caso de uso principal.

El objetivo es lenguaje natural → conocimiento de tablas y relaciones → SQL → validación → ejecución segura, con categorías, descripciones breves, communities y evidencia de relaciones inferidas. El primer consumidor será un agente de pruebas nuevo sobre PostgreSQL database `navigator`: «qué personas tienen acceso al módulo de slug `mso_jobs` que está en navigator.modules», siguiendo `navigator.modules → navigator.modules_groups → grupos permitidos → membresías/personas`.

La autoridad será el catálogo SQLite existente de SchemaPlaneService/SchemaStore. Se amplía su contrato, se reutilizan algoritmos de communities y primitivas de gobierno, y se migra el recorrido afectado; no se crea un segundo catálogo autoritativo.

### Goals

- G1: identificar y persistir conocimiento de pg/BigQuery por conexión, driver, database, schema y tabla, con revisiones atómicas y refresh explícito.
- G2: categorizar y describir tablas, inferir relaciones con evidencia, explicar communities y recuperar caminos con tablas puente.
- G3: generar/validar/ejecutar SQL de lectura con permisos separados de proyección/uso, contexto autorizado, parámetros tipados, frescura y límites del host.
- G4: migrar de una vez los consumidores afectados, sin rutas alternativas inseguras, y demostrar el flujo Navigator con pruebas reproducibles.

### Non-Goals (explicitly out of scope)

- Deferred: `surrealdb-backend` — requiere el spec independiente de migración; no condiciona SQLite.
- Deferred: `cross-database-federation` — contradice el límite acordado de una conexión/database por query.
- Deferred: `database-write-operations` — requeriría políticas y casos de uso de escritura; fuera de esta fachada.
- Deferred: `additional-query-engines` — ampliar cuando exista un caso concreto para otros motores; SQLite sigue siendo almacenamiento local.
- Deferred: `automatic-scheduled-refresh` — el usuario eligió build explícito y refresh manual.
- Deferred: `embedding-retrieval` — justificar con fallos medidos de FTS/categorías/recorridos antes de añadir su coste.
- Deferred: `graph-admin-ui` — el consumidor inicial son herramientas de agente, no un editor visual.
- Deferred: `new-row-level-policy-engine` — no se solicitó un motor RLS nuevo; mantener controles nativos existentes, sin debilitarlos.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:426d2f60d75a0d1d5d6f5814080eb57362c8638e6b51be3d4b4cf7ae7efdb20e evaluation_digest=sha256:3c3602741ddabef578c50408764f15e070d334283c2dff355006aee8fe291e3a rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Option A: extender `schema.db`, administrado por `SchemaStore`, con tablas de dominio y una revisión publicada por conexión. Las páginas wiki/FTS serán proyecciones del mismo snapshot, no otra autoridad. `DatabaseGraphService` coordina build/refresh explícitos; `GraphQueryRuntime` recupera conocimiento y gobierna SQL; `GraphDatabaseToolkit` expone exactamente cinco herramientas. La generación de SQL permanece en el agente/AbstractClient, alimentada por un subgrafo; no se añade otro agente oculto dentro del validador.

Se mantienen las diez decisiones del brainstorm. PostgreSQL usa `pg`; BigQuery usa identidad lógica `bigquery`, database=project y schema=dataset. Un query solo tiene una conexión/driver/database, aunque cruce schemas/datasets autorizados. SQLite no se ofrece como origen de consultas. La frontera de credenciales, políticas, configuración, construcción y actualización es host-only.

**Fronteras de paquetes:** modelos/servicios/catálogo/gobierno comunes en `ai-parrot`; fachada concreta en `ai-parrot-tools`; la capa `ai-parrot-semantic` conserva políticas, métricas y masking, delegando primitivas de lineage al core. No hay dependencia core→semantic. Los imports de herramientas desde DatabaseAgent siguen siendo diferidos y exclusivos del modo grafo.

**Migración de consumidores:** DatabaseAgent acepta una configuración explícita de grafo mutuamente excluyente con sus toolkits antiguos; en ese modo desaparecen router/retries/CRUD/EXPLAIN heredados y solo se registran las cinco herramientas gobernadas. El ejemplo pg existente se migra una vez al modo grafo y se añade el agente Navigator. No se elimina el toolkit CRUD usado fuera de este flujo, ni se promete migrar configuraciones externas que no viven en el repo. El modo antiguo de agentes no migrados queda fuera del alcance de la garantía de este spec: no es un fallback disponible dentro de una sesión gobernada.

### Component Diagram

```mermaid
flowchart TD
  H[Host: conexiones, permisos y presupuesto] --> B[DatabaseGraphService: build y refresh]
  P[PgGraphAdapter / BigQueryGraphAdapter] --> B
  B --> E[Categorías, inferencia y communities]
  E --> S[SchemaStore: snapshot SQLite publicado]
  A[Agent / DatabaseAgent modo grafo] --> T[GraphDatabaseToolkit: 5 herramientas]
  T --> R[GraphQueryRuntime]
  S --> D[GraphRetriever: contexto autorizado]
  D --> R
  R --> V[SQL analysis + política por uso y salida]
  V --> P
  P --> F[Preflight vivo, ejecución y postflight]
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| SchemaStore / SchemaPlaneService | extend / compose | M2 amplía el mismo SQLite; M7 coordina sin reutilizar la búsqueda como enumeración |
| PostgresToolkit | compose privately | M3 reutiliza conexión pg y SQL de catálogo; nunca registra sus herramientas en el agente grafo |
| GoogleClient | compose privately | M3 usa API BigQuery v2 async mediante `execute_api_call`; reemplaza el fetch-all sin presupuesto en este recorrido |
| `detect_communities` | reuse | Louvain explícito, orden canónico, proyección desechable y `write_back_to_nodes=False` |
| AbstractClient | use | Enriquecimiento estructurado; no modifica `clients/base.py` |
| Semantic lineage / masking | limited extraction | Extraer resolución física; conservar wrappers, errores y reglas de masking existentes |
| AbstractToolkit / Agent | use | Fachada por composición; esquema exacto de herramientas comprobado en tests |
| DatabaseAgent | extend | Modo grafo explícito y excluyente; sin rutas antiguas activas en ese modo |

### Data Models

Todos los modelos nuevos son Pydantic v2, `extra="forbid"`; los snapshots son inmutables por contrato y se entregan como copias independientes. `frozen=True` no sustituye copiar estructuras mutables anidadas. Los nombres siguientes se fijan en M1; los campos que contienen secretos jamás se serializan al grafo.

| Modelo | Campos y semántica obligatoria |
|---|---|
| `TableRef` | `connection_id: str`, `driver: Literal["pg","bigquery"]`, `database: str`, `schema_name: str`, `table: str`; nombres físicos exactos preservando case/quoting |
| `ColumnRef` | `table: TableRef`, `path: tuple[str,...]`; distinguir nombre con puntos de acceso a STRUCT |
| `ConnectionSpec` | `connection_id`, `driver`, `database`, `schemas: tuple[str,...]`, `credentials_env: str`, `generation: int`, `billing_project: str|None`, `location: str|None`; pg DSN o JSON BigQuery viene de la variable indicada; nunca del LLM |
| `GraphLimits` | `max_tables`, `max_columns_per_table`, `max_candidates_per_table`, `max_context_tables`, `max_hops`, `max_context_chars`, `max_rows`, `max_result_bytes`, `timeout_seconds`, `max_concurrency`, `max_llm_calls`, `max_llm_output_tokens`; todos positivos, host-only. `max_bytes_billed: int|None` obligatorio y positivo para BigQuery |
| `FacetStatus` | `state: Literal["verified","unsupported","failed"]`, `reason: str|None`; distinguir lista vacía comprobada de información desconocida |
| `ColumnFact` | `ref: ColumnRef`, `data_type`, `nullable`, `ordinal`, `comment: str|None`, `default: str|None` |
| `TableNode` | `ref: TableRef`, `node_id: str`, `object_kind`, `columns: tuple[ColumnFact,...]`, `primary_keys`, `unique_keys` como tuplas ordenadas de ColumnRef, `facets: dict[str,FacetStatus]`, `structural_hash`, `comment`, `description`, `category_ids`, `enrichment_state` |
| `Evidence` | `kind: Literal["catalog","name","type","constraint","comment","llm","human","sample"]`, `source_refs: tuple[str,...]`, `detail`, `model: str|None`, `prompt_digest: str|None`; sin valores de muestras |
| `RelationRecord` | `relation_id`, `source: TableRef`, `target: TableRef`, `kind: Literal["declared-key","inferred-key","same-category"]`, `column_pairs: tuple[tuple[ColumnRef,ColumnRef],...]`, `confidence: float` en [0,1], `evidence`, `state: Literal["eligible","ambiguous","rejected","stale"]`, `cardinality: Literal["one-to-one","many-to-one","many-to-many","unknown"]`, `enforced: bool|None` |
| `CategoryRecord` / `Taxonomy` | ID, label, aliases, descripción, evidencia; Taxonomy contiene `version`, categorías y umbrales de inferencia. Categorías nuevas del LLM requieren ID normalizado y deduplicación, no un permiso nuevo |
| `CommunityRecord` | `community_id`, `member_ids`, `relation_ids`, `description`, `algorithm`, `seed`, `algorithm_version`, `evidence_refs`; descripción compartida solo visible cuando todo su soporte es visible |
| `CatalogScan` | `connection_id`, `generation`, `tables`, `relations`, `enumerated_schemas`, `complete_schemas`, `failures: dict[str,str]`; las facetas de cada tabla tienen estado propio |
| `GraphSnapshot` | `connection_id`, `generation`, `revision: int`, `tables`, `relations`, `categories`, `communities`, `taxonomy_version`, `enrichment_digest`, `failed_objects`; una revisión coherente, sin credenciales ni datos crudos |
| `RefreshReport` | `connection_id`, `old_revision`, `new_revision`, `created`, `updated`, `removed`, `unchanged`, `failures`, `enrichment_pending`; sin SQL/DSN sensible |
| `ColumnGrant` | `project: bool=False`, `use: bool=False`, `sample: bool=False`; sample requiere project además de opt-in del host |
| `GraphAccess` | `subject_id`, `policy_revision`, `connection_ids`, `table_grants: dict[str,dict[str,ColumnGrant]]`, `allowed_functions: frozenset[str]`; claves table_id/column_id canónicas. Ningún wildcard implícito, ninguna identidad anónima por defecto |
| `SamplePolicy` | `enabled: bool=False`, `columns: tuple[ColumnRef,...]=()`, `max_rows: int`, `max_bytes: int`; nunca habilitada por herramientas LLM |
| `RetrievalRequest` | `question`, `connection_id: str|None`, `table_ids: tuple[str,...]=()` |
| `GraphContext` | `connection_id`, `generation`, `revision`, tablas/columnas autorizadas, relaciones y communities visibles, `join_paths`, `status: Literal["ready","needs_clarification","empty"]`, `clarification`, `truncated` |
| `QueryParameter` | `name`, `type: Literal["string","int64","float64","bool","date","timestamp","numeric"]`, `value` validado contra type, incluyendo null tipado; no interpolación textual |
| `QueryRequest` | `connection_id`, `sql`, `parameters: tuple[QueryParameter,...]=()`, `revision: int`, `generation: int`; placeholders nombrados `:name` en entrada, normalizados en AST a `$N` pg y `@name` BigQuery |
| `ValidationReport` | `valid`, `code`, `message`, `normalized_sql: str|None`, `references`, `output_columns`, `revision`, `generation`, `limits`; es informativo, no token de autorización |
| `ExecutionResult` | `columns`, `rows`, `row_count`, `truncated`, `revision`, `generation`, `duration_ms`, `job_id: str|None`, `remote_state: Literal["complete","cancelled","unknown"]`; datos únicamente tras postflight exitoso |
| `MigrationReport` | `backup_path`, `schema_version`, `migrated_origins`, `rebuild_required`, `failures`; backup sin sobrescritura y mapeo explícito |
| `GraphError` | excepción con `code: str`, `message` saneado y `details: dict[str,str]`; sin credenciales, muestras ni errores remotos sin redactar |

Las colecciones no definidas arriba son tuplas de los modelos nombrados (TableNode, RelationRecord, Evidence, etc.); claves y miembros apuntan a IDs presentes en el snapshot. La serialización externa usa listas JSON. No se acepta SQL en comentarios, taxonomía o evidencia como instrucción ejecutable.

### New Public Interfaces

Firmas vinculantes en los skeletons de §3. La única fachada para el LLM se llama `GraphDatabaseToolkit`, con prefijo `graphdb` y separador `_`. El catálogo/admin, las credenciales y los permisos no son herramientas.

### Invariantes de almacenamiento, enriquecimiento y retrieval

1. **Identidad:** `table:v2:<base64url>` codifica UTF-8 JSON compacto de la tupla ordenada completa, sin padding. Decode valida versión y re-encode canónico. IDs de columna añaden una tupla path codificada, no concatenación por puntos. El SQL se renderiza con identificadores SQLGlot desde los componentes, nunca desde el ID. `generation` cambia al cambiar el destino de una conexión y revoca contextos anteriores.
2. **Autoridad SQLite:** tablas `graph_connections`, `graph_tables`, `graph_relations`, `graph_categories`, `graph_communities` y `graph_meta` se añaden al mismo `schema.db`. PKs incluyen connection_id y IDs canónicos; JSON de payloads valida con M1; referencias cruzadas deben pertenecer a la misma partición para relaciones ejecutables. `graph_meta` versiona solo esta extensión, sin apropiarse del `user_version` global de la wiki. Pages/columns/edges/FTS son proyecciones producidas en la misma transacción; las aristas wiki genéricas no son autoridad de confianza/procedencia. `graph_connections` mantiene el alias legacy explícito y único por conexión; las proyecciones conservan IDs wiki históricos y atributos con el ID canónico. Los nombres que la gramática legacy no representa se consultan únicamente mediante las herramientas del grafo: no cambiar la gramática global ni fabricar aliases ambiguos.
3. **Publicación CAS:** construir fuera de la transacción; `SchemaStore.publish_graph(snapshot, expected_revision=...)` usa `_write`/BEGIN IMMEDIATE, comprueba revisión actual, sustituye la porción completa de esa conexión y publica la revisión una sola vez. CAS fallido → `revision_conflict`, sin rebase silencioso. Lectura materializa todas las tablas de una revisión dentro de una transacción de lectura; nada de varias llamadas independientes que mezclen revisiones. No se conserva historial ilimitado.
4. **Refresh incremental:** extraer solo targets solicitados cuando se indiquen. Mantener sin cambios objetos no visitados o fallidos. Solo retirar objetos ausentes de schemas enumerados completamente; un límite de tamaño excedido es `catalog_limit_exceeded`, nunca una enumeración completa truncada. Recalcular relaciones incidentes, invalidar evidencia de columnas alteradas, preservar anotaciones humanas separadas de hechos físicos y recalcular communities de la partición afectada. Un refresh idéntico no incrementa revisión ni llama al LLM.
5. **Facetas:** columnas y clase de objeto son obligatorias; las PK/FK/UNIQUE pueden ser `verified` vacías. Fallo de permisos no equivale a ausencia. BigQuery `unsupported` se usa solo para la faceta que el motor no ofrece (p.ej. UNIQUE impuesto), nunca para omitir sus PK/FK declarativas. Ejecución exige columnas y facetas usadas como evidencia verificadas; una FK ausente comprobada no impide inferencia.
6. **Categorías/LLM:** fuzzy matching sobre tokens normalizados y aliases; umbral inicial 85/100. El score se registra, no se presenta como probabilidad. El LLM devuelve Pydantic validado a través de `AbstractClient.ask(..., structured_output=...)`, sin herramientas; máximo una reparación estructural dentro del presupuesto. Si falla, categorías deterministas y descripciones desde comentarios/nombres permanecen, `enrichment_pending` indica lo que falta. Cache por huella estructural + taxonomía + prompt/modelo; no sustituir cambios humanos.
7. **Inferencia:** particionar candidatos por conexión/database, tipos compatibles y nombre de clave; máximo configurable por tabla. FK declarada registra pares ordenados y enforced/validated real. Para inferidas, score determinista: nombre cualificado 0.45, tipos 0.20, destino PK/UNIQUE declarado 0.20, comentario corroborante 0.10, categoría 0.05; el LLM justifica pero no aumenta unilateralmente el score. Elegible si score ≥0.80 y margen ≥0.15 sobre alternativas para la misma clave. Overrides humanos explícitos pueden resolver candidatos; no crean columnas. Falta de unicidad deja cardinalidad unknown; agregados con fan-out no resuelto requieren aclaración. Pares compuestos se aceptan como conjunto ordenado, nunca por productos cartesianos de columnas. Estos valores son defaults de diseño versionados, no SLO acordados con el usuario.
8. **Communities:** proyección canónica de tablas y relaciones elegibles; pesos declarada=1, inferida=confidence, sin cliques de categorías. Ordenar nodos/aristas; deduplicar sumando pesos por par, conservar originales en catálogo. Louvain seed=42, resolution=1, versión registrada; aislados forman singleton y vacío devuelve vacío. ID = SHA-256 de miembros ordenados y versión de algoritmo. Reutilizar descripción si miembros/evidencia no cambian. Reproducibilidad se garantiza con versión/configuración fijadas, no entre upgrades arbitrarios.
9. **Retrieval:** filtrar GraphAccess antes de ranking/contexto. FTS y RapidFuzz en nombres, categorías y descripciones visibles; expansión de caminos hasta max_hops, incluyendo bridges sin coincidencia léxica. Si connection_id no viene y varias conexiones son plausibles, `needs_clarification`, no un subgrafo mezclado. Ranking determinista por puntuación, longitud de camino y IDs; tablas denegadas no aparecen ni en resúmenes ni en preguntas. Ante una community parcialmente visible, devolver miembros permitidos y descripción determinista filtrada; no reutilizar el resumen privilegiado. Campos use-only aparecen como estructura para joins, jamás como valores ni muestra. No añadir cache de resultados SQL en v1.

### Gobierno, ejecución y garantías por motor

El host entrega un `access_provider: Callable[[], Awaitable[GraphAccess]]` que lee la identidad autenticada de la petición. Se invoca en cada herramienta, inmediatamente antes de ejecutar y antes de liberar datos. Ningún argumento del agente puede elegir sujeto, política, credenciales, límites o funciones. Un fallo/None/permiso desconocido deniega. Si se integra PBAC existente, su resultado se intersecta con GraphAccess; no se hereda el comportamiento fail-open de DataPlanePolicyGuard sin contexto.

**Subconjunto SQL inicial:** una raíz SELECT; joins explícitos INNER/LEFT con ON, agregados, DISTINCT, CTEs no recursivas y subqueries con lineage resuelto. Prohibir DDL/DML, SELECT INTO, locks SQL de usuario, comandos, EXPLAIN, múltiples sentencias, UNION/INTERSECT/EXCEPT, CROSS/NATURAL/USING, funciones fuera de allowlist, external/federated tables, UDF/remotas y fuentes wildcard. Los catálogos internos solo se consultan por los adaptadores. Inventariar vistas/STRUCT/ARRAY, pero denegar su ejecución en v1 con `unsupported_source`/`unsupported_sql` hasta soportar sus dependencias/lineage: no omitir validación. Un objeto no soportado sigue siendo documentable.

`sql_analysis` separa dos salidas: usos por cláusula y dependencias de cada proyección final. Un ID use-only puede atravesar CTEs para JOIN sin mostrarse; `CAST(id)`, CASE, ventanas y subqueries escalares que devuelvan ese ID requieren project. `COUNT(*)` necesita tablas autorizadas y no inventa una columna '*'. Expansión de `*` solo con columnas project autorizadas; si no hay ninguna, denegar. Cada JOIN físico debe corresponder a pares elegibles del snapshot o a una resolución humana registrada; no aceptar igualdad por categoría. La resolución se hace en AST calificado por alias/columnas y no por búsqueda textual.

El host conserva la `QueryRequest` original. `validate` devuelve un informe, no un SQL firmado reutilizable; `execute` repite parse, permisos, resolución de relaciones, revisión/generation y límites. Generación/contexto antiguos → `stale_context`. Parámetros nombrados normalizados en AST; lista de parámetros debe coincidir exactamente con placeholders, sin parámetros para identificadores. Una consulta inválida nunca alcanza el adaptador de ejecución. Las subqueries correlacionadas también deben justificar sus relaciones físicas; no pueden eludir la regla por no escribir JOIN. En pg, tipos/casts/operadores y funciones ejecutables se restringen a los built-ins escalares admitidos, con resolución pg_catalog; una sobrecarga o tipo definido por usuario deniega.

**PostgreSQL:** reutilizar asyncdb pg y su conexión asyncpg, sin `_run_query`/fetch-all heredado. Abrir una transacción READ COMMITTED READ ONLY en una única sesión; adquirir ACCESS SHARE de las tablas base ordenadas, fijar statement_timeout/lock_timeout y search_path seguro, comprobar database/OIDs y metadata viva después de los locks; comparar columnas y constraints relevantes con el snapshot. Preparar/ejecutar SQL parametrizado con cursor acotado y aplicar tope de bytes además de LIMIT. Reintrospectar antes de entregar resultados; drift → rollback y `schema_changed`, sin datos. ACCESS SHARE impide DDL incompatible que requiere ACCESS EXCLUSIVE, pero no todo cambio de catálogo; por eso el contrato exige comparación antes/después, no exclusión absoluta de DDL. [PostgreSQL locks](https://www.postgresql.org/docs/current/explicit-locking.html).

**BigQuery:** composición de `GoogleClient` async, `execute_api_call("bigquery", resource, method, version="v2", ...)`; credenciales de servicio del entorno, sin login interactivo. Enumerar todos los datasets configurados y paginar tables.list/tables.get, incluyendo schema, constraints y etag. Para ejecutar: comprobar huellas/etags, dry-run del SQL gobernado con parámetros y presupuesto, re-comprobar antes de jobs.insert; enviar useLegacySql=false, maximumBytesBilled, jobTimeoutMs, parámetros NAMED, location y jobId generado por el host. Nunca destinationTable, scripts ni configuración elegida por el LLM. Poll/getQueryResults paginado hasta límites; comprobar metadata de nuevo antes de devolver datos. Cambio o fallo de comprobación → descartar resultado y `schema_changed`/`freshness_unavailable`.

No existe precondición atómica entre tablas.get y jobs.insert: el contrato BigQuery es **preflight + postflight**, no bloqueo de DDL. No detecta necesariamente un cambio transitorio completamente revertido entre ambas observaciones; se registra esta limitación y se recomienda coordinación operativa de DDL. Si un despliegue exige atomicidad absoluta, esta versión no puede ofrecer ejecución BigQuery bajo esa exigencia. Esto no altera la obligación de bloquear todo cambio detectado antes del envío y de no entregar resultados cuando se detecta después.

La cancelación BigQuery y jobTimeoutMs son de mejor esfuerzo. El timeout local detiene espera/entrega y solicita jobs.cancel; confirma estado con polling acotado. Si no se conoce el estado final, devolver `cancel_unconfirmed` con job_id saneado y mantener ocupada la capacidad de esa conexión hasta reconciliar el job; no reintentar con otro jobId. Un fallo de transporte después de enviar jobs.insert se recupera consultando el mismo jobId. [BigQuery Job configuration](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/Job), [jobs.cancel](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/jobs/cancel).

**Presupuestos:** todo ConnectionSpec ejecutable necesita GraphLimits explícito; no se ejecuta con límites ausentes, cero o negativos. El agente puede pedir menos filas pero no más que el host. El perfil sintético usa 100 tablas, 200 columnas/tabla, 20 candidatos/tabla, contexto de 12 tablas/4 saltos/24 000 caracteres, 100 filas/1 MiB, 30 s, concurrencia 1 y 20 llamadas LLM/2 048 tokens de salida; son valores de prueba, no defaults de producción. La demo Navigator los declara como su configuración explícita (§8). BigQuery exige además max_bytes_billed explícito. Saturación devuelve `capacity_exceeded`; no cola ilimitada. Enriquecimiento limita llamadas, caracteres de entrada y tokens de salida; no equipara caracteres con tokens ni promete un presupuesto monetario de LLM no configurado.

**Muestreo:** solo SamplePolicy enabled más columnas explícitas con grant sample y project. Lectura acotada mediante el mismo adaptador de lectura gobernada, con huellas verificadas y budgets; sin validación de FK mediante scans cuando está deshabilitado. Muestras viven solo en la llamada de enriquecimiento; no forman parte del snapshot, caches, logs ni prompt de retry. No existe herramienta de sampling para el agente. Categorías/descripciones derivadas de muestras registran las columnas de soporte y solo son visibles para sujetos con project sobre ese soporte; los textos no deben reproducir valores muestreados. El filtrado de TableNode también alcanza claves, relaciones, evidencia y comentarios que referencian columnas ocultas, no solo su colección columns.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 Contracts | R7 | Pydantic core `packages/ai-parrot/pyproject.toml:54`; SchemaSourceConfig `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py:12`; gap N1 | G1–G4, AC1–AC3 | Modelos y codec de identidad | 300 |
| M2 SQLite publication | R7 | SchemaStore `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48`, `_write` `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1893`; gap N2 | G1, AC3–AC5 | Transacciones de snapshots/CAS y proyecciones | 350 |
| M3 Engine adapters | R7 | pg boundary `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:356`, GoogleClient `packages/ai-parrot/src/parrot/interfaces/google.py:898`; gap N3 | G1/G3, AC6/AC11/AC12 | Enumeración completa y ejecución acotada | 650 |
| M4 Enrichment | R7 | `detect_communities` `packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py:623`, RapidFuzz manifest `packages/ai-parrot/pyproject.toml:70`; gap N4 | G2, AC7–AC9 | Inferencia/evidencia/LLM y proyección canónica | 350 |
| M5 Retrieval | R7 | SchemaPlaneService.search `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:319`; gap N5 | G2/G3, AC10 | Retrieval filtrado y caminos ambiguos | 220 |
| M6 SQL primitives | R7 | lineage `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130`, masking `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:30`; gap N6 | G3, AC13–AC15 | Extracción mínima + salida física y adaptadores | 250 |
| M7 Build and runtime | R7 | SchemaPlaneService `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:46`; gap N7 | G1/G3, AC4/AC11–AC17 | Coordinación, política, parámetros y presupuestos | 400 |
| M8 Tools and agent | R7 | AbstractToolkit `packages/ai-parrot/src/parrot/tools/toolkit.py:225`, DatabaseAgent.configure `packages/ai-parrot/src/parrot/bots/database/agent.py:198`; gap N8 | G3/G4, AC16/AC18 | Fachada de cinco tools y modo grafo | 180 |
| M9 Migration and Navigator | R7 | Ejemplo pg `packages/ai-parrot/examples/database/postgres_agent.py:65`; gap N9 | G4, AC19–AC21 | Migración host-only y agente demo | 200 |

Totals: 9 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 9 · deferred 8 · est. new LOC 2900.

Todas las filas son R7 por el trabajo restante: las piezas reutilizadas no cubren la nueva semántica completa. R3–R5 aportan JSON/base64/hashlib, SQLite, SQLGlot y algoritmos, pero no identidad física, permisos, CAS e integración de dominio. N1–N9 en §6 registran las búsquedas negativas. La cifra excluye código trasladado sin cambios, tests y documentación; no autoriza reimplementar las primitivas citadas.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Campos §2, codec v2, extra=forbid, errores §7 | — |
| M2 | yes | SQLite mismo archivo, CAS/transacción, cinco tablas + meta, API abajo | — |
| M3 | no | Firmas y protocolos fijados; adaptadores pg/Google v2 | Requiere revisión de límites y pruebas de interleavings, no solo escritura mecánica |
| M4 | yes | Score/margen, metadata-only, Louvain y presupuestos fijados | — |
| M5 | yes | Filtro antes de búsqueda/contexto; caminos acotados, sin cache nueva | — |
| M6 | no | Usos/salida separados, wrappers semánticos preservados | Extracción en frontera de seguridad necesita revisar equivalencia |
| M7 | no | Revalidación obligatoria, CAS, sin retry de ejecución | Integración de seguridad/frescura necesita revisión conjunta |
| M8 | yes | Cinco nombres exactos, argumentos públicos y modo excluyente | — |
| M9 | yes | Mapeo explícito, backup, fixture sintético etiquetado y demo opt-in | — |

### Module 1: Contracts and identity

- **Path**: CREATE `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py`.
- **Responsibility**: modelos §2, validación de configuración, referencia canónica, errores y límites. No I/O en constructores.
- **Depends on**: Pydantic y stdlib ya presentes.
- **Interface Skeleton**:

```python
# NEW graph_models.py; cada modelo de la tabla §2 se declara con sus campos y docstring de contrato.
class TableRef(BaseModel):
    """Identidad física completa, extra=forbid; nunca contiene DSN."""
    connection_id: str
    driver: Literal["pg", "bigquery"]
    database: str
    schema_name: str
    table: str
class GraphError(Exception):
    """Error saneado de dominio con code/message/details; sin valores sensibles."""
    def __init__(self, code: str, message: str, *, details: dict[str, str] | None = None) -> None:
        """Conservar código estable sin volcar errores del driver."""
def encode_table_id(ref: TableRef) -> str:
    """Codificar tupla JSON canónica como table:v2:base64url; preserva case y puntos."""
def decode_table_id(value: str) -> TableRef:
    """Rechazar encoding no canónico con invalid_identity."""
def encode_column_id(ref: ColumnRef) -> str:
    """Codificar tabla y path estructurado sin confundir puntos con separadores."""
```

Las declaraciones Pydantic restantes de §2 son parte del skeleton de M1: nombres, campos, tipos y restricciones allí descritos son vinculantes; no añaden métodos públicos.

### Module 2: Atomic graph storage

- **Paths**: MODIFY `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py`, `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py`.
- **Responsibility**: schema de extensión, snapshots coherentes, CAS y proyecciones wiki atómicas; denegar escrituras antiguas a un origin ya migrado.
- **Depends on**: M1.
- **Interface Skeleton**:

```python
class SchemaStore(SQLiteWikiStore):  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48
    """Mantener API existente y añadir autoridad de grafo dentro de schema.db."""
    async def initialize_graph(self) -> None:
        """Migración explícita de DDL graph_meta; nunca modificar un store read-only."""
    async def read_graph(self, connection_id: str) -> GraphSnapshot:
        """Leer una revisión en una transacción; graph_not_built si no existe."""
    async def publish_graph(self, snapshot: GraphSnapshot, *, expected_revision: int) -> RefreshReport:
        """CAS + hechos/anotaciones/proyecciones atómicas; revision_conflict revierte todo."""
    async def assert_legacy_write_allowed(self, origin: str) -> None:
        """Rechazar graph_managed_origin antes de sync/put_table/ingest_ddl antiguos."""
```

Las rutas legacy `replace_schema_slice`, `fold_ddl_table`, `put_table`, `ingest_ddl` y sync que escriban mediante SchemaStore/SchemaPlaneService en una partición migrada deben fallar con `graph_managed_origin`; no pueden invalidar la autoridad nueva. Sus firmas se conservan (verified: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:90`, `:148`, `:381`; store `:195`, `:226`). El precheck de servicio permite fallar temprano; la comprobación definitiva ocurre dentro de la misma transacción SQLite que cada escritura, para impedir carreras con migración/publicación. La publicación nueva usa helpers de esa transacción y no estas rutas protegidas. Sus lecturas conservan vistas compatibles para nombres representables. La migración no cambia globalmente IDs wiki de otras fuentes.

### Module 3: PostgreSQL and BigQuery adapters

- **Paths**: CREATE `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py`; MODIFY `packages/ai-parrot/pyproject.toml` para exponer en extra bigquery la dependencia aiogoogle ya declarada en el repo; MODIFY condicional `uv.lock`, compartido con M6 y reservado al task de integración.
- **Responsibility**: distinguir enumeración de búsqueda, facetas completas y ejecución con presupuestos; transportes estrictamente async.
- **Depends on**: M1. No nueva clase base/registry: dos clases concretas y dispatch cerrado en M7.
- **Interface Skeleton**:

```python
class PgGraphAdapter:
    """Componer PostgresToolkit privadamente; jamás exponer sus tools."""
    def __init__(self, connection: ConnectionSpec, limits: GraphLimits) -> None:
        """Configurar sin I/O; credenciales se resuelven desde credentials_env."""
    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Paginar catálogo completo con estados por faceta; no search_schema/limit=20."""
    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """SQL ya gobernado; readonly+misma sesión+locks+huellas antes/después; límites efectivos."""
    async def sample(self, snapshot: GraphSnapshot, policy: SamplePolicy, access: GraphAccess) -> dict[str, list[dict[str, Any]]]:
        """Sin I/O de filas si disabled; grants sample/project y bytes antes de valores al LLM."""
    async def close(self) -> None:
        """Cerrar recursos y cancelar trabajo propio de forma acotada."""
class BigQueryGraphAdapter:
    """Mismas cuatro firmas async y constructor que PgGraphAdapter; transporte GoogleClient v2."""
    def __init__(self, connection: ConnectionSpec, limits: GraphLimits) -> None:
        """Exigir billing_project/location/max_bytes_billed; lazy import del extra bigquery."""
    async def scan(self, targets: tuple[TableRef, ...] | None = None) -> CatalogScan:
        """Paginar todos los datasets; tables.get conserva constraints, fields y etag."""
    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Dry-run/jobs.insert/getQueryResults/cancel; detectar drift, sin garantía DDL atómica."""
    async def sample(self, snapshot: GraphSnapshot, policy: SamplePolicy, access: GraphAccess) -> dict[str, list[dict[str, Any]]]:
        """Lectura parametrizada autorizada y acotada; sin SELECT * ni muestras persistidas."""
    async def close(self) -> None:
        """Cerrar GoogleClient; cancelar/reconciliar jobs propios sin falsear cancelación."""
```

`scan` no usa conexiones con rol de escritura. Pg introspecciona pg_catalog con parámetros y arrays ordenados de constraints; errores no se convierten en listas vacías. El código SQL de hooks se reutiliza sin copiar el constructor que pierde FKs. BigQuery `driver` sigue siendo bigquery aunque el transporte de este flujo sea GoogleClient async; no se presupone que el wrapper asyncdb soporte límites de job que no expone.

### Module 4: Ontology, inference and communities

- **Path**: CREATE `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py`.
- **Responsibility**: reglas §2, llamadas estructuradas presupuestadas y proyección para el algoritmo existente.
- **Depends on**: M1.
- **Interface Skeleton**:

```python
class GraphEnricher:
    """Enriquecer hechos comprobados; jamás cambiar identidad, permisos o columnas."""
    def __init__(self, taxonomy: Taxonomy, limits: GraphLimits, client: AbstractClient | None, model: str | None) -> None:
        """LLM mediante AbstractClient; sin proveedor directo ni sesiones propias."""
    async def enrich(self, candidate: GraphSnapshot, previous: GraphSnapshot | None, *, samples: dict[str, list[dict[str, Any]]] | None = None) -> GraphSnapshot:
        """Preservar humanos, cachear sin cambios, registrar incertidumbre y pending por fallo LLM."""
def infer_relations(tables: tuple[TableNode, ...], taxonomy: Taxonomy, limits: GraphLimits) -> tuple[RelationRecord, ...]:
    """Pares tipados, score/margen y claves compuestas; ambiguos no ejecutables."""
def build_communities(snapshot: GraphSnapshot) -> tuple[CommunityRecord, ...]:
    """Proyección canónica a detect_communities(..., algorithm='louvain', write_back_to_nodes=False)."""
```

Trabajo CPU pesado en proceso, no threads; no crear un subsistema de jobs nuevo. El LLM no recibe todo el catálogo en cada pregunta. No regenerar descripciones de communities cuando su soporte y versión no cambiaron.

### Module 5: Authorized graph retrieval

- **Path**: CREATE `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py`.
- **Responsibility**: búsqueda por dominio, caminos con bridges, descripción de tabla y contexto visible; sin I/O remoto.
- **Depends on**: M1, M2.
- **Interface Skeleton**:

```python
class GraphRetriever:
    """Filtrar antes de ranking/contexto y preservar un snapshot consistente."""
    def __init__(self, store: SchemaStore, limits: GraphLimits) -> None:
        """Usar store existente; no mantener otro catálogo autoritativo."""
    async def retrieve(self, request: RetrievalRequest, access: GraphAccess) -> GraphContext:
        """Devolver contexto de una conexión o needs_clarification sin revelar objetos ocultos."""
    async def describe(self, table_id: str, access: GraphAccess) -> TableNode:
        """Validar identidad y filtrar columnas/anotaciones; desconocido y prohibido no filtran detalles."""
```

### Module 6: Shared SQL analysis

- **Paths**: CREATE `packages/ai-parrot/src/parrot/security/sql_analysis.py`; MODIFY `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py`, `masking.py`; MODIFY `packages/ai-parrot/pyproject.toml` SQLGlot a `>=30.1,<31` (rango ya presente en semantic); MODIFY condicional `uv.lock`, compartido con M3 y reservado al task de integración.
- **Responsibility**: extraer resolución física de columnas y proyecciones finales; no mover políticas, máscara, PBAC o RLS. El guard existente de semantic conserva su comportamiento; M7 aplica el subconjunto positivo para el grafo usando los resultados comunes.
- **Depends on**: librería SQLGlot; sin dependencia de M1 ni semantic.
- **Interface Skeleton**:

```python
class SqlAnalysisError(ValueError):
    """Código estable de análisis; adaptadores traducen a errores de su dominio."""
    def __init__(self, code: str, message: str) -> None:
        """Sin SQL/valores sensibles en el mensaje."""
class PhysicalColumnUse(BaseModel):
    """Referencia física por componentes, nunca nombres concatenados ambiguos."""
    table_parts: tuple[str, ...]
    column_path: tuple[str, ...]
    context: str
class SqlAnalysis(BaseModel):
    """AST calificado y lineage físico; AST interno no serializable para el LLM."""
    tree: Any
    uses: tuple[PhysicalColumnUse, ...]
    outputs: dict[str, tuple[PhysicalColumnUse, ...]]
def analyze_sql(sql: str, *, dialect: str, schema: dict[str, Any]) -> SqlAnalysis:
    """Una sentencia, schema explícito, aliases/CTEs/subqueries; unresolved_lineage deniega."""
def resolve_qualified_uses(tree: exp.Expression, *, schema: dict[str, Any]) -> tuple[PhysicalColumnUse, ...]:
    """Resolver un AST ya calificado sin reescribir nodos de masking/RLS."""
def resolve_output_dependencies(tree: exp.Expression, *, schema: dict[str, Any]) -> dict[str, tuple[PhysicalColumnUse, ...]]:
    """Columnas que alimentan cada salida final, incluidas expresiones/ventanas/subqueries."""
# Wrappers conservan firmas y tipos históricos:
def resolve_column_uses(tree: exp.Expression, schema: PhysicalSchema) -> list[ColumnUse]:
    """Delegar y traducir errores preservando contrato semantic."""
    # verified: packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130
def apply_masks(tree: exp.Expression, uses: list[ColumnUse], policy: ModelPolicy, roles: frozenset[str], dialect: str) -> tuple[exp.Expression, tuple[str, ...], set[int]]:
    """Preservar firma/mutación/errores; delegar solo análisis de dependencias físicas."""
    # verified: packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:85
```

`masking.apply_masks` conserva firma y semántica, delegando solo resolución de dependencias. Se mantiene la resolución interna que sus callers necesiten hasta adaptar ambos archivos en el mismo task; no quedan imports privados rotos. Los nuevos modelos de analysis viven en ese módulo, no en graph_models. Las pruebas semánticas existentes deben pasar sin debilitar expectativas.

### Module 7: Explicit build and governed runtime

- **Paths**: CREATE `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py`, `graph_runtime.py`.
- **Responsibility**: construir/refrescar fuera del agente; revalidar cada ejecución; intersectar permisos y comprobar relaciones del AST.
- **Depends on**: M1, M2, M3, M4, M5, M6.
- **Interface Skeleton**:

```python
class DatabaseGraphService:
    """Administración host-only; no se registra como AbstractToolkit."""
    def __init__(self, store: SchemaStore, connections: tuple[ConnectionSpec, ...], limits: GraphLimits, enricher: GraphEnricher) -> None:
        """Conexiones únicas, referencias de entorno y límites obligatorios."""
    async def build(self, connection_id: str, *, sample_policy: SamplePolicy, access: GraphAccess) -> RefreshReport:
        """Build explícito; presupuestos, completitud, mínimos permisos y CAS atómico."""
    async def refresh(self, connection_id: str, *, table_ids: tuple[str, ...] = (), sample_policy: SamplePolicy, access: GraphAccess) -> RefreshReport:
        """Refresh manual incremental; sin borrados por fallos parciales ni muestras implícitas."""
    async def close(self) -> None:
        """Liberar adaptadores propios sin detener conexiones de otros servicios."""
class GraphQueryRuntime:
    """Frontera única de retrieval/validación/ejecución para el agente."""
    def __init__(self, store: SchemaStore, connections: tuple[ConnectionSpec, ...], limits: GraphLimits, access_provider: Callable[[], Awaitable[GraphAccess]]) -> None:
        """No aceptar contextos anónimos ni políticas provenientes del LLM."""
    async def context(self, request: RetrievalRequest) -> GraphContext:
        """Reautorizar y recuperar snapshot filtrado; no reconstruir al primer uso."""
    async def describe(self, table_id: str) -> TableNode:
        """Reautorizar estructura; sin datos de muestra."""
    async def validate(self, request: QueryRequest) -> ValidationReport:
        """AST, dominio, joins, usos/salidas, funciones y parámetros; no ejecuta SQL de usuario."""
    async def execute(self, request: QueryRequest) -> ExecutionResult:
        """Repetir todas las comprobaciones; frescura viva y presupuesto antes de datos; sin retry ciego."""
    async def close(self) -> None:
        """Cerrar recursos; pending jobs mantienen evidencia saneada de cancelación."""
```

M7 valida todo payload de driver y LLM antes de publicar; ninguna excepción inesperada se transforma en permiso. No usa `ValidationReport.valid` como autorización. Los locks/concurrencia se adquieren por connection_id; cancelar una petición no cancela jobs de otras.

### Module 8: Agent tools and integration

- **Paths**: CREATE `packages/ai-parrot-tools/src/parrot_tools/graph_database.py`; MODIFY `packages/ai-parrot/src/parrot/bots/database/agent.py`.
- **Responsibility**: cinco herramientas, esquema mínimo, registro excluyente y ciclo de vida.
- **Depends on**: M1, M7.
- **Interface Skeleton**:

```python
class GraphDatabaseToolkit(AbstractToolkit):
    """Composición de runtime; no hereda SQLToolkit ni sus rutas alternativas."""
    tool_prefix: str = "graphdb"
    def __init__(self, runtime: GraphQueryRuntime, **kwargs: Any) -> None:
        """Runtime del host; prefijo/separador finales fijos y lista de tools comprobada."""
    async def search_tables(self, question: str, connection_id: str | None = None) -> GraphContext:
        """Buscar tablas/categorías y bridges autorizados; aclarar conexión ambigua."""
    async def describe_table(self, table_id: str) -> TableNode:
        """Describir columnas visibles y permisos de uso, sin muestrear filas."""
    async def plan_join(self, connection_id: str, table_ids: list[str], question: str = "") -> GraphContext:
        """Obtener caminos con evidencia; ambiguos no se presentan como ejecutables."""
    async def validate_query(self, request: QueryRequest) -> ValidationReport:
        """Validar SQL sin ejecutarlo; el informe no habilita ejecución posterior."""
    async def execute_query(self, request: QueryRequest) -> ExecutionResult:
        """Revalidar y ejecutar lectura acotada; nunca aceptar política/límites del usuario."""
# DatabaseAgent.__init__ mantiene parámetros existentes y añade keyword-only graph_runtime:
# verified: packages/ai-parrot/src/parrot/bots/database/agent.py:129
class DatabaseAgent(BasicAgent):
    """graph_runtime: GraphQueryRuntime | None = None, excluyente con toolkits/schema_plane legacy."""
    def __init__(self, name: str = "DatabaseAgent", toolkits: Optional[List[DatabaseToolkit]] = None, default_user_role: UserRole = UserRole.DATA_ANALYST, vector_store: Optional[AbstractStore] = None, redis_url: Optional[str] = None, retry_config: Optional[QueryRetryConfig] = None, cache_ttl_by_completeness: Optional[Dict[int, int]] = None, *, schema_plane: Any = None, graph_runtime: GraphQueryRuntime | None = None, **kwargs: Any) -> None:
        """Agregar solo graph_runtime al contrato existente; rechazar combinación con toolkits/schema_plane."""
        # verified: packages/ai-parrot/src/parrot/bots/database/agent.py:129
    async def configure(self, app: Any = None) -> None:
        """En modo grafo registrar solo cinco tools y prompt de grafo; no iniciar router legacy."""
        # verified: packages/ai-parrot/src/parrot/bots/database/agent.py:198
    async def cleanup(self) -> None:
        """Cerrar runtime y delegar cleanup del padre exactamente una vez."""
        # verified: packages/ai-parrot/src/parrot/bots/database/agent.py:341
    async def ask(self, question: str, user_role: Optional[UserRole] = None, database: Optional[str] = None, context: Optional[str] = None, output_components: Optional[Union[str, OutputComponent]] = None, output_format: Optional[Any] = None, session_id: Optional[str] = None, user_id: Optional[str] = None, structured_output: Optional[Any] = None, output_mode: Optional[OutputMode] = None, **kwargs: Any) -> AIMessage:
        """Preservar firma; modo grafo delega al padre sin router/retry legacy ni permisos del prompt."""
        # verified: packages/ai-parrot/src/parrot/bots/database/agent.py:413
```

Nombres finales exactos: `graphdb_search_tables`, `graphdb_describe_table`, `graphdb_plan_join`, `graphdb_validate_query`, `graphdb_execute_query`. `get_tools()` no debe descubrir close/build/refresh/sample/execute_sql/fetch/CRUD. El runtime se cierra desde el hook privado `_close` del toolkit o propietario, con ownership único e idempotencia. `DatabaseAgent.ask` en modo grafo delega al camino del padre con estas herramientas y contexto host; no entra en el retry/router antiguo. `conversation`, `invoke`, `ask_stream` siguen llamando a ask como hoy. El prompt exige evidence, usa QueryRequest parametrizada y explica `needs_clarification` sin inventar resultados. `user_role` de presentación nunca otorga permisos.

### Module 9: One-shot migration, demo and docs

- **Paths**: CREATE `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py`, `packages/ai-parrot/examples/database/navigator_graph_agent.py`, `wiki/bots/graph-database-toolkit.md`; MODIFY `packages/ai-parrot/examples/database/postgres_agent.py`, `.github/workflows/ci.yml`.
- **Responsibility**: respaldo/mapeo explícito, invalidación de caches, caso Navigator y documentación operativa.
- **Depends on**: M1, M2, M7, M8.
- **Interface Skeleton**:

```python
async def migrate_schema_graph(store: SchemaStore, mapping: dict[str, ConnectionSpec], *, backup_path: Path) -> MigrationReport:
    """Backup SQLite consistente a ruta nueva, mapeo origin→conexión inequívoco, migración transaccional e idempotente."""
async def main() -> None:
    """Demo Navigator opt-in: configuración/credenciales de entorno, metadata-only y cinco tools; sin permisos inventados."""
# verified: packages/ai-parrot/examples/database/postgres_agent.py:65
# main existente conserva firma y migra su configuración al mismo recorrido.
```

El migrador conserva anotaciones humanas, reescribe referencias de la porción migrada, marca metadata sin identidad/facetas completas como rebuild_required y no copia muestras antiguas. No crea una generación ejecutable sin build vivo. No modifica la base remota ni migra agentes persistidos externos automáticamente. Si falta mapping o backup ya existe, deniega sin mutación. La demo exige archivo de política/limites y mapeo del fixture live proporcionados por el operador; no usa la pregunta para habilitar permisos. Se conecta con `schemas=("auth","navigator")` y GraphLimits del perfil sintético (§8), y su prompt de dominio contiene solo las reglas de negocio de §8, sin tablas ni joins. El ejemplo sintético es runnable sin credenciales mediante fixtures y cliente simulado, etiquetado expresamente como sintético.

CI añade al job PostgreSQL existente una ejecución del archivo `test_graph_connector_contracts.py` con `GRAPH_DATABASE_TEST_PG_DSN` apuntando al servicio del job. Las pruebas reales pg crean schema/rol descartables con credenciales de fixture; no usan la cuenta administradora para consultas del agente. En ejecución local sin esa variable los casos pg reales se omiten explícitamente, pero la aceptación exige evidencia CI sin omisiones en esos casos. No se crea otro servicio ni otro workflow.

## 4. Test Specification

### Unit Tests

| Test group / file | Module | Comportamientos obligatorios |
|---|---|---|
| `test_graph_models.py` | M1 | Round-trip IDs con puntos/case/proyectos; inválidos, límites ausentes/cero, parámetros tipados, same-name/different-connection |
| `test_graph_store.py` | M2 | CAS concurrente; rollback/cancelación; snapshot consistente; borrar FK retirada; preservar fallos/overrides; rechazo de writes legacy |
| `test_graph_adapters.py` | M3 | Producción paginada >20 tablas/múltiples datasets; constraints compuestas y facetas fallidas; pg usa misma sesión; BQ bodies/jobs/cancel/estado desconocido |
| `test_graph_enrichment.py` | M4 | epson.sales→Sales; LLM inválido/fallo/budget; inferidas sin FK y alternativas ambiguas; claves compuestas; singleton/vacío; shuffle/restart/idempotencia |
| `test_graph_retrieval.py` | M5 | Bridge no lexical; dos conexiones; orden estable; tabla oculta no aparece en community/clarificación; use-only sin muestras |
| `test_sql_analysis.py` | M6 | Aliases/CTE/CASE/CAST/ventanas/subquery; salida vs uso interno; columnas no resueltas; identificadores con puntos |
| `test_graph_runtime.py` | M7 | DDL/DML/comandos/UNION/UDF/federación denegados; permisos fail-closed; cambio de sujeto/política/generación; joins sin evidencia; drift; sampling disabled sin filas |
| `test_graph_database.py` | M8 | Nombres y JSON schemas reales; cinco tools exactos; SQL directo siempre gobernado; exclusión de admin/CRUD; presupuesto no inyectable |
| `test_graph_agent.py` | M8 | Configure idempotente, ask/invoke/stream sin router ni retry legacy, cleanup sin fugas, graph_runtime/toolkits incompatibles |
| `test_graph_migration.py` | M9 | Backup existente/alias ambiguo fallan sin mutación; restart/idempotencia; anotaciones humanas; sin muestras importadas |

### Integration Tests

| Test | Description |
|---|---|
| `test_graph_navigator.py` | Fixture sintético con la estructura real de §8: `navigator.modules`/`client_modules`/`modules_groups` y `auth.groups`/`user_groups`/`users`. Dos grupos conceden acceso a la misma persona, que aparece sin duplicados; otro grupo no concede. Tres personas con user_id internos esperados; solo los nombres son proyectables. Cada flag inactivo de la cadena excluye su caso. Un superusuario sin concesión aparece solo en la lista separada. Un slug repetido en dos programas provoca aclaración. Variante con FKs y variante sin FKs |
| `test_graph_connector_contracts.py` | Camino de producción de adaptadores contra pg de fixture y HTTP BigQuery simulado; no sobrescribir describe_table ni fabricar FKs en el test double |
| `test_graph_connector_contracts.py` | Interleavings DDL entre preflight/ejecución/postflight, timeout/cancelación, budgets, bloqueo antes de submit y descarte después; mismo jobId en respuesta incierta |
| Regresión de semantic | Ejecutar tests existentes de lineage/masking/positive guard; wrappers preservan tipos de errores, RLS/masking y firmas |

El fixture replica nombres, tipos y claves del volcado del 2024-01-15 (evidencia estática, no live); sus filas son sintéticas. Conserva los tipos mixtos integer/bigint de `group_id` para que la compatibilidad de tipos no se reduzca a igualdad estricta. La variante sin FK conserva las columnas `module_id`, `group_id`, `user_id` y las PKs de destino: evidencia suficiente para el score. `modules_groups` conserva su PK de cuatro columnas y la clave compuesta `(client_id, program_id, module_id)` hacia `client_modules`, que ejercita pares compuestos. Otra variante añade destinos indistinguibles y debe pedir aclaración. Antes de declarar exitosa la prueba live, el operador revalida el esquema actual y aporta el conjunto esperado de personas.

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py
- packages/ai-parrot/tests/security/test_sql_analysis.py
- packages/ai-parrot/tests/bots/database/test_graph_agent.py
- packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py
- packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py
- packages/ai-parrot-tools/tests/test_graph_database.py
- packages/ai-parrot-semantic/tests/test_lineage.py
- packages/ai-parrot-semantic/tests/test_masking.py
- packages/ai-parrot-semantic/tests/test_positive_guard.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_store.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_service.py
markers: none

### Test Data / Fixtures

Los doce paths graph/sql_analysis son archivos nuevos declarados en §6; no se ejecutan durante la autoría del spec. Los cinco restantes son regresiones existentes verificadas. El task que crea cada módulo crea también sus tests; el contrato completo se exige antes de integración final. No hay operandos de LLM real ni descubrimiento de suites por directorio. Usar venv compartido y PYTHONPATH con core/tools/semantic en worktree; logs en artifacts/logs.

- SQLite temporal real; sin servicios externos para tests de catálogo/seguridad.
- PG de fixture reproducible para comprobar SQL real, locks y parámetros; sin acceso a Navigator productivo. Reutilizar el servicio del job `test-ontology-pg` de `.github/workflows/ci.yml:353`, con fixture bajo el archivo de integración declarado y variable `GRAPH_DATABASE_TEST_PG_DSN`; no crear una dependencia nueva para ello.
- BigQuery API simulada por respuestas de transporte GoogleClient, paginación y estados de jobs reales del protocolo; tests live separados manualmente.
- Cliente AbstractClient simulado con respuestas estructuradas deterministas y contadores de llamadas/muestras.
- Benchmark sintético 100 tablas y 1 000 relaciones: assert límites de candidatos/hops/contexto y ausencia de comparación global cuadrática, no un SLO temporal inventado.

No se declara plan `parrot-e2e`: estos son tests pytest de integración y una exploración live opt-in; no se fabrican node IDs de un gate E2E que todavía no existe.

## 5. Acceptance Criteria

- [ ] AC1: Solo pg y BigQuery como motores de consulta; SQLite como almacenamiento; type feature/base dev y opción A respetados.
- [ ] AC2: Identidad completa reversible; una conexión/driver/database por SQL, varios schemas permitidos; generación de conexión invalida contextos.
- [ ] AC3: Misma schema.db autoritativa, sin DSN/secretos/muestras; readers ven una revisión consistente.
- [ ] AC4: Build explícito y refresh manual incremental, CAS, idempotencia y ausencia de borrados por scans incompletos/fallidos.
- [ ] AC5: Snapshot/anotaciones/aristas/proyecciones/communities publican o revierten juntas; writer legacy no altera porción migrada.
- [ ] AC6: Enumeración completa pg/BQ y facetas comprobadas; PK/FK compuestas no se pierden; >20 tablas/múltiples datasets cubiertos.
- [ ] AC7: Categorías fuzzy/LLM y descripciones breves con procedencia; taxonomía ampliable y deduplicada; fallos LLM explícitos sin inventar hechos.
- [ ] AC8: Joins inferidos utilizables con evidencia/confianza; categoría sola no basta; ambigüedad y fan-out desconocido se aclaran.
- [ ] AC9: Communities reproducibles bajo versión/configuración fijadas; explicaciones referenciadas; vacío/aislados soportados.
- [ ] AC10: Retrieval incluye bridges, respeta límites y filtra permisos antes de contexto/resúmenes; nunca mezcla conexiones.
- [ ] AC11: Schema drift detectado antes del envío bloquea; detectado después descarta datos; fallo de frescura deniega; sin reparación/ejecución automática.
- [ ] AC12: Filas/bytes/tiempo/concurrencia efectivos y no ampliables por LLM; pg en sesión readonly; BQ máximo bytes y ciclo de job con cancelación honesta.
- [ ] AC13: SQLGlot obligatorio; una SELECT soportada, calificada con schema; fuera del subconjunto deniega sin fallback regex.
- [ ] AC14: Permisos separados project/use/sample; IDs use-only no salen mediante expresiones/aliases/CTEs; usos desconocidos y contexto ausente deniegan.
- [ ] AC15: Cada JOIN coincide con relación elegible; parámetros tipados y exactos; ninguna función/fuente no autorizada.
- [ ] AC16: Exactamente cinco herramientas en agente grafo; CRUD/fetch/EXPLAIN/admin/refresh ausentes; ejecutar siempre revalida.
- [ ] AC17: Metadata-only por defecto incluso en error/retry; muestreo explícito aplica política antes de leer y no persiste valores.
- [ ] AC18: DatabaseAgent modo grafo integra configure/ask/cleanup y rutas invoke/stream sin bypass; modo legacy nunca aparece como fallback en esa sesión.
- [ ] AC19: Migración única con backup/mapping validado e idempotencia; ejemplo pg actualizado y agente Navigator nuevo; otros consumidores CRUD no se eliminan por nombre.
- [ ] AC20: El fixture Navigator determinista, con y sin FKs, responde las personas correctas sin duplicados y explica los joins. Aplica las reglas de §8: todos los flags activos de la cadena y los superusuarios en una lista separada. Un caso ambiguo (de esquema o de slug) pide aclaración. La prueba live queda documentada como pendiente hasta que el operador revalide el esquema actual y aporte el conjunto esperado.
- [ ] AC21: Documentation de §10 existe; tests declarados y regresiones pasan; ningún símbolo público, archivo o dependencia fuera de §3/§6/§7 sin actualizar spec.

## 6. Codebase Contract

**Verification base commit**: `06c0f0c913ed97f6d255dced31f4235dffbee761` (dev). Verificación estática el 2026-12-02; sin consultas live ni imports con configuración. El bloque siguiente conserva íntegro Code Context del brainstorm; su HEAD es la evidencia histórica, y los anchors se revalidan para este spec. La reserva FEAT-938 cambia el ledger remoto, no estas fuentes.

Investigación de fuentes en `dev`, HEAD observado `4ce9b02b2ce4fc7b6d2501c7bb61971ff03ea9f3`. Wiki consultada antes de scans: `file:wiki/bots/database-agent.md` y `file:sdd/specs/databasetoolkit.spec.md`. Las rutas y contratos se comprobaron contra el código actual porque la wiki conserva nombres históricos. Verificación estática inline en Codex; no se ejecutaron imports con efectos de configuración ni consultas live.

### User-Provided Code

No se proporcionó código. Los únicos objetos físicos confirmados por el usuario son database `navigator`, tablas `navigator.modules`, `navigator.modules_groups` y valor `mso_jobs`. El resto del recorrido es semántico y debe descubrirse. Las dos rondas completas quedan reflejadas en Constraints y Open Questions.

### Verified Codebase References

#### Classes & Signatures

| Referencia leída | Firma o contrato verificado | Consecuencia |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:82` | `class DatabaseToolkit(AbstractToolkit, ABC)` | Base de toolkits por motor, distinta de DatabaseQueryToolkit |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:97` | `async def search_schema(self, search_term: str, schema_name: Optional[str] = None, limit: int = 10) -> List[TableMetadata]` | Retrieval actual por identificadores/cache |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:172` | `async def describe_table(self, schema: str, table: str) -> Optional[TableMetadata]` | Consulta cache antes de introspectar; no usar como prueba independiente de frescura |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:205` | `async def generate_query(self, natural_language: str, target_tables: Optional[List[str]] = None, query_type: str = "SELECT") -> str` | Prepara skeleton/contexto; no es un compilador NL→SQL completo |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:297` | `async def execute_query(self, query: str, limit: int = 1000, timeout: int = 30) -> Union[QueryExecutionResponse, RetryContext]` | Guardia de seguridad en entrada; retry puede pedir muestras en línea 372 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:520` | `async def validate_query(self, sql: str) -> Dict[str, Any]` | Extrae FROM/JOIN por regex; no hay calificación completa de columnas aquí |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:991` | `async def _build_table_metadata(self, schema: str, table: str, table_type: str, comment: Optional[str] = None) -> Optional[TableMetadata]` | Consulta columnas/PK/UNIQUE; construye `foreign_keys=[]` en línea 1074 |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py:291` | `def _get_foreign_keys_query(self, schema: str, table: str) -> tuple[str, tuple]` | Hook pg_catalog con arrays ordenados de columnas; no está llamado en el constructor común leído |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/bigquery.py:162` | `async def _acquire_asyncdb_connection(self) -> AsyncIterator[Any]` | Devuelve wrapper asyncdb, no cliente nativo; no copiar la frontera pg sin adaptar |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:90` | `async def sync(self, origin: str, *, tables: Optional[list[str]] = None, changed_only: bool = False, dsn_resolver: Optional[Callable[[str], str]] = None, toolkit: Any = None) -> SyncReport` | Base reutilizable; ramas de actualización deben evolucionar a snapshot coherente |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:292` | `async def neighbors(self, ref: str, *, depth: int = 1, rel: Optional[str] = "references") -> list[dict[str, Any]]` | Ya existe recorrido de relaciones con pares derivados de fk_target |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:319` | `async def search(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]` | Reutiliza FTS y búsqueda de columnas |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48` | `class SchemaStore(SQLiteWikiStore)` | Extensión SQLite existente con tabla lateral de columnas |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py:623` | `def detect_communities(graph: rustworkx.PyDiGraph, nodes: list[UniversalNode], resolution: float = 1.0, seed: int = 42, signal_config: SignalRelevanceConfig \| None = None, embedder: object \| None = None, write_back_to_nodes: bool = True, algorithm: str = "leiden") -> CommunitiesResult` | Elegir Louvain explícito evita depender de extras Leiden |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py:154` | `SQLitePersistence.__init__(self, db_dir: Path) -> None` | Backend existente para opción B; crea DB por tenant |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130` | `def resolve_column_uses(tree: exp.Expression, schema: PhysicalSchema) -> list[ColumnUse]` | Resuelve scopes y usos físicos; ligado hoy a modelos semánticos |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/guard.py:93` | `def check_and_limit(self, tree: exp.Expression, *, trusted_nodes: set[int] \| None = None) -> exp.Expression` | Guardia positiva; admite raíz Select, no todos los SQL posibles |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py:152` | `async def govern(self, sql: str, *, model: LoadedModel, ctx: PermissionContext \| None, roles: frozenset[str]) -> GovernedQuery` | Pipeline existente; no equivale a un validador genérico enchufable sin adaptación |

#### Verified Imports

Exports y módulos verificados estáticamente, sin afirmar un smoke import de runtime:

- `from parrot.bots.database import DatabaseAgent, PostgresToolkit`: exports en `packages/ai-parrot/src/parrot/bots/database/__init__.py:38`; uso real en `packages/ai-parrot/examples/database/postgres_agent.py:75`.
- `from parrot.bots.database.toolkits import DatabaseToolkit, SQLToolkit, BigQueryToolkit`: imports en `packages/ai-parrot/src/parrot/bots/database/toolkits/__init__.py:9`.
- `from parrot.knowledge.wiki.schema import SchemaPlaneService, SchemaStore`: exports lazy en `packages/ai-parrot/src/parrot/knowledge/wiki/schema/__init__.py:26`.
- `from parrot.tools.databasequery import DatabaseQueryToolkit`: export en `packages/ai-parrot/src/parrot/tools/databasequery/__init__.py:28`.
- `from sqlglot.optimizer.qualify import qualify`: import existente en `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py:16`; uso con esquema en línea 199.

#### Key Attributes & Constants

- `TableMetadata.foreign_keys`, `unique_constraints`, `sample_data`: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/table_metadata.py:32`. Modelo actual dataclass; los nuevos contratos serán Pydantic v2, sin convertir todas las estructuras históricas por defecto.
- `SchemaSourceConfig.alias`, `dialect`, `dsn_env`, `allowed_schemas`, `include_samples`: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py:12`; no contiene actualmente campos explícitos connection_id/database/driver separados.
- `TableRecord.origin`, `dialect`, `metadata`, `content_hash`, `introspected_at`: mismo archivo, línea 48. Identidad actual `table:<origin>/<schema>.<table>` en `packages/ai-parrot/src/parrot/knowledge/wiki/schema/ids.py:27`.
- `DatabaseAgent` deriva `tk_id` de tipo/schema en `packages/ai-parrot/src/parrot/bots/database/agent.py:250` y conecta `cache_partition.plane` en línea 268; debe evolucionar para distinguir conexiones homónimas.
- `SchemaPlaneService.sync` añade aristas en la rama incremental, `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:140`; el nuevo refresh debe reemplazar relaciones retiradas y no borrar fallos parciales.
- `ColumnUse.context` diferencia projection/where/having/join/group_by/order_by/window/derived: `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:16`; `enforce_usage_rights` comprueba permisos de uso en línea 161.
- `QueryValidator.validate_sql_ast` cae a regex sin SQLGlot: `packages/ai-parrot/src/parrot/security/query_validator.py:212`; ese fallback no satisface el nuevo contrato.
- Dependencias verificadas: `packages/ai-parrot/pyproject.toml:54` (Pydantic), `:70` (RapidFuzz), `:137` (asyncdb), `:192` (SQLGlot), `:206` (rustworkx/networkx/aiosqlite), `:238` (extra db), `:246` (BigQuery). `packages/ai-parrot-semantic/pyproject.toml:12` fija su rango SQLGlot. `packages/ai-parrot-tools/pyproject.toml:28` depende de core.

### Does NOT Exist (Anti-Hallucination)

- No se encontraron `GraphDatabaseToolkit`, `DatabaseGraphService` ni `join_candidates` en los scopes buscados: `packages/ai-parrot/src/parrot/bots/database/`, `packages/ai-parrot/src/parrot/knowledge/wiki/schema/`, `packages/ai-parrot-tools/src/parrot_tools/`. Son conceptos propuestos, no APIs existentes.
- El `DatabaseToolkit` histórico de FEAT-062 no es el export actual de `parrot.tools.databasequery`: este se llama `DatabaseQueryToolkit`. Evitar copiar rutas históricas de la wiki.
- No existe en `SchemaSourceConfig`/`TableRecord` leído la identidad completa acordada. El alias origin no demuestra por sí solo database y driver.
- La extracción FK existe como hook PostgreSQL, pero no se verificó un llenado efectivo de foreign_keys en el recorrido común leído; no declarar que el grafo ya recibe FKs completas.
- No se halló un fixture `mso_jobs`/`modules_groups` en `packages/ai-parrot/examples/` o `packages/ai-parrot/tests/`. No se ha inspeccionado la base Navigator live. Su esquema de membresías sí se verificó estáticamente: `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py:337` documenta la cadena, `:365-369` hace el join `auth.user_groups → auth.groups`, `:374` trata group_id 1 como superusuario y `:414-418` filtra `navigator.modules_groups` por `active`. Las claves y constraints vienen del volcado de producción del 2024-01-15 citado en §8.
- El `NodeKind` actual leído en `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py:36` no declara `TABLE`/`COLUMN`; una proyección a GraphIndex requiere adaptador o evolución explícita.
- La capa semántica sí implementa lineage y derechos de uso; lo ausente es su integración genérica con este recorrido DatabaseToolkit, no esas capacidades en todo el repositorio.

### Additional Verified Contracts for Option A

| Anchor | Verified contract / consequence |
|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/store.py:1893` | `_write` usa BEGIN IMMEDIATE; M2 reutiliza una única transacción y no hace commits anidados |
| `packages/ai-parrot/src/parrot/bots/database/toolkits/base.py:356` | `_acquire_asyncdb_connection` entrega engine; M3 mantiene la sesión pg durante locks, huellas y query |
| `packages/ai-parrot/src/parrot/interfaces/google.py:898` | `execute_api_call(service_name, api_name, method_chain, version=None, **kwargs)` descubre API y llama async con credenciales; BigQuery usa versión v2 explícita |
| `packages/ai-parrot/src/parrot/interfaces/google.py:1248` | `close` cierra GoogleClient; recursos del adaptador tienen propietario único |
| `packages/ai-parrot/src/parrot/clients/base.py:2016` | `ask` admite structured_output, max_tokens y use_tools; no se presupone contador de tokens público adicional |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:30` | `_projection_lineage` resuelve dependencias de salida; extracción limitada mantiene `apply_masks` en línea 85 |
| `packages/ai-parrot/src/parrot/tools/toolkit.py:575` | `_generate_tools` descubre async públicos; la lista real registrada debe comprobarse, no inferirse por nombres |
| `packages/ai-parrot/src/parrot/bots/database/agent.py:413` | `ask` mantiene firma; su rama grafo debe evitar router/retry legacy; invoke/stream actuales en líneas 691/695 |
| `packages/ai-parrot/src/parrot/auth/dataplane_guard.py:45` | DataPlanePolicyGuard contiene comportamiento fail-open; no satisface GraphAccess sin validación adicional |
| `packages/ai-parrot/tests/integration/knowledge/wiki/test_schema_plane_e2e.py:24` | Fixture SQLite sustituye introspección/FKs; no prueba el adaptador pg de producción |
| `.github/workflows/ci.yml:353` | Job test-ontology-pg contiene PostgreSQL efímero; añadir paso/variable para tests reales M3, sin un nuevo workflow |

Se releyeron los contratos anteriores, los exports históricos y los cinco archivos de regresión enumerados en §4. La extracción no cambia imports públicos de semantic ni métodos de SchemaPlaneReader. No se toca el helper del servidor: su contrato legacy se conserva fuera del modo grafo; si aparece un consumidor nuevo en la descomposición, actualizar spec antes de ampliar alcance.

### Does NOT Exist — Necessity Ladder Evidence

Búsquedas sobre código real (no specs); exit 1 significa ausencia, no fallo de herramienta. Los componentes similares se abrieron antes de concluir los gaps. R2 se reutiliza parcialmente en cada módulo; no se inventan APIs existentes para completar los contratos.

- **N1 (M1)**: `rg -n 'class (TableRef|ConnectionSpec|GraphSnapshot)\b' packages/ai-parrot/src/parrot/knowledge/wiki/schema` → sin coincidencias (exit 1). Modelos existentes no tienen identidad completa ni revisiones; stdlib/Pydantic validan, no definen el dominio. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N2 (M2)**: `rg -n '(publish_graph|read_graph|expected_revision)' packages/ai-parrot/src/parrot/knowledge/wiki/schema` → sin coincidencias (exit 1). SQLite y _write se reutilizan; falta publicación CAS del dominio con proyecciones/anotaciones atómicas. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N3 (M3)**: `rg -n 'class (PgGraphAdapter|BigQueryGraphAdapter)' packages/ai-parrot/src/parrot` → sin coincidencias (exit 1). Transportes pg/GoogleClient existen; no cubren conjuntamente completitud, facetas, huellas y budgets. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N4 (M4)**: `rg -n '(infer_relations|build_communities|GraphEnricher)' packages/ai-parrot/src/parrot/knowledge/wiki/schema` → sin coincidencias (exit 1). RapidFuzz/Louvain/AbstractClient se reutilizan; falta evidencia de claves, taxonomía y contexto de datos autorizado. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N5 (M5)**: `rg -n 'class GraphRetriever' packages/ai-parrot/src/parrot` → sin coincidencias (exit 1). FTS/recorridos existen; falta filtrado de permisos, bridges, partición de conexión y aclaración por ambigüedad. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N6 (M6)**: `rg -n '(resolve_output_dependencies|resolve_qualified_uses|class SqlAnalysis)' packages/ai-parrot/src/parrot/security` → sin coincidencias (exit 1). SQLGlot y semantic resuelven piezas; falta contrato físico compartido core sin dependencia circular ni split ambiguo. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N7 (M7)**: `rg -n 'class (DatabaseGraphService|GraphQueryRuntime)' packages/ai-parrot/src/parrot` → sin coincidencias (exit 1). Servicio/cache y guard existentes no coordinan build manual, revision/generation, joins evidenciados y ejecución acotada. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N8 (M8)**: `rg -n '(GraphDatabaseToolkit|graphdb_execute_query|graph_runtime)' packages/ai-parrot/src/parrot/bots/database packages/ai-parrot-tools/src/parrot_tools` → sin coincidencias (exit 1). AbstractToolkit y agente se reutilizan; ninguna configuración crea las cinco tools ni desactiva todas las rutas legacy en ese modo. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.
- **N9 (M9)**: `rg -n '(migrate_schema_graph|mso_jobs|modules_groups)' packages/ai-parrot/examples/database packages/ai-parrot/tests/knowledge/wiki/schema packages/ai-parrot/tests/integration/knowledge/wiki` → sin coincidencias (exit 1). Backup SQLite existe en plataforma; falta mapping/migración de identidad y escenario Navigator verificable. No basta un cambio único R6; R3–R5 aportan primitivas, no esta semántica.

### Edit Sites

Todas las modificaciones se anclan con línea literal y conteo `grep -F -x -c` = 1. La columna muestra el texto sin sangría exterior para legibilidad; el registro de verificación conserva la línea exacta. Cada archivo nuevo pertenece a un módulo R7 y su test; no hay autorización implícita de editar directorios completos. `uv.lock` se regenera solo si es necesario, no se edita manualmente. Los tests existentes de §4 son solo regresión, no archivos a modificar.

| Owner | Operation | File / verified line | Attachment anchor | Count |
|---|---|---|---|---|
| M2 | MODIFY | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:48` | `class SchemaStore(SQLiteWikiStore):` | 1 |
| M2 | MODIFY | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:195` | `    async def replace_schema_slice(` | 1 |
| M2 | MODIFY | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py:226` | `    async def fold_ddl_table(` | 1 |
| M2 | MODIFY | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:90` | `    async def sync(` | 1 |
| M2 | MODIFY | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:148` | `    async def ingest_ddl(` | 1 |
| M2 | MODIFY | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:381` | `    async def put_table(self, origin: str, dialect: str, metadata: TableMetadata) -> None:` | 1 |
| M3 | MODIFY | `packages/ai-parrot/pyproject.toml:246` | `bigquery = [` | 1 |
| M6 | MODIFY | `packages/ai-parrot/pyproject.toml:192` | `    "sqlglot>=20.0",` | 1 |
| M6 | MODIFY | `packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py:130` | `def resolve_column_uses(tree: exp.Expression, schema: PhysicalSchema) -> list[ColumnUse]:` | 1 |
| M6 | MODIFY | `packages/ai-parrot-semantic/src/parrot/semantic/governance/masking.py:30` | `def _projection_lineage(` | 1 |
| M8 | MODIFY | `packages/ai-parrot/src/parrot/bots/database/agent.py:107` | `class DatabaseAgent(BasicAgent):` | 1 |
| M9 | MODIFY | `packages/ai-parrot/examples/database/postgres_agent.py:65` | `async def main() -> None:` | 1 |
| M9 | MODIFY | `.github/workflows/ci.yml:353` | `  test-ontology-pg:` | 1 |
| M3/M6 integration | MODIFY | `uv.lock:1` | `version = 1` | 1 |
| M1 | CREATE | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` | — | — |
| M1 | CREATE | `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py` | — | — |
| M2 | CREATE | `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_store.py` | — | — |
| M3 | CREATE | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py` | — | — |
| M3 | CREATE | `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_adapters.py` | — | — |
| M3 | CREATE | `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_connector_contracts.py` | — | — |
| M4 | CREATE | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` | — | — |
| M4 | CREATE | `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` | — | — |
| M5 | CREATE | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | — | — |
| M5 | CREATE | `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | — | — |
| M6 | CREATE | `packages/ai-parrot/src/parrot/security/sql_analysis.py` | — | — |
| M6 | CREATE | `packages/ai-parrot/tests/security/test_sql_analysis.py` | — | — |
| M7 | CREATE | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | — | — |
| M7 | CREATE | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py` | — | — |
| M7 | CREATE | `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | — | — |
| M8 | CREATE | `packages/ai-parrot-tools/src/parrot_tools/graph_database.py` | — | — |
| M8 | CREATE | `packages/ai-parrot-tools/tests/test_graph_database.py` | — | — |
| M8 | CREATE | `packages/ai-parrot/tests/bots/database/test_graph_agent.py` | — | — |
| M9 | CREATE | `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_migration.py` | — | — |
| M9 | CREATE | `packages/ai-parrot/examples/database/navigator_graph_agent.py` | — | — |
| M9 | CREATE | `wiki/bots/graph-database-toolkit.md` | — | — |
| M9 | CREATE | `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_migration.py` | — | — |
| M9 | CREATE | `packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py` | — | — |


## 7. Implementation Notes & Constraints

### Patterns to Follow

- Async-first; logging saneado; Pydantic v2 en contratos; LLM solo AbstractClient. No modificar clients/base.py ni integrar SDK LLM directo.
- Reutilizar transacciones `_write` de SchemaStore, no crear un pool/DB de grafo independiente. Snapshot completo en memoria es acotado por GraphLimits, no autoridad persistente duplicada.
- Ninguna clase base/Protocol nueva con un solo proveedor. Dispatch cerrado de dos adaptadores; credenciales del entorno resueltas por host.
- Extraer solo lineage físico de semantic; mantener errores/traducción y funciones de políticas en su satélite. La clasificación de cláusula no demuestra por sí sola ausencia de exposición.
- Errores estables: `invalid_identity`, `invalid_config`, `invalid_parameter`, `graph_not_built`, `graph_managed_origin`, `revision_conflict`, `catalog_limit_exceeded`, `metadata_incomplete`, `needs_clarification`, `access_denied`, `projection_denied`, `usage_denied`, `sampling_denied`, `stale_context`, `schema_changed`, `freshness_unavailable`, `unsupported_source`, `unsupported_sql`, `unresolved_lineage`, `join_unverified`, `function_denied`, `budget_exceeded`, `capacity_exceeded`, `execution_timeout`, `cancel_unconfirmed`, `migration_mapping_required`, `backup_exists`.
- Los errores al LLM contienen solo objetos visibles; errores internos detallados se registran sin DSN/query values. `needs_clarification` es resultado de contexto, no permiso de ejecución.

### Known Risks / Gotchas

| Riesgo | Tratamiento |
|---|---|
| DDL entre inspección y ejecución | Garantías por motor en §2; no se promete transacción SQLite/remoto ni atomicidad BigQuery |
| BigQuery timeout/cancel no inmediato | No entregar datos; guardar jobId saneado y reconciliar mismo job, sin retries duplicados |
| Dos builds terminan fuera de orden | CAS de revisión; el más antiguo no sobrescribe al nuevo |
| Falso positivo de inferencia o fan-out | Pares/evidencia/margen, cardinalidad unknown y aclaración; no asumir integridad desde categoría |
| Permisos cambiados entre contexto y ejecución | Reautorizar y comparar policy_revision; volver a comprobar antes de salida |
| Schema/tabla con puntos o case | IDs estructurados y render SQLGlot; no split('.') de identidad |
| Exposición por resumen o muestra | Filtrado previo; resúmenes de soporte oculto se sustituyen; sample requiere project |
| API de SQLGlot cambia | Rango >=30.1,<31 coherente con semantic; contrato de análisis cubierto por regresión |
| SQLite compartido en NFS | Despliegue de catálogo local, un escritor; sin soporte multi-host SQLite |
| Catálogo excede límites | Fallo explícito o refresh por targets; nunca truncar y concluir borrado |
| Esquema Navigator live distinto del volcado 2024-01-15 en que se basan las reglas de §8 | El fixture replica la estructura estática; la prueba live revalida esquema y conjunto esperado; no extrapolar autorización real |

### External Dependencies

| Package | Version | Reason / manifest evidence |
|---|---|---|
| pydantic | >=2.12.5,<3 | Contratos; `packages/ai-parrot/pyproject.toml:54` |
| aiosqlite | >=0.17 | SQLite async; `packages/ai-parrot/pyproject.toml:209` |
| sqlglot | >=30.1,<31 | Elevar core desde >=20.0 al rango existente `packages/ai-parrot-semantic/pyproject.toml:12`; modificación acotada `packages/ai-parrot/pyproject.toml:192` |
| rapidfuzz | >=3.0 | Matching; `packages/ai-parrot/pyproject.toml:70` |
| networkx / rustworkx | >=3.0 / >=0.15 | Communities existentes; `packages/ai-parrot/pyproject.toml:206` |
| asyncdb | >=2.16.2 | Driver pg; `packages/ai-parrot/pyproject.toml:137` |
| aiogoogle | >=5.17,<6 | Ya declarado en `packages/ai-parrot/pyproject.toml:453`; añadir al extra bigquery para GoogleClient async, no nueva dependencia externa |

No instalar paquetes ni actualizar lock en autoría del spec. Implementación M3/M6 actualizará `uv.lock` solo si el resolver determina cambio; se declara como recurso exclusivo. No añadir Leiden, servidor graph, embeddings ni requests/httpx. Referencias externas verificadas el 2026-12-02: documentación oficial de SQLGlot/SQLite ya recogida en brainstorm; protocolos BigQuery y locks PostgreSQL enlazados en §2.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3/M7 | Ejecutar solo tablas base con columnas escalares | Vistas, tablas externas, arrays/structs siguen documentables, no ejecutables | Caso de uso con lineage/dependencias completo y pruebas por motor |
| M5 | Materializar snapshot acotado para retrieval | max_tables/max_columns explícitos | Mediciones de catálogo mayor justifican índice/consulta incremental |
| M4 | Recalcular communities de conexión afectada | Refresh no es incremental a nivel Louvain | Perfil muestra coste dominante con límites reales |

Los skeletons de M3/M5/M7 deben llevar docstring y comentario `# shortcut:` con estos límites al implementar. Ningún shortcut relaja permisos, validación o preservación de datos.

## Worktree Strategy

- **Isolation**: per-spec, un worktree de feature; tareas sin dependencia pueden ejecutarse concurrentemente en sus sub-worktrees. No convertir aislamiento en una cadena artificial.
- **Module dependency graph** (17 edges): M2→M1; M3→M1; M4→M1; M5→M1,M2; M7→M1,M2,M3,M4,M5,M6; M8→M1,M7; M9→M1,M2,M7,M8. Cada flecha corresponde a los tipos/servicios importados en los skeletons. M6 es independiente de los modelos de dominio y puede avanzar junto a M1.
- **Shared files**: `packages/ai-parrot/pyproject.toml` (M3 y M6); un task de integración combina ambos cambios. `store.py` pertenece a M2; M9 lo llama y no lo modifica.
- **Exclusive resources**: generación del lockfile, migración de un catálogo real y exploración live comparten estado; sus tasks serán `parallel: false`. Tests SQLite usan tmp_path y no requieren exclusividad global.
- **Cross-feature dependencies**: contratos actuales schema plane/semantic ya presentes en dev; ninguna feature no integrada se declara prerequisito. Revalidar anchors al descomponer tareas y preservar cambios ajenos al alcance.

## Consequences

<!-- decision-audit: input_digest=sha256:426d2f60d75a0d1d5d6f5814080eb57362c8638e6b51be3d4b4cf7ae7efdb20e evaluation_digest=sha256:3c3602741ddabef578c50408764f15e070d334283c2dff355006aee8fe291e3a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/graph-databasetoolkit.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: access-control, database, knowledge-graph, sqlglot, sqlite, text-to-sql
- Targets resolved: 0/0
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
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "access-control",
      "database",
      "knowledge-graph",
      "sqlglot",
      "sqlite",
      "text-to-sql"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/graph-databasetoolkit.spec.md"
    }
  ],
  "evaluation_digest": "sha256:3c3602741ddabef578c50408764f15e070d334283c2dff355006aee8fe291e3a",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:426d2f60d75a0d1d5d6f5814080eb57362c8638e6b51be3d4b4cf7ae7efdb20e",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Tipo y rama — *Owner: Jesus Lara*: feature desde dev.
- [x] Motores e identidad — *Owner: Jesus Lara*: pg y BigQuery; connection_id + driver + database + schema + table; una conexión/database por SQL, varios schemas permitidos; project/dataset en BigQuery.
- [x] Persistencia — *Owner: Jesus Lara*: SQLite; ArangoDB fuera, SurrealDB diferido.
- [x] Muestreo — *Owner: Jesus Lara*: solo metadata por defecto; habilitación explícita del muestreo.
- [x] Relación sin FK — *Owner: Jesus Lara*: usar joins inferidos con evidencia/confianza; pedir aclaración ante ambigüedad.
- [x] Construcción y actualización — *Owner: Jesus Lara*: build explícito, refresh incremental manual, bloquear ejecución ante cambio relevante.
- [x] Taxonomía — *Owner: Jesus Lara*: configurable y ampliable por el LLM, con procedencia.
- [x] Seguridad — *Owner: Jesus Lara*: solo lectura, permisos separados de proyección y uso interno, denegar usos desconocidos y aplicar límites.
- [x] Compatibilidad — *Owner: Jesus Lara*: hard cut con migración única permitido para los consumidores afectados.
- [x] Consumidor inicial — *Owner: Jesus Lara*: agente nuevo de pruebas sobre navigator; personas con acceso a mso_jobs mediante modules y modules_groups.
- [x] Escala y presupuestos — *Owner: Jesus Lara* (resuelto 2026-12-02): no hay GraphLimits por defecto de producción; cada ConnectionSpec declara límites explícitos host-only (§2 Presupuestos). La demo Navigator adopta el perfil sintético de §2 como configuración explícita: una conexión pg `navigator` restringida a `schemas=("auth","navigator")` (41 tablas, máx. 31 columnas por tabla en el volcado del 2024-01-15; el perfil de 100 tablas/200 columnas deja margen y una base completa de 3 204 tablas/83 schemas produciría `catalog_limit_exceeded`, no un catálogo truncado). Latencia: sin SLO, tope de 30 s por ejecución. Enriquecimiento: `max_llm_calls`/`max_llm_output_tokens` del perfil, sin presupuesto monetario. BigQuery no tiene consumidor en v1: `max_bytes_billed` sigue obligatorio por conexión, sin default. Despliegues de producción fijan sus propios valores.
- [x] Fixture Navigator — *Owner: Jesus Lara* (resuelto 2026-12-02). **Estructura real** (evidencia estática, sin conexión live: `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py:337-427` y volcado de esquema de producción del 2024-01-15, `navigator-dataintegrator-tasks/docs/logs_schemes/16-Changes 09 to 15 jan-24/bk_schemas_production-15-01-24.sql`): `navigator.modules(module_id PK, module_slug, program_id, active)` con UNIQUE solo en `(module_name, program_id)`; `navigator.client_modules(client_id, program_id, module_id, active)` con PK de esas tres columnas; `navigator.modules_groups(group_id, module_id, program_id, client_id, active)` con PK de cuatro columnas, FK `group_id → auth.groups`, FK `module_id → navigator.modules` y FK compuesta `(client_id, program_id, module_id) → navigator.client_modules`; `auth.groups(group_id PK, group_name, client_id, is_active)`; `auth.user_groups(user_id, group_id)` con PK compuesta y FKs a users/groups; `auth.users(user_id PK, username, first_name, last_name, display_name, is_active, is_superuser)`. No existe tabla `persons`: la persona es `auth.users`. Tipos mixtos: `modules_groups.group_id` es integer y `auth.groups.group_id` bigint. **Regla de activo:** acceso solo si `modules.active`, `client_modules.active`, `modules_groups.active`, `groups.is_active` y `users.is_active` son verdaderos. **Regla de administrador:** superusuario = `auth.users.is_superuser` o pertenencia al grupo superusuario (group_id 1 según `toolkit.py:374`; el operador lo confirma en el mapeo live). Tiene acceso implícito sin fila en `modules_groups`. La respuesta separa dos listas mediante dos consultas gobernadas (UNION sigue prohibido): concesiones explícitas y superusuarios activos etiquetados como acceso implícito. **Ambigüedad de slug:** `module_slug` no es único. Si `mso_jobs` coincide con más de un (programa, cliente), el agente pide aclaración en lugar de mezclar resultados. **Conjunto esperado de personas:** dato de validación live, no decisión de diseño; el operador lo aporta junto con la revalidación del esquema actual antes de declarar exitosa la prueba live (AC20).
- [x] Contratos técnicos — *Owner: responsable del spec* (cerrado 2026-12-02): §2 y M3/M6/M7 fijan el subconjunto SQL inicial, la extracción de lineage físico a core sin dependencia core→semantic, el transporte BigQuery v2 por GoogleClient y la garantía DDL por motor (pg: sesión READ ONLY + ACCESS SHARE + comparación antes/después; BigQuery: preflight + postflight, sin atomicidad). Ya no son decisiones pendientes: su demostración es criterio de aceptación (AC11–AC15) mediante las pruebas de §4, no una pregunta abierta. El brainstorm no promete atomicidad distribuida ni soporte universal de SQL.

Ninguna resolución conecta este trabajo a Navigator ni autoriza valores de producción. La estructura real se verificó estáticamente; el agente debe descubrirla mediante el grafo, no mediante joins codificados. Las reglas de negocio (flags activos, superusuario, aclaración de slug) viven en el prompt de dominio de la demo, sin enumerar tablas ni joins. La aceptación de A no significa que la implementación o la prueba live estén aprobadas o completadas.


## 9. Design Research Cross-Check

Revisión independiente sobre el brainstorm aceptado, sin acceso al borrador del spec. Host: Codex subagent `/root/graph_design_review`, modelo heredado (sin override). Status: completed. Transcript: `sdd/state/FEAT-938/design_research/`. La aceptación de A proviene del mensaje del usuario; no se modificó el status histórico del brainstorm.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Enumeración completa y facetas (api) | CONFIRM | El hook BQ limita a 20/primer dataset; search no demuestra ausencia | §2/M3/AC6 |
| S2 | Publicación CAS y lectores coherentes (architecture) | CONFIRM | Reemplazo actual puede perder fallos/aristas/procedencia | §2/M2/AC4–5 |
| S3 | Identidad estructurada separada de SQL (architecture) | CONFIRM | IDs por puntos y tk_id por motor/schema colisionan | §2/M1/AC2 |
| S4 | Lineage de salida separado del uso (api) | CONFIRM | derived/window pueden exponer ID use-only; masking ya resuelve salida | §2/M6/AC14 |
| S5 | Toolset como contrato de seguridad (risk) | CONFIRM | Métodos públicos async se exponen automáticamente | M8/AC16/AC18 |
| S6 | Capacidades de ejecución y límites honestos (api) | CONFIRM | Timeout actual no se usa y BQ dry-run es comentario | §2/M3/M7/AC11–12 |
| S7 | Pruebas por ruta de producción (testing) | CONFIRM | Fixture anterior suplanta describe_table/FKs | §4/AC6/AC20 |
| S8 | Determinismo además de seed (testing) | CONFIRM | Orden/set y mutación de nodos afectan reutilización | §2/M4/AC9 |

Summary: **8** confirmed · **0** rejected · **0** escalated. Todas las rutas contenidas/existentes y evidencia re-leída. Consulta opcional de expertos externos omitida: la revisión independiente ya cubrió conectores, persistencia y seguridad; no se enviaron datos a servicios expertos adicionales.

## 10. Documentation

- **Policy**: required.
- **Pages**: `wiki/bots/graph-database-toolkit.md` — create: instalación extras, build/refresh, identidad/metadata-only, taxonomía, permisos project/use/sample, cinco tools, garantías por motor, migración/rollback, demo Navigator y límites de v1.
- **API modules**: `parrot.knowledge.wiki.schema.graph_models`, `parrot_tools.graph_database`; Google-style docstrings de todos los símbolos nuevos.
- Documentar el perfil sintético como ejemplo, nunca como política de producción aprobada. Explicar que responder quién tiene acceso no modifica ni concede permisos.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara + Codex | Opción A aceptada; diez decisiones preservadas; contratos y revisión independiente |
| 0.2 | 2026-12-02 | Jesus Lara + Claude | Preguntas abiertas resueltas: perfil sintético como configuración de la demo, estructura Navigator real (estática), reglas de activo/superusuario/slug y cierre de contratos técnicos; §4, AC20, M9 y riesgos alineados |
