---
id: F006
query_id: Q021,Q022
type: read
intent: "FEAT-1007 implementation status and the spec's factories, guards, read-only and remote-executor rules."
executed_at: 2026-12-11T01:31:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-007, FW-002]
---

# F006 — FEAT-1007 is spec-only on dev; its guard model fits, its "local read-only tool" rule does not

## Summary

No `OntologyAgent`, `OntologyToolBuilder`, `ToolGrant`, `OperationDef` or `GovernanceDef` class exists
under `packages/` on `dev` (grep, zero hits): FEAT-1007 is an approved spec plus 15 active tasks.
The spec's extension points match the proposed shape — `ToolGrant(toolkit, method, ..., guards)`,
`ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]`,
`GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]`, both injected through
`OntologyAgent.__init__(toolkit_factories=, guard_factories=)`. Three spec rules constrain a Roost
grant: guarded tools are read-only, `PolicyGuardedTool` wraps a *local* tool, and remote executors
for guarded tools are an explicit Non-Goal.

Covers plan Q002 and Q003 (wiki pages `file:sdd/tasks/active/TASK-6323-ontology-tool-builder.md`, score 0.82,
and `file:sdd/tasks/active/TASK-6319-operation-schema-and-merger.md`, score 0.83; line detail from the spec).
A `ToolGrant` names a **registered toolkit factory** plus a method and guards; an agent passes
`toolkit_factories` / `guard_factories` mappings to `OntologyAgent.__init__`. A factory receives a
`ToolBuildRequest` (principal + the authorized policies granting that toolkit) and must return a
**request-owned** `AbstractToolkit`. A named guard is built per turn by a `GuardFactory(grant, policies,
principal)` and is a `Callable[[dict], None]` over the call arguments. `PolicyGuardedTool` wraps a **local
read-only `ToolkitTool`**, rejects known write access and rejects any non-None execution route. A grant
without any guard is valid (configure warning). All four schema models use `extra="forbid"`.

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

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 224-236
  symbol: `ToolGrant` / `OperationDef` (§2 Data Models)
  excerpt: |
    class ToolGrant(BaseModel):
        toolkit: str                              # nombre de una fábrica registrada en el agente
        method: str                               # método del toolkit
        allowed_from: dict[str, str] = {}         # argumento -> clave de GraphPolicy.scope
        principal_argument: str | None = None     # argumento que debe ser la clave del llamante
        max_rows_argument: str | None = None      # argumento acotado por GraphPolicy.max_rows
        guards: list[str] = []                    # guardas con nombre, registradas por el agente
    class OperationDef(BaseModel):
        group: str; description: str; skill: str | None = None
        tools: list[ToolGrant] = []               # vacío = operación solo de conocimiento

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 165-179
  symbol: §2 Guardas
  excerpt: |
    | alcance | `allowed_from: {<argumento>: <clave de scope>}` | el valor del argumento está en `scope[<clave>]` de las policies que conceden la herramienta |
    | con nombre | `guards: [<nombre>]` | la función registrada por el agente para ese nombre |
    [...] todos los grants del mismo `(toolkit, method)` tienen exactamente el mismo `allowed_from`,
    `principal_argument`, `max_rows_argument` y lista ordenada de `guards`.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 508-526
  symbol: `Guard`, `ToolBuildRequest`, `ToolkitFactory`, `GuardFactory` (Module 4, `guarded_tools.py`)
  excerpt: |
    Guard = Callable[[dict[str, Any]], None]
    """Raises PermissionError to deny a call, ValueError for a malformed argument."""
    @dataclass
    class ToolBuildRequest:
        principal: Principal
        policies: Mapping[str, GraphPolicy]      # authorized policies that grant this toolkit
        local_managers: list[ToolManager]        # register resource ownership before an await can fail
    ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]
    """Returns a request-owned AbstractToolkit, never a pooled/shared toolkit. [...]"""
    GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 528-553
  symbol: `PolicyGuardedTool`
  excerpt: |
    """Wraps a local read-only ToolkitTool; appends 'Ontology policy: <note>'.
    Reject known write access from inner.access, routing_meta['access'] or effective_access
    of the owning toolkit; never relabel a write operation as read. For legacy built-ins
    without access metadata, the registered factory is the reviewed read-only allowlist.
    [...] Factory-created inner tools with a remote execution route are rejected; the wrapper
    must also reject a route applied later by a dispatching manager [...]"""
    def _execution_route(self) -> Any:
        """Delegate to super; raise ValueError for any non-None route. Guarded execution
        is local-only; this hook already runs before execution in AbstractTool.execute."""

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 576-620
  symbol: `OntologyToolBuilder.__init__` / `.build`
  excerpt: |
    toolkit_factories: Mapping[str, ToolkitFactory],
    guard_factories: Mapping[str, GuardFactory] | None = None,
    """Raises ValueError when a declared ToolGrant names a toolkit with no factory or
    a guard with no factory, or shared grants have incompatible guard declarations"""
    A declared write tool, remote route, or duplicate exposed tool name is also an error.
    Guard factories receive the single compatible grant declaration and only policies
    granting that exact (toolkit, method), not every policy sharing its toolkit/group.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 743-771
  symbol: `OntologyAgent.__init__` / `.configure`
  excerpt: |
    def __init__(self, *, tenant_id: str, graph_options: Mapping[str, Any] | None = None,
                 toolkit_factories: Mapping[str, ToolkitFactory] | None = None,
                 guard_factories: Mapping[str, GuardFactory] | None = None, **kwargs: Any) -> None:
    Logs one warning per (operation, toolkit, method) whose ToolGrant
    declares no guard of any kind and no named guard; the grant stays valid.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 902-907
  symbol: `company_toolkit_factories` / `company_guard_factories` (Module 8, the example's registration pattern)
  excerpt: |
    def company_toolkit_factories(config: CompanyAgentConfig, assets_dir: Path) -> dict[str, ToolkitFactory]:
    def company_guard_factories() -> dict[str, GuardFactory]:

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 286-305
  symbol: YAML `operations` example (named guards `readonly_sql`, `jql_projects`)
  excerpt: |
    - {toolkit: DatasetManager, method: fetch_dataset, allowed_from: {name: datasets}, guards: [readonly_sql]}
    - {toolkit: JiraToolkit, method: jira_search_issues, max_rows_argument: max_results, guards: [jql_projects]}

- path: `sdd/tasks/active/TASK-6323-ontology-tool-builder.md`
  lines: 1-30
  symbol: TASK-6323 header/scope
  wiki_page_id: `file:sdd/tasks/active/TASK-6323-ontology-tool-builder.md` (score=0.82)
  excerpt: |
    **Status**: pending
    **Depends-on**: TASK-6321, TASK-6322
    `guarded_tools.py`: `ToolBuildRequest` (dataclass), `ToolkitFactory` and `GuardFactory`
    type aliases, and `OntologyToolBuilder` (`__init__`, `build`) with private guard builders.

- path: `sdd/tasks/active/TASK-6319-operation-schema-and-merger.md`
  lines: 1-45
  symbol: TASK-6319 header/scope
  wiki_page_id: `file:sdd/tasks/active/TASK-6319-operation-schema-and-merger.md` (score=0.83)
  excerpt: |
    **Status**: pending
    Add four Pydantic v2 models to `schema.py` [...] `ToolGrant`, `OperationDef`, `PrincipalDef`,
    `GovernanceDef` [...] all `model_config = ConfigDict(extra="forbid")`.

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
- Implications for a `Roost` factory (observations, not spec text): (a) a `ToolGrant` cannot carry extra fields —
  `extra="forbid"` — so capability patterns must travel in `GraphPolicy.scope` (via `allowed_from`) or in a
  named guard, not in a new YAML key; (b) a `GuardFactory` sees only the grant, the granting policies and the
  principal — the per-turn attenuation "A's grant ∩ what the user's policies allow" can be computed there from
  `policy.scope`; (c) `allowed_from` already expresses "argument value must be in `scope[<key>]`", which fits a
  receiver/capability argument without a new guard kind; (d) the read-only rejection reads `inner.access`,
  `routing_meta['access']` or `effective_access` — `RoostToolkit.send` needs access metadata or the "reviewed
  read-only allowlist" clause, and its `performative` argument can express non-read acts (`request`).
- "remote execution route" in the spec means the tool's own `_execution_route()` (a dispatching executor that
  would run the tool body elsewhere). A Roost `send` runs its body locally and messages another agent; whether
  that satisfies the intent of the non-goal at spec line 96-97 is a design question, not answered by the spec.
- [cross-lane: type=read, intent=check how RoostToolkit methods are tagged for access (read/write) and whether send's performative arg is an enum that a guard can pin to "query" (plan Q011)]
- [cross-lane: type=grep, intent=locate `effective_access` at tools/toolkit.py:221 and how a toolkit method declares access=read]
