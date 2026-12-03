---
# SDD flow type and base branch (FEAT-145).
type: feature
base_branch: dev
# Project areas are not enumerated in this checkout's sdd/CONVENTIONS.md or config.json.
# Distribution names follow existing SDD documents; unknown-area warnings are expected.
projects: [ai-parrot, ai-parrot-tools, ai-parrot-semantic]
tags: [database, knowledge-graph, sqlite, text-to-sql, sqlglot, access-control]
---

# Brainstorm: DatabaseToolkit con grafo ontológico y SQL gobernado

**Date**: 2026-12-02
**Author**: Jesus Lara + Codex
**Status**: exploration
**Recommended Option**: A

---

## Problem Statement

Un agente debe responder preguntas sobre una base de datos sin conocer de antemano sus tablas ni sus joins. La metadata DDL aporta estructura, pero no explica suficientemente el dominio, las tablas puente, las relaciones implícitas ni los conjuntos de tablas que colaboran en una función del sistema. El DBA puede omitir foreign keys: depender exclusivamente de constraints declaradas deja sin resolver el caso de uso principal.

El objetivo es recuperar el recorrido **lenguaje natural → conocimiento de tablas y relaciones → SQL → validación → ejecución segura**, añadiendo categorías, descripciones breves, communities y evidencia de relaciones inferidas. Los consumidores son agentes y sus desarrolladores; el primer consumidor será un agente de pruebas nuevo para PostgreSQL, database `navigator`.

Pregunta de aceptación aportada por el usuario: «qué personas tienen acceso al módulo de slug `mso_jobs` que está en navigator.modules». Debe descubrir el recorrido `navigator.modules → navigator.modules_groups → grupos permitidos → membresías/personas`, sin inventar los nombres físicos de los últimos objetos. La consulta debe poder resolverse incluso sin FK explícitas, explicar sus joins y devolver únicamente campos autorizados.

La investigación matiza el punto de partida: ya existen un catálogo persistente SQLite (`SchemaPlaneService`/`SchemaStore`), relaciones declaradas y una integración opcional con `DatabaseAgent`. No se parte solo de memoria. Falta integrar ese catálogo con enriquecimiento ontológico, inferencia de joins, identidad completa de conexión y un control uniforme de SQL. También existen dos familias distintas: `DatabaseToolkit` en los bots y `DatabaseQueryToolkit` como toolkit de consultas; no deben confundirse al migrar.

## Constraints & Requirements

Decisiones cerradas en las rondas 0, 1 y 2:

- Flujo `feature`, rama base `dev`. Este documento explora; no implementa ni aprueba automáticamente el spec.
- Primera versión: PostgreSQL mediante driver `pg` y BigQuery mediante driver `bigquery`. SQLite almacena conocimiento, no es un tercer motor consultable en esta versión.
- Identidad de tabla: **connection_id + driver + database + schema + table**. Cada nodo de tabla conserva todos esos campos; las columnas heredan una referencia inequívoca a esa identidad. `connection_id` es estable y no contiene secretos.
- Una consulta solo usa una conexión, driver y database; puede cruzar schemas. En BigQuery, `database = project`, `schema = dataset`. El proyecto de facturación y la localización se configuran aparte y no redefinen la identidad de la tabla.
- Persistencia SQLite. ArangoDB queda fuera por decisión del propietario; la futura migración a SurrealDB pertenece a otro spec. No se convierte aquí la motivación del usuario sobre licencias en una conclusión jurídica.
- Construcción explícita; refresh incremental manual. Si el esquema relevante cambió, bloquear ejecución y requerir refresh y nueva validación. No actualizar silenciosamente el conocimiento durante un retry.
- Solo metadata por defecto. Muestreo opcional explícito, limitado y sujeto a permisos antes de leer o enviar valores al LLM.
- Categorías iniciales configurables y ampliables por el LLM; registrar procedencia. `epson.sales → Sales` es una señal por nombre, no una verdad infalible.
- Joins inferidos utilizables con evidencia y confianza registradas. Ante alternativas ambiguas, pedir aclaración; compartir categoría no demuestra una clave de join.
- Consultas de solo lectura; restricciones por tabla y columna, diferenciando proyección y uso interno. Un permiso desconocido se deniega. La identidad y los permisos vienen del host, no de parámetros decididos por el LLM.
- Se autoriza un cambio incompatible y una migración única de los consumidores afectados. No se exige sostener indefinidamente dos APIs de descubrimiento para el mismo flujo.
- Async-first; modelos nuevos Pydantic v2; LLM mediante `AbstractClient`; ninguna modificación de `clients/base.py`. No introducir dependencias externas nuevas para la opción recomendada.
- Las cifras de escala, presupuestos y fixture real de Navigator se cierran durante el spec; no se inventan SLO ni nombres de tablas de usuarios.

