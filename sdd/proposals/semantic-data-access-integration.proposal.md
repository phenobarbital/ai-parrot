---
id: FEAT-1047
title: Unified semantic data access for agent definitions, DataCatalog and DatasetManager
slug: semantic-data-access-integration
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-18
  summary_oneline: Unified semantic data access for agent definitions, DataCatalog and DatasetManager
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-semantic, ai-parrot-tools, ai-parrot-server]
tags: [semantic-layer, data-catalog, dataset-manager, querysource, agent-definition]
research_state: sdd/state/FEAT-1047/
created: 2026-12-19
updated: 2026-12-19
---

# FEAT-1047 — Semantic data access integration

## 0. Origin

[Original request](../state/FEAT-1047/source.md)

>  Research and design a unified semantic data access architecture
>  integrating Semantic Layer Adoption, DataCatalog, DatasetManager
>  and Agent Definition.
>
>  Enable agents to declaratively express semantic data requirements,
>  validate them against governed catalog resources, discover authorized
>  metrics and dimensions, and materialize results through DatasetManager.
>
>  Evaluate existing contracts, authorization composition, QuerySource
>  integration, model lifecycle, backward compatibility and alternative
>  architectures. Prioritize reuse of existing implementations.

The request names four stages — declaration, validation, discovery and materialization — and asks for compatibility with QuerySource. It supplies no executable acceptance tests.

## 1. Synthesis Summary

An agent should be able to request revenue by region without choosing a driver or knowing a physical table name. Publish a reference to a versioned semantic model in the catalog, resolve it for the caller, then use the existing semantic query and dataset paths [F014, F016, F017, F019, F030]. Check access at discovery, execution and subsequent reads. A reference must never grant access by itself. Confidence is medium because the existing pieces have separate tests and the combined authorization path still needs verification [F025, F026].

## 2. Codebase Findings

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` | `DatasourceSpec` | 118-131 | Check declarative contracts and optional imports | F012 |
| 2 | `packages/ai-parrot/src/parrot/datacatalog/models.py` | `matches` | 33-42 | Check persisted payload and grant restrictions | F013 |
| 3 | `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | `resolve` | 450-476 | Trace caller resolution, physical access and tenant constraints | F014 |
| 4 | `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | `authorize_sql` | 602-649 | Trace caller resolution, physical access and tenant constraints | F014 |
| 5 | `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py` | `fetch` | 105-124 | Verify default queries and ownership | F016 |
| 6 | `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` | `_run_governed` | 293-319 | Trace discovery, saved queries and authorization order | F017 |
| 7 | `packages/ai-parrot-semantic/src/parrot/semantic/execution.py` | `run_with_columns` | 60-81 | Identify execution boundary and connection selection | F018 |
| 8 | `packages/ai-parrot-semantic/src/parrot/semantic/loader.py` | `LoadedModel` | 54-67 | Check model identity, dependencies and versioning | F019 |
| 9 | `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py` | `govern` | 152-188 | Assess policy composition before execution | F020 |
| 10 | `packages/ai-parrot/src/parrot/interfaces/tools.py` | `_register_dataset_manager` | 526-559 | Verify agent initialization and compatibility | F021 |
| 11 | `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | `_sync_catalog_datasources` | 785-815 | Check per-session registration and failure handling | F022 |
| 12 | `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py` | `_assert_filterable` | 911-920 | Assess reuse of slug and catalog controls | F023 |
| 13 | `packages/ai-parrot-semantic/src/parrot/semantic/handoff.py` | `build_read_authorizer` | 159-219 | Check read authorization after materialization | F024 |
| 14 | `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py` | `_record_authorization` | 317-358 | Check cataloged slug denial and tenant disambiguation | F029 |
| 15 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `add_semantic` | 2112-2196 | Check exact replay, protection and ownership branches | F030 |
| 16 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `_replay_datasources` | 3270-3393 | Check exact replay, protection and ownership branches | F030 |
| 17 | `packages/ai-parrot-semantic/src/parrot/semantic/catalog.py` | `visible_members` | 26-49 | Verify member visibility and saved query expansion | F032 |
| 18 | `packages/ai-parrot/src/parrot/models/crew_definition.py` | `AgentDefinition` | 38-71 | Separate crew AgentDefinition from toolkit configuration | F034 |
| 19 | `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py` | `load_agent_datasets_file` | 151-193 | Check allowed declarative file structure and merge rules | F035 |

