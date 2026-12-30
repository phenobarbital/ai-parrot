---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server, ai-parrot-tools]
tags: [a2ui, linked-surfaces, data-sources, renderer]
e2e:
  policy: none
  reason: A new descriptor kind in the linked-sources contract, its validation, a refusal in the Python lanes, a fetch lane in the bundled renderer wired through A2UISurface, and two KPICard props made bindable; covered by deterministic pytest and vitest suites (component tests with a stubbed fetch). No deployment or external service is involved.
docs:
  policy: required
  pages: [wiki/outputs/a2ui-linked-surfaces.md, wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md]
  api_modules: [parrot.outputs.a2ui.linked.models, parrot.outputs.a2ui.catalog.parrot.kpicard]
---

# Feature Specification: Host-served linked data source for A2UI surfaces

**Feature ID**: FEAT-972
**Date**: 2026-12-04
**Author**: the maintainers
**Status**: approved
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

A KPI card has a second, smaller gap (navigator-report-builder FEAT-37, open question Q5). Its
`value`, `delta`, `series` and `periods` accept a data binding, so they follow the rows a linked
source delivers, but `trend` and `comparisonPeriod` are literal-only in the catalog schema. When a
host source refreshes a KPI's rows, its arrow and its "vs …" label stay frozen at authoring time.

### Goals

- **G1** — A linked source can declare that the **host application** serves it, next to the existing
  `query_slug` and `derived` kinds, so one surface can mix both lanes per source.
- **G2** — The bundled renderer fetches such a source from the host, with the same refresh policy
  (`on_mount`, interval, manual), parameter overrides, FilterBar re-fetch, dependent refresh and DSL
  transforms as a slug source, and `A2UISurface` is the place where the embedding application hands
  the renderer its trusted host configuration.
- **G3** — A surface never makes the renderer send the viewer's credentials to an arbitrary
  address: the descriptor carries a path, the renderer's own configuration supplies the origin, and
  the renderer re-validates the path and checks the final URL's origin **in the browser, before it
  obtains or attaches any header** (an envelope can reach the renderer without passing through Python).
- **G4** — ai-parrot's Python lanes never execute a host source. A surface that has one can still be
  pinned: the host source, and every view computed from it, is stored as a static snapshot the
  server never refreshes. Sources the server can run keep refreshing as today. A server refresh never
  overwrites rows the renderer fetched live from a host.
- **G5** — Surfaces without a host source behave exactly as today.
- **G6** — A surface can name which configured host serves each source, by an identifier and never
  by an address.
- **G7** — KPICard `trend` and `comparisonPeriod` accept a data binding (`{"path": …}`) like `value`,
  `delta`, `series` and `periods`, so a KPI's arrow and comparison label refresh with its rows.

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
- Recipe-backed surfaces with host sources (see §8 Q4): pinning one is refused; adapting the recipe
  refresh lane to preserve static sources is not built.
- Charts whose `y` series names depend on the data (a pivot whose columns come from the rows).
  `Chart.y` stays a literal list; navigator-report-builder keeps such charts inline (rows baked in the
  envelope, no host source). Deferred: a bindable `Chart.y` — build when a host needs a live chart whose
  series set changes with its rows.
- `{"call": …}` expressions on KPICard `trend` / `comparisonPeriod`. Only `{"path": …}` bindings are
  added, the form `value` / `delta` already use on linked surfaces.
- A global or environment-level host registry in the bundled UI. The embedding application passes
  `hosts` to `A2UISurface`; the in-repo callers (`ChatBubble`, `InfographicCanvas`) pass none.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f7f07cd1762a34016aa09b95e65f4cd06775c9defed2392a7551386cc3535fce evaluation_digest=sha256:bd0425c7c6d26b92c355bd21bbde491cff63e63af23dbead2dc35337a82186ef rules_version=1 status=pass -->

No eligible decisions govern subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools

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

**`endpoint` is a path, never an address — defined by an allow-list, not a deny-list.** It must
match `^(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,127}){1,32}$`, identically in Python and TS: one to 32 segments, each starting with a letter, digit,
`_`, `~` or `-`, then letters, digits and `. _ ~ -`. This excludes, by construction: a scheme or host
(`:` `@`), `//`, `.` / `..` segments (no segment may start with `.`), `?`, `#`, backslashes,
whitespace, non-ASCII, and **every `%`** — so no percent-encoded separator or traversal (`%2e`, `%2f`,
`%5c`, `%00`) and no double encoding (`%252e`) can exist. Codex round 3 showed why a deny-list is not
enough: `/.%2e%2fadmin` has no literal `..` segment, survives URL parsing as
`/api/.%2e%2fadmin` (same origin, under `/api`), and a decoding proxy can normalise it to `/admin`.
The renderer resolves the endpoint against a base URL from its own configuration.

**The renderer enforces the path rule itself.** Python validation is not a precondition the renderer
may rely on: `getDataSources` casts whatever JSON the surface carries (`linked/types.ts:68`), and an
envelope can reach `A2UISurface` straight from a chat message or a host page. For a base URL of
`https://trusted.example` and an `endpoint` of `.attacker.example/collect`, plain concatenation
yields `https://trusted.example.attacker.example/collect`, and a `Request` built from it keeps its
`Authorization` header. So, in this order and before `headers()` is ever called:

1. `endpoint` passes the TS twin of the Python rule (`isSafeHostEndpoint`, same cases, same tests);
2. the URL is built with the URL parser — `base = new URL(baseUrl)`,
   `url = new URL(base.pathname.replace(/\/$/, '') + endpoint, base.origin)` — never by string
   concatenation; `url.origin` must equal `base.origin`, and `url.pathname` must equal
   **exactly** `base.pathname.replace(/\/$/, '') + endpoint` (the parser normalised or re-encoded
   nothing — a defence in depth on top of the allow-list, never a substitute for it);
3. the request is sent with `redirect: 'error'`; and the response is read only when `res.url` (when the
   platform reports one) has that same origin.

Any failure reports `error` for the source, keeps its rows, and makes **no** request.

**Trusted host configuration.** `A2UISurface` takes an optional `hosts` prop
(`Record<string, {baseUrl: string; headers: () => HeadersInit}>`) and forwards it to
`createLinkedLane`. It comes only from the embedding application — never from the envelope, never
from `config`. A `baseUrl` that is not an absolute `https:` (or `http:` on `localhost`) URL is ignored,
as if the host were not configured. The in-repo callers pass no `hosts`, so their host sources stay
on their snapshot (see §8 Q6).

**`host` is an identifier, never an address.** It matches `^[a-z][a-z0-9_-]{0,63}$` and defaults to
`default`. The renderer holds a map from identifier to base URL and headers. A source whose
identifier is not in that map keeps its snapshot and is never fetched.

**Wire contract of the host endpoint.**

| | |
|---|---|
| Request | `POST <hostBaseUrl><endpoint>`, JSON body `{"params": {<name>: <value>, …}, "refresh": true?}` |
| `params` | the current overrides of parameters that are declared in `params`, not in `locked`, and not `editable: false`; defaults and locked values are the host's to apply |
| `refresh` | present and `true` only on a manual refresh |
| Auth | the headers the renderer's host configuration supplies |
| 200 | `{"rows": [ {…}, … ]}`; other keys are ignored |
| 204 | zero rows |
| 404 | shown as "unavailable", never "denied" (same rule as slug sources) |
| other | the source reports `error` and keeps its last rows |

**Renderer.** After the fetch, `transform.ops` or `transform.ref` apply exactly as for a slug
source, and a `derived` source may take a host source as its parent — unless the host source uses
`transform.ref` (the existing rule for any parent, `catalog/__init__.py:692`; §8 Q5).

A host source is a first-class fetched source in the lane, not a branch bolted onto `execute`:

| Lane step (`linked/index.ts`) | Today | With a host source |
|---|---|---|
| `start()` (`:364`) | schedules query-slug sources only | schedules every fetched source (slug **and** configured host); `on_mount` and `interval` policies run |
| `setParam()` (`:376`, `:381`) | rejects every non-slug; accepts declared + unlocked | accepts a host source too; for a host source the name must be declared, unlocked **and** `editable !== false`; slug rule unchanged (G5) |
| `refreshSource()` dependents (`:343`) | re-runs query-slug dependents | re-runs every fetched dependent (slug or configured host) |
| `refreshAll()` (`:397`) | runs every non-derived | unchanged (a host source is non-derived) |

**Snapshot-only subgraph.** When a host source's id is not an own key of the normalized `hosts`,
the lane computes, once at creation, the set `snapshotOnly` = that source plus every source that
depends on it, directly or transitively (`from`, `join.with`, `union.sources`; TS twin of the Python
rule). Every key in `snapshotOnly` reports `status: 'snapshot'` with its descriptor's `snapshot_at`,
keeps its rows, is never scheduled, ignores `setParam`/`refreshSource`, and is never computed — so a
derived child never reads a missing `frames[parent]`. **Cascades from executable parents skip it
too**: a derived view can be in `snapshotOnly` while also descending from a slug (e.g. `d` with
`from: a` and a `join` with unconfigured host `b`). `derivedDependents()` (`index.ts:166`, skip test at
`:172`) excludes every `snapshotOnly` key, so `runSource` neither recomputes it nor marks it `error`
when `a` fails (`:235-237`), and `refreshAll`'s derived loop (`:402-410`) skips it before checking the
parent frame (the failure today's python-transform branch at
`index.ts:265` would hit if a child existed). A source outside `snapshotOnly` that only *reads* the
rows of a snapshot-only one cannot exist: reading is depending.

**Server refresh never overwrites live host rows.** `A2UISurface.serverRefresh` (`:211`) merges the
returned `dataModel` over the visible one. The server returns a static source's stored snapshot
untouched (G4), so that merge skips every key of `staticSourceKeys(sources)` (TS twin of the Python
helper); the lane's rows and timestamps for those keys stand.

**Python.** The models, the JSON Schema and envelope validation accept the new kind. Execution does
not. A source is **static** for the server when it is a host source or depends on one, directly or
through other sources (`from`, `join.with`, `union.sources`). On a persisted surface:

| Lane | Static sources | Other sources |
|---|---|---|
| pin (`validate_for_persistence`) | must already carry a snapshot (`snapshot_at` set and `dataModel[<key>].rows` a list), else 422 `HOST_SOURCE_SNAPSHOT_REQUIRED`; no authorization call is made for them | as today |
| pin with `recipe_name` | any host source → 422 `HOST_SOURCE_RECIPE_BACKED` (§8 Q4) | as today |
| pin (`ensure_snapshot`) | untouched | as today |
| `/refresh` (linked lane) | rows and `snapshot_at` untouched; one warning per source, `source <key>: static` | as today |
| `/refresh` (recipe lane) | unreachable: such a surface cannot be pinned | as today |
| `/sources/{key}/data` | 404 `source_not_found`, decided **before** any authorization (a slug that joins a host source is static too — today it would be authorized and then fail with `data_stage`) | as today |

`execute_sources` refuses a host source; the service passes it only the non-static subset.
The renderer still fetches a pinned host source live when it has that host configured.

**Envelope validation of a host source** (`_validate_linked_sources`): the target-root, sibling-key
and `locked`-declared checks apply; the `conditions == derive_conditions(request)` check is skipped
(a host source has no `request`); the `transform.ref` manifest check **still applies**
(`TRANSFORM_REF_UNKNOWN`). A FilterBar `param` (and, after FEAT-967, a `dateRange` param's `from` /
`to`) that names a host source's `editable: false` parameter is `FILTER_PARAM_UNDECLARED` (§8 Q7);
slug sources keep today's rule.

**KPICard `trend` and `comparisonPeriod`** (G7). The catalog schema becomes

```python
_PATH_BINDING = {"type": "object", "required": ["path"], "additionalProperties": False,
                 "properties": {"path": {"type": "string"}}}
"trend": {"anyOf": [{"type": "string", "enum": ["up", "down", "flat"]}, _PATH_BINDING],
          "description": "…, or a binding to one."},
"comparisonPeriod": {"anyOf": [{"type": "string"}, _PATH_BINDING], "description": "…, or a binding to one."},
```

The binding branch is exactly `{"path": <string>}` — the only shape both consumers treat as a
binding (`isBinding` needs a string `path`, `a2ui-binding.ts:13`; the bake pass needs
`set(value) == {"path"}`, `baking.py:81`). Malformed objects are refused by the published schema but
by no runtime validator; they degrade safely (dropped, never rendered as text) — §8 Q9.

Effects, each verified against the code: `component_model("KPICard")` stops rejecting a binding
(`_python_type` maps a type-less `anyOf` to `Any`, `catalog/_model.py:87`; today it raises
`literal_error`); the conformance enum check still flags a literal `"sideways"` (`_violates_enum` reads
`anyOf` branches, `_conformance.py:149`) and already skips bindings (`_is_binding`, `:119`); the bake
pass already resolves every `{"path"}` before the static lanes lower (`baking.py:4`); `lower()` must
not stringify a binding that reached it unbaked (today `str(trend or "")` at `kpicard.py:281` would
print the dict, and `parrot_comparison_period` would carry it to `kpi_comparison_html`). The bundled
renderer already resolves every prop shallowly (`resolveProps`, `a2ui-binding.ts:67`); it narrows the
resolved values (`trend` ∈ up/down/flat, `comparisonPeriod` a string) instead of casting them. The
catalog version constant `PARROT_CATALOG_VERSION` (`catalog/base.py:56`) is bumped (minor: additive),
the artifact pair (`parrot_catalog.json` + `version.lock`) is regenerated from it, and consumers
re-vendor.