---

## Options Explored

### Option A: Ampliar el catálogo SQLite existente con un grafo de dominio

Hacer del catálogo de esquemas existente la autoridad del conocimiento físico y semántico. Ampliar su almacenamiento con identidades completas, relaciones tipadas, versiones, categorías y communities. Añadir una fachada de herramientas de descubrimiento/validación/ejecución para el agente y un núcleo compartido de gobierno SQL. Las proyecciones en memoria para algoritmos son derivadas y reconstruibles.

**Pros:** reutiliza búsqueda, persistencia, introspección y conexión con DatabaseAgent; evita dos catálogos autoritativos; permite refresh granular y evidencia consultable; mantiene SQLite como despliegue único.

**Cons:** hay que corregir supuestos actuales sobre identidad, actualización y completitud; el modelo wiki de aristas no basta por sí solo para claves compuestas y evidencia; el gobierno de columnas de la capa semántica requiere una extracción limitada o adaptación, no un import directo sin contratos.

**Effort:** High.

**Libraries / Tools:**

| Package | Purpose | Notes |
|---|---|---|
| `aiosqlite>=0.17` | Persistencia async | Declarado en core; reutilizar política SQLite existente |
| `sqlglot>=20.0` | AST, calificación, lineage y límites | Declarado en core; verificar API y versión mínima efectiva frente a `ai-parrot-semantic` |
| `rapidfuzz>=3.0` | Candidatos por nombres y aliases | Declarado en core; no convierte similitud en prueba de join |
| `networkx>=3.0`, `rustworkx>=0.15` | Communities y recorridos | Declarados en core; Louvain explícito, semilla/configuración registradas |
| `asyncdb>=2.16.2` | Acceso pg/BigQuery | Base y extras ya declarados; verificar capacidades del adaptador de ejecución |

**Existing Code to Reuse:** `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py:46`, `store.py:48`, `producers/live.py:88`; `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py:46`; `packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py:623`; primitivas de gobierno verificadas en Code Context.

### Option B: Usar GraphIndex SQLite como autoridad del catálogo

Convertir cada conexión, tabla, columna y relación en nodos/aristas de GraphIndex. DatabaseToolkit obtiene su contexto de GraphIndex; el schema plane se transforma en una vista derivada o se migra una sola vez. No se propone mantener ambos como autoridades independientes.

**Pros:** reutiliza el ciclo de grafo, procedencia, almacenamiento SQLite y communities como conjunto; ofrece un camino directo hacia otras funciones de GraphIndex.

**Cons:** GraphIndex está orientado a documentos y entidades universales; necesita contratos SQL de identidad, claves compuestas y políticas igualmente nuevos. Sus categorías universales no incluyen hoy una tabla SQL dedicada. La migración del schema plane amplía el impacto sobre wiki y consumidores existentes; el grafo genérico no resuelve por sí solo la seguridad de ejecución.

**Effort:** High.

**Libraries / Tools:**

| Package | Purpose | Notes |
|---|---|---|
| `aiosqlite`, `rustworkx`, `networkx` | Persistencia y procesamiento GraphIndex | Mismas versiones declaradas que A |
| `rapidfuzz`, `sqlglot`, `asyncdb` | Inferencia, gobierno y ejecución | Mismas necesidades que A |
| Pydantic v2 | Adaptador de registros SQL a nodos universales | Ya declarado; sin servidor externo |

