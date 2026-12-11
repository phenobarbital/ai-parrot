---
id: FEAT-1009
title: Consulta gobernada a agentes peer vía Roost desde OntologyAgent
slug: roost-governed-peer-consultation
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-11
  summary_oneline: Integrar el resolutor de capacidades de Roost en OntologyAgent (FEAT-1007) para consultar agentes locales y remotos
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations]
tags: [roost, ontology-agent, inter-agent, pbac, governance]
research_state: sdd/state/FEAT-1009/
created: 2026-12-11
updated: 2026-12-11
---

# FEAT-1009 — Consulta gobernada a agentes peer vía Roost desde OntologyAgent

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline`
> **Audit**: [`sdd/state/FEAT-1009/`](../state/FEAT-1009/)

---

## 0. Origin

La fuente completa (la pregunta original y la respuesta previa con sus cinco huecos) está en
`sdd/state/FEAT-1009/source.md`.

> buscamos integrar el resolutor de capacidades de agentes de "Roost" en el OntologyAgent (FEAT-1007)
> para que este agente pueda ubicar otros agentes (locales y remotos) y enviarles un request para
> obtener información.

Refinamiento del usuario en la revisión de la síntesis:

> ¿Puede un agente por un policy exponer agentes y/o capacidades pero afectado por una política de
> seguridad? Un agente con acceso a Workday puede estar expuesto pero solo debería ser visible para
> ciertos roles.

**Initial signals** (extracted, not interpreted):
- Verbs: "integrar", "ubicar", "enviarles un request" → capacidad nueva.
- Named entities: Roost, `RoostToolkit`, `RoostEndpoint`, `AgentRegistry.find_capability`,
  `InterAgentGrant`, `GrantPolicy.attenuate`, `squawk_bridge.resolve_authority`, `find_and_mount`,
  `OntologyAgent`, `ToolGrant`, FEAT-1007, FEAT-747.
- Components / labels: ninguno (fuente inline).
- Acceptance criteria provided: no.

---

## 1. Synthesis Summary

Se pide que un `OntologyAgent` (FEAT-1007) pueda encontrar otros agentes por capacidad y consultarles
información sin declararlos como tool ni usar A2A. Roost (FEAT-747) ya tiene el directorio, el
protocolo y la identidad del usuario en el mensaje, pero ningún código de producción construye un
`RoostEndpoint`, `RoostToolkit.send` solo alcanza peers in-process, y el receptor LLM se despierta sin
la identidad del usuario. Además, la exposición por roles que ya existe para agentes (PBAC sobre
`agent:<nombre>`, `enforce_agent_access`) solo se aplica con un request HTTP: por Roost, un agente
restringido —el caso Workday— sería visible y respondería a cualquier usuario. La propuesta es una
feature sobre FEAT-1007 con cuatro piezas en core: endpoint propiedad del agente, un toolkit de solo
consulta, un wake que ejecuta al receptor con la identidad del usuario, y una doble llave de
autorización (policy ontológica del llamante + PBAC del agente destino, en descubrimiento y en
servicio). El alcance es un dominio de confianza; el remoto entre dominios queda fuera.

---

## 2. Codebase Findings

> All entries in this section are grounded in the research findings persisted
> at `sdd/state/FEAT-1009/findings/`. Each cites the finding ID(s) that justify
> its inclusion. **No fabricated paths or symbols.**

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot/src/parrot/roost/toolkit.py` | `RoostToolkit.send` | 21-45 | envío LLM-facing; siempre `CarrierKind.IN_PROCESS`, expone request/inform/subscribe, sin timeout/trace/hops | F001 |
| 2 | `packages/ai-parrot/src/parrot/roost/toolkit.py` | `RoostToolkit.find_agents` | 70-75 | búsqueda por capacidad vía `registry.find_capability(query, caller=agent_name)` | F001 |
| 3 | `packages/ai-parrot/src/parrot/roost/endpoint.py` | `RoostEndpoint.__init__` | 74-92 | colaboradores que hay que ensamblar: config, engine, dispatcher, carriers, tool_manager, wake, registry | F002 |
| 4 | `packages/ai-parrot/src/parrot/roost/endpoint.py` | `RoostEndpoint._caller_authority` | 121-135 | estampa el `PermissionContext` del request (`_pctx_var`) en cada mensaje saliente | F002 |
| 5 | `packages/ai-parrot/src/parrot/roost/endpoint.py` | `RoostEndpoint.query` | 619-653 | query saliente; grant estático comprobado por NOMBRE del receptor | F002 |
| 6 | `packages/ai-parrot/src/parrot/roost/endpoint.py` | `RoostEndpoint._deliver_outbound` | 463-483 | agrupa por carrier; `Undeliverable` si el carrier no está configurado | F002 |
| 7 | `packages/ai-parrot/src/parrot/roost/endpoint.py` | `RoostEndpoint._serve_wake` | 293-306 | servicio LLM: entrega el mensaje al callback `wake` sin enlazar autoridad | F004 |
| 8 | `packages/ai-parrot/src/parrot/roost/endpoint.py` | `RoostEndpoint._run_tool` | 349-381 | servicio determinista: `resolve_authority`, fail-closed, `execute_tool(permission_context=authority)` | F004 |
| 9 | `packages/ai-parrot/src/parrot/roost/gating.py` | `GatingDispatcher.dispatch` | 123-128 | REQUEST/QUERY → `RUN_TOOL` (deterministic) o `WAKE_LLM` (llm_backed) | F004 |
| 10 | `packages/ai-parrot/src/parrot/roost/squawk_bridge.py` | `resolve_authority` | 155-166 | token verificado o, en su defecto, el contexto serializado | F004 |
| 11 | `packages/ai-parrot/src/parrot/roost/squawk_bridge.py` | `mount_capabilities` | 130-152 | monta capacidades remotas como tools; hoy degrada a `[]` | F004 |
| 12 | `packages/ai-parrot/src/parrot/roost/directory.py` | `RoostAgentConfig` | 28-40 | anuncio: capabilities, categories, carrier, backing, grant | F003 |
| 13 | `packages/ai-parrot/src/parrot/roost/directory.py` | `locality_of` | 56-75 | clasifica `a2a`/`squawk` como `Locality.REMOTE` | F003 |
| 14 | `packages/ai-parrot/src/parrot/roost/grant.py` | `GrantPolicy.attenuate` | 39-56 | intersección de scopes; único caller: ACCEPT de Contract Net | F003 |
| 15 | `packages/ai-parrot/src/parrot/registry/registry.py` | `AgentRegistry.find_capability` | 1676-1732 | lookup determinista filtrado por el grant del anuncio del llamante; incluye REMOTE por defecto; no evalúa PBAC | F003, F015 |
| 16 | `packages/ai-parrot/src/parrot/registry/registry.py` | `AgentRegistry.register_remote` | 1591-1620 | registra entradas a2a/squawk y refleja sus capacidades | F003 |
| 17 | `packages/ai-parrot/src/parrot/auth/agent_guard.py` | `enforce_agent_access` | 172-215 | PBAC de agente; no comprueba nada cuando `request is None` | F015 |
| 18 | `packages/ai-parrot/src/parrot/auth/permission.py` | `to_eval_context` | 240-246 | puente `PermissionContext` → `EvalContext` del evaluador | F015 |
| 19 | `packages/ai-parrot-server/src/parrot/handlers/bots.py` | — | 693-712 | filtrado `filter_resources(ctx, AGENT, names, "agent:list")` en el listado HTTP (fail-open ante error) | F015 |
| 20 | `packages/ai-parrot/src/parrot/tools/agent.py` | `AgentTool._execute_roost` | 305-331 | patrón de llamante: enlaza `_pctx_var` solo durante el query; mapea `RoostFailure`/`GrantDenied` | F005 |
| 21 | `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/swarm_toolkit.py` | `_ask_via_roost` | 119-181 | patrón de llamante completo: conversation_id, hops, timeout, expected_schema | F005 |
| 22 | `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py` | `handle_roost_wake` | 236-299 | único wake de producción; llama `agent.ask(prompt)` sin identidad | F004 |
| 23 | `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/transport.py` | `RoostEndpointFactory` | 28-31 | única costura de producción: una fábrica que aporta la aplicación | F005 |
| 24 | `sdd/specs/declarative-ontology-agent.spec.md` | `ToolGrant` | 224-236 | grant FEAT-1007: toolkit, method, allowed_from, guards | F006 |
| 25 | `sdd/specs/declarative-ontology-agent.spec.md` | `ToolkitFactory` | 508-526 | puntos de extensión: `ToolBuildRequest`, `ToolkitFactory`, `GuardFactory` | F006 |
| 26 | `sdd/specs/declarative-ontology-agent.spec.md` | `PolicyGuardedTool` | 528-546 | envuelve una tool local de solo lectura; rechaza rutas de ejecución remota | F006 |
| 27 | `sdd/specs/declarative-ontology-agent.spec.md` | `OntologyAgent.__init__` | 743-750 | inyección de `toolkit_factories` / `guard_factories` | F006 |

