---
id: FEAT-942
title: "Memoria evolutiva en el plano de usuario: confirmación, intenciones con caducidad, gate determinista y Schema Ledger"
slug: memory-overlay
type: feature
mode: enrichment
status: review
source:
  kind: file
  file_path: sdd/proposals/memory-overlay.proposal.md
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-03
  summary_oneline: "Memoria evolutiva en ai-parrot: Schema Ledger de usuario, Intention Store con caducidad y ConsolidationGate determinista antes del LLM"
overall_confidence: medium
base_branch: dev
projects: [ai-parrot]
tags: [memory, user-memory, prospective-memory, consolidation-gate, privacy]
research_state: sdd/state/FEAT-942/
created: 2026-12-03
updated: 2026-12-03
---

# FEAT-942 — Memoria evolutiva en el plano de usuario: confirmación, intenciones con caducidad, gate determinista y Schema Ledger

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `file: sdd/proposals/memory-overlay.proposal.md` (brainstorm previo; este documento lo sustituye en la misma ruta)
> **Audit**: [`sdd/state/FEAT-942/`](../state/FEAT-942/)

---

## 0. Origin

El origen es un brainstorm de investigación bibliográfica (577 líneas, 63 fuentes) que ocupaba esta misma
ruta. Se conserva íntegro en `sdd/state/FEAT-942/source.md` y en el historial de git (`fda05aaeb4`). Su
revisión de literatura (Hy-Memory/DCPM, Graphiti, Mem0, PIS, PM-Bench, SAGE, RAW-RAG, LinEra…) y su
comparación de opciones A–D **no se repiten aquí**; esta propuesta las da por hechas y las contrasta con el
código.

> **Recomendación:** ai-parrot debería incorporar tres piezas nuevas en su propio estilo determinista y
> contractual. La primera es un *Schema Ledger* auditable sobre SQLite: esquemas de usuario como agregados
> derivados, con evidencia enlazada a `UserKnowledge`, confirmación obligatoria, caducidad y borrado en
> cascada. La segunda es un *Intention Store* tipado con ciclo de vida en código, siguiendo el patrón
> trigger/acción/estado de PIS. La tercera es un `ConsolidationGate` sin LLM delante de `DreamCycleRunner`.
> Se descarta adoptar un motor externo como Hy-Memory, Graphiti o Mem0 […]. También se descarta un grafo
> temporal nuevo sobre ArangoDB […].

**Initial signals** (extracted, not interpreted):
- Verbs: "incorporar", "adoptar", "sustituye", "reutiliza" → petición de capacidad nueva.
- Named entities: `UserKnowledge`, `UserMemoryStore`, `DreamCycleRunner`, `DreamScheduler`, `BrainStore`,
  `AgentMemoryConfig`, `AgentMemoryMixin`, `MemoryRequestScope`, `MemoryEvent`, `MemoryWriteReceipt`,
  `CrossDomainRouter`, FSRS, GraphIndex, `prepare_memory`, `complete_memory`.
- Components / labels: `parrot/memory/{user,dream,agent_memory,unified,dynamics}`.
- Acceptance criteria provided: no (nueve capacidades "New", cada una con su *If not built*).

---

## 1. Synthesis Summary

El brainstorm pide tres piezas: esquemas de usuario con evidencia, intenciones con caducidad y un gate
determinista antes de cualquier LLM de consolidación. La investigación confirma su dirección (Opción A:
SQLite, dentro de `parrot/memory`, sin motor externo), pero **seis supuestos sobre el código actual no se
cumplen** (§2.2) y cambian el diseño: la identidad es `(tenant_id, agent_id, user_id)`; el ciclo dream no ve
memoria de usuario; no existe ninguna operación de confirmación; los átomos de usuario no tienen embeddings,
sesión ni zona horaria; la extracción no puede capturar "recuérdame…"; y ya existe `ReminderToolkit`. El
área afectada es sobre todo `memory/user` (`UserKnowledgeCommand`, `_SCHEMA`, `UserMemoryStore.forget`),
`AgentMemoryToolkit`, los dos modelos de configuración y `ContextAssembler.assemble_candidates`; por
decisión del usuario también el paso de clustering de `DreamCycleRunner`. Se recomienda una sola spec en
tres fases —confirmación + intenciones, gate con recibos, Schema Ledger— y pasar a `/sdd-spec`.

