---
title: Per-agent datasets.yaml
summary: Configure agent datasources in a plain file next to the agent's assets and diagnose registration failures.
---

# Per-agent datasets.yaml

## Purpose

An agent's datasets (query slugs, SQL queries, tables, files, ...) can be declared in an optional
`datasets.yaml` file instead of Python code or the agent definition. It works for every bot built on
`ToolInterface`: class-based agents (`@register_agent`), YAML-defined agents and database-backed Studio
agents.

Where the file is read from:

- **Class-based and YAML-defined agents**: `bot.assets_dir / "datasets.yaml"`, normally
  `AGENTS_DIR/<agent_id>/datasets.yaml` (or the explicit `assets_dir` override of the bot).
- **Studio agents**: the builder stamps a private `_agent_datasets_dir = AGENTS_DIR / <agent UUID>` and the
  loader uses it instead of `assets_dir` (one lookup only). It is a durable directory keyed by the agent UUID,
  so it survives runtime asset cleanup and new-version rebuilds.

Studio operators provision this file by hand, outside the Studio UI (there is no endpoint to edit it). Because
it can execute SQL and use host credentials, access to the `AGENTS_DIR/<agent UUID>/` directory must be
controlled by the operator.

The file is read once per agent build. There is no hot reload: only a new agent build (for Studio, a new
version or rebuild) picks up edits.

## Public API

- [`load_agent_datasets_file`](ref:parrot.tools.dataset_manager.agent_file) — reads and fully validates the file; returns `None` when it is missing or empty
- [`merge_agent_datasets`](ref:parrot.tools.dataset_manager.agent_file) — merges the file into the inline `dataset_manager` toolkit spec and returns the shadowed names
- [`AgentDatasetsFileError`](ref:parrot.tools.dataset_manager.agent_file) — sanitized rejection (fixed message plus safe location)
- [`DatasetManagerConfig`](ref:parrot.tools.dataset_manager.config) — the schema the file follows
- [`ToolkitSpec`](ref:parrot.tools.spec) — the toolkit spec the merge produces

## Configuration & Parameters

The top-level mapping follows `DatasetManagerConfig` and rejects unknown keys:

| Key | Meaning |
|---|---|
| `datasources` | List of datasources, each with a `kind` discriminator |
| `contexts` | Named lists of datasources, activated per user session (never registered at build time) |
| `data_catalog` | Declarative catalog grant (cannot be combined with `contexts`) |
| `df_prefix`, `generate_guide`, `include_summary_stats`, `auto_detect_types`, `usage_rules` | Constructor flags |

Supported datasource `kind` values: `query_slug`, `sql`, `table`, `file`, `airtable`, `smartsheet`,
`iceberg`, `mongo`, `deltatable`. Any other kind or key is rejected. Names must be unique within `datasources`
(and within each context).

**Environment references.** String values accept `${VAR}` and `${VAR:-default}`. A `${VAR}` without a default
whose variable is unset rejects the file; the diagnostic names the variable (only when it is a valid variable
name). Mapping keys are literal.

**Literal names.** The `name` of a datasource (including those inside `contexts`) is a public diagnostic
identifier and must be literal: interpolation in a name rejects the file.

Put secrets in the environment and reference them from the schema-marked credential fields (`dsn`,
`credentials`, `api_key`, `access_token`, ...). Vault `secret_refs` are not supported in the file.

## Usage Examples

```yaml
# AGENTS_DIR/sales_agent/datasets.yaml
datasources:
  - kind: query_slug
    name: daily_sales
    description: Daily sales by store
    slug: troc_daily_sales
    permanent_filter: {program: hisense}
  - kind: sql
    name: top_stores
    driver: pg
    dsn: ${SALES_DSN}
    sql: "SELECT store_id, SUM(sales) FROM troc.sales GROUP BY 1"
  - kind: table
    name: visits
    table: troc.visits
    driver: pg
    dsn: ${SALES_DSN:-postgres://localhost/sales}
generate_guide: true
```

Export `SALES_DSN` in the agent's environment; the DSN never appears in the file or in logs.

## Gotchas

- **Precedence.** The file is merged into the inline `dataset_manager` toolkit spec. File datasources are
  appended after inline ones; on a name collision the inline one wins and the file entry is shadowed (logged
  at info level by its validated name). Definition contexts win over file contexts by name. File scalar flags
  and `data_catalog` apply only when set explicitly in the file and absent from the definition. On a reused
  live manager, live datasets win over file entries and live contexts win over file contexts (behind inline).
  Other inline keys such as `expose_admin_tools` are preserved.
- **Rejection is all-or-nothing.** The whole file is validated before anything is merged; one bad entry means
  nothing from the file registers. The agent still builds, valid inline configuration proceeds, and exactly one
  entry `{"slug": "dataset_manager:datasets.yaml", "error": ...}` is added to `tooling_failures`. Rejected
  causes: unreadable file, invalid YAML, circular alias, non-mapping top level, schema errors, interpolation in
  names, unset variables, incompatible merge (for example a `data_catalog` together with `contexts` or admin
  tools, or competing active dataset managers).
- **Redaction.** The error text is a fixed message per category plus a location made of schema field names and
  list indexes; other components become `<field>`. Raw Pydantic messages, parser excerpts, exception text and
  tracebacks are never reported. Eager SQL and query-slug source logs omit SQL, driver values, slugs and
  connector exception text. Connector logs outside Parrot are controlled by the deployment.
- **Safe failure reporting.** A requested datasource that is not registered after replay (from the file or
  from the inline definition, even with no file) is recorded as `dataset_manager:<name>` with the message
  `datasource not registered`; unnamed malformed legacy descriptors use `dataset_manager:datasources.<index>`.
  Connection failures do not roll back successful siblings.
- **Eager execution.** `query_slug` and `sql` datasources run eagerly at registration, as in the agent
  definition; many slugs lengthen agent boot. Tables and other kinds follow their normal replay behavior.
- **Rebuilds.** Edits require a new build. Studio rebuilds of a new version re-read the durable UUID file.
- **Concurrency.** Overlapping tooling applications on one bot instance share a single off-loop read and
  registration; cancelling one waiter does not restart or cancel the work. Absence and rejection are settled
  outcomes.
- **Policy.** The effective file content goes through the tenant tooling policy, vault hydration and the host
  parameter hook; if a forced value or exclusion cannot be honored, the file is refused and none of it applies.
- **Session ownership and overrides.** A build that contributes from a file marks itself file-backed. AgentTalk
  then never applies a generic saved DatasetManager override: the saved override stays dormant and the tools
  of the authorized session dataset manager (or the bot's, when there is none) are restored. Unrelated toolkit
  overrides still apply. Catalog-backed sessions remain catalog-authoritative.
- **Not supported.** Per-tenant files, lazy `query_slug`/`sql` datasources, declarative dataframes and
  composite or semantic sources.

## Related

- [Dataset context profiles](dataset-context-profiles.md) — per-session `contexts` that the file may declare
- [Dataset background refresh](dataset-background-refresh.md) — refresh behavior of registered datasets
- [DatasetManager design](datasetmanager_design.md) — the underlying toolkit