### 2.2 Constraints Discovered

- Agent file and inline configuration converge on manager validation. The shared union lacks a semantic variant. Validate agent references separately from catalog payloads. [F012, F013, F021, F034, F035]
- Programmatic semantic registration and governed execution exist independently of catalog replay. Enforce grants before driver calls. [F015, F016, F017, F018, F025, F030]
- A catalog SQL check can inject predicates or deny unsupported query shapes. Reject unsafe shapes and preserve mandatory filters. [F014, F020]
- Fingerprint synchronization and semantic digest checks exist in separate paths. Include model and policy revisions in session invalidation. [F019, F022, F024, F026]
- The crew agent schema accepts a generic configuration and rejects extra top-level fields. The agent file already validates the dataset manager projection. Keep one typed declaration path and avoid adding a second parser to crew definitions [F031, F034, F035].
- Tenant keys currently apply to global table and query slug payloads. A model spanning several tables must preserve each dependency's constraint [F013, F014].
- A default query is replaced by supplied parameters. Mandatory access restrictions must live outside defaults [F016].

### 2.3 Recent History

| Commit | Date | Author | Relevance |
|---|---|---|---|
| `0c5a01e178` | 2026-12-17 | Jesus Lara | Catalog store pooling and batch adoption checks. Keep subject-specific results out of shared metadata [F027]. |
| `007dd9abbd` | 2026-12-08 | Jesus Lara | Trusted infrastructure exemptions. Require an explicit governed path for published models [F028]. |

## 3. Probable Scope

### Architecture alternatives

| Option | Benefit | Cost |
|---|---|---|
| Store full models in the catalog | One publication and administration surface | Needs ownership rules for model graphs, policy digests and compiler revisions already handled by the semantic loader [F019]. |
| Let models name catalog dependencies directly | Few changes to semantic authoring | Leaves the agent without a catalog publication to discover or revoke independently of the physical sources [F013, F014]. |
| **Publish a reference and resolve it per caller** | Preserves model ownership and uses existing session reconciliation [F019, F022] | Requires consistent identities across publication, model revision and authorized dependencies. |

### What's New

| Capability | Consequence of omission | Evidence |
|---|---|---|
| Separate agent reference and trusted catalog publication | Agents cannot express intent without receiving host configuration. | F012, F013, F035 |
| Resolve model and physical dependencies per caller | An authorized model could reach unavailable tables. | F014, F017, F018 |
| Bind discovery and execution to the same resolved member set | Discovery could leak names or accept disallowed saved queries. | F017, F032 |
| Invalidate materialized results on grant, policy or model changes | Unchanged names could retain stale rows. | F016, F019, F022, F024 |
| Integrated denial and compatibility tests | Independent suites cannot demonstrate enforcement across boundaries. | F025, F026 |

### What Changes

**Access rule.** A model is eligible only when the agent declares it, the caller can see the publication, every underlying table is authorized in the same scope, and semantic policy permits access. Evaluate the full dependency graph even if one query touches a subset. A missing grant hides the model and denies direct invocation. Table access alone never exposes a model [U1, U3, F014, F017, F019].

**QuerySource boundary.** User-curated queries remain cataloged resources with their existing slug authorization, tenant selection and mandatory filters [U2, F008, F023, F029]. An agent may use a cataloged slug and a semantic dataset side by side. Reject a slug supplied as a semantic model dependency at publication and resolution. A failed semantic lookup must never be retried as a slug or raw SQL.