---

## 2. Codebase Findings

> All entries in this section are grounded in the research findings persisted
> at `sdd/state/FEAT-942/findings/`. Each cites the finding ID(s) that justify
> its inclusion. **No fabricated paths or symbols.**

### 2.1 Localization

Rutas relativas a `packages/ai-parrot/src/parrot/` salvo las de tests.

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `memory/user/models.py` | `UserKnowledge` | 71-93 | Átomo de usuario; ya tiene `status`, `provenance`, `revision`, `supersedes_id`, `valid_from`, `expires_at`, `evidence_refs`, `confirmed_at` | F001, F018 |
| 2 | `memory/user/models.py` | `UserKnowledgeCommand` | 186-217 | Operaciones `upsert`/`correct`/`forget`; falta `confirm` | F001, F003 |
| 3 | `memory/user/models.py` | `UserMemoryReceipt` | 220-227 | Recibo con los cinco estados que el brainstorm atribuye a `MemoryWriteReceipt` | F001, F026 |
| 4 | `memory/user/store.py` | `_SCHEMA` | 54-101 | DDL SQLite en línea, versión de esquema 3; aquí van las tablas nuevas | F002 |
| 5 | `memory/user/store.py` | `UserMemoryStore._configure_locked` | 757-792 | Migración escrita a mano; paso 3 → 4 | F002, F017 |
| 6 | `memory/user/store.py` | `UserMemoryStore.forget` | 580-672 | Borrado físico + supresión + cola de derivados en una transacción; enganche de la cascada | F004, F022 |
| 7 | `memory/user/store.py` | `UserMemoryStore._make_knowledge` | 1143-1177 | Único sitio que fija `confirmed_at` (solo candidatos explícitos) | F003 |
| 8 | `memory/user/store.py` | `UserMemoryStore.profile` | 162-227 | Entrega léxica de hasta 20 átomos activos en cada petición | F002, F027 |
| 9 | `memory/user/extraction.py` | `_SYSTEM_PROMPT` | 28-41 | Prompt de extracción; descarta peticiones de tarea | F002 |
| 10 | `memory/user/extraction.py` | `_cap_provenance` | 64-73 | `explicit` solo si el valor aparece literal en el texto del usuario | F002 |
| 11 | `memory/agent_memory/toolkit.py` | `AgentMemoryToolkit` | 79-226 | Herramientas de memoria; ruta de escritura síncrona para intenciones y confirmaciones | F003 |
| 12 | `memory/agent_memory/models.py` | `AgentMemoryConfig` | 34-73 | Flags y presupuestos de cara al agente (`extra="forbid"`) | F008 |
| 13 | `memory/agent_memory/models.py` | `MemoryRequestScope` | 89-103 | Scope inmutable; sin zona horaria | F008 |
| 14 | `memory/agent_memory/models.py` | `MemoryEvent` | 173-183 | `kind` cerrado: `tool`/`response`/`user_knowledge` | F008 |
| 15 | `memory/agent_memory/factory.py` | `_manager_config` | 100-133 | Traduce `AgentMemoryConfig` a `MemoryConfig` | F008 |
| 16 | `memory/unified/models.py` | `MemoryConfig` | 172-254 | Segundo modelo donde viven los flags | F002 |
| 17 | `memory/unified/manager.py` | `UnifiedMemoryManager.prepare_context` | 230-258 | Reúne candidatos; aquí entran intenciones y esquemas | F002 |
| 18 | `memory/unified/manager.py` | `UnifiedMemoryManager.forget_user_knowledge` | 492-609 | Orquesta el olvido entre store de usuario y episodios | F004 |
| 19 | `memory/unified/context.py` | `ContextAssembler.assemble_candidates` | 125-170 | Empaquetado en cuatro secciones fijas | F002, F010 |
| 20 | `memory/dream/runner.py` | `DreamCycleRunner._cluster_by_embedding` | 336-367 | Clustering voraz dependiente del orden, sobre episodios | F005, F019 |
| 21 | `memory/dream/eligibility.py` | `is_eligible` | 18-46 | Filtro determinista por episodio ya existente | F006, F020 |
| 22 | `memory/dream/models.py` | `DreamConfig` | 64-102 | Configuración del ciclo; hogar del flag del adaptador brain | F006 |
| 23 | `memory/dream/models.py` | `DreamCycleReport` | 123-154 | Informe agregado que solo va al log; no hay recibos por etapa | F006 |
| 24 | `memory/dream/scheduler.py` | `DreamScheduler.__init__` | 27-62 | Planificador tipado a `DreamCycleRunner` y a tenants del brain | F007 |
| 25 | `memory/dream/lease.py` | `SchedulerLease` | 16-70 | Lease `flock` de un solo host bajo `brain_root` | F007, F014 |
| 26 | `scheduler/inprocess.py` | `InProcessScheduler` | 49-83 | Planificador genérico en proceso, disponible sin brain | F029 |
| 27 | `memory/episodic/local_embedding.py` | `EpisodicEmbeddingConfig` | 24-35 | Única fuente de embeddings en `memory/` (opt-in, episodios) | F011, F023 |
| 28 | `memory/dynamics/ranking.py` | `_EXPERIENTIAL_TYPES` | 13 | Decide qué entra en FSRS (`episodic`, `brain`) | F029, F010 |
| 29 | `tools/reminder.py` | `ReminderToolkit` | 158-175 | Recordatorios push existentes (APScheduler + Redis) | F012 |
| 30 | `packages/ai-parrot/tests/memory/user/test_forget.py` | `test_forget_physically_erases_and_suppresses` | 64-317 | Patrón de test de olvido a extender | F004 |
| 31 | `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py` | `test_privacy_flag_skips_group` | 106-151 | Guardia de que lo personal no llega al wiki | F004, F006 |