### Component Diagram

```
host application ── builds envelope ── parrot_data_sources:
                                         a: query_slug      ──► renderer ──► QuerySource
                                         b: host_endpoint   ──► renderer ──► POST hostBaseUrl + endpoint
                                         c: derived (from b) ─► renderer (DSL over b's frame)

POST /api/v1/ui/surfaces (pin)  ── b, c carry a snapshot ──► stored; server refreshes only a
                                ── b or c has no snapshot ─► 422 HOST_SOURCE_SNAPSHOT_REQUIRED
                                ── recipe_name + any host ─► 422 HOST_SOURCE_RECIPE_BACKED

embedding app ── hosts={id: {baseUrl, headers}} ──► <A2UISurface> ──► createLinkedLane(…, {hosts})
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `LinkedSource` union | extended | third member, discriminated by `kind` |
| `LinkedSources._check_keys` / `_python_terminal` | unchanged | both read `target` / `transform`, which the new model has |
| `_validate_linked_sources` | modified | target, sibling and `transform.ref` manifest checks apply; only the conditions check is skipped |
| `_validate_filter_params` (and FEAT-967's `_validate_date_range_param`) | modified | a host source's `editable: false` parameter is rejected; slug rule unchanged |
| `LinkedSurfaceService.validate_for_persistence` | modified | static sources need a snapshot; recipe-backed + host refused; authorization covers the rest |
| `LinkedSurfaceService.ensure_snapshot` / `refresh` | modified | run only the non-static subset |
| `LinkedSurfaceService.fetch_source` | modified | a static key answers 404 before authorization |
| `execute_sources` | modified | refuses host sources |
| `UISurfacesHandler` pin (`ui_surfaces.py:590`) | modified | passes `recipe_backed=req.recipe_name is not None` |
| `InfographicAuthoringMixin` publish (`bots/mixins/infographic_authoring.py:544`) | modified | passes `recipe_backed=recipe_name is not None` |
| `PublishSurfaceTool` fallback (`parrot_tools/ui_surfaces.py:247`) | modified | passes `recipe_backed=recipe_name is not None` |
| `PARROT_CATALOG_VERSION` (`catalog/base.py:56`) | modified | minor bump; source of the artifact title and lock |
| `contract/schema.json`, `ui/schemas/LinkedSources.json`, generated TS types | regenerated | from the models |
| renderer lane (`linked/index.ts`, `fetch.ts`, `types.ts`) | modified | host fetch, scheduling, `setParam`, dependent refresh, snapshot-only subgraph |
| `A2UISurface.svelte` | modified | `hosts` prop forwarded to the lane; server-refresh merge skips static keys |
| `KPICARD_SCHEMA` / `KPICardComponent.lower` (`catalog/parrot/kpicard.py`) | modified | `trend`, `comparisonPeriod` bindable; `lower()` never stringifies a binding |
| `parrot_catalog.json` + `version.lock` | regenerated | `python -m parrot.outputs.a2ui.catalog.export --write …`; version bump |
| `A2UINode.svelte` KPICard branch | modified | narrows resolved `trend` / `comparisonPeriod` |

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
HOST_SOURCE_RECIPE_BACKED = "HOST_SOURCE_RECIPE_BACKED"

# parrot.outputs.a2ui.linked.service.LinkedSurfaceService — keyword added, default keeps today's behaviour
async def validate_for_persistence(self, envelope, *, owner_pctx, recipe_backed: bool = False) -> None: ...
```

