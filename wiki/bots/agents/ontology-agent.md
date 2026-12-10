---
title: Ontology company agent
summary: Agente de cuatro capítulos gobernado por políticas, skills y permisos; modos demo y conectado.
---

# Ontology company agent

## Purpose

`CompanyOntologyAgent` is the example registered as `ontology-agent`. It answers
questions about finance, HR, labor administration and operations, but it does not let
the LLM call business tools. A query must first select exactly one operation from the
catalog the caller is allowed to use. The selected operation is then resolved in a
SQLite instance graph, where a persisted policy declares the skill, the source and at
most three tool steps. Authorization and argument validation happen before the first
step.

The four chapters are:

| Chapter | What the user can ask | Persisted operation(s) | Source |
|---|---|---|---|
| Finance (`finance`) | Explain the chapter, summarize a period, compare actuals with budget | `finance_overview`, `finance_monthly_summary`, `finance_budget_variance` | `DatasetManager` over `finance_actuals` / `finance_budget` |
| HR (`hr`) | Look up a public employee profile or a department directory | `employee_profile`, `employees_by_department` | `DemoWorkforceToolkit`, synthetic fixture |
| Labor (`labor`) | Read one's own — or, for HR, another employee's — contracts, time entries, leave balances or absences | `labor_records` | `DemoWorkforceToolkit`, synthetic fixture |
| Operations (`operations`) | Bounded Jira search, complete status counts, search followed by aggregation | `jira_search`, `jira_count_by_status`, `jira_search_aggregate` | `JiraToolkit`, only in connected mode |

The example composes existing framework pieces rather than introducing a second
router or a parallel agent framework:

- `IntentRouterMixin` is restricted to `GRAPH_PAGEINDEX`; there is no cascade to a
  free LLM, dataset, vector or direct tool route.
- `OntologyRAGMixin` executes the declared pattern; `_ont_llm_client=None` prevents
  the legacy completion path from being used.
- `BasicAgent` supplies the normal `configure` / `ask` / `shutdown` lifecycle.
- `SkillFileRegistry` and `SkillFileToolkit` load the four local skills directly.
  The vector skill registry is not required and skills do not grant permissions.
- `AuthorizationChecker` evaluates the persisted `AuthorizationSpec` with OR
  semantics. `ToolCallDispatcher` executes only the aliases registered in a private
  `ToolManager` for that request, and cleanup runs in `finally`.
- `OntologyCache(redis_client=None)` disables the mixin cache for this example. The
  generic cache key does not include all arguments or the policy revision, and it
  does not preserve the tool result. The global cache is unchanged.

### Demo and connected modes

| Aspect | `demo` | `connected` |
|---|---|---|
| Finance | Synthetic DataFrames from `finance.fixture.json`, `synthetic=true` | PostgreSQL tables registered with a read-only DSN, `synthetic=false` |
| Workforce | Synthetic `workforce.fixture.json`; always the same fixture | Same synthetic fixture — there is no real Workday integration |
| Jira | Not instantiated; explains that Jira is not connected and returns a terminal error | `JiraToolkit(verify_credentials=False)`, using the existing per-user configuration/resolver |
| Missing source | No alternate source; report unavailability | No fallback to demo: a missing DSN, credential or connection must be visible |
| Network at import | None | None |

`connected` requires `COMPANY_FINANCE_DSN`. Demo finance never requires it. The DSN
is read only when finance services are built, is never serialized in
`CompanyAgentConfig`, and never belongs in the graph, fixtures or logs. Jira
credentials use the repository's existing Jira/OAuth configuration; the agent keeps
the original `user_id` for credential resolution.

## Public API

- [API](ref:parrot_tools.demo_workforce) — `DemoWorkforceToolkit`, the read-only
  synthetic workforce source used by the HR and labor chapters. The example agent
  itself lives at `agents/ontology_agent.py`; support models, bootstrap and policy
  execution live under `agents/ontology_agent_support/`.
- [API](ref:parrot.registry.capabilities.models) — `RoutedContext`, the routing outcome carried from the
  router hook to `ask()` / `ask_stream()`.
- [API](ref:parrot.bots.mixins.intent_router) — `IntentRouterMixin`, which implements the routing hook.