### 2.2 Constraints Discovered

- **FEAT-1007 no está implementado.** Spec aprobado con 15 tareas pendientes; no existen
  `OntologyAgent`, `OntologyToolBuilder` ni `ToolGrant` en `dev` ni en su rama remota.
  *Implication*: FEAT-1009 depende de FEAT-1007; sus tareas no arrancan antes de que cierren el
  builder y el esquema. *Evidence*: F006, F009, F010
- **Solo lectura.** Toda tool guardada de FEAT-1007 es de lectura y `RoostToolkit` no declara
  `access`, así que la fábrica registrada es la allowlist revisada.
  *Implication*: solo se conceden "buscar peers" y "consultar"; `request`, `inform`, `subscribe`,
  `report`, `call_for_proposals` y `watch` quedan inalcanzables. *Evidence*: F001, F006, F011
- **Ejecutores remotos son Non-Goal en FEAT-1007.** `PolicyGuardedTool` rechaza cualquier ruta de
  ejecución remota. *Implication*: el spec debe decir que la tool de consulta corre localmente (guarda
  y toolkit en el proceso) y que el trabajo del peer lo gobierna el peer. *Evidence*: F006, F011
- **Toolkit por request, endpoint de larga vida.** Una `ToolkitFactory` devuelve un toolkit propiedad
  del turno; un `RoostEndpoint` se arranca y se suscribe a carriers.
  *Implication*: el endpoint es del agente (se construye una vez); la fábrica lo envuelve por turno.
  *Evidence*: F002, F006