```ts
// ui linked lane
export function isHostEndpoint(src: LinkedSource): src is HostDataSource                       // types.ts
export function isSafeHostEndpoint(endpoint: unknown): endpoint is string                      // types.ts
export async function fetchHostSource(src, params, opts: { baseUrl: string; headers: () => HeadersInit; refresh?: boolean }): Promise<Row[]>   // fetch.ts
export class HostEndpointRejected extends Error                                                 // fetch.ts
export function staticSourceKeys(sources: LinkedSources): Set<string>                           // index.ts
export type HostConfig = { baseUrl: string; headers: () => HeadersInit }                        // index.ts
// LinkedLaneOptions gains:  hosts?: Record<string, HostConfig>
// A2UISurface.svelte props gain:  hosts?: Record<string, HostConfig>
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Model and schema | R7 | `ParamSpec`, `RefreshPolicy`, `TransformSpec`, `is_valid_pointer` checks of `LinkedDataSource` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py:207`; union — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py:281`; schema writer — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/schema.py:21`. Nothing describes a host-served source: Does NOT Exist `HostDataSource` (query: `grep -rn "host_endpoint\|HostDataSource" packages/*/src`) | G1, G3, G6, AC1–AC4, AC20 | 1 model, 4 validators, regenerated schema | ~60 |
| M2: Envelope validation | R6 | `_validate_linked_sources` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:624` (derived skip at `:727`, manifest check at `:738`); `_validate_filter_params` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:538` (locked check at `:587`) | G1, AC5, AC6, AC28, AC29 | the derived `continue` narrowed to the conditions check only (manifest check kept for hosts); one `editable` rule for host params in the FilterBar checks | ~15 |
| M3: Python lanes keep static | R7 | `validate_for_persistence` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:127`; `ensure_snapshot` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:154`; `refresh` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:187`; `fetch_source` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:250` (kind check at `:266`); `dependencies_of` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py:116`; `execute_sources` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py:318`; issue codes — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:96`; pin call — verified: `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py:590`; recipe refresh replaces the envelope — verified: `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py:663`, `:702`; other persistence callers — verified: `packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py:544` (stores `recipe_name` at `:557`), `packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py:247` (`:260`). No helper splits sources by executability: Does NOT Exist `static_source_keys` (query: `grep -rn "static_source_keys" packages/*/src`) | G4, AC7, AC8, AC21, AC22, AC26, AC27 | two constants, one helper, one guard, four filtered call sites, one keyword + three caller arguments (handler, mixin, tool) | ~80 |
| M4: Renderer lane | R7 | `fetchSourceData` pattern — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts:90`; `execute` branch — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts:262`; scheduling — verified: `index.ts:364`; `setParam` — verified: `index.ts:376`, `:381`; dependent refresh — verified: `index.ts:343`; `dependenciesOf` twin — verified: `index.ts:84`; type guards — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts:50`. Nothing fetches from a host: Does NOT Exist `fetchHostSource` (query: `grep -rn "fetchHostSource\|isHostEndpoint\|staticSourceKeys" packages/ai-parrot-server/ui/src`) | G2, G3, G5, G6, AC9–AC14, AC23–AC25, AC30 | 1 fetch function with origin checks, 2 guards, 1 helper, 1 option, snapshot-only set, 5 lane edits (incl. `derivedDependents`) | ~133 |
| M5: Contract fixtures | R6 | envelope fixtures — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/envelopes`; TS fixture loading pattern — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/dsl.test.ts:7` | AC2, AC15 | one envelope fixture, one shared endpoint case list | ~0 |
| M6: Documentation | R6 | both pages exist (`wiki/outputs/a2ui-linked-surfaces.md:45`, `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md:494`) | §10 | three sections, one table row | ~0 |
| M7: Surface wiring | R6 | `A2UISurface.svelte` props — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte:39`; lane options — verified: `A2UISurface.svelte:147`; server-refresh merge — verified: `A2UISurface.svelte:211` | G2, G4, AC31, AC32 | one optional prop forwarded; one merge filter; one static-source notice | ~20 |
| M8: KPICard bindable `trend` / `comparisonPeriod` | R6 | `KPICARD_SCHEMA` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py:27`, `:30`; `lower()` fallback — verified: `kpicard.py:281`, `:301`; `anyOf` → `Any` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_model.py:87`; enum check reads `anyOf` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_conformance.py:149`; renderer resolves every prop — verified: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/a2ui-binding.ts:67`, KPICard branch `A2UINode.svelte:220`, `:222`; artifact writer — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:380`, lock from the constant at `:376`; version constant — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:56`; binding shapes consumers accept — verified: `a2ui-binding.ts:13`, `baking.py:81` | G7, AC33–AC35 | one private binding schema, two schema entries widened, two guards in `lower()`, two narrowings in the renderer, version constant bumped, regenerated artifact, `_is_path_expr` string guard, `isPathOnlyBinding` + original-shape guard in `A2UINode` | ~32 |

Totals: 8 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 5 · new 3 · deferred 3 · est. new LOC ~337

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Model and schema | yes | Fields, defaults and every `endpoint` rule fixed in §2 and the skeleton | — |
| M2: Envelope validation | yes | Which checks apply, which is skipped and the `editable` rule fixed in §2 | — |
| M3: Python lanes keep static | no | — | Which sources count as static (transitive dependencies) and that no authorization or fetch is attempted for them is an access-control boundary; needs judgment against the service code |
| M4: Renderer lane | no | — | Credential handling in the browser: endpoint re-validation, origin checks before headers are obtained, redirect policy and the no-fallback snapshot subgraph need judgment against the existing lane code |
| M5: Contract fixture | yes | Fixture content follows the §2 example | — |
| M6: Documentation | yes | Pages and required content fixed in §10 | — |
| M7: Surface wiring | no | — | It is the trust boundary for `hosts` (who may supply credentials) and touches reactive Svelte state (`baseDataModel`) |
| M8: KPICard bindable props | yes | Exact schema entries (`_PATH_BINDING`), `lower()` guards, renderer narrowing, the version-bump order (constant → export CLI → test line 49) fixed in §2 and the skeleton | — |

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
      #   endpoint  — re.fullmatch(r"^(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,127}){1,32}$", value) (the §2 allow-list; no "%" at all, no
      #               segment starting with ".", no ":" "@" "?" "#" "\\" whitespace or non-ASCII)
      #   target    — non-empty absolute JSON pointer (same check as LinkedDataSource)
      #   locked    — every name is declared in params (same check as LinkedDataSource)
      #   transform — transform.python is not allowed
  ```
  The two schema files and the `.d.ts` are regenerated with the repository's existing commands
  (`python -m parrot.outputs.a2ui.linked.schema`, `python scripts/generate_ts_types.py`, `pnpm generate`),
  never edited by hand.

### Module 2: Envelope validation
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py`
- **Responsibility**: in `_validate_linked_sources`, a host source gets the target-root, sibling-key,
  `locked`-declared **and** `transform.ref` manifest checks, and skips only the
  `conditions == derive_conditions(request)` check. The derived `continue` at line 727 is NOT widened
  (that would also skip the manifest check at line 738): instead the conditions comparison is guarded
  by `isinstance(source, LinkedDataSource)`, and the derived `continue` stays as it is. The existing
  "derived parent uses a renderer-side transform ref" rule (line 692) applies unchanged to a host
  parent (§8 Q5). In `_validate_filter_params` (line 587 branch), a host source whose
  `params[name].editable is False` yields `FILTER_PARAM_UNDECLARED` ("… is not editable on source …");
  after FEAT-967 merges, `_validate_date_range_param` applies the same rule to `from`/`to`.
  Slug sources keep today's rule (G5).
- **Depends on**: M1.

### Module 3: Python lanes keep static
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py`,
  `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py` (one argument)
- **Responsibility**: keep host sources out of every server execution path while letting the surface
  be pinned, and refuse the one persisted shape (recipe-backed) whose refresh would bypass that.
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
    `warnings` for each static source; the all-failed rule counts executed sources only (a surface
    whose sources are all static returns no error status).
  - `fetch_source`: compute `static_source_keys(sources)` first; a static key returns
    `SourceFetchOutcome(key, error_status=404, error_code="source_not_found")` **before**
    `_assert_sources_allowed` is called — covers a slug that joins/unions a host source directly or
    transitively (today it passes the `LinkedDataSource` check at line 266, is authorized, and fails
    with `data_stage`).
  - `catalog/base.py`: `HOST_SOURCE_RECIPE_BACKED = "HOST_SOURCE_RECIPE_BACKED"`.
  - `validate_for_persistence(..., recipe_backed: bool = False)`: when `recipe_backed` and any source
    is a `HostDataSource`, raise `CatalogValidationError` with one issue per host source
    (`code=HOST_SOURCE_RECIPE_BACKED`) before any authorization. The recipe refresh lane
    (`ui_surfaces.py:663`→`:702`) replaces the stored envelope with the runner's output and never
    reaches this service, so refusing at pin is what keeps G4 true (§8 Q4).
  - **Every production caller passes the flag** — there are three persistence paths that store a
    `recipe_name`, not one (Codex round 2):
    - `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py:590` (pin handler):
      `recipe_backed=req.recipe_name is not None`; the existing `CatalogValidationError` → 422 mapping
      (lines 599-601) answers it.
    - `packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py:544` (`InfographicAuthoringMixin`
      publish path, which stores `recipe_name` at `:557`): `recipe_backed=recipe_name is not None`.
    - `packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py:247` (`PublishSurfaceTool` fallback,
      which stores `recipe_name` at `:260`): `recipe_backed=recipe_name is not None`.
    In both non-HTTP paths the raised `CatalogValidationError` propagates before `UISurfaceRecord` is
    built, so nothing is written. The keyword keeps its `False` default so the ~24 existing test calls
    stay unmodified (AC16); a fence test (`test_every_persistence_call_passes_recipe_backed`) parses
    `packages/*/src` with `ast` and fails on any `validate_for_persistence(` call without
    `recipe_backed=`, so a fourth path cannot silently reopen the hole.

### Module 4: Renderer lane
- **Path**: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts`,
  `.../linked/fetch.ts`, `.../linked/index.ts`
- **Responsibility**: fetch a host source safely and make it a first-class fetched source of the lane
  (schedule, params, dependent refresh, transforms), with a snapshot-only subgraph when its host is
  not configured.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```ts
  // types.ts
  /** Narrow a source to a host-served one (FEAT-972). */
  export function isHostEndpoint(src: LinkedSource): src is HostDataSource
  /** TS twin of HostDataSource's endpoint validator — same accept/reject cases (FEAT-972 G3). The
   *  descriptor may never have passed Python validation, so the lane re-checks it. */
  export function isSafeHostEndpoint(endpoint: unknown): endpoint is string

  // fetch.ts
  /** Raised before any request when the endpoint or the resolved URL fails the G3 checks. */
  export class HostEndpointRejected extends Error {}
  /** In order: isSafeHostEndpoint(src.endpoint) → build the URL with the URL parser from opts.baseUrl →
   *  url.origin === base origin and path under base path → ONLY THEN opts.headers() → POST {params,
   *  refresh?} with redirect: 'error' → res.url (when non-empty) has the base origin → rows of a 200,
   *  [] for a 204; a 404 throws SourceUnavailable(src.name); any check failure throws
   *  HostEndpointRejected and no request is made. */
  export async function fetchHostSource(
    src: HostDataSource, params: Record<string, unknown>,
    opts: { baseUrl: string; headers: () => HeadersInit; refresh?: boolean },
  ): Promise<Row[]>

  // index.ts
  export type HostConfig = { baseUrl: string; headers: () => HeadersInit };
  /** TS twin of static_source_keys: every host source plus its transitive dependents (via dependenciesOf). */
  export function staticSourceKeys(sources: LinkedSources): Set<string>
  // LinkedLaneOptions
  /** FEAT-972: where host-served sources fetch from, by host id. Own keys only; a baseUrl that is not
   *  absolute https (or http on localhost) is dropped. A source whose id is not here stays snapshot-only. */
  hosts?: Record<string, HostConfig>;
  ```
  Lane edits (all in `createLinkedLane`):
  - **Setup**: normalize `opts.hosts` (own keys, valid base URLs); compute `snapshotOnly` = unconfigured
    host sources + their transitive dependents (same propagation as `staticSourceKeys`).
  - **`execute`** (`:262`): a key in `snapshotOnly` reports `status: 'snapshot'` with its
    `lastSnapshotAt` and returns without touching `frames`; its cascade is suppressed (`runSource`
    treats it as "no new frame, no error" — dependents are themselves in `snapshotOnly`). A configured
    host source calls `fetchHostSource(src, overrides[key] ?? {}, {baseUrl, headers, refresh:
    forceRefresh || undefined})` then applies `transform.ops` / `transform.ref` exactly as the slug
    branch does. The derived `else` is reached only by derived sources. `isQuerySlug` stays false for a
    host source.
  - **`derivedDependents()`** (`:166`, skip condition `:172`): also `continue` for a key in
    `snapshotOnly`. This one exclusion covers both consumers — the recompute loop and the error
    propagation in `runSource` (`:235-237`) — for cascades that start at an executable source.
  - **`start()`** (`:364`): schedule every non-derived source not in `snapshotOnly` (slug or host);
    report `snapshot` once for each key in `snapshotOnly`.
  - **`setParam()`** (`:376`, `:381`): a host source is accepted; for it the name must be an own key
    of `params`, not in `locked`, and `params[name].editable !== false`; a key in `snapshotOnly` is
    ignored with a warning. Slug behaviour unchanged.
  - **`refreshSource()`** (`:343`): re-run every affected non-derived dependent not in `snapshotOnly`
    (was: query-slug only); a key in `snapshotOnly` is a no-op.
  - **`refreshAll()`** (`:397`): skips keys in `snapshotOnly` in both loops — in the derived loop
    (`:402-410`) before the missing-parent check that would report `error`; otherwise unchanged.
  - No other lane is ever tried for a host source (no QuerySource, no `/sources/{key}/data`).

### Module 5: Contract fixture
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/envelopes/linked_host_endpoint.json`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/host_endpoints.json`
- **Responsibility**: one envelope with a slug source, a host source and a view derived from the host
  source; and the shared `{"accept": [...], "reject": [...]}` endpoint case list that both
  `test_host_endpoint_rejects_addresses` and the `isSafeHostEndpoint` vitest load, so the Python and TS
  allow-lists cannot drift.
- **Depends on**: M1, M2.

### Module 6: Documentation
- **Path**: `wiki/outputs/a2ui-linked-surfaces.md`, `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md`
- **Responsibility**: §10.
- **Depends on**: M1–M5, M7, M8.

### Module 7: Surface wiring
- **Path**: `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte`
- **Responsibility**: the trusted entry point for host configuration, and a server refresh that never
  overwrites live host rows.
- **Depends on**: M4.
- **Interface Skeleton**:
  ```ts
  // A2UISurface.svelte — $props() gains (line 39):
  hosts?: Record<string, HostConfig>;   // from the embedding application only; never from envelope or config
  // createLinkedLane options (line 147) gain:  hosts,
  // serverRefresh merge (line 211): copy only keys NOT in staticSourceKeys(sources)
  // snapshot notice (line 239): for a key in staticSourceKeys(sources) the text is
  //   "{key}: saved data — as of {snapshotAt ?? 'never'} (live data is not available in this view)";
  //   every other `snapshot` key keeps today's "(save the surface to refresh live)" — saving never
  //   enables a host source, and a python-transformed source still is enabled by saving.
  ```
  `ChatBubble.svelte:1171` and `InfographicCanvas.svelte:358` are not modified: without `hosts` their
  host sources stay on the snapshot.

### Module 8: KPICard bindable `trend` and `comparisonPeriod`
- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/baking.py` (`_is_path_expr`, line 83 only),
  `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/a2ui-binding.ts` (`isPathOnlyBinding`),
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` (`PARROT_CATALOG_VERSION`, line 56 only),
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` (regenerated),
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` (regenerated),
  `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` (line 49),
  `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UINode.svelte`
- **Responsibility**: navigator-report-builder FEAT-37 Q5 — a KPI's arrow and comparison label follow
  its rows. Independent of M1–M7 (it serves host-fed KPIs but touches no linked code).
- **Depends on**: M3 for file order only (both edit `catalog/base.py`, disjoint lines 56 vs. after 96).
- **Interface Skeleton**:
  ```python
  # kpicard.py — KPICARD_SCHEMA (lines 27, 30-33)
  _PATH_BINDING = {"type": "object", "required": ["path"], "additionalProperties": False,
                   "properties": {"path": {"type": "string"}}}   # module-private, kpicard.py only
  "trend": {"anyOf": [{"type": "string", "enum": ["up", "down", "flat"]}, _PATH_BINDING],
            "description": "Direction the value moved: 'up' | 'down' | 'flat', or a binding to one."},
  "comparisonPeriod": {"anyOf": [{"type": "string"}, _PATH_BINDING],
                       "description": "Optional label for the baseline period the delta compares against (FEAT-527), or a binding to one."},
  # Exactly the shape both consumers recognise: the browser's isBinding needs a string `path`
  # (a2ui-binding.ts:13) and the bake pass needs `set(value) == {"path"}` (baking.py:81).
  # defaultPeriod description (line 88): "(not a binding, like `trend`)" → "(not a binding)".
  # KPICARD_INSTRUCTIONS (line 155): add that `trend` and `comparisonPeriod` may be {"path"} bindings.
  # lower(): a trend that is not a str is treated as absent for the Text fallback (line 281: never
  #   str(dict)) and for parrot_trend / parrot_sentiment; a comparisonPeriod that is not a str is not
  #   emitted as parrot_comparison_period (line 301). Baked envelopes are unaffected (bake resolves first).
  # Malformed bindings ({"path": 123}, {"path": "/x", "extra": 1}): the published schema rejects them
  #   (it is what producers and vendored validators read), but no runtime validator applies the anyOf —
  #   component_model maps it to Any (_model.py:87) and validate_envelope does no JSON-Schema type check
  #   (verified: comparisonPeriod=5 validates today). Effective behaviour is a safe degrade, pinned by
  #   tests, and it needs two consumer guards (Codex round 3 — without them the claim was false):
  #   (a) baking.py:83 `_is_path_expr` additionally requires isinstance(value["path"], str) — today
  #       {"path": 123} IS treated as a binding and _resolve_scoped_pointer (functions.py:414) raises
  #       AttributeError before the try block. With the guard the dict is a literal (the same rule the
  #       browser's isBinding already applies, a2ui-binding.ts:13), the bake passes it through, and
  #       lower() drops it (not a str). Generic, not KPICard-only: parity between the two binding
  #       recognisers. {"path": "/x", "extra": 1} is already a literal for the bake (set != {"path"}).
  #   (b) A2UINode (below) guards the ORIGINAL prop before resolution, because the browser's isBinding
  #       accepts extra keys and would resolve {"path": "/x", "extra": 1} to a valid "up".
  #   No new schema validator (§8 Q9).
  ```
  ```ts
  // a2ui-binding.ts — new, next to isBinding (line 13)
  /** Exactly {"path": string} — the shape the bake pass treats as a binding (baking.py _is_path_expr). */
  export function isPathOnlyBinding(v: unknown): v is Binding
  ```
  ```svelte
  <!-- A2UINode.svelte KPICard branch (lines 220, 222): check the ORIGINAL prop shape, then narrow -->
  <!-- kpiProp(raw, resolvedValue): raw must be a literal string or isPathOnlyBinding(raw), else undefined -->
  trend={(() => { const v = kpiProp(properties.trend, resolved.trend); return v === 'up' || v === 'down' || v === 'flat' ? v : undefined; })()}
  comparison_period={kpiProp(properties.comparisonPeriod, resolved.comparisonPeriod)}
  <!-- kpiProp is a local function in A2UINode's <script>: returns resolvedValue when it is a string and
       raw is a string or a path-only binding; undefined otherwise. -->
  ```
  **Version bump, in this order.** The version is not read from `version.lock`: it is the constant
  `PARROT_CATALOG_VERSION` (`catalog/base.py:56`), which the exporter writes into both the artifact
  title and the lock (`export.py:376`). So M8 (1) bumps that constant one minor step from whatever
  `dev` holds at implementation time (`"1.1.0"` → `"1.2.0"` today); (2) runs
  `python -m parrot.outputs.a2ui.catalog.export --write
  packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json`, never hand-editing
  the pair; (3) changes `test_export_artifact.py:49` from
  `== f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.1.0"` to the first equality only
  — the literal would fail on any bump, and the baseline comparison is the guard's job
  (`scripts/a2ui/check_catalog_version.py`, exercised by `test_version_bump_tied_to_schema_hash`). The
  bootstrap fixtures at `:147`/`:156`/`:190` use an explicit `"1.1.0"` and stay as they are. Consumers
  (navigator-svelte, navigator-report-builder) re-vendor with `scripts/a2ui/revendor.py` after release.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_host_source_parses` | M1 | the §2 example validates and round-trips by alias |
| `test_host_endpoint_rejects_addresses` | M1 | parametrized: `https://x/y`, `//x/y`, `x/y`, `/a/../b`, `/a/./b`, `/.hidden`, `/a?b=1`, `/a#b`, `/a b`, `/a\\b`, `javascript:alert(1)`, `/a:b`, `/@evil/x`, `/ä`, `/a/`, `/` and every percent form — `/.%2e%2fadmin`, `/%2e%2e/x`, `/%2E%2E/x`, `/a%2fb`, `/a%2Fb`, `/a%5cb`, `/a%00`, `/%252e%252e/x`, `/a%` — are all rejected; `/reports/42/sources/sales/data`, `/v1/x_y-z~1.json` are accepted |
| `test_host_source_rejects_python_transform` | M1 | `transform.python` raises |
| `test_host_source_locked_must_be_declared` | M1 | a locked name missing from `params` raises |
| `test_schema_has_host_endpoint_kind` | M1 | the exported schema lists three kinds and matches the committed `schema.json` |
| `test_envelope_with_host_source_validates` | M2 | `validate_envelope` (TOOL origin) accepts the M5 fixture |
| `test_host_source_target_root_checked` | M2 | a host source whose target root is neither in `dataModel` nor bound yields `DATA_SOURCE_INVALID` |
| `test_host_source_skips_conditions_check_only` | M2 | a host source (no `request`/`conditions`) raises no conditions issue |
| `test_host_source_ref_checked_against_manifest` | M2 | a host source with an unknown `transform.ref` yields `TRANSFORM_REF_UNKNOWN`, as a slug source does |
| `test_derived_from_host_with_ref_rejected` | M2 | a derived source whose host parent uses `transform.ref` yields `DATA_SOURCE_INVALID` (§8 Q5) |
| `test_filterbar_param_on_host_source` | M2 | a FilterBar `param` naming a host source's declared, editable parameter is accepted; a locked one is rejected |
| `test_filterbar_param_host_not_editable` | M2 | a host parameter with `editable: false` (not in `locked`) yields `FILTER_PARAM_UNDECLARED`; the same shape on a slug source is still accepted (G5) |
| `test_host_id_pattern` | M1 | `host` defaults to `default`; `Report Builder`, `https://x`, `a/b` and an empty string are rejected |
| `test_static_source_keys_is_transitive` | M3 | host `b`, `c` derived from `b`, `d` joining `c`, slug `a` → `{b, c, d}` |
| `test_persistence_requires_snapshot_for_static` | M3 | a host source (or a view over it) without a snapshot raises `HOST_SOURCE_SNAPSHOT_REQUIRED`; with snapshots it passes |
| `test_persistence_never_authorizes_static` | M3 | the guard is called for the slug source only |
| `test_persistence_recipe_backed_host_rejected` | M3 | `recipe_backed=True` with a host source raises `HOST_SOURCE_RECIPE_BACKED` before any guard call; `recipe_backed=True` without one behaves as today |
| `test_every_persistence_call_passes_recipe_backed` (`test_service.py`) | M3 | `ast` scan of `packages/*/src`: every `validate_for_persistence(` call passes `recipe_backed=`; mutation-checked by deleting the keyword from one of the three callers (goes RED) |
| `test_mixin_recipe_backed_host_source_not_stored` (`tests/bots/test_publish_surface_mixin_linked.py`) | M3 | `InfographicAuthoringMixin` publish with `recipe_name` and a host source raises `CatalogValidationError` (`HOST_SOURCE_RECIPE_BACKED`); the store's save is never called |
| `test_tool_recipe_backed_host_source_not_stored` (`parrot_tools` `tests/test_publish_surface_tool_linked.py`) | M3 | `PublishSurfaceTool` fallback with `recipe_name` and a host source: same error, no store write |
| `test_ensure_snapshot_skips_static` | M3 | static rows and `snapshot_at` are byte-identical after the call; the slug source is executed |
| `test_refresh_keeps_static_and_warns` | M3 | static rows untouched, one `static` warning each; a surface with only static sources returns no error status |
| `test_fetch_source_static_is_404_without_authorization` | M3 | parametrized: the host key, a derived child, a slug that `join`s the host directly, a slug that `union`s a view over it (transitive) → 404 `source_not_found`, zero `authorize_source` calls, zero QuerySource calls |
| `test_execute_sources_refuses_host_source` | M3 | `ValueError` naming the key |
| `isSafeHostEndpoint mirrors Python` (vitest, `types.test.ts`) | M4 | the same accept/reject table as `test_host_endpoint_rejects_addresses` (loaded from one shared parametrisation list in the M5 fixture directory, `contract/fixtures/host_endpoints.json`, so the two sides cannot drift), plus `.attacker.example/collect`, `@evil.example/x`, a non-string |
| `encoded traversal never reaches fetch` (vitest, `fetch.test.ts`) | M4 | base `https://trusted.example/api`, raw-JSON descriptors with `/.%2e%2fadmin`, `/%2e%2e/admin`, `/a%2f..%2fadmin`, `/%252e%252e/admin`: `fetch` not called, `headers()` not called, status `error`; and a stubbed URL parser that normalises the path makes the exact-pathname check fail (defence in depth) |
| `host endpoint rejected in the browser` (vitest, `fetch.test.ts`) | M4 | descriptors given as raw JSON (never through Python): for every rejected endpoint, `fetch` is not called **and** `headers()` is not called; the source reports `error` and keeps its rows |
| `host final URL origin checked` (vitest) | M4 | a base URL with a path keeps the request under it; a response whose `res.url` has another origin is not read (error); the request carries `redirect: 'error'` |
| `fetchHostSource posts params only` (vitest) | M4 | body is `{params}`; `refresh: true` only when asked; URL is base + endpoint via the URL parser |
| `fetchHostSource 204 and 404` (vitest) | M4 | 204 → `[]`; 404 → `SourceUnavailable` |
| `host source without its host configured stays on snapshot` (vitest) | M4 | no `hosts`, a `host` id missing from it (including `constructor`, `__proto__`), or a non-https base URL: no fetch; status `snapshot` |
| `snapshot-only subgraph` (vitest) | M4 | unconfigured host `b` → derived `c` → derived `d`, and slug `e` joining `b`, all with snapshots: no fetch, every key reports `snapshot` with its own `snapshot_at`, rows unchanged, no `error`, `refreshSource`/`setParam` on any of them is a no-op |
| `snapshot-only cascade from an executable parent` (vitest) | M4 | slug `a`, unconfigured host `b`, derived `d` with `from: a` and a `join` with `b` (snapshots present): make `a`'s fetch fail → `d` keeps its rows and `snapshot_at` and stays `snapshot` (no `error` update); make `a` succeed → `d` is not recomputed; `refreshAll()` with `a` failing → `d` still `snapshot` |
| `host id selects the base URL` (vitest) | M4 | two sources with different `host` ids hit their own base URL and headers; no `host` uses `default` |
| `host source applies ops and feeds a derived view` (vitest) | M4 | rows after `transform.ops`; a derived child recomputes |
| `host source never calls QuerySource` (vitest) | M4 | the QuerySource fetch stub is not called for a host source, with or without `opts.hosts` |
| `host source is scheduled` (vitest, fake timers) | M4 | `on_mount` fetches once at `start()`; `interval` re-fetches per tick; `manual` waits for `refreshAll` (sends `refresh: true`) |
| `setParam re-fetches a host source` (vitest) | M4 | an editable override reaches the next request body; a locked name, an undeclared name and an `editable: false` name are ignored with no request |
| `refreshSource reaches host dependents` (vitest) | M4 | a configured host source that `join`s slug `a`: `refreshSource('a')` re-fetches the host source after `a` |
| `shared fixture drives the lane` (vitest, `index.test.ts`) | M5 | loads `contract/fixtures/envelopes/linked_host_endpoint.json` from disk (pattern of `dsl.test.ts:7`), runs `getDataSources` + `createLinkedLane` with a stubbed fetch, and the host + derived keys reach `ready` |
| `HostDataSource type contract` (vitest typecheck, `linked/host-types.test-d.ts`) | M1, M5 | a literal copy of the fixture's host descriptor `satisfies HostDataSource` and `LinkedSources` with no cast; `expectTypeOf<HostDataSource['kind']>().toEqualTypeOf<'host_endpoint'>()`; a descriptor without `endpoint` is a `@ts-expect-error` |
| `hosts prop reaches the lane` (vitest, `A2UISurface.linked.test.ts`) | M7 | `<A2UISurface hosts={…}>` with the fixture envelope makes one POST to the configured base URL with that host's headers; without `hosts`, no request and the static-source notice ("live data is not available in this view", never "save the surface to refresh live"); a python-transformed slug source in the same surface without a `persistedSurfaceId` keeps the "save the surface" text |
| `server refresh keeps live host rows` (vitest, `A2UISurface.linked.test.ts`) | M7 | after the lane loaded live rows for host `b` and derived `c`, a `/refresh` response carrying older rows for `b`, `c` and fresh rows for slug `a` updates `a` only; `b`/`c` rows and their status timestamps are unchanged |
| `test_kpicard_trend_and_comparison_period_accept_binding` | M8 | `component_model("KPICard")` validates `trend: {"path": …}` and `comparisonPeriod: {"path": …}` (today: `literal_error` / `string_type`); literals still validate |
| `test_kpicard_binding_schema_is_path_string_only` | M8 | with `jsonschema` against `KPICARD_SCHEMA["properties"][prop]`: `{"path": "/k/t"}` valid; `{"path": 123}`, `{"path": "/k/t", "extra": 1}`, `{"call": "x"}`, `{}` invalid — for both props |
| `test_kpicard_malformed_binding_degrades` | M8 | `bake_envelope` + `lower()` with `trend: {"path": 123}` and with `{"path": "/k/t", "extra": 1}` where `/k/t` resolves to `"up"` (and the same for `comparisonPeriod` → `"vs Q2"`): no exception, no Text containing the dict, no `parrot_trend` / `parrot_comparison_period` emitted |
| `test_bake_non_string_path_is_literal` (`test_baking_v1.py`) | M8 | `bake_envelope` on a component prop `{"path": 123}` no longer raises `AttributeError` and leaves the dict as is; `_has_live_binding` is false for it; a `{"path": "/x"}` binding still resolves (mutation: revert the `isinstance` guard → RED) |
| `test_kpicard_trend_literal_still_enum_checked` | M8 | `validate_envelope` still reports `INVALID_PROP_VALUE` for `trend: "sideways"`; no finding for a bound `trend` |
| `test_kpicard_lower_never_stringifies_binding` | M8 | `lower()` with unbaked bound `trend` / `comparisonPeriod`: no Text whose text contains `'path'`, no `parrot_trend` / `parrot_comparison_period` dict; with literals the golden is unchanged |
| `test_kpicard_bound_props_bake_then_lower` | M8 | `bake_envelope` + `lower()` with `trend` / `comparisonPeriod` bound to `/k/…` yield the same tree as the literal values |
| `test_committed_artifact_is_fresh`, `test_lock_is_consistent_with_the_artifact`, `test_version_bump_tied_to_schema_hash` (existing) | M8 | the regenerated pair matches the schema and `PARROT_CATALOG_VERSION` |
| `test_artifact_validates_and_carries_the_version` (existing, line 49 edited) | M8 | title equals `f"parrot-catalog@{PARROT_CATALOG_VERSION}"`; the hard-coded `"parrot-catalog@1.1.0"` comparison is removed (the guard owns the baseline comparison) |
| `KPICard bound trend and comparisonPeriod` (vitest, `A2UINode.test.ts`) | M8 | bindings resolve to the arrow and the "vs …" label; changing `dataModel` changes both; a resolved `trend` of `"sideways"` or a non-string `comparisonPeriod` renders neither; malformed bindings `{"path": 123}` and `{"path": "/k/t", "extra": 1}` **with `/k/t` = `"up"` / `"vs Q2"`** render neither (the extra-keys case is the one that proves the original-shape guard) |
| `isPathOnlyBinding` (vitest, `a2ui-binding.test.ts`) | M8 | true for `{path: "/x"}`; false for `{path: 1}`, `{path: "/x", extra: 1}`, `{call: "f"}`, arrays, `null` |

### Integration Tests

| Test | Description |
|---|---|
| `test_pin_surface_with_host_source` | `POST /api/v1/ui/surfaces` with the M5 fixture (snapshots present) is stored; without the host snapshot it answers 422 with `HOST_SOURCE_SNAPSHOT_REQUIRED` |
| `test_pin_recipe_backed_host_source_rejected` | the same POST with `recipe_name` set answers 422 with `HOST_SOURCE_RECIPE_BACKED`; nothing is stored; no guard call |
| `test_source_data_static_key_404` | `POST /api/v1/ui/surfaces/{id}/sources/{host_key}/data` and `…/{slug_joining_host}/data` answer 404 with no authorization call |

### Validation Contract

tests:
- packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_models.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_linked_schema.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_contract_envelopes.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_linked.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_validate_filterbar_params.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_service.py
- packages/ai-parrot/tests/outputs/a2ui/linked/test_executor.py
- packages/ai-parrot/tests/outputs/a2ui/test_components_card_kpicard_timeline_form.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
- packages/ai-parrot/tests/outputs/a2ui/test_baking_v1.py
- packages/ai-parrot/tests/bots/test_publish_surface_mixin_linked.py
- packages/ai-parrot-tools/tests/test_publish_surface_tool_linked.py
- packages/ai-parrot-server/tests/handlers/test_ui_surfaces_linked_handler.py
- packages/ai-parrot-server/tests/handlers/test_ui_surfaces_source_data.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_runtime.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_types.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_refresh.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_surface.py
- packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_host_types.py
markers: none

### Test Data / Fixtures

- Python tests extend the existing linked and KPICard test modules listed above.
- Vitest cases extend `linked/fetch.test.ts`, `linked/index.test.ts`, `linked/types.test.ts`,
  `A2UISurface.linked.test.ts` and `A2UINode.test.ts`; the existing `test_vitest_a2ui_linked_*.py`
  wrappers already run them (`A2UINode.test.ts` runs under `test_vitest_a2ui_linked_surface.py`).
- One new type-level suite, `linked/host-types.test-d.ts`, run by one new wrapper
  `packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_host_types.py` calling
  `run_vitest("--typecheck.only", "src/lib/components/agents/canvas/a2ui/linked/host-types.test-d.ts")`.
  `typescript` is already a devDependency (`ui/package.json:78`); no new dependency. The `/sdd-task`
  contract must confirm the vitest 4 flag spelling before use.
- The M5 fixture is the shared example for both sides: Python validates it; vitest loads the same file.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `LinkedSources` accepts a source with `kind: "host_endpoint"` and the fields of §2.
- [ ] **AC2** — An `endpoint` that does not match the §2 allow-list is rejected by the model (every
      case of `test_host_endpoint_rejects_addresses`, including every percent-encoded and
      double-encoded separator or traversal) **and** by the renderer's `isSafeHostEndpoint`, from one
      shared case list, independently of each other.
- [ ] **AC3** — `transform.python` on a host source is rejected.
- [ ] **AC4** — `contract/schema.json`, `ui/schemas/LinkedSources.json` and the generated TS types are
      regenerated and committed; the schema drift test passes.
- [ ] **AC5** — `validate_envelope` accepts a tool-origin envelope that mixes slug, host and derived sources.
- [ ] **AC6** — A FilterBar `param` may target a host source's declared, unlocked, editable parameter.
- [ ] **AC7** — Pinning a surface whose static sources all carry a snapshot succeeds and makes no
      authorization or QuerySource call for them; if one lacks a snapshot the answer is 422 with
      `HOST_SOURCE_SNAPSHOT_REQUIRED`.
- [ ] **AC8** — `execute_sources` refuses a host source.
- [ ] **AC9** — The renderer fetches a host source with `POST <hostBaseUrl><endpoint>` (URL built
      with the URL parser) and a body of `{"params": …}`.
- [ ] **AC10** — When the source's host id is not configured in the renderer, it makes no request
      for that source **or any source that depends on it**; all of them show their snapshot with status
      `snapshot`, never `error`.
- [ ] **AC11** — The renderer never sends a host source's request to QuerySource, and never sends a
      slug source's request to the host.
- [ ] **AC12** — `transform.ops` / `transform.ref` apply to host rows, and a derived source can use a
      host source without `transform.ref` as its parent (a `ref` parent stays rejected, §8 Q5).
- [ ] **AC13** — `on_mount` and `interval` scheduling, manual refresh (`refresh: true`), FilterBar
      re-fetch through `setParam`, and re-fetch as a dependent in `refreshSource` work for a host source.
- [ ] **AC14** — A 404 from the host is shown as "unavailable".
- [ ] **AC15** — The fixture `linked_host_endpoint.json` validates in Python; vitest loads the same
      file and drives the lane to `ready`; the vitest typecheck suite `host-types.test-d.ts` compiles
      the fixture's host descriptor against the generated `HostDataSource` / `LinkedSources` types with
      no cast.
- [ ] **AC16** — Every existing linked test passes unmodified (surfaces without a host source are unchanged).
- [ ] **AC17** — The tests in the Validation Contract pass; `ruff check` is clean on the touched Python files.
- [ ] **AC18** — Both wiki pages document the kind and the KPICard bindable props (`parrot sdd techwiki check`).
- [ ] **AC20** — `host` accepts only an identifier (`^[a-z][a-z0-9_-]{0,63}$`), defaults to `default`,
      and the renderer uses it only as a key into its own configuration.
- [ ] **AC21** — A view derived from a host source, at any depth, is static for the server.
- [ ] **AC22** — `/refresh` on a pinned surface leaves static sources' rows and `snapshot_at` unchanged,
      refreshes the others, and reports one warning per static source.
- [ ] **AC23** — The request to the host carries only the viewer's overrides of parameters that are
      declared, not locked and not `editable: false`; never defaults or locked values.
- [ ] **AC24** — For a descriptor received as raw JSON (never validated by Python) whose `endpoint`
      fails the path rule, the renderer makes no request and never calls the host's `headers()`.
- [ ] **AC25** — The renderer sends a host request only when the resolved URL's origin equals the
      configured base URL's origin and its pathname equals exactly base path + endpoint; it sends with
      `redirect: 'error'` and does not read a response whose final URL has another origin.
- [ ] **AC26** — `/sources/{key}/data` for any static key (host, derived from it, or a slug that joins
      or unions one, at any depth) answers 404 `source_not_found` with no authorization call.
- [ ] **AC27** — Persisting an envelope that has a host source together with `recipe_name` is refused
      with `HOST_SOURCE_RECIPE_BACKED` and stores nothing, on all three persistence paths (HTTP pin →
      422, `InfographicAuthoringMixin`, `PublishSurfaceTool`); a fence test fails on any production
      `validate_for_persistence(` call without `recipe_backed=`.
- [ ] **AC28** — A host source's `transform.ref` is checked against the manifest (`TRANSFORM_REF_UNKNOWN`);
      only the conditions check is skipped for it.
- [ ] **AC29** — A FilterBar `param` (and, after FEAT-967, a `dateRange` `from`/`to`) naming a host
      source's `editable: false` parameter is `FILTER_PARAM_UNDECLARED`; slug sources are unchanged.
- [ ] **AC30** — An unconfigured host source and its transitive dependents are never scheduled,
      fetched or computed, and `setParam` / `refreshSource` on them make no request; a cascade that
      starts at an executable source (success, failure, or `refreshAll`) never recomputes them and never
      reports them as `error`.
- [ ] **AC31** — `A2UISurface` accepts an optional `hosts` prop, forwards it to `createLinkedLane`,
      and takes it from no other place (envelope, `config`); a static source on snapshot shows a notice
      that does not tell the viewer to save the surface.
- [ ] **AC32** — A server `/refresh` response never overwrites the rows of a static key in the
      visible data model; slug keys are merged as today.
- [ ] **AC33** — KPICard `trend` and `comparisonPeriod` accept exactly `{"path": <string>}` in the
      catalog schema (no other keys, no non-string path) and are not rejected by
      `component_model("KPICard")`; a literal `trend` outside up/down/flat is still reported
      (`INVALID_PROP_VALUE`); a malformed binding (non-string `path`, or extra keys even when the path
      resolves to a valid value) is never rendered and never raises — in the bake + `lower()` lanes
      and in the bundled renderer.
- [ ] **AC34** — The bundled renderer resolves bound `trend` / `comparisonPeriod` and re-renders them
      when the data model changes; `lower()` never emits a binding dict as text or as
      `parrot_trend` / `parrot_comparison_period`.
- [ ] **AC35** — `PARROT_CATALOG_VERSION` (`catalog/base.py:56`) is bumped to a version strictly
      greater than `dev`'s; `parrot_catalog.json` and `version.lock` are regenerated from it with the
      export CLI; `test_export_artifact.py:49` no longer pins `1.1.0`;
      `scripts/a2ui/check_catalog_version.py` passes.
- [ ] **AC19** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds); the only files outside `linked/`
      are `A2UISurface.svelte`, `A2UINode.svelte`, `a2ui-binding.ts`, `kpicard.py`, `baking.py` (one guard), the catalog artifact pair,
      `catalog/__init__.py`, `catalog/base.py` (constants + version), `ui_surfaces.py` (handler, one
      argument), `bots/mixins/infographic_authoring.py` (one argument),
      `parrot_tools/ui_surfaces.py` (one argument), `test_export_artifact.py` (line 49) and the new
      `host-types.test-d.ts` + its wrapper. `examples/a2ui/static/linked.js` is NOT modified (§8 Q10).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> Verified against `789b14d6a9` (`dev`, 2026-12-04, rev 0.3 re-verification). `/sdd-task` MUST re-run