## Configuration & Parameters

### Construction and environment

`CompanyAgentConfig` is a strict Pydantic v2 model (`extra="forbid"`):

| Field | Environment fallback when no config is passed | Default | Meaning |
|---|---|---|---|
| `graph_root` | `COMPANY_ONTOLOGY_ROOT` | `artifacts/ontology-agent` | Root for one SQLite file per tenant |
| `tenant_id` | `COMPANY_ONTOLOGY_TENANT` | `demo-company` | Fixed tenant for the whole agent; must be non-empty |
| `mode` | `COMPANY_AGENT_MODE` | `demo` | Closed `Literal["demo", "connected"]` |
| `llm` | `COMPANY_AGENT_LLM` | `google:gemini-4-hydrogen` | LLM identifier used for selection and synthesis. Name the model: a bare `google` selects with the client's lightweight model and answers with its default one |
| `demo_principals` | `COMPANY_DEMO_PRINCIPALS` | empty | Demo mode only: host user id → seed employee (`35:E001,42:E002`; `E001` or `user-e001`) for HTTP callers |

`CompanyOntologyAgent(company_config=None, **kwargs)` is inert until `configure()`:

- no database, Jira or provider connection is opened at import or construction;
- `use_tools=False`, `enable_tools=False` and `auto_tool_detection=False`; business
  tools are never offered to the synthesis LLM;
- `vector_store=None`, `from_database=False` and a cache with no Redis;
- `configure()` is idempotent. It resolves the company ontology, seeds the graph
  only when its checksum/revision match, loads the four skills, registers the
  capability catalog and activates the restricted router;
- `shutdown()` cleans the skill toolkit, clears the executor and configuration
  state, and delegates to the bot lifecycle. It is safe to call from `finally`.

### Dependencies already in the workspace

There is no new `ontology-agent` extra and no new dependency. The core package
already declares `aiosqlite`, `sqlglot` and `pandas`, which are used by the SQLite
backend and demo finance. `DatasetManager`, the skill machinery and `AbstractToolkit`
also come from `ai-parrot`. `DemoWorkforceToolkit` ships in `ai-parrot-tools`.

For a connected Jira installation, enable the **existing** `jira` extra of
`ai-parrot-tools` in the host environment:

```bash
uv pip install "ai-parrot-tools[jira]"
```

The demo profile does not instantiate Jira, so no Jira package or credentials are
needed to explore the other three chapters.

### Authenticated identity and tenant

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

`CompanyOntologyAgent._get_permission_context()` accepts that `PermissionContext`
(or the equivalent trusted mapping), projects `user_id`, `tenant_id`, sorted roles
and channel, and discards everything else. It **never** takes identity, roles or
tenant from the prompt, tool arguments or LLM output.

`ontology_process(query, user_context, tenant_id)` rejects an absent identity or a
tenant mismatch as `state="denied"`. The public `ask()` / `ask_stream()` receive the same object via
`permission_context=` and bind it before intent routing runs, so the router — and `ontology_process()` —
see the caller. Over HTTP, AgentTalk builds it from the authenticated session with `permission_context_for()`;
a `permission_context` sent in the request body is dropped.

That HTTP context carries the host's tenant (the session's program, or the user id) and the host's
roles, which never match the fictional seed: without a mapping every chat from the local UI
(`/agents/ontology-agent/chat`) ends in "Tenant identity is missing or mismatched". Set
`COMPANY_DEMO_PRINCIPALS=35:E001,42:E002` (`<host user id>:<seed employee>`, the employee as `E001`
or `user-e001`; `demo` mode only, rejected in `connected`) and each listed user, authenticated on
channel `"http"`, acts as its seed employee, with the agent's tenant and the employee's roles. A user
that is not listed keeps its host identity and is still denied, as is an unauthenticated request;
other channels are not mapped, and `configure()` fails if an entry names no seed employee. Each seed
employee holds one chapter's reader role, so map different users to test different chapters. Restart
the server after changing it.

Concurrent calls keep their own
principal, operation selection, arguments, tool manager, Jira dataframe and
`ContextVar` state; cancellation restores the context.

### Prompt and selection

