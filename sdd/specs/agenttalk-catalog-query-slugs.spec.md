---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server, ai-parrot-tools]
tags: [agenttalk, data-catalog, querysource, abac]
docs:
  policy: required
  pages: [wiki/tools/data-catalog.md]
---

# Feature Specification: Agent-scoped QuerySource catalog associations

**Feature ID**: FEAT-1082
**Date**: 2026-12-23
**Status**: approved
**Author**: Codex
**Source**: [Reviewed proposal](../proposals/agenttalk-catalog-query-slugs.proposal.md)

## 1. Motivation & Business Requirements

A report host can discover the queries behind a KPI. Today its chat PATCH attaches them only to a session. An authorized editor needs to make those sources available in future sessions of one agent in one tenant.

### Goals

1. Accept the ordered strings returned by the report SDK, including authorized public definitions.
2. Persist an atomic, idempotent association and preserve the source’s classification and confinement.
3. Enforce the current reader’s permissions at use time, including in an existing session.

### Non-Goals

Removal, global publication, editing QuerySource definitions and an administrative UI are outside this release. Discovery remains a host operation separate from the authenticated write.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d6b30e1a43c88a8a44f5575a8285f5ce3c4cbd303f247d44034213c28c63756e evaluation_digest=sha256:fa4a0d380f1f31156636d31a14b8bcbf3ca99ff98bcb50e016f50ac3d5fc8b94 rules_version=1 status=pass -->

## 2. Architectural Design

### Public interface

`PATCH /api/v1/agents/{agent_id}/data-catalog/query-slugs` accepts JSON only. The route resolves the canonical agent ID and active tenant from authenticated server state. Require a single active member tenant compatible with the agent’s tenant pin. Missing membership or incompatible pin is a destination denial.

```json
{"query_slugs":["verizon_visits_analysis_html",{"slug":"visits","namespace":"public"}]}
```

The body and selector objects forbid extra fields. Accept 1–64 elements before deduplication. Strings are case-sensitive ASCII identifiers matching `[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}`. Never trim, case-fold or coerce source identity. The object requires both keys and accepts exactly `public` or `tenant`. Reject SQL, connection overrides, client-selected principals and security attributes at parsing. The first successful write above returns:

```json
{"added":["verizon_visits_analysis_html","visits"],"already_present":[]}
```

On retry, authorized existing sources move to `already_present`. Return 200 after commit, even if all already existed. Error envelope is `{"error":"<code>"}`. Keep denied source IDs, query text and evaluator details out of errors.

| HTTP | Code | Condition |
|---|---|---|
| 400 / 415 | invalid_request / unsupported_media_type | Malformed JSON or schema violation / wrong media type |
| 401 / 403 | authentication_required / forbidden | Missing session / unauthorized destination |
| 404 | source_unavailable | Zero attachable candidates, including denied, hidden and missing sources |
| 409 | ambiguous_namespace / dataset_name_conflict / catalog_not_configured / category_required / ambiguous_entry / invalid_dataset_name | Two attachable namespaces / target name in use / agent has no catalog / uncataloged definition needs a default / several eligible descriptors / no valid private name |
| 503 | catalog_unavailable | Required auth, definition repository, migration or storage unavailable |

### Resolution and authorization