**Proposed agent file** — an illustrative fragment of `datasets.yaml`, subject to specification. The alias belongs to the agent. The publication identifier belongs to the catalog [F012, F035].

```yaml
datasources:
  - kind: semantic
    name: regional_sales
    catalog_ref: sales_analytics
    default_query:
      metrics: [revenue]
      dimensions: [region]
```

1. **Declare.** Validate the reference and alias during file or inline configuration loading. Reject duplicate aliases, caller-supplied paths, credentials, SQL, tenant overrides and trusted metadata. Keep the existing restriction on mixing catalog grants with context profiles [F012, F021, F035].
2. **Publish.** A trusted publisher binds a stable catalog identity to a host-managed model and a complete map of physical dependencies. Check model existence, related models, connection identity and default query structure. Reject partial mappings, ambiguous names and reference cycles. Preserve the existing loader and its model and policy digests [F013, F014, F019]. Keep the agent reference distinct from the stored payload so publication cannot recursively replay itself.
3. **Resolve.** During bot setup retain unresolved requirements only. Resolve them in the current request or session using trusted caller and permission contexts. Require matching principals and tenant scope. Deny missing or conflicting contexts. Prevent general catalog replay from registering the same publication under an unintended alias [F006, F016, F021, F022, F030].
4. **Discover.** Intersect the agent's explicitly declared references and permitted publications with manifest checks and role-visible members. Apply the same restriction to model descriptions, metrics, dimensions, saved queries and search. Expand saved queries and validate every referenced member, including filters and ordering. Never disclose hidden names in failures [F017, F032].
5. **Execute.** Reuse the semantic source with a caller-bound authorization check. Expand and validate the actual query, compile, apply semantic governance and check the physical plan against the resolved catalog before dispatch. Match driver, connection and qualified table identity. Preserve the SQL returned by catalog authorization, including required tenant predicates. Revalidate the final plan and record the exact executed statement in restricted audit storage. Reject unsupported rewrites, unexpected tables and policy changes before driver invocation. Keep raw SQL outside this agent capability [F014, F016, F017, F018, F020].
6. **Materialize and revoke.** Register through the manager's semantic path in a private session. Bind rows to the caller, tenant, publication version, dependency grants, model and policy digests, compiler version and effective query. Recheck access on later reads and before exposing a frame to the REPL. On changes, drop stale bindings, references and derived session state. Discard in-flight results if authorization changed before publication. Keep the existing audit ID and truncation metadata. Avoid publishing raw frames through the guarded handoff interface [F016, F019, F022, F024, F030].

### Patterns to Follow

- Extend the existing validation, replay and session synchronization paths. Apply the same checks to direct calls and server sessions [F006, F012, F021, F022, F030].
- Keep optional semantic imports lazy. A missing package should produce a configuration error for the requested semantic capability and leave unrelated legacy datasets usable [F025, F030].
- Keep model and policy ownership in the semantic package. Never trust a client-supplied catalog identifier as proof of authorization [F014, F017, F019].

### Integration Risks and Acceptance Tests

| Scenario | Required observation | Baseline |
|---|---|---|
| File and inline definitions request the same alias | Equivalent validated requirement. Duplicate or protected-name collisions cannot overwrite existing entries. | F021, F030, F035 |
| Allowed revenue by region | Only visible members are advertised. Rows match the caller's region, masking and limits. Audit ID and truncation survive materialization. | F016, F025 |
| A saved query references a hidden member or a join adds an unapproved table | No driver call. The external error reveals no hidden names. | F014, F017, F032 |
| A tenant-scoped join cannot be safely rewritten | Deny before dispatch. For supported shapes inspect the actual executed SQL and assert both catalog and semantic restrictions. | F014, F018, F020 |
| Grant revoked or policy changed under an unchanged alias | Next discovery, fetch and REPL access cannot expose prior rows. An in-flight result cannot repopulate the binding. | F019, F022, F024 |
| Two concurrent subjects share a model | No cross-session rows or metadata. Denial for one subject leaves the other usable. | F016, F025, F026 |
| Publication visible but one dependency denied, or all grants present but the agent omitted the model | Hide the model and its members. Reject direct and saved queries without calling the driver. | U1, U3, F014, F017 |
| Agent has both a curated query and a semantic model | The slug keeps its tenant filters. The semantic discovery list omits the slug. Publishing the slug as a model dependency fails. | U2, F023, F029 |
| Legacy deployment without the optional package | Existing nonsemantic replay still works. Explicit host registration keeps its current contract when installed. | F025, F026, F030 |