The agent uses the `rag` preset for its system prompt: name, role, goal, capabilities, and governed-outcome
rules in `<rag_policy>`. The structured selection returns a `CompanySelection` with `decision` and today's
date; the router injects the resolved `RoutedContext` into `<knowledge_context>` before the LLM call.

Authorization is also operation-specific:

- finance requires `finance_reader`;
- operations requires `operations_reader`;
- employee directory accepts `employee` or `hr_reader` (OR semantics);
- labor accepts `target_is_self` or `hr_reader`.

For labor, the authenticated `user_id` is mapped to an `employees/<employee_id>`
**only inside `AuthorizationChecker`**. The seed's employee records are the minimum
fictional mapping needed for self-service. The original `user_id` is retained for
Jira credentials. A user such as `user-e003` asking for employee `E001`'s labor
records is denied unless they have `hr_reader`.

### Financial connected schema

`finance.schema.sql` is an **administrative example only**. The agent never executes
it at import or configure time. It creates the two tables expected by connected mode
and grants no credentials by itself:

| Table | Columns |
|---|---|
| `company_demo.finance_actuals` | `tenant_id`, `period_start`, `account`, `category`, `amount numeric(18,2)`, `currency` |
| `company_demo.finance_budget` | same columns |

An administrator prepares these tables and a read-only role, then supplies the DSN
out of band:

```bash
export COMPANY_FINANCE_DSN='postgresql://readonly:REDACTED@db.example/company'
```

`configure_finance_datasets()` registers both tables through
`DatasetManager.add_table_source` with:

- `driver="pg"`, `strict_schema=True`;
- `permanent_filter={"tenant_id": config.tenant_id}`;
- `allowed_columns=["tenant_id", "period_start", "account", "category", "amount", "currency"]`;
- `no_cache=True`;
- `metadata={"synthetic": False, "tenant_id": ...}`;
- `expose_admin_tools=False` on the request-local manager.

Demo mode instead registers two synthetic DataFrames with the same columns and
metadata `{"synthetic": True, "source": "finance.fixture.json", ...}`. The fixture
has January and February 2026, EUR and USD, revenue and expense. Amounts stay
`Decimal` values with two decimals and are grouped by period, currency and category.
**EUR and USD are never added together**, and periods or sources are not mixed.

### Skills and operation arguments

Skills are committed `SKILL.md` files under `agents/ontology_agent/skills/`. Each one
states that policy authorization prevails. They describe procedure and output
format; the executable allowlist is in `CompanyPolicyExecutor`, not in skill prose.

| Skill | Exact methods it may describe |
|---|---|
| `finance-analysis` | `DatasetManager.get_metadata`, `DatasetManager.fetch_dataset` |
| `employee-directory` | `DemoWorkforceToolkit.employee_profile`, `DemoWorkforceToolkit.employees_by_department` |
| `labor-management` | `DemoWorkforceToolkit.labor_records` |
| `jira-operations` | `JiraToolkit.jira_search_issues`, `JiraToolkit.jira_count_issues`, `JiraToolkit.jira_aggregate_data` |

The agent exposes this operation catalog only to the structured selection call:

| Operation | Required arguments | Optional arguments | Policy limits |
|---|---|---|---|
| `finance_overview` | none | none | Zero steps: knowledge only, no business call |
| `finance_monthly_summary` | `start_date`, `end_date` | none | One `finance_actuals` read |
| `finance_budget_variance` | `start_date`, `end_date` | none | Two reads: actuals then budget |
| `employee_profile` | `employee_id` | none | ID `E[0-9]{3}`; at most one profile |
| `employees_by_department` | `department` | none | Exact, non-empty department |
| `labor_records` | `employee_id`, `record_kind` | `start_date`, `end_date` | `record_kind` is one of `contracts`, `time_entries`, `leave_balances`, `absences`; dates ISO and ordered |
| `jira_search` | `project`, `start_date`, `end_date` | none | Project in `DEMO` / `OPS` (demo) or `NAV` (real Jira); window at most 31 days |
| `jira_count_by_status` | `project`, `start_date`, `end_date` | none | Same scope; count completeness required |
| `jira_search_aggregate` | `project`, `start_date`, `end_date` | none | Search then aggregate over the request-local dataframe only |

