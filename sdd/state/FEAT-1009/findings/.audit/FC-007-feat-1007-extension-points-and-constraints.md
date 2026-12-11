---
id: FC-007
query_id: Q021,Q022
type: read
intent: "FEAT-1007 implementation status and the spec's factories, guards, read-only and remote-executor rules."
executed_at: 2026-12-11T01:31:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-007 — FEAT-1007 is spec-only on dev; its guard model fits, its "local read-only tool" rule does not

## Summary

No `OntologyAgent`, `OntologyToolBuilder`, `ToolGrant`, `OperationDef` or `GovernanceDef` class exists
under `packages/` on `dev` (grep, zero hits): FEAT-1007 is an approved spec plus 15 active tasks.
The spec's extension points match the proposed shape — `ToolGrant(toolkit, method, ..., guards)`,
`ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]`,
`GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]`, both injected through
`OntologyAgent.__init__(toolkit_factories=, guard_factories=)`. Three spec rules constrain a Roost
grant: guarded tools are read-only, `PolicyGuardedTool` wraps a *local* tool, and remote executors
for guarded tools are an explicit Non-Goal.

## Citations

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 93-97
  symbol: null
  excerpt: |
    - Herramientas de escritura: toda herramienta guardada es de solo lectura.
    ...
    - Ejecutores remotos para herramientas guardadas: las guardas y los recursos pertenecen al
    proceso y al turno; un executor que evite la guarda local se rechaza.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 104-105
  symbol: null
  excerpt: |
    - Deferred: lenguaje de guardas general — entran tres guardas declarativas y un punto de extensión
    con nombre; lo justificaría una cuarta guarda repetida en dos agentes.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 224-236
  symbol: `ToolGrant`
  excerpt: |
    class ToolGrant(BaseModel):
    toolkit: str # nombre de una fábrica registrada en el agente
    method: str # método del toolkit
    allowed_from: dict[str, str] = {} # argumento -> clave de GraphPolicy.scope
    principal_argument: str | None = None # argumento que debe ser la clave del llamante
    max_rows_argument: str | None = None # argumento acotado por GraphPolicy.max_rows
    guards: list[str] = [] # guardas con nombre, registradas por el agente

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 508-526
  symbol: `ToolkitFactory`
  excerpt: |
    Guard = Callable[[dict[str, Any]], None]
    ...
    class ToolBuildRequest:
    principal: Principal
    policies: Mapping[str, GraphPolicy] # authorized policies that grant this toolkit
    local_managers: list[ToolManager] # register resource ownership before an await can fail

    ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]
    ...
    GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 528-546
  symbol: `PolicyGuardedTool`
  excerpt: |
    class PolicyGuardedTool(AbstractTool): # AbstractTool verified: tools/abstract.py:423
    """Wraps a local read-only ToolkitTool; appends 'Ontology policy: <note>'.
    ...
    Reject known write access from inner.access, routing_meta['access'] or effective_access
    of the owning toolkit; never relabel a write operation as read. For legacy built-ins
    without access metadata, the registered factory is the reviewed read-only allowlist.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 743-750
  symbol: `OntologyAgent.__init__`
  excerpt: |
    def __init__(
    self,
    *,
    tenant_id: str,
    graph_options: Mapping[str, Any] | None = None,
    toolkit_factories: Mapping[str, ToolkitFactory] | None = None,
    guard_factories: Mapping[str, GuardFactory] | None = None,

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 169-172
  symbol: null
  excerpt: |
    | alcance | `allowed_from: {<argumento>: <clave de scope>}` | el valor del argumento está en `scope[<clave>]` de las policies que conceden la herramienta |
    ...
    | con nombre | `guards: [<nombre>]` | la función registrada por el agente para ese nombre |

## Notes

- **Gap 3 (read-only): confirmed** (spec L93). `RoostToolkit` carries no `access` metadata (FC-001), so
  under spec L536-537 the registered factory itself is "the reviewed read-only allowlist": the Roost
  factory must not hand out `send` with `request`/`inform`/`subscribe` reachable, nor `report`,
  `call_for_proposals`, `watch`. A `roost_query_only` named guard covers `send`; the other methods are
  simply never granted.
- **The declarative `allowed_from` guard already expresses the receiver restriction** without a new
  named guard: `{toolkit: Roost, method: send, allowed_from: {receiver: agents}}` checks
  `receiver ∈ scope["agents"]` of the granting policies. That turns "per-turn attenuation" (gap 2) into
  policy state in the graph (`scope`), which is where spec L161 puts it. Only `roost_query_only` needs
  a named guard — or none, if the factory exposes a dedicated query-only method.
- **Tension to resolve in the proposal:** spec L96-97 and L544-546 reject a "remote execution route"
  for guarded tools. A Roost query is not a remote *executor of the guarded tool* — the guard and the
  toolkit run locally and the tool's own effect is to message a peer — but the receiving agent's work
  is outside the local guard. The spec should state this distinction explicitly rather than rely on it.
- Spec L96 wording ("las guardas y los recursos pertenecen al proceso y al turno") also bounds the
  factory: a `ToolkitFactory` returns a *request-owned* toolkit (L521-523), whereas a `RoostEndpoint`
  is a long-lived, started, carrier-subscribed object (FC-002). The factory must wrap a shared
  agent-level endpoint in a per-turn toolkit, not build an endpoint per turn.
- Shared-grant rule (L174-179): two operations granting `Roost.send` must declare identical guards;
  scopes are unioned.
- Operation groups also drive `source_status`; `SourceUnavailable` (L511-512) is the factory's way to
  report "no endpoint / no registry".
- [cross-lane: type=git_log, intent=is FEAT-1007 being implemented on a remote feature branch (classes may exist there)?]
