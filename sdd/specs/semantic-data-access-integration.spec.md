---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-semantic, ai-parrot-tools, ai-parrot-server]
tags: [semantic-layer, data-catalog, dataset-manager, querysource, agent-definition]
docs:
  policy: required
  pages: [wiki/tools/semantic-layer.md, wiki/tools/data-catalog.md]
e2e:
  policy: required
  scenario_ids: [semantic-catalog-access, semantic-catalog-revocation]
---

# Feature Specification: Semantic data access integration

**Feature ID**: FEAT-1049
**Date**: 2026-12-19
**Author**: Jesus Lara with Codex
**Status**: approved
**Target version**: next dev release

[Proposal](../proposals/semantic-data-access-integration.proposal.md) · [Research and decisions U1–U3](../state/FEAT-1047/synthesis.json). FEAT-1047 identifies the proposal research. The feature ledger assigned FEAT-1049 to this specification.

## 1. Motivation & Business Requirements

### Problem Statement

An agent needs revenue by region. Today a host can attach a semantic model in Python, but the declarative dataset loader cannot express that requirement. The semantic executor reaches a driver independently of the catalog SQL gate. Publishing a model must preserve every physical restriction even as policies change between discovery and reading a result.

### Goals

1. Let an agent declare a local alias, catalog reference and optional default query in its existing dataset configuration.
2. Require access to the publication and every physical table in the model graph for the current subject and tenant.
3. Discover only declared, authorized models and visible members. Apply the same checks to actual queries and saved queries.
4. Materialize governed results through DatasetManager and prevent stale or cross-subject reads, including in the REPL.
5. Preserve standalone, user-curated QuerySource entries, direct host registration and installations without semantic support.

### Non-Goals

No implicit model enumeration, delegated table grants, semantic execution of slugs, raw SQL capability, new crew schema, or migration of direct host registrations. No attempt to recall bytes already delivered to a caller.
Deferred: a model editor and separate registry service require a publishing workflow beyond this request.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:af7af79498250cfcd241eef83fa8e24d182f6c6ce5b48eb6e4e789642634c0df evaluation_digest=sha256:7d6c1c7669030d97a1847fbceae21ec562f94d00ec5640dfb83e43a8d30ae239 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

The catalog owns publication and physical access. The host owns the semantic toolkit, model files and connection mapping. The agent owns a list of requirements. The session owns resolved entries and frames. No publication grants table access or automatically becomes a dataset.

### Component Diagram

```text
datasets.yaml / inline → validated requirements → agent manager (no rows)
                                                      ↓ private operation
caller + permission context → fresh catalog view → declared publication ∩ all tables
                                                      ↓ manifest and roles
                          alias discovery ← bound semantic source → governed plan
                                                                      ↓ catalog SQL gate
                 private frame ← revalidate ← audited result ← verified connection
                      ↓ revalidate before access
              session tools and isolated REPL
```

### Data Models

Proposed agent file, also valid as inline manager parameters. The surrounding host supplies the catalog instance or the configuration supplies a grant. A missing effective catalog prevents activation.

```yaml
datasources:
  - kind: semantic
    name: regional_sales
    catalog_ref: sales_analytics
    default_query:
      metrics: [revenue]
      dimensions: [region]
```

Trusted publication payload inside an existing catalog entry named `sales_analytics` for tenant `eu` (illustrative IDs). The key in `tables` is the exact physical name in the loaded graph. Values are stable catalog entry IDs. The publication's enclosing entry supplies ownership, classification, active state and version.

```yaml
kind: semantic_model
model: orders
tables:
  analytics.orders: "08d6b7ff-7300-4561-a51e-f2875b73f101"
```

### Integration Points

| Boundary | Invariant |
|---|---|
| Host → manager | Bind a trusted toolkit and a mapping from semantic connection names to catalog environment names using the Python-only setter before session creation. Never load a model path, driver or credentials from the agent. |
| Configuration → agent | Validate structure at load. Keep only requirements on the shared manager. Resolve with the live caller even when snapshot caching is disabled. |
| Catalog → semantic layer | Match a single exposed publication name in the active tenant or global scope. Restrict its view to the mapped table entries, preserving hidden shared-table guard keys. No unrestricted retry. |
| Semantic layer → driver | Apply both policy systems before dispatch. Preserve returned SQL, verify final plan and bind the actual connection. |
| Result → session | Enforce fresh authorization and revision equality before publishing or reading rows. Protect aliases and derived REPL state together. |

### New Public Interfaces