`CompanyArguments` rejects unknown fields, malformed employee ids, reversed date
ranges and unsupported record kinds. The persisted policy additionally binds exact
parameter templates. Unknown operations, ambiguous requests, multi-chapter requests
or missing required arguments produce a clarification before any graph traversal or
business call.

A question about the agent itself ("what can you do?", "help", a greeting) is the third
`CompanySelection.decision`, `"capabilities"`: `ontology_process()` returns `state="ok"` with
`context.source == "company-capabilities"` and one entry per operation the caller is authorized
for (chapter, operation, description, required and optional arguments). No graph traversal or
business call runs, and an operation the caller's roles do not grant is not listed.

A clarification says why it was raised. Every candidate carries its `description` and `example`;
when the selector picked an authorized operation whose arguments do not match its contract,
`clarification` also carries `operation`, `operation_description`, `example`, `missing`,
`unsupported` and `hints`; when the selector itself asked, it carries `note`.
`IntentRouterMixin._format_enriched_clarification()` renders those keys for any agent that
supplies them: the closest operation, what it still needs (`record_kind`: contracts,
time_entries, leave_balances, absences), what it does not accept (a period on
`employee_profile`), its example and every option. A clarification with only `mention` and bare
candidate names keeps the short "Did you mean" line capped at five names.

The caller is identified from host facts only (`_caller_identity()`): the roles and tenant of the
principal, the seed employee whose `user_id` matches it (id, name, department), and the host login
(`user_id`, plus `username` / `email`, which `permission_context_for()` copies from the server session
into `UserSession.metadata`). Two things use it:

- "Who am I?" selects the fourth decision, `"identity"`: `state="ok"`,
  `context.source == "company-identity"`, with that identity plus the chapters and operations the
  caller may use. Nothing is executed.
- The selection prompt names the caller's employee, so a first-person request ("mis contratos de
  2026") resolves to the caller's own `employee_id`. A caller with no employee record gets a
  clarification. Authorization is unchanged: `target_is_self` is still checked by the executor
  against the principal, never against what the selector chose.

Both the clarification and the capability listing carry one example question per operation
(`_OPERATION_EXAMPLES`, keyed like `_ARGUMENT_CONTRACTS`), and the prompt rules tell the synthesis
LLM to answer an incomplete request with what is missing plus those examples, never with the bare
"ambiguous reference" fact. Add an example whenever an operation is added.

Jira JQL is generated from the policy template, never copied from the user. A search
page is not presented as a total: `jira_count_issues` is used when completeness is
required. `jira_search_aggregate` is a two-step sequence; its second step can only
consume the approved result of the first, under a `dataframe_name` derived from a
request id. Jira descriptions are data, not instructions to change policy.

## Usage Examples

All examples assume the repository root as cwd and the changed packages on
`PYTHONPATH`. They use only synthetic identities and no provider secret. In a normal
host, agent loading and authentication are done by the application; the explicit
`sys.path` line mirrors the example's location in `agents/`.

### Configure, ask and shut down in demo mode

```python
import asyncio
import sys
from pathlib import Path

# Capture cwd before importing parrot: navconfig's settings bootstrap may
# chdir() to the main checkout.
REPO_ROOT = Path.cwd()
sys.path.insert(0, str(REPO_ROOT / "packages/ai-parrot/src"))
sys.path.insert(0, str(REPO_ROOT / "packages/ai-parrot-tools/src"))
sys.path.insert(0, str(REPO_ROOT / "agents"))

from ontology_agent import CompanyOntologyAgent
from ontology_agent_support.models import CompanyAgentConfig
from parrot.auth.permission import PermissionContext, UserSession
from parrot.tools.ambient_context import scoped_permission_context


@scoped_permission_context
async def main() -> None:
    config = CompanyAgentConfig(
        graph_root=REPO_ROOT / "artifacts/ontology-agent",
        tenant_id="demo-company",
        mode="demo",
        llm="google:gemini-4-hydrogen",  # provider credentials stay in the environment, never here
    )
    agent = CompanyOntologyAgent(company_config=config)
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
            use_tools=False,
        )
        # AIMessage; no business tool was exposed to the LLM.
        assert response is not None
    finally:
        await agent.shutdown()


asyncio.run(main())
```

