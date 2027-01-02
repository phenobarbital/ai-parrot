---
# SDD flow type and base branch (FEAT-145).
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server, sdd-tooling]
tags: [sdd, kanban, web-ui, telemetry, jira, workers]
---

# Brainstorm: SDD Factory Board — tablero kanban en vivo del flujo SDD

**Date**: 2027-01-02
**Author**: Jesus Lara (con Claude Code)
**Status**: exploration
**Recommended Option**: C

---

## Problem Statement

El flujo SDD de parrot ya es una "software factory" real (brainstorm → spec → tasks →
`sdd-worker` con seats de coders → `/sdd-done` con QA/E2E/PR → supervisión → Jira), pero su
estado solo es visible como texto: `/sdd-status`, `parrot sdd worktree status --json`,
`parrot sdd launch workers --json`, sesiones tmux y archivos JSON dispersos. No hay ninguna
vista que muestre de un vistazo:

- qué specs están pendientes de ejecutar (TODO),
- qué workers están corriendo y qué están haciendo (In progress),
- cuándo un worker terminó y quedó idle esperando `/sdd-done`,
- el cierre (QA, E2E, PR) y lo ya integrado,
- el estado del ticket Jira asociado,
- y, por feature, qué coder seats se usaron y cuántos tokens/coste consumieron.

Afecta a quien opera el flujo (el desarrollador que lanza y supervisa varios workers a la
vez) y a quien quiere observarlo (equipo, demos). La única UI existente, la de `dev_loop`
(`examples/dev_loop/`), es HTML plano de ejemplo, cubre **una** ejecución y se alimenta de
streams Redis que los workers lanzados con `parrot sdd launch worker` no publican.

## Constraints & Requirements

Decisiones tomadas en el descubrimiento (2 rondas):

- **Ubicación**: comando local `parrot sdd board`, servicio aiohttp ligero lanzado desde el
  repo donde viven worktrees y tmux. Sin Postgres. Reutiliza la infra de UI web existente
  (componentes Svelte 5 de la admin UI, patrón SSE).
- **Alcance**: control completo — lanzar worker, disparar `/sdd-done`, cancelar worker — además
  de la visualización.
- **Interacción**: botones por card, solo las acciones válidas para su estado, con diálogo de
  confirmación. Las cards se mueven solas (animadas) cuando cambia el estado real; no hay
  arrastrar-para-cambiar-estado.
- **`/sdd-done` desde el tablero**: se ejecuta en una sesión tmux nueva de Claude en el host
  (no en la sesión sandbox del worker, que no puede hacer push).
- **Seguridad**: compartible en red — lectura visible desde otras máquinas, acciones solo tras
  login con `navigator-auth`.
- **Telemetría**: se amplía — registro durable de eventos del worker (inicio, tarea cerrada,
  terminado, idle) y uso por intento activado; el tablero no depende solo de inferencias.
- **Jira**: estado en vivo cuando la feature tiene clave (una consulta JQL agrupada, con caché);
  degrada a solo enlace si faltan credenciales. Sin webhooks.
- **Contenido por defecto**: todo lo abierto + lo cerrado en los últimos 14 días + ideas sin spec
  recientes; el resto tras filtro/búsqueda.
- **Flujo**: `type: feature`, base `dev`.

Restricciones técnicas del código existente:

- `parrot sdd` debe seguir siendo ligero al importar: nada de `parrot.flows`/`parrot.tools` a
  nivel de módulo (cargan `.env`, instalan uvloop).
- `parrot sdd` vive en el core (`ai-parrot`); el bundle Svelte y su serving viven en
  `ai-parrot-server`. El runtime gestionado puede no tener `ai-parrot-server`.
- HTTP con aiohttp; modelos Pydantic v2; async-first; sin `requests`/`httpx`.
- La liveness por `/proc` y tmux es solo Linux/host local.
- Los journals `.sdd-coder/` desaparecen con el worktree: lo que el tablero muestre de features
  cerradas debe venir de un almacén durable.

---

## Options Explored

### Option A: Página en la admin SPA (`/admin/sdd`)