1. Check `agent:catalog:write` on the canonical agent before probing sources or exposing configuration errors. Require a positive explicit policy match. No administrative, chat or configuration fallback.
2. Probe only the selected namespace or, for strings, both independently. Resolve the tenant selector against the active destination. For each candidate require current source visibility, program guard, `source:read` on `source:query_slug:<origin>:<slug>` and `source:catalog:attach` on `source:query_slug:<origin>:<slug>:to:<tenant>:<agent>`. Use the session subject and server-derived destination and origin. Encode each identifier as a single delimiter-safe resource component. Explicit selectors never fall back. Infrastructure failure is 503 even if another lookup succeeds.
3. Ship narrowly scoped rules for a dedicated editor group bound to the named destination and enumerated source identities. For example, a Verizon editor policy permits the agent write on `agent:verizon_analyst`, read on `source:query_slug:public:verizon_visits_analysis_html` and attach on that source suffixed with `:to:verizon:verizon_analyst`. Keep ordinary reader rules separately assignable. Tenant definitions use their canonical store ID. Test policies with the real loader, ensuring a different agent, tenant, group or origin cannot match. Enable deployment grants only for operator-confirmed identifiers.
4. Deduplicate after resolution and authorization. A retry traverses the same checks. For an eligible shared catalog entry, store its UUID. Multiple eligible entries for one canonical source return 409. Never choose by sort order or merge their filters. Existing but inaccessible, inactive or unconfineable catalog definitions cannot be reintroduced as private descriptors. Return the opaque source error.
5. For a QuerySource-only definition, use its exact slug as dataset name when it satisfies the catalog grammar, otherwise return 409. Build a minimal query-slug descriptor with the configured `data_catalog.default_category` and confidentiality INTERNAL. Require all applicable grant restrictions and reader clearance. For both namespaces require matching server-derived program ownership or a verified existing global template with enforced destination tenant filtering. A public definition with an unrelated program and no such template is unavailable. Revalidate at use, including forced filters supported by the actual query definition. Attaching never relaxes existing confinement.

### Persistence and visibility

Store one row in `navigator.agent_catalog_query_slugs` per destination tenant, canonical agent, origin kind, canonical origin store and case-sensitive slug (composite primary key, all parts non-null). Reserve a distinct public origin kind even if a tenant store is named public. Add unique `(tenant, agent_id, dataset_name)`. Each row has a generated association UUID, creation timestamp, editor ID, and exactly one of shared entry UUID (foreign key with cascading removal) or validated server-created JSONB descriptor. Store neither SQL nor credentials nor result rows. The descriptor’s execution tenant is null for public and the resolved store for tenant origins.

Validate the entire batch before insert. On one PostgreSQL connection, serialize competing batches for the same destination with a transaction-scoped lock. Recheck catalog identity, base name occupancy and shared-entry versions inside the transaction. Revalidate conflicting inserts by canonical identity. A collision with another source aborts the transaction; identical retries preserve input ordering. Use a consistent snapshot with bounded retry on serialization failure. On a later independent shared-catalog rename or collision, suppress the association until it can be resolved safely. Audit actor, destination, outcome, counts and request ID on success or failure.

On read, combine the base view with eligible associations scoped to the current agent and active tenant. Resolve shared references fresh with their original grants, classification, active state, permanent filters and template tenant keys. Private rows obey the same grant predicates. Preserve local name restrictions: adding an otherwise excluded name requires an authorized association to supplement precisely the target agent’s names allowlist for that identity only. All other predicates still intersect. Identity-bound name extension applies consistently at admission and replay. A shared descriptor already in the base view appears once. Never promote private names into the shared slug inventory or a shared snapshot.

After commit call local invalidation. Fetch association metadata fresh on each resolution in the initial implementation; this satisfies the remote visibility bound without cross-process signaling. The existing base catalog TTL (default 30 s) bounds discovery of base metadata. Source authorization, classification changes and confinement must be checked fresh before exposing associated data. A revocation drops the source and any loaded frame from the session’s usable view. If a reader has an independent base entitlement, evaluate it by the pre-existing base path.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: HTTP and source admission | R7 | `SlugCatalog.get`, verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207`. Does NOT Exist: destination-bound attach action (query: `rg -n 'source:catalog:attach' packages policies`). | AC1–4 | Strict request models, view, scoped policy rules and shared authorization check | ~185 |
| M2: Association persistence | R7 | `PgCatalogStore._connection`, verified: `packages/ai-parrot/src/parrot/datacatalog/pg.py:331`. Does NOT Exist: private relation (query: `rg -n 'agent_catalog_query_slugs' packages`). | AC1, AC4–6 | Migration/check, batch write and scoped read | ~135 |
| M3: Effective reader view | R7 | `DataCatalog.resolve`, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:451`. Does NOT Exist: association-aware materialization (query: `rg -n 'AgentCatalog' packages`). | AC2, AC5–6 | Scoped resolution, protected session replay and use-time checks | ~155 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 · deferred 0 · est. new LOC 475

#### Delegation-eligible modules