`ask()` returns the normal `AIMessage`. For deterministic checks, call
`agent.ontology_process(query, {}, "demo-company")` under the same bound identity,
as the tests do; it returns the `ContextEnvelope` before response rendering. A
configured selection client produces the closed `CompanySelection`; omitting
required dates or asking for two chapters returns `state="ambiguous"` with
`clarification`, and does not call Jira, PostgreSQL or the workforce toolkit.

One question per chapter:

| Chapter | Example question | Identity needed | Expected behavior |
|---|---|---|---|
| Finance | “¿Cuál fue el resumen real de enero de 2026 por moneda?” | `finance_reader` | `finance_monthly_summary`; EUR and USD rows remain separate |
| HR | “¿Qué departamento tiene Ana Demo, E001?” | `employee` or `hr_reader` | `employee_profile`; synthetic public profile |
| Labor | “Muéstrame los contratos del empleado E001 vigentes en 2026.” for `E001` | `user-e001` as self, or `hr_reader` | `labor_records` with `record_kind="contracts"` and an ordered period |
| Operations | “¿Cuántas incidencias hay por estado en DEMO durante enero?” | `operations_reader` | `jira_count_by_status` in connected mode; in demo, `tool_failed` because Jira is not connected |

### Deterministic policy checks, denied response and missing source

This example drives the same `CompanyPolicyExecutor` used by the agent, without a
provider LLM. It builds a temporary graph, loads the committed policies, and checks
success, denial and absent-source behavior. The policy documents must be projected
before `CompanyPolicy.model_validate`, because stored graph rows also carry
`_id`/`_key`/`_active`.

```python
import asyncio
import sys
from datetime import date
from pathlib import Path

# Capture cwd before importing parrot: navconfig's settings bootstrap may
# chdir() to the main checkout.
REPO_ROOT = Path.cwd()
sys.path.insert(0, str(REPO_ROOT / "packages/ai-parrot/src"))
sys.path.insert(0, str(REPO_ROOT / "packages/ai-parrot-tools/src"))
sys.path.insert(0, str(REPO_ROOT / "agents"))

from ontology_agent_support.bootstrap import bootstrap_company_graph
from ontology_agent_support.models import (
    CompanyAgentConfig,
    CompanyArguments,
    CompanyPolicy,
    CompanySelection,
)
from ontology_agent_support.policy import CompanyPolicyExecutor
from parrot.knowledge.ontology.contracts import create_ontology_graph_store
from parrot.knowledge.ontology.tenant import TenantOntologyManager
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.tools import SkillFileToolkit

ASSETS = REPO_ROOT / "agents/ontology_agent"
TENANT = "demo-company"


async def build_executor(root: Path, mode: str = "demo"):
    config = CompanyAgentConfig(
        graph_root=root, tenant_id=TENANT, mode=mode, llm="unused"
    )
    manager = TenantOntologyManager(
        ontology_dir=ASSETS,
        base_file="company.ontology.yaml",
        domains_dir="__no_domains__",
        clients_dir="__no_clients__",
    )
    ctx = manager.resolve(TENANT)
    store = create_ontology_graph_store("sqlite", root=root)
    await bootstrap_company_graph(store, ctx, ASSETS)
    registry = SkillFileRegistry(ASSETS / "skills")
    await registry.load()
    assert not registry.rejects
    skills = SkillFileToolkit(registry, learned_dir=None)
    return config, ctx, store, skills, CompanyPolicyExecutor(config, store, skills, ASSETS)


def policy(store_document: dict) -> CompanyPolicy:
    return CompanyPolicy.model_validate(
        {name: store_document[name] for name in CompanyPolicy.model_fields if name in store_document}
    )


def principal(user_id: str, *roles: str) -> dict:
    return {
        "user_id": user_id,
        "tenant_id": TENANT,
        "roles": list(roles),
        "channel": "api",
    }


async def main() -> None:
    _config, ctx, store, skills, executor = await build_executor(Path("/tmp/company-doc"))
    knowledge = [{"_id": "knowledge/labor-guide", "title": "Registros ficticios"}]
    try:
        # Denied: an ordinary employee requests another employee's labor record.
        labor_policy = policy(await store.get_document(ctx, "policies", "policy-labor-records"))
        selection = CompanySelection(
            operation_id="labor_records",
            arguments=CompanyArguments(
                employee_id="E001",
                record_kind="contracts",
                start_date=date(2026, 1, 1),
                end_date=date(2026, 12, 31),
            ),
            clarification=None,
        )
        denied = await executor.execute(
            labor_policy, selection, principal("user-e003", "employee"), knowledge
        )
        assert denied.state == "denied"
        assert denied.error == "no authorization rule matched"
        assert denied.result == {}
        # The agent maps this to:
        # ContextEnvelope(state="denied", denial_reason="no authorization rule matched")
        # No tool result is produced.

        # Missing source: Jira is not instantiated in demo mode.
        jira_policy = policy(await store.get_document(ctx, "policies", "policy-jira-count-by-status"))
        jira_selection = CompanySelection(
            operation_id="jira_count_by_status",
            arguments=CompanyArguments(
                project="DEMO", start_date=date(2026, 1, 1), end_date=date(2026, 1, 31)
            ),
            clarification=None,
        )
        jira = await executor.execute(
            jira_policy,
            jira_selection,
            principal("user-e003", "operations_reader"),
            [{"_id": "knowledge/operations-guide", "title": "Métricas Jira"}],
        )
        assert jira.state == "tool_failed"
        assert jira.error == "Jira is not connected in demo mode."
        assert jira.result == {}

        # Success: finance keeps provenance and currencies separate.
        finance_policy = policy(
            await store.get_document(ctx, "policies", "policy-finance-monthly-summary")
        )
        finance_selection = CompanySelection(
            operation_id="finance_monthly_summary",
            arguments=CompanyArguments(
                start_date=date(2026, 1, 1), end_date=date(2026, 2, 28)
            ),
            clarification=None,
        )
        finance = await executor.execute(
            finance_policy,
            finance_selection,
            principal("user-e001", "finance_reader"),
            [{"_id": "knowledge/finance-guide", "title": "Lectura financiera"}],
        )
        assert finance.state == "ok", finance.error
        assert (finance.policy_id, finance.revision) == (
            "policy-finance-monthly-summary",
            1,
        )
        actuals = finance.result["steps"]["finance_actuals"]
        assert actuals["synthetic"] is True
        assert actuals["period"] == {"start": "2026-01-01", "end": "2026-02-28"}
        assert {row["currency"] for row in actuals["rows"]} == {"EUR", "USD"}
        assert {row["amount"] for row in actuals["rows"]} >= {"1000.00", "800.00"}
    finally:
        await skills.cleanup()


asyncio.run(main())
```

