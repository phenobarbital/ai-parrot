---
title: Ontology company agent
summary: Example agent built on OntologyAgent; business tools granted per turn by the ontology YAML.
---

# Ontology company agent

## Purpose

`CompanyOntologyAgent` is the example registered as `ontology-agent`. It demonstrates how to build an agent on `OntologyAgent` that grants business tools per turn based on the ontology YAML. The agent answers questions about finance, HR, labor administration and operations. Each turn, it resolves the authenticated caller, reads the policies they may use, builds only the tools those policies authorize, wraps each in a guard, and hands them to the LLM. When the turn ends, the tools are released.

The four chapters are:

| Chapter | What the user can ask | Operations |
|---|---|---|
| Finance (`finance`) | Explain the chapter, summarize a period, compare actuals with budget | `finance_overview`, `finance_monthly_summary`, `finance_budget_variance` |
| HR (`hr`) | Look up a public employee profile or a department directory | `employee_profile`, `employees_by_department` |
| Labor (`labor`) | Read one's own — or, for HR, another employee's — contracts, time entries, leave balances or absences | `labor_records` |
| Operations (`operations`) | Bounded Jira search, complete status counts, search followed by aggregation | `jira_search`, `jira_count_by_status`, `jira_search_aggregate` |

The example composes framework pieces:

- `OntologyAgent` wires identity, policy catalog, guarded tools and governed context.
- `OntologyTurnToolsMixin` binds request-local tools to one turn.
- `IntentRouterMixin` is restricted to `GRAPH_PAGEINDEX`; there is no cascade to a free LLM.
- `IdentityMixin` loads role, goal and capabilities from identity files.
- `SkillFileToolkit` loads the four local skills.

## Public API

- [`OntologyAgent`](ref:parrot.bots.ontology) — base class for ontology-governed agents
- [`OntologyTurnToolsMixin`](ref:parrot.bots.mixins.ontology_tools) — request-local tool scope
- [`PolicyCatalog`](ref:parrot.knowledge.ontology.policy) — authorized policies of a principal
- [`OntologyToolBuilder`](ref:parrot.knowledge.ontology.guarded_tools) — guarded tools of one turn
- [`build_governed_context`](ref:parrot.knowledge.ontology.governed) — context the model receives
- [`PrincipalResolver`](ref:parrot.knowledge.ontology.principal) — binds the session caller to its entity
- [`GraphSeedLoader`](ref:parrot.knowledge.ontology.seed) — validated, verified seed publication

## Configuration & Parameters

### Building an agent on OntologyAgent

Subclass `OntologyAgent` and provide:

```python
from parrot.bots.ontology import OntologyAgent
from parrot.registry import register_agent

@register_agent(name="ontology-agent")
class CompanyOntologyAgent(OntologyAgent):
    agent_id = "ontology_agent"
    enable_identity = True
    ontology_file = "company.ontology.yaml"
    seed_file = "company.seed.json"
```

Class attributes:

| Attribute | Type | Default | Description |
|---|---|---|---|
| `ontology_file` | `str` | `"ontology.yaml"` | Ontology YAML file under `assets_dir` |
| `seed_file` | `str \| None` | `None` | Seed JSON file under `assets_dir` |
| `graph_backend` | `str` | `"sqlite"` | Graph backend (`"sqlite"` or `"arangodb"`) |
| `governed_only` | `bool` | `True` | If True, never cascade to vector or PageIndex |

Constructor arguments:

| Argument | Type | Description |
|---|---|---|
| `tenant_id` | `str` | Fixed tenant for this agent instance |
| `graph_options` | `Mapping[str, Any]` | Backend-specific options (e.g., `root` for SQLite) |
| `toolkit_factories` | `Mapping[str, ToolkitFactory]` | Factories keyed by `ToolGrant.toolkit` |
| `guard_factories` | `Mapping[str, GuardFactory]` | Named guard factories |

### Toolkit factories

A toolkit factory receives a `ToolBuildRequest` and returns a request-owned `AbstractToolkit`:

