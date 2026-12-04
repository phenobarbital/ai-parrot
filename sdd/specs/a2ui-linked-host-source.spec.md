---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [a2ui, linked-surfaces, data-sources, renderer]
e2e:
  policy: none
  reason: A new descriptor kind in the linked-sources contract, its validation, a refusal in the Python lanes and one fetch branch in the bundled renderer; covered by deterministic pytest and vitest suites with a stubbed fetch. No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/outputs/a2ui-linked-surfaces.md, wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md]
  api_modules: [parrot.outputs.a2ui.linked.models]
---

# Feature Specification: Host-served linked data source for A2UI surfaces

**Feature ID**: FEAT-972
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: draft
**Target version**: 2.3.0

---

## 1. Motivation & Business Requirements

### Problem Statement

A linked A2UI surface carries how to fetch its rows instead of the rows. Today a source can be one
of two kinds: a QuerySource slug the renderer queries directly, or a view derived from a sibling.

A host application that builds surfaces has data QuerySource cannot serve. navigator-report-builder
compiles catalog entities and data models to SQL itself and runs them on its own replica, and it
applies its own controls (slug allow-list, server-side row cap, report classification). For those
sources the rows must come from the host's backend.

The contract has no way to say that. The models are closed, so the host cannot add a field; it puts
its fetch URL in a private extension the renderer does not know. A surface therefore cannot mix
"this widget goes straight to QuerySource" with "this widget is served by the host".

### Goals

- **G1** — A linked source can declare that the **host application** serves it, next to the existing
  `query_slug` and `derived` kinds, so one surface can mix both lanes per source.
- **G2** — The bundled renderer fetches such a source from the host, with the same refresh policy,
  parameter overrides, FilterBar re-fetch and DSL transforms as a slug source.
- **G3** — A surface never tells the renderer to send the viewer's credentials to an arbitrary
  address: the descriptor carries a path, and the renderer's own configuration supplies the origin.
- **G4** — ai-parrot's Python lanes never execute a host source. A surface that has one can still be
  pinned: the host source, and every view computed from it, is stored as a static snapshot the
  server never refreshes. Sources the server can run keep refreshing as today.
- **G6** — A surface can name which configured host serves each source, by an identifier and never
  by an address.
- **G5** — Surfaces without a host source behave exactly as today.

### Non-Goals (explicitly out of scope)

- The host's endpoint itself. Each host implements it; this spec fixes only its request and response.
- A lane choice on `query_slug` sources. A host that wants to serve a slug through its own backend
  emits a host source for it.
- Server-side execution of host sources by ai-parrot (pin snapshot, `/refresh`, per-source fetch).
- Sending declared defaults or locked values to the host. The host owns them; the renderer sends
  only what the viewer changed.
- `transform.python` on a host source. The host already runs server code; it returns final rows.
- Deferred: an agent tool that builds host sources — build when an ai-parrot agent (not the host's
  own code) needs to author them; hosts build the descriptor with the models.
- Deferred: pagination of a host source — build with server-paged grids.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:e8a0ebc353ac516c6d036d84d895431c61114125245957815bce0958ae051e5a evaluation_digest=sha256:684b71e93e436c6059531eef3afc4946121c40690628d6708d8282bab3fe0e7d rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**A third source kind, `host_endpoint`.**

```jsonc
"parrot_data_sources": {
  "sales": {
    "kind": "host_endpoint",
    "host": "reportbuilder",                // which configured host serves it; omitted = "default"
    "name": "entity:sales",                 // label for logs and "unavailable" messages
    "endpoint": "/reports/42/sources/sales/data",
    "params": {"region": {"type": "string", "default": "EU", "editable": true, "required": false}},
    "locked": [],
    "transform": {"ops": [{"op": "group_by", "by": ["region"], "aggregate": {"amount": "sum"}}]},
    "target": "/sales/rows",
    "snapshot_at": null, "snapshot_truncated": false,
    "refresh": {"policy": "on_mount"}
  }
}
```

**`endpoint` is a path, never an address.** It must start with a single `/` and may not contain a
scheme, a host, `//`, a `..` segment, `?`, `#`, a backslash or whitespace. The renderer resolves it
against a base URL from its own configuration.

**`host` is an identifier, never an address.** It matches `^[a-z][a-z0-9_-]{0,63}$` and defaults to
`default`. The renderer holds a map from identifier to base URL and headers. A source whose
identifier is not in that map keeps its snapshot and is never fetched.

**Wire contract of the host endpoint.**