### 2.2 Constraints Discovered

**Correcciones al brainstorm** (lo que asume frente a lo que hay):

- **Identidad.** El conocimiento de usuario se identifica por `(tenant_id, agent_id, user_id)` y `agent_id`
  es obligatorio en todas las tablas; el brainstorm asume `(tenant_id, user_id)`.
  *Implication*: esquemas e intenciones heredan la terna. Compartir entre agentes del tenant es un
  no-objetivo de FEAT-892 y queda fuera.
  *Evidence*: F001, F009, F018, F021
- **El ciclo dream no ve memoria de usuario.** Consolida episodios por `(tenant, agent)` en páginas del
  brain y excluye por defecto la categoría `user_preference`.
  *Implication*: la inducción de esquemas es un pipeline nuevo por usuario, fuera de `memory/dream`. El gate
  se parte en un núcleo puro y dos adaptadores (usuario y brain).
  *Evidence*: F005, F006, F019, F020, F028
- **No existe confirmación.** Los comandos son `upsert`/`correct`/`forget`; lo inferido queda `pending`
  para siempre, ninguna herramienta lista lo pendiente e `invalidated` no se escribe nunca.
  *Implication*: la confirmación es un prerrequisito a construir, común a átomos, intenciones y esquemas.
  *Evidence*: F003, F017, F018
- **`expires_at` es solo un filtro de lectura.** Ningún job caduca, degrada ni borra registros de usuario.
  *Implication*: la caducidad de intenciones necesita un runner propio o evaluación perezosa en
  `prepare_context`.
  *Evidence*: F003
- **Sin embeddings, sesión ni zona horaria en el plano de usuario.** El recall es léxico y FEAT-904
  descartó embeddings ahí.
  *Implication*: el coseno será opt-in con embeddings nuevos (decisión U4), conservando un camino sin
  embeddings; el soporte por sesiones se deriva de `evidence_refs`; la herramienta exige fecha-hora absoluta
  (decisión U3).
  *Evidence*: F002, F008, F023, F027
- **La extracción no sirve para "recuérdame…".** Corre en segundo plano tras la respuesta, descarta
  peticiones de tarea, limita a 8 candidatos y solo marca `explicit` un valor literal.
  *Implication*: la ruta primaria de escritura de intenciones es una herramienta síncrona en
  `AgentMemoryToolkit`.
  *Evidence*: F002, F018, F026
- **`ReminderToolkit` ya existe**, con entrega push fuera de turno.
  *Implication*: coexisten (decisión U2); las descripciones de las herramientas fijan la frontera.
  *Evidence*: F012