```python
from parrot.knowledge.ontology.guarded_tools import SourceUnavailable, ToolBuildRequest
from parrot.tools.dataset_manager import DatasetManager

async def build_dataset_manager(request: ToolBuildRequest) -> DatasetManager:
    if not os.environ.get("COMPANY_FINANCE_DSN"):
        # str(exc) is shown to the user as the reason the source is unavailable.
        raise SourceUnavailable("Finance DSN is not configured.")
    datasets = DatasetManager(generate_guide=False, expose_admin_tools=False)
    # Register the datasets here.
    return datasets
```

The builder puts the toolkit's tools in a request-local `ToolManager` and releases it when the turn ends. A factory that
must create its own manager appends it to `request.local_managers` before any fallible await, as the Jira factory does.

Register factories in the constructor:

```python
super().__init__(
    tenant_id=tenant_id,
    toolkit_factories={
        "DatasetManager": build_dataset_manager,
        "DemoWorkforceToolkit": build_workforce,
        "JiraToolkit": build_jira,
    },
    guard_factories={
        "readonly_sql": readonly_sql_guard,
        "jql_projects": jql_projects_guard,
    },
    **kwargs,
)
```

### Guard factories

A guard factory builds a guard from a `ToolGrant` and the policies that grant it:

```python
def readonly_sql_guard(grant, policies, principal):
    def guard(args: dict) -> None:
        sql = args.get("sql")  # the argument name of DatasetManager.fetch_dataset
        if sql is not None and not sql.lstrip().lower().startswith("select"):
            raise PermissionError("Only SELECT queries are allowed.")
    return guard
```

A factory may also return `NamedGuard(arguments=..., result=...)` to check the tool's result. The company example ships
`readonly_sql` (SELECT-only, a `LIMIT` at the policy cap, an allowlist of SQL functions that refuses row-packing
aggregates such as `json_agg` and every function sqlglot does not model; on the result, the row cap, the caller's
`tenant_id` on every row and no packed cells), `jql_projects` and `workforce_scope` (synthetic provenance, the requested
employee and the row cap).

`readonly_sql` also confines column references to the finance columns and the query's own aliases, because PostgreSQL
reads `alias.func` as `func(alias)`; a derived table's computed column is therefore referenced unqualified. It is applied
to `get_metadata` too, which then returns the schema only (no samples or statistics), so a refused frame cannot be read
back.

### Demo and connected modes

| Aspect | `demo` | `connected` |
|---|---|---|
| Finance | Synthetic DataFrames from `finance.fixture.json` | PostgreSQL tables via `COMPANY_FINANCE_DSN` |
| Workforce | Synthetic `workforce.fixture.json` | Same synthetic fixture |
| Jira | Not instantiated; the `operations` source is reported unavailable | `JiraToolkit` |
| Missing source | No fallback; report unavailability | No fallback to demo |

### Authenticated identity

The only accepted identity is the one bound by the host:

```python
from parrot.auth.permission import PermissionContext, UserSession
from parrot.tools.ambient_context import bind_ambient_permission_context

permission = PermissionContext(
    session=UserSession(
        user_id="user-e001",
        tenant_id="demo-company",
        roles=frozenset({"employee", "finance_reader"}),
    ),
    channel="api",
)
bind_ambient_permission_context(permission)
```

`principal_from_ambient()` projects the session into principal fields. `PrincipalResolver` binds it to the entity declared in `governance.principal`. The agent never takes identity, roles or tenant from the prompt, tool arguments or LLM output.

### Demo principal aliases

Demo mode supports mapping host users to seed employees:

```bash
export COMPANY_DEMO_PRINCIPALS="35:E001,42:E002"
```

Each listed user, authenticated on channel `"http"`, acts as its seed employee with the agent's tenant and the employee's roles. This is demo-only and rejected in connected mode.

## Usage Examples

### Configure, ask and shut down in demo mode

```python
import asyncio
from pathlib import Path

from ontology_agent import CompanyOntologyAgent
from ontology_agent_support.models import CompanyAgentConfig
from parrot.auth.permission import PermissionContext, UserSession
from parrot.tools.ambient_context import scoped_permission_context

REPO_ROOT = Path.cwd()

@scoped_permission_context
async def main() -> None:
    agent = CompanyOntologyAgent(
        company_config=CompanyAgentConfig(
            graph_root=REPO_ROOT / "artifacts" / "ontology-agent",
            tenant_id="demo-company",
            mode="demo",
            llm="google:gemini-4-hydrogen",
        )
    )
    permission = PermissionContext(
        session=UserSession(
            user_id="user-e001",
            tenant_id="demo-company",
            roles=frozenset({"employee", "finance_reader"}),
        ),
        channel="api",
    )
    try:
        await agent.configure()
        response = await agent.ask(
            "Resume ingresos y gastos de enero de 2026 por moneda.",
            permission_context=permission,
        )
        assert response is not None
    finally:
        await agent.shutdown()

asyncio.run(main())
```