> every anchor — and re-run the `catalog/__init__.py` anchors after FEAT-967 merges (see Worktree Strategy).

### Verified Imports

```python
from parrot.outputs.a2ui.linked.models import LinkedSources          # verified: packages/ai-parrot/src/parrot/outputs/a2ui/linked/schema.py:10
from parrot.outputs.a2ui.linked.executor import ERROR_STATUS, execute_sources   # verified: packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:262 (also :156, :191; function-local)
from parrot.outputs.a2ui.catalog import ProducerOrigin, validate_envelope       # verified: packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py:130 (function-local)
from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedSources  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:648 (function-local; M2 adds LinkedDataSource here)
from parrot.outputs.a2ui.catalog._model import component_model                  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/_model.py:152
from parrot.outputs.a2ui.baking import bake_envelope                            # verified: packages/ai-parrot/src/parrot/outputs/a2ui/baking.py:36 (__all__)
```
```ts
import { postQuery, queryUrl, QuerySourceHttpError } from '$lib/api/querysource';   // verified: .../linked/fetch.ts:2
import { fetchSource, fetchSourceData, SourceUnavailable } from './fetch';           // verified: .../linked/index.ts:19
import { isDerived, isQuerySlug } from './types';                                   // verified: .../linked/index.ts:22
import { resolveProps } from './a2ui-binding';                                      // verified: .../a2ui/A2UINode.svelte:8
import { createLinkedLane, currentParams, LINKED_LANE_CONTEXT, FILTER_CONTEXT } from './linked';   // verified: .../a2ui/A2UISurface.svelte:21-29
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py
_CFG = ConfigDict(extra="forbid", populate_by_name=True)                 # line 13
class ParamSpec(BaseModel):                                               # line 19   (editable: bool = True at line 26 — enforced nowhere today)
class SourceRequest(BaseModel):                                           # line 30
class RefreshPolicy(BaseModel):                                           # line 43
class PythonTransform(BaseModel):                                         # line 178
class TransformSpec(BaseModel):                                           # line 192  (exactly one of ops / ref / python)
class LinkedDataSource(BaseModel):                                        # line 207  kind: Literal["query_slug"]
class DerivedDataSource(BaseModel):                                       # line 241  kind: Literal["derived"]
LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource], Field(discriminator="kind")]   # line 281
class LinkedSources(RootModel[dict[str, LinkedSource]]):                  # line 284
    # _default_kind: a kind-less descriptor is "derived" when it has "from", else "query_slug"
    # _check_keys:   source key == target root token (so dataModel key == source key)
    # _python_terminal: reads src.transform on every source

# packages/ai-parrot/src/parrot/outputs/a2ui/linked/schema.py
SCHEMA_PATH = Path(__file__).parent / "contract" / "schema.json"          # line 16
def export_json_schema() -> dict[str, Any]:                                # line 19
def write_json_schema(path: Path | None = None) -> Path:                   # line 31

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py
PARROT_CATALOG_VERSION: Final[str] = "1.1.0"                             # line 56 — export.py:376 writes it into title + lock
DATA_SOURCES_NOT_ALLOWED_FOR_LLM = "DATA_SOURCES_NOT_ALLOWED_FOR_LLM"      # line 92
DATA_SOURCE_INVALID = "DATA_SOURCE_INVALID"                                # line 96
TRANSFORM_REF_UNKNOWN = "TRANSFORM_REF_UNKNOWN"                            # line 99

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py
FILTER_PARAM_UNDECLARED = "FILTER_PARAM_UNDECLARED"                        # line 523
def _validate_filter_params(...)                                           # line 538  (locked check :587, params check :595 — no editable check)
def _validate_linked_sources(...)                                          # line 624
#     derived branch "parent uses a renderer-side transform ref"           # line 692-697
#     if isinstance(source, DerivedDataSource):                            # line 727
#         continue  # no request/conditions/ref on a derived source …      # line 728 — skips BOTH checks below
#     conditions == derive_conditions(request) check                        # line 729-737
#     if source.transform is not None and source.transform.ref is not None: # line 738 — manifest check

# packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py
class RefreshOutcome(BaseModel):                                           # line 44
class SourceFetchOutcome(BaseModel):                                       # line 54
class LinkedSurfaceService:                                                # line 79
    async def _assert_sources_allowed(...)                                 # line 99   (reads src.tenant / src.slug on non-derived sources)
    async def validate_for_persistence(self, envelope: CreateSurface, *, owner_pctx: "PermissionContext") -> None:   # line 127
    async def ensure_snapshot(self, envelope, *, owner_pctx) -> dict[str, Any]:   # line 154
    async def refresh(...)                                                 # line 187
    async def fetch_source(...)                                            # line 250  (only non-LinkedDataSource → 404 at :266; a slug joining a host passes, is authorized at :270, runs alone)

# packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py
def dependencies_of(src: LinkedSource) -> list[str]:                       # line 116
def execution_order(sources) -> tuple[list[str], dict[str, str]]:          # line 130
async def execute_sources(...)                                             # line 318

# packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py  (one argument added at :590)
class UISurfacesHandler(BaseView):                                         # line 328
#   pin: if has_data_sources(envelope): … await service.validate_for_persistence(envelope, owner_pctx=owner_pctx)   # lines 587-590
#        except CatalogValidationError → 422 "Invalid linked envelope"     # lines 599-601
#        record carries recipe_name=req.recipe_name                        # line 618
#   refresh: if record.recipe_name is None: linked lane                    # line 663
#            else RecipeRunner → self.store.update_envelope(surface_id, envelope_dump, merged_params)   # line 702
#   source data: recipe_name set → 404; else service.fetch_source(...)     # lines 771, ~785

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py
KPICARD_SCHEMA: dict[str, Any] = {                                         # line 20
#   "trend": {"type": "string", "enum": ["up", "down", "flat"]},          # line 27
#   "comparisonPeriod": {"type": "string", …},                             # line 30-33
KPICARD_INSTRUCTIONS = (                                                   # line 152
class KPICardComponent:                                                    # line 227
    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:   # line 233
#   text=_as_text(delta) if delta is not None else str(trend or ""),      # line 281
#   if props.get("comparisonPeriod") is not None:                          # line 301

# packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py
#   if linked: … await service.validate_for_persistence(envelope_model, owner_pctx=owner_pctx)   # line 544
#   UISurfaceRecord(…, recipe_name=recipe_name, …)                       # line 557

# packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py  (PublishSurfaceTool)
#   if has_data_sources(envelope_model): … await service.validate_for_persistence(envelope_model, owner_pctx=owner_pctx)   # line 247
#   UISurfaceRecord(…, recipe_name=recipe_name, …)                       # line 260

# packages/ai-parrot/src/parrot/outputs/a2ui/baking.py
def _is_path_expr(value) -> bool:  # set(value) == {"path"}              # line 81-83

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py
def main(argv: Sequence[str] | None = None) -> int:                        # line 380  (--write PATH / --check PATH)
```
```ts
// packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts
export function isQuerySlug(src: LinkedSource): src is LinkedDataSource   // line 50  ((src.kind ?? 'query_slug') === 'query_slug')
export function isDerived(src: LinkedSource): src is DerivedDataSource    // line 55
export function getDataSources(surface: CreateSurface): LinkedSources | null   // line 63 — `return raw as LinkedSources` at :68, no validation
// .../linked/fetch.ts
export class SourceUnavailable extends Error                              // line 6
export async function fetchSource(src, conditions, opts: { baseUrl; headers; maxFetchRows? }): Promise<Row[]>
export async function fetchSourceData(src, key, params, opts: {...}): Promise<Row[]>   // line 90
// .../linked/index.ts
export interface LinkedLaneOptions {                                       // line 51
  baseUrl: string;
  surface?: { baseUrl: string; surfaceId?: string; shareToken?: string; headers: () => HeadersInit };   // line 57
export function dependenciesOf(source: LinkedSource): string[]             // line 84
export function createLinkedLane(sources, opts): LinkedLane                // line 156
//   derivedDependents(key): skip `if (affected.has(d) || failed.has(d) || !isDerived(sources[d])) continue;`   // line 166, 172
//   runSource: !ready → onUpdate(error) for every derived dependent      // line 235-237
//   execute: if (isQuerySlug(src)) {                                      // line 262 ; else-branch is the derived case
//            python branch without surfaceId returns true with NO frame   // line 265-268
//            derived: frames[src.from] === undefined → TransformError      // line 295-296
//   refreshSource: re-runs only isQuerySlug dependents                    // line 343
//   start: if (!isQuerySlug(src)) continue                                // line 364
//   setParam: if (!isQuerySlug(src)) return / locked-or-undeclared check   // lines 376, 381
//   refreshAll: every non-derived, then derived                           // line 397
// .../a2ui/A2UISurface.svelte
//   $props(): envelope, persistedSurfaceId, transformsBase, shareToken     // lines 34-39
//   createLinkedLane(resolved, {… surface: {…} …})                        // lines 143-147
//   serverRefresh: baseDataModel = { ...baseDataModel, ...structuredClone(surface.dataModel) }   // line 211
// .../a2ui/a2ui-binding.ts
export function resolveProps(props, dataModel): Record<string, unknown>   // line 67 — shallow, every prop
// .../a2ui/A2UINode.svelte
//   let resolved = $derived(resolveProps(properties, dataModel));          // line 39
//   trend={resolved.trend as 'up' | 'down' | 'flat' | undefined}           // line 220
//   comparison_period={resolved.comparisonPeriod as string | undefined}    // line 222
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `HostDataSource` | `LinkedSource` union | union member | `linked/models.py:281` |
| static filter | `validate_for_persistence`, `ensure_snapshot`, `refresh`, `fetch_source` | `static_source_keys` | `linked/service.py:127`, `:154`, `:187`, `:250` |
| recipe refusal | pin handler, authoring mixin, publish tool | `recipe_backed=` keyword | `handlers/ui_surfaces.py:590`, `bots/mixins/infographic_authoring.py:544`, `parrot_tools/ui_surfaces.py:247` |
| snapshot-only exclusion | `derivedDependents` (recompute + error propagation) | skip condition | `linked/index.ts:172`, `:235-237` |
| host refusal | `execute_sources` | early raise | `linked/executor.py:318` |
| `fetchHostSource` | renderer `execute` | new branch before the derived `else` | `linked/index.ts:262` |
| host scheduling / params / dependents | `start`, `setParam`, `refreshSource` | widened kind checks | `linked/index.ts:364`, `:376`, `:381`, `:343` |
| `hosts` | `A2UISurface` → `createLinkedLane` | prop → option | `A2UISurface.svelte:39`, `:147` |
| static merge filter | `serverRefresh` | `staticSourceKeys` | `A2UISurface.svelte:211` |
| bindable KPI props | `KPICARD_SCHEMA`, `lower()`, `A2UINode` | schema `anyOf`; guards; narrowing | `kpicard.py:27`, `:30`, `:281`, `:301`; `A2UINode.svelte:220`, `:222` |

### Does NOT Exist (Anti-Hallucination)

- ~~`HostDataSource`~~, ~~`host_endpoint`~~, ~~`HOST_SOURCE_SNAPSHOT_REQUIRED`~~, ~~`HOST_SOURCE_RECIPE_BACKED`~~,
  ~~`static_source_keys`~~, ~~`recipe_backed`~~, ~~`fetchHostSource`~~, ~~`HostEndpointRejected`~~,
  ~~`isHostEndpoint`~~, ~~`isSafeHostEndpoint`~~, ~~`staticSourceKeys`~~, ~~`HostConfig`~~,
  ~~`LinkedLaneOptions.hosts`~~, ~~`A2UISurface` prop `hosts`~~, ~~`_PATH_BINDING`~~ (private, `kpicard.py`), ~~`isPathOnlyBinding`~~, ~~`kpiProp`~~ (local to `A2UINode.svelte`), ~~`contract/fixtures/host_endpoints.json`~~ — added by this feature
  (query: `grep -rn "host_endpoint\|HostDataSource\|static_source_keys\|HOST_SOURCE_\|fetchHostSource\|isSafeHostEndpoint\|staticSourceKeys\|HostConfig" packages/*/src packages/ai-parrot-server/ui/src` → 0 hits at `789b14d6a9`).
  Round 3: `grep -rn "isPathOnlyBinding\|kpiProp\|host_endpoints.json" packages/*/src packages/ai-parrot-server/ui/src` → 0 hits at `342f696a12`.
- ~~a `lane`, `endpoint` or `url` field on `LinkedDataSource`~~ — it has none; the only routing field is `tenant`.
- ~~a source kind for a dataset, an entity, SQL or a URL~~ — only `query_slug` and `derived` exist today.
- ~~a parrot-server endpoint that proxies a host source~~ — not built; server lanes never run host sources.
- ~~a host base URL or host registry on the Python side~~ — the id is resolved only by the renderer.
- ~~a host registry in `$lib/config`~~ — `config` (`ui/src/lib/config.ts:51`) has `apiBaseUrl` and no host map; none is added.
- ~~`rb_data_plane` in ai-parrot~~ — that extension is navigator-report-builder's own and is not read here.
- ~~runtime validation of descriptors in `getDataSources`~~ — it casts (`types.ts:68`); the lane must check what it uses.
- ~~an `editable` check anywhere in the linked lanes~~ — `ParamSpec.editable` is declared (`models.py:26`) but neither `_conditions_for`, `setParam` nor `_validate_filter_params` reads it; this feature reads it for host sources only.
- ~~a `typecheck` / `tsc` / `svelte-check` script~~ in `ui/package.json` — `typescript` is a devDependency (`:78`); vitest's `--typecheck.only` is the only type gate this feature adds.
- ~~a generated TS type for catalog components~~ — KPICard props are untyped `Record<string, unknown>` after `resolveProps`; nothing to regenerate on the TS side for M8.
- ~~a binding schema constant for "path only"~~ — `_DYNAMIC_STRING` (`catalog/parrot/_interactions.py:113`) also admits `{"call"}` and a bare string; M8 writes its two `anyOf`s inline rather than reuse it.
- The else-branch of `execute` in `index.ts` assumes every non-slug source is derived; it must not be
  reached by a host source.
- ~~a catalog version read from `version.lock`~~ — the lock is an output; the source of truth is
  `PARROT_CATALOG_VERSION` (`catalog/base.py:56`).
- ~~JSON-Schema type validation of component props in `validate_envelope`~~ — it does not run one
  (`KPICard.comparisonPeriod = 5` validates today); `anyOf` shapes are enforced only by the published
  schema and by consumers' degrade paths.
- ~~unknown-kind handling in `examples/a2ui/static/linked.js`~~ — its `else` branch assumes `derived`
  (`:303-306`).

### Edit Sites (Blueprint Anchors)

Verified against: `789b14d6a9` (`grep -cF` on each verbatim anchor).

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py` | MODIFY | `LinkedSource = Annotated[Union[LinkedDataSource, DerivedDataSource], Field(discriminator="kind")]` | `models.py:281` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/__init__.py` | MODIFY | `    DerivedDataSource,` | `__init__.py:12` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/schema.json` | MODIFY (regenerated) | — | — | — |
| `packages/ai-parrot-server/ui/schemas/LinkedSources.json` | MODIFY (regenerated) | — | — | — |
| `packages/ai-parrot-server/ui/src/lib/types/generated/LinkedSources.d.ts` | MODIFY (regenerated) | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | `DATA_SOURCE_INVALID = "DATA_SOURCE_INVALID"` | `base.py:96` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | `    from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedSources` | `__init__.py:648` (FEAT-967: `:854`, inside `_validate_linked_sources`) | 1 on `dev`; **2 on FEAT-967** (`:735` in `_validate_filter_sources`, `:854`) — anchor by enclosing function |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | `            continue  # no request/conditions/ref on a derived source (its model already enforces ops-only)` | `__init__.py:728` (FEAT-967: `:934`) | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | `            elif name in source.locked:` | `__init__.py:587` (FEAT-967: `:596`) | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY (after FEAT-967 only) | `        if endpoint in source.locked:` | FEAT-967 `:645` (absent on `dev`) | 0 on `dev`, 1 on FEAT-967 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` | MODIFY | `    async def validate_for_persistence(self, envelope: CreateSurface, *, owner_pctx: "PermissionContext") -> None:` | `service.py:127` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` | MODIFY | `    async def ensure_snapshot(self, envelope: dict[str, Any], *, owner_pctx: "PermissionContext") -> dict[str, Any]:` | `service.py:154` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` | MODIFY | `    async def refresh(` | `service.py:187` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/service.py` | MODIFY | `        if not isinstance(src, LinkedDataSource):` | `service.py:266` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py` | MODIFY | `def dependencies_of(src: LinkedSource) -> list[str]:` | `executor.py:116` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/executor.py` | MODIFY | `async def execute_sources(` | `executor.py:318` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py` | MODIFY | `                await service.validate_for_persistence(envelope, owner_pctx=owner_pctx)` | `ui_surfaces.py:590` | 1 |
| `packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py` | MODIFY | `            await service.validate_for_persistence(envelope_model, owner_pctx=owner_pctx)` | `infographic_authoring.py:544` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/ui_surfaces.py` | MODIFY | `            await service.validate_for_persistence(envelope_model, owner_pctx=owner_pctx)` | `parrot_tools/ui_surfaces.py:247` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY (M8) | `PARROT_CATALOG_VERSION: Final[str] = "1.1.0"` | `base.py:56` | 1 |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY (M8) | `    assert document["title"] == f"parrot-catalog@{PARROT_CATALOG_VERSION}" == "parrot-catalog@1.1.0"` | `test_export_artifact.py:49` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `        if (affected.has(d) \|\| failed.has(d) \|\| !isDerived(sources[d])) continue;` | `index.ts:172` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/types.ts` | MODIFY | `export function isDerived(src: LinkedSource): src is DerivedDataSource {` | `types.ts:55` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/fetch.ts` | MODIFY | `export async function fetchSourceData(` | `fetch.ts:90` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `  surface?: { baseUrl: string; surfaceId?: string; shareToken?: string; headers: () => HeadersInit };` | `index.ts:57` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `      if (isQuerySlug(src)) {` | `index.ts:262` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `        if (dependent !== key && affected.has(dependent) && isQuerySlug(sources[dependent])) {` | `index.ts:343` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `        if (!isQuerySlug(src)) continue; // derived: computed by the parent's cascade, never scheduled` | `index.ts:364` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `      if (!isQuerySlug(src)) {` | `index.ts:376` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/index.ts` | MODIFY | `      if ((src.locked ?? []).includes(name) \|\| !Object.prototype.hasOwnProperty.call(src.params ?? {}, name)) {` | `index.ts:381` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte` | MODIFY | `	}: { envelope: A2UIEnvelope; persistedSurfaceId?: string; transformsBase?: string; shareToken?: string } = $props();` | `A2UISurface.svelte:39` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte` | MODIFY | `				surface: { baseUrl: config.apiBaseUrl, surfaceId: persistedSurfaceId, shareToken, headers: getAuthHeaders },` | `A2UISurface.svelte:147` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte` | MODIFY | `		if (surface?.dataModel) baseDataModel = { ...baseDataModel, ...structuredClone(surface.dataModel) };` | `A2UISurface.svelte:211` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | `        "trend": {"type": "string", "enum": ["up", "down", "flat"]},` | `kpicard.py:27` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | `        "comparisonPeriod": {` | `kpicard.py:30` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | `                "binding, like `trend`). Defaults to 'report'."` | `kpicard.py:88` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | ``    "`comparisonPeriod` (e.g. 'vs Q2'), `higherIsBetter` (false when up is bad "`` | `kpicard.py:155` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | `                    text=_as_text(delta) if delta is not None else str(trend or ""),` | `kpicard.py:281` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/kpicard.py` | MODIFY | `        if props.get("comparisonPeriod") is not None:` | `kpicard.py:301` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` | MODIFY (regenerated) | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/baking.py` | MODIFY (M8, round 3) | `    return isinstance(value, dict) and set(value) == {"path"}` | `baking.py:83` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/a2ui-binding.ts` | MODIFY (M8, round 3: add `isPathOnlyBinding` after it) | `export function isBinding(v: unknown): v is Binding {` | `a2ui-binding.ts:13` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UISurface.svelte` | MODIFY (M7, round 3: static-source notice) | `						{key}: saved data — as of {status.snapshotAt ?? 'never'} (save the surface to refresh live)` | `A2UISurface.svelte:239` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/version.lock` | MODIFY (regenerated from `PARROT_CATALOG_VERSION`, never by hand) | `"version": "1.1.0"` | `version.lock:3` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UINode.svelte` | MODIFY | `		trend={resolved.trend as 'up' \| 'down' \| 'flat' \| undefined}` | `A2UINode.svelte:220` | 1 |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/A2UINode.svelte` | MODIFY | `		comparison_period={resolved.comparisonPeriod as string \| undefined}` | `A2UINode.svelte:222` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/envelopes/linked_host_endpoint.json` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/outputs/a2ui/linked/contract/fixtures/host_endpoints.json` | CREATE | — | — | — |
| `packages/ai-parrot-server/ui/src/lib/components/agents/canvas/a2ui/linked/host-types.test-d.ts` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/ui/test_vitest_a2ui_linked_host_types.py` | CREATE | — | — | — |
| `wiki/outputs/a2ui-linked-surfaces.md` | MODIFY | `### Source kinds` | `a2ui-linked-surfaces.md:45` | 1 |
| `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` | MODIFY | ``| `KPICard` | `value`, `delta` (scalar or `{path}`), `trend`, `unit`, `comparisonPeriod` |`` | `a2ui-dashboard-widget-renderer-guide.md:494` | 1 |
| `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` | MODIFY | `## 9. Not in scope, and what it would take` | `a2ui-dashboard-widget-renderer-guide.md:582` | 1 |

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
- A host source is a fetched source like a slug source in every lane step (schedule, `setParam`,
  dependent refresh); review each `isQuerySlug(` call site in `linked/index.ts`, not only `execute`.
- The renderer never trusts Python to have validated a descriptor: anything it uses for a request
  (endpoint, host id, params) it checks itself.

### Known Risks / Gotchas

- **Credential exposure.** The renderer attaches the viewer's credentials to the host request. Four
  checks, all in the browser and all before `headers()` is called, keep a crafted envelope from
  redirecting them: the path rule (`isSafeHostEndpoint`), URL-parser construction, an origin + base
  path comparison, and `redirect: 'error'` with a final-URL origin check. Python validation alone is
  not enough: an envelope can reach `A2UISurface` without it (`getDataSources` casts). Any future
  relaxation of the `endpoint` rule is a security change.
- **`hosts` is a trust boundary.** Whoever renders `A2UISurface` with `hosts` decides where the
  viewer's credentials go. Nothing in the envelope, the URL or `config` may populate it.
- **Other renderers — no automatic degradation (compatibility limitation).** A renderer that predates
  this kind is NOT guaranteed to show the snapshot. The in-repo example lane treats every non-slug
  source as derived (`examples/a2ui/static/linked.js:303-306`): a host source reads
  `frames[src.from]` (undefined) and reports an error when it is refreshed or a sibling needs its
  frame; navigator-svelte and external renderers are unknown until they implement the lane. So a
  producer (navigator-report-builder) emits `host_endpoint` sources only to renderers it knows
  implement this spec (the bundled `A2UISurface` after release, its own renderer); the example lane is
  not changed by this feature (§8 Q10). The contract fixture is the reference for implementers.
- **Server lanes that assume two kinds.** `_assert_sources_allowed` and `_run_source` read slug
  fields on every non-derived source. They must only ever receive the non-static subset; do not add
  host branches there.
- **A pinned host widget goes stale.** Its rows are the ones stored at pin time until a renderer
  with that host configured fetches live. `snapshot_at` tells the viewer how old they are.
- **A snapshot is trusted as given.** The server cannot check that the rows of a static source came
  from the host; they are whatever the pinning user's envelope carried, as for any baked surface.
- **Host id as an object key.** The renderer must test own keys only, so an id such as
  `constructor` cannot resolve to an inherited property (the pattern already excludes `__proto__`).
- **`ParamSpec.editable` was dead until now.** No lane read it. This feature enforces it for host
  sources only, so slug surfaces cannot change behaviour (G5); enforcing it for slugs is a separate
  decision.
- **Snapshot-only must not cascade into an error.** Today the python-transform branch returns "ready"
  without a frame (`index.ts:265`); copying that for a host source would make a derived child throw on
  `frames[parent]` (`index.ts:296`). The `snapshotOnly` set exists to avoid exactly that.
- **KPICard bindings and the static lanes.** The HTML/PDF/Teams lanes bake bindings before lowering;
  `lower()` only has to not stringify a binding that arrives unbaked. A bound `trend` that resolves
  to something other than up/down/flat renders no arrow in the bundled UI and raises nothing at
  validation time (bindings are not resolved by validation).
- **Catalog version.** Any change to `KPICARD_SCHEMA` changes the artifact hash; the trusted-baseline
  guard (`scripts/a2ui/check_catalog_version.py`) fails unless `PARROT_CATALOG_VERSION`
  (`catalog/base.py:56`) is bumped and the pair regenerated. Rebase onto `dev` before bumping: another
  feature may have bumped it.
- **`user_objects.py` uses another `kind` vocabulary** (dataset descriptors), unrelated to this union.
- **Vendored copies.** navigator-report-builder vendors `LinkedSources.json` and the catalog artifact;
  it re-vendors both after this feature is released (`scripts/a2ui/revendor.py`).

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
- **Module dependency graph**: M2 → M1; M3 → M1; M4 → M1 (generated types); M5 → M1, M2;
  M7 → M4; M6 → M1–M5, M7, M8; M8 → M3 (file order only). M2, M3 and M4 can run concurrently after M1;
  M8 runs after M3 (shared `catalog/base.py`, see below).
- **Shared files**: one — `catalog/base.py`. M3 adds `HOST_SOURCE_SNAPSHOT_REQUIRED` /
  `HOST_SOURCE_RECIPE_BACKED` after line 96; M8 changes only `PARROT_CATALOG_VERSION` at line 56.
  Disjoint hunks, but the M3 and M8 tasks must run sequentially in the feature worktree (M3 first,
  then M8 rebases), never as parallel sub-worktrees. Everything else is single-owner:
  `A2UISurface.svelte` (M7) and `A2UINode.svelte` (M8) are different files; `catalog/__init__.py` is
  M2 only; `kpicard.py`, `test_export_artifact.py` and the catalog artifact are M8 only.
- **Exclusive resources**: the generated linked schema and TS type files are written only by M1; the
  catalog artifact pair (`parrot_catalog.json`, `version.lock`) only by M8.
- **Cross-feature dependencies — FEAT-972 is implemented after FEAT-967 merges into `dev`.**
  FEAT-967 (`feat-FEAT-967-a2ui-filterbar-catalog-gate`, not merged) edits
  `catalog/__init__.py` (+211 lines) and `catalog/base.py` (+17). Checked with
  `git diff origin/dev...feat-FEAT-967-a2ui-filterbar-catalog-gate`:
  - M2 anchors move but stay unique, except the function-local import: `elif name in source.locked:`
    587 → 596; `_validate_linked_sources` 624 → 830; derived `continue` 728 → 934; manifest check
    738 → 944; `from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedSources`
    648 → 854 **and a second copy appears at 735** (FEAT-967's `_validate_filter_sources`) — anchor
    it by enclosing function.
  - FEAT-967 adds `_validate_date_range_param` (`:614`, locked/declared check at `:645`), which M2 must
    extend with the host `editable` rule (AC29). It also adds `_validate_filter_sources`, which treats
    a host source as a lane and needs no change (it reads only `transform.python`).
  - `catalog/base.py`: FEAT-967 inserts after line 138; this spec's anchor (`:96`) does not move.
  - FEAT-967 does not change `parrot_catalog.json` / `version.lock` (gate closed), `kpicard.py`,
    `A2UINode.svelte` or any `linked/` file, so M1, M3–M8 are unaffected.
  - `/sdd-task` must re-run every `catalog/__init__.py` anchor against `dev` after the merge.

---

## Consequences

<!-- decision-audit: input_digest=sha256:f7f07cd1762a34016aa09b95e65f4cd06775c9defed2392a7551386cc3535fce evaluation_digest=sha256:bd0425c7c6d26b92c355bd21bbde491cff63e63af23dbead2dc35337a82186ef rules_version=1 status=pass -->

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
  "evaluation_digest": "sha256:bd0425c7c6d26b92c355bd21bbde491cff63e63af23dbead2dc35337a82186ef",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:f7f07cd1762a34016aa09b95e65f4cd06775c9defed2392a7551386cc3535fce",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:09c16b152ee1b315d1bbe5a2bdd8e75f48bdde1f95d0722a744b9c7454939166",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **Q1** — Pinning a surface with a host source. **Resolved 2026-12-04 (the maintainers): allowed as a
  static snapshot the server never refreshes; refused with 422 when the host source carries no
  snapshot rows.**
- [x] **Q2** — Parameters sent to the host. **Resolved 2026-12-04 (the maintainers): only the viewer's
  overrides; the host applies defaults and locked values.**
- [x] **Q3** — Several hosts. **Resolved 2026-12-04 (the maintainers): yes, by identifier (`host`),
  resolved by the renderer's own configuration.**
- [x] **Q4** — What happens to a recipe-backed surface (`recipe_name` set) whose envelope contains a
  host source? Its `/refresh` runs the recipe and replaces the whole stored envelope
  (`ui_surfaces.py:663`→`:702`), bypassing the static-snapshot rule. Recommended: refuse at pin with 422
  `HOST_SOURCE_RECIPE_BACKED` (applied in this revision) because no recipe produces host sources today,
  and adapting the recipe lane to merge stored static snapshots into a freshly generated envelope is a
  second refresh path to keep correct for no current consumer. — *Owner: the maintainers* **Resolved 2026-12-04 (the maintainers): recommendation accepted.**
- [x] **Q5** — May a host source that uses `transform.ref` have `derived` children? Recommended: no —
  keep the existing rule that a derived parent may not use a renderer-side `ref`
  (`catalog/__init__.py:692`, applied in this revision) because the same rule already binds slug
  parents, a host can apply that transform server-side and return final rows, and lifting it only for
  hosts would split the rule by kind. — *Owner: the maintainers* **Resolved 2026-12-04 (the maintainers): recommendation accepted.**
- [x] **Q6** — How does the bundled renderer receive the trusted `hosts` configuration? Recommended: an
  optional `hosts` prop on `A2UISurface`, set only by the embedding application (applied in this
  revision) because it keeps the credential decision with the code that owns the credentials, adds no
  global/env registry an envelope could steer, and leaves the in-repo callers (`ChatBubble`,
  `InfographicCanvas`) on snapshots until someone decides they should call a host. Alternative
  considered: a `config.a2uiHosts` map from `PUBLIC_*` env (one registry per deployment). —
  *Owner: the maintainers* **Resolved 2026-12-04 (the maintainers): recommendation accepted.**
- [x] **Q7** — Should `editable: false` be enforced? §2 already said "declared, editable"; the lanes
  never read `editable`. Recommended: enforce it for host sources only — in the renderer's `setParam`,
  in the request body, and as `FILTER_PARAM_UNDECLARED` in FilterBar validation (applied in this
  revision) — because it is the documented contract for the new kind, while enforcing it for slug
  sources would change existing surfaces (G5) and deserves its own decision. — *Owner: the maintainers* **Resolved 2026-12-04 (the maintainers): recommendation accepted.**
- [x] **Q8** — Redirect policy for host requests. Recommended: `redirect: 'error'` plus a final-URL
  origin check (applied in this revision) because a data POST has no legitimate reason to redirect and
  a followed redirect is the remaining path for credentials to leave the configured origin; a host
  that needs to move its endpoint changes its own `baseUrl`. — *Owner: the maintainers* **Resolved 2026-12-04 (the maintainers): recommendation accepted.**
- [x] **Q9** — Should a malformed KPICard binding (`{"path": 123}`, extra keys) be rejected at
  validation time? Recommended: no new validator — publish the exact `{"path": <string>}` schema and
  rely on the safe degrade, made real by two consumer guards (round 3: `_is_path_expr` requires a
  string `path`; `A2UINode` checks the original prop is a literal or a path-only binding) — bake passes
  it through, `lower()` and `A2UINode` drop it; pinned by tests
  (applied in this revision) because `validate_envelope` type-checks no prop today (a literal
  `comparisonPeriod: 5` passes), so a KPICard-only check would be an inconsistent one-off; a general
  schema-type pass for catalog props is its own feature. — *Owner: the maintainers* **Resolved 2026-12-04 (the maintainers): recommendation accepted.**
- [x] **Q10** — Should this feature make `examples/a2ui/static/linked.js` (and, by extension, other
  pre-existing renderers) degrade a host source to its snapshot? Recommended: no — state it as a
  compatibility limitation and require producers to emit host sources only to renderers that implement
  this spec (applied in this revision) because the example is a demo lane outside the product, the
  external renderers are not in this repository, and a generic unknown-kind guard there would be a
  second implementation of the snapshot-only rule to keep in sync. — *Owner: the maintainers* **Resolved 2026-12-04 (the maintainers): recommendation accepted.**

---

## 9. Design Research Cross-Check

> Model: Codex (OpenAI `codex exec`, adversarial spec review) · Review 2026-12-04 against `dev`
> `789b14d6a9`, verdict NO APROBABLE · each finding re-verified against the code by Claude before
> disposition.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| 1 | Credential protection relies on validation the browser never runs; `.attacker.example/collect` concatenates into another host (blocker) | CONFIRM | `getDataSources` casts without validating (`types.ts:68`); string concatenation of base + endpoint yields a different host. Endpoint re-check, URL-parser construction, origin/path check before `headers()`, `redirect: 'error'`, final-URL check | §1 G3; §2 "The renderer enforces the path rule itself"; M4 skeleton; §4 browser tests; AC2, AC24, AC25; §7; §8 Q8 |
| 2 | A branch in `execute` does not give host sources scheduling, params or dependent refresh (major) | CONFIRM | `start()` schedules only `isQuerySlug` (`index.ts:364`); `setParam` returns for non-slug (`:376`); `refreshSource` re-runs only slug dependents (`:343`) | §2 lane table; M4 lane edits; §4 scheduling / setParam / refreshSource tests; AC13; §6 Edit Sites `index.ts:343/364/376/381` |
| 3 | The bundled renderer has no way to receive `hosts` (major) | CONFIRM | `A2UISurface` props are `envelope, persistedSurfaceId, transformsBase, shareToken` (`:39`) and its `createLinkedLane` call passes no hosts (`:143-147`) | §2 "Trusted host configuration"; new M7; §4 `hosts prop reaches the lane`; AC31, AC19; §8 Q6 |
| 4 | `fetch_source` does not 404 every static source; a slug joining a host is authorized and fails `data_stage` (major) | CONFIRM | Only `not isinstance(src, LinkedDataSource)` returns 404 (`service.py:266`); a joining slug passes, is authorized (`:270`) and runs alone → `data_stage` (`executor.py:141`) | §2 lanes table; M3 `fetch_source` bullet; §4 `test_fetch_source_static_is_404_without_authorization`, `test_source_data_static_key_404`; AC26 |
| 5 | Recipe refresh bypasses the static-snapshot protection (major) | CONFIRM | With `recipe_name` the handler runs the recipe and stores its envelope (`ui_surfaces.py:663`, `:702`); the linked service is never called | §2 lanes table; M3 `recipe_backed`; handler one-argument edit; §4 tests; AC27; Non-Goals; §8 Q4 |
| 6 | Widening the derived `continue` also skips the `transform.ref` manifest check (major) | CONFIRM | The `continue` at `catalog/__init__.py:727-728` precedes both the conditions check and the manifest check at `:738`; the derived-from-ref rule is at `:692` | §2 envelope validation; M2 rewritten (guard only the conditions check); §4 ref tests; AC12, AC28; §8 Q5 |
| 7 | "Declared and unlocked" is not "editable" (major) | CONFIRM | `ParamSpec.editable` (`models.py:26`) is read by no lane; `setParam` (`index.ts:381`) and `_validate_filter_params` (`:587`) check only declared/locked, contradicting §2's "editable" | §2 wire table + lane table; M2; M4 `setParam`; §4 tests; AC6, AC23, AC29; §7; §8 Q7 |
| 8 | Copying the python-transform snapshot branch breaks derived views without a configured host (major) | CONFIRM | That branch returns `true` with no frame (`index.ts:265-268`); the cascade then runs the child, which throws on `frames[parent]` undefined (`:295-296`) | §2 "Snapshot-only subgraph"; M4 `snapshotOnly`; §4 `snapshot-only subgraph`; AC10, AC30; §7 |
| 9 | Server refresh overwrites live host rows with stale snapshots (major) | CONFIRM | `serverRefresh` merges the whole returned `dataModel` (`A2UISurface.svelte:211`) and the server returns static snapshots untouched by design | §1 G4; §2 "Server refresh never overwrites live host rows"; M7; §4 `server refresh keeps live host rows`; AC32 |
| 10 | AC15 has no real TS compatibility check (minor) | CONFIRM | The wrapper runs `vitest run` only (`tests/ui/_vitest.py:19`), no typecheck is configured (`vitest.config.ts:37`), and `ui/package.json` has no `tsc`/`svelte-check` script | §4 fixture-driven vitest + `host-types.test-d.ts` via `--typecheck.only` and a new wrapper; Validation Contract; AC15 |

Summary (round 1): **10** confirmed · **0** rejected · **0** escalated (five confirmed fixes carry a
behaviour choice, applied with a recommendation and listed as §8 Q4–Q8).

> Model: Codex review round 2, 2026-12-04 · against `dev` `dcc7ce65e0` (rev 0.3), verdict NO APROBABLE
> (0 blocker, 3 major, 2 minor) · each finding re-verified against the code by Claude.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| R2-1 | Recipe rejection only covers the HTTP handler; the authoring mixin and the publish tool also persist `recipe_name` (major) | CONFIRM | `InfographicAuthoringMixin` calls `validate_for_persistence` at `infographic_authoring.py:544` and stores `recipe_name` at `:557`; `PublishSurfaceTool` at `parrot_tools/ui_surfaces.py:247` / `:260`; with the `False` default both would persist the forbidden pair | M3 (three callers + `ast` fence test), §2 integration table, §4 mixin/tool/fence tests, Validation Contract, AC27, AC19, §6 Edit Sites; frontmatter `projects` gains `ai-parrot-tools`; Q4 decision unchanged |
| R2-2 | Snapshot-only subgraph not protected from cascades that start at an executable parent (major) | CONFIRM | `runSource` marks every `derivedDependents(key)` as `error` when `key` fails (`index.ts:235-237`) without calling `execute`; a derived `d` with `from: a` (slug) and `join` with an unconfigured host is in both sets; `refreshAll`'s derived loop (`:402-410`) has the same path | §2 snapshot-only paragraph, M4 (`derivedDependents` exclusion + `refreshAll` both loops), §4 mixed-dependency vitest, AC30, §6 Edit Site `index.ts:172` |
| R2-3 | Catalog version bump not implementable: version is a constant in `base.py`, and a test pins `1.1.0` (major) | CONFIRM | `PARROT_CATALOG_VERSION = "1.1.0"` at `catalog/base.py:56`, written into title + lock by `export.py:376`; `test_export_artifact.py:49` asserts the literal `"parrot-catalog@1.1.0"`; rev 0.3 gave `base.py` only to M3 and declared no shared files | M8 path + bump order, Worktree Strategy (shared `base.py`, M3 → M8 sequential), §4 test rows, AC35, §6 Edit Sites `base.py:56`, `test_export_artifact.py:49`, Does NOT Exist, §7 |
| R2-4 | Binding branch `{"type":"object","required":["path"]}` admits shapes consumers read differently (minor) | CONFIRM | Browser `isBinding` needs a string `path` (`a2ui-binding.ts:13`); bake needs `set(value) == {"path"}` (`baking.py:83`); `component_model` maps the `anyOf` to `Any` (`_model.py:87`) and `validate_envelope` type-checks no prop | §2 schema (`_PATH_BINDING` with `additionalProperties: false`, `path: string`), M8 skeleton, §4 schema + degrade negative tests, AC33, §8 Q9 |
| R2-5 | Automatic snapshot degradation in other renderers is not guaranteed (minor) | CONFIRM | The example lane treats any non-slug as derived and reads `frames[src.from]` (`examples/a2ui/static/linked.js:303-306`) | §7 "Other renderers" rewritten as a compatibility limitation, AC19 (example not modified), Does NOT Exist, §8 Q10 |

Summary (round 2): **5** confirmed · **0** rejected · **0** escalated (two carry a behaviour choice,
applied with a recommendation as §8 Q9–Q10; Q4–Q8 unchanged).

> Model: Codex review round 3, 2026-12-04 · against `dev` `bda653d500` (rev 0.4), verdict NO APROBABLE
> (0 blocker, 3 major, 1 minor) · each finding re-verified against the code by Claude.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| R3-1 | The bake does not degrade `{"path": 123}` safely (major) | CONFIRM | `_is_path_expr` (`baking.py:83`) checks only `set(value) == {"path"}`; `_resolve_value` (`:127`) then calls `_resolve_scoped_pointer` (`functions.py:414`, `expr.startswith("/")`) → `AttributeError`; rev 0.4's "bake passes it through" was false | M8 guard in `baking.py:83` (string `path` required — parity with the browser's `isBinding`), §4 bake test with a non-string path, AC33, §6 Edit Site, Q9 wording |
| R3-2 | A binding with extra keys renders in the browser (major) | CONFIRM | `isBinding` (`a2ui-binding.ts:13`) accepts any object with a string `path`, so `resolveBinding` (`:56`) resolves `{"path": "/x", "extra": 1}` to a valid value that rev 0.4's narrowing accepted | M8: `isPathOnlyBinding` + original-shape guard in `A2UINode`; §4 vitest with extra keys pointing at VALID values; AC33 |
| R3-3 | The path-prefix guard admits encoded traversal (major, credentials) | CONFIRM | The rev 0.4 deny-list never mentions `%`; `/.%2e%2fadmin` has no literal `..` segment, stays under the base path after URL parsing, and a decoding proxy can normalise it out of the prefix | §2 endpoint rule replaced by one allow-list regex shared by Python and TS (no `%` at all — so no `%2e`, `%2f`, `%5c` nor double encoding — and no segment starting with `.`), exact-pathname check after URL parsing, shared case list `host_endpoints.json` (M5), §4 percent/double-encoding cases in both suites + "encoded traversal never reaches fetch", AC2, AC25 |
| R3-4 | The UI recommends saving the surface, which never enables a host source (minor) | CONFIRM | Every `snapshot` status renders "(save the surface to refresh live)" (`A2UISurface.svelte:239`) | M7 static-source notice; §4 `hosts prop reaches the lane` asserts both texts; AC31 |

Summary (round 3): **4** confirmed · **0** rejected · **0** escalated. No new behaviour decision: R3-1/R3-2
realise the accepted Q9 (safe degrade), R3-3 tightens the accepted endpoint rule, R3-4 is copy for the
accepted Q6 outcome. Q4–Q10 resolved by the owner (recommendations accepted).

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/a2ui-linked-surfaces.md` — update: the `host_endpoint` kind, its fields, the
    `host` and `endpoint` rules and why, the host endpoint's request and response, what static
    means on a pinned surface (snapshot required, never refreshed by the server), and when to choose
    it over `query_slug`.
  - `wiki/server/frontend/a2ui-dashboard-widget-renderer-guide.md` — update: what a renderer must
    implement (the `hosts` map and who may supply it, the in-browser endpoint and origin checks
    before any header is obtained, `redirect: 'error'`, the request, 204/404 handling, the
    snapshot-only subgraph when the host id is unconfigured, no fallback between lanes, and that a
    server refresh never overwrites static keys), with the fixture as the worked example; the
    `KPICard` row (line 494) gains bindable `trend` / `comparisonPeriod`; §9 "Not in scope" gains the
    deferred bindable `Chart.y`.
  - `wiki/outputs/a2ui-linked-surfaces.md` also states that a recipe-backed surface cannot carry a host
    source, and that `editable: false` is enforced for host parameters only.
- **API modules**:
  - `parrot.outputs.a2ui.linked.models`
  - `parrot.outputs.a2ui.catalog.parrot.kpicard`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | the maintainers | Initial draft from a direct request (FEAT-36 proposal in navigator-report-builder) |
| 0.2 | 2026-12-04 | the maintainers | Open questions resolved: pin as static snapshot (422 without rows), overrides only, several hosts by identifier |
| 0.3 | 2026-12-04 | the maintainers (Claude) | Codex review findings addressed + KPICard trend/comparisonPeriod bindable for RB FEAT-37 Q5 |
| 0.4 | 2026-12-04 | the maintainers (Claude) | Codex round-2 findings addressed: recipe refusal on all three persistence paths, snapshot-only exclusion from executable cascades, catalog version bump via `PARROT_CATALOG_VERSION`, exact path-binding schema, renderer compatibility limitation; Q9–Q10 added |
| 0.5 | 2026-12-04 | the maintainers (Claude) | Codex round 3 addressed; Q4–Q10 resolved (recommendations accepted); approved |
