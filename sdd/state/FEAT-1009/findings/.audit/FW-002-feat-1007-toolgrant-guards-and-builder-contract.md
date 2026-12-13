---
id: FW-002
query_id: Q002
type: wiki_page
intent: "Read the FEAT-1007 task that defines OntologyToolBuilder, factories and declarative guards — the extension point for a Roost factory."
executed_at: 2026-12-11T01:22:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-002 — FEAT-1007 extension points: ToolGrant, ToolkitFactory, GuardFactory, PolicyGuardedTool

## Summary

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