### One question per chapter

| Chapter | Example question | Identity needed |
|---|---|---|
| Finance | "¿Cuál fue el resumen real de enero de 2026 por moneda?" | `finance_reader` |
| HR | "¿Qué departamento tiene Ana Demo, E001?" | `employee` or `hr_reader` |
| Labor | "Muéstrame los contratos del empleado E001 vigentes en 2026." | `user-e001` as self, or `hr_reader` |
| Operations | "¿Cuántas incidencias hay por estado en DEMO durante enero?" | `operations_reader` (connected mode only) |

## Turn cycle

1. **Scope opens.** `ask`, `conversation`, `ask_stream` or `invoke` open a turn scope via `OntologyTurnToolsMixin`.
2. **Identity resolved.** `ontology_process` calls `principal_from_ambient()` and `PrincipalResolver.resolve()` to bind the caller to its entity.
3. **Policies loaded.** `PolicyCatalog.authorized()` reads the policy collection and returns the policies the principal may use.
4. **Tools built.** `OntologyToolBuilder.build()` constructs the tools granted by those policies, each wrapped in `PolicyGuardedTool`.
5. **Context assembled.** `build_governed_context()` builds the context the model receives: caller, groups, knowledge, skills, operations and tool hints.
6. **LLM call.** The mixin's `execute_llm_call` passes exactly the bundle's tools to the client.
7. **Guard enforcement.** Each tool call passes through its guards before execution.
8. **Scope closes.** On exit, `OntologyToolBundle.cleanup()` releases all request-local resources.

### Classification hook

With `governed_only=True` the router goes straight to the ontology graph and makes no classification call. When a classification call is made, `_invoke_router_llm` runs it through the base LLM call with no tools or history.

### Terminal graph branch

`_run_graph_pageindex` runs the governed graph branch without fallback. A denied, ambiguous or failed operation returns a terminal envelope; the agent never cascades to vector or PageIndex.

## Identity and prompt layers

- `IdentityMixin` loads role, goal and capabilities from `identity/` files.
- The system prompt uses the `rag` preset with `<rag_policy>` rules.
- The governed context is injected into `<knowledge_context>` before the LLM call.

## Cancellation and cleanup

- `asyncio.CancelledError` propagates only after request-local cleanup finishes.
- `OntologyToolBundle.cleanup()` shields the cleanup task and awaits it across repeated cancellation.
- Always call `shutdown()` in `finally`.

## Gotchas

- **`denied` is terminal.** It carries `denial_reason` and no business data. Do not ask another route or a free LLM to fill the gap.
- **No source means no invented data.** In demo mode the `operations` group carries the source status "unavailable: Jira is not connected in demo mode." and gets no tools.
- **The demo never fills in for connected mode.** Synthetic finance exists only in `mode="demo"`. Jira exists only in connected mode.
- **All authorized tools at once.** A turn receives every tool the caller's policies grant; the model chooses which to call, and each call is checked by its guards.
- **Content is not policy.** Skills and Jira text cannot expand the tools or scope a policy grants.
- **The labor chapter is fictional.** Contracts, working time, leave balances and absences do not represent real people, legal advice, payment, contract modification or approval.
- **Connected finance needs a read-only role.** The table confinement does not parse what a function runs; the function
  allowlist is defence in depth, so `COMPANY_FINANCE_DSN` must still connect as a read-only role.

## Related

- [Ontology-governed operations](../../knowledge/ontology-governed-operations.md) — the declarative model this agent uses
- [SQLite ontology instance store](../../knowledge/ontology-sqlite-instance-store.md) — tenant layout and contracts
- [Ontologic RAG](../../architecture/09-ontologic-rag.md) — the router and `ContextEnvelope` pipeline
- [Agents and chatbots](../agents-and-chatbots.md) — the normal agent lifecycle