- **Esquema cerrado.** Los modelos de FEAT-1007 usan `extra="forbid"`; la restricción de receptores
  cabe en `allowed_from` contra `GraphPolicy.scope`.
  *Implication*: la atenuación por turno es estado de la policy; no hay clave YAML nueva en el primer
  corte. *Evidence*: F006
- **Dos espacios de nombres para el grant.** `query` autoriza por nombre de agente; `request` y
  `find_capability` por id de capacidad. *Implication*: un grant `legal.*` encuentra un agente que el
  query deniega; la feature debe aceptar ambos de forma coherente. *Evidence*: F002, F003
- **Dos fuentes del grant.** `find_capability` lee el grant del anuncio en el registro; `query` lo lee
  de la config del endpoint. *Implication*: el endpoint se construye con el mismo `RoostAgentConfig`
  que se registra, bajo el mismo nombre. *Evidence*: F002, F003
- **El receptor LLM no recibe la identidad.** Solo la ruta determinista resuelve autoridad y falla
  cerrada. *Implication*: hace falta un wake de core que enlace el `PermissionContext` del llamante y
  rechace si falta. *Evidence*: F004, F007, F012
- **PBAC de agente es HTTP-scoped.** `enforce_agent_access` permite cuando no hay request, y
  `find_capability` no consulta al evaluador. *Implication*: sin un chequeo propio, la consulta por
  Roost salta la política de roles del agente destino (caso Workday). *Evidence*: F015, F003, F004
- **Un query de toolkit solo funciona contra receptores `llm_backed` con wake.** Un receptor
  determinista rechaza un query de texto como "capability not advertised".
  *Implication*: la tool apunta a peers `llm_backed` o traduce la capacidad a un request estructurado.
  *Evidence*: F004