- **`CrossDomainRouter` y FSRS no cambian.** El router solo enruta avisos episódicos en la ruta heredada y
  FSRS solo puntúa candidatos `episodic` y `brain`.
  *Implication*: bastan tests de guardia; las filas "Modified" del brainstorm para ambos se eliminan.
  *Evidence*: F009, F010, F021, F025, F029

**Otras restricciones:**

- **Propiedad de `memory/dream`.** FEAT-889 es su dueño único y su Fase 2 (Módulos 8 y 9) está
  especificada, sin descomponer, sobre `runner.py`.
  *Implication*: el adaptador brain entra en FEAT-942 (decisión U5) detrás de un flag que conserva el
  comportamiento actual; la spec debe registrar la enmienda sobre FEAT-889.
  *Evidence*: F026, F028, F029
- **Olvido.** `forget` borra físicamente toda la cadena del claim, deja marcadores de supresión con hash y
  debe impedir la resurrección desde evidencia retenida.
  *Implication*: la cascada va dentro de la misma transacción SQLite; el hecho degradado de una intención y
  la re-inducción de un esquema pasan por la supresión.
  *Evidence*: F004, F018, F022
- **Presupuesto de contexto.** Cuatro secciones fijas, 2000 tokens en total con 10% de margen, hasta 20
  átomos activos en cada petición, ranking por la consulta.
  *Implication*: secciones nuevas con presupuesto propio; una intención `due` se inyecta aunque no solape
  con la consulta; un esquema sustituye o precede a sus átomos miembro.
  *Evidence*: F002, F008, F016, F027
- **No-objetivos de specs aprobadas.** Un plano bitemporal de perfil y "un cuarto subsistema de memoria"
  son no-objetivos de FEAT-571 y FEAT-892; los embeddings de conocimiento de usuario lo son de FEAT-904.
  *Implication*: FEAT-942 debe declarar que amplía esos límites, o limitarse a `valid_from`/`expires_at`
  más la cadena de revisiones.
  *Evidence*: F025, F026, F027
- **`context` y validez de los átomos.** `context` es un límite de primera clase y una preferencia
  explícita vale hasta que se corrige, caduca o se olvida.
  *Implication*: un esquema `basic` no agrega átomos de `context` distinto, y su caducidad nunca toca los
  átomos de origen.
  *Evidence*: F001, F026
- **Dos modelos de configuración.** Flags y presupuestos viven en `AgentMemoryConfig` y `MemoryConfig`,
  unidos por `_manager_config`; `MemoryEvent.kind` es cerrado y `MemoryWriteReceipt` no tiene motivo.
  *Implication*: cada flag se añade en ambos modelos y en el mapeo; los motivos nuevos van en
  `UserMemoryReceipt` o en recibos propios.
  *Evidence*: F008
- **Categorías especiales.** No hay clasificador del art. 9 en `memory/`; `security/redaction.py` solo
  detecta secretos.
  *Implication*: el filtro previo al LLM es código nuevo.
  *Evidence*: F002, F029
- **Dependencias.** numpy, scikit-learn, datasketch y hdbscan no son dependencias del core; el clustering
  actual es coseno en Python puro.
  *Implication*: componentes conexas con union-find no añade ninguna; DBSCAN añadiría scikit-learn al core.
  *Evidence*: F011, F026
- **Convenciones de test.** Funciones `pytest-asyncio` sobre un SQLite real en `tmp_path`; sin golden
  files ni tests de propiedades.
  *Implication*: los golden files del gate y los tests de propiedades de la cascada son convención nueva.
  *Evidence*: F004

### 2.3 Recent History (Relevant)

| Feature | When | Paths | What it did |
|---------|------|-------|-------------|
| FEAT-889 agent-brain (Fase 1, 16/16 tareas) | 2026-12-01 | `memory/dream/`, `memory/user/store.py`, `memory/unified/` | `lease.py`, cambios en `eligibility.py`, drenado por tenant, cascada olvido → brain y cola de olvidos |
| FEAT-921 bots-base-fixes | 2026-12-01 | `memory/dynamics/` | Importación de feedback de dynamics |
| FEAT-930 episodic-cache-fixes | noviembre 2026 | `memory/unified/` | Correcciones de caché episódica |
| FEAT-907 agent-memory-factory-fixes | noviembre 2026 | `memory/agent_memory/` | Contratos de configuración |
| FEAT-904 user-memory-recall-e2e | noviembre 2026 | `memory/user/`, `memory/unified/` | Entrega de perfil en cada petición; descarta embeddings de usuario |
| FEAT-892 agent-memory-mixin (40 tareas) | 2026-11-13..16 | `memory/user/`, `memory/agent_memory/`, `memory/dynamics/` | Crea el plano de usuario y la fachada de memoria del agente |
| FEAT-390 dream-cycle-brain-consolidation | 2026-07-30 | `memory/dream/` | Crea el ciclo dream |