| Module | Eligible? | Decided contracts |
|---|---|---|
| M1 | Yes | Route, input bounds, status codes, action/resource tuples and namespace selection above. |
| M2 | Yes | Key, constraints, deletion behavior, transaction and retry outcomes above. |
| M3 | No | Requires tracing direct, lazy, cached and bulk frame consumers together to verify every read boundary. |

### Module 1: HTTP and source admission

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py`, `policies/agent_catalog.yaml`, `packages/ai-parrot-server/src/parrot/manager/manager.py`, `packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py`

The new server handler owns parsing and evaluation. Register it alongside AgentTalk in the manager. Keep shared business logic available to the server’s read path. Transport errors map to the table in §2. Interface skeleton:

```python
class AgentCatalogHandler(BaseView):
    """Authenticated agent-scoped catalog mutation."""
    async def patch(self) -> web.Response:
        """Authorize, resolve, atomically attach, and report ordered source identities."""

async def source_allowed(caller: CallerScope, origin: str, slug: str, *, agent_id: str, attach: bool) -> bool:
    """Check current source access and optionally attachment; raise on evaluator failure."""
```

Pass the application evaluator through a request-bound dependency to the checker. The checker must distinguish a policy denial from an unavailable evaluator.

### Module 2: Association persistence

- **Path**: `packages/ai-parrot/src/parrot/datacatalog/pg.py`, `packages/ai-parrot-server/src/parrot/server/migrations/providers.py`, `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.sql`, `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.check.sql`, `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py`

Extend the existing PgCatalogStore and migration provider. Use the same database identity as the target catalog. A store without this capability fails closed on write. Preserve existing base-only catalog reads on supported legacy stores. Interface skeleton (methods on PgCatalogStore):

```python
async def attach_query_slugs(self, tenant: str, agent_id: str, actor: str, entries: list[CatalogEntry]) -> tuple[list[str], list[str]]:
    """Commit validated entries atomically and return added and existing slugs in input order."""
async def list_query_slugs(self, tenant: str, agent_id: str) -> list[CatalogEntry]:
    """Resolve private descriptors and live shared references for one destination."""
```

For writes, entry_id present identifies a shared reference. For private descriptors the store assigns the association UUID. Canonical origin derives from source_tenant and validated metadata. Preserve reference/association provenance in returned entries.

### Module 3: Effective reader view

- **Path**: `packages/ai-parrot/src/parrot/datacatalog/catalog.py`, `packages/ai-parrot/src/parrot/datacatalog/models.py`, `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`, `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`

Add optional server-side default_category to CatalogGrant (configuration only, outside its match predicate). Keep ordinary resolve callers compatible. Scope association metadata to an explicit canonical destination and use a request-bound strict read callback so core never imports server handlers. Interface skeleton:

```python
async def resolve_for_agent(self, caller: CallerScope, agent_id: str, can_read: Callable[[CatalogEntry], Awaitable[bool]]) -> CatalogView:
    """Resolve base plus currently permitted scoped sources for the active tenant."""
