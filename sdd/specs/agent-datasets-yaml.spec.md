---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [dataset-manager, agents, yaml-config, tooling]
docs:
  policy: required
  pages: [wiki/tools/agent-datasets-yaml.md]
  api_modules: [parrot.tools.dataset_manager.agent_file]
---

# Feature Specification: Per-Agent `datasets.yaml`

**Feature ID**: FEAT-1033
**Date**: 2026-12-15
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.0

---

## 1. Motivation & Business Requirements

### Problem Statement

An agent's datasets (query slugs, SQL queries, table names) can already be declared without Python,
but only inside the agent definition: a `toolkits:` entry with `slug: dataset_manager` and
`params.datasources` in the `BotConfig` YAML (FEAT-593). Two kinds of agents cannot use that:

- **Class-based agents** (`@register_agent`) have no `BotConfig` YAML, so they register datasets in
  Python (`add_dataset`, `add_table_source`, …) inside `configure()` / `agent_tools()`.
- Agents whose definition is owned by someone else (the Studio, the DB) but whose data sources are
  maintained by a data team as a plain file next to the agent's other assets.

Per-agent assets such as skills and knowledge bases already have dedicated locations. Datasets
have no equivalent file.

Two defects of the existing declarative path also hurt a hand-written file:

- A datasource that fails validation or registration is skipped with one `WARNING` and never reaches
  `tooling_failures`, so a typo makes a dataset silently disappear.
- `params` is not validated against `DatasetManagerConfig` when it is read; errors surface only
  during replay, one entry at a time.

### Goals

- G1. An optional `datasets.yaml` declares the schema-backed portion of toolkit params using
  `DatasetManagerConfig`.
- G2. It works for every bot built on `ToolInterface`: class-based agents, YAML-defined agents and
  Studio agents, with no Python code in the agent.
- G3. The file is validated as a whole before anything is registered; an invalid file registers
  nothing from the file and is reported in `tooling_failures`.
- G4. Keep secrets in the environment. Non-identifier string values accept `${VAR}` and
  `${VAR:-default}` references.
- G5. A datasource that was requested but not registered (from the file or from the agent
  definition) is recorded in `tooling_failures`.
- G6. An agent without a file contribution keeps its tooling behavior and gains G5 reporting.

### Non-Goals (explicitly out of scope)

- No change to the `DatasourceSpec` kinds or their fields.
- No hot reload: the file is read once per agent build (see §7).
- No HTTP/Studio endpoint to edit the file.
- Deferred: lazy `query_slug` / `sql` datasources (a declarative `add_query`) — both kinds stay eager,
  as in the agent definition today; worth building when boot time of an agent with many slugs
  becomes a measured problem. It changes the shared `DatasourceSpec` schema and the Studio UI types.
- Deferred: per-tenant `AGENTS_DIR/{agent_id}/tenants/{tenant}/datasets.yaml` — worth building when a
  tenant-scoped agent needs different sources per tenant; dataset contexts (FEAT-949) cover the
  per-session case meanwhile.
- Deferred: vault `secret_refs` in the file — the file is hand-written and the vault entries are
  written by the Studio; environment references cover the hand-written case.
- Deferred: declarative `add_dataframe`, composite datasets, semantic sources and computed columns —
  not part of `DatasetManagerConfig` today.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:fb59e2b651b2c68f780715abc41d973e25d226e7f1b94a8bca1311cfd9c40a09 evaluation_digest=sha256:c53902c997a1b669cf0b6fb768b366e2e5cd89d59cd3cfa9118f7af8942e244e rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools

## 2. Architectural Design

### Overview

The loader validates the file, resolves its contributions to the existing DatasetManager spec and
publishes the effective configuration before policy, hydration and registration.