No hay trabajo en curso: todos los índices de memoria tienen `completed_at` y la única rama remota sin
fusionar que toca estas rutas es de septiembre y anterior a la reescritura (F016, comprobado solo contra
refs ya descargadas). El plano es joven: 18 commits en `memory/user` en tres semanas y la cascada de olvido
derivado tiene dos días (F013, F014, F015). La Fase 2 de FEAT-889 no está descompuesta (F029).

---

## 3. Probable Scope

Una spec en tres fases (decisión U1). Cada fase es entregable por separado.

### What's New

**Fase 1 — confirmación e intenciones**
- **Operación `confirm`/`reject` para registros `pending`**, con herramienta para listarlos y resolverlos.
  *If not built*: lo inferido no puede activarse nunca; la "confirmación obligatoria" no tiene transición.
- **`memory/user/intentions`** — `ProspectiveIntention`, `IntentionStore` (tablas en el mismo SQLite),
  `IntentionFilter` determinista. Solo `TimeTrigger` en esta fase.
  *If not built*: los compromisos futuros siguen como `goal` + `expires_at`, sin trigger ni estados.
- **Herramientas de intención en `AgentMemoryToolkit`** (crear, listar, reprogramar, cancelar), con
  fecha-hora ISO con offset obligatoria.
  *If not built*: el agente no puede confirmar el registro en el mismo turno y la intención nace `inferred`.
- **Caducidad con degradación** a `UserKnowledge` con linaje, respetando la supresión.
  *If not built*: intenciones zombis en contexto o pérdida del histórico.
- **Sección `pending_intentions`** en el contexto, con las `due` inyectadas al margen de la consulta.
  *If not built*: la intención vencida solo aparece si la consulta coincide léxicamente con ella.

**Fase 2 — gate determinista**
- **Núcleo puro `ConsolidationGate`** (triage, dedup, componentes conexas, admisión, presupuesto) con
  `GateReceipt` persistido, en un módulo neutral.
  *If not built*: no hay contrato auditable de cuándo no llamar al LLM ni datos para calibrar umbrales.
- **Embeddings opt-in de átomos de usuario** (columna + migración), reutilizando el worker MiniLM de
  episodios, para las etapas de coseno.
  *If not built*: el gate solo deduplica por hash exacto; τ_dup, τ_link y τ_attach no tienen entrada.
- **Adaptador brain**: clustering determinista en `DreamCycleRunner` detrás de un flag en `DreamConfig`
  cuyo valor por defecto conserva el comportamiento actual.
  *If not built*: el ciclo dream sigue con clustering dependiente del orden y sin recibos.

**Fase 3 — Schema Ledger**
- **`memory/user/schemas`** — `UserSchema`, `SchemaEvidence`, `SchemaStore` y un `SchemaInductionRunner`
  por usuario sobre átomos activos (solo nivel `basic`).
  *If not built*: las regularidades del usuario no existen como objeto auditable con evidencia.
- **Filtro determinista de categorías especiales** previo al LLM.
  *If not built*: un cluster con datos del art. 9 puede llegar al LLM de inducción.
- **Cascada de olvido** átomo → esquema e intención → hecho degradado, dentro de la transacción de `forget`.
  *If not built*: quedan derivados con ids colgantes tras un olvido.
- **Sección `user_schemas`** en el contexto, que sustituye a los átomos miembro.
  *If not built*: el esquema confirmado no llega al prompt, o duplica tokens.

### What Changes