Start with a single trusted publication in a test tenant. Compare discovery, result rows and restricted audit records with the same model under direct host registration. Expand only after denial and revocation tests pass. Roll back by disabling publication and evicting affected session bindings. Never fall back to ungoverned execution.

### What's Untouched (Non-Goals)

Keep the model format, host registration API, standalone QuerySource workflow and nonsemantic replay contracts intact [F019, F023, F025, F026, F030]. Model-only delegation and automatic discovery of undeclared models are excluded by U1 and U3.

Deferred: a model editor or dedicated registry service would need a separate operational publishing requirement. Use the existing host model loader for this scope [F019].

## 4. Confidence Map

- **C1 (high)** Agent file and inline configuration converge on manager validation. The shared union lacks a semantic variant. Both the model and its parser were checked. [F012, F013, F021, F034, F035]
- **C2 (high)** Programmatic semantic registration and governed execution exist independently of catalog replay. The direct source call and the replay dispatch were inspected. [F015, F016, F017, F018, F025, F030]
- **C3 (high)** A catalog SQL check can inject predicates or deny unsupported query shapes. Physical table matching and rewriting are explicit. [F014, F020]
- **C4 (high)** Fingerprint synchronization and semantic digest checks exist in separate paths. Session reconciliation and guarded reads have different inputs. [F019, F022, F024, F026]
- **C5 (medium)** A hybrid binding can preserve policy ownership if every exposed path rechecks access. Requires tests across SQL dialects, session reads and REPL state. [F014, F017, F018, F020, F022, F032]
- **C6 (medium)** QuerySource can retain its current slug checks independently of semantic execution. The existing catalog and filter boundaries support separate access. Mixed-agent compatibility still needs a regression test. [F008, F023, F029]

## 5. Open Questions

### Resolved during proposal review

- **U1** Should a published model require direct visibility of every underlying table? Require authorization for the published model and every underlying physical table. Publication alone cannot delegate table access.
- **U2** Which QuerySource behavior belongs in the first release? QuerySource queries are curated by users and already cataloged. Keep their existing access path independent and reject slugs as semantic dependencies.
- **U3** Which models should an agent discover? Discover only models explicitly declared by the agent and authorized for the current caller.

### Unresolved

No product scope questions remain. The specification should define supported SQL shapes and the mechanism for invalidating already exposed session frames. Both require integration tests [F014, F022, F024].

## 6. Recommended Next Step

`$sdd-spec semantic-data-access-integration`

The reviewed hybrid design and answers U1–U3 settle the architectural choices. Specify the authorization and revocation tests before implementation. Revisit the architecture only if the required SQL or session isolation guarantees cannot be enforced.

## 7. Research Audit

[State](../state/FEAT-1047/state.json) · [Source](../state/FEAT-1047/source.md) · [Plan](../state/FEAT-1047/research_plan.json) · [35 findings](../state/FEAT-1047/findings/) · [Synthesis and decisions](../state/FEAT-1047/synthesis.json)

Requested enrichment, loose budget. The sequential review completed 28 planned queries and seven follow-ups. It consumed 20/100 file reads, 9/60 searches, 2/20 Git queries, depth 2/3 and 78/900 research seconds. The long manager file required a targeted follow-up [F015, F030]. The exact adoption phrase yielded no independent SDD definition [F033]. No budget cutoff occurred.