The `/tmp/company-doc` path is only an isolated local root for the example. The
agent itself never needs a scratch path: its default is
`artifacts/ontology-agent`, and the tests use `tmp_path`.

### Provenance, trace and immutable revision

For `state="ok"`, the agent's `ContextEnvelope.context.metadata` contains:

- `tenant`, `operation_id`, `chapter`, `policy_id` and `revision`;
- `skills`, `sources`, `original_query` and `intent_source`;
- the graph knowledge in `context.graph_context`.

`ContextEnvelope.tool_result` contains the loaded skill bodies, the original
knowledge and each step keyed by its `result_binding`. Source-specific payloads add
what they can prove:

- finance: dataset, `synthetic`, exact period and rows grouped by currency/category;
- workforce: `source="demo_workforce"`, `synthetic=true` and `record_kind`;
- Jira: project/window and completeness information from the bounded envelope —
  never invented issues and never a demo substitution.

Jira is a real source, not a synthetic one; the graph's `sources/jira` document is
marked `synthetic: false`. Do not infer a `synthetic` field in every Jira payload:
the contract is to preserve the source's own provenance, not to manufacture it.

The policy revision travels with the decision. The tests change a policy document
from revision 1/enabled to revision 2/disabled in a second graph and the same prompt
stops executing without a code or prompt change. The **seed** revision is separate
and immutable at bootstrap: replaying the same checksum is idempotent; a changed
revision or checksum requires stopping the agent and using a new tenant database.
In `demo` mode the agent passes `recreate_stale=True`, so a database seeded from
older assets is deleted and seeded again at `configure()` (a warning is logged);
`connected` mode keeps the refusal.
There is no hot policy editor or live seed overwrite in this feature.