Host-only binding and publication validation, typed agent requirements and one alias-scoped discovery tool. Existing fetch parameters remain unchanged. The signatures in §3 are binding.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 Declarations | R7 | DatasourceSpec, verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118`. Gap N1, search `SemanticRequirement` | Goal 1, AC1 | Two separate typed inputs | 55 |
| M2 Catalog | R7 | resolve, verified: `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450`. Gap N2, search `resolve_semantic_binding` | Goal 2, AC2 | Fresh narrow view and dependency validation | 115 |
| M3 Manager | R7 | load_catalog, verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167`. Gap N3, search `describe_semantic_dataset` | Goals 1, 3, AC3 | Bind and discover declared aliases | 145 |
| M4 Execution | R7 | Executor, verified: `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:52`. Gap N4, search `authorize_semantic_plan` | Goals 2, 4, AC4 | Authorization at dispatch and result boundaries | 130 |
| M5 Isolation | R7 | _catalog_snapshot_operation, verified: `packages/ai-parrot/src/parrot/bots/data.py:938`. Gap N5, search `invalidate_semantic_frames` | Goal 4, AC5 | Private scope and invalidation | 110 |
| M6 Verification and docs | R7 | DuckDB fixture test, verified: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83`. Gap N6, search `test_semantic_catalog_access` | Goal 5, AC6–7 | Integrated regressions and two page updates | 0 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 6 · deferred 1 · est. new LOC 555

Counts cover incremental production logic. All six modules extend existing files. The repository has the component parts, but none enforces the combined contract. Standard containers, model validation and installed query compilers cannot establish application-specific entitlements. No extra dependency or service is required.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Strict models, separate unions and rejection matrix below | — |
| M2 | no | Fresh catalog intersection | Tenant and physical identity checks require review |
| M3 | no | Host setter and alias-scoped tool | Tool exposure crosses a trust boundary |
| M4 | no | Final dispatch check | SQL and credential equivalence need review |
| M5 | no | Private read scope | Concurrency and worker teardown need review |
| M6 | yes | Fixed test names, scenarios, fixtures and wiki pages | — |

### Module 1: Separate declarations and publications

- **Path**: packages/ai-parrot/src/parrot/tools/dataset_manager/config.py, packages/ai-parrot/src/parrot/datacatalog/models.py
- **Depends on**: none
- **Responsibility**: Keep the physical datasource union unchanged. Extend only the top-level manager datasource list with the requirement and only the catalog payload union with the publication. Preserve the existing import order around the catalog grant. Neither semantic shape belongs in contexts. Reject extras, empty or duplicate names, invalid identifiers, nested publications, inline secrets, source tenant, tenant key and connection overrides on publications. Retain the catalog secret scan. Reuse the catalog name grammar for aliases and references. Reject empty dependency maps and duplicate physical identities after driver normalization.
- **Interface Skeleton**:

```python
class SemanticRequirement(BaseModel):  # verified: packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118
    """Agent request. Forbid extras and unsupported query keys. Raise ValueError on malformed input."""
    kind: Literal["semantic"]
    name: str
    catalog_ref: str
    default_query: dict[str, Any] | None = None

class SemanticPublication(BaseModel):  # verified: packages/ai-parrot/src/parrot/datacatalog/models.py:73
    """Trusted payload. Validate a nonempty exact table-to-entry mapping or raise ValueError."""
    kind: Literal["semantic_model"]
    model: str
    tables: dict[str, str]
```

Validate default keys against the existing semantic query fields when attaching the optional package. Forbid model overrides and SQL, including in runtime conditions. Validate types, member references and saved-query conflicts before exposing a default. Explicit conditions replace defaults and can never remove mandatory restrictions.

### Module 2: Catalog resolution

- **Path**: packages/ai-parrot/src/parrot/datacatalog/catalog.py
- **Depends on**: M1
- **Responsibility**: Share the existing tenant, grant, shadow and clearance algorithm. Add an uncached read mode for semantic checks that bypasses shared row and guard caches, including in-flight cache joins. Keep ordinary resolution unchanged. Omit publications in ordinary datasource conversion before looking up credentials. A trusted host validates the full graph against the publication before saving it, and repeats validation at every binding to cover imports or stale records.
- **Interface Skeleton**:

```python
# DataCatalog, verified: packages/ai-parrot/src/parrot/datacatalog/catalog.py:450
async def resolve_semantic_binding(self, caller: CallerScope, catalog_ref: str) -> tuple[ResolvedEntry, CatalogView]:
    """Return one publication and only its mapped tables. Raise CatalogAccessDenied on incomplete or ambiguous scope."""