**Existing Code to Reuse:** `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py:139`, `schema.py:36`, `communities.py:623`; conectores SQL y gobierno de A. La persistencia GraphIndex ya existe; el adaptador de dominio no.

### Option C: Compilar contratos de consultas desde un catálogo declarativo

Alternativa menos obvia: introspectar y enriquecer el esquema para producir manifiestos versionados por dominio; persistirlos e indexarlos en SQLite. El agente expresa una intención estructurada que se compila contra esos manifiestos. Las relaciones y communities son vistas derivadas de los contratos, y la ejecución reutiliza la arquitectura de la capa semántica.

**Pros:** contratos inspeccionables; buen ajuste a consultas recurrentes y métricas; alta capacidad de reproducir por qué se aceptó una consulta; límites estructurales a lo que puede generar el agente.

**Cons:** exige adaptar el enfoque de modelos/métricas a exploración general de tablas; limita consultas imprevistas; convierte el mantenimiento de manifiestos en otra tarea. Sigue necesitando inferencia, descubrimiento y políticas, por lo que no es un atajo para este objetivo.

**Effort:** High.

**Libraries / Tools:**

| Package | Purpose | Notes |
|---|---|---|
| `ai-parrot-semantic` | Modelos y gobierno del SQL compilado | Distribución existente; su dependencia es `sqlglot>=30.1,<31` |
| `sqlglot`, `jsonschema>=4.20`, `pyyaml>=6` | Compilación y contratos | Declarados por la distribución semántica |
| `aiosqlite`, `rapidfuzz`, `networkx` | Catálogo, candidatos y communities | Declarados en core |

**Existing Code to Reuse:** `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py:136`, `guard.py:78`, `lineage.py:130`, junto con el catálogo de A. La dependencia inversa core → paquete semántico no se presupone válida.

---

## Recommendation

**Option A**. El objetivo es explorar bases arbitrarias a partir de sus estructuras reales, incluyendo claves omitidas, y no mantener un conjunto cerrado de modelos de negocio. Ampliar el schema plane aprovecha la integración más cercana al problema. B cambia más infraestructura de la necesaria; C es interesante para consultas estables, pero restringe la exploración que motiva esta feature.

El coste aceptado es una evolución explícita del contrato del catálogo. La frontera recomendada es: conocimiento y gobierno reutilizables en core; fachada concreta nueva bajo `packages/ai-parrot-tools/src/parrot_tools/`; adaptación de los consumidores afectados en el mismo cambio. Para compartir lineage/guardas con `ai-parrot-semantic`, extraer solo las primitivas necesarias hacia un módulo común de core, manteniendo adaptadores y pruebas de la capa semántica. No copiar silenciosamente otro motor de políticas ni hacer que core dependa obligatoriamente de su satélite.

