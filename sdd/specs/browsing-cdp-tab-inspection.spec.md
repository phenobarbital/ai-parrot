---
jira: NAV-11034
type: feature
base_branch: dev
projects: [ai-parrot-tools, ai-parrot]
tags: [browsing, mcp, playwright, cdp, network, console]
e2e:
  policy: required
  scenario_ids: [cdp-tab-isolation, cdp-client-lifecycle, cdp-diagnostics]
docs:
  policy: required
  pages: [wiki/bots/web-navigator-agent.md]
  api_modules: [parrot_tools.browsing.toolkit, parrot_tools.scraping.drivers.playwright_driver]
---

# Feature Specification: browsing-cdp-tab-inspection

**Feature ID**: FEAT-1087
**Date**: 2026-12-26
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

## 1. Motivation & Business Requirements

### Problem Statement

> parrot-browsing: no permite elegir una pestaña concreta ni leer la consola o la red, así que usé el protocolo de DevTools (CDP) directamente.

A developer has an authenticated web application open in Chrome. The MCP client must identify the
right tab even when two windows show the same URL, observe a manually reproduced failure, and
correlate a JavaScript exception with a failed API call across tool invocations. The existing catalog
already shares a browser session. Its Playwright launch path cannot adopt this tab.

### Goals

- G1 — Attach explicitly to an existing debugging instance. Preserve external ownership, default
  launch, video capture for owned contexts and Obscura semantics.
- G2 — Discover, select, inspect, reload and run confirmed catalog actions against one stable tab.
- G3 — Collect console and HTTP evidence from selection onward. Support filtered incremental lists,
  details, status and clearing, with bounded retention and explicit loss reporting.
- G4 — Isolate sessions and treat browser data as untrusted. Enforce confirmation and data minimization
  before any diagnostic evidence enters toolkit storage, logs or MCP responses.
- G5 — Deliver the second phase in this same feature. Include sanitized HAR, authorized JSON bodies,
  WebSocket frames, reversible request interception and page performance metrics.
- G6 — Prove the complete workflow through local MCP stdio and a real isolated Chromium fixture.
  Ship configuration examples and an operator troubleshooting guide.
- G7 — Coordinate the Playwright 1.60.0 upgrade with QuerySource and preserve the external
  context's existing settings using `connect_over_cdp(no_defaults=True)`.

### Non-Goals (explicitly out of scope)

History from before attachment, arbitrary CDP or script execution through diagnostic tools, opening
a debugging port, copying the user's profile, remote host discovery, traffic replay, credential
extraction, and inspection of unrelated browser processes are outside this contract. The two delivery
phases are an implementation order. Both are required for acceptance.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:0bb9380f316a23d84cd1d61ecd0c0913c14174bc58013939eff895ff9ecb7f7f evaluation_digest=sha256:2e3a9704d2a17da9ac655b9e01bc688649b71ff47b26e9ac65726f1b85d9a098 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