```

Require an authenticated matching permission context. If multiple tenants are available, require an active tenant or a compatible fixed grant. Deny a conflicting pin. Resolve global shadowing before matching. Require every ID once in that same view, active, visible, kind table, same effective tenant or eligible global, same canonical driver and connection. Preserve guard keys from outside the visible subset. Deny duplicate SQL identities, unrepresentable column restrictions, permanent filters without enforced equivalents, unqualified ambiguity and missing connection identity. A failed store read yields no authorization. Never serialize the narrowed view to the agent.

### Module 3: Registration and discovery

- **Path**: packages/ai-parrot/src/parrot/interfaces/tools.py, packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
- **Depends on**: M1, M2
- **Responsibility**: Partition validated requests before physical replay and before comparing requested names with replayed names. Handle Python, file and inline inputs consistently. Keep requirement aliases reserved, independent of successful physical replay. Detect conflicts with configured, catalog, user and protected names before writing. Never overwrite an existing entry. Keep the optional package behind a lazy import and the host setter in the unconditional tool exclusion list.
- **Interface Skeleton**:

```python
# DatasetManager, verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167
def set_semantic_toolkit(self, toolkit: Any, *, connections: dict[str, str]) -> None:
    """Bind host dependencies only. Reject invalid mappings and invalidate prior bindings on replacement."""

async def describe_semantic_dataset(self, name: str) -> dict[str, Any]:
    """Describe a freshly authorized alias. Return the same unavailable error for hidden and unknown names."""

async def _bind_semantic_datasets(self, caller: CallerScope) -> list[str]:
    """Register declared, authorized sources privately. Drop revoked entries and isolate failures by alias."""
```

Use the existing semantic registration path with a private bound source, retaining protected status. No unbound registration window. Copy host references and immutable requirements into private managers. Missing optional support reports `semantic_unavailable` for the affected capability while unrelated sources continue. Invalid configuration reports `invalid_semantic_requirement` with a safe location. No user-controlled provenance. Neither plain publication replay nor an unrestricted semantic toolkit may provide a second discovery path on the agent.

Discovery returns only `name`, `metrics`, `dimensions`, `time_dimensions` and `saved_queries` as alias and sorted visible names. Check manifest and roles before describing members. Expand each saved query and check all uses including filters and ordering. Use the same intersection for summaries, schema, search and suggestions. Suppress inaccessible aliases from listings. Unknown or denied direct calls yield `{"success": false, "error": "dataset_unavailable"}`. Invalid authorized query structure yields `invalid_semantic_query` without hidden names or raw exceptions.

### Module 4: Bound semantic execution

- **Path**: packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py, packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py, packages/ai-parrot-semantic/src/parrot/semantic/execution.py
- **Depends on**: M2
- **Responsibility**: Carry an explicit, immutable, request-local binding from source through the governed pipeline. The existing host-only path has no binding. Bound requests cannot clear it, supply their own connection, fall back to trusted infrastructure, or retain an unguarded result handle.
- **Interface Skeleton**:

```python
# Host-only helper in dataset_source.py, verified: packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:26
def validate_publication(toolkit: SemanticLayerToolkit, publication: SemanticPublication) -> None:
    """Check exact model graph coverage. Raise ValueError for missing, extra or ambiguous physical names."""

class SemanticBinding(BaseModel):
    """Frozen internal authority. Store no credentials. Resolve the live caller on every operation."""
    catalog: DataCatalog
    catalog_ref: str
    revision: str
    connection_env: str

    async def authorize_semantic_plan(self, plan: GovernedQuery) -> GovernedQuery:
        """Check current scope, revision and physical SQL. Deny unsafe plans with CatalogAccessDenied."""

# SemanticLayerToolkit, verified: packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:293
async def _run_governed(self, query: SemanticQuery, *, execute: bool, binding: SemanticBinding | None = None) -> SemanticQueryResult | dict:
    """Validate members and audit final SQL. Bound queries recheck access and suppress retained handles."""

# Executor, verified: packages/ai-parrot-semantic/src/parrot/semantic/execution.py:52
async def run_with_columns(self, governed: GovernedQuery, *, connection: str, binding: SemanticBinding | None = None) -> tuple[list[dict], int, bool, int, list[str]]:
    """Dispatch only the checked SQL and matching credentials. On mismatch deny before any driver call."""