No se necesitan embeddings para la primera versión: FTS, nombres, categorías, descripciones y expansión por relaciones constituyen un retrieval verificable. SQLite es apropiado para el catálogo local acordado; serializar escrituras y publicar snapshots atómicos. WAL permite lectores concurrentes pero mantiene un solo escritor y exige procesos en el mismo host: no diseñar un SQLite compartido por NFS. [SQLite WAL](https://www.sqlite.org/wal.html).

## Feature Description

### User-Facing Behavior

El operador registra conexiones con referencias a variables de entorno, schemas permitidos, políticas y taxonomía. Ejecuta una construcción explícita. El agente puede entonces buscar tablas por dominio o pregunta, inspeccionar su estructura, obtener caminos de join y explicar su evidencia. Puede generar o validar SQL sin ejecutarlo, o solicitar ejecución a través del mismo control obligatorio.

La respuesta de descubrimiento incluye tablas y columnas autorizadas, identidad de origen, categoría, descripción breve, community pertinente, relaciones candidatas y versión del grafo. Cada camino devuelve pares ordenados de columnas, evidencia y advertencias de cardinalidad. Un score no se presenta como probabilidad estadística sin calibración. Una relación ambigua produce alternativas y una pregunta concreta al usuario.

Para Navigator, el nuevo agente de pruebas buscará el concepto de acceso a módulos, encontrará `navigator.modules` y `navigator.modules_groups`, y seguirá las relaciones hacia los objetos reales de grupos y personas. Usará `mso_jobs` como valor parametrizado. El resultado de aceptación será el conjunto esperado de personas, sin duplicarlas por múltiples grupos y sin devolver IDs u otros campos sin permiso de proyección. La semántica de usuarios activos, grupos activos y posibles bypasses administrativos debe constar en el fixture, no inferirse de nombres.

### Internal Behavior

```mermaid
flowchart LR
    S[Metadata pg y BigQuery] --> B[Build o refresh explícito]
    B --> G[Catálogo y grafo SQLite versionado]
    G --> R[Retrieval filtrado por permisos]
    Q[Pregunta] --> R
    R --> L[LLM y candidato SQL]
    L --> V[AST, lineage, políticas y límites]
    G --> V
    V --> F[Comprobar esquema vivo relevante]
    F --> E[Ejecución de solo lectura]
    F --> X[Bloqueo por drift o comprobación fallida]
```

**1. Catálogo físico e identidad.** Registrar conexiones, databases, schemas, tablas y columnas; constraints, tipos, comentarios y definiciones/dependencias de vistas cuando sean verificables. Una identidad opaca estable se deriva de la tupla completa preservando reglas de quoting y case del motor. El dialecto SQLGlot (`postgres`) y el driver (`pg`) son campos distintos y normalizados. Cambiar una conexión de destino invalida su snapshot anterior; nunca reutilizar conocimiento de otra base por coincidencia de nombres.

Separar evidencia física de anotaciones: una FK declarada no es una inferencia, y una corrección humana no debe desaparecer en el siguiente enriquecimiento. Una relación de clave contiene sus pares de columnas ordenados, constraint/origen, evidencia, confianza, estado y revisión. Una sola columna `fk_target` no representa correctamente todas las relaciones posibles. Preservar claves compuestas, múltiples FKs entre las mismas tablas, autorreferencias y tablas puente.

**2. Extracción y publicación.** La construcción consulta catálogos, no filas por defecto. Verificar completitud real: una etiqueta `FULL` no demuestra que se extrajeron FKs. Conectar los hooks existentes de PostgreSQL al extractor completo. BigQuery requiere metadata de constraints y campos anidados: tiene PK/FK declarativas no impuestas por el motor; registrar esa diferencia y no inferir integridad comprobada. [BigQuery keys](https://docs.cloud.google.com/bigquery/docs/primary-foreign-keys).

Un build obtiene metadata, calcula cambios y prepara enriquecimiento fuera de la transacción de escritura; publica una revisión coherente de nodos, aristas e índices. Un refresh parcial no borra tablas que fallaron al introspectar. Solo una enumeración completa y autorizada permite concluir que un objeto desapareció. Reemplazar aristas obsoletas de la porción actualizada; no limitarse a añadirlas.

**3. Categorías y descripciones.** Normalizar tokens de schema/tabla/columnas y compararlos con la taxonomía y sus aliases; `epson.sales` debe generar un candidato Sales. El LLM recibe metadata autorizada y produce categorías y descripciones breves estructuradas, con referencias a evidencia. Puede proponer categorías nuevas; deduplicar aliases y registrar versión de taxonomía, modelo, prompt y origen de la decisión. Preservar incertidumbre y admitir varias categorías por tabla.

**4. Relaciones inferidas.** Generar candidatos acotados por nombres de claves, tipos compatibles, PK/UNIQUE, comentarios y contexto de categoría; no comparar ciegamente todos los pares ni unir cualquier `id`. Distinguir `declared-key`, `inferred-key`, `same-category` y pertenencia a community como conceptos de dominio propuestos, no enums ya existentes. Solo relaciones de clave con evidencia suficiente forman caminos ejecutables. El LLM puede justificar o desempatar, pero no inventar columnas ni cambiar permisos.

La inferencia debe funcionar con metadata solamente. Sin constraints o datos, unicidad y cardinalidad pueden quedar desconocidas: conservar esa incertidumbre y prevenir fan-out silencioso, especialmente en agregados. Si hay varias interpretaciones plausibles, devolver `needs_clarification`. Correcciones explícitas deben quedar vinculadas a la identidad y revisión, y revalidarse ante cambios.

**5. Muestreo opcional.** Habilitación por conexión/tabla y selección explícita de columnas autorizadas; política aplicada antes de consultar. Los permisos de uso en JOIN no autorizan enviar valores de esa columna al LLM. Límites de filas, bytes, tiempo y coste; sin `SELECT *`, sin scans para inferir relaciones cuando el muestreo está desactivado. No conservar muestras crudas por defecto ni filtrarlas en logs, resúmenes o retries. Comentarios y valores son datos no confiables, nunca instrucciones para herramientas.

**6. Communities.** Calcular comunidades por partición ejecutable de conexión/driver/database sobre relaciones estructurales e inferidas elegibles y ponderadas. Reutilizar la rutina existente con `algorithm="louvain"`, semilla fija y pesos documentados; el adaptador hacia sus nodos universales es trabajo nuevo. Evitar convertir categorías en cliques que unan todo el catálogo. Las tablas aisladas conservan descripción y estado explícito. Generar explicaciones a partir de miembros y relaciones, con referencias y revisión. Un cambio de arista puede afectar la comunidad completa: el refresh puede ser incremental en extracción y requerir recalcular comunidades de la partición afectada.

**7. Retrieval.** Buscar por FTS, nombres, categorías y descripciones; después expandir por caminos relevantes. Incluir tablas puente aunque no coincidan lexicalmente con la pregunta. Acotar resultados, profundidad, alternativas y tokens; devolver solo el subgrafo necesario. Filtrar antes de construir el contexto: ningún resumen de community puede revelar tablas/campos ocultos por haber sido generado para un usuario más privilegiado. Las cachés de contexto se vinculan a identidad de conexión, revisión y permisos. La categoría compartida puede facilitar descubrimiento entre conexiones, pero nunca habilita un join entre ellas.

**8. Generación y gobierno SQL.** El LLM recibe el subgrafo y produce un candidato ligado a una única conexión. SQLGlot debe parsear exactamente una sentencia en el dialecto resuelto, resolver tablas y columnas con el catálogo y seguir aliases, CTEs y subqueries; un parse exitoso solo prueba una parte de la validez. La calificación requiere el esquema explícito. [SQLGlot qualification](https://github.com/tobymao/sqlglot/blob/main/sqlglot/optimizer/qualify.py).

Aplicar un subconjunto positivo de SQL de lectura: bloquear DDL/DML, múltiples sentencias, comandos, funciones no autorizadas, fuentes externas/federadas y lineage no resuelto. Expandir estrellas contra columnas autorizadas o denegarlas. No usar fallback regex si falta el parser. CTEs, expresiones y aliases no pueden esconder columnas restringidas; devolver una transformación de un ID también es exposición y requiere autorización, aunque ese ID pueda usarse en un JOIN. Verificar usos internos en WHERE, JOIN, GROUP BY, HAVING, ORDER BY y ventanas. No confundir permiso de lectura del recurso con permiso de proyección.

El resultado validado vincula SQL normalizado, parámetros tipados, conexión, sujeto/permisos, revisión y límites. Antes de ejecutar, volver a autorizar y comprobar que no cambió ninguno; no confiar en un booleano `validated` suministrado por el agente. Todas las rutas expuestas en los agentes migrados, incluidos fetch, SQL directo y retry, atraviesan la misma frontera. No exponer herramientas CRUD heredadas en esta fachada de lectura.

**9. Frescura y ejecución.** Comparar contra metadata viva, sin usar la misma caché que se está validando, una huella estructural normalizada de las tablas/columnas/constraints y dependencias de vistas relevantes. Excluir timestamps de acceso y estadísticas volátiles. Si cambió o no pudo verificarse, denegar ejecución. Una consulta no puede continuar con el snapshot anterior tras detectar drift; refresh manual, nuevo retrieval y nueva validación son obligatorios.

La comprobación de metadata y la ejecución no constituyen una transacción distribuida. El spec debe definir el cierre de la carrera DDL para pg y el tratamiento del intervalo entre comprobación y envío del job BigQuery; no prometer atomicidad entre SQLite y el motor remoto. Fallos de esquema durante la ejecución invalidan el candidato y no activan reparación con ejecución automática. Credenciales de solo lectura y funciones permitidas siguen siendo necesarias aunque el SQL empiece por SELECT.

Aplicar topes del host, no ampliables por argumentos del LLM: filas, tamaño de resultado, timeout/cancelación y concurrencia. PostgreSQL requiere límites efectivos del lado del servidor. BigQuery requiere presupuesto de bytes, verificación previa apropiada y seguimiento/cancelación del job; un `LIMIT` no limita por sí solo el coste en tablas no agrupadas. El adaptador debe rechazar ejecución si no puede imponer un límite obligatorio. [BigQuery cost controls](https://docs.cloud.google.com/bigquery/docs/best-practices-costs).

**10. Migración única.** Inventariar consumidores reales de ambos toolkits, nombres/prefijos de herramientas, configuraciones de agentes, caches y schema plane. Introducir la nueva fachada en `ai-parrot-tools`; mantener la lógica reutilizable en core. Migrar los agentes pg/BigQuery afectados, incluyendo sus prompts y pruebas, en el mismo cambio. Los otros motores y CRUD de FormDesigner no se eliminan por asociación de nombres: están fuera de la nueva fachada y requieren inventario antes de cualquier retirada.

Versionar SQLite y respaldar el catálogo antes de migrar. Rehidratar identidad completa desde configuración explícita; un alias antiguo no basta para adivinar database o conexión. Si el mapeo es ambiguo, detener esa migración y solicitarlo. Reutilizar metadata estructural válida; invalidar cachés, muestras no autorizadas y validaciones anteriores. Si resulta más seguro reconstruir, conservar las anotaciones humanas y el respaldo. Sin doble escritura permanente ni compatibilidad indefinida. La importación de core debe seguir funcionando sin importar obligatoriamente los satélites.

### Edge Cases & Error Handling

| Caso | Comportamiento propuesto |
|---|---|
| Dos servidores con la misma database/schema/tabla | Nodos y caches separados por connection_id; query no puede mezclarlos |
| Mismos nombres en varios schemas | Resolver por identidad; pedir aclaración si el contexto no decide |
| FK ausente, compuesta o varias relaciones posibles | Conservar pares y evidencia; inferir candidatos; aclarar ambigüedad |
| Misma categoría sin clave demostrable | Descubrir ambas tablas, sin fabricar un JOIN |
| LLM no disponible o respuesta inválida | Conservar estructura y clasificación determinista; marcar enriquecimiento pendiente, sin inventar descripciones |
| Error/permisos insuficientes durante refresh | Conservar último snapshot y marcar porción no verificable; no interpretar el fallo como borrado |
| Columna oculta usada mediante alias, CTE o expresión | Resolver lineage y denegar exposición; comprobar por separado el uso interno |
| Vista, función o campo BigQuery anidado sin lineage verificable | Denegar esa forma SQL con error explícito hasta soportarla; no omitir el control |
| Drift detectado después de generar SQL | Bloquear, señalar objetos afectados y exigir refresh manual |
| Timeout, cancelación o presupuesto BigQuery excedido | Interrumpir/finalizar el job según adaptador; nunca aumentar límites automáticamente |
| Múltiples grupos conceden acceso a la misma persona | Resultado semánticamente único; fixture verifica duplicados y grupos sin miembros |

La separación entre proyección y uso interno reduce exposiciones directas, pero no promete eliminar toda inferencia estadística a través de filtros autorizados. No ampliar permisos automáticamente para que una pregunta produzca resultados.

**Validación de éxito para el spec:** fixture Navigator con ruta real y variante sin FK; conjunto de personas esperado; camino explicado; IDs utilizables en JOIN y prohibidos en salida; categoría Sales por nombre y enriquecimiento con LLM simulado; communities reproducibles; muestreo desactivado sin lecturas de filas ni retries con muestras; aislamiento de conexiones; pruebas adversariales de AST y lineage; drift bloqueante; refresh idempotente y sin pérdida por fallo parcial; BigQuery con identidades project/dataset y límites reales del adaptador. La prueba live de Navigator será explícita y separada de CI; este brainstorm no se conecta a ella.

---

## Capabilities

### New Capabilities

- `database-graph-identity`: nodos físicos con identidad completa y particiones ejecutables. *If not built*: tablas homónimas pueden mezclarse y violar el límite de conexión/database.
- `database-ontology-enrichment`: categorías configurables/ampliables y descripciones con procedencia. *If not built*: el agente sigue dependiendo de nombres DDL sin comprensión del dominio.
- `database-inferred-joins`: candidatos de claves con pares, evidencia, confianza y aclaración. *If not built*: no se resuelve el caso principal cuando faltan FK explícitas.
- `database-communities`: agrupaciones reproducibles y explicaciones fundadas. *If not built*: falta la explicación de cómo colaboran tablas de un sistema.
- `database-graph-retrieval`: subgrafos autorizados con caminos y tablas puente. *If not built*: el LLM recibe tablas aisladas o demasiado contexto y pierde joins esenciales.
- `database-safe-sampling`: muestreo opt-in con políticas y límites previos. *If not built*: no puede habilitarse el enriquecimiento con datos mínimos de forma controlada.
- `database-governed-sql`: calificación, lineage, permisos por uso, límites y ejecución obligatoriamente revalidada. *If not built*: el SQL generado puede exponer columnas o saltarse las restricciones.
- `database-graph-refresh`: publicación coherente, refresh incremental explícito y bloqueo por drift. *If not built*: el conocimiento y las decisiones ejecutables pueden quedar obsoletos.
- `navigator-graph-test-agent`: agente y fixture de acceso al módulo `mso_jobs`. *If not built*: no se demuestra el objetivo end-to-end con el consumidor acordado.

### Modified Capabilities

- `sql-schema-plane`: extender identidad y modelo relacional/ontológico; conservar búsqueda y acceso durable (`sdd/specs/sql-schema-plane.spec.md`).
- `database-agent-homologation`: cambiar el flujo de los agentes afectados hacia contexto de grafo y ejecución gobernada (`sdd/specs/database-agent-homologation.spec.md`).
- `database-toolkit-cache-contract`: caches derivadas y particionadas por identidad/revisión/permisos, sin read-repair que evite el refresh explícito (`sdd/specs/database-toolkit-cache-contract.spec.md`).
- `semantic-layer`: compartir primitivas genéricas de gobierno sin cambiar su semántica de métricas o introducir una dependencia circular (`sdd/specs/semantic-layer.spec.md`).

### Deferred Capabilities

- Deferred: `surrealdb-backend` — requiere el spec independiente de migración; no condiciona SQLite.
- Deferred: `cross-database-federation` — contradice el límite acordado de una conexión/database por query.
- Deferred: `database-write-operations` — requeriría políticas y casos de uso de escritura; fuera de esta fachada.
- Deferred: `additional-query-engines` — ampliar cuando exista un caso concreto para otros motores; SQLite sigue siendo almacenamiento local.
- Deferred: `automatic-scheduled-refresh` — el usuario eligió build explícito y refresh manual.
- Deferred: `embedding-retrieval` — justificar con fallos medidos de FTS/categorías/recorridos antes de añadir su coste.
- Deferred: `graph-admin-ui` — el consumidor inicial son herramientas de agente, no un editor visual.
- Deferred: `new-row-level-policy-engine` — no se solicitó un motor RLS nuevo; mantener controles nativos existentes, sin debilitarlos.

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/` | modifies | Autoridad SQLite; identidad, relaciones, evidencia, revisiones y migración |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py` | depends on | Adaptar proyección y reutilizar algoritmo; no trasladar todo GraphIndex |
| `packages/ai-parrot/src/parrot/bots/database/` | modifies | Conectores/introspección, cache, selección de conexión y agentes migrados |
| `packages/ai-parrot/src/parrot/security/` | extends | Candidato a albergar primitivas comunes de gobierno; frontera exacta en spec |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/` | modifies | Extracción limitada de piezas reutilizables con regresión de su comportamiento |
| `packages/ai-parrot-tools/src/parrot_tools/` | extends | Fachada concreta nueva; nombre y módulo definitivo se fijan en spec |
| `packages/ai-parrot/src/parrot/tools/databasequery/` | integration audit | Evitar ruta alternativa sin gobierno en consumidores migrados; no asumir que es la misma clase |
| `packages/ai-parrot/examples/database/` y tests por distribución | extends | Nuevo agente Navigator y fixtures; nombres de archivos nuevos aún propuestos |
| `packages/ai-parrot-server/src/parrot/handlers/database/helpers.py` | possible consumer migration | Actualizar solo si cambia el contrato consumido; no crear endpoints/UI por defecto |

No dependencias externas nuevas propuestas en A. Verificar el rango de SQLGlot antes de usar APIs del paquete semántico: el core declara `>=20.0` y el satélite `>=30.1,<31`; la compatibilidad debe quedar expresada y probada, no depender accidentalmente del lock del workspace. No se modifica ninguna dependencia durante el brainstorm.

## Code Context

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
- No se halló un fixture `mso_jobs`/`modules_groups` en `packages/ai-parrot/examples/` o `packages/ai-parrot/tests/`. No se ha inspeccionado la base Navigator live ni su esquema de membresías.
- El `NodeKind` actual leído en `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py:36` no declara `TABLE`/`COLUMN`; una proyección a GraphIndex requiere adaptador o evolución explícita.
- La capa semántica sí implementa lineage y derechos de uso; lo ausente es su integración genérica con este recorrido DatabaseToolkit, no esas capacidades en todo el repositorio.

## Parallelism Assessment

- **Internal parallelism**: después de fijar contratos, pueden separarse enriquecimiento/comunidades, pruebas de políticas y fixture de agente. Identidad, snapshots, retrieval y ejecución comparten modelos y deben integrarse en orden.
- **Cross-feature independence**: comparte schema plane con FEAT-600 y `schema-service-fixes`, toolkits/cache con FEAT-118/164/178/679 y gobierno con `semantic-layer`. Los índices relevantes inspeccionados no mostraron tareas pendientes en database/schema/semantic/graphindex; `procedural-graph-plane` conserva una tarea `done-with-issues`, sin inferir por ello una implementación activa. Revalidar estado al crear spec/tasks, especialmente si se extraen primitivas de gobierno.
- **Recommended isolation**: per-spec.
- **Rationale**: hard cut y migración coherente requieren una única secuencia de integración. Paralelizar archivos antes de congelar identidad y gobierno multiplicaría cambios incompatibles. Este brainstorm se guarda en `dev`; el worktree de implementación se provisiona en las fases correspondientes.

## Open Questions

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
- [ ] Escala y presupuestos: número esperado de conexiones/tablas, latencia aceptable, filas/bytes/tiempo máximos, coste BigQuery y presupuesto de enriquecimiento — *Owner: Jesus Lara + responsable del spec*.
- [ ] Fixture Navigator: tablas y claves reales de grupos/membresías/personas, reglas de activo/administrador y conjunto esperado de personas — *Owner: Jesus Lara + responsable de integración*.
- [ ] Cerrar contratos técnicos del spec: subconjunto SQL inicial, extracción compartida de gobierno sin ciclo de paquetes, cobertura del adaptador BigQuery y garantía ante carrera DDL por motor — *Owner: responsable del spec*. Validar mediante pruebas de contrato; el brainstorm no promete atomicidad distribuida ni soporte universal de SQL.
