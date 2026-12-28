---
title: Ontology governed operations
summary: Declare operations, tool grants and guards in the ontology YAML; tools are granted per turn.
---

# Ontology-governed operations

## Purpose

Ontology-governed operations let an agent declare its business tools, guards and authorization rules in the ontology YAML instead of in code. The `governance` section names the policy, knowledge and principal entities; the `operations` section lists each operation's group, description, skill and tool grants. At runtime, `OntologyAgent` resolves the authenticated caller, reads the policies they may use, builds only the tools those policies authorize, wraps each in a guard, and hands them to the LLM for that turn. When the turn ends, the tools are released. This model separates who authorizes (the graph policy) from who declares (the YAML), and keeps the LLM from seeing tools the caller is not allowed to invoke.

## Public API

- [`OntologyAgent`](ref:parrot.bots.ontology) — agent whose business tools are granted per turn by its ontology
- [`OntologyTurnToolsMixin`](ref:parrot.bots.mixins.ontology_tools) — request-local tool scope for one turn
- [`PolicyCatalog`](ref:parrot.knowledge.ontology.policy) — authorized policies of a principal
- [`OntologyToolBuilder`](ref:parrot.knowledge.ontology.guarded_tools) — guarded tools of one turn
- [`NamedGuard` / `ResultGuard`](ref:parrot.knowledge.ontology.guarded_tools) — a named guard with argument and/or result checks
- [`build_governed_context`](ref:parrot.knowledge.ontology.governed) — context the model receives
- [`PrincipalResolver`](ref:parrot.knowledge.ontology.principal) — binds the session caller to its entity
- [`GraphSeedLoader`](ref:parrot.knowledge.ontology.seed) — validated, verified seed publication

## Configuration & Parameters

### Governance section

The `governance` key in the ontology YAML declares the entities that back the policy graph:

| Field | Type | Required | Description |
|---|---|---|---|
| `policy_entity` | `str` | yes | Entity whose collection stores `GraphPolicy` documents |
| `knowledge_entity` | `str` | yes | Entity whose collection stores knowledge documents |
| `group_entity` | `str \| None` | no | Entity whose collection stores group titles (e.g., chapters) |
| `group_title_field` | `str` | no | Field on the group entity to use as display title (default: `"title"`) |
| `principal` | `PrincipalDef` | no | Binds the session user to an entity in the graph |
| `groups` | `dict[str, str]` | yes | Mapping of group id → human-readable description |

`PrincipalDef` fields:

| Field | Type | Required | Description |
|---|---|---|---|
| `entity` | `str` | yes | Entity to resolve the principal against |
| `user_field` | `str` | no | Field on the entity matching `user_id` (default: `"user_id"`) |
| `display_fields` | `list[str]` | no | Fields to include in the principal's `record` |

### Operations section

Each key under `operations` defines one operation the agent may perform:

| Field | Type | Required | Description |
|---|---|---|---|
| `group` | `str` | yes | Group id (must exist in `governance.groups`) |
| `description` | `str` | yes | Human-readable description shown to the LLM |
| `skill` | `str \| None` | no | Skill file name (loaded from `skills_dir`) |
| `tools` | `list[ToolGrant]` | no | Tools this operation grants (empty = knowledge-only) |

### ToolGrant fields

Each entry under `operation.tools` declares one tool and its guards:

| Field | Type | Required | Description |
|---|---|---|---|
| `toolkit` | `str` | yes | Name of a toolkit factory registered on the agent |
| `method` | `str` | yes | Method name on the toolkit |
| `allowed_from` | `dict[str, str]` | no | Argument → scope key; argument value must be in `policy.scope[key]` |
| `principal_argument` | `str \| None` | no | Argument that must equal the caller's entity key (self-service guard) |
| `max_rows_argument` | `str \| None` | no | Argument bounded by `policy.max_rows` |
| `guards` | `list[str]` | no | Named guards registered by the agent |

### Guard kinds

| Guard | Declaration | Enforcement |
|---|---|---|
| **Scope guard** | `allowed_from: {<argument>: <scope_key>}` | The argument value must be in the union of `policy.scope[<scope_key>]` across all granting policies |
| **Self-service guard** | `principal_argument: <argument>` | The argument must equal `principal.entity_key`, unless a role-based rule authorizes broader access |
| **Row cap guard** | `max_rows_argument: <argument>` | The argument, if provided, must be an integer ≤ the largest `max_rows` among granting policies |
| **Named guard** | `guards: [<name>]` | A factory registered by the agent builds custom argument and/or result checks from the grant and policies |

A named guard factory returns either a plain argument guard or a `NamedGuard(arguments=..., result=...)`. Result guards run
after the tool, in declaration order, see the arguments as the argument guards left them, and raise `PermissionError` to
withhold the result: the model receives an error instead of the data.

### Shared-grant compatibility