- **`memory/user/models.py`::`UserKnowledgeCommand`** — operación `confirm` (y `reject`).  *Evidence*: F001, F003
- **`memory/user/store.py`::`_SCHEMA`** — tablas de intenciones, esquemas, evidencia y recibos; versión 3 → 4.  *Evidence*: F002
- **`memory/user/store.py`::`UserMemoryStore.forget`** — cascada transaccional a derivados.  *Evidence*: F004
- **`memory/agent_memory/toolkit.py`::`AgentMemoryToolkit`** — herramientas de intención y de pendientes.  *Evidence*: F003
- **`memory/agent_memory/models.py`::`AgentMemoryConfig`** — flags `enable_intentions` y `enable_user_schemas`, presupuestos y umbrales.  *Evidence*: F008
- **`memory/agent_memory/factory.py`::`_manager_config`** — mapeo de los flags nuevos.  *Evidence*: F008
- **`memory/unified/models.py`::`MemoryConfig`** — los mismos flags en el modelo interno.  *Evidence*: F002, F008
- **`memory/unified/manager.py`::`UnifiedMemoryManager.prepare_context`** — tareas de candidatos de intenciones y esquemas.  *Evidence*: F002
- **`memory/unified/context.py`::`ContextAssembler.assemble_candidates`** — secciones `pending_intentions` y `user_schemas`.  *Evidence*: F002
- **`memory/dream/runner.py`::`DreamCycleRunner._cluster_by_embedding`** — delega en el núcleo del gate cuando el flag está activo.  *Evidence*: F005
- **`memory/dream/models.py`::`DreamConfig`** — flag y umbrales del gate.  *Evidence*: F006

### What's Untouched (Non-Goals)

- `memory/dream` salvo el paso de clustering: scheduler, lease, `is_eligible`, brain y la regla del
  watermark no cambian.
- `memory/dynamics` (FSRS) y `CrossDomainRouter`: solo tests de guardia.
- `BrainStore` / wiki: ningún esquema ni intención se promueve.
- `ReminderToolkit`: sin cambios ni enlace de código.
- Extracción en segundo plano: sin `kind` nuevo en el Literal de `UserKnowledge`.
- GraphIndex / ArangoDB, y backends: SQLite sigue siendo el único.
- Deferred: sweeper `core` entre dominios — medir antes cuántos `basic` confirmados acumula un usuario.
- Deferred: `EventTrigger` y `ChannelTrigger` — no hay fuente de eventos tipada; requieren un consumidor concreto.
- Deferred: puente intención → `ReminderToolkit` (push fuera de turno) — cuando se pida entrega proactiva.
- Deferred: intenciones o esquemas visibles para otros agentes del tenant — exige enmendar la política de FEAT-892.
- Deferred: proyección a GraphIndex y escritor entrenado — ya diferidos en el brainstorm; `GraphMemoryMixin` no está acoplado a `parrot.memory` (F023).

### Patterns to Follow

- Mutación `BEGIN IMMEDIATE` con replay idempotente por `event_id` y recibo de cinco estados.  *Evidence*: F001, F002
- DDL en línea con versión de esquema y migración a mano en `_configure_locked`.  *Evidence*: F002
- Olvido como borrado físico + marcador de supresión; el test de replay obsoleto como patrón contra la resurrección.  *Evidence*: F004
- Creación explícita por herramienta síncrona con propiedad comprobada en servidor, como `ReminderToolkit`.  *Evidence*: F012
- Filtro puro y determinista previo al LLM, como `is_eligible`.  *Evidence*: F006
- La evidencia de un derivado cita `knowledge_id`; no se revalidan refs de chatstorage fuera de sesión.  *Evidence*: F008

### Integration Risks

- **Valor del Schema Ledger sin demostrar**: se observaron 4–5 átomos activos tras una sesión y ya se
  inyectan hasta 20 por petición; con k=3, s=2, d=7 la mayoría de usuarios no tendrá esquemas. Mitigación:
  la Fase 3 arranca solo si los `GateReceipt` de la Fase 2 muestran clusters admisibles.  *Evidence*: F027
- **El ejemplo guía ("informes en tabla los lunes") exige coocurrencia temporal** que los átomos no
  registran. Mitigación: decidir en la spec si la evidencia se enriquece con sesión y fecha.  *Evidence*: F002, F027
- **Edición de `runner.py`, propiedad de FEAT-889**: conflicto con su Fase 2. Mitigación: flag desactivado
  por defecto y enmienda registrada en FEAT-889.  *Evidence*: F028, F029