```

Keep binding imports type-only in the toolkit and executor to avoid the source → toolkit → executor cycle. Allow the catalog instance only as a trusted arbitrary type on this internal model. Never include it in wire schemas. Validate the graph at host publication, registration and after reload. Derive physical names from the loader schema including related models. Reject any mapping mismatch, even for an unused join. Validate default and actual queries separately after expansion. Authorize the manifest, check every member, compile and run semantic PBAC, RLS, masking and limits on each call. Cache only the pre-governance compilation.

**SQL contract.** Authorize the governed SQL through the narrowed catalog view with the exact driver, dialect and environment name. Require matching physical lineage and reject extra relations. For an isolated table with no pending tenant constraint, allow already governed projections, aggregates and joins accepted by both guards. For shared tables requiring catalog predicates, accept only shapes supported by the existing safe template check. Deny aggregation, nesting and joins that require post-result filtering. Never retry by removing filters. Use the returned SQL in a copy of the immutable plan. Check that the only rewrite is the required catalog restriction, with unchanged physical resources, projection, masks and limits. If this cannot be established, deny. Immediately before execution repeat the check on the original governed plan and require identical authorized SQL. Avoid double injection. Audit the final SQL in restricted storage and expose only the existing safe result metadata. Audit denials without credentials or hidden member names.

**Connection contract.** Require the host's model connection mapping to equal every mapped table's nonempty connection environment name. At dispatch, resolve its value once server-side and use exactly that target. For DuckDB use the catalog file path with read-only mode and reject memory targets. Other drivers must support an unambiguous catalog DSN with no overriding defaults. Deny unsupported or conflicting targets. Never use a second environment lookup to pick the dispatched target. Rotate the binding on connection changes. Keep only a process-private comparison token in memory.

### Module 5: Read isolation and revocation

- **Path**: packages/ai-parrot/src/parrot/bots/data.py, packages/ai-parrot/src/parrot/tools/pythonpandas.py, packages/ai-parrot-server/src/parrot/handlers/user_objects.py. Manager hooks belong in packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py after M3.
- **Depends on**: M3, M4
- **Responsibility**: Reconcile after ordinary session catalog synchronization and in direct mirror operations, independently of snapshot policy. Share no bound entry or frame across callers. Recheck before publication, every row-bearing read and every worker operation.
- **Interface Skeleton**:

```python
# DatasetManager, verified: packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167
async def _revalidate_semantic_frames(self) -> bool:
    """Check live access and revisions. Evict on any failure. Return whether the worker must be reset."""

def _invalidate_semantic_frames(self, names: set[str]) -> None:
    """Clear affected rows, summaries, pending writes and derived state without deleting unrelated entries."""

# PandasAgent, verified: packages/ai-parrot/src/parrot/bots/data.py:938
async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:
    """Bind private entries even without snapshots. Release redirects and pins on cancellation or denial."""

# PythonPandasTool, verified: packages/ai-parrot/src/parrot/tools/pythonpandas.py:990
async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:
    """Revalidate before seeding and after execution. Reset stale workers and suppress stale output."""