When multiple operations grant the same `(toolkit, method)`, their `ToolGrant` declarations must be identical in `allowed_from`, `principal_argument`, `max_rows_argument` and `guards`. Mixing a guarded grant with an unguarded one is also incompatible. The merger validates this across the entire ontology; violations fail at `configure()` time, not at runtime.

### Skills

Skills are YAML-only: the `skill` field on an `OperationDef` names a skill file under `skills_dir`. The agent loads the skill body and includes it in the governed context. `GraphPolicy` does not store skill names; they come exclusively from the YAML.

## Usage Examples

### Minimal two-operation YAML

```yaml
governance:
  policy_entity: Policy
  knowledge_entity: Knowledge
  groups:
    finance: Read-only finance summaries.
    hr: Employee directory lookups.

operations:
  finance_summary:
    group: finance
    description: actual revenue and expenses per currency for a period
    skill: finance-analysis
    tools:
      - toolkit: DatasetManager
        method: fetch_dataset
        allowed_from: {name: datasets}
        guards: [readonly_sql]

  employee_profile:
    group: hr
    description: public profile of one employee
    skill: employee-directory
    tools:
      - toolkit: DemoWorkforceToolkit
        method: employee_profile
```

### OntologyAgent subclass with toolkit factories

```python
from parrot.bots.ontology import OntologyAgent
from parrot.knowledge.ontology.guarded_tools import ToolBuildRequest
from parrot.tools.dataset_manager import DatasetManager


async def build_dataset_manager(request: ToolBuildRequest) -> DatasetManager:
    """Return a request-local toolkit; the builder owns and releases it."""
    datasets = DatasetManager(generate_guide=False, expose_admin_tools=False)
    # Register the datasets here.
    return datasets


async def build_workforce(request: ToolBuildRequest) -> "DemoWorkforceToolkit":
    return DemoWorkforceToolkit(load_workforce_fixture())  # your own toolkit and data


def readonly_sql(grant, policies, principal):
    def guard(args: dict) -> None:
        sql = args.get("sql")  # the argument name of DatasetManager.fetch_dataset
        if sql is not None and not sql.lstrip().lower().startswith("select"):
            raise PermissionError("only SELECT queries are allowed")

    return guard


class CompanyOntologyAgent(OntologyAgent):
    ontology_file = "company.ontology.yaml"
    seed_file = "company.seed.json"

    def __init__(self, *, tenant_id: str, **kwargs):
        super().__init__(
            tenant_id=tenant_id,
            toolkit_factories={"DatasetManager": build_dataset_manager, "DemoWorkforceToolkit": build_workforce},
            guard_factories={"readonly_sql": readonly_sql},
            **kwargs,
        )
```

## Gotchas

- **The LLM client must keep per-call tools request-scoped.** Per-turn tools need a client with `supports_enforced_request_tools`: Google, OpenAI and OpenAI-compatible, Anthropic, Bedrock Converse, Groq, Meta and Z.ai. On any other client a turn that has tools raises `ValueError`.
- **Row cap on an unset value.** When `max_rows_argument` is unset, the guard sends the policy cap instead; zero and negative values are denied.
- **Model-written queries need parsing, not pattern checks.** The company example confines SQL with `catalog_confined` table sources (one table, tenant filter enforced), rejects `fetch_dataset(conditions=...)`, and requires a top-level `project = X` / `project in (...)` clause with no top-level `OR` in JQL. Keep the database role read-only as well.
- **Two enforcement layers.** The YAML declares what tools an operation grants and with what guards; the graph policy stores who may use the operation and with what scope. Both must authorize a call for the tool to be available.
- **Self-service needs the entity.** `principal_argument` requires `principal.entity_key` to be set. If `governance.principal` is not configured or the user has no matching entity, the self-service guard cannot authorize; a role-based rule must grant access instead.
- **Unguarded grants warn.** An operation that grants a tool with no `allowed_from`, `principal_argument`, `max_rows_argument` or `guards` logs a warning at `configure()` time. The tool is still granted, but any caller may invoke it with any arguments.
- **A changed seed is terminal.** `GraphSeedLoader` stores a marker with the seed revision and a checksum of the seed and the ontology. If either differs from what the graph was seeded with, with or without a new `revision`, it raises `StaleSeedError` at startup; recreate the tenant graph.
- **No fallback to vector or PageIndex.** `OntologyAgent` with `governed_only=True` (the default) never cascades to a free LLM, vector search or PageIndex route. A denied, ambiguous or failed operation returns a terminal envelope, not a degraded answer.
- **Tools are read-only.** `PolicyGuardedTool` rejects any tool whose `access` metadata indicates write access. The factory allowlist is the reviewed set of safe methods.

## Related

- [Ontology agent](../bots/agents/ontology-agent.md) — the company example built on this model
- [Ontologic RAG](../architecture/09-ontologic-rag.md) — the router and `ContextEnvelope` pipeline
- [SQLite ontology instance store](ontology-sqlite-instance-store.md) — tenant layout and contracts