- **Embeddings de átomos contradicen un no-objetivo de FEAT-904**. Mitigación: opt-in, enmienda declarada,
  camino sin embeddings conservado.  *Evidence*: F011, F023, F027
- **La etiqueta `explicit`/`inferred` la elige el modelo de extracción**: el gating por átomos activos
  hereda esa debilidad.  *Evidence*: F018
- **Plano joven**: 18 commits en tres semanas y cascada de olvido de dos días. Mitigación: ampliar `forget`
  con tests de regresión propios.  *Evidence*: F013, F015
- **Sin lease multi-host en el plano de usuario**: la caducidad debe ser idempotente en SQL.  *Evidence*: F007, F029
- **Dos herramientas para "recuérdame…"** en agentes con `ReminderToolkit`: el modelo puede elegir de
  forma inconsistente. Mitigación: descripciones de herramienta con la frontera explícita.  *Evidence*: F012

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | `UserKnowledge` ya tiene `status`, `provenance`, `revision`, `supersedes_id`, `valid_from`, `expires_at`, `evidence_refs` y `confirmed_at` | F001, F018 | high | Lectura directa del modelo y del wiki |
| C2 | La identidad es `(tenant_id, agent_id, user_id)` | F001, F009, F018 | high | Modelo, comprobación de identidad y wiki coinciden |
| C3 | No hay ruta que confirme un registro `pending` | F003, F017 | high | Lectura del store y del toolkit más grep vacío, sobre un paquete acotado |
| C4 | El ciclo dream no consume memoria de usuario | F005, F019, F028 | high | Constructor y pipeline leídos; no-objetivo en FEAT-889 |
| C5 | Hay filtro determinista por episodio y tope de grupos; faltan admisión por cluster, presupuesto diario y recibos | F006, F020 | high | `is_eligible`, `DreamConfig` y `DreamCycleReport` leídos |
| C6 | `DreamScheduler` no sirve como host de runners por usuario | F007 | high | Tipado a `DreamCycleRunner`, por tenants, solo con brain |
| C7 | El store de usuario es solo SQLite y las tablas nuevas pueden unirse a la transacción de `forget` | F002, F004 | high | DDL y `forget` leídos; mismo fichero |
| C8 | El plano de usuario no tiene embeddings, sesión ni zona horaria | F002, F008, F023 | high | DDL, scope y greps vacíos |
| C9 | La ruta correcta para intenciones explícitas es una herramienta, no la extracción | F002, F012 | medium | Inferido de las reglas de extracción y del precedente de `ReminderToolkit` |
| C10 | `CrossDomainRouter` y FSRS solo necesitan tests de guardia | F009, F010, F029 | high | Consumidores y `_EXPERIENTIAL_TYPES` verificados |
| C11 | Un camino sin embeddings agrupa átomos lo bastante bien como alternativa al coseno opt-in | F023, F027 | low | Sin datos de calidad de agrupación |
| C12 | El Schema Ledger aporta valor sobre los 20 átomos que ya se inyectan | F027 | low | Volumen observado bajo; el ejemplo guía requiere evidencia temporal inexistente |
| C13 | No hay trabajo en curso que choque en `memory/user`, `agent_memory` ni `unified` | F016, F029 | medium | Índices completos y refs descargadas; sin consultar la red |
| C14 | El adaptador brain choca con la Fase 2 de FEAT-889 | F028, F029 | medium | La Fase 2 edita `runner.py` según la spec, pero no está descompuesta |
| C15 | `InProcessScheduler` puede alojar la caducidad de intenciones sin el brain | F029 | medium | Solo se leyó el esquema de la clase |
| C16 | FEAT-942 amplía no-objetivos de specs aprobadas | F025, F026 | high | Texto literal de las specs |

Distribution: **10** high, **4** medium, **2** low.

> Las dos afirmaciones `low` (C11, C12) afectan a las Fases 2 y 3, no a la Fase 1. La confianza global es
> `medium` porque el alcance elegido incluye las tres fases.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **U1 — ¿Cuánto cubre FEAT-942?** — *Resolved*: las tres piezas en una spec por fases: confirmación +
  intenciones, después el gate, después el Schema Ledger.
  *Resolves claims*: C11, C12 (quedan como riesgos de las Fases 2 y 3)