- **Sin carrier para REMOTE y sin resolución de carrier en `send`.** `find_agents` lista de todos
  modos coincidencias same-host, network y REMOTE. *Implication*: la tool resuelve la dirección desde
  el directorio y no ofrece lo que no puede alcanzar. *Evidence*: F001, F003, F004, F013
- **El satélite squawk está incompleto.** Faltan los módulos client toolkit, schema, transport y
  security que el bridge importa; `resolve_authority` confía en el contexto serializado.
  *Implication*: la identidad propagada solo es fiable dentro de un dominio de confianza.
  *Evidence*: F004
- **Vocabulario.** FEAT-747 limita Roost a un dominio de confianza y reserva "delegate" para FEAT-590.
  *Implication*: usar otro nombre de grupo (p. ej. `peers` / `consult`). *Evidence*: F013, F014

### 2.3 Recent History (Relevant)

| Commit | When | Message | Touched |
|--------|------|---------|---------|
| `96a593c96d` | 2026-12-10 | sdd: add 15 tasks for FEAT-1007 | `sdd/tasks/` |
| `222f5c63ca` | 2026-12-10 | sdd: approve FEAT-1007 declarative ontology agent spec | spec |
| `307d4f6a94` | 2026-12-10 | FEAT-1007 spec rewrite — guarded tools per turn | spec |
| `eda917b658` | 2026-11 | Roost: background WAKE_LLM / RUN_TOOL turns | `roost/endpoint.py` |
| `9d92c40a61` | 2026-11 | Roost: conversation id on `ask_agent` | Roost callers |
| `633abc0566` | 2026-11 | Roost: audit role, `expected_schema`, award attenuation | `roost/` |
| `ab43461c98` | 2026-11-01 | FEAT-786 (PR #1905): callers bind the `PermissionContext`, catch `GrantDenied` | `tools/agent.py`, `swarm_toolkit.py` |
| `572db7599c` | 2026-10-29 | hotfix `59d1cb0c9814` (PR #1867): caller authority, fail-closed serving, grant on query | `roost/endpoint.py` |

Roost tuvo 44 commits entre 2026-10-26 y 2026-11-07 y está quieto desde entonces; `endpoint.py`
aparece en todos los arreglos posteriores a la construcción inicial. *Evidence*: F008, F009, F010

---

## 3. Probable Scope

### What's New

- **Ensamblador de endpoint propiedad del agente (core, opt-in para cualquier bot)** — construye
  engine + dispatcher + carriers + tool manager a partir del `RoostAgentConfig` registrado, arranca el
  endpoint con el agente y lo detiene con él. *If not built*: ningún bot puede encontrar ni consultar
  a un peer; hoy cero código de producción construye un `RoostEndpoint`.
- **Toolkit de consulta a peers, solo lectura (core)** — "buscar peers" y "consultar a un peer";
  resuelve dirección y carrier desde el directorio, fija timeout, hops, `trace_id` y
  `conversation_id`, y devuelve fallos tipados. *If not built*: conceder `RoostToolkit.send` tal cual
  solo llega a peers in-process, expone `request`/`inform`/`subscribe` a un agente de solo lectura y
  no tiene timeout ni traza.
- **Doble llave de autorización** — (1) *llave del llamante*: la policy ontológica del agente A
  concede la operación y acota receptores con `allowed_from` sobre `GraphPolicy.scope`, admitiendo
  nombres de agente y patrones de capacidad; (2) *llave del destino*: la política PBAC del agente B
  (`agent:<nombre>`, por roles) se evalúa con el `PermissionContext` del usuario, en el descubrimiento
  (el agente denegado no aparece) y otra vez al servir (B rechaza). Ambas deben permitir.
  *If not built*: el agente con acceso a Workday sería visible y respondería a usuarios sin el rol,
  porque la política de roles actual solo se aplica con un request HTTP.
- **Wake de core para un bot** — enlaza la identidad del llamante durante el turno del receptor y
  falla cerrado si el mensaje no trae autoridad. *If not built*: el peer responde sin principal o con
  la autoridad del host, no con la del usuario.
- **Fábrica `Roost` y guardas para `OntologyAgent`** — toolkit por turno sobre el endpoint compartido;
  `SourceUnavailable` cuando no hay endpoint o registro. *If not built*: las tools de consulta no
  entran al turno gobernado y saltarían la resolución de tools por policy de FEAT-1007.
- **Tests** — el receptor despertado ve el principal del llamante; un usuario sin el rol no ve ni
  puede consultar al agente restringido; query fuera del scope de la policy es denegado; las
  coincidencias inalcanzables no se ofrecen. *If not built*: ninguno de esos casos tiene hoy un test
  que falle.

Forma esperada en el YAML de FEAT-1007 (sin claves nuevas; nombres a fijar en el spec):

```yaml
operations:
  consult_hr:
    group: peers
    description: consultar al agente de RR. HH. sobre datos de empleados
    tools:
      - {toolkit: Roost, method: find_peers, allowed_from: {query: peers}}
      - {toolkit: Roost, method: ask_peer,  allowed_from: {peer: peers}}
# GraphPolicy.scope.peers: ["workday-agent", "hr.*"]   -> llave del llamante
# PBAC agent:workday-agent -> roles [hr_admin, hr_analyst] -> llave del destino
```

### What Changes

- **`packages/ai-parrot/src/parrot/roost/endpoint.py`::`RoostEndpoint._serve_wake`** — resolver y
  exigir autoridad antes de despertar, y evaluar la política del agente servido (paridad con
  `_run_tool`). *Evidence*: F004, F015
- **`packages/ai-parrot/src/parrot/roost/endpoint.py`::`RoostEndpoint.query`** — aceptar un scope
  atenuado por llamada y autorizar por nombre o por capacidad. *Evidence*: F002, F003
- **`packages/ai-parrot/src/parrot/registry/registry.py`::`AgentRegistry.find_capability`** — filtro
  opcional por la política del agente destino frente al usuario del turno, además del grant del
  llamante. *Evidence*: F003, F015
- **`packages/ai-parrot/src/parrot/auth/agent_guard.py`::`enforce_agent_access`** — variante que
  evalúa desde un `PermissionContext` (vía `to_eval_context`) en lugar de un request HTTP.
  *Evidence*: F015
- **`sdd/specs/declarative-ontology-agent.spec.md`::`PolicyGuardedTool`** — sin cambio de esquema; una
  aclaración de que una tool local de mensajería no es un ejecutor remoto. *Evidence*: F006, F011

### What's Untouched (Non-Goals)

- La superficie A2A y `AgentTool` ("B como tool de A").
- El esquema de FEAT-1007 (`ToolGrant` / `OperationDef` / `GovernanceDef`).
- El transporte Matrix crew y su costura `RoostEndpointFactory`.
- El contenido del satélite `ai-parrot-squawk`.
- El comportamiento del PBAC en las rutas HTTP existentes (incluido su fail-open).
- Deferred: consulta a agentes `Locality.REMOTE` entre dominios de confianza — lo justificaría el
  cliente squawk (o un carrier A2A) con verificación de token; hoy la identidad viaja serializada sin
  verificar.
- Deferred: sección `delegates:` / `peers:` de primera clase en el YAML ontológico — lo justificaría
  un segundo agente que repita el patrón de operación.
- Deferred: performativa `request` (ejecutar una capacidad en el peer) desde un agente gobernado — lo
  justificaría un modelo de tools con escritura en FEAT-1007.
- Deferred: Contract Net, `report`, `watch` y `subscribe` desde el turno gobernado — lo justificaría
  un caso de uso que necesite negociación o streams.
- Deferred: política por capacidad individual (no por agente) en el lado destino — lo justificaría un
  agente que exponga capacidades con audiencias distintas; el primer corte protege al agente completo.

### Patterns to Follow

- Enlazar el `PermissionContext` en `_pctx_var` solo durante el query; generar `conversation_id`;
  pasar `hops`, `timeout`, `expected_schema`; mapear `RoostFailure` y `GrantDenied`. *Evidence*: F005
- Fail-closed en el servicio cuando falta autoridad, como `_run_tool`. *Evidence*: F004, F012
- Guarda declarativa `allowed_from: {<argumento>: <clave de scope>}` y guardas con nombre vía
  `guard_factories`. *Evidence*: F006
- Tests de endpoint con el helper `make_endpoint` sobre `InProcessCarrier`. *Evidence*: F007
- Evaluación PBAC de agentes con `filter_resources(..., AGENT, ..., "agent:list")` y `check_access`.
  *Evidence*: F015

### Integration Risks

- **FEAT-1007 puede cambiar mientras se implementa** (se reescribió y aprobó el 2026-12-10): las
  firmas de fábricas y guardas pueden moverse; escribir el spec contra el de FEAT-1007 y re-verificar
  el contrato cuando cierren sus tareas. *Evidence*: F009, F010
- **Defaults del PBAC**: las rutas HTTP permiten cuando no hay evaluador, no hay policy registrada o
  el evaluador falla. Para la consulta entre agentes eso deja expuesto a un agente sin policy; el spec
  debe fijar el default (ver §5). *Evidence*: F015
- **Fuga de existencia**: un agente denegado debe desaparecer del resultado de búsqueda, no devolver
  "denegado", y el mensaje de rechazo del receptor no debe confirmar que el agente existe.
  *Evidence*: F015, F003
- **Identidad sin verificación de token**: segura solo dentro de un dominio de confianza; un carrier
  remoto no debe entrar antes de esa verificación. *Evidence*: F004
- **Inyección de prompt en la respuesta del peer**: la respuesta es entrada del modelo de A; tratarla
  como salida de tool no confiable, fuera de las decisiones de policy. *Evidence*: F006
- **`endpoint.py` es un punto caliente**: todos los arreglos recientes lo tocan; mantener pequeños los
  cambios del lado servidor. *Evidence*: F008

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | Ningún código de producción construye un `RoostEndpoint`; los bots no tienen gancho de Roost | F005, F013 | high | grep sin resultados fuera de tests, confirmado por la wiki |
| C2 | Los mensajes salientes llevan el `PermissionContext` del request (hotfix `59d1cb0c9814`, en dev y main) | F002, F008, F012 | high | código leído, test citado, merges encontrados |
| C3 | El grant es estático por agente; la atenuación solo existe para Contract Net | F002, F003 | high | un único caller de `attenuate` |
| C4 | Un receptor LLM corre sin el `PermissionContext` del llamante | F004, F007 | high | `_serve_wake` y el único wake leídos; sin test |
| C5 | No hay ruta send/query hacia un agente REMOTE y el satélite squawk no puede montar capacidades | F001, F004, F013 | high | sin carrier remoto; el bridge importa módulos ausentes |
| C6 | `RoostToolkit.send` solo alcanza peers in-process | F001, F002 | high | `AgentAddress` usa `IN_PROCESS` por defecto y `send` no resuelve carrier |
| C7 | El PBAC de agente por roles existe pero no se aplica en descubrimiento ni servicio de Roost | F015, F003, F004 | high | `enforce_agent_access` retorna sin request; `find_capability` no llama al evaluador |
| C8 | Las fábricas y guardas de FEAT-1007 pueden alojar un toolkit Roost sin cambios de esquema | F006 | medium | leído de un spec aprobado sin implementación |
| C9 | `allowed_from` sobre `GraphPolicy.scope` basta para acotar receptores por turno, con nombres y capacidades | F006, F002 | medium | inferido de la tabla de guardas; requiere ajustar el chequeo de `query` |
| C10 | Una tool de mensajería local no viola el Non-Goal "sin ejecutores remotos" | F006, F011 | medium | interpretación; el spec no trata la consulta entre agentes |
| C11 | Los peers same-host y de red son alcanzables si la tool resuelve el carrier y el endpoint se arma con esos carriers | F001, F004 | medium | los carriers existen; ningún ensamblado ni test de toolkit los usa |
| C12 | `to_eval_context` permite evaluar la política del agente destino con la identidad que viaja por Roost | F015, F002 | medium | el puente existe; no se probó contra el evaluador en una ruta sin request |
| C13 | No existe propuesta ni spec previo sobre un bot que monte su endpoint o consulte peers de forma gobernada | F014 | medium | búsqueda en la wiki; ausencia de evidencia |

Distribution: **7** high, **6** medium, **0** low.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **¿Qué alcance entrega la feature, dado que no hay carrier para agentes REMOTE?** — *Resolved*:
  "Un dominio de confianza": in-process, mismo host y red; los REMOTE se filtran; el remoto entre
  dominios queda como feature posterior. *Resolves claims*: C5, C11
- [x] **¿Ensamblador y toolkit genéricos o exclusivos de OntologyAgent?** — *Resolved*: "Genérico en
  core"; `OntologyAgent` solo registra la fábrica y sus guardas. *Resolves claims*: C1
- [x] **¿La policy nombra peers por nombre de agente o por capacidad?** — *Resolved*: "Ambos".
  *Resolves claims*: C9
- [x] **¿Puede un agente expuesto ser visible solo para ciertos roles (caso Workday)?** —
  *Resolved*: sí, como requisito de esta feature: la política PBAC del agente destino se evalúa con la
  identidad del usuario en el descubrimiento y en el servicio (doble llave). *Resolves claims*: C7, C12

### Unresolved (defer to spec / implementation)

- [ ] **¿Qué pasa con un agente anunciado en Roost que no tiene policy PBAC registrada?** — *Owner*: tbd
  *Blocks claims*: C7
  *Plausible answers*: a) visible para todos los que la policy ontológica permita (igual que HTTP:
  "bot público") · b) oculto hasta que declare una policy (fail-closed para la consulta entre agentes)