The top-level mapping follows `DatasetManagerConfig`.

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
```

### File location and trust

Class-based and YAML-defined bots use `bot.assets_dir / "datasets.yaml"`. For database-backed Studio,
the builder stamps `_agent_datasets_dir = AGENTS_DIR / str(snapshot.record.agent_id)` before
configuration. The durable UUID directory takes precedence over asset overrides and the runtime
directory. Perform one lookup. Operators provision and control access to the Studio file because it
can execute SQL and use host credentials. Only a new agent build reads updates.

### Validation and diagnostics

- A missing or empty file contributes nothing. Reject an unreadable file, invalid YAML, a circular
  alias or a top-level value other than a mapping. Validate all entries with `DatasetManagerConfig`
  before merging. Use the manifest grammar for environment references in string values except
  datasource names, including names in contexts. Those names are literal, public diagnostic
  identifiers. Reject interpolation in them. Mapping keys are literal.
- Report one rejection under `dataset_manager:datasets.yaml`. Derive fixed messages from error types
  and use allowlisted schema fields and list indexes for locations. Replace arbitrary location
  components with placeholders. Omit raw Pydantic messages and context, parser excerpts, exception
  text and tracebacks. Report unset variables by syntactically valid variable name. Only validated
  datasource identifiers, escaped as single-line text, appear in shadowing and replay diagnostics.
- Effective file spec registration errors use the same safe reporting. Parrot's eager SQL and
  query-slug source logs omit SQL, driver values, slugs and connector exception text, including
  debug and close messages. Connector logs outside Parrot are deployment-controlled. Operators
  use schema-marked credential fields for secrets.

### Merge and live manager

- Append file datasources after inline ones and exclude colliding names. Definition contexts
  win by name. File scalar flags and `data_catalog` contribute only explicitly set values for
  keys absent from the definition. Preserve the original slug, indexed vault paths, secret owner and
  user-override metadata. Validate the merged projection onto `DatasetManagerConfig.model_fields`.
  Preserve other definition keys for existing constructor and server-managed filtering, including
  supported options such as `expose_admin_tools`. Check catalog compatibility with admin tools
  and contexts. Keep the original spec when there is no contribution or the merge fails.
- For a file-backed build, identify the live manager by combining `_dataset_manager` with owners of
  published dataset tools via `get_toolkit_owner`. Reuse one unique instance. On competing owners,
  reject the file and proceed with the original tooling path. Preserve active tool ownership, entries,
  guards, query loader and callbacks. Live dataset names win over file entries, and live contexts
  win over file contexts behind the inline definition. Inline replay keeps its existing behavior.
- Apply the effective file-only scalar options to a reused manager before replay, including
  `df_prefix`, `generate_guide`, `include_summary_stats`, `auto_detect_types` and `usage_rules`.
  Normalize an added grant via `DataCatalog.from_config`. A file can supply a missing catalog.
  Reject attempts to clear or replace an installed catalog, and validate effective contexts,
  catalog and admin-tool state before publishing or mutating live state. A compatible merge
  contributes to `_tooling_revision`. Apply file configuration only after the tenant pre-check,
  vault hydration and applicable host parameter hook. For reuse, call
  `ToolManager.hooked_toolkit_params` on the effective constructor params and recheck the resulting
  settings. Reject the file if a forced value or tool exclusion cannot be honored on the existing
  instance. Refusal leaves the file settings and descriptors unapplied.
- Record requested names missing from replay as `dataset_manager:<name>` with the fixed message
  `datasource not registered`. For an unnamed malformed legacy descriptor use
  `dataset_manager:datasources.<index>`. Apply this reporting to inline entries even without a file.
  Connection failures do not roll back successful siblings.

### Concurrent tooling and request behavior

- Install a private initialization task per instance before the first await. It owns discovery,
  merge, revision and registration, using the first caller's policy, subject and owner. Concurrent
  callers join it through `asyncio.shield`. Waiter cancellation does not restart the work. Absence
  and rejection are settled outcomes. Later calls return an empty list.
- Mark a contributing build with private `_agent_datasets_contributed`. AgentTalk skips generic
  DatasetManager overrides before hydration or construction. On changed revisions, remove any
  previous generic DatasetManager override owner and restore tools from the current authorized
  session dataset manager, or from the current bot when there is no session manager. Identify the
  prior override owner separately so unrelated tools stay registered. Saved DatasetManager overrides
  remain dormant for file-backed builds. Catalog-backed sessions remain catalog-authoritative.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses | Responsibility |
|---|---|---|---|
| M1 · Loader and merge | R7 | Manifest expansion, DatasetManagerConfig, ToolkitSpec | Read and validate the file, build a compatible merged spec with sanitized diagnostics |
| M2 · Core application | R6 | ToolInterface, existing tool ownership, DataCatalog and replay | Serialize discovery and registration, reuse live managers, expose replay failures |
| M3 · Server integration | R6 | StudioAgentBuilder and AgentTalk overrides | Durable Studio path and preservation of authorized request dataset tools |
| M4 · Source diagnostics | R6 | SQL and QuerySource fetch paths | Remove file values from eager execution and close logs |

M1 and M4 are independently delegation-eligible. M2 follows M1. M3 consumes M2's private runtime
contract. No existing function loads and merges per-agent `datasets.yaml`.

### Interface Skeletons

- M1 in `parrot/tools/dataset_manager/agent_file.py` defines
  `AgentDatasetsFileError(ValueError)` with safe error text,
  `load_agent_datasets_file(assets_dir: Path) -> DatasetManagerConfig | None`, and
  `merge_agent_datasets(spec: ToolkitSpec | None, file_config: DatasetManagerConfig) -> tuple[ToolkitSpec | None, list[str]]`.
  Return the original spec when the file contributes nothing. Return shadowed names separately.
  Derive contributed keys using `model_dump(exclude_unset=True, mode="python")`.
- M2 preserves the public `apply_tooling_specs` and `replay_datasources` signatures.
  `ToolInterface._merge_agent_datasets_file(self) -> None` uses `asyncio.to_thread` and performs
  file and live-state compatibility checks before publishing. The private shared task moves the
  existing tooling registration loop behind the synchronization described in §2. Track file
  provenance privately to apply only file-contributed flags during live manager reuse.
- M3 keeps builder and request signatures and uses the two private bot attributes in §2.
- M4 preserves public fetch signatures. Use existing source logging sites and exercise actual
  SQL and QuerySource fetch paths with connector I/O stubbed.

---

## 4. Test Specification

| Area | Regression coverage |
|---|---|
| File validation | Missing, empty, malformed, unreadable, non-mapping, circular alias, unknown key/kind, recursive expansion, defaults, unset variables and literal names |
| Redaction | Parser excerpts, duplicate validators, arbitrary keys and discriminator tags with sentinels. Capture logs for actual eager SQL and QuerySource paths, including connector failure |
| Merge | Inline and live precedence, explicit options, stable vault indexes, `expose_admin_tools: false`, rejected catalog combinations and fully shadowed file |
| Core entry points | Fresh agent, direct registration, PandasAgent reuse, competing owners, live catalog settings, tenant and host refusal, inline fallback and no-file failures |
| Concurrency | Block the read, start two callers, cancel one waiter and release the read. Assert one read and one settled result, with stable revision, replay and diagnostics for valid, absent and rejected files |
| Studio | Build through the real builder, exercise policy refusal, clean up runtime assets and rebuild a new version from the durable UUID file |
| AgentTalk | Cover dormant override, stale generic replacement, authorized session owner, unrelated overrides and the no-contribution path |

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/dataset_manager/test_agent_file.py
- packages/ai-parrot/tests/interfaces/test_apply_tooling_agent_datasets.py
- packages/ai-parrot/tests/interfaces/test_apply_tooling_specs.py
- packages/ai-parrot/tests/interfaces/test_configure_applies_tooling.py
- packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py
- packages/ai-parrot-server/tests/manager/test_studio_builder.py
- packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py
markers: none

---

## 5. Acceptance Criteria

- [ ] AC 1. Fresh and reused managers serve file datasets through the actual toolkit owners.
      Reused managers retain existing entries and guards and apply eligible file options.
- [ ] AC 2. No file contribution preserves pending specs, tools and revision. Failed inline
      replay follows AC 10.
- [ ] AC 3. The file accepts only schema-supported keys and datasource kinds.
- [ ] AC 4. A rejected file applies none of its configuration, adds one safe failure and allows
      valid inline configuration to proceed.
- [ ] AC 5. File diagnostics and eager SQL and query-slug logs satisfy the redaction contract.
- [ ] AC 6. Environment references expand as defined in §2, with literal datasource names.
- [ ] AC 7. Merge preserves inline precedence, indexed vault paths and compatible legacy options.
- [ ] AC 8. Effective file content contributes to the revision and runs through tenant policy,
      hydration and the host hook. Refusal applies no file settings or datasets.
- [ ] AC 9. Overlapping applications share one off-loop read and registration per bot instance.
      Waiter cancellation leaves initialization running.
- [ ] AC 10. Missing replayed datasource names have one failure per name. Unnamed malformed
      descriptors are reported by index. This includes no-file inline replay failures.
- [ ] AC 11. The database Studio UUID path remains readable across version rebuilds.
- [ ] AC 12. AgentTalk cannot replace file-backed dataset tools with a generic override.
      Stale replacements are resolved and unrelated overrides still work.
- [ ] Validation Contract and required wiki documentation checks pass. Public APIs stay compatible.

---

## 6. Codebase Contract

Verified against `60c38f1af0`. Core anchors are relative to `packages/ai-parrot/src/`.

| Existing contract | Verified anchor |
|---|---|
| DatasetManagerConfig and datasource union | `parrot/tools/dataset_manager/config.py:137`, `:118` |
| ToolkitSpec, tooling revision, indexed vault hydration | `parrot/tools/spec.py:21`, `:168`, `:200` |
| Manifest grammar and YAML import pattern | `parrot/auth/manifest.py:154`, `parrot/registry/registry.py:27` |
| Bot asset resolution and configure | `parrot/bots/abstract.py:1606`, `:2348` |
| Toolkit owner lookup, host hook and first-owner registration | `parrot/tools/manager.py:68`, `:697`, `:734`, `:1388` |
| Tenant pre-check and hydration | `parrot/interfaces/tools.py:306` |
| DatasetManager constructor settings and PandasAgent initialization | `parrot/tools/dataset_manager/tool.py:874`, `parrot/bots/data.py:662` |
| Catalog normalization | `parrot/datacatalog/catalog.py:265` |
| Studio runtime cleanup | `packages/ai-parrot-server/src/parrot/manager/studio_runtime.py:373` |
| Catalog-scoped session hydration | `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:698` |

Does NOT Exist (M1, R7) — `rg 'load_agent_datasets_file|datasets\.yaml' packages/{ai-parrot,ai-parrot-server}/src -g '*.py'` returned no matches before implementation.

No existing file factory or structured replay-error API is required or assumed.

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | `async def apply_tooling_specs(` | :215 | 1 |
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | `await dataset_manager.replay_datasources(datasources)` | :352 | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:` | :2909 | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/sql.py` | MODIFY | `self.logger.info("Executing SQL via %s: %s...", self.driver, final_sql[:100])` | :206 | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py` | MODIFY | `self.logger.info("EXECUTING QUERY SOURCE: %s", self.slug)` | :246 | 1 |
| `packages/ai-parrot-server/src/parrot/manager/studio_builder.py` | MODIFY | `bot._studio_agent_id = rec.agent_id` | :180 | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `async def _apply_user_toolkit_overrides(` | :1719 | 1 |
| `packages/ai-parrot/tests/tools/dataset_manager/test_agent_file.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/interfaces/test_apply_tooling_agent_datasets.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/manager/test_studio_builder.py` | MODIFY | `async def test_kb_and_skills_written_where_the_core_hooks_read_them(configure, root):` | :178 | 1 |
| `packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py` | MODIFY | `async def test_replace_not_duplicate(agent, talk, monkeypatch):` | :73 | 1 |
| `wiki/tools/agent-datasets-yaml.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

Use the existing async tooling, YAML loader and Pydantic. No new dependencies. File edits take
effect on rebuild, and eager datasource replay still occurs at configure time. Invalid or absent
files preserve the original registration path.

---

## Consequences

<!-- decision-audit: input_digest=sha256:fb59e2b651b2c68f780715abc41d973e25d226e7f1b94a8bca1311cfd9c40a09 evaluation_digest=sha256:c53902c997a1b669cf0b6fb768b366e2e5cd89d59cd3cfa9118f7af8942e244e rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/agent-datasets-yaml.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: agents, dataset-manager, tooling, yaml-config
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "agents",
      "dataset-manager",
      "tooling",
      "yaml-config"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/agent-datasets-yaml.spec.md"
    }
  ],
  "evaluation_digest": "sha256:c53902c997a1b669cf0b6fb768b366e2e5cd89d59cd3cfa9118f7af8942e244e",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:fb59e2b651b2c68f780715abc41d973e25d226e7f1b94a8bca1311cfd9c40a09",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

Locked decisions for revision 1.0. No open questions remain.

- [x] The agent definition wins on name collisions.
- [x] Reject an invalid file in full and preserve the original registration path.
- [x] Keep eager loading for `query_slug` and `sql` at configure time.
- [x] Document environment references for secrets. The loader does not reject literal
      credential values solely because they are literals.

---

## 9. Design Research Cross-Check

The independent draft review's seven findings are addressed in §2 and covered by §4.

---

## 10. Documentation

- **Policy** `required`
- **Page** `wiki/tools/agent-datasets-yaml.md`
- Cover both file locations, Studio operator provisioning, supported kinds with examples, environment
  references and literal names, precedence, redaction, catalog-scoped sessions, dormant overrides,
  rebuild behavior and eager replay.
- **API module** `parrot.tools.dataset_manager.agent_file`

---

## Worktree Strategy

Use one feature worktree. M1 and M4 can run independently. M2 follows M1, and M3 follows M2.
No lockfile or database schema changes are required.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-15 | Jesus Lara | Initial draft |
| 0.2 | 2026-12-15 | Jesus Lara | Resolve the draft review findings |
| 1.0 | 2026-12-15 | Jesus Lara | Lock the design defaults and approve the specification |