Añadir una página al SPA de administración existente y dos handlers (`BaseView` JSON + SSE) en
`ai-parrot-server`. El servidor completo lee el checkout y tmux de la máquina donde corre.

✅ **Pros:**
- Auth (`navigator-auth`), tema, shell, router y componentes ya resueltos; cero serving nuevo
  (cualquier ruta bajo `/admin/*` ya cae en el fallback del SPA).
- El requisito "compartible en red con login" sale gratis.

❌ **Cons:**
- Exige levantar el stack completo (Postgres, auth) solo para mirar el tablero.
- El servidor de producción normalmente no tiene el checkout ni las sesiones tmux del
  desarrollador: la fuente de datos no está donde corre el servicio.
- Acciones que lanzan procesos desde el servidor de aplicación: superficie de riesgo mayor.
- Contradice la decisión de ubicación tomada.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| Svelte 5 + Vite 6 + Tailwind 4 | Página y componentes | Ya en `packages/ai-parrot-server/ui/` |
| `navigator-auth` | Login/sesión | Ya integrado en los handlers |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot-server/src/parrot/server/ui/serving.py` — `setup_admin_ui`
- `packages/ai-parrot-server/src/parrot/handlers/connection_events.py` — patrón SSE
- `packages/ai-parrot-server/ui/src/lib/ui/components/AppSheet.svelte` — panel de detalle

---

### Option B: `parrot sdd board` autónomo con HTML plano (estilo dev_loop)

Un servicio aiohttp local en el core que sirve una sola página HTML+JS vanilla empaquetada como
package-data de `parrot.sdd`, portando el estilo de `examples/dev_loop/static/index.html`.

✅ **Pros:**
- Sin cruce de distribuciones, sin build de frontend, funciona en el runtime gestionado.
- Arranque instantáneo; lo más rápido de entregar.

❌ **Cons:**
- No reutiliza la infra de UI web (requisito explícito): se duplica look & feel a mano y queda
  otra UI "simple" como la de dev_loop.
- Sin componentes, sin tipos generados, sin tests de UI; animaciones y panel de detalle a mano.
- Login de `navigator-auth` habría que cablearlo desde cero en HTML plano.

📊 **Effort:** Low–Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `aiohttp` | Servidor y SSE | Ya dependencia del core |

🔗 **Existing Code to Reuse:**
- `examples/dev_loop/static/index.html` — `seatsCard`, `nodeSeatsHtml` como referencia visual
- `packages/ai-parrot/src/parrot/cli/login.py` — `webbrowser.open`

---

### Option C: Agregador en el core + `parrot sdd board` + bundle Svelte propio

Tres piezas con fronteras claras:

1. **Agregador (core, `parrot.sdd`)**: una capa pura que compone el snapshot del tablero —
   features, columna derivada, tareas, worker, seats/uso, Jira — a partir de las funciones
   existentes y de un nuevo registro durable de eventos del worker. Sin HTTP.
2. **Servicio (`ai-parrot-server`)**: app aiohttp mínima (no `BotManager`) con snapshot JSON,
   stream SSE y endpoints de acción protegidos; la lanza `parrot sdd board serve`.
3. **UI**: un bundle Vite adicional (precedente: `vite.agenttalk.config.ts`) que reutiliza los
   componentes y stores de la admin UI y se compila al mismo `dist/`.

El mismo agregador y los mismos handlers pueden montarse después en la admin SPA sin reescribir.

✅ **Pros:**
- Corre donde están los datos (repo, worktrees, tmux) sin Postgres, y reutiliza de verdad la
  infra de UI: componentes, tema, store SSE con reconexión, codegen de tipos, vitest.
- El agregador es testeable sin navegador y sirve también a `/sdd-status` o a un futuro montaje
  en la admin SPA.
- El registro de eventos del worker resuelve el hueco real (no hay señal durable de
  "terminado, esperando `/sdd-done`") en vez de taparlo con heurísticas.

❌ **Cons:**
- Cruza dos distribuciones: `parrot sdd board` necesita un mensaje propio cuando falta
  `ai-parrot-server` o su `dist/`.
- Auth en un servicio sin Postgres: hay que decidir el backend de `navigator-auth` (ver Open
  Questions).
- Es la opción con más piezas.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `aiohttp` | App local, SSE | Ya dependencia |
| Svelte 5 / Vite 6 / Tailwind 4 / bits-ui | Bundle del tablero | Ya en `ui/`; `animate:flip` y `crossfade` son nativos de Svelte, sin librería de drag-and-drop |
| `navigator-auth` | Login para acciones | Ya dependencia del server |
| `pydantic` v2 | Modelos del snapshot | Registrables en `scripts/generate_ts_types.py` |
| `parrot_tools.jiratoolkit` | Estado Jira | Opcional; degrada sin credenciales |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_status.py` — `discover_worktree_reports`, `reconcile_reports`
- `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` — `sample_workers`, `observe`, `worker_report`
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` — `live_worker_sessions`, `tmux_session_name`, `_launch`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/summary.py` — `load_jobs`, `summarize_job_seats`
- `packages/ai-parrot/src/parrot/observability/recorders/spec_usage.py` + `flows/dev_loop/usage_report.py` — uso por feature
- `packages/ai-parrot-server/src/parrot/handlers/connection_events.py` + `ui/src/lib/stores/connections.svelte.ts` — SSE extremo a extremo
- `packages/ai-parrot-server/ui/vite.agenttalk.config.ts` + `serving.py:setup_agenttalk_sdk` — bundle aparte