```

Use the request’s canonical registry ID consistently for both writes and session reads. Preserve catalog_source_tenant, source provenance and effective tenant keys through CatalogView.datasources(). Bind a current-reader check to associated datasets in the session manager. Require fresh authorization before enumeration, materialization, repeated frame access and bulk exposure. Synchronous getters may omit guarded frames when fresh authorization cannot be obtained. Exclude these frames from public snapshots and session-only replay. Failure during reconciliation must not hand the caller a stale manager.
## 4. Test Specification

### Unit Tests

| Test | Module | Behaviors to pin |
|---|---|---|
| `test_request_admission` | M1 | Empty, excessive, malformed and extra fields. Mixed explicit and implicit selectors. Session, tenant membership and both PBAC gates. Missing dependency, timeout and missing explicit allow. Opaque hidden/missing responses with identical status and body. |
| `test_atomic_associations` | M2 | Exactly one eligible descriptor, multiple differently filtered definitions, deleted reference, inactive/hidden entry, invalid name, same-name/different-source and missing default category. Exercise CHECK and both uniqueness constraints. |
| `test_reader_revocation` | M3 | Reauthorize a warm session after revocation. Include a materialized frame, bulk listing, lazy load, pinned tenant, global template replay, changed forced filters, a different agent using allow_uncataloged and public snapshot reuse. |

### Integration Tests

Use the real aiohttp route with an authenticated fixture, a real policy evaluator loading narrowly scoped fixture rules, two agents and two tenant stores. Seed both namespaces with `visits` returning distinguishable rows. Submit the literal Verizon SDK-shaped body, open a fresh session and fetch the dataset by name. Verify origin, permanent filters and classification independently of HTTP status.

Run the persistence tests against a migrated ephemeral PostgreSQL database. Use separate connections and synchronized overlapping batches (including reverse order), inject failure before commit, reopen the store after a process restart and check physical row counts and response order. Advance a second worker’s clock beyond its configured TTL. Verify the ordered 001_baseline.sql and 002_agent_query_slugs.sql inventory in test_migration_set_baseline and preserve the original baseline checks. Test old database upgrade and repeated migration verification with the existing migration-set target identity. Preserve the existing chat PATCH and catalog CRUD regression suites.

### Validation Contract

tests:
- packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py
- packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py
- packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py
- packages/ai-parrot/tests/datacatalog/test_catalog.py
- packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py
- packages/ai-parrot-tools/tests/querysource/test_data_catalog_gate.py
markers: none

## 5. Acceptance Criteria

1. An authorized editor can submit the SDK array verbatim. Each canonical source occurs once in its response partition, in first-input order. After restart the target agent still resolves it.
2. Missing session returns 401. Chat/configuration permission alone returns 403. Agent without catalog returns 409. Missing evaluator returns 503. All leave storage unchanged.
3. Two eligible homonyms return 409. A selector consults exactly one namespace. Missing, inaccessible and unauthorized-to-attach sources share the opaque response, including retries. Public-source authorization is explicit.
4. Any rejected item, name collision or transaction failure leaves the entire batch unapplied. Concurrent retries yield one physical association.
5. The writer sees the committed association on its next resolution. A second worker sees it within the catalog TTL. The reader’s current permissions, grant, clearance and row filters determine every use. Revocation also applies to previously loaded frames.
6. Another tenant, another agent and the shared catalog’s administrative and uncataloged lookup paths retain their original visibility. Session-only PATCH behavior remains intact.

## 6. Codebase Contract

| Verified contract | Design consequence |
|---|---|
| `packages/ai-parrot-server/ui/src/lib/sdk/agenttalk-query-slugs.ts:41` exports `listQuerySlugs(source: Document \| string = document): string[]` | Host submits a list of strings. The extractor is tracked at the verified base. |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py:477` permits missing PBAC in the chat helper. `packages/ai-parrot/src/parrot/auth/dataplane_guard.py:193` permits absent context or auth imports. | Use the evaluator directly with a required context from `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29`. |
| `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207` resolves public with tenant=None and makes a separate tenant lookup. Line 238 applies the existing view/guard. | Use namespace-specific metadata lookup and strict permissions. A catalog-dependent allow decision alone cannot bootstrap a private descriptor. |
| `packages/ai-parrot/src/parrot/datacatalog/models.py:38` matches all grant predicates. Line 105 defines the validated descriptor. `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:16` defines the name grammar. | Preserve selection, secret exclusions, tenant pins and valid names. |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py:356` loads shared guard keys across tenants. Lines 483 and 778 select the view and inject forced filters during descriptor conversion. | Keep association metadata outside the shared inventory. Materialize through the same view semantics. |
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:743` resolves the catalog before session synchronization. Line 955 registers protected query sources. `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3968` binds source tenant. | Preserve origin on protected replay and reconcile already-open sessions. |

### Does NOT Exist

Search `rg -n 'AgentCatalog|source:catalog:attach|agent:catalog:write|catalog_default_category|agent_catalog_query_slugs' packages policies` found no scoped association API, store or policy action. The existing migration creates a shared table unique by tenant/name (`packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/001_baseline.sql:3`). The existing session and catalog hooks have different ownership and lifetime.

### Edit Sites