- [ ] **¿La restricción del destino es por agente completo o también por capacidad individual?** —
  *Owner*: tbd · *Blocks claims*: C12
  *Plausible answers*: a) por agente en el primer corte (propuesto) · b) por capacidad desde el inicio

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1009`** — *Rationale*: la localización es de confianza alta y las decisiones de
alcance quedaron resueltas; la incertidumbre restante es el código aún no construido de FEAT-1007, que
el spec puede fijar como dependencia.

### Alternatives

- **`/sdd-brainstorm FEAT-1009`** — si quieres comparar alternativas para la llave del destino
  (PBAC existente vs. una política propia en el anuncio de Roost) antes de especificar.
- **Manual review** — si prefieres esperar a que FEAT-1007 tenga código y re-verificar los puntos de
  extensión contra la implementación.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-1009/state.json` |
| Source (raw) | `sdd/state/FEAT-1009/source.md` |
| Research plan | `sdd/state/FEAT-1009/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-1009/findings/F001-*.md` … `F015-*.md` (originales por lane en `findings/.audit/`) |
| Citation check | `sdd/state/FEAT-1009/citation_probe.json` |
| Synthesis (JSON) | `sdd/state/FEAT-1009/synthesis.json` |

**Budget consumed**:
- Files read: 24 / 40
- Grep calls: 19 / 25
- Git calls: 11 / 10 (la lane git hizo una comprobación de ancestría de más)
- Wall time: ~215 s / 300 s (lanes en paralelo)
- Truncated: **no**

**Citation check**: 97 citas; 88 verificadas contra el árbol. Las 9 restantes no son verificables por
construcción (directorios citados por la lane git, o citas de la lane wiki sin rango de líneas o con
varios símbolos en una entrada); ninguna sostiene una fila de §2.1. La comprobación se ejecutó inline
con los mismos comandos del probe, no con el subagente `sdd-contract-probe`.

**Mode determination**: `auto` → `enrichment` (verbos aditivos: "integrar", "pueda ubicar").

**Corrections to the source's prior answer**: el transporte Matrix no construye endpoints (recibe una
fábrica); el hueco 4 aplica solo a receptores LLM; el hueco 5 es más fuerte (no hay ruta remota); la
guarda `roost_capabilities` propuesta se sustituye por `allowed_from`.

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Claude Code (Fable 5.2), con Jesus Lara |
