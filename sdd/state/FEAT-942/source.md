---
kind: file
jira_key: null
file_path: sdd/proposals/memory-overlay.proposal.md
fetched_at: 2026-12-03T01:50:57Z
summary_oneline: "Memoria evolutiva en ai-parrot: Schema Ledger de usuario, Intention Store con caducidad y ConsolidationGate determinista antes del LLM"
---

# SDD Brainstorm (investigación previa): memoria evolutiva en ai-parrot — grafo de esquemas de usuario, intenciones con caducidad y gate determinista antes del LLM

**Recomendación:** ai-parrot debería incorporar tres piezas nuevas en su propio estilo determinista y contractual. La primera es un *Schema Ledger* auditable sobre SQLite: esquemas de usuario como agregados derivados, con evidencia enlazada a `UserKnowledge`, confirmación obligatoria, caducidad y borrado en cascada. La segunda es un *Intention Store* tipado con ciclo de vida en código, siguiendo el patrón trigger/acción/estado de PIS. La tercera es un `ConsolidationGate` sin LLM delante de `DreamCycleRunner`. Se descarta adoptar un motor externo como Hy-Memory, Graphiti o Mem0: todos escriben con LLM, inducen perfiles y no respetan el contrato de procedencia y confirmación de ai-parrot. También se descarta un grafo temporal nuevo sobre ArangoDB, porque su servidor 3.12+ ya no tiene licencia Apache.\[1\]\[2\]

## TL;DR

- **Esquemas de usuario:** adoptar de Hy-Memory/DCPM la *forma*: esquemas *basic* por dominio, *core* transversales, aristas `evidence_ref` y una ruta de lectura sin LLM. **No** adoptar su *contenido*, que induce patrones psicológicos. En ai-parrot, un esquema debe ser un agregado operativo de átomos ya confirmados, con soporte mínimo verificable, estado `pending` hasta que el usuario lo confirme y retirada automática cuando su evidencia se olvida.
- **Intenciones con caducidad:** son una capa propia, no un `goal` con `expires_at`. PM-Bench, TriggerBench y PIS (2026) muestran que las memorias retrospectivas fallan en memoria prospectiva. PIS, que pone el ciclo de vida en código y el LLM solo en tareas acotadas, llega a 82,9% Set-F1 en PM-Bench frente al 65,1% del mejor scaffold publicado (auto-reportado). Al expirar, la intención se degrada a hecho ordinario, como en la capa L7 de Hy-Memory.\[3\]
- **Gate determinista:** "sin clusters admisibles no hay LLM". La secuencia es triage por watermark, dedup, clustering por componentes conexas o DBSCAN, admisión por soporte, sesiones, novedad y presupuesto, y `add_evidence` determinista si el cluster cae sobre un esquema existente. Hay ahorros documentados (SAGE: 16–18% menos llamadas LLM como gate para A-Mem). Los escritores entrenados (Memory-R1, Hy-Memory-30B-A3B) aportan márgenes pequeños y no compensan todavía frente a reglas.

## Key Findings