```

Use the server's existing per-session manager, copying requirements and host references before binding. For direct calls create a private mirror and worker clone even when the snapshot fast path is off. Apply the same pre/post checks to redirected tools. Reuse ordinary snapshot adoption only for eligible physical sources.

**Revision and lifetime.** Combine trusted subject digest, effective tenant and roles, current publication ID/version, sorted table IDs/versions and enforced constraints, connection identity, model/policy digests and compiler version. Track the canonical expanded query separately per materialization. Check fresh policy rights including PBAC at every boundary, even when digests match. Reject missing or disagreeing contexts. Keep a monotonic per-alias generation in the private manager. Capture it before dispatch and compare after all awaits immediately before installing or returning results. Increment on replacement, invalidation and new fetch. Never let a slower fetch overwrite a newer one. Serialize shared-session worker use and release the lock in all exit paths.

**Derived data.** A synchronous accessor cannot establish fresh authorization. Omit bound frames outside a freshly validated private read scope. Invalidate scopes on exit and generation change. Never place bound results in shared caches, snapshots, persisted REPL history, exports or unguarded derived datasets. Mark the worker dirty when any such frame enters it. On invalidation remove host locals and derived outputs, reset the whole affected worker before reuse, and reseed only reauthorized inputs. Drop rather than reuse a worker whose reset fails. Discard output when revocation races execution. Never reset a different subject's worker. Ordinary data remains available through its own access checks. The guarantee begins at the next authorization boundary and excludes bytes already delivered.

### Module 6: Regression coverage and adoption guide

- **Path**: packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py, packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py, wiki/tools/data-catalog.md, wiki/tools/semantic-layer.md
- **Depends on**: M5
- **Responsibility**: Extend existing tests and both wiki pages. Keep the public test nodes below stable for the required E2E plan.
- **Interface Skeleton**:

```python
# Proposed pytest nodes, verified fixture site: packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83
async def test_semantic_catalog_access(models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise declaration through materialization, including a denied dependency and slug isolation."""

async def test_semantic_catalog_revocation(models_dir: Path, duckdb_warehouse: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Race revocation against fetch and worker reads. Assert no stale output or cross-subject eviction."""
```

## 4. Test Specification

### Unit Tests

| Module | Cases | Expected outcome |
|---|---|---|
| M1 | File and inline alias, invalid extra keys, empty map, duplicate alias, semantic context, publication as agent input, cyclic mapping | Only well-formed inputs in the intended scope pass. Fresh-process imports still work without the optional distribution. |
| M2 | Shadowing, missing dependency, grant pin conflict, wrong tenant, ambiguous physical name, mixed connection, catalog outage and warm cache | Fail closed before execution. Hidden global restrictions survive narrowing. |
| M3 | Protected collision, undeclared model, hidden saved query member, unauthorized sort/filter, optional package absent | No overwrite or name leak. Config and runtime errors match §3. |
| M4 | Model swap, SQL override, target mismatch, hidden join, changed final plan, masked and truncated result | No denied SQL reaches the driver. Executed SQL matches restricted audit. |
| M5 | Stale synchronous access, simultaneous users, cancellation, delayed first query, worker reset failure | No stale frames, stale responses, cross-session effects or stuck locks. |
| M6 | Mixed catalog fixture with a curated slug and a model plus invalid slug dependency | Slug retains forced tenant filters and remains outside semantic discovery. |

### Integration Tests

Run the same declaration through inline and file setup, direct and server sessions, snapshot caching on and off. Validate ordinary host registration alongside declared aliases. Exercise revocation by grant, user, clearance, table version, model reload and policy change under an unchanged alias. Include disappearance and restoration of a dependency. Count driver calls and check sanitized errors. Run core-only tests without importing the optional package at collection time.

### Validation Contract

tests:
- packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py
- packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py
- packages/ai-parrot-semantic/tests/test_dataset_source.py
- packages/ai-parrot-semantic/tests/test_catalog.py
markers: none

### Test Data / Fixtures

Use temporary DuckDB files, deterministic test permissions, in-memory catalog rows, a real semantic model graph and two subjects. Use a controlled async barrier for revocation between query and publication. Use a recording worker double for reset failures and a real isolated worker for alias-copy invalidation. No live credentials, external LLM or network.

### E2E Scenarios

- **Policy**: required
- **Required deterministic scenarios** (proposed pytest nodes to implement in M6)
  - `semantic-catalog-access` → `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py::test_semantic_catalog_access`. Fetch revenue by region on an isolated table. Assert the exact authorized subset, masking, audit ID, truncation and zero calls for a denied join or shared-table aggregate.
  - `semantic-catalog-revocation` → `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py::test_semantic_catalog_revocation`. Copy a frame into a second worker variable, revoke during refresh, then assert no output from either variable and unchanged access for the second subject.
- Live and exploratory scenarios are outside this gate.

## 5. Acceptance Criteria

- [ ] AC1. Both configuration paths produce identical validated requirements without reading data at startup. Invalid inputs in M1 are rejected.
- [ ] AC2. A publication and all mapped physical tables must be visible to the same caller and match the actual graph, driver and target. Missing or conflicting grants yield zero driver calls.
- [ ] AC3. Only declared, visible aliases and authorized members appear on any discovery surface. Hidden aliases and unknown names are indistinguishable.
- [ ] AC4. Governed queries preserve tenant predicates, PBAC, RLS, masks, limits and audit provenance, including on saved queries. Unsafe shapes fail before execution.
- [ ] AC5. After revocation, every subsequent read boundary rejects stale results, including delayed writes, REPL copies and direct calls with caching disabled.
- [ ] AC6. Existing programmatic sources and curated slugs retain their contracts. Slugs cannot satisfy model dependencies. Core imports work without the satellite.
- [ ] AC7. Both deterministic scenarios pass, the validation contract is green and both wiki pages document publication, denial and rollback.

## 6. Codebase Contract

Verified against: `18eac0db1b1538c80f385b736bdb89e2f4c87519` on dev. Line numbers refer to that revision. Recheck anchors at task decomposition.

### Verified Imports

The following direct imports succeeded together in the workspace environment. Keep satellite imports lazy in core. New names in §3 are proposed contracts.

```python
from parrot.tools.dataset_manager.config import DatasetManagerConfig, DatasourceSpec
from parrot.datacatalog.models import CatalogEntry, CatalogAccessDenied, ResolvedEntry
from parrot.datacatalog.catalog import DataCatalog, CatalogView
from parrot.datacatalog.caller import CallerScope
from parrot.tools.dataset_manager.tool import DatasetManager
from parrot.semantic.dataset_source import SemanticDataSource
from parrot.semantic.toolkit import SemanticLayerToolkit
from parrot.semantic.models import GovernedQuery, SemanticQuery, SemanticQueryResult
from parrot.semantic.execution import Executor
from parrot.semantic.loader import LoadedModel
```

### Existing Class Signatures

| Verified at | Owner | Current declaration |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:137` | module | `class DatasetManagerConfig(BaseModel):` |
| `packages/ai-parrot/src/parrot/datacatalog/models.py:73` | module | `class CatalogEntry(BaseModel):` |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450` | DataCatalog | `async def resolve(self, caller: CallerScope) -> CatalogView:` |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py:602` | CatalogView | `def authorize_sql( self, sql: str, *, driver: str, dialect: str, connection_env: str \| None, ) -> str:` |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py:651` | CatalogView | `def datasources(self) -> list[BaseModel]:` |
| `packages/ai-parrot/src/parrot/interfaces/tools.py:526` | ToolInterface | `async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:` |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2112` | DatasetManager | `def add_semantic( self, name: str, *, model: str, toolkit: Optional[Any] = None, models_dir: Optional[Union[str, Path]] = None, dialect: Optional[str] = None, default_query: Optional[Dict[str, Any]] = None, description: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None, is_active: bool = True, usage_guidance: Optional[Dict[str, List[str]]] = None, **toolkit_kwargs: Any, ) -> str:` |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167` | DatasetManager | `async def load_catalog(self, caller: CallerScope \| None = None) -> list[str]:` |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4646` | DatasetManager | `async def fetch_dataset( self, name: str, sql: Optional[str] = None, conditions: Optional[Dict[str, Any]] = None, force_refresh: bool = False, ) -> Dict[str, Any]:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:29` | SemanticDataSource | `def __init__(self, *, name: str, toolkit: SemanticLayerToolkit, model: str, default_query: dict[str, Any] \| None = None, description: str \| None = None, routing_meta: dict \| None = None) -> None:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:105` | SemanticDataSource | `async def fetch(self, **params: Any) -> pd.DataFrame:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:293` | SemanticLayerToolkit | `async def _run_governed(self, query: SemanticQuery, *, execute: bool) -> SemanticQueryResult \| dict:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:60` | Executor | `async def run_with_columns( self, governed: GovernedQuery, *, connection: str ) -> tuple[list[dict], int, bool, int, list[str]]:` |
| `packages/ai-parrot/src/parrot/bots/data.py:938` | PandasAgent | `async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:` |
| `packages/ai-parrot/src/parrot/tools/pythonpandas.py:990` | PythonPandasTool | `async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:` |
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:700` | UserObjectsHandler | `async def _configure_catalog_dataset_manager( self, request_session: Any, agent: "PandasAgent", agent_name: Optional[str], context: Optional[str], catalog: DataCatalog, *, request: Optional[Any] = None, scope: Optional[RequestScope] = None, permission_context: Optional[Any] = None, ) -> DatasetManager:` |
| `packages/ai-parrot/src/parrot/datacatalog/caller.py:64` | CallerScope | `def effective_tenants(self, grant_tenant: str \| None = None) -> frozenset[str]:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/catalog.py:26` | RoleCatalog | `def visible_members(self, model: str, roles: frozenset[str], *, authorized: bool) -> list[ModelMember]:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/catalog.py:50` | RoleCatalog | `def check_query_rights(self, query: SemanticQuery, roles: frozenset[str]) -> None:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/catalog.py:75` | RoleCatalog | `def expand_saved_query(self, query: SemanticQuery) -> SemanticQuery:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/pipeline.py:152` | GovernancePipeline | `async def govern( self, sql: str, *, model: LoadedModel, ctx: PermissionContext \| None, roles: frozenset[str], ) -> GovernedQuery:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/governance/pbac.py:43` | PbacGate | `async def authorize_manifest(self, ctx: PermissionContext \| None, model: LoadedModel) -> PhysicalResources:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/models.py:135` | SemanticQuery | `def canonical_json(self) -> str:` |
| `packages/ai-parrot-semantic/src/parrot/semantic/models.py:202` | module | `class GovernedQuery(BaseModel, frozen=True):` |
| `packages/ai-parrot-semantic/src/parrot/semantic/loader.py:54` | module | `class LoadedModel(BaseModel):` |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py:151` | module | `def load_agent_datasets_file(assets_dir: Path) -> DatasetManagerConfig \| None:` |
| `packages/ai-parrot/src/parrot/tools/databasequery/toolkit.py:301` | DatabaseQueryToolkit | `def _resolve_connection_credentials(self, connection_env: str \| None) -> dict[str, Any] \| None:` |
| `packages/ai-parrot/src/parrot/tools/databasequery/sources/duckdb.py:72` | DuckDBSource | `def _database(credentials: dict[str, Any]) -> str:` |

### Integration Points

- `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:146` and `packages/ai-parrot/src/parrot/datacatalog/models.py:86` share a physical descriptor union. The agent-side adapter at `packages/ai-parrot/src/parrot/interfaces/tools.py:623` must see only physical descriptors after partitioning. The catalog SQL check at `packages/ai-parrot/src/parrot/datacatalog/catalog.py:602` returns rewritten SQL. Its single-table constraint is documented at `packages/ai-parrot/src/parrot/datacatalog/catalog.py:120`.
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:355` loads guard keys and `packages/ai-parrot/src/parrot/datacatalog/catalog.py:403` caches rows. Bypass both caches for semantic checks. `packages/ai-parrot/src/parrot/datacatalog/pg.py:129` revalidates the JSON payload. Upgrade readers before publishing a new kind.
- `packages/ai-parrot-semantic/src/parrot/semantic/loader.py:118` builds the physical table set. `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:210` swaps model snapshots on reload. `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:76` resolves credentials before the direct query at line 79. Bound execution must use the authorized target.
- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:829` excludes host methods. `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:350` guards by subject, which alone cannot detect grant changes. `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:785` compares descriptor fingerprints. `packages/ai-parrot/src/parrot/bots/data.py:947` can skip mirror setup without snapshots. `packages/ai-parrot/src/parrot/tools/pythonpandas.py:210` resets the worker and seed state.
- `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:317` authorizes curated slugs independently. `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py:911` checks filterability. Keep both paths unchanged.

### Does NOT Exist (Anti-Hallucination)

These searches returned no matches at the verified revision. Each names the missing composition, not a missing package.

| Gap | Verified empty search | Contract to add |
|---|---|---|
| N1 | `rg -n 'SemanticRequirement' packages -g '*.py'` and `rg -n 'SemanticPublication' packages -g '*.py'` | Distinct publication and request types |
| N2 | `rg -n 'resolve_semantic_binding' packages -g '*.py'` | Full visible dependency intersection |
| N3 | `rg -n 'describe_semantic_dataset' packages -g '*.py'` | Caller-filtered discovery by alias |
| N4 | `rg -n 'authorize_semantic_plan' packages -g '*.py'` | Catalog-enforced semantic dispatch |
| N5 | `rg -n 'invalidate_semantic_frames' packages -g '*.py'` | Revision-aware eviction across worker and manager |
| N6 | `rg -n 'test_semantic_catalog_access' packages -g '*.py'` and `rg -n 'test_semantic_catalog_revocation' packages -g '*.py'` | Combined deterministic scenarios |

### Edit Sites (Blueprint Anchors)

Verified against: `18eac0db1b`. Occurrences use fixed-string grep counts. M3 and M5 edit the manager sequentially.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` | MODIFY | `DatasourceSpec = Annotated[` | `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:118` | 1 |
| `packages/ai-parrot/src/parrot/datacatalog/models.py` | MODIFY | `class CatalogEntry(BaseModel):` | `packages/ai-parrot/src/parrot/datacatalog/models.py:73` | 1 |
| `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | MODIFY | `    async def resolve(self, caller: CallerScope) -> CatalogView:` | `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450` | 1 |
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | `    async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:` | `packages/ai-parrot/src/parrot/interfaces/tools.py:526` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    async def load_catalog(self, caller: CallerScope \| None = None) -> list[str]:` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:3167` | 1 |
| `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py` | MODIFY | `class SemanticDataSource(DataSource):` | `packages/ai-parrot-semantic/src/parrot/semantic/dataset_source.py:26` | 1 |
| `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` | MODIFY | `    async def _run_governed(self, query: SemanticQuery, *, execute: bool) -> SemanticQueryResult \| dict:` | `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py:293` | 1 |
| `packages/ai-parrot-semantic/src/parrot/semantic/execution.py` | MODIFY | `class Executor:` | `packages/ai-parrot-semantic/src/parrot/semantic/execution.py:52` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `    async def _catalog_snapshot_operation(self) -> AsyncIterator[None]:` | `packages/ai-parrot/src/parrot/bots/data.py:938` | 1 |
| `packages/ai-parrot/src/parrot/tools/pythonpandas.py` | MODIFY | `    async def _execute(self, code: str, debug: bool = False, **kwargs) -> Any:` | `packages/ai-parrot/src/parrot/tools/pythonpandas.py:990` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | `    async def _configure_catalog_dataset_manager(` | `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:700` | 1 |
| `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py` | MODIFY | `async def test_e2e_semantic_dataset_fetch(models_dir: Path, duckdb_warehouse: Path, monkeypatch) -> None:` | `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83` | 1 |
| `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py` | MODIFY | `async def test_load_catalog_registers_view(monkeypatch: pytest.MonkeyPatch) -> None:` | `packages/ai-parrot/tests/datacatalog/test_dataset_manager_catalog.py:152` | 1 |
| `wiki/tools/data-catalog.md` | MODIFY | `# Data Catalog` | `wiki/tools/data-catalog.md:6` | 1 |
| `wiki/tools/semantic-layer.md` | MODIFY | `# Governed semantic layer` | `wiki/tools/semantic-layer.md:1` | 1 |

## 7. Implementation Notes & Constraints

### Worktree Strategy

Isolation: per-spec. One worktree for the feature. Six modules, six dependency edges (M1 → M2, M2 → M3, M2 → M4, M3 → M5, M4 → M5, M5 → M6). M3 and M5 require exclusive edits to the manager. M3 and M4 can proceed independently against M2's contract. Keep a single owner for final integration.

### Patterns to Follow

Use strict Pydantic v2 validation, async catalog I/O and scoped context managers. Keep model reload and connection resolution host-controlled. New host helpers are excluded from tool generation. Extend the existing source using a private binding attribute assigned before registration. Pass the binding explicitly to the toolkit and executor. The unbound path retains its existing call signatures for plugin compatibility.

### Known Risks / Gotchas

An old reader can reject the new payload. Deploy compatible readers first, then one publication in an isolated tenant, then its agent reference. Compare the direct-host baseline and bound results including restricted audit records. On rollback remove the reference, deactivate and remove the publication before downgrading readers, drain in-flight calls and evict private session state. Never substitute ungoverned registration after denial. Resetting a worker can discard unrelated derived variables in that session. Document this tradeoff.

### External Dependencies

No new package or service. The existing semantic distribution stays optional for ordinary agents and is required for activation of declared semantic datasets. No database schema change is proposed.

### Known Shortcuts

None. Do not mark the feature complete with simulated driver authorization alone.

## Decisions

```yaml
schema_version: 1
document_id: semantic-data-access-integration
entries:
  - id: explicit-semantic-access
    statement: "Agent discovery and execution require a declared alias, an authorized publication and grants on every underlying table."
    relation: requires
    about: [tools, bots]
    targets: ["file:packages/ai-parrot/src/parrot/datacatalog/catalog.py", "file:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py", "file:packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py"]
    contradicts: []
    supersedes: []
    rationale: "U1 and U3 prevent publication from widening physical or agent scope."
    rejected_alternatives: ["Implicit discovery", "Model-only delegation"]
  - id: curated-slug-boundary
    statement: "Semantic publications must reject QuerySource slugs as physical dependencies."
    relation: requires
    about: [tools]
    targets: ["file:packages/ai-parrot/src/parrot/datacatalog/models.py", "file:packages/ai-parrot/src/parrot/datacatalog/catalog.py"]
    contradicts: []
    supersedes: []
    rationale: "U2 preserves independent curation and tenant filters."
    rejected_alternatives: ["Reinterpreting a curated query as a semantic table"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:af7af79498250cfcd241eef83fa8e24d182f6c6ce5b48eb6e4e789642634c0df evaluation_digest=sha256:7d6c1c7669030d97a1847fbceae21ec562f94d00ec5640dfb83e43a8d30ae239 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: agent-definition, data-catalog, dataset-manager, querysource, semantic-layer
- Targets resolved: 4/4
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
    "targets_resolved": 4,
    "targets_total": 4,
    "unmapped_tags": [
      "agent-definition",
      "data-catalog",
      "dataset-manager",
      "querysource",
      "semantic-layer"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:7d6c1c7669030d97a1847fbceae21ec562f94d00ec5640dfb83e43a8d30ae239",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:af7af79498250cfcd241eef83fa8e24d182f6c6ce5b48eb6e4e789642634c0df",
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
    "structural_revision": "sha256:8ca74202cc434c51aeb03cd3c5cc8d08ed9b5409d66a120d71d84686d76c4e22",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **U1** Should a published model require direct visibility of every underlying table? Require authorization for the published model and every underlying physical table. Publication alone cannot delegate table access.
- [x] **U2** Which QuerySource behavior belongs in the first release? QuerySource queries are curated by users and already cataloged. Keep their existing access path independent and reject slugs as semantic dependencies.
- [x] **U3** Which models should an agent discover? Discover only models explicitly declared by the agent and authorized for the current caller.

No unresolved product questions. SQL shape handling and worker invalidation are specified in M4 and M5.

## 9. Design Research Cross-Check

Status: skipped. The proposal frontmatter is `review`, so the independent design research step requiring an accepted exploration document did not run. No intake interview was needed. Prior proposal findings were rechecked against the current source.

## 10. Documentation

- **Policy**: required
- **Pages**
  - `wiki/tools/semantic-layer.md` — update with the agent example, host setup, member discovery, default replacement, supported SQL shapes and error behavior.
  - `wiki/tools/data-catalog.md` — update with publishing, dependency validation, QuerySource separation, session invalidation, deployment and rollback.
- **API modules** for docstring review: `parrot.tools.dataset_manager.tool`, `parrot.datacatalog.catalog`, `parrot.semantic.dataset_source`.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | Jesus Lara with Codex | Initial review draft from the approved proposal decisions. |