| | |
|---|---|
| Request | `POST <hostBaseUrl><endpoint>`, JSON body `{"params": {<name>: <value>, …}, "refresh": true?}` |
| `params` | the current overrides of declared, editable parameters only; defaults and locked values are the host's to apply |
| `refresh` | present and `true` only on a manual refresh |
| Auth | the headers the renderer's host configuration supplies |
| 200 | `{"rows": [ {…}, … ]}`; other keys are ignored |
| 204 | zero rows |
| 404 | shown as "unavailable", never "denied" (same rule as slug sources) |
| other | the source reports `error` and keeps its last rows |

**Renderer.** After the fetch, `transform.ops` or `transform.ref` apply exactly as for a slug
source, and a `derived` source may take a host source as its parent.

**Python.** The models, the JSON Schema and envelope validation accept the new kind. Execution does
not. A source is **static** for the server when it is a host source or depends on one, directly or
through other sources (`from`, `join.with`, `union.sources`). On a persisted surface:

| Lane | Static sources | Other sources |
|---|---|---|
| pin (`validate_for_persistence`) | must already carry a snapshot (`snapshot_at` set and `dataModel[<key>].rows` a list), else 422 `HOST_SOURCE_SNAPSHOT_REQUIRED`; no authorization call is made for them | as today |
| pin (`ensure_snapshot`) | untouched | as today |
| `/refresh` | rows and `snapshot_at` untouched; one warning per source, `source <key>: static` | as today |
| `/sources/{key}/data` | 404 `source_not_found` (unchanged behaviour for a non-slug source) | as today |

`execute_sources` refuses a host source; the service passes it only the non-static subset.
The renderer still fetches a pinned host source live when it has that host configured.

### Component Diagram

```
host application ── builds envelope ── parrot_data_sources:
                                         a: query_slug      ──► renderer ──► QuerySource
                                         b: host_endpoint   ──► renderer ──► POST hostBaseUrl + endpoint
                                         c: derived (from b) ─► renderer (DSL over b's frame)

POST /api/v1/ui/surfaces (pin)  ── b, c carry a snapshot ──► stored; server refreshes only a
                                ── b or c has no snapshot ─► 422 HOST_SOURCE_SNAPSHOT_REQUIRED
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `LinkedSource` union | extended | third member, discriminated by `kind` |
| `LinkedSources._check_keys` / `_python_terminal` | unchanged | both read `target` / `transform`, which the new model has |
| `_validate_linked_sources` | modified | target and sibling checks apply; the conditions check is skipped |
| `_validate_filter_params` | unchanged | a FilterBar `param` may name a host source's declared, unlocked parameter |
| `LinkedSurfaceService.validate_for_persistence` | modified | static sources need a snapshot; authorization covers the rest |
| `LinkedSurfaceService.ensure_snapshot` / `refresh` | modified | run only the non-static subset |
| `LinkedSurfaceService.fetch_source` | unchanged | already answers 404 for a non-slug source |
| `execute_sources` | modified | refuses host sources |
| `contract/schema.json`, `ui/schemas/LinkedSources.json`, generated TS types | regenerated | from the models |
| renderer lane (`linked/index.ts`) | modified | one more branch in `execute` |

### Data Models

```python
class HostDataSource(BaseModel):
    kind: Literal["host_endpoint"]
    host: str = "default"                       # identifier of a host the renderer is configured with
    name: str                                   # 1–200 chars, display/log label
    endpoint: str                               # path only (see rules above)
    params: dict[str, ParamSpec] = {}
    locked: list[str] = []
    transform: TransformSpec | None = None      # ops or ref; python is rejected
    target: str
    snapshot_at: datetime | None = None
    snapshot_truncated: bool = False
    refresh: RefreshPolicy = RefreshPolicy()
```

### New Public Interfaces

```python
# parrot.outputs.a2ui.linked.models  (re-exported from parrot.outputs.a2ui.linked)
class HostDataSource(BaseModel): ...
LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource, HostDataSource], Field(discriminator="kind")]

# parrot.outputs.a2ui.linked.executor
def static_source_keys(sources: Mapping[str, LinkedSource]) -> set[str]: ...