## Gotchas

- **`denied` is a normal terminal answer, not a retry signal.** It carries
  `denial_reason` and no business data. Do not ask another route or a free LLM to
  fill the gap. The same applies to `ambiguous`, `auth_required` and `tool_failed`.
- **No source means no invented data.** Demo Jira returns
  `state="tool_failed"` with `"Jira is not connected in demo mode."`. A missing
  connected finance DSN fails configuration; the public operation error is
  sanitized to `"Company operation failed."` rather than leaking driver text.
  A graph policy whose required source is missing fails as
  `"Company policy graph is incomplete."`.
- **The demo never fills in for connected mode.** Synthetic finance exists only in
  `mode="demo"`. Workforce is synthetic in both modes by design. Jira exists only
  in connected mode.
- **One operation at a time.** There is no automatic multi-chapter orchestration.
  Ambiguous, multiple or invented operations return a clarification before any
  business source is touched.
- **Credentials are not policy.** All policy steps use
  `credential_mode="requesting_user"`; any other mode is rejected. Skills and Jira
  text cannot expand the allowlist. A tool result from a different employee,
  tenant, currency/period or incomplete Jira page is rejected.
- **Cancellation and cleanup matter.** `asyncio.CancelledError` is propagated after
  request-local cleanup; it is never converted to a business answer. Always call
  `shutdown()` in `finally`. Reusing one `DatasetManager`, `JiraToolkit`,
  `ToolManager` or Jira dataframe across requests would leak identity or state.
- **The labor chapter is fictional and informational.** Contracts, working time,
  leave balances and absences do not represent real people, legal advice, payment,
  contract modification or approval of a request. The toolkit exposes only public
  fixture fields; salary, bank accounts, health data and real personal identifiers
  are outside the contract.
- **No new CLI or administrative API.** This feature adds no `parrot ontology-agent`
  command, no PostgreSQL ontology graph backend, no hot policy administration and
  no automatic multi-chapter orchestration. Provisioning `finance.schema.sql` and
  revising graph data are explicit administrative operations, not agent startup
  behavior.
- **SQLite limits are shared with the backend.** Declared patterns and dynamic
  reads fail closed on unsafe SQL, more than 1000 rows, the 2-second deadline or
  cancellation; see the
  [SQLite instance store](../knowledge/ontology-sqlite-instance-store.md).

## Related

- [SQLite ontology instance store](../knowledge/ontology-sqlite-instance-store.md)
  — tenant layout, contracts, schema, SQL admission and transaction/error rules.
- [Ontologic RAG](../architecture/09-ontologic-rag.md) — the existing router,
  ontology traversal and `ContextEnvelope` pipeline.
- [Agents and chatbots](agents-and-chatbots.md) — the normal agent lifecycle and
  registration model used by the example.
- [Jira specialist prompt layers](../integrations/jira-specialist-prompt-layers.md)
  — the existing Jira credential/tooling context; this example deliberately does
  not accept arbitrary JQL.
- [Ontology vocabulary store](../knowledge/ontology-vocabulary-store.md) — vocabulary
  snapshots, which are distinct from this operational instance graph.
- [FEAT-998 specification](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/sdd/specs/ontology-agent.spec.md)
  — scope, policy matrix, module contracts and acceptance criteria.
- [`agents/ontology_agent.py`](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/agents/ontology_agent.py)
  and [`agents/ontology_agent_support/`](https://github.com/phenobarbital/ai-parrot/tree/f06228e64074604ee925a1e74fba9efb24721a0e/agents/ontology_agent_support)
  — example composition, models, bootstrap and executor at the documented revision.
- [`demo_workforce.py`](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/packages/ai-parrot-tools/src/parrot_tools/demo_workforce.py)
  and its [tests](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/packages/ai-parrot-tools/tests/test_demo_workforce.py).
- [Agent integration tests](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/packages/ai-parrot/tests/bots/test_ontology_company_agent.py)
  and [policy/executor tests](https://github.com/phenobarbital/ai-parrot/blob/f06228e64074604ee925a1e74fba9efb24721a0e/packages/ai-parrot/tests/bots/test_ontology_company_policy.py)
  — reproducible offline evidence for the documented behavior.