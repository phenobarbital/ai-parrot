<!--
  sdd/templates/design_research.prompt.md — neutral design-research brief (FEAT-545).
  Rendered by /sdd-spec section 3b and piped to `codex exec ... --output-schema
  design_research.schema.json`.
  FORBIDDEN INPUTS: never paste the spec draft, the spec author's reasoning, a preferred
  conclusion, or any text written by the model that will author the spec. The brief carries
  ONLY the accepted exploration document (brainstorm/proposal) and verified code anchors.
  Placeholders (double-curly-brace tokens, deliberately NOT written with literal braces in
  this comment — a renderer that does a naive whole-document string replace must not also
  rewrite this sentence): problem_statement, constraints_and_goals,
  recommended_option_or_scope, code_context_paths, open_questions, question.
-->
# Independent design review — read-only

You are an independent design reviewer for **ai-parrot**, an async-first Python
framework for AI agents (aiohttp, Pydantic v2).
You have read-only access to the repository in your working directory.

## Rules
1. Read the code you cite. Every `affected_paths` entry must be a repo-relative
   path you actually opened; suggestions with unverifiable paths are discarded.
2. Judge the design intent below against what exists in the repository: what is
   missing, what is risky, what would be simpler, what the codebase already
   provides that the intent re-invents.
3. Do not restate the intent, do not praise it, do not write code. Propose at
   most 12 concrete, falsifiable suggestions, each tagged with a kind
   (`architecture` | `api` | `testing` | `risk` | `alternative`), a risk level and
   your confidence.
4. Output exactly ONE JSON object conforming to the schema you were given — no
   markdown fences, no prose before or after.

## Accepted design intent (verbatim from the exploration document)

### Problem statement
Un agente debe responder preguntas sobre una base de datos sin conocer de antemano sus tablas ni sus joins. La metadata DDL aporta estructura, pero no explica suficientemente el dominio, las tablas puente, las relaciones implícitas ni los conjuntos de tablas que colaboran en una función del sistema. El DBA puede omitir foreign keys: depender exclusivamente de constraints declaradas deja sin resolver el caso de uso principal.

El objetivo es recuperar el recorrido **lenguaje natural → conocimiento de tablas y relaciones → SQL → validación → ejecución segura**, añadiendo categorías, descripciones breves, communities y evidencia de relaciones inferidas. Los consumidores son agentes y sus desarrolladores; el primer consumidor será un agente de pruebas nuevo para PostgreSQL, database `navigator`.

Pregunta de aceptación aportada por el usuario: «qué personas tienen acceso al módulo de slug `mso_jobs` que está en navigator.modules». Debe descubrir el recorrido `navigator.modules → navigator.modules_groups → grupos permitidos → membresías/personas`, sin inventar los nombres físicos de los últimos objetos. La consulta debe poder resolverse incluso sin FK explícitas, explicar sus joins y devolver únicamente campos autorizados.

La investigación matiza el punto de partida: ya existen un catálogo persistente SQLite (`SchemaPlaneService`/`SchemaStore`), relaciones declaradas y una integración opcional con `DatabaseAgent`. No se parte solo de memoria. Falta integrar ese catálogo con enriquecimiento ontológico, inferencia de joins, identidad completa de conexión y un control uniforme de SQL. También existen dos familias distintas: `DatabaseToolkit` en los bots y `DatabaseQueryToolkit` como toolkit de consultas; no deben confundirse al migrar.

### Constraints and goals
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

### Recommended option / probable scope
**Option A**. El objetivo es explorar bases arbitrarias a partir de sus estructuras reales, incluyendo claves omitidas, y no mantener un conjunto cerrado de modelos de negocio. Ampliar el schema plane aprovecha la integración más cercana al problema. B cambia más infraestructura de la necesaria; C es interesante para consultas estables, pero restringe la exploración que motiva esta feature.

El coste aceptado es una evolución explícita del contrato del catálogo. La frontera recomendada es: conocimiento y gobierno reutilizables en core; fachada concreta nueva bajo `packages/ai-parrot-tools/src/parrot_tools/`; adaptación de los consumidores afectados en el mismo cambio. Para compartir lineage/guardas con `ai-parrot-semantic`, extraer solo las primitivas necesarias hacia un módulo común de core, manteniendo adaptadores y pruebas de la capa semántica. No copiar silenciosamente otro motor de políticas ni hacer que core dependa obligatoriamente de su satélite.

No se necesitan embeddings para la primera versión: FTS, nombres, categorías, descripciones y expansión por relaciones constituyen un retrieval verificable. SQLite es apropiado para el catálogo local acordado; serializar escrituras y publicar snapshots atómicos. WAL permite lectores concurrentes pero mantiene un solo escritor y exige procesos en el mismo host: no diseñar un SQLite compartido por NFS. [SQLite WAL](https://www.sqlite.org/wal.html).

Ampliar el catálogo SQLite existente con un grafo de dominio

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

### Verified code anchors (paths only — open them yourself)
packages/ai-parrot-semantic/pyproject.toml
packages/ai-parrot-semantic/src/parrot/semantic/governance/guard.py
packages/ai-parrot-semantic/src/parrot/semantic/governance/lineage.py
packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py
packages/ai-parrot-tools/pyproject.toml
packages/ai-parrot/examples/database/postgres_agent.py
packages/ai-parrot/pyproject.toml
packages/ai-parrot/src/parrot/bots/database/__init__.py
packages/ai-parrot/src/parrot/bots/database/agent.py
packages/ai-parrot/src/parrot/bots/database/toolkits/__init__.py
packages/ai-parrot/src/parrot/bots/database/toolkits/base.py
packages/ai-parrot/src/parrot/bots/database/toolkits/bigquery.py
packages/ai-parrot/src/parrot/bots/database/toolkits/postgres.py
packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py
packages/ai-parrot/src/parrot/knowledge/graphindex/communities.py
packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py
packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py
packages/ai-parrot/src/parrot/knowledge/wiki/schema/__init__.py
packages/ai-parrot/src/parrot/knowledge/wiki/schema/ids.py
packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py
packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py
packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py
packages/ai-parrot/src/parrot/knowledge/wiki/schema/table_metadata.py
packages/ai-parrot/src/parrot/security/query_validator.py
packages/ai-parrot/src/parrot/tools/databasequery/__init__.py
sdd/specs/databasetoolkit.spec.md

### Questions still open in the exploration document
- [ ] Escala y presupuestos: número esperado de conexiones/tablas, latencia aceptable, filas/bytes/tiempo máximos, coste BigQuery y presupuesto de enriquecimiento — *Owner: Jesus Lara + responsable del spec*.
- [ ] Fixture Navigator: tablas y claves reales de grupos/membresías/personas, reglas de activo/administrador y conjunto esperado de personas — *Owner: Jesus Lara + responsable de integración*.
- [ ] Cerrar contratos técnicos del spec: subconjunto SQL inicial, extracción compartida de gobierno sin ciclo de paquetes, cobertura del adaptador BigQuery y garantía ante carrera DDL por motor — *Owner: responsable del spec*. Validar mediante pruebas de contrato; el brainstorm no promete atomicidad distribuida ni soporte universal de SQL.

## Question
Given this accepted design intent and these verified code anchors, how would you build it? What is missing, risky, or better done another way?