1. **Hy-Memory / DCPM es verificable, pero varios umbrales del brief no aparecen en las fuentes primarias.** El paper (arXiv 2606.09483) confirma:
   - System 1 síncrono con ADD/SUPERSEDE/UPDATE y cadenas `Supersedes`/`SupersededBy` doblemente enlazadas.\[4\]\[5\]
   - System 2 con preproceso sin LLM: triage y DBSCAN en dos etapas (ε1=0,35, ε2=0,25, `min_samples`=3 según los detalles de implementación).\[5\]
   - Agente de inducción con cuatro herramientas (`create_schema`, `create_intention`, `add_evidence`, `add_edge`).\[4\]\[5\]
   - Sweeper con θ_beh=0,72 (similitud conductual alta) y θ_sem=0,40 (similitud semántica baja), agregado por union-find.\[5\]
   - Ruta de lectura sin LLM.\[4\]\[5\]

   El README define L6 SCHEMA como "mental models" y L7 INTENTION como intenciones prospectivas con expiración que se degradan a hechos ordinarios al caducar.\[3\] **No se pudieron confirmar** el dedup coseno ≥0,92, el mínimo de ≥5 esquemas para el sweeper ni el umbral 0,70 (el paper usa 0,72/0,40). Tampoco el nombre del campo de expiración ni el mecanismo exacto de degradación. El único dedup encontrado es el de intenciones en lectura, 0,95 por defecto (PR #277 del repo).\[6\]
2. **La memoria prospectiva es un eje distinto.** En PM-Bench (COLM 2026) el mejor agente, GPT-5.4, solo llega a 65,1% F1.\[7\] En PIS, todas las memorias retrospectivas evaluadas (Mem0, A-Mem, Letta…) quedan **por debajo** del baseline sin memoria con DeepSeek-Chat: 46,5%–58,3% frente a 67,7%.\[8\]
3. **Hay que validar lo complejo frente a un RAG crudo bien configurado.** RAW-RAG (arXiv 2610.30755) queda primero en 6 de 7 configuraciones de LoCoMo, LongMemEval, MEME y MemoryAgentBench, con 0,13–5,53 puntos sobre el mejor sistema agéntico.\[9\] La conclusión para ai-parrot es conservar la evidencia cruda (`chatstorage/v1/...`) como verdad y tratar los esquemas como índice, nunca como sustituto.
4. **El riesgo principal de A-MEM y similares es la "evolución" sin versionado.** Graphiti (validez bi-temporal), DCPM (cadenas supersedes) y Mem0g (invalidar en vez de borrar) convergen en el patrón que `UserKnowledge` ya tiene (`supersedes_id`, `revision`, `status`).\[5\]\[10\]\[11\] El hueco es extenderlo a agregados.
5. **La privacidad es el factor decisivo en la UE.** LinEra (arXiv 2611.18133) formaliza que olvidar una entrada exige olvidar su *linaje*.\[12\] ForgetMeNot (Jarin, Le, Markopoulou, UC Irvine; arXiv 2611.29804) auditó cinco agentes comerciales en unas 3.800 sesiones. Reporta que la memoria visible al usuario revela de media alrededor de un 20% menos de atributos de los que el agente almacena, y que los cinco agentes muestran fuga tras el borrado.

## Problem Statement

`parrot/memory` ya cubre memoria episódica, memoria de usuario atómica (`UserKnowledge`), consolidación offline del conocimiento operativo (`DreamCycleRunner` → `BrainStore`/wiki) y ranking FSRS. Le faltan tres capacidades que la literatura 2025–2026 asocia al salto de "memoria como recuperación" a "memoria como cognición":

1. **Estructuras de orden superior sobre el usuario.** Hoy cada `UserKnowledge` es un átomo. No hay forma de representar regularidades como "pide informes en tabla los lunes para el comité" con evidencia enlazada y recuperarlas como un objeto auditable.
2. **Compromisos futuros con semántica propia.** `goal` + `expires_at` no distingue trigger temporal de trigger por evento, ni pendiente/vencida/cumplida/cancelada, ni qué ocurre al expirar.
3. **Control de coste y determinismo en la consolidación.** El dream cycle agrupa por coseno y llama al LLM, pero no tiene un contrato de "cuándo NO llamar" auditable, presupuestado por tenant y reproducible.

La tensión central es que Hy-Memory induce con LLM estilos cognitivos y modelos mentales latentes (su sweeper produce descripciones como "escala el compromiso tras costes hundidos").\[5\] ai-parrot, en cambio, exige procedencia verificable, confirmación de lo inferido, aislamiento por tenant, olvido en cascada y ausencia de perfilado psicológico.

## Constraints & Requirements

- **Determinismo primero.** Decidir *si* invocar un LLM se hace en código, con umbrales configurables y recibo. El LLM solo redacta enunciados o estructura texto en campos tipados.
- **Contratos intactos.** Se mantienen `MemoryRequestScope` inmutable, `event_id` idempotente, `MemoryWriteReceipt` (`applied/duplicate/conflict/ignored/storage_unavailable`) y `evidence_refs` en formato `chatstorage/v1/...` / `event:<id>`.
- **Procedencia.** Lo inferido nace `pending` y solo lo `explicit` o confirmado pasa a `active`. Ningún esquema se apoya en evidencia `pending`, `superseded` o `invalidated`.
- **Aislamiento.** Los esquemas son por `(tenant_id, user_id)`. `CrossDomainRouter` no los comparte entre agentes salvo opt-in. Nunca se promueven al `BrainStore`/wiki, cuyo prompt prohíbe datos personales.
- **RGPD.** Cuatro requisitos:
  - Minimización (art. 5).
  - Exclusión de categorías especiales (art. 9).
  - Olvido con linaje (art. 17).
  - Ninguna decisión automatizada basada en perfiles (art. 22): los esquemas solo personalizan la respuesta.
- **FSRS.** No se aplica a esquemas ni intenciones. Caducan por falta de refuerzo de evidencia o por expiración.
- **Licencias.** Solo MIT, BSD o Apache-2.0. Se señalan AGPL/GPL y BUSL como problemáticas.
- **Async-first.** Runners con lease (como `DreamScheduler`) e idempotentes.

## Marco: surveys y benchmarks

- **"Memory in the Age of AI Agents: A Survey — Forms, Functions and Dynamics"** (Hu et al., arXiv 2512.13564, 2025). Organiza el campo en tres ejes:\[13\]
  - *Formas*: token-level (plana 1D, planar 2D, jerárquica 3D), paramétrica y latente.\[14\]
  - *Funciones*: factual (usuario/entorno), experiencial (casos, estrategias, habilidades) y de trabajo.
  - *Dinámicas*: formación, evolución y recuperación.

  Aplicado a ai-parrot: `UserKnowledge` es factual plana; `EpisodicMemory`/`BrainStore` son experienciales; el Schema Ledger sería factual *jerárquica*. La memoria prospectiva no tiene casilla clara, lo que justifica modelarla aparte.
- **Benchmarks:**
  - LoCoMo (ACL 2024, arXiv 2402.17753). Solo 10 conversaciones, así que las diferencias de pocos puntos son frágiles.\[15\]
  - LongMemEval (arXiv 2410.10813), con actualización de conocimiento y razonamiento temporal.
  - PersonaMem-v2 (arXiv 2512.06688).
  - PM-Bench (arXiv 2607.12385) y TriggerBench (arXiv 2606.23459) para memoria prospectiva.
- **Advertencia.** RAW-RAG y "Memory Tax" (arXiv 2610.34073) muestran que muchos papers comparan contra RAG mal configurado.\[16\] Todas las cifras aquí son **auto-reportadas** salvo indicación.

## Capítulo 1 — Grafo de esquemas de usuario

### 1.1 Sistemas revisados

**Hy-Memory / DCPM.** "Memory Beyond Recall: A Dual-Process Cognitive Memory System for Self-Evolving LLM Agents". Tianxiang Fei, Mingyang Song, Mao Zheng, Xiang Yu (Tencent).\[4\]\[17\] Año 2026, EMNLP 2026: el README dice "Accepted at EMNLP 2026" y ACL Anthology lo cataloga como Findings, 2026.findings-emnlp.1918. arXiv 2606.09483; repo Tencent-Hunyuan/Hy-Memory (Apache-2.0).\[3\]\[18\]

- **Mecanismo.** Jerarquía de entradas crudas y hechos → identidad y cadenas de revisión → esquemas de dominio, intenciones latentes y patrones transversales. En el grafo superior, esquemas e intenciones son nodos "co-iguales", cada uno con aristas `evidence_vdb_ref` a sus hechos.\[4\] El sweeper agrupa por union-find pares de dominios distintos con similitud conductual >0,72 y semántica <0,40, e induce un *core schema* con una llamada LLM por grupo. La entrada cruda se persiste antes de cualquier LLM.\[4\]\[5\]
- **Resultados.** System 2 aporta sobre todo en inferencia implícita entre sesiones (hasta +5,20 en PersonaMem-v2) y casi nada en recuerdo literal (auto-reportado).\[4\]\[5\]
- **Qué adoptar:** tipos hermanos esquema/intención, aristas de evidencia, `add_evidence` como operación de primera clase, distinción basic/core y lectura sin LLM.
- **Qué no adoptar:** el espacio "conductual-cognitivo" inferido por LLM (perfilado psicológico) y la inducción sin confirmación. Tampoco se verificó versionado de los nodos del grafo.

**Zep / Graphiti.** "Zep: A Temporal Knowledge Graph Architecture for Agent Memory". Preston Rasmussen, Pavlo Paliychuk, Travis Beauvais, Jack Ryan, Daniel Chalef. Año 2025, preprint arXiv 2501.13956; repo getzep/graphiti (Apache-2.0).\[19\]\[20\]

- **Mecanismo.** Grafo de episodios, entidades/hechos y comunidades.\[21\] Cada arista lleva texto, embedding, episodios de soporte y cuatro marcas: `valid_at`/`invalid_at` (tiempo real) y `created_at`/`expired_at` (transacción).\[22\] Ante contradicción se invalida, no se borra.\[11\]\[23\]\[24\]
- **Resultados.** Hasta +18,5% de precisión y −90% de latencia en LongMemEval (auto-reportado). La crítica de Mem0 sobre el coste en tokens sigue abierta.\[11\]\[24\]
- **Qué adoptar:** el modelo bi-temporal y la lista de episodios como `evidence_refs`.

**Mem0 / Mem0g.** "Mem0: Building Production-Ready AI Agents with Scalable Long-Term Memory". Prateek Chhikara, Dev Khant, Saket Aryan, Taranjeet Singh, Deshraj Yadav. Año 2025, arXiv 2504.19413.\[8\]\[25\]

- **Mecanismo.** Un LLM decide ADD/UPDATE/DELETE/NOOP frente a los vecinos vectoriales.\[26\] Mem0g añade un grafo de tripletas y marca relaciones obsoletas como inválidas.\[10\]\[27\]
- **Resultados en LoCoMo** (LLM-as-judge, auto-reportado): Mem0 66,88%, Mem0g 68,44%, ChatGPT memory 52,90%, contexto completo 72,90%. Según su §4.5, Mem0 ocupa de media 7k tokens por conversación y Mem0g unos 14k, frente a más de 600k del grafo de Zep.
- **Qué adoptar:** poco nuevo. Su DELETE destructivo es justo lo que ai-parrot evita.

**A-MEM.** "A-MEM: Agentic Memory for LLM Agents". Wujiang Xu et al. Año 2025, arXiv 2502.12110;\[28\] repo agiresearch/A-mem (MIT según fuente secundaria). Venue no verificado.

- **Mecanismo.** Notas Zettelkasten con contexto, keywords, tags y enlaces generados por LLM. Añadir una nota puede reescribir notas antiguas ("memory evolution").\[29\]
- **Resultados.** Según un análisis de terceros, sin enlaces ni evolución el F1 multi-hop cae de 27,02 a 9,65.\[30\]
- **Riesgo.** Evolución sin historial y enlaces alucinados.\[30\] En PIS fue de los más caros: 22,0 min y 7,84M tokens.\[8\]
- **Qué adoptar:** solo enlaces tipados entre átomos, generados por reglas.

**Generative Agents.** Park et al., UIST 2023, arXiv 2304.03442.

- **Mecanismo.** La reflexión se dispara cuando la suma de importancias (1–10) de los eventos recientes supera el umbral de 150. Según el §4.2 del paper, en la práctica los agentes reflexionaban "aproximadamente dos o tres veces al día". Usa los 100 registros más recientes y escribe *insights* con punteros a los recuerdos citados, formando un árbol de reflexiones.\[31\]
- **Qué adoptar:** el disparador acumulativo como gate y la obligación de citar hojas.

**EverMemOS.** Chuanrui Hu et al., ACL 2026 (long), arXiv 2601.02163.\[32\]

- **Mecanismo.** *MemCells* con episodio, hechos, *foresight* con validez [t_start, t_end] y fuente.\[33\] Se asignan por umbral a la *MemScene* más cercana.\[34\] El perfil se refresca desde resúmenes de escena, no de turnos, para separar rasgos estables de estados temporales.\[35\]
- **Resultados.** SOTA auto-reportado en LoCoMo y LongMemEval.\[36\]
- **Qué adoptar:** asignación incremental por umbral y derivación de agregados a partir de agregados intermedios.

**Otros sistemas revisados:**

- **MemOS** (Zhiyu Li et al., arXiv 2507.03724, Apache-2.0). El *MemCube* encapsula contenido con metadatos de procedencia y versionado.\[37\] Se adopta el "sobre" con procedencia, que ai-parrot casi ya tiene.
- **Nemori** (Nan et al., arXiv 2508.03341; licencia n/v). Ciclo *predict-calibrate*: solo destila lo que el conocimiento existente no predijo.\[38\] Es un buen criterio de novedad para no reescribir esquemas que ya explican la evidencia.
- **Cognee** (topoteretes/cognee, Apache-2.0). Pipeline ECL que construye un grafo tipado.\[39\] Sirve de referencia para restringir con una ontología cerrada los tipos de esquema.
- **Revisados en superficie** (sin profundidad en esta sesión): HippoRAG/HippoRAG 2 (MIT según tercero), GraphRAG, MemoryBank (arXiv 2305.10250), MIRIX (arXiv 2507.07957), G-Memory, LangMem, MemInsight y RMM. Comparten escritura con LLM y abstracción sin confirmación, por lo que no cambian la recomendación.

### 1.2 Patrón convergente y adaptación a ai-parrot

Todos siguen el esqueleto átomos con procedencia → agrupación → abstracción con aristas de evidencia → lectura por traversal. Lo que difiere es *quién decide* y *qué se permite abstraer*. En ai-parrot, un esquema es un *agregado operativo*, no una inferencia psicológica:

| Campo | Contenido | Origen |
|---|---|---|
| `schema_id`, `tenant_id`, `user_id` | Clave con aislamiento | MemOS |
| `level` | `basic` (un dominio) \| `core` (basics de ≥2 dominios) | DCPM |
| `domain`, `schema_type` | Taxonomía cerrada: `routine`, `preference_pattern`, `constraint_pattern`, `workflow_habit`, `communication_style` (formato/idioma, no personalidad) | Cognee |
| `statement`, `normalized_key` | Enunciado redactado por LLM o plantilla | DCPM / `UserKnowledge` |
| `evidence_refs` | IDs de `UserKnowledge` **activos** + refs chatstorage | DCPM, Generative Agents |
| `support_count`, `distinct_sessions`, `span_days` | Calculados en código | Gate |
| `status` | `proposed` → `pending` → `active` → `stale` → `retracted`; `superseded` | `UserKnowledge`, Graphiti |
| `valid_from`, `valid_to`, `created_at`, `retracted_at` | Bi-temporal | Graphiti |
| `review_at` | Caducidad blanda | EverMemOS |
| `revision`, `supersedes_id` | Cadena de revisiones | DCPM |
| `derivation` | `rule_id`, versión de prompt, modelo, hash del cluster | Auditoría |

**Evidence gating (en código):**

- **Soporte mínimo de un `basic`:** ≥k átomos activos, de ≥s sesiones, en ≥d días. Valores iniciales: k=3 (como `min_samples` de DCPM), s=2, d=7.
- **Fuentes de un `core`:** solo agrupa `basic` en estado `active`.
- **Categorías prohibidas (art. 9):** un cluster con átomos de estas categorías se descarta *antes* del LLM.
- **Validación posterior al LLM:** la salida pasa por Pydantic y debe incluir `cited_ids` ⊆ cluster.
- **Confirmación:** todo esquema nace `pending` y solo entra en `prepare_memory` tras confirmación.

**Revisión y retirada:**

- Cuando un átomo pasa a `superseded`, `invalidated` u olvidado, el código recalcula el soporte. Por debajo del mínimo, el esquema pasa a `stale` y luego a `retracted`.
- Si el usuario pidió `forget`, se aplica *derivative forget*: borrado del esquema y de los `core` dependientes.
- LinEra muestra que el "radio de olvido" crece con el número de fuentes, con supervivencia aproximada de (1−p)^f.\[40\] Por eso los esquemas deben derivarse de clusters acotados, nunca de "todo el historial".

**Lectura** sin LLM: `prepare_memory` recupera los esquemas `active` por `domain`/BM25/coseno, dentro de un presupuesto `schema_block_tokens`, mostrando el contador de evidencia. La API `list_schemas`/`confirm`/`reject`/`forget` cierra la brecha de transparencia que documenta ForgetMeNot.

## Capítulo 2 — Intenciones con caducidad (memoria prospectiva)

### 2.1 Papers y sistemas

**PM-Bench.** "PM-Bench: Evaluating Prospective Memory in LLM Agents". Genglin Liu, Saadia Gabriel (UCLA).\[7\] COLM 2026, arXiv 2607.12385; repo genglinliu/PMBench.\[41\]

- **Mecanismo.** Adapta el paradigma *Virtual Week*: 7 días simulados y 80 pasos de decisión, durante los que el agente sigue con su actividad y decide si toca alguna tarea diferida.\[42\]
- **Resultados.** Máximo de 65,1% F1 (GPT-5.4). Ninguna estrategia domina en todos los modelos.\[7\]
- **Qué adoptar:** como suite de regresión.

**PIS — Prospective Intention Store.** "Making Prospective Memory SLM-Shaped: Typed Intention Stores for Small-Model Agents". Jinqing Zhao, Chengcan Wu (Peking University). Año 2026, arXiv 2609.01272; enviado a NeurIPS 2026, sin código publicado.\[8\]

- **Mecanismo.**
  - Cada intención es I=(φ, α, σ), con σ ∈ {pending, done, canceled}.\[8\]
  - Cada paso ejecuta Form → Revise → Filter → Decide.\[8\]
  - **Lo estructural va en código:** el filtro por día, horizonte, reloj y etiquetas discretas, los predicados de reloj y el marcado `done`.\[8\]
  - El LLM solo estructura texto en filas tipadas, aplica parches tipados (`reschedule`/`override`/`cancel`) y juzga triggers de evento o canal.\[8\]
- **Resultados** (auto-reportados):
  - DeepSeek-Chat: 82,9% Set-F1, con 22,2% de fallo en actualizaciones y 0,0% entre días.\[8\]
  - Gemma-E2B: de ≤6,6% con memorias retrospectivas a 66,2%.\[8\]
  - Qwen3.5-4B: 70,1%.\[8\]
- **Qué adoptar:** casi todo el contrato.

**Pro-Memory.** arXiv 2611.05731 (2026). Mantiene intenciones pendientes **enlazadas a evidencia** y las realiza de forma selectiva cuando procede. Se evalúa en PM-Bench y ProactiveBench (12 flujos, 233 eventos).\[42\]\[43\] Qué adoptar: el vínculo intención → evidencia y la realización selectiva para no molestar.

**TriggerBench** (arXiv 2606.23459). Según PIS, muestra un rendimiento prospectivo muy inferior al retrospectivo emparejado.\[8\] **"When Should Agents Check External State?"** (arXiv 2609.37125) presupuesta las consultas a canales externos. De ambos solo se revisó la cita.

**EverMemOS Foresight.** Descarta en recuperación los objetos con t_now ∉ [t_start, t_end].\[35\] Es el TTL determinista más simple de los revisados.

**Hy-Memory L7.** Intenciones "con expiración; degradadas a hechos ordinarios al expirar" (README).\[3\] Las crea un `intention_detector` ligero en escritura y también System 2 vía `create_intention` (issue #493, solo snippet).\[44\] Dedup en lectura con 0,95 por defecto (PR #277).\[6\]

**Graphiti** distingue `invalid_at` ("dejó de ser cierto") de `expired_at` ("el sistema lo invalidó").\[45\] La distinción es útil para auditar por qué una intención salió del contexto.

### 2.2 Ciclo de vida propuesto (`ProspectiveIntention`)

Campos:

- `intention_id` y scope.
- `statement`, `action_hint`.
- `trigger`: `TimeTrigger(at | window)` \| `EventTrigger(kind, match)` \| `ChannelTrigger` (diferido).
- `status`, `provenance`, `evidence_refs`.
- `valid_from`, `due_at`, `expires_at`, `grace`.
- `revision`, `supersedes_id`, `fulfilled_by`, `demoted_to`.

| Desde | Evento | Hacia | Quién decide |
|---|---|---|---|
| — | "Recuérdame…" / extracción `explicit` | `pending` | LLM estructura (Form); código valida el trigger |
| — | Extracción `inferred` | `proposed` | Código |
| `proposed` | Usuario confirma | `pending` | Código |
| `pending` | Reloj ∈ ventana o `EventTrigger` coincide | `due` | **Código** |
| `due` | Mencionada/ejecutada y aceptada | `fulfilled` | Código (`fulfilled_by`) |
| `pending`/`due` | Cancelar / reprogramar / cambiar acción | `canceled` / nueva revisión | LLM propone parche tipado; código aplica |
| `pending`/`due` | `now > expires_at + grace` | `expired` → `demoted` | **Código**: crea `UserKnowledge(kind=fact, value="tenía previsto X para <fecha>")` con linaje (semántica L7) |
| cualquiera | `forget` | borrado + derivative forget | Código |

**Disparo proactivo:** en `prepare_memory`, un `IntentionFilter` determinista selecciona las intenciones `due` y las `pending` dentro de un horizonte, y las inyecta en el bloque `pending_intentions` con su presupuesto. El agente decide cómo mencionarlas. Sin *push* fuera de turno por defecto (diferido).

**Por qué no basta `goal` + `expires_at`.** Un `goal` es un estado declarativo; una intención es un compromiso con trigger. En la tabla de PIS con DeepSeek, Mem0 llega al 100% de fallo en actualizaciones, y la recuperación por similitud produce falsas alarmas con notas obsoletas.\[8\]

## Capítulo 3 — Gate determinista antes del LLM

### 3.1 Técnicas en la literatura

**DCPM System 2.**

- **Fase 1, sin LLM:** triage de hechos no incorporados, DBSCAN en dos pasadas (ε 0,35/0,25, `min_samples` 3; valores del experimento, que pueden diferir de los defaults de hy-memory 2.0.x), centroide y contexto de grafo bidireccional.\[5\]
- **LLM:** se invoca solo *por cluster*.\[4\]\[5\]
- **Sweeper:** solo actúa sobre colisiones que superan 0,72/0,40. Ambos espacios usan embeddings bge-m3 de 1024 dimensiones.\[5\]

**SAGE.** arXiv 2605.30711 (2026).

- **Mecanismo.** Novedad por densidad von Mises-Fisher sobre los embeddings, con umbral adaptativo. Lo claramente nuevo es ADD y lo claramente redundante es NOOP, ambos sin LLM; solo lo dudoso va al LLM.\[46\]
- **Resultados** (auto-reportados): como gate de A-Mem evita el 16–18% de las llamadas LLM. Con GPT-4o-mini, 3,4× menos coste y 2,5× menos latencia en escritura, con una pequeña pérdida en el juez.\[46\]
- **Qué adoptar:** la banda de incertidumbre con dos umbrales.

**A-MAC** (arXiv 2603.04549). Score lineal interpretable S(m)=Σwᵢ·{Utilidad, Confianza, Novedad, Recencia, Prior de tipo} con umbral θ.\[47\] Se adopta con pesos fijos como `AdmissionPolicy` auditable.

**Otros gates:**

- **ConsistencyGate** (arXiv 2607.22962): auto-consistencia con K muestras y umbral τ.\[48\] No es determinista, pero sirve como segundo gate opcional para inferencias de alto impacto.
- **Gated-Memory Routing** (arXiv 2609.00237): gate MMR relevancia − redundancia; trivial de implementar con λ fijo.\[49\]
- **Generative Agents:** Σ importancia > 150.\[50\]

**Sleep-time compute.** "Sleep-time Compute: Beyond Inference Scaling at Test-time". Kevin Lin, Charlie Snell, Yu Wang, Charles Packer, Sarah Wooders, Ion Stoica, Joseph E. Gonzalez. Año 2025, arXiv 2504.13171 (Letta).\[51\]

- **Resultados** (auto-reportados):
  - ~5× menos cómputo en test para igual precisión en Stateful GSM-Symbolic y Stateful AIME.
  - Hasta +13% y +18%, respectivamente, al escalar.
  - 2,5× menos coste medio por consulta en Multi-Query GSM-Symbolic.
- **Matiz.** Solo compensa si las consultas futuras son predecibles.\[52\]
- **Implicación para ai-parrot:** consolidación offline, y no consolidar usuarios inactivos. Letta lo ofrece hoy como "dreaming".\[53\]

**Coste de no gatear.** En PIS sobre PM-Bench, A-Mem y Letta consumen 22,0 y 23,9 minutos y 7,84M y 8,11M tokens con DeepSeek.\[8\]

### 3.2 Enfoque opuesto: escritores entrenados

**Memory-R1.** Sikuan Yan et al., ACL 2026 (long), arXiv 2508.19828; repo yansikuan/memory-r1.\[54\]

- **Mecanismo.** Memory Manager entrenado con PPO/GRPO que elige ADD/UPDATE/DELETE/NOOP con recompensa por acierto final. Mejora con solo 152 pares QA.\[55\]
- **Hallazgo útil.** Los gestores *vanilla* confunden evolución con contradicción (DELETE+ADD), algo que ai-parrot ya evita con `superseded`.\[56\]

**Hy-Memory-30B-A3B.** Tianxiang Fei, Jiazheng Kang, Mao Zheng, Xingyan He, Xiang Yu. Año 2026, arXiv 2610.22196;\[57\] pesos tencent/Hy-Memory-30B-A3B (MoE con unos 3B activos; FP8/GGUF).\[3\]\[58\]\[59\]

- **Mecanismo.** Distilación on-policy de los protocolos de Mem0, MemOS y Hy-Memory. Después, RL con sondas por chunk, crédito atribuido, penalización por sobre-almacenamiento y GRPO a nivel de chunk.\[59\]\[60\]
- **Resultados** (auto-reportados, submuestras del 20%): 55,49% de media macro frente a 54,62% de Claude Opus 5; 56,89 en EverMemOS, no visto en entrenamiento.\[61\]\[62\] El margen es de menos de un punto.\[59\]

**¿Cuándo compensan?** Solo con volumen que justifique autoalojar un MoE de 30B, un set de evaluación propio y la escritura como cuello de botella. Hoy no se cumple nada de esto en ai-parrot. Se mantiene una interfaz `MemoryWriter` agnóstica y se difiere la decisión.

### 3.3 `ConsolidationGate` propuesto

Cada etapa puede cortar y emitir `GateReceipt(stage, reason, counts)`:

1. **Watermark/triage:** átomos `active`, ya sean explícitos o confirmados, posteriores al watermark y sin enlazar. Con menos de `n_min_new`, para (`insufficient_new_evidence`).
2. **Elegibilidad:** excluye categorías prohibidas, `pending` y cualquier átomo ajeno al tenant (invariante comprobada).
3. **Dedup:** hash exacto de `normalized_key`+`value`, y después coseno ≥ τ_dup. El 0,92 de Hy-Memory no está confirmado, así que hay que calibrarlo.
4. **Clustering determinista.** Por defecto, componentes conexas del grafo umbral (coseno ≥ τ_link) con union-find, que es independiente del orden. Alternativa: DBSCAN con los parámetros de DCPM, ordenando la entrada por `event_id` porque los puntos frontera dependen del orden.
5. **Asignación sin LLM:** si el centroide está a ≥ τ_attach de un esquema existente del mismo dominio, se ejecuta `add_evidence` en código (soporte, sesiones, `review_at`).
6. **Admisión:** tamaño ≥k, sesiones ≥s, span ≥d y novedad dentro de la banda incierta (SAGE). Score A-MAC con pesos fijos opcional.
7. **Presupuesto:** máximo de clusters por ejecución y de llamadas por tenant/día; sin presupuesto, se aplaza.
8. **Solo entonces, LLM:** plantilla cerrada, `cited_ids` y validación posterior.
9. **Sweeper core (diferible):** solo con ≥N `basic` activos (el "≥5" no está confirmado). Usa la regla de doble umbral de DCPM sobre `schema_type` y atributos estructurados, **no** sobre descripciones psicológicas.

El mismo gate, con el disparador acumulativo de Generative Agents, sirve para el dream cycle episódico/brain actual. Esto cierra el hueco (c).

## Panorama comparativo

"n/v" = no verificado. Todas las cifras de benchmark son auto-reportadas.

| Sistema | Taxonomía | Escritura | Conflictos | Consolidación offline | Olvido/decay | Procedencia | Multi-tenant/privacidad | Backends | Licencia | Benchmarks |
|---|---|---|---|---|---|---|---|---|---|---|
| Hy-Memory / DCPM | Raw, hechos, resúmenes, identidad, esquemas, intenciones | LLM | ADD/SUPERSEDE/UPDATE, cadena doble | System 2 nocturno, preproceso sin LLM | Intenciones expiran → hechos | `evidence_vdb_ref` | `user_id`; perfilado psicológico | Chroma, Qdrant, FAISS, Kuzu, Neo4j | Apache-2.0 | +5,20 PersonaMem-v2 |
| Zep / Graphiti | Episódica, semántica, comunidades | LLM | Invalidación bi-temporal | Comunidades | Invalidación | Episodios por arista | `group_id` | Neo4j, FalkorDB | Apache-2.0 | Hasta +18,5% LongMemEval |
| Mem0 / Mem0g | Semántica (+grafo) | LLM | ADD/UPDATE/DELETE/NOOP | No | n/v | Parcial | `user_id` | Vector + grafo | Apache-2.0 (MemOS dice MIT) | LoCoMo 66,88 / 68,44 |
| A-MEM | Notas enlazadas | LLM | Evolución in-place | No | No | Enlaces LLM | n/v | ChromaDB | MIT (secundaria) | F1 multi-hop 27,02 |
| Generative Agents | Observaciones, reflexiones, planes | LLM | No | Σ importancia >150 | Recency 0,995 | Punteros | No | Memoria | n/v | Credibilidad |
| Letta / MemGPT | Bloques core + archivo | LLM (tools) | Reescritura | Sleep-time / dreaming | n/v | n/v | Por agente | n/v | Apache-2.0 (n/v; MemOS dice MIT) | ~5× menos cómputo test |
| MemOS | Texto, activación, paramétrica | LLM | Versionado MemCube | Scheduling | n/v | MemCube | user/sesión | Varios | Apache-2.0 | SOTA LoCoMo |
| EverMemOS | Episodios, hechos, foresight, perfil | LLM | Perfil por escena | MemScenes incrementales | Foresight [t_start,t_end] | Fuente | n/v | n/v | n/v | SOTA LoCoMo/LongMemEval |
| Nemori | Episódica + semántica | LLM | Calibración | Asíncrona | n/v | Anclas temporales | n/v | n/v | n/v | ~88% menos tokens (secundario) |
| Memory-R1 | Banco de hechos | LLM con RL | Ops aprendidas | No | No | No | No | Vector | n/v | Mejora con 152 QA |
| PIS | Prospectiva tipada | LLM acotado + código | Parches tipados | No | done/canceled | Evidencia | n/v | Store externo | Sin código | PM-Bench 82,9% |
| Cognee | Grafo tipado | LLM (ECL) | n/v | memify | n/v | Grafo | Datasets | Grafo + vector | Apache-2.0 | n/v |
| **ai-parrot (actual)** | Episódica, user fact/pref/goal/constraint, brain | LLM ≤8 candidatos/turno | supersedes, `revision` | Dream cycle → wiki | FSRS (no usuario), `expires_at` | `evidence_refs`, explicit/inferred | Scope inmutable, derivative forgets | SQLite, pgvector, Redis, FAISS, ArangoDB | MIT | — |

## Options Explored

### Opción A — Schema Ledger + Intention Store + ConsolidationGate en `parrot/memory` (SQLite/pgvector)

**Descripción.** Tres submódulos nuevos:

- `user/schemas`: `UserSchema`, `SchemaEvidence`, `SchemaStore`.
- `user/intentions`: `ProspectiveIntention`, `IntentionStore`, `IntentionFilter`.
- `dream/gate`: `ConsolidationGate`, `GateReceipt`, `AdmissionPolicy`.

El grafo es relacional: tablas de nodos y aristas (`schema_evidence`, `schema_member` core→basic, `intention_evidence`) sobre el backend de `UserMemoryStore`. La lectura se hace por SQL + BM25/coseno, sin LLM.

**Pros.**

- Reutiliza scope, receipts, `evidence_refs`, revisiones y derivative forgets.
- Determinista y testeable.
- Sin dependencias pesadas.
- Cascada transaccional en una sola base.
- Coherente con RAW-RAG: la evidencia cruda sigue siendo la verdad.

**Cons.**

- Multi-salto menos expresivo, aunque con dos niveles bastan joins.
- Sweeper O(n²) por usuario, asumible con n pequeño.

**Effort:** Medium.

| Package | Purpose | Notes |
|---|---|---|
| numpy | Coseno, centroides | BSD-3 (re-verificar) |
| scikit-learn | DBSCAN opcional | BSD-3-Clause (cabecera SPDX vista) |
| sentence-transformers (ya opt-in) | Embeddings MiniLM 384d | Apache-2.0 (re-verificar) |
| datasketch (opcional) | MinHash/LSH near-dup | MIT (re-verificar) |
| hdbscan (opcional) | Clustering sin ε | BSD-3 (re-verificar) |
| pydantic | Validación post-LLM | MIT |

**Existing Code to Reuse:**

- `UserKnowledge`/`UserMemoryStore` (upsert/correct/forget, derivative forgets, `status`, `revision`, `supersedes_id`, `valid_from`/`expires_at`).
- `MemoryRequestScope`, `MemoryEvent`, `MemoryWriteReceipt`.
- Clustering de `DreamCycleRunner`.
- Lease de `DreamScheduler`.
- Recall híbrido de `episodic`.
- Presupuestos de `AgentMemoryConfig`.

### Opción B — Grafo temporal estilo Graphiti sobre ArangoDB/GraphIndex

**Descripción.** Átomos, esquemas e intenciones como nodos ArangoDB, con aristas bi-temporales y la evidencia como aristas a episodios. GraphIndex actúa también como capa de recuperación.

**Pros.**

- Traversal nativo.
- Unifica con GraphIndex.
- Semántica bi-temporal madura (Graphiti como diseño de referencia).

**Cons.**

- Según las notas "Incompatible changes in ArangoDB 3.12", la licencia Apache 2.0 se sustituye por BUSL-1.1, con límite de 100 GiB de datos en producción y sin uso comercial. Cada versión pasa a Apache 2.0 al cuarto aniversario de su publicación.
- Con dos almacenes, la cascada RGPD (incluidos backups) deja de ser atómica.
- Más superficie operativa.

**Effort:** High.

| Package | Purpose | Notes |
|---|---|---|
| python-arango | Driver | MIT (no verificado) |
| ArangoDB 3.12+ | Servidor de grafo | **BUSL-1.1** — problemático |
| graphiti-core (referencia) | Diseño bi-temporal | Apache-2.0; Neo4j/FalkorDB, no Arango |

**Existing Code to Reuse:** GraphIndex, `UnifiedMemoryManager` y `CrossDomainRouter`.

### Opción C — Motor externo (Hy-Memory, Graphiti o Mem0) vía adaptador

**Descripción.** Un `ExternalMemoryBackend` que delega en `hy-memory` modo `ultra`, o en Graphiti/Mem0.

**Pros.**

- Funcionalidad inmediata: L6/L7, sweeper y modelo escritor dedicado.\[3\]
- Licencias permisivas.

**Cons.**

- Escritura y abstracción gobernadas por LLM.
- Perfilado psicológico.
- Sin confirmación de lo inferido.
- Aislamiento y olvido con linaje fuera del contrato de ai-parrot.
- El backend de grafo por defecto, Kuzu, está archivado: el repo kuzudb/kuzu es de solo lectura desde el 10 de octubre de 2025 (última versión 0.11.3, MIT), tras el acuerdo de Apple para adquirir Kùzu Inc. El fork comunitario LadybugDB continúa el código.
- Doble fuente de verdad.

**Effort:** Medium de integración, más un coste continuo de alineamiento contractual alto.

| Package | Purpose | Notes |
|---|---|---|
| hy-memory 2.0.x | Motor L1–L7 | Apache-2.0 |
| graphiti-core | KG temporal | Apache-2.0 |
| mem0ai | Hechos | Apache-2.0 (conflicto con MIT) |
| cognee | KG ECL | Apache-2.0 |

**Existing Code to Reuse:** patrón adaptador de backends de `episodic` y `UnifiedMemoryManager`.

### Opción D (diferible) — Escritor entrenado como backend

Usar Hy-Memory-30B-A3B o un gestor estilo Memory-R1 tras la interfaz de extracción. **Effort:** High. Se descarta por ahora (ver 3.2).

## Recommendation

**Opción A**, con dos salvaguardas:

1. Interfaz de `SchemaStore` que permita en el futuro una proyección de solo lectura a GraphIndex, sin mover la fuente de verdad ni meter BUSL en el camino crítico.
2. Interfaz `MemoryWriter` agnóstica al modelo, compatible con la Opción D.

Orden de construcción:

- **Primero `ConsolidationGate`.** Cierra el hueco (c), da ahorro inmediato y es prerrequisito de los esquemas.
- **Después `IntentionStore`.** Es independiente, tiene alto valor y un contrato PIS claro.
- **Al final `SchemaStore`** con evidence gating y confirmación. El sweeper `core` queda diferido hasta medir cuántos `basic` confirmados acumula un usuario típico.

Razonamiento: la evidencia de 2026 indica que la complejidad agéntica no garantiza ganancias frente a un RAG bien configurado y que la memoria prospectiva mejora con estructura en código. Los ahorros de los gates son reales pero moderados, y se justifican sobre todo por auditabilidad y control de presupuesto. Lo valioso de Hy-Memory es su arquitectura, no su psicología.

## Feature Description

### User-Facing Behavior

- **Intenciones.** El usuario puede decir "recuérdame revisar el contrato el viernes" o "cuando llegue la factura de X, avísame". El agente confirma el registro y, llegado el momento o el evento, lo menciona en el siguiente turno pertinente.
- **Gestión.** El usuario puede listar, reprogramar, cancelar u olvidar intenciones y esquemas.
- **Esquemas.** El agente puede proponer "He notado que sueles pedir los informes en tabla los lunes; ¿quieres que lo recuerde?". Solo tras un "sí" el esquema se usa en el contexto.
- **Intención vencida no cumplida.** No vuelve a recordarse; queda como hecho histórico recuperable.

### Internal Behavior

- **`complete_memory`:** la extracción incluye `kind=intention` con trigger estructurado. El código valida fechas en la zona horaria del scope y la coherencia de las ventanas, y emite el `MemoryWriteReceipt`.
- **`prepare_memory`:** `IntentionFilter` (sin LLM) evalúa triggers de tiempo y de evento sobre `MemoryEvent` recientes. Se construyen los bloques `pending_intentions` y `user_schemas` (solo `active`).
- **Ciclo nocturno:** `DreamScheduler` → `ConsolidationGate` → dream episódico/brain + `SchemaInductionRunner` (solo con clusters admitidos) → `IntentionExpiryRunner`. Todo persiste `GateReceipt`s.
- **`forget`:** recalcula el soporte de los esquemas y borra en cascada los derivados.

### Edge Cases & Error Handling

- **Trigger ambiguo:** queda `proposed` con `reason=ambiguous_trigger` y el agente pide aclaración.
- **Intención inferida sin confirmar:** nunca pasa a `pending`. Si expira, se descarta sin degradar.
- **Evidencia que cambia durante el ciclo:** snapshot versionado y revalidación de `cited_ids` antes de persistir; si falla, `conflict`.
- **Salida LLM inválida, con citas fuera del cluster o con categoría prohibida:** `ignored` con motivo y sin reintento en el mismo ciclo.
- **Recordatorio repetido:** hash más coseno alto → `duplicate`.
- **Almacenamiento caído:** `storage_unavailable` y el watermark no avanza.
- **Usuario con pocos datos:** corte en la etapa 1, sin coste LLM.
- **Multi-agente:** intenciones con `agent_id` solo visibles para ese agente; sin él, para el tenant si la política lo permite.

## Capabilities

### New

- `consolidation-gate` — gate determinista con recibos antes de toda llamada LLM de consolidación. *If not built:* coste no acotado y sin auditoría de omisiones.
- `gate-receipts` — persistencia de decisiones del gate. *If not built:* no se pueden calibrar umbrales ni demostrar ahorro.
- `prospective-intentions` — intenciones con trigger tipado y estados. *If not built:* recordatorios sin semántica de disparo, con los fallos que documenta PM-Bench.
- `intention-filter` — evaluación determinista de triggers. *If not built:* la proactividad depende de la similitud.
- `intention-expiry-demotion` — degradación a `UserKnowledge`. *If not built:* intenciones zombis o pérdida de histórico.
- `user-schema-ledger` — esquemas basic con evidencia, bi-temporalidad y revisiones. *If not built:* regularidades re-deducidas en cada turno.
- `schema-evidence-gating` — soporte mínimo, categorías prohibidas, validación de citas. *If not built:* riesgo de alucinación y perfilado (art. 9/22).
- `schema-confirmation-flow` — confirmar o rechazar esquemas. *If not built:* lo inferido no puede activarse.
- `schema-lineage-forget` — cascada átomo → basic → core. *If not built:* incumplimiento del olvido de derivados (art. 17).

### Modified

- `UserMemoryStore`: hooks de soporte y cascada.
- `DreamCycleRunner`: el gate sustituye a su clustering.
- `AgentMemoryConfig`: flags `enable_user_schemas` y `enable_intentions`, umbrales y presupuestos.
- `AgentMemoryMixin`: bloques y candidatos nuevos.
- Extracción de usuario: intenciones dentro del máximo de 8 candidatos.
- `MemoryWriteReceipt`: motivos nuevos.

### Deferred

- `cross-domain-schema-sweeper`
- `graphindex-schema-projection`
- `channel-triggered-intentions`
- `intention-push-notifications`
- `learned-memory-writer`
- `lesson-boundary-envs`, `coding-diff-chain` (fuera de foco)

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `parrot/memory/user` | Modified | Hooks de soporte/cascada; migración SQLite |
| `parrot/memory/user/schemas` | New | `UserSchema`, `SchemaEvidence`, `SchemaStore` |
| `parrot/memory/user/intentions` | New | `ProspectiveIntention`, `IntentionStore`, `IntentionFilter`, `IntentionExpiryRunner` |
| `parrot/memory/dream` | Modified | El gate sustituye al cluster ad hoc; runner de inducción |
| `parrot/memory/dream/gate` | New | `ConsolidationGate`, `AdmissionPolicy`, `GateReceipt` |
| `parrot/memory/agent_memory` | Modified | Flags, presupuestos, bloques nuevos |
| `parrot/memory/dynamics` (FSRS) | Unchanged (guard) | Test: esquemas e intenciones nunca entran en FSRS |
| `parrot/memory/unified` (`CrossDomainRouter`) | Modified | Deny-by-default para esquemas |
| GraphIndex / ArangoDB | Deferred | Solo proyección futura |
| `BrainStore` / LLM wiki | Unchanged (guard) | Test: ningún esquema de usuario llega al wiki |

## Parallelism Assessment

- **Flujo 1 (gate + receipts):** independiente; toca `dream/`.
- **Flujo 2 (intenciones):** independiente del 1; comparte con el 3 la edición de `complete_memory`.
- **Flujo 3 (esquemas):** depende del gate y del hook de cascada.
- **Conflictos:** `AgentMemoryConfig`, `prepare_memory`/`complete_memory` y migraciones. Conviene un PR previo de andamiaje (flags, bloques y migraciones vacías). Después, los flujos 1 y 2 van en paralelo y el 3 arranca cuando el gate expone su API.
- **Tests:** golden files del gate, escenario reducido tipo PM-Bench y tests de propiedades de la cascada de olvido.

## Caveats

- **Cifras auto-reportadas.** Todas las cifras de benchmarks las publican los propios autores. Las únicas evidencias "independientes" recogidas (RAW-RAG, Memory Tax) son críticas con los sistemas complejos. La disputa Mem0–Zep sigue abierta y LoCoMo tiene solo 10 conversaciones.\[15\]\[25\]
- **Umbrales de Hy-Memory no confirmados.** El 0,92, el ≥5 y el 0,70 del brief no se encontraron. Los valores del paper son de su experimento y pueden diferir de los del paquete. No se auditó el código de `hy_memory` línea a línea.
- **Licencias por confirmar.** Las de python-arango, hdbscan, datasketch, sentence-transformers, letta y langmem proceden de memoria. Mem0 y Letta tienen un conflicto de fuentes (Apache-2.0 frente a MIT en el README de MemOS).\[63\]
- **Revisión parcial.** TriggerBench, arXiv 2609.37125, HippoRAG 2, GraphRAG, MIRIX, G-Memory, RMM, MemInsight y LangMem solo se revisaron por cita o en superficie.
- **Valoración RGPD no jurídica.** La base legal y si un esquema confirmado es "perfilado" (art. 4(4)) deben validarse con el DPO.

## Open Questions

- [ ] ¿Valores iniciales de k/s/d y de τ_dup/τ_link/τ_attach? Calibrar con `GateReceipt`. — Owner: Jesus
- [ ] ¿Modo "sugerencia no confirmada" de esquemas por tenant? — Owner: Jesus + DPO
- [ ] ¿Lista cerrada de `schema_type` y de categorías prohibidas en código o configurable? — Owner: Jesus
- [ ] ¿La degradación crea `kind=fact` o un nuevo `past_intention`? — Owner: Jesus
- [ ] ¿Union-find o DBSCAN por defecto? — Owner: Jesus
- [ ] ¿Se mantiene ArangoDB tras el cambio a BUSL-1.1, o se busca una alternativa permisiva para GraphIndex? — Owner: Jesus
- [ ] ¿Adoptar PM-Bench (licencia por verificar) como regresión? — Owner: Jesus
- [ ] ¿Base legal y texto de transparencia (art. 13/22 RGPD)? — Owner: DPO / asesoría legal
- [ ] ¿Criterio para reabrir la Opción D? — Owner: Jesus

## Fuentes

1. [Incompatible changes in ArangoDB 3.12 • ArangoDB 3.12](https://docs.arango.ai/arangodb/stable/release-notes/version-3.12/incompatible-changes-in-3-12/)
2. [Neo4j Alternatives in 2026: A Fair Look at the Open-Source Options](https://arcadedb.com/blog/neo4j-alternatives-in-2026-a-fair-look-at-the-open-source-options/)
3. [GitHub - Tencent-Hunyuan/Hy-Memory](https://github.com/Tencent-Hunyuan/Hy-Memory)
4. [Memory Beyond Recall: A Dual-Process Cognitive Memory System for Self-Evolving LLM Agents](https://arxiv.org/html/2606.09483v1)
5. <https://arxiv.org/pdf/2606.09483>
6. [feat(memhub): hy-memory 2.0.12; intention dedup switch in memory features by txfei · Pull Request #277 · Tencent-Hunyuan/Hy-Memory · GitHub](https://github.com/Tencent-Hunyuan/Hy-Memory/pull/277)
7. [PM-Bench: Evaluating Prospective Memory in LLM Agents](https://arxiv.org/pdf/2607.12385)
8. <https://arxiv.org/pdf/2609.01272v1>
9. [Is Complex Agentic Memory Always Needed? Naive RAG Is Stronger Than We Thought](https://tldr.takara.ai/p/2610.30755)
10. [GASim: A Graph-Accelerated Hybrid Framework for Social Simulation](https://arxiv.org/pdf/2605.07692)
11. [Zep: A Temporal Knowledge Graph Architecture for Agent Memory — Signals](https://signals.aktagon.com/articles/2026/07/zep-a-temporal-knowledge-graph-architecture-for-agent-memory/)
12. [Forget the Lineage: Forward-Secure, Lineage-Complete Cryptographic Erasure for LLM-Agent Memory](https://arxiv.org/html/2611.18133v1)
13. [Memory in the Age of AI Agents — AI Paper Summary](https://www.1kpapers.com/papers/memory-in-the-age-of-ai-agents)
14. [Memory in the Age of AI Agents: A Survey Forms, Functions ...](https://arxiv.org/html/2512.13564v1)
15. [awesome-agent-memory/papers/mem0-paper.md at main · Snseam/awesome-agent-memory · GitHub](https://github.com/Snseam/awesome-agent-memory/blob/main/papers/mem0-paper.md)
16. [Memory Tax: Dissecting the Net Value of Agent Memory](https://arxiv.org/pdf/2610.34073)
17. [\[2606.09483\] Memory Beyond Recall: A Dual-Process Cognitive Memory System for Self-Evolving LLM Agents](https://arxiv.org/abs/2606.09483)
18. [Memory Beyond Recall: A Dual-Process Cognitive Memory System for Self-Evolving LLM Agents - ACL Anthology](https://aclanthology.org/2026.findings-emnlp.1918/)
19. [Time is Not a Label: Continuous Phase Rotation for Temporal Knowledge Graphs and Agentic Memory](https://arxiv.org/pdf/2604.11544)
20. [Zep: A Temporal Knowledge Graph Architecture for Agent Memory](https://graphrag.com/appendices/research/2501.13956/)
21. [ElephantBroker: A Knowledge-Grounded Cognitive Runtime for Trustworthy AI Agents](https://arxiv.org/pdf/2603.25097)
22. [Graphiti / Zep: Preserve History When Facts Change](https://rememorio.github.io/blog/agent-memory/graphiti/en/)
23. [Open-Source Agent Memory: Mem0 vs Letta vs Zep Compared](https://www.digitalapplied.com/blog/open-source-agent-memory-mem0-letta-zep-compared)
24. [agentic-memory/ANALYSIS-arxiv-2501.13956-zep.md at main · lhl/agentic-memory · GitHub](https://github.com/lhl/agentic-memory/blob/main/ANALYSIS-arxiv-2501.13956-zep.md)
25. [Mem0 Paper: Building Production-Ready AI Agents (2026)](https://aiagentmemory.org/articles/mem0-building-production-ready-ai-agents/index.md)
26. [Memory-R1: Enhancing Large Language Model Agents to Manage and Utilize Memories via Reinforcement Learning](https://www.alphaxiv.org/abs/2508.19828)
27. [FluctlightDB: A Memory Model of Data for AI Agents](https://arxiv.org/pdf/2608.12365)
28. [A-MEM: Agentic Memory for LLM Agents](https://arxiv.org/pdf/2502.12110)
29. [RIZZ: Routing Interactions to Near Zero-Interference Zones for Continual Adaptation of Black-Box Agents](https://arxiv.org/pdf/2606.20638)
30. [agentic-memory/ANALYSIS-arxiv-2502.12110-a-mem.md at main · lhl/agentic-memory · GitHub](https://github.com/lhl/agentic-memory/blob/main/ANALYSIS-arxiv-2502.12110-a-mem.md)
31. [Generative Agents, Explained — The Smallville Paper](https://vibeengines.com/paper/generative-agents)
32. [MIGRO: A Decoupled and Portable Long-Term Memory System for Language Models](https://arxiv.org/pdf/2611.15315)
33. [agentic-memory/references/hu-evermemos.md at main · lhl/agentic-memory · GitHub](https://github.com/lhl/agentic-memory/blob/main/references/hu-evermemos.md)
34. [EverMemOS: A Self-Organizing Memory Operating System for Structured Long-Horizon Reasoning](https://www.alphaxiv.org/abs/2601.02163)
35. [EverMemOS: A Self-Organizing Memory Operating System for Structured Long-Horizon Reasoning](https://arxiv.org/html/2601.02163v1)
36. [\[2601.02163\] EverMemOS: A Self-Organizing Memory Operating System for Structured Long-Horizon Reasoning](https://arxiv.org/abs/2601.02163)
37. [Paper page - MemOS: A Memory OS for AI System](https://huggingface.co/papers/2507.03724)
38. [Nemori: Self-Organizing Agent Memory Inspired by Cognitive Science](https://arxiv.org/html/2508.03341v1)
39. [Beyond Memory Leaderboards: Evaluating Scientific Memory as Budgeted Context Restoration](https://arxiv.org/pdf/2607.16848)
40. [Forget the Lineage: Forward-Secure, Lineage-Complete Cryptographic Erasure for LLM-Agent Memory](https://arxiv.org/pdf/2611.18133)
41. [When Should Agents Check External State? Budgeting Observations for Stored Intentions](https://arxiv.org/pdf/2609.37125)
42. [Prospective Memory for Proactive LLM Agents](https://arxiv.org/pdf/2611.05731)
43. [Prospective Memory for Proactive LLM Agents](https://arxiv.org/html/2611.05731v1)
44. [\[Bug\] intention\_detector.py 注释仍使用意图层旧编号 L6（V3 已重排为 L7） · Issue #493 · Tencent-Hunyuan/Hy-Memory · GitHub](https://github.com/Tencent-Hunyuan/Hy-Memory/issues/493)
45. [Clarify the expired\_at field description by mehulp93 · Pull Request #2175 · getzep/graphiti · GitHub](https://github.com/getzep/graphiti/pull/2175)
46. [\[2605.30711\] SAGE: A Novelty Gate for Efficient Memory Evolution in Agentic LLMs](https://arxiv.org/abs/2605.30711)
47. [Adaptive Memory Admission Control for LLM Agents](https://arxiv.org/pdf/2603.04549)
48. [ConsistencyGate: Preventing Memory Contamination in LLM Agentsvia Self-Consistency Admission Control](https://arxiv.org/html/2607.22962)
49. [Learning What to Retain: Gated-Memory Routing for Efficient Collaboration in Multi-Agent LLM Systems](https://arxiv.org/pdf/2609.00237)
50. [Generative Agents: Interactive Simulacra of Human Behavior](https://arxiv.org/pdf/2304.03442)
51. [\[2504.13171\] Sleep-time Compute: Beyond Inference Scaling at Test-time](https://arxiv.org/abs/2504.13171)
52. [Sleep-time Compute: Beyond Inference Scaling at Test-time Kevin Lin 1∗Charlie](https://arxiv.org/pdf/2504.13171)
53. [Letta (formerly MemGPT): Memory, Setup and Pricing](https://aiagentmemory.org/articles/letta-ai-guide/)
54. [Memory-R1: Enhancing Large Language Model Agents to Manage and Utilize Memories via Reinforcement Learning - ACL Anthology](https://aclanthology.org/2026.acl-long.583/)
55. [GitHub - yansikuan/memory-r1 · GitHub](https://github.com/yansikuan/memory-r1)
56. [Memory-R1 RL Framework for LLM Memory Management — Interactive Report](https://www.libertify.com/interactive-library/memory-r1-reinforcement-learning-llm-memory-management/)
57. [Tencent's Hy-Memory-30B-A3B: arXiv Paper Confirms Architecture Behind the Dedicated Agent Memory Writer](https://techjacksolutions.com/ai-brief/tencent-hy-memory-30b-a3b-arxiv-agent-memory-architecture/)
58. [Hy-Memory-30B-A3B: Tencent's Open Memory-Writer Model](https://ai-tldr.dev/models/hy-memory-30b-a3b/)
59. [Hy-Memory-30B-A3B: Attributed Reinforcement Learning for Long-Term Memory Writing](https://arxiv.org/pdf/2610.22196)
60. [Hy-Memory-30B-A3B: Attributed Reinforcement Learning for Long-Term Memory Writing](https://hyper.ai/en/papers/2610.22196)
61. [Paper page - Hy-Memory-30B-A3B: Attributed Reinforcement Learning for Long-Term Memory Writing](https://huggingface.co/papers/2610.22196)
62. [Tencent's Hy-Memory-30B-A3B: A Model Built Just to Write Memory](https://www.mindstudio.ai/blog/tencent-hy-memory-30b-a3b-release)
63. [GitHub - Memtensor-AI/MemOS: Self-evolving memory OS for LLM & AI Agents: ultra-persistent memory, hybrid-retrieval, and cross-task skill reuse, with 35.24% token savings · GitHub](https://github.com/Memtensor-AI/MemOS)