- [x] **U2 — ¿Relación con `ReminderToolkit`?** — *Resolved*: coexisten. Recordatorio = push fuera de
  turno; intención = contexto en el siguiente turno pertinente. Sin enlace de código.
  *Resolves claims*: C9
- [x] **U3 — ¿Fuente de la zona horaria?** — *Resolved*: fecha-hora absoluta. La herramienta exige ISO con
  offset, el modelo resuelve la expresión relativa y el código solo valida. Sin cambio de contrato.
  *Resolves claims*: C8
- [x] **U4 — ¿Gate con o sin embeddings?** — *Resolved*: coseno opt-in desde el principio, reutilizando el
  worker MiniLM de episodios; columna de embedding y migración para átomos de usuario.
  *Resolves claims*: C11
- [x] **U5 — ¿Dónde va el lado brain del gate?** — *Resolved*: dentro de FEAT-942, modificando `runner.py`
  detrás de un flag cuyo valor por defecto conserva el comportamiento actual.
  *Resolves claims*: C14

### Unresolved (defer to spec / implementation)

Heredadas del brainstorm y no respondidas por el código:

- [ ] **Valores iniciales de k/s/d y de τ_dup/τ_link/τ_attach** — *Owner*: Jesus. Calibrar con `GateReceipt`.
- [ ] **¿`schema_type` y categorías prohibidas en código o configurables?** — *Owner*: Jesus
- [ ] **¿La degradación crea `kind=fact` o un `kind` nuevo?** — *Owner*: Jesus. Un `kind` nuevo amplía un
  Literal persistido (F018).
- [ ] **Host de la caducidad: `InProcessScheduler` o evaluación perezosa en `prepare_context`** —
  *Owner*: Jesus. *Blocks claims*: C15
- [ ] **Base legal, texto de transparencia y si un esquema confirmado es "perfilado" (RGPD)** —
  *Owner*: DPO / asesoría legal

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-942`** — *Rationale*: el brainstorm ya exploró las alternativas, la localización es de
confianza alta y las cinco bifurcaciones quedaron resueltas; el alcance por fases es especificable. La spec
debe declarar tres enmiendas: sobre FEAT-889 (edición de `runner.py`), sobre FEAT-904 (embeddings de
átomos) y sobre FEAT-571/FEAT-892 (plano temporal y nuevo subsistema).

### Alternatives

- **`/sdd-brainstorm FEAT-942`** — si se quiere reabrir la Fase 3 antes de especificarla, dado que su valor
  (C12) es de confianza baja.
- **Manual review** — de las dos decisiones tomadas contra la opción recomendada (U4, U5), que amplían el
  alcance y tocan no-objetivos de specs aprobadas.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-942/state.json` |
| Source (raw) | `sdd/state/FEAT-942/source.md` |
| Research plan | `sdd/state/FEAT-942/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-942/findings/F001-*.md` … `F029-*.md` |
| Lane originals + id map | `sdd/state/FEAT-942/findings/.audit/` |
| Citation probe | `sdd/state/FEAT-942/findings/.audit/citation_probe.json` |
| Synthesis (JSON) | `sdd/state/FEAT-942/synthesis.json` |

**Budget consumed** (profile `loose`):
- Files read: 35 / 100
- Grep calls: 27 / 60
- Git calls: 20 / 20
- Wall time: ~320 s por lane (límite 765 s)
- Truncated: **no**

**Research mode**: tres lanes en paralelo (codebase 16 findings, git 4, wiki 13) fusionados en 28, más un
finding de seguimiento (F029). Ocho consultas del plan no se ejecutaron como lectura propia y se cubrieron
con greps de esquema.

**Citation probe**: comprobación determinista en línea, no el agente `sdd-contract-probe`. 184 citas, 174
verificadas; las 10 restantes son rangos dentro del cuerpo de una función o pseudo-símbolos de módulo, y
ninguna apunta a una ruta o símbolo inexistente.

**No investigado**: si GraphIndex exige un servidor ArangoDB 3.12+ (fuera de alcance); la Completion Note
de TASK-5732; ramas remotas posteriores al último fetch.

**Mode determination**: `auto` → `enrichment` (verbos aditivos en el origen).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara, with Claude |