Verified against `122c8e546f`. CREATE rows are proposed paths.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)` | `packages/ai-parrot-server/src/parrot/manager/manager.py:2906` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | `view = await catalog.resolve(caller)` | `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:743` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `async def _load_query(self, name: str) -> pd.DataFrame:` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4291` | 1 |
| `packages/ai-parrot/src/parrot/datacatalog/pg.py` | MODIFY | `async def get(self, entry_id: str) -> CatalogEntry | None:` | `packages/ai-parrot/src/parrot/datacatalog/pg.py:401` | 1 |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | `async def resolve(self, caller: CallerScope) -> CatalogView:` | `packages/ai-parrot/src/parrot/datacatalog/catalog.py:451` | 1 |
| `packages/ai-parrot/src/parrot/datacatalog/models.py` | MODIFY | `def matches(self, entry: CatalogEntry) -> bool:` | `packages/ai-parrot/src/parrot/datacatalog/models.py:38` | 1 |
| `packages/ai-parrot-server/src/parrot/server/migrations/providers.py` | MODIFY | `def data_catalog_set() -> MigrationSet:` | `packages/ai-parrot-server/src/parrot/server/migrations/providers.py:36` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py` | MODIFY | `assert len(migrations) == 1` | `packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py:42` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py` | CREATE | — | — | — |
| `policies/agent_catalog.yaml` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.sql` | CREATE | — | — | — |
| `packages/ai-parrot-server/src/parrot/server/migrations/sql/data_catalog/002_agent_query_slugs.check.sql` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

Keep QuerySource metadata access lazy so an optional package failure cannot disable ordinary chat or catalog CRUD. Use the existing aiohttp, Pydantic, navigator-auth and asynchronous PostgreSQL stack. No additional distribution is required. Deploy and verify the additive schema before enabling editor grants. Test the real evaluator’s action matching, fail-closed behavior and the classification of an existing descriptor again at read time. Logs contain outcome codes and counts only alongside the server-derived actor and destination.

## Worktree Strategy

**Isolation**: per-spec. Use one feature worktree. M1 and M2 have distinct files and can implement their frozen contracts independently. M3 integrates the store read contract from M2 and the request-scoped read authorization from M1. M1 owns the new HTTP integration test file, M2 and M3 add their cases there after the fixture contracts are in place. The migration test owns its isolated PostgreSQL schema. The SDK prerequisite is already on dev.

## Consequences

<!-- decision-audit: input_digest=sha256:d6b30e1a43c88a8a44f5575a8285f5ce3c4cbd303f247d44034213c28c63756e evaluation_digest=sha256:fa4a0d380f1f31156636d31a14b8bcbf3ca99ff98bcb50e016f50ac3d5fc8b94 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/agenttalk-catalog-query-slugs.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: abac, agenttalk, data-catalog, querysource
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
      "abac",
      "agenttalk",
      "data-catalog",
      "querysource"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/agenttalk-catalog-query-slugs.spec.md"
    }
  ],
  "evaluation_digest": "sha256:fa4a0d380f1f31156636d31a14b8bcbf3ca99ff98bcb50e016f50ac3d5fc8b94",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:d6b30e1a43c88a8a44f5575a8285f5ce3c4cbd303f247d44034213c28c63756e",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Public origin scope — «aceptar namespace publico».
- [x] Two authorized namespaces return 409 and permit an explicit public/tenant retry.
- [x] An uncataloged definition needs a configured per-agent category and INTERNAL minimum clearance. An agent without data_catalog receives 409.
- [x] Invalid private dataset names, multiple eligible shared entries and foreign program ownership are handled by §2.
- [x] The SDK extractor and its test are tracked on the base branch.
- [ ] Deployment owner to verify the live verizon_analyst catalog, category, tenant, program confinement and editor group before enabling its policy. The checkout contains the widget fixture but no deployed agent definition.

## 9. Design Research Cross-Check

Skipped independent design research. The proposal frontmatter is in review; the skill requires accepted exploration for this step. The proposal’s thirteen findings and subsequent review supplied the initial code anchors.

## 10. Documentation

Update `wiki/tools/data-catalog.md` with the authenticated PATCH, namespace examples, atomic retries, operator configuration and grant examples, reader revocation, TTL and deployment verification. Documentation policy is required.

## Revision History

2026-12-23 — Initial draft for FEAT-1082.