---

### Option D (no convencional): el tablero como consumidor del ledger de eventos

No construir un agregador sobre archivos: hacer que **todo** el ciclo emita eventos al ledger
compartido (`.parrot/ledger/events.jsonl` ya tiene `task.closed`, `issue.*`, `insight.recorded`) y
que el tablero sea una proyección pura de ese log (event sourcing), con reproducción histórica
("ver la fábrica del martes a cámara rápida").

✅ **Pros:**
- Una sola fuente, reproducible, sincronizada por git entre máquinas: el tablero de un compañero
  muestra también tus workers.
- El replay animado es exactamente el efecto "software factory".

❌ **Cons:**
- Hoy el ledger casi no registra el ciclo (`task.started` aparece 9 veces frente a 2848
  `task.closed`): habría que instrumentar todos los comandos antes de ver nada.
- La liveness (tmux, `/proc`) no es un evento; seguiría haciendo falta muestreo local.
- Acopla el tablero a la rotación y sincronización del ledger.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| ledger de `wikitoolkit` | Log de eventos | Ya existe |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` — esquema de evento

---

## Recommendation

**Option C** is recommended because:

Es la única que cumple a la vez las cuatro decisiones del descubrimiento: corre en local junto a
los workers, reutiliza la infra de UI web en lugar de otra página plana, admite acciones con
login, y amplía la telemetría. A falla en la ubicación (los datos no están donde corre el
servidor) y B en la reutilización.

De D se toma la idea útil sin su coste: los **eventos nuevos del worker** se escriben con una
forma compatible con el ledger, de modo que el replay histórico quede como capacidad diferida y no
como prerrequisito. El agregador sigue leyendo índices, git y tmux, que es lo que hoy es fiable.

Lo que se sacrifica: más piezas y un cruce de distribuciones (core ↔ server). Es aceptable porque
la frontera es limpia — el agregador no sabe de HTTP y el servicio no sabe de git — y porque
`parrot e2e` ya sienta el precedente de un comando cuyo código vive en `ai-parrot-server`.

---

## Feature Description

### User-Facing Behavior

`parrot sdd board serve` arranca el servicio, imprime la URL y abre el navegador.

**Columnas** (estado real, de izquierda a derecha):

| Columna | Qué contiene |
|---|---|
| Ideas | brainstorms/proposals recientes sin spec asociado |
| TODO | specs sin índice, o features con todas las tareas pendientes y sin worker vivo |
| In progress | worker vivo (sesión tmux o procesos en el worktree) con tareas abiertas |
| Atascado | tareas abiertas pero sesión muerta, desaparecida o quieta más allá del umbral |
| Esperando `/sdd-done` | worker terminó: todas las tareas terminales, árbol limpio, sin cerrar en `dev` |
| Cierre | sesión de `/sdd-done` en curso (verificación, QA/E2E, PR) |
| Done | cerrado en `dev` en los últimos 14 días |

**Card**: FEAT-ID y título, barra de progreso de tareas (hechas/total), badge de flujo
(feature/hotfix/brief), badge Jira con clave y estado, indicador de actividad del worker
(trabajando / quieto hace N min), seats activos y tokens acumulados. Cuando el estado real cambia,
la card se desliza animada a su nueva columna.

**Detalle** (click → panel lateral): lista de tareas con estado y dependencias; tabla de seats
(backend, modelo, tareas atendidas y fusionadas, intentos, reintentos, fallos, duración, tokens de
entrada/salida, coste, y si el uso es conocido); uso por tarea y por modelo; últimas líneas de la
sesión; línea de tiempo de eventos del worker; enlaces al spec, al ticket Jira y al PR.

**Acciones** (botón + confirmación, solo las válidas por estado, solo con sesión iniciada):

- TODO → *Lanzar worker* (respeta `fix_max_workers`; deshabilitado con motivo si no hay cupo).
- In progress / Atascado → *Cancelar worker*.
- Esperando `/sdd-done` → *Ejecutar /sdd-done* (abre una sesión tmux de Claude en el host).
- Siempre → copiar el comando para adjuntarse a la sesión tmux.

Sin sesión, el tablero es de solo lectura. Filtros por proyecto, tag y flujo, y búsqueda para el
histórico.

### Internal Behavior

- **Agregador**: en cada ciclo compone un snapshot. Parte de los informes de worktree y su
  reconciliación con `dev` (el índice de `dev` va retrasado respecto al del worktree), añade la
  muestra de workers (presencia y quietud), los índices para título/fechas de las tareas, los
  specs sin índice y las proposals sin spec, y asigna cada feature a una columna con una regla
  determinista y única.
- **Regla "Esperando `/sdd-done`"**: derivada, no `ready_for_done` (ese flag exige cero commits
  por delante de la base, lo que casi nunca ocurre en una feature sin fusionar). Se refuerza con
  el evento durable `worker.finished`.
- **Eventos del worker** (nuevo): registro append-only por feature en el almacén durable del
  checkout principal (sobrevive a la eliminación del worktree): `worker.started`, `task.started`,
  `task.closed`, `worker.finished`, `worker.idle`, `closeout.started`, `closeout.finished`.
- **Uso**: journals `.sdd-coder/jobs/*.json` del worktree mientras exista, y filas de uso por
  intento del almacén durable; el uso por intento pasa a estar activo para los workers lanzados
  desde el tablero. Los tokens del orquestador y de los seats nativos no están en esos journals:
  salen de los transcripts de Claude Code (lógica de `scripts/sdd/token_audit.py`).
- **Jira**: las claves se resuelven por spec (frontmatter `jira:` o línea `**Jira**:`), brief o
  rama hotfix; una sola búsqueda `key in (…)` por ciclo largo, con caché.
- **Entrega en vivo**: snapshot inicial por REST y diferencias por SSE; el muestreo se hace en
  un único bucle de servidor compartido por todos los clientes, con trabajo bloqueante (git,
  tmux, `/proc`) fuera del event loop.
- **Acciones**: cada una valida el estado actual contra el snapshot, exige sesión autenticada y
  delega en las rutas existentes (lanzador de workers, sesión tmux de cierre).

### Edge Cases & Error Handling

- Worker en primer plano (sin tmux): se detecta por procesos en el worktree; sin "últimas líneas".
- Journal `.sdd-coder` a medio escribir (no es atómico): se tolera el error de parseo y se
  reintenta en el siguiente ciclo.
- Seats sin uso reportado (codex, nativos): se muestra "desconocido", nunca 0.
- Índice sin `completed_at` pero con todas las tareas terminales (82 casos legacy): cuenta como
  Done, no como abierto.
- Feature con contrato de aceptación requerido: todas las tareas hechas y `completed_at` nulo es
  exactamente "Esperando `/sdd-done`".
- Jira sin credenciales, con error o con límite de tasa: badge solo con clave y enlace, y aviso
  no intrusivo.
- Falta `ai-parrot-server` o su `dist/`: `parrot sdd board` explica qué instalar o compilar.
- No Linux o sin tmux: columnas derivadas solo de índices y git; acciones deshabilitadas.
- Doble click o dos operadores a la vez: la acción se rechaza si el estado ya cambió.
- Expuesto en red sin auth configurada: el servicio arranca en solo lectura y lo dice.

---

## Capabilities

### New Capabilities
- `sdd-board-aggregator`: snapshot del tablero (features, columna, tareas, worker, seats, Jira) en
  el core. *If not built*: no hay fuente única para las columnas; cada vista reimplementa reglas.
- `sdd-worker-events`: registro durable de eventos del ciclo del worker y del cierre. *If not
  built*: "worker terminó y espera `/sdd-done`" queda como heurística y se pierde al borrar el
  worktree.
- `sdd-board-service`: app aiohttp local con snapshot, SSE y `parrot sdd board serve`. *If not
  built*: no hay servicio web que sirva la UI.
- `sdd-board-ui`: bundle Svelte con columnas animadas, cards y panel de detalle. *If not built*:
  no hay visualización.
- `sdd-board-actions`: lanzar worker, cancelar, ejecutar `/sdd-done`, con confirmación y login.
  *If not built*: el tablero es solo lectura (se pidió control completo).
- `sdd-board-jira-status`: estado en vivo del ticket asociado, con caché y degradación. *If not
  built*: las cards no muestran el estado Jira.
- `sdd-board-usage`: uso por seat/tarea/modelo por feature, incluido orquestador y seats nativos.
  *If not built*: el detalle no puede mostrar seats ni tokens.

### Modified Capabilities
- Telemetría de `sdd-coder`: el uso por intento (`DEV_LOOP_CODER_TELEMETRY`) pasa a activarse para
  workers lanzados desde el tablero.
- `sdd-worker` / lanzador: emiten los eventos del ciclo.

### Deferred Capabilities
- Deferred: `sdd-board-replay` — reproducción histórica animada desde el log de eventos; la
  justificaría una necesidad de demo o retrospectiva.
- Deferred: `sdd-board-jira-webhooks` — actualización push desde Jira; la justificaría que el
  sondeo con caché resulte insuficiente.
- Deferred: `sdd-board-admin-mount` — montar el mismo tablero en la admin SPA; la justificaría un
  despliegue de servidor con acceso al checkout.
- Deferred: `sdd-board-drag-actions` — arrastrar para disparar acciones; descartado en el
  descubrimiento a favor de botones.
- Deferred: `sdd-board-pr-status` — estado del PR y CI desde GitHub en la columna Cierre; la
  justificaría querer distinguir "PR abierto" de "fusionado" sin esperar al índice de `dev`.

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `parrot/sdd/cli.py` | extends | nuevo grupo `board` (lazy; `_LazyProxyGroup` solo admite grupos → `board serve`) |
| `parrot/sdd/` (nuevo módulo de tablero) | extends | agregador y modelos; sin imports pesados a nivel de módulo |
| `parrot/sdd/scripts/worktree_status.py`, `supervision.py` | depends on | solo lectura |
| `parrot/flows/dev_loop/feature_launcher.py` | extends | emite `worker.started`; reutilizado para la acción de lanzar |
| `.claude/agents/sdd-worker.md` / `worker_notification.py` | modifies | emite `worker.finished` de forma durable |
| `parrot/flows/dev_loop/sdd_coder/telemetry.py` | modifies | uso por intento activo para lanzamientos desde el tablero |
| `ai-parrot-server` `server/ui/` | extends | app mínima, handlers REST/SSE, serving del bundle |
| `ai-parrot-server/ui/` | extends | `vite.board.config.ts`, página y componentes; tipos generados |
| `scripts/generate_ts_types.py` | extends | registra los modelos del snapshot |
| `scripts/sdd/token_audit.py` | modifies | su lógica de atribución debe ser importable desde el paquete |
| `Makefile` (`build-server-ui`) | extends | compila también el bundle del tablero |
| `parrot_tools.jiratoolkit` | depends on | opcional |
| Configuración | extends | puerto/host, umbral de quietud, ventana de Done, TTL de caché Jira |

Sin cambios incompatibles. Sin dependencias nuevas de Python ni de npm.

---

## Code Context

### User-Provided Code

Ninguno.

### Verified Codebase References

Rutas relativas a la raíz del repo. `CORE = packages/ai-parrot/src/parrot`,
`SRV = packages/ai-parrot-server/src/parrot`, `UI = packages/ai-parrot-server/ui`.

#### Classes & Signatures
```python
# CORE/sdd/scripts/worktree_status.py:85
class WorktreeReport(BaseModel):
    feature_slug: str
    feature_id: str | None = None
    flow_type: Literal["feature", "hotfix", "non-sdd", "legacy"]
    worktree_path: str
    branch: str
    base_branch: str = "dev"
    health: WorktreeHealth
    tasks: list[WorktreeTaskStatus]
    index_found: bool = True
    ready_for_done: bool = False  # line 100 — exige unpushed_count == 0; NO usar como "terminado"

# CORE/sdd/scripts/worktree_status.py:311
def discover_worktree_reports(repo_root: Path) -> list[WorktreeReport]: ...

# CORE/sdd/scripts/worktree_status.py:497
class ReconciledFeature(BaseModel):
    feature_slug: str
    feature_id: str | None = None
    spec: str | None = None
    index_path: str | None = None
    worktree_branch: str | None = None
    worktree_path: str | None = None
    worktree_ahead: bool = False
    worktree_stale: bool = False
    dev_closed: bool = False
    # … worktree_only, tasks

# CORE/sdd/scripts/worktree_status.py:614
def reconcile_reports(repo_root: Path, reports: list[WorktreeReport]) -> list[ReconciledFeature]: ...

# CORE/sdd/scripts/supervision.py:125
class WorkerSample: ...
# CORE/sdd/scripts/supervision.py:337
def sample_workers(run: Runner, *, proc_root: Path = Path("/proc"),
                   env: Mapping[str, str] | None = None) -> list[WorkerSample]: ...
# CORE/sdd/scripts/supervision.py:420  def observe(...)
# CORE/sdd/scripts/supervision.py:508  def all_quiet(...)
# CORE/sdd/scripts/supervision.py:625
def worker_report(sample: WorkerSample, *, vanished: bool,
                  quiet_seconds: float | None, run: Runner) -> dict[str, object]: ...

# CORE/flows/dev_loop/feature_launcher.py:765
def tmux_session_name(feature_id: str, slug: str) -> str: ...
# CORE/flows/dev_loop/feature_launcher.py:828
def live_worker_sessions(primary: Path) -> list[str]: ...
# CORE/flows/dev_loop/feature_launcher.py:1122  def _launch(...)

# CORE/flows/dev_loop/sdd_coder/summary.py:31
def load_jobs(worktree_path: str) -> List[CoderJob]: ...
# CORE/flows/dev_loop/sdd_coder/summary.py:70
def summarize_job_seats(jobs: Iterable[CoderJob]) -> List[SeatUsageSummary]: ...

# CORE/flows/dev_loop/sdd_coder/models.py
class RosterSeat(BaseModel): ...      # line 176
class AttemptRecord(BaseModel): ...   # line 466
class TaskResult(BaseModel): ...      # line 635
class CoderJob(BaseModel): ...        # line 689

# CORE/flows/dev_loop/session_state.py:426
class SeatUsageSummary(_Frozen):
    seat: str
    backend: str = ""
    model: str = ""
    tasks_handled: List[str]
    tasks_merged: int = 0
    attempts: int = 0
    retries: int = 0
    failures: int = 0
    # … duration_s, input_tokens, output_tokens, cost_usd, usage_known, cost_source, cost_coverage

# CORE/observability/recorders/spec_usage.py
def default_spec_usage_root(worktree_base_path: str, configured: Optional[str] = None) -> Path: ...  # line 27
def read_spec_usage(root: Path, feat_id: str) -> list[UsageRecord]: ...                            # line 149
# CORE/flows/dev_loop/usage_report.py:220
def build_spec_usage_report(rows: Iterable[UsageRecord], feat_id: str, *, by: str = "task") -> UsageReport: ...
# CORE/knowledge/wiki/usage_operations.py:22
async def op_usage_report(params: UsageReportInput, *, root: Any = None) -> OperationResult: ...

# CORE/sdd/scripts/worker_notification.py:208
def record_completion(env: Mapping[str, str]) -> bool: ...   # escribe notify-complete.json (efímero)

# CORE/sdd/scripts/remove_worktree.py:183
def live_processes_in(path: Path, exclude_pids: Collection[int] = ()) -> list[tuple[int, str]]: ...

# SRV/server/ui/serving.py
SPA_SECTIONS: tuple[str, ...] = ("/login", "/agents", "/account")   # line 44
def setup_agenttalk_sdk(app: web.Application) -> bool: ...          # line 236
def setup_admin_ui(app: web.Application, *, prefix: str = DEFAULT_PREFIX,
                   mount_root: bool | None = None) -> bool: ...     # line 257

# SRV/handlers/connection_events.py:27
class ConnectionEventsHandler(BaseView): ...

# packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py
class JiraToolkit(AbstractToolkit): ...                             # line 775
async def jira_get_issue(self, ...)                                 # line 1762
async def jira_search_issues(self, jql: str, start_at: int = 0,
                             max_results: Optional[int] = 100,
                             fields: Optional[str] = None, ...) -> JiraToolEnvelope: ...  # line 3720
```

#### Verified Imports
```python
# Módulos confirmados por ruta de archivo (no ejecutados: este checkout no tiene .venv):
from parrot.sdd.scripts.worktree_status import discover_worktree_reports, reconcile_reports
from parrot.sdd.scripts.supervision import sample_workers, worker_report
from parrot.flows.dev_loop.feature_launcher import live_worker_sessions   # importa parrot.flows: diferir
from parrot.flows.dev_loop.sdd_coder.summary import load_jobs, summarize_job_seats
from parrot_tools.jiratoolkit import JiraToolkit
```

#### Key Attributes & Constants
- `DEV_LOOP_CODER_TELEMETRY: bool`, fallback `False` (CORE/conf.py:1022)
- `fix_max_workers: 5`, `base_branch: "dev"` (sdd/config.json:17, :2)
- `sdd` click group (CORE/sdd/cli.py:72); `_LazyProxyGroup` (CORE/sdd/cli.py:479); `sdd.add_command` (:506, :516, :520)
- `LazyGroup._lazy_commands` / `_lazy_extras` (CORE/cli/__init__.py:30, :35)
- package-data de `"parrot.sdd"` (packages/ai-parrot/pyproject.toml:1036)
- Bundles Vite adicionales existentes: `UI/vite.agenttalk.config.ts`, `UI/vite.auth.config.ts`
- Componentes: `UI/src/lib/ui/components/AppSheet.svelte`, `AppDialog.svelte`, `AppTabs.svelte`, `SimpleTable.svelte`
- Stores: `UI/src/lib/stores/connections.svelte.ts` (SSE con reconexión), `auth.svelte.ts`, `theme.svelte.ts`, `toast.svelte.ts`
- `scripts/sdd/token_audit.py` — script de repo, no está en el paquete
- `examples/dev_loop/static/{index,dev,afd}.html` — UI de dev_loop, solo ejemplo

### Does NOT Exist (Anti-Hallucination)
- ~~Componente kanban/board en `UI/`~~ — no existe ninguno.
- ~~Librería de drag-and-drop en `UI/package.json`~~ — no hay.
- ~~Comando `parrot ui` / handler SPA genérico~~ — no existe; `parrot serve` es el daemon agentd por socket Unix.
- ~~Archivo de heartbeat/estado del worker bajo `.parrot/`~~ — no existe.
- ~~Señal durable de "worker terminado"~~ — solo `notify-complete.json`, efímero y best-effort.
- ~~Eventos de `parrot sdd launch worker` en los streams Redis `flow:{run_id}:*`~~ — solo los emiten las ejecuciones de dev_loop/dev_flow.
- ~~`JobTable` consultable desde otro proceso~~ — vive en memoria del servidor MCP; leer los journals.
- ~~Cliente WebSocket funcional en la admin UI~~ — `websocket-service.ts` es un stub vacío; usar SSE.
- ~~Campo explícito que enlace proposal ↔ spec~~ — solo convención de slug.
- ~~`status` en la cabecera del índice por spec~~ — no existe; derivar de las tareas y `completed_at`.
- ~~Lectura del estado de un PR desde el código SDD~~ — solo GitHub lo sabe.

---

## Parallelism Assessment

- **Internal parallelism**: alta tras fijar el contrato del snapshot. Tres carriles casi
  independientes: (1) agregador + eventos del worker en el core, (2) servicio y acciones en
  `ai-parrot-server`, (3) bundle Svelte contra el esquema generado. Jira y uso son hojas del
  agregador.
- **Cross-feature independence**: toca `parrot/sdd/cli.py`, `feature_launcher.py` y
  `.claude/agents/sdd-worker.md`, archivos con actividad frecuente de otras features de
  sdd-tooling; los cambios ahí deben ser pequeños y aditivos. El resto es código nuevo.
- **Recommended isolation**: `mixed`
- **Rationale**: la primera tarea (modelos del snapshot) es bloqueante y secuencial; después
  backend y frontend pueden avanzar en paralelo porque solo comparten el esquema.

---

## Open Questions

- [x] ¿Dónde vive el tablero? — *Owner: Jesus Lara*: comando local `parrot sdd board`.
- [x] ¿Solo lectura o acciones? — *Owner: Jesus Lara*: control completo (lanzar, cancelar, `/sdd-done`).
- [x] ¿Cómo se ejecuta `/sdd-done` desde el tablero? — *Owner: Jesus Lara*: sesión tmux nueva de Claude en el host.
- [x] ¿Cómo se disparan las acciones? — *Owner: Jesus Lara*: botones con confirmación; sin arrastrar.
- [x] ¿Protección? — *Owner: Jesus Lara*: compartible en red; lectura abierta, acciones con login `navigator-auth`.
- [x] ¿Telemetría? — *Owner: Jesus Lara*: ampliar con eventos durables del worker y uso por intento.
- [x] ¿Jira? — *Owner: Jesus Lara*: estado en vivo si hay clave, con caché; sin webhooks.
- [x] ¿Contenido por defecto y rama base? — *Owner: Jesus Lara*: activo + 14 días; feature sobre `dev`.
- [ ] `navigator-auth` en un servicio sin Postgres: ¿qué backend de autenticación y de sesión usa el tablero local (p. ej. el mismo proveedor que el servidor principal apuntando a su base, o uno sin base de datos)? Condiciona el alcance de `sdd-board-actions`. — *Owner: Jesus Lara*
- [ ] Lectura abierta en red: el snapshot expone títulos de specs, ramas y últimas líneas de las sesiones. ¿Se excluye algo (p. ej. `last_lines`) para visitantes sin sesión? — *Owner: Jesus Lara*
- [ ] *Cancelar worker*: ¿matar la sesión tmux sin más, o además devolver a `pending` las tareas `in-progress` y liberar los claims del ledger? — *Owner: Jesus Lara*
- [ ] ¿Dónde se escriben los eventos del worker: archivo propio por feature en el almacén durable, o directamente como eventos del ledger compartido (sincronizado por git)? — *Owner: Jesus Lara*
- [ ] El worker corre en sandbox: ¿quién emite `worker.finished` — el propio worker (necesita ruta escribible) o el tablero al observar la transición? — *Owner: spec*
- [ ] ¿Se incluyen los briefs (hotfix / fix de un solo issue), cuyo índice vive solo en su worktree, en las mismas columnas? — *Owner: Jesus Lara*
- [ ] Sesión de `/sdd-done` lanzada sin humano delante: ¿con qué modo de permisos corre, y qué hace ante un bloqueo (criterio de aceptación fallido)? — *Owner: Jesus Lara*