# parrot.outputs.a2ui.catalog.base
HOST_SOURCE_SNAPSHOT_REQUIRED = "HOST_SOURCE_SNAPSHOT_REQUIRED"
```

```ts
// ui linked lane
export function isHostEndpoint(src: LinkedSource): src is HostDataSource
export async function fetchHostSource(src, params, opts: { baseUrl: string; headers: HeadersInit; refresh?: boolean }): Promise<Row[]>
// LinkedLaneOptions gains:  hosts?: Record<string, { baseUrl: string; headers: () => HeadersInit }>
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Model and schema | R7 | `ParamSpec`, `RefreshPolicy`, `TransformSpec`, `is_valid_pointer` checks of `LinkedDataSource` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py:207`; union — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py:281`; schema writer — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/schema.py:21`. Nothing describes a host-served source: Does NOT Exist `HostDataSource` (query: `grep -rn "host_endpoint\|HostDataSource" packages/*/src`) | G1, G3, G6, AC1–AC4, AC20 | 1 model, 4 validators, regenerated schema | ~60 |
| M2: Envelope validation | R6 | `_validate_linked_sources` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:624` | G1, AC5, AC6 | one `isinstance` widening | ~6 |
| M3: Python lanes keep static | R7 | `validate_for_persistence` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:127`; `ensure_snapshot` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:154`; `refresh` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:187`; `dependencies_of` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py:116`; `execute_sources` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py:318`; issue codes — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:96`. No helper splits sources by executability: Does NOT Exist `static_source_keys` (query: `grep -rn "static_source_keys" packages/*/src`) | G4, AC7, AC8, AC21–AC23 | one constant, one helper, one guard, three filtered call sites | ~45 |
| M4: Renderer lane | R7 | `fetchSourceData` pattern — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts:90`; `execute` branch — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts:262`; type guards — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts:50`. Nothing fetches from a host: Does NOT Exist `fetchHostSource` (query: `grep -rn "fetchHostSource\|isHostEndpoint" packages/ai-parrot-server/ui/src`) | G2, G3, G5, G6, AC9–AC14 | 1 fetch function, 1 type guard, 1 option, 1 branch | ~60 |
| M5: Contract fixture | R6 | envelope fixtures — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/envelopes` | AC15 | one fixture file | ~0 |
| M6: Documentation | R6 | both pages exist | §10 | two sections | ~0 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 3 · deferred 2 · est. new LOC ~171

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Model and schema | yes | Fields, defaults and every `endpoint` rule fixed in §2 and the skeleton | — |
| M2: Envelope validation | yes | Which checks apply and which is skipped fixed in §2 | — |
| M3: Python lanes keep static | no | — | Which sources count as static (transitive dependencies) and that no authorization or fetch is attempted for them is an access-control boundary; needs judgment against the service code |
| M4: Renderer lane | no | — | Credential handling in the browser: where headers and the base URL come from, and that there is never a fallback to another lane, needs judgment against the existing lane code |
| M5: Contract fixture | yes | Fixture content follows the §2 example | — |
| M6: Documentation | yes | Pages and required content fixed in §10 | — |

### Module 1: Model and schema
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/__init__.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/schema.json`,
  `packages/ai-parrot-server/ui/schemas/LinkedSources.json`,
  `packages/ai-parrot-server/ui/src/lib/types/generated/LinkedSources.d.ts`