The operator starts Chrome with remote debugging and a separate data directory. In Chrome 136+
the default data directory is incompatible with the debugging port
([Chrome guidance](https://developer.chrome.com/blog/remote-debugging-port)). Enable attachment
only in a trusted, single-client local MCP configuration. Example for the existing `browsing.kwargs`
block, with all advanced capabilities off by default:

```yaml
driver_type: playwright
browser: chrome
connection_mode: attach
cdp_endpoint_url: http://127.0.0.1:9222
record_video: false
capture_console: true
capture_network: true
max_console_messages: 1000
max_network_requests: 500
allowed_origins: ["http://localhost:5173"]
allow_json_bodies: false
capture_websockets: false
allow_interception: false
```

`connection_mode` defaults to `launch`. Only `attach` activates the new tool surface. Never infer
ownership from an endpoint. Reject Selenium, Obscura, non-Chrome backends, disabled session reuse,
disabled action confirmation, recording, emulation, profile, binary or channel overrides in attach
mode. Ignore launch-only `headless`. Accept only a literal loopback HTTP endpoint with explicit port
1–65535 and optional trailing slash. Reject credentials, paths, query, fragments, redirects and
non-loopback debugger addresses. Resolve `/json/version` with bounded async aiohttp, validate the
returned browser websocket against the configured loopback address and port, then connect to that
validated websocket with `no_defaults=True`. This option is mandatory for external Chrome.
No client-supplied endpoint or fallback to launch. Keep the existing Obscura
endpoint behavior unchanged. See section 7 for Playwright constraints.

### Component Diagram

```text
stdio MCP → WebBrowsingToolkit (one instance, one lock, one selection)
              ├─ existing session → DriverRegistry → PlaywrightDriver → external Chromium
              │                                          └─ tab_id ↔ (context, Page)
              ├─ capture_id → CaptureJournal ← selected Page events only
              └─ TabDiagnostics → bounded snapshots, scoped Page routes, short-lived CDP session
```

### Integration Points

| Existing component | Integration | Invariant |
|---|---|---|
| WebBrowsingToolkit | Set instance exclusions and confirmations before discovery | Default tool names and confirmations remain unchanged |
| WebScrapingToolkit | Use its persistent driver and stop path | No per-call attach through scrape overrides or plan files |
| PlaywrightDriver | Separate external ownership path | No implicit first page, context creation, focus, navigation or launch |
| Catalog executor | Check capture under the existing run lock | All expanded actions stay on the selected Page |
| Local MCP server | Existing cleanup and stop hooks | Explicit close, EOF, cancellation and repeated stop are safe |

**Session semantics.** `get_browser_status` never connects. `list_tabs` lazily connects and returns
`{session_id,tabs:[{tab_id,context_id,title,url,selected}]}` for eligible HTTP(S) pages across
exposed windows/contexts. Only the default context is eligible unless the operator has explicitly
included additional contexts via the dedicated debugging profile's trusted configuration. Use
`include_other_contexts=false` by default. Exclude internal, extension and worker targets. Restrict
listing and capture to exact scheme/host/effective-port matches when `allowed_origins` is supplied.
Empty means all HTTP(S) origins in eligible contexts for basic diagnostics. Require a nonempty
allowlist for bodies, interception and catalog execution. Revalidate top-level origin on navigation
and before reads and actions. Omit third-party payloads, sanitize metadata and stop on disallowed
navigation. No automatic interaction with popups. URL/title filters match sanitized substrings
case-insensitively. Select only by opaque ID, even for one match.

A session owns a stable identity map keyed by Page identity, never URL, index or private Playwright
attributes. `select_tab` returns `{session_id,tab_id,capture_id,started_at}` after listeners are
installed. Selecting the same live tab returns the same capture. Serialize selection, clear,
reload, actions, interception and shutdown with `_run_lock`. Before switching validate the candidate,
invalidate old callbacks, remove routes and listeners and drop prior evidence. A failed installation
leaves no partial selection. Disallow switching if active interception cannot be removed safely.
Listener callbacks never wait for the run lock. Recheck generation after every asynchronous lookup.
A closed selected tab invalidates capture, with `tab_closed` until reselection. Browser disconnect
purges all mappings. Reconnect only via explicit listing, issuing fresh IDs. A reload retains the
capture, records a navigation boundary and never happens implicitly.

**Output contract.** Use JSON `{status:"ok",result:...}` or `{status:"error",error:{code,message,retryable}}`
for new tools. Preserve legacy successful results and framework confirmation errors. Validate
Pydantic inputs before effects. Error codes include `invalid_config`, `invalid_argument`,
`unsupported_mode`, `cdp_unavailable`, `cdp_timeout`, `disconnected`, `unknown_tab`, `tab_closed`,
`no_tab_selected`, `stale_capture`, `capture_disabled`, `invalid_cursor`, `entry_unavailable`,
`origin_denied`, `capability_disabled`, `body_unavailable`, `route_busy` and `cleanup_failed`.
No browser stack, raw URL, token or payload in an error. Retry only temporary connection failures
and timeouts, never automatically retry mutations. Discovery excludes disabled advanced tools.
`clear_browser_logs` clears toolkit records only, rotates capture ID and invalidates outstanding
details, cursors and routes. `close_browser` retains `{closed,recording_path}` with null path
for attach. Under a stable connection `get_browser_status` reports mode, connected, session/tab/
capture IDs, capture start, effective capabilities, counts, dropped counts, active rule and
Playwright version, never endpoint credentials or page contents.

### Data Models

M2 uses Pydantic v2 in `browsing/models.py`. Times on the wire use UTC RFC 3339, durations use
monotonic milliseconds. Identifiers are opaque strings. Optional unavailable fields serialize as null.

| Model | Fields and constraints |
|---|---|
| InspectionConfig | Operator controls from YAML above plus `include_other_contexts`. Validate strict booleans, normalized exact origins and integer counts 1–5000. No wildcard origins. |
| TabInfo | `tab_id, context_id, title, url, selected` as above |
| ConsoleEntry | `id, seq, timestamp, navigation, source, level, message, url?, line?, column?, stack?, truncated`. Source console or pageerror, normalized levels debug/info/log/warning/error, preserve original type. |
| NetworkEntry | `request_id, seq, timestamp, navigation, method, url, resource_type, state, status?, mime?, duration_ms?, size_bytes?, failure?, redirected_from?, redirected_to?, intercepted` |
| FrameEntry | `id, seq, timestamp, navigation, socket_id, url, direction, kind, size_bytes, preview?, truncated`. Binary metadata only. |
| CapturePage | `capture_id, tab_id, started_at, items, next_cursor, has_more, dropped, gap`. Items are validated entries of exactly one stream. |

**Recording and pagination.** Subscribe to `console` and `pageerror` plus `request`, `response`,
`requestfinished` and `requestfailed`. Bind each HTTP hop to the Playwright Request identity.
Transitions are pending → headers → finished or failed, including failure before headers.
4xx/5xx are HTTP responses. Redirects get distinct linked IDs. Ignore unmatched completions from
before selection. Use the latest version per ID, with a new increasing sequence on each update.
List in ascending sequence. An update after a read reappears with the same ID and a higher sequence.
Opaque cursors bind session, capture, stream, normalized filters and last scanned sequence. Advance
past nonmatches without skipping a pending match. Report a gap and resume at the oldest retained
entry if loss overtakes the cursor. Reject foreign, malformed or filter-mismatched cursors.
Limits default to 50, range 1–100. Bound filter strings to 256 characters and use literal matching.
Read operations never consume records. A missing, evicted or foreign detail returns no payload.

Keep at most the configured counts, 500 frames, 4 MiB total serialized evidence and 15 minutes
per entry. Evict oldest first on write and prune on read and expiry. Cap individual strings at
4 KiB, stack at 16 KiB, list responses at 128 KiB. Bound pending maps, live socket handlers,
weak response references and tombstones too. Drop and count oversize records that cannot fit.
No duplicate raw cache in `_responses`. No stored body, cookie, request post data, raw header,
remote object handle or persistent capture file. Strip URL credentials, query and fragment,
scrub textual tokens and sensitive fields recursively before storage and output, including title,
embedded URLs, console text, stack, frames and errors. Allow only normalized content type and
length as header evidence. Never evaluate console arguments. Treat all evidence as untrusted text.

### New Public Interfaces

Phase 1 includes the nine MCP tools in M4 and the existing close and action contracts. Phase 2
adds the six tools in M5. Example sequence through `tools/call`, using IDs returned by previous calls:

```text
list_tabs(title="Checkout") → select_tab(tab_id="tB") → capture_id="cB"
[user reproduces the failure in B]
list_console_messages(capture_id="cB", levels=["error"])
list_network_requests(capture_id="cB", resource_types=["xhr","fetch"], status_min=400)
get_network_request(capture_id="cB", request_id="r7")
close_browser()
```

### Phase 2 evidence and control

- HAR 1.2 export returns a bounded inline `log` object with creator, entries, request, response,
  cache and timings in milliseconds. Use -1 for unknown optional timings/sizes, empty sensitive
  collections and no bodies. Include only completed HTTP responses. Report omitted count, loss
  and truncation outside `log`. Accept no filesystem path. Cap at 512 KiB, newest qualifying entries
  first for inclusion, then chronological order. Never restart a context to record a HAR.
- JSON detail requires operator opt-in, MCP confirmation per read and same permitted origin for
  both page and response. Read only a retained, finished response for the matching capture, without
  replay. Require JSON or +json MIME, identity encoding and known length ≤64 KiB. Reject unknown,
  binary, compressed, oversized, invalid or unavailable bodies. Recheck actual size and generation,
  limit nesting to 16, redact recursively and return the parsed value only. No raw fallback.
- WebSockets opened during capture use per-page open and per-socket incoming/outgoing frame events.
  Keep a 512-byte sanitized text preview only for explicitly allowed origins, translating ws/wss
  to http/https for comparison. Otherwise retain metadata alone. Remove socket handlers on close.
- One confirmed, opt-in, temporary abort rule per capture for an exact same-origin absolute path
  and GET fetch/XHR only. No wildcards, credentials, query, fragments, traversal or arbitrary code.
  Report rule ID, hits and expiry. Use keyed Page routing with fallback for nonmatches. Unroute
  only the installed callback on explicit stop, expiry (1–60 s), navigation, switch, clear, failure
  and disconnect. Always release paused requests. Document cache effects and service-worker gaps.
- Metrics use a short-lived Page CDP session for `Performance.enable` and `Performance.getMetrics`.
  Return timestamped numeric `JSHeapUsedSize` (bytes), `Nodes`, `Documents`, `TaskDuration` and
  `ScriptDuration` (seconds) with explicit unavailable names. Disable and detach in finally.
  No caller-selected commands.


## 3. Module Breakdown

Paths below use the verified files in section 6. Private implementation helpers stay private.

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Attach | R7 | DriverRegistry and connect_over_cdp. Does NOT Exist `ChromeAttachment` (query: `rg 'class ChromeAttachment' packages/ai-parrot-tools`) | G1, AC1 | trusted attach policy and ownership branch | ~115 |
| M2: Selection | R7 | Existing driver page and Pydantic. Does NOT Exist `TabRegistry` (query: `rg 'class TabRegistry' packages/ai-parrot-tools`) | G2, AC2 | tab identity and wire models | ~140 |
| M3: Evidence | R7 | OutputScrubber, Page events, collections and monotonic clock. Does NOT Exist `CaptureJournal` (query: `rg 'class CaptureJournal' packages/ai-parrot-tools`) | G3, AC3–5 | bounded event journal | ~280 |
| M4: MCP | R7 | Toolkit discovery, confirmations, run lock. Does NOT Exist `select_tab` (query: `rg 'def select_tab' packages/ai-parrot-tools`) | G2–4, AC2–6 | tools and action guards | ~240 |
| M5: Diagnostics | R7 | Page.route and CDP session. Does NOT Exist `TabDiagnostics` (query: `rg 'class TabDiagnostics' packages/ai-parrot-tools`) | G5, AC7–9 | six tools and scoped effects | ~290 |
| M6: Integration proof | R7 | pytest, local stdio server. Does NOT Exist `test_cdp_tab_isolation` (query: `rg 'def test_cdp_tab_isolation' packages/ai-parrot-tools`) | G6, AC10 | test-only browser and MCP fixture | ~0 |
| M7: Operator guide | R2 | browsing template — verified: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml:7` | G6, AC11 | examples in existing docs | ~0 |
| M8: Coordinated upgrade | R5 | Playwright `chromium.connect_over_cdp` — `packages/ai-parrot/pyproject.toml:471` and `packages/ai-parrot-tools/pyproject.toml:74` | G7, AC12 | version constraints and generated lock | ~0 |

Totals: 8 modules — reuse 1 · stdlib/platform 0 · dependency 1 · single change 0 · new 6 · deferred 0 · est. new LOC 1065

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | Loopback discovery, ownership and timeout | External resource lifecycle |
| M2 | yes | Typed records, identity map, allowed origins and invalidation below | — |
| M3 | no | Stream contracts, caps and cursor semantics | Asynchronous event ordering and privacy |
| M4 | no | Nine MCP names, guards and confirmation policy | Cross-call concurrency |
| M5 | no | Six names, explicit permission model | Sensitive data and temporary interception |
| M6 | yes | Fixed scenarios, fixture and teardown below | — |
| M7 | yes | Update existing wiki and YAML examples only | — |
| M8 | no | Resolve the real QuerySource release and verify the workspace lock | Cross-project release dependency |

### Module 1: Attach to externally owned Chrome

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py`, `packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py`, `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py`,
  `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py` and `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py`.
**Depends on** — M8 for Playwright 1.60.0. Preserve engine values. Append
`connection_mode: Literal["launch","attach"] = "launch"` to DriverConfig and PlaywrightConfig.
Forward endpoint only on trusted attach. Reject per-call injection of attachment mode into
DriverConfig.merge from scrape. Do not change the driver factory's launch defaults.

**Interface Skeleton**

```python
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py:178
async def get_driver(self) -> AbstractDriver:
    """Forward validated mode to Playwright, skipping binary resolution for external Chrome."""
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:81
async def start(self) -> None:
    """Validate endpoint, attach with no_defaults=True within default_timeout and unwind on failure."""
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:159
async def quit(self) -> None:
    """Idempotently disconnect on attach without closing external contexts, tabs or process."""
```

Use a private endpoint validator in the driver. Set ownership before the first await. Reuse
`_owns_context`. Use no new public connector class. On attach keep `_page` and `_context` unset
until M2 selects. Always clear stale references after failed start or quit.

### Module 2: Tab identity and schemas

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py` and `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py`.
**Depends on** — M1 external lifecycle. Keep a private driver map of live page identities with
opaque per-session IDs. The toolkit applies browsing policy without importing browsing inside
scraping. The data models in section 2 are the complete field contract.

**Interface Skeleton**

```python
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:47
def enumerate_tabs(self) -> list[tuple[str, str, Any]]:
    """Return internal (tab ID, context ID, Page) triples for live pages without focusing them."""
def bind_tab(self, tab_id: str) -> Any:
    """Bind the matching live Page and context, rejecting unknown, stale or closed targets."""
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:18
class InspectionConfig(BaseModel):
    """Validate operator-only settings, origins and bounds, rejecting unknown options."""
class TabInfo(BaseModel):
    """Expose scrubbed metadata for one authorized page."""
class ConsoleEntry(BaseModel):
    """Represent a bounded console event or uncaught exception."""
class NetworkEntry(BaseModel):
    """Represent the latest sanitized state of one HTTP hop."""
class FrameEntry(BaseModel):
    """Represent direction, size and permitted sanitized text from one socket."""
class CapturePage(BaseModel):
    """Validate a bounded single-stream result, cursor and gap metadata."""
```

### Module 3: Console and network journal

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py` (new).
**Depends on** — M2 records. Use a single journal per selection, with separate stream cursors,
monotonic sequence and bounded correlation indexes. Register event handlers before returning.
Keep cleanup safe during close, expiry, cancellation and repeated selection.

**Interface Skeleton**

```python
class CaptureJournal:
    """Retain bounded, scrubbed evidence from one explicitly selected page."""
    def __init__(self, config: InspectionConfig, tab_id: str, capture_id: str) -> None:
        """Bind validated limits and immutable scope before collecting evidence."""
    def subscribe(self, page: Any) -> None:
        """Register selected-page listeners once and unwind partial setup on error."""
    def read(self, stream: str, filters: dict[str, Any], cursor: str | None, limit: int) -> CapturePage:
        """Validate stream and cursor, paginate sanitized updates and signal data loss."""
    def detail(self, stream: str, entry_id: str) -> ConsoleEntry | NetworkEntry:
        """Return one retained record or report entry_unavailable without leaking foreign IDs."""
    def dispose(self) -> None:
        """Invalidate callbacks, detach handlers, cancel expiry and discard retained data."""
```

### Module 4: Session-safe MCP surface

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py`, `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py`,
  `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py` and `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py`. **Depends on** — M3 journal and M2 driver API.
Use existing `**kwargs` to extract operator-only settings before parent construction. Keep existing
defaults and instance-local tool exclusions. In attach mode exclude `scrape`, `crawl` and
`plan_create` and reject direct execution of these paths before setup or navigation. No plan or
tool input may change connection settings. Keep catalog actions confirmed, require matching
`capture_id` inside the run lock and verify allowed origin and site before running. Never switch
targets during a sequence or retry on a replacement tab. Reject incompatible steps before execution.
The confirmation layer adds `confirm` to MCP calls for reload, clear and catalog operations.

**Interface Skeleton** — all new method results are `dict[str, Any]` serialized per section 2.

```python
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64
async def list_tabs(self, url: str | None = None, title: str | None = None) -> dict[str, Any]:
    """Connect on demand and list allowed tabs with literal filters and sanitized metadata."""
async def select_tab(self, tab_id: str) -> dict[str, Any]:
    """Validate the live ID, bind its Page and begin an isolated capture without focus changes."""
async def get_browser_status(self) -> dict[str, Any]:
    """Report current state, compatibility and loss counters without connecting."""
async def list_console_messages(self, capture_id: str, levels: list[str] | None = None,
    text: str | None = None, since: str | None = None, cursor: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Validate capture and UTC time, then return filtered sanitized console records."""
async def get_console_message(self, capture_id: str, message_id: str) -> dict[str, Any]:
    """Return bounded message detail and stack when supplied by Chrome."""
async def list_network_requests(self, capture_id: str, resource_types: list[str] | None = None,
    url: str | None = None, status_min: int | None = None, status_max: int | None = None,
    failed_only: bool = False, since: str | None = None, cursor: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Validate inclusive 100–599 range and filters. failed_only selects transport failures."""
async def get_network_request(self, capture_id: str, request_id: str) -> dict[str, Any]:
    """Return one sanitized hop with timing and redirect links, excluding bodies."""
async def clear_browser_logs(self, capture_id: str) -> dict[str, Any]:
    """After confirmation rotate capture on the same tab, leaving Chrome logs intact."""
async def reload_tab(self, capture_id: str) -> dict[str, Any]:
    """Reload the verified selected tab once after confirmation, keeping listeners."""
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:176
async def close_browser(self) -> Dict[str, Any]:
    """Serialize release and return legacy closed and recording_path values."""
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:405
async def stop(self) -> None:
    """Release routes and listeners and call parent stop even after partial failure."""
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:384
async def run_site_action(self, site: str, action: str, params: Optional[Dict[str, Any]] = None,
    include_requires: bool = True, stop_on_error: bool = True, capture_id: str | None = None) -> Dict[str, Any]:
    """Require a current capture and approved site in attach mode before any action."""
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:422
async def run_site_sequence(self, site: str, plan: List[Union[str, Dict[str, Any]]],
    params: Optional[Dict[str, Any]] = None, include_requires: bool = True,
    stop_on_error: bool = True, capture_id: str | None = None) -> Dict[str, Any]:
    """Pin the approved target across the entire expanded sequence or fail closed."""
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:315
class WebTaskRequest(BaseModel):
    """Keep current fields and append optional capture_id, mandatory at execution in attach mode."""
    capture_id: str | None = None
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:464
async def execute_web_task(self, request: Dict[str, Any]) -> Dict[str, Any]:
    """Forward validated capture_id and preserve structured failure semantics."""
```

### Module 5: Advanced diagnostics

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py` (new), `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py`
  and `packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py`. **Depends on** — M4 selection guard and M3 journal.
The new file owns private helpers for HAR serialization, body checks, metrics and route cleanup.
M3 owns frame event lifetimes. Use the same confirmation mechanism for JSON reads, HAR export and
both interception operations. Reject opt-in violations before any data access or routing change.

**Interface Skeleton**

```python
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64
async def export_har(self, capture_id: str) -> dict[str, Any]:
    """Return a confirmed bounded sanitized HAR snapshot in memory with omission counts."""
async def get_response_json(self, capture_id: str, request_id: str) -> dict[str, Any]:
    """Read one authorized retained JSON response after confirmation or fail without replay."""
async def list_websocket_frames(self, capture_id: str, socket_id: str | None = None,
    direction: str | None = None, cursor: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Return scoped sanitized frame records for sent or received traffic."""
async def start_request_interception(self, capture_id: str, path: str, ttl_seconds: int = 30) -> dict[str, Any]:
    """Install one confirmed expiring abort rule after scope and origin validation."""
async def stop_request_interception(self, capture_id: str, rule_id: str) -> dict[str, Any]:
    """Remove only the matching confirmed rule, idempotently within its capture."""
async def get_page_metrics(self, capture_id: str) -> dict[str, Any]:
    """Read allowlisted performance counters and always detach the temporary CDP session."""
```

### Module 6: Local integration proof

- **Path**: `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` and
  `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py` (new). **Depends on** — M5 for full end-to-end coverage.
Put the corresponding unit cases in the first file with their production tasks. Use the second
for the isolated stdio fixture. No external accounts, ports shared across runs or real LLM.

**Interface Skeleton**

```python
async def test_cdp_tab_isolation(tmp_path: Path) -> None:
    """Assert discovery, selection and event isolation with real same-URL pages."""
async def test_cdp_client_lifecycle(tmp_path: Path) -> None:
    """Assert EOF and explicit detach preserve browser ownership and release callbacks."""
async def test_cdp_diagnostics(tmp_path: Path) -> None:
    """Prove advanced capabilities and denials against synthetic local data."""
```

### Module 7: Operator documentation

- **Path**: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml`,
  `examples/mcp-toolkits.yaml` and `wiki/bots/web-navigator-agent.md`.
**Depends on** — M5 final public MCP contract.

**Interface Skeleton** — existing `browsing.kwargs` mapping (verified: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml:7`).
Document the section 2 keys in commented examples. Keep launch enabled in shipped defaults.
No public Python additions.

### Module 8: Coordinate the Playwright and QuerySource upgrade

- **Path**: `packages/ai-parrot/pyproject.toml`, `packages/ai-parrot-tools/pyproject.toml`, `uv.lock`.
- **Depends on** — a published QuerySource release whose metadata permits Playwright 1.60.0.
  Schedule first, with exclusive lockfile ownership. Do not assign an unverified QuerySource
  release number or change its repository from this feature.

**Interface Skeleton** — dependency declarations only. Pin `ai-parrot[agents]` to
`playwright==1.60.0` (verified: `packages/ai-parrot/pyproject.toml:471`). Raise the
`ai-parrot-tools[scraping]` lower bound to `playwright>=1.60.0` (verified:
`packages/ai-parrot-tools/pyproject.toml:74`). Resolve QuerySource from the configured index
within the existing constraints. Regenerate `uv.lock` with uv and verify the selected pair.
No Python compatibility shim or new dependency.


## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_attach_validation` | M1 | Reject malformed URL, redirect, remote websocket, incompatible profile/video/backend and override injection before effects. |
| `test_attach_cleanup` | M1 | Timeout, partial startup, cancellation, empty contexts, ownership and double quit. Assert no launch or implicit page. Require no_defaults=True on attach and reject an unsupported client without retry. |
| `test_tab_identity` | M2 | Duplicate URL/title, filters, context isolation, reordered pages, popup, navigation, close during title retrieval, unknown and expired IDs. |
| `test_event_versions` | M3 | Logs, page errors, redirection, duplicate URLs, abort, orphan events, pending→finished after cursor and concurrent completion. |
| `test_capture_bounds` | M3 | Invalid cursor, mismatched filters, zero/maximum limits, eviction gaps, TTL, byte overflow, oversized entries and late callbacks. |
| `test_evidence_privacy` | M3 | Inject synthetic secrets and prompt text into every field, including titles and exceptions. Check memory snapshots, errors, MCP output and captured logs. |
| `test_session_races` | M4 | Race selection with catalog expansion, reload, close and a second client. Reject stale generations, cross-origin steps, disabled tools and confirmation bypass. |
| `test_capture_control` | M4 | Same-tab idempotence, listener rollback, clear rotation, disabled streams, no status side effects and stale details. |
| `test_advanced_limits` | M5 | Denied, malformed, binary, expired, compressed and oversized JSON. HAR shape, byte cap, exclusions and loss. Frame truncation and counters. |
| `test_route_release` | M5 | Exact match, nonmatch fallback, concurrent rule, timeout, exceptions, cleanup, foreign route survival and CDP detach. |
| `test_fixture_cleanup` | M6 | Simulate startup failure and assert the harness only terminates processes it owns. |

### Integration Tests

| Test | Description |
|---|---|
| Attach over stdio | Launch `parrot mcp-local browsing --config <temporary-yaml>`. Initialize, verify `tools/list` schemas, then use `tools/call` for the full selection, capture, details, reload and confirmation flow. Compare disabled and enabled configurations. |
| Concurrent ownership | Independent observer verifies Chrome and tab A survive B's closure, process EOF, explicit disconnect and reconnection. A second MCP process has distinct IDs and cannot use the first process's cursors. |
| Diagnostics | Use a local aiohttp fixture with redirect, JSON, abort, 401/404/500, echo socket and counters. Check that interception changes only the approved request and normal delivery resumes. |
| Compatibility | Run existing registry, Playwright, screencast, catalog and web-task tests. Keep Obscura-specific connect and quit tests. No fixture may use the operator's Chrome. |
| Coordinated upgrade | Verify real QuerySource metadata and Playwright 1.60.0 in the lock, run a QuerySource browser smoke test and compare the fixture's media preferences and focus before and after attachment from an independent observer. |

### Validation Contract

tests:
- packages/ai-parrot-tools/tests/scraping/test_driver_context.py
- packages/ai-parrot-tools/tests/scraping/test_playwright_driver.py
- packages/ai-parrot-tools/tests/scraping/test_browsing_screencast.py
- tests/tools/browsing/test_toolkit.py
- tests/tools/browsing/test_web_task.py
markers: none

### Test Data / Fixtures

Add the M6 unit and stdio operands to the generated test contract as soon as the files exist.
Test with a temporary profile, ephemeral loopback ports, fixture-only origins and synthetic markers.
Keep a separate controlling connection. Wait on observable events with bounded deadlines. Always
reap fixture processes and retain only sanitized logs under `artifacts/logs/FEAT-1087/`.

### E2E Scenarios

**Policy**: `required`. Freeze unique pytest node IDs at task decomposition. The fixture owns
Chromium and the HTTP service. Use the local pytest process for orchestration. Missing browser
prerequisites leave the gate pending. No live model or exploratory scenario is required.

| Scenario ID | Tier | Required | Target(s) | Notes |
|---|---|---|---|---|
| cdp-tab-isolation | deterministic | yes | local stdio | Two identical URLs, distinct console markers, exception, HTTP 500 and abort. Only B is observed. Confirm an action on B and verify A is unchanged. |
| cdp-client-lifecycle | deterministic | yes | local stdio | Same-tab reselection, reload, popup, clear, close, stale IDs, reconnection, EOF and independent ownership verification. |
| cdp-diagnostics | deterministic | yes | local stdio | Authorized and denied JSON, sanitized HAR, bidirectional frames, metrics, rule expiry and restored traffic. |

## 5. Acceptance Criteria

- [ ] AC1 — A trusted endpoint attaches without launching or creating a page. An invalid endpoint,
  unsupported mode, incompatible configuration or timeout fails closed with no leaked connection.
- [ ] AC2 — The nine phase-one tools are discoverable in attach mode. Duplicate URLs are
  independently selectable by ID. Selection leaves focus and contents untouched. Unknown, closed
  and disconnected targets cannot redirect an action to another page.
- [ ] AC3 — Manual and catalog activity after selection yields filtered console and page errors,
  source locations and available stacks. Reload preserves capture. Clear rotates it.
- [ ] AC4 — Pending, redirected, completed, aborted, 401, 404 and 500 requests are distinguished.
  A completed update after a pending read is visible from the previous cursor.
- [ ] AC5 — All streams meet count, byte and TTL bounds. Gaps are reported. Synthetic credentials
  and disallowed payloads never appear in toolkit buffers, logs, output or HAR.
- [ ] AC6 — Catalog confirmation, tab pinning and origin checks hold under races. Inherited
  operations cannot bypass them. Repeated stop, disconnect and EOF preserve external Chrome.
- [ ] AC7 — JSON requires explicit policy and per-call approval. Invalid inputs trigger no replay.
  Exported HAR parses as HAR 1.2 and indicates all omissions without writing local files.
- [ ] AC8 — Socket frames are scoped, bounded and sanitized. Metrics return units and missing
  counters explicitly. No socket listener or diagnostic CDP session survives cleanup.
- [ ] AC9 — Confirmed interception affects only the approved path and tab and is removed on every
  terminal path. Other handlers remain. Unapproved and disabled calls have zero effects.
- [ ] AC10 — Unit, integration, regression and all three deterministic scenarios pass on the
  Playwright 1.60.0 baseline. No dependency override or unplanned public API, package or file is added.
- [ ] AC11 — Shipped launch configuration stays compatible. The documentation in section 10
  passes `parrot sdd techwiki check` and explains the Playwright compatibility decision.
- [ ] AC12 — A published QuerySource release and Playwright 1.60.0 resolve together without a
  Playwright override or synthetic metadata. `uv lock --check` passes. External attachment uses
  `no_defaults=True` and preserves the observed context settings. No retry drops this flag.

## 6. Codebase Contract

Verified against `486a0c11f855fdccb2ff82aff536eaa398a41342` (dev, revision 0.2).

### Verified Imports

```python
from parrot_tools.browsing.toolkit import WebBrowsingToolkit  # verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64
from parrot_tools.scraping.toolkit import WebScrapingToolkit  # verified: packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:266
from parrot_tools.scraping.drivers.abstract import AbstractDriver  # verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/abstract.py:11
from parrot_tools.scraping.drivers.playwright_driver import PlaywrightDriver  # verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:47
from parrot_tools.scraping.drivers.playwright_config import PlaywrightConfig  # verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py:11
from parrot_tools.scraping.toolkit_models import DriverConfig  # verified: packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:71
from parrot_tools.scraping.executor import execute_plan_steps  # verified: packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:64
from parrot.security.redaction import OutputScrubber  # verified: packages/ai-parrot/src/parrot/security/redaction.py:156
from pydantic import BaseModel, Field, field_validator, model_validator  # verified: packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:18
import aiohttp  # verified: packages/ai-parrot-tools/src/parrot_tools/scraping/page_snapshot.py:26
```

### Existing Class Signatures

```python
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:71,130,135,138
class DriverConfig(BaseModel):
    cdp_endpoint_url: Optional[str] = None
    record_video_dir: Optional[str] = None
    def merge(self, overrides: Optional[Dict[str, Any]] = None) -> DriverConfig: ...
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py:166,178
class _PlaywrightSetup:
    async def get_driver(self) -> AbstractDriver: ...
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py:11,101,102,108
class PlaywrightConfig:
    engine: str = "playwright"
    cdp_endpoint_url: Optional[str] = None
    def __post_init__(self) -> None: ...
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:47,62,81,159,209,415,450,520
class PlaywrightDriver(AbstractDriver):
    def __init__(self, config: Optional[PlaywrightConfig] = None) -> None: ...
    async def start(self) -> None: ...
    async def quit(self) -> None: ...
    async def reload(self) -> None: ...
    async def intercept_requests(self, handler: Callable) -> None: ...
    async def record_har(self, path: str) -> None: ...
    async def get_network_responses(self) -> List[Dict[str, Any]]: ...
# verified: packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:266,389,405
class WebScrapingToolkit(AbstractToolkit):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
# verified: packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64,164,176,384,422,464,587
class WebBrowsingToolkit(WebScrapingToolkit):
    async def _ensure_session_driver(self) -> AbstractDriver: ...
    async def close_browser(self) -> Dict[str, Any]: ...
    async def run_site_action(self, site: str, action: str, params: Optional[Dict[str, Any]] = None,
        include_requires: bool = True, stop_on_error: bool = True) -> Dict[str, Any]: ...
    async def run_site_sequence(self, site: str, plan: List[Union[str, Dict[str, Any]]],
        params: Optional[Dict[str, Any]] = None, include_requires: bool = True,
        stop_on_error: bool = True) -> Dict[str, Any]: ...
    async def execute_web_task(self, request: Dict[str, Any]) -> Dict[str, Any]: ...
    async def _run_resolved_sequence(self, site: str, requested: List[str], sequence: List[ResolvedAction],
        *, stop_on_error: bool) -> Dict[str, Any]: ...
# verified: packages/ai-parrot/src/parrot/security/redaction.py:156,190
class OutputScrubber:
    def scrub(self, value: Any, tool_name: Optional[str] = None) -> Any: ...
```

### Integration Points

| New component | Connects to | Via | Verified at |
|---|---|---|---|
| Attach | Session setup | `DriverRegistry.get(self._config.driver_type)` and `await setup.get_driver()` | `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:399` |
| Driver | Existing CDP path | `await browser_launcher.connect_over_cdp(endpoint)`. Obscura adopts or creates page zero. Keep that behavior isolated. | `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:613` |
| Capture | Empty legacy buffer | `_responses` is initialized but the getter only copies it | `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:69` and `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:526` |
| Catalog guard | Executor | Recursive dispatch and final extraction | `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:268`, `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:343`, `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:183` |
| Selection | Catalog | `async with self._run_lock` and `await execute_plan_steps(...)` | `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:608` and `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:648` |
| MCP surface | AbstractToolkit | `_generate_tools(self) -> None` uses `exclude_tools` and `confirming_tools` | `packages/ai-parrot/src/parrot/tools/toolkit.py:597` and `packages/ai-parrot/src/parrot/tools/toolkit.py:746` |
| Disconnect | _ToolkitStdioMCPServer | `async def _release_toolkit(self) -> None` calls cleanup and stop | `packages/ai-parrot/src/parrot/mcp/toolkit_server.py:218` and `packages/ai-parrot/src/parrot/mcp/toolkit_server.py:246` |
| Diagnostics | Page CDP | `await self._context.new_cdp_session(self._page)` | `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:574` |
| M7 | Toolkit template | `browsing.class` | `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml:7` |

### Does NOT Exist (Anti-Hallucination)

The M1–M6 queries in section 3 returned no matches under `packages/ai-parrot-tools`.
`ChromeAttachment` and `TabRegistry` name missing capabilities only. Implement their behavior
inside the current driver. `CaptureJournal` is new. `select_tab` and `test_cdp_tab_isolation`
are new methods/functions. `TabDiagnostics` names a missing facility implemented as private
helpers. `record_har` logs configuration advice at `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:450`.
It cannot start native recording retroactively. The registry wrapper at
`packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py:178` currently omits the endpoint for Playwright.


### Edit Sites (Blueprint Anchors)

Verified against `486a0c11f855fdccb2ff82aff536eaa398a41342`. M3 creates the journal and M5 extends it in the same feature.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/pyproject.toml` | MODIFY | `    "playwright==1.52.0",` | `packages/ai-parrot/pyproject.toml:471` | 1 |
| `packages/ai-parrot-tools/pyproject.toml` | MODIFY | `scraping = ["selenium>=4.35", "undetected-chromedriver>=3.5", "webdriver-manager>=4.0", "playwright>=1.52", "rapidfuzz>=3.0"]` | `packages/ai-parrot-tools/pyproject.toml:74` | 1 |
| `uv.lock` | MODIFY | `version = "1.52.0"` | `uv.lock:10578` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py` | MODIFY | `class WebBrowsingToolkit(WebScrapingToolkit):` | `packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py:64` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py` | MODIFY | `class WebTaskRequest(BaseModel):` | `packages/ai-parrot-tools/src/parrot_tools/browsing/models.py:315` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py` | MODIFY | `class PlaywrightDriver(AbstractDriver):` | `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_driver.py:47` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py` | MODIFY | `class DriverConfig(BaseModel):` | `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit_models.py:71` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py` | MODIFY | `async def _dispatch_step(` | `packages/ai-parrot-tools/src/parrot_tools/scraping/executor.py:268` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py` | MODIFY | `class _PlaywrightSetup:` | `packages/ai-parrot-tools/src/parrot_tools/scraping/driver_context.py:166` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py` | MODIFY | `class PlaywrightConfig:` | `packages/ai-parrot-tools/src/parrot_tools/scraping/drivers/playwright_config.py:11` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py` | MODIFY | `class WebScrapingToolkit(AbstractToolkit):` | `packages/ai-parrot-tools/src/parrot_tools/scraping/toolkit.py:266` | 1 |
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml` | MODIFY | `    class: parrot_tools.browsing.toolkit.WebBrowsingToolkit` | `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml:7` | 1 |
| `examples/mcp-toolkits.yaml` | MODIFY | `  browsing:` | `examples/mcp-toolkits.yaml:35` | 1 |
| `wiki/bots/web-navigator-agent.md` | MODIFY | `# WebNavigatorAgent — Catalogued Web Navigation on Your Chrome Profile` | `wiki/bots/web-navigator-agent.md:1` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/capture.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/browsing/diagnostics.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py` | CREATE | — | — | — |


## 7. Implementation Notes & Constraints

### Patterns to Follow

Keep Playwright imports lazy. Use async aiohttp with a bounded discovery response (64 KiB),
Playwright Page events, strict models and the existing toolkit discovery and confirmation paths.
No global session state. One MCP client per toolkit instance. Use an internal unlocked cleanup
helper under the existing lock so `close_browser` and `stop` never recursively acquire it.
The private sequence helper receives the expected capture ID and checks it after plan expansion.
Use a listener generation fence on navigation, close and detach. Disable effects immediately on
invalidation, then schedule bounded cleanup. Never submit callbacks into an unbounded queue.

### Known Risks / Gotchas

- Require a dedicated debugging profile and Playwright 1.60.0 or newer for attachment.
  Return `unsupported_mode` with the required version if the client lacks `no_defaults`.
  Never reconfigure downloads, focus, media or viewport explicitly. Verify process and tab
  survival independently. The launch and Obscura paths keep their existing connection options.
- URLs and arbitrary free text can carry secrets. Remove sensitive assignments and entire header
  lines before applying OutputScrubber. Scrubbing cannot guarantee recognition of unlabeled
  secrets. Keep advanced capture opt-in, bound data and avoid raw exception logging.
- Attach mode is for a trusted local operator. An origin allowlist controls tool eligibility.
  It cannot sandbox a live page or prevent the user from navigating independently. Recheck
  Page identity and origin before every catalog step, including nested steps. Use the existing
  executor dispatch boundary for this check and check again before final extraction. Attach a
  private scoped guard to the driver while holding the sequence lock. Reject a changed target
  outside the ordinary per-step exception recovery path, invalidate the capture immediately
  and stop the full sequence even when stop_on_error is false. Propagate guard violations
  through recursive dispatch. Preserve the executor signature and normal launch behavior.
- Page events cover traffic observable from the selected page. Cached responses, service workers
  and connections opened before capture can leave gaps. Report missing values explicitly.
  If Playwright releases the response before the approved read, return `body_unavailable`.
- HAR and request details must not expose raw headers. WebSocket previews require an allowed
  origin and capture enabled. Route handlers must finish even while the selection lock is held.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `playwright` | 1.60.0 workspace, >=1.60.0 standalone scraping | M8 changes the agents pin at `packages/ai-parrot/pyproject.toml:471`, scraping floor at `packages/ai-parrot-tools/pyproject.toml:74` and lock at `uv.lock:10578`. |
| `querysource` | Published release compatible with Playwright 1.60.0 | Resolve within `>=5.3.0` at `packages/ai-parrot/pyproject.toml:239`, `packages/ai-parrot/pyproject.toml:728` and `packages/ai-parrot-tools/pyproject.toml:78`. The current lock at `uv.lock:12550` selects incompatible 5.3.0. |
| `aiohttp` | 3.14.5 locked | Discovery and local fixture, `uv.lock:2751` and `packages/ai-parrot-tools/src/parrot_tools/scraping/page_snapshot.py:26`. |
| `pydantic` | >=2.12.5,<3 | Existing model validation at `packages/ai-parrot/pyproject.toml:54`. |

### Playwright upgrade decision

**Playwright 1.60.0 is the approved workspace target.** QuerySource will adopt the same version
in its own release. Always pass `no_defaults=True` to `connect_over_cdp` for external Chrome.
Report the installed version in status. Never retry a failed connection with weaker options.
See [Playwright 1.60 release notes](https://playwright.dev/python/docs/release-notes#version-160)
and [the connection contract](https://playwright.dev/python/docs/api/class-browsertype#browser-type-connect-over-cdp).

**Resolution evidence, 2026-12-26.** In an isolated workspace copy, uv 0.13.7 on Linux with
CPython 3.13.14 tested core `playwright==1.60.0` and tools `playwright>=1.60` via `uv lock --dry-run`.
Real metadata failed because `ai-parrot[all]` also requires `querysource>=5.3.0` and the available
QuerySource pins `playwright==1.52.0`. Refreshing QuerySource with `--upgrade-package querysource`
confirmed the conflict. Simulating the agreed `playwright==1.60.0` pin in an isolated copy of
QuerySource 5.3.0 metadata resolved 861 packages. Only Playwright changed version in that
simulation. The real upgrade must also select the new QuerySource release. Simulated metadata
cannot satisfy AC12 or establish runtime compatibility.

**Upgrade checklist for a coordinated release.**

1. Verify the published QuerySource metadata accepts 1.60.0. Check its browser service for
   use of the removed `expose_binding(handle=...)` option. If the release is unavailable,
   keep M8 pending and leave both manifests and the lock consistent.
2. Apply the M8 declarations together. Run `uv lock --upgrade-package querysource --upgrade-package playwright`
   and `uv lock --check`. Review the diff for unrelated churn. Test standalone scraping and
   aggregate installation on Python 3.11–3.13 in isolated environments. Never repoint the shared venv.
3. Refresh matching [Playwright Chromium binaries](https://playwright.dev/python/docs/browsers)
   in clean CI images. Run section 4, QuerySource integration, recording, Obscura and an installed
   Chrome smoke test. Verify `no_defaults=True` leaves context defaults alone. Roll back the
   coordinated pins, lock and browser image together on regression.

## Decisions

```yaml
schema_version: 1
document_id: browsing-cdp-tab-inspection
entries:
  - id: external-tab-ownership
    statement: External Chrome attachment requires explicit selection and preserves all externally owned pages and contexts on disconnect.
    relation: requires
    about: [tools]
    targets: ["file:packages/ai-parrot-tools/src/parrot_tools/browsing/toolkit.py"]
    contradicts: []
    supersedes: []
    rationale: "Operators must be able to inspect one live application without transferring browser ownership."
    rejected_alternatives: ["Select page zero", "Launch a replacement browser on connection failure"]
  - id: scoped-browser-evidence
    statement: Browser evidence is bound to the selected capture and sanitized before retention or release.
    relation: requires
    about: [tools]
    targets: ["file:packages/ai-parrot-tools/src/parrot_tools/browsing/models.py"]
    contradicts: []
    supersedes: []
    rationale: "One debugging instance can contain unrelated authenticated pages."
    rejected_alternatives: ["Global network buffer", "Unrestricted protocol forwarding"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:0bb9380f316a23d84cd1d61ecd0c0913c14174bc58013939eff895ff9ecb7f7f evaluation_digest=sha256:2e3a9704d2a17da9ac655b9e01bc688649b71ff47b26e9ac65726f1b85d9a098 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: browsing, cdp, console, network, playwright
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
      "browsing",
      "cdp",
      "console",
      "network",
      "playwright"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:2e3a9704d2a17da9ac655b9e01bc688649b71ff47b26e9ac65726f1b85d9a098",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:0bb9380f316a23d84cd1d61ecd0c0913c14174bc58013939eff895ff9ecb7f7f",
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
    "structural_revision": "sha256:41f55d3c0efc8fa310afa8cd20bf3ec5843411953004928ab0028a10584f56fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Which scope belongs here? Both delivery phases, including all six advanced tools.
- [x] Which Playwright version should ship? The user approved 1.60.0 and confirmed QuerySource
  will adopt it. M8 verifies publication before changing the workspace lock.
- [x] May attach mode silently disable recording? Reject the combination with an actionable
  configuration error. Existing launch-mode video behavior remains unchanged.

## Worktree Strategy

**Isolation**: per-spec. One feature worktree, with task sub-worktrees for independent work.
Direct edges (dependent → prerequisite) are M1 → M8 (required CDP option),
M2 → M1 (driver lifecycle), M3 → M2 (entry schemas),
M4 → M2 (tab binding), M4 → M3 (journal), M5 → M3 (frame storage), M5 → M4 (capture guard),
M6 → M5 (complete tools) and M7 → M5 (documented inputs). M6 and M7 are independent.
Serialize shared edits to the driver (M1/M2), scraping toolkit (M1/M4), models (M2/M4),
browsing toolkit (M4/M5), capture file (M3/M5) and unit test file. M8 owns both manifests
and the generated lock exclusively (`parallel: false`). Its external prerequisite is the
compatible QuerySource release. Use isolated ephemeral ports and profiles per test.

## 9. Design Research Cross-Check

Status: skipped (direct user request and prior technical plan, no accepted SDD brainstorm,
proposal or completed intake artifact for an independent design review).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

## 10. Documentation

**Policy**: `required`

- `wiki/bots/web-navigator-agent.md` — update with dedicated profile startup, local endpoint
  verification, sample configuration, permissions, version constraints, tool discovery, duplicate
  tabs, manual reproduction and filtered evidence. Explain session loss, capture boundaries,
  recording incompatibility, privacy limits, cache effects, stop and troubleshooting.
- Keep the installed template and example in sync with the guide. Never enable debugging,
  body access, frame collection or interception on an existing installation by default.
- API modules — `parrot_tools.browsing.toolkit` and `parrot_tools.scraping.drivers.playwright_driver`.
  Document each MCP argument, return shape, error condition and side effect.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-26 | Jesus Lara | Initial two-phase contract and Playwright resolution findings |
| 0.2 | 2026-12-26 | Jesus Lara | Require Playwright 1.60.0 and coordinate the upgrade with QuerySource |