- **Responsibility**: the `HostDataSource` model, its place in the union and the regenerated contract.
- **Depends on**: nothing in this spec.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py  (modifies; new class before LinkedSource:281)
  class HostDataSource(BaseModel):
      """A source the host application serves from its own backend (FEAT-972).

      The renderer POSTs ``{"params": …}`` to the host base URL it is configured with, joined with
      ``endpoint``. Never executed by the Python lanes.
      """
      model_config = _CFG
      kind: Literal["host_endpoint"]
      host: str = Field(default="default", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
      name: str = Field(min_length=1, max_length=200)
      endpoint: str
      params: dict[str, ParamSpec] = Field(default_factory=dict)
      locked: list[str] = Field(default_factory=list)
      transform: TransformSpec | None = None
      target: str
      snapshot_at: datetime | None = None
      snapshot_truncated: bool = False
      refresh: RefreshPolicy = Field(default_factory=RefreshPolicy)

      # validators (each raises ValueError):
      #   endpoint  — starts with exactly one "/", no "//", no ".." segment, none of "?#\\", no
      #               whitespace, no ":" before the first "/" (i.e. never a scheme or host)
      #   target    — non-empty absolute JSON pointer (same check as LinkedDataSource)
      #   locked    — every name is declared in params (same check as LinkedDataSource)
      #   transform — transform.python is not allowed
  ```
  The two schema files and the `.d.ts` are regenerated with the repository's existing commands
  (`python -m parrot.outputs.a2ui.linked.schema`, `python scripts/generate_ts_types.py`, `pnpm generate`),
  never edited by hand.

### Module 2: Envelope validation
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py`
- **Responsibility**: in `_validate_linked_sources`, a host source gets the target-root and
  sibling-key checks and skips the `conditions == derive_conditions(request)` check, as a derived
  source does (`if isinstance(source, DerivedDataSource): continue` at line 727 widens to both kinds).
- **Depends on**: M1.

### Module 3: Python lanes keep static
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py`
- **Responsibility**: keep host sources out of every server execution path while letting the surface be pinned.
- **Depends on**: M1.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py  (modifies; new function after dependencies_of)
  def static_source_keys(sources: Mapping[str, LinkedSource]) -> set[str]:
      """Keys the server lanes never execute (FEAT-972): every host source and every source that
      depends on one, directly or transitively, through ``dependencies_of``. Unknown references and
      cycles are ignored here (``execution_order`` reports them)."""
  ```
  - `catalog/base.py`: `HOST_SOURCE_SNAPSHOT_REQUIRED = "HOST_SOURCE_SNAPSHOT_REQUIRED"`.
  - `execute_sources`: raise `ValueError` naming the keys when `sources` contains a `HostDataSource`.
  - `validate_for_persistence`: after `validate_envelope`, raise `CatalogValidationError` with one issue
    per static source that has no snapshot (`code=HOST_SOURCE_SNAPSHOT_REQUIRED`,
    `path="parrot_data_sources.<key>"`); then call `_assert_sources_allowed` with the non-static
    sources only. "Has a snapshot" is the rule `ensure_snapshot` already uses.
  - `ensure_snapshot`: authorize, test and execute the non-static sources only; with none, return the
    envelope unchanged.
  - `refresh`: authorize and execute the non-static sources only; add `source <key>: static` to
    `warnings` for each static source; the all-failed rule counts executed sources only.

### Module 4: Renderer lane
- **Path**: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts`,
  `.../linked/fetch.ts`, `.../linked/index.ts`
- **Responsibility**: fetch a host source and feed it to the existing transform and derive steps.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```ts
  // types.ts
  /** Narrow a source to a host-served one (FEAT-972). */
  export function isHostEndpoint(src: LinkedSource): src is HostDataSource

  // fetch.ts
  /** POST {params, refresh?} to `${opts.baseUrl}${src.endpoint}`; returns `rows` of a 200, [] for a 204.
   *  A 404 throws SourceUnavailable(src.name). Never called without a configured host base URL. */
  export async function fetchHostSource(
    src: HostDataSource, params: Record<string, unknown>,
    opts: { baseUrl: string; headers: HeadersInit; refresh?: boolean },
  ): Promise<Row[]>

  // index.ts — LinkedLaneOptions
  /** FEAT-972: where host-served sources fetch from, by host id. A source whose id is not here stays snapshot-only. */
  hosts?: Record<string, { baseUrl: string; headers: () => HeadersInit }>;
  ```
  In `execute`: a host source whose id (`src.host ?? 'default'`) is not an own key of `opts.hosts` reports `status: 'snapshot'` and returns (the same
  shape as the python-transform branch without a surface id). Otherwise it calls
  `fetchHostSource` with `overrides[key]`, then applies `transform.ops` / `transform.ref` as the slug
  branch does. `isQuerySlug` must stay false for a host source.

### Module 5: Contract fixture
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/envelopes/linked_host_endpoint.json`
- **Responsibility**: one envelope with a slug source, a host source and a view derived from the host source.
- **Depends on**: M1, M2.

### Module 6: Documentation
- **Path**: `wiki/outputs/a2ui-linked-surfaces.md`, `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md`
- **Responsibility**: §10.
- **Depends on**: M1–M5.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_host_source_parses` | M1 | the §2 example validates and round-trips by alias |
| `test_host_endpoint_rejects_addresses` | M1 | parametrized: `https://x/y`, `//x/y`, `x/y`, `/a/../b`, `/a?b=1`, `/a#b`, `/a b`, `/a\\b`, `javascript:alert(1)` are all rejected |
| `test_host_source_rejects_python_transform` | M1 | `transform.python` raises |
| `test_host_source_locked_must_be_declared` | M1 | a locked name missing from `params` raises |
| `test_schema_has_host_endpoint_kind` | M1 | the exported schema lists three kinds and matches the committed `schema.json` |
| `test_envelope_with_host_source_validates` | M2 | `validate_envelope` (TOOL origin) accepts the M5 fixture |
| `test_host_source_target_root_checked` | M2 | a host source whose target root is neither in `dataModel` nor bound yields `DATA_SOURCE_INVALID` |
| `test_filterbar_param_on_host_source` | M2 | a FilterBar `param` naming a host source's declared parameter is accepted; a locked one is rejected |
| `test_host_id_pattern` | M1 | `host` defaults to `default`; `Report Builder`, `https://x`, `a/b` and an empty string are rejected |
| `test_static_source_keys_is_transitive` | M3 | host `b`, `c` derived from `b`, `d` joining `c`, slug `a` → `{b, c, d}` |
| `test_persistence_requires_snapshot_for_static` | M3 | a host source (or a view over it) without a snapshot raises `HOST_SOURCE_SNAPSHOT_REQUIRED`; with snapshots it passes |
| `test_persistence_never_authorizes_static` | M3 | the guard is called for the slug source only |
| `test_ensure_snapshot_skips_static` | M3 | static rows and `snapshot_at` are byte-identical after the call; the slug source is executed |
| `test_refresh_keeps_static_and_warns` | M3 | static rows untouched, one `static` warning each; a surface with only static sources returns no error status |
| `test_execute_sources_refuses_host_source` | M3 | `ValueError` naming the key |
| `fetchHostSource posts params only` (vitest) | M4 | body is `{params}`; `refresh: true` only when asked; URL is base + endpoint |
| `fetchHostSource 204 and 404` (vitest) | M4 | 204 → `[]`; 404 → `SourceUnavailable` |
| `host source without its host configured stays on snapshot` (vitest) | M4 | no `hosts`, or a `host` id missing from it (including `__proto__`): no fetch is made; status `snapshot` |
| `host id selects the base URL` (vitest) | M4 | two sources with different `host` ids hit their own base URL and headers; no `host` uses `default` |
| `host source applies ops and feeds a derived view` (vitest) | M4 | rows after `transform.ops`; a derived child recomputes |
| `host source never calls QuerySource` (vitest) | M4 | the QuerySource fetch stub is not called for a host source, with or without `opts.hosts` |
| `setParam re-fetches a host source` (vitest) | M4 | an override reaches the next request body; a locked name is ignored |

### Integration Tests

| Test | Description |
|---|---|
| `test_pin_surface_with_host_source` | `POST /api/v1/ui/surfaces` with the M5 fixture (snapshots present) is stored; without the host snapshot it answers 422 with the issue code |

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_models.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_schema.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_contract_envelopes.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_service.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py
- packages/ai-parrot-server/tests/handlers/test_ui_surfaces_linked_handler.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_runtime.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_types.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_refresh.py
markers: none

### Test Data / Fixtures

- Python tests extend the existing linked test modules listed above.
- Vitest cases extend `linked/fetch.test.ts`, `linked/index.test.ts` and `linked/types.test.ts`; the
  `test_vitest_a2ui_linked_*.py` wrappers already run them.
- The M5 fixture is the shared example for both sides.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `LinkedSources` accepts a source with `kind: "host_endpoint"` and the fields of §2.
- [ ] **AC2** — An `endpoint` that is not a plain absolute path is rejected (every case of
      `test_host_endpoint_rejects_addresses`).
- [ ] **AC3** — `transform.python` on a host source is rejected.
- [ ] **AC4** — `contract/schema.json`, `ui/schemas/LinkedSources.json` and the generated TS types are
      regenerated and committed; the schema drift test passes.
- [ ] **AC5** — `validate_envelope` accepts a tool-origin envelope that mixes slug, host and derived sources.
- [ ] **AC6** — A FilterBar `param` may target a host source's declared, unlocked parameter.
- [ ] **AC7** — Pinning a surface whose static sources all carry a snapshot succeeds and makes no
      authorization or QuerySource call for them; if one lacks a snapshot the answer is 422 with
      `HOST_SOURCE_SNAPSHOT_REQUIRED`.
- [ ] **AC8** — `execute_sources` refuses a host source.
- [ ] **AC9** — The renderer fetches a host source with `POST <hostBaseUrl><endpoint>` and a body of
      `{"params": …}`.
- [ ] **AC10** — When the source's host id is not configured in the renderer, it makes no request
      for that source and shows its snapshot.
- [ ] **AC11** — The renderer never sends a host source's request to QuerySource, and never sends a
      slug source's request to the host.
- [ ] **AC12** — `transform.ops` / `transform.ref` apply to host rows, and a derived source can use a
      host source as its parent.
- [ ] **AC13** — Refresh policy, manual refresh and FilterBar re-fetch work for a host source.
- [ ] **AC14** — A 404 from the host is shown as "unavailable".
- [ ] **AC15** — The fixture `linked_host_endpoint.json` validates in Python and parses with the TS types.
- [ ] **AC16** — Every existing linked test passes unmodified (surfaces without a host source are unchanged).
- [ ] **AC17** — The tests in the Validation Contract pass; `ruff check` is clean on the touched Python files.
- [ ] **AC18** — Both wiki pages document the kind (`parrot sdd techwiki check`).
- [ ] **AC20** — `host` accepts only an identifier (`^[a-z][a-z0-9_-]{0,63}$`), defaults to `default`,
      and the renderer uses it only as a key into its own configuration.
- [ ] **AC21** — A view derived from a host source, at any depth, is static for the server.
- [ ] **AC22** — `/refresh` on a pinned surface leaves static sources' rows and `snapshot_at` unchanged,
      refreshes the others, and reports one warning per static source.
- [ ] **AC23** — The request to the host carries only the viewer's overrides of declared, unlocked
      parameters; never defaults or locked values.
- [ ] **AC19** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `beca8ab5d0` (`dev`, 2026-12-04). `/sdd-task` MUST re-run every anchor.

### Verified Imports

```python
from parrot.outputs.a2ui.linked.models import LinkedSources          # verified: packages/ai-parrot/src/parrot/outputs/a2ui/linked/schema.py:10
from parrot.outputs.a2ui.linked.executor import ERROR_STATUS, execute_sources   # verified: packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:262
```
```ts
import { postQuery, queryUrl, QuerySourceHttpError } from '$lib/api/querysource';   // verified: .../linked/fetch.ts:2
import { fetchSource, fetchSourceData, SourceUnavailable } from './fetch';           // verified: .../linked/index.ts:19
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py
_CFG = ConfigDict(extra="forbid", populate_by_name=True)                 # line 13
class ParamSpec(BaseModel):                                               # line 19
class SourceRequest(BaseModel):                                           # line 30
class RefreshPolicy(BaseModel):                                           # line 43
class PythonTransform(BaseModel):                                         # line 178
class TransformSpec(BaseModel):                                           # line 192  (exactly one of ops / ref / python)
class LinkedDataSource(BaseModel):                                        # line 207  kind: Literal["query_slug"]
class DerivedDataSource(BaseModel):                                       # line 241  kind: Literal["derived"]
LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource], Field(discriminator="kind")]   # line 281
class LinkedSources(RootModel[dict[str, LinkedSource]]):
    # _default_kind: a kind-less descriptor is "derived" when it has "from", else "query_slug"
    # _check_keys:   reads source.target on every source
    # _python_terminal: reads src.transform on every source

# packages/ai-parrot/src/parrot/outputs/a2ui/linked/schema.py
SCHEMA_PATH = Path(__file__).parent / "contract" / "schema.json"          # line 16
def export_json_schema() -> dict[str, Any]:                                # line 19
def write_json_schema(path: Path | None = None) -> Path:                   # line 31

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py
DATA_SOURCES_NOT_ALLOWED_FOR_LLM = "DATA_SOURCES_NOT_ALLOWED_FOR_LLM"      # line 92
DATA_SOURCE_INVALID = "DATA_SOURCE_INVALID"                                # line 96

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py
def _validate_filter_params(...)                                           # line 538
def _validate_linked_sources(...)                                          # line 624
#     if isinstance(source, DerivedDataSource):                            # line 727
#         continue  # no request/conditions/ref on a derived source …

# packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py
class LinkedSurfaceService:                                                # line 79
    async def _assert_sources_allowed(...)                                 # line 99   (reads src.tenant / src.slug on non-derived sources)
    async def validate_for_persistence(self, envelope: CreateSurface, *, owner_pctx: "PermissionContext") -> None:   # line 127
    async def ensure_snapshot(self, envelope, *, owner_pctx) -> dict[str, Any]:   # line 154
    async def refresh(...)                                                 # line 187
    async def fetch_source(...)                                            # line 250  (non-LinkedDataSource → 404 source_not_found)

# packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py
def dependencies_of(src: LinkedSource) -> list[str]:                       # line 116
async def execute_sources(...)                                             # line 318

# packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py  (NOT modified)
#   pin: await service.validate_for_persistence(...) ; CatalogValidationError → 422 "Invalid linked envelope"   # lines 588-601
```
```ts
// packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts
export function isQuerySlug(src: LinkedSource): src is LinkedDataSource   // line 50  ((src.kind ?? 'query_slug') === 'query_slug')
export function isDerived(src: LinkedSource): src is DerivedDataSource    // line 55
// .../linked/fetch.ts
export async function fetchSource(src, conditions, opts: { baseUrl; headers; maxFetchRows? }): Promise<Row[]>
export async function fetchSourceData(src, key, params, opts: {...}): Promise<Row[]>   // line 90
// .../linked/index.ts
export interface LinkedLaneOptions {                                       // line 51
  baseUrl: string;
  surface?: { baseUrl: string; surfaceId?: string; shareToken?: string; headers: () => HeadersInit };   // line 57
async function execute(key, forceRefresh, resolving)   // contains:  if (isQuerySlug(src)) {   // line 262 ; else-branch is the derived case
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `HostDataSource` | `LinkedSource` union | union member | `linked/models.py:281` |
| static filter | `validate_for_persistence`, `ensure_snapshot`, `refresh` | `static_source_keys` | `linked/service.py:127`, `:154`, `:187` |
| host refusal | `execute_sources` | early raise | `linked/executor.py:318` |
| `fetchHostSource` | renderer `execute` | new branch before the derived `else` | `linked/index.ts:262` |

### Does NOT Exist (Anti-Hallucination)

- ~~`HostDataSource`~~, ~~`host_endpoint`~~, ~~`HOST_SOURCE_SNAPSHOT_REQUIRED`~~, ~~`static_source_keys`~~,
  ~~`fetchHostSource`~~, ~~`isHostEndpoint`~~, ~~`LinkedLaneOptions.hosts`~~ — added by this feature.
- ~~a `lane`, `endpoint` or `url` field on `LinkedDataSource`~~ — it has none; the only routing field is `tenant`.
- ~~a source kind for a dataset, an entity, SQL or a URL~~ — only `query_slug` and `derived` exist today.
- ~~a parrot-server endpoint that proxies a host source~~ — not built; server lanes never run host sources.
- ~~a host base URL or host registry on the Python side~~ — the id is resolved only by the renderer.
- ~~`rb_data_plane` in ai-parrot~~ — that extension is navigator-report-builder's own and is not read here.
- The else-branch of `execute` in `index.ts` assumes every non-slug source is derived; it must not be
  reached by a host source.

### Edit Sites (Blueprint Anchors)

Verified against: `beca8ab5d0`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py` | MODIFY | `LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource], Field(discriminator="kind")]` | `models.py:281` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/__init__.py` | MODIFY | `    DerivedDataSource,` | `__init__.py:12` | (unverified — check before use) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/schema.json` | MODIFY (regenerated) | — | — | — |
| `packages/ai-parrot-server/ui/schemas/LinkedSources.json` | MODIFY (regenerated) | — | — | — |
| `packages/ai-parrot-server/ui/src/lib/types/generated/LinkedSources.d.ts` | MODIFY (regenerated) | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | `DATA_SOURCE_INVALID = "DATA_SOURCE_INVALID"` | `base.py:96` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | `            continue  # no request/conditions/ref on a derived source (its model already enforces ops-only)` | `__init__.py:728` | (unverified — check before use) |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` | MODIFY | `    async def validate_for_persistence(self, envelope: CreateSurface, *, owner_pctx: "PermissionContext") -> None:` | `service.py:127` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` | MODIFY | `    async def ensure_snapshot(self, envelope: dict[str, Any], *, owner_pctx: "PermissionContext") -> dict[str, Any]:` | `service.py:154` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` | MODIFY | `    async def refresh(` | `service.py:187` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py` | MODIFY | `def dependencies_of(src: LinkedSource) -> list[str]:` | `executor.py:116` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py` | MODIFY | `async def execute_sources(` | `executor.py:318` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts` | MODIFY | `export function isDerived(src: LinkedSource): src is DerivedDataSource {` | `types.ts:55` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts` | MODIFY | `export async function fetchSourceData(` | `fetch.ts:90` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `      if (isQuerySlug(src)) {` | `index.ts:262` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/envelopes/linked_host_endpoint.json` | CREATE | — | — | — |
| `wiki/outputs/a2ui-linked-surfaces.md` | MODIFY | (unverified — check before use) | — | — |
| `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` | MODIFY | (unverified — check before use) | — | — |

Test files are extended in place (see §4 Test Data); `/sdd-task` picks their anchors.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- The model mirrors `LinkedDataSource` validators for `target` and `locked`; copy the checks, do not
  refactor the existing model.
- Python ↔ TypeScript parity: the schema and the TS types are generated from the models and committed.
- A lane that cannot run keeps the snapshot and reports status `snapshot`; it never falls back to
  another lane (the rule the python-transform branch already follows).
- Errors are "unavailable", never "denied".

### Known Risks / Gotchas

- **Credential exposure.** The renderer attaches the viewer's credentials to the host request. The
  path-only rule plus a base URL that comes only from renderer configuration is what prevents a
  crafted envelope from redirecting them. Any future relaxation of the `endpoint` rule is a security
  change.
- **Other renderers.** navigator-svelte and any external renderer must implement the lane to show
  live host data; until then a host source shows its snapshot. The contract fixture is their reference.
- **Server lanes that assume two kinds.** `_assert_sources_allowed` and `_run_source` read slug
  fields on every non-derived source. They must only ever receive the non-static subset; do not add
  host branches there.
- **A pinned host widget goes stale.** Its rows are the ones stored at pin time until a renderer
  with that host configured fetches live. `snapshot_at` tells the viewer how old they are.
- **A snapshot is trusted as given.** The server cannot check that the rows of a static source came
  from the host; they are whatever the pinning user's envelope carried, as for any baked surface.
- **Host id as an object key.** The renderer must test own keys only, so an id such as
  `constructor` cannot resolve to an inherited property (the pattern already excludes `__proto__`).
- **`user_objects.py` uses another `kind` vocabulary** (dataset descriptors), unrelated to this union.
- **Vendored copies.** navigator-report-builder vendors `LinkedSources.json`; it re-vendors after this
  feature is released.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: a2ui-linked-host-source
entries:
  - id: linked-source-kinds-pick-the-lane
    statement: A linked A2UI source declares its data lane by its kind; a host_endpoint source is fetched by the renderer from the host application and is never executed by ai-parrot's server lanes, which keep it and every view over it as a static snapshot on a persisted surface.
    relation: requires
    about: [server]
    targets: ["file:packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py", "file:packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py"]
    contradicts: []
    supersedes: []
    rationale: A host has data QuerySource cannot serve and controls it must keep in its own backend; persisted and pre-baked surfaces keep using QuerySource directly, which has its own access policy.
    rejected_alternatives: ["a lane field on query_slug sources", "parrot-server proxying the host", "an absolute URL in the descriptor", "a host-private extension outside the contract"]
  - id: host-endpoint-is-a-path
    statement: A host_endpoint source carries a path and a host identifier only; the renderer resolves both against its own configuration and never takes an address from the envelope.
    relation: requires
    about: [server]
    targets: ["file:packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py"]
    contradicts: []
    supersedes: []
    rationale: The renderer attaches the viewer's credentials to the request; an address taken from an envelope would let a crafted surface send them anywhere.
    rejected_alternatives: ["absolute URL with an allow-list of origins", "a single unnamed host per renderer"]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec.
- **Module dependency graph**: M2 → M1; M3 → M1; M4 → M1 (generated types); M5 → M1, M2; M6 → M1–M5.
  M2, M3 and M4 can run concurrently after M1.
- **Shared files**: none between modules.
- **Exclusive resources**: the generated schema and TS type files are written only by M1.
- **Cross-feature dependencies**: none must merge first. FEAT-967 and FEAT-950 touch the catalog, not
  the linked models.

---

## Consequences

<!-- decision-audit: input_digest=sha256:e8a0ebc353ac516c6d036d84d895431c61114125245957815bce0958ae051e5a evaluation_digest=sha256:684b71e93e436c6059531eef3afc4946121c40690628d6708d8282bab3fe0e7d rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: data-sources, linked-surfaces, renderer
- Targets resolved: 2/2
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
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "data-sources",
      "linked-surfaces",
      "renderer"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:684b71e93e436c6059531eef3afc4946121c40690628d6708d8282bab3fe0e7d",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:e8a0ebc353ac516c6d036d84d895431c61114125245957815bce0958ae051e5a",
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
    "structural_revision": "sha256:09c16b152ee1b315d1bbe5a2bdd8e75f48bdde1f95d0722a744b9c7454939166",
    "taxonomy_digest": "fb903079cda899ab2abd199d5ca467023a400c32df815e79e2ee4219dd8c9108"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **Q1** — Pinning a surface with a host source. **Resolved 2026-12-04 (Jesus Lara): allowed as a
  static snapshot the server never refreshes; refused with 422 when the host source carries no
  snapshot rows.**
- [x] **Q2** — Parameters sent to the host. **Resolved 2026-12-04 (Jesus Lara): only the viewer's
  overrides; the host applies defaults and locked values.**
- [x] **Q3** — Several hosts. **Resolved 2026-12-04 (Jesus Lara): yes, by identifier (`host`),
  resolved by the renderer's own configuration.**

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document and no intake run; the spec was written from a direct request)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/a2ui-linked-surfaces.md` — update: the `host_endpoint` kind, its fields, the
    `host` and `endpoint` rules and why, the host endpoint's request and response, what static
    means on a pinned surface (snapshot required, never refreshed by the server), and when to choose
    it over `query_slug`.
  - `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` — update: what a renderer must
    implement (the `hosts` map, the request, 204/404 handling, snapshot when the host id is unconfigured, no
    fallback between lanes), with the fixture as the worked example.
- **API modules**:
  - `parrot.outputs.a2ui.linked.models`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from a direct request (FEAT-36 proposal in navigator-report-builder) |
| 0.2 | 2026-12-04 | Jesus Lara | Open questions resolved: pin as static snapshot (422 without rows), overrides only, several hosts by identifier |
