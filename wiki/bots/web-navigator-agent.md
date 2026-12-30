---
title: WebNavigatorAgent — Catalogued Web Navigation on Your Chrome Profile
summary: Run catalog actions and inspect one authorized Chrome tab over local MCP.
---

# WebNavigatorAgent — Catalogued Web Navigation on Your Chrome Profile

## Overview

`WebNavigatorAgent` is an `Agent` that operates websites through the
**action catalog** of `WebBrowsingToolkit` (`parrot_tools.browsing`). The
LLM never improvises selectors or navigation steps: from a natural-language
request it prepares **one** structured `WebTaskRequest`
(`{site, action, data}`) and calls `execute_web_task`, which replays a
pre-recorded script deterministically over a persistent browser session.

Because the toolkit can be pointed at a **real Google Chrome user-data
directory**, every catalogued action runs with your session cookies, saved
logins and OS keyring — ideal for repeatable flows on sites where you are
already authenticated.

The reference implementation lives in
`examples/agents/webbrowser/webbrowsing_agent.py`; the sample catalog
(targeting the public sandbox [quotes.toscrape.com](https://quotes.toscrape.com))
lives in `examples/webbrowsing/`.

Compare with [WebAgent](web-agent.md), which lets the LLM drive Chrome
freely through the Chrome DevTools Protocol.

## Purpose

Use this guide for two related workflows that share one persistent
`WebBrowsingToolkit` session:

1. replay a known, deterministic action from the catalog; or
2. attach to one already-running Chrome tab and collect bounded diagnostic
   evidence while an operator reproduces a failure.

Attachment is an operator debugging feature, not a way to turn an ordinary
user profile into a shared browser service. The MCP client must be trusted,
local, and the only client using the endpoint. Chrome remains externally
owned: selecting, clearing, stopping, disconnecting, or reaching EOF does not
close Chrome, its contexts, or its tabs.

While attached, JavaScript dialogs (`alert`, `confirm`, `prompt`,
`beforeunload`) stay open for the person at the browser; the toolkit never
answers them.

## Public API

- [`WebBrowsingToolkit`](ref:parrot_tools.browsing.toolkit) — catalog replay,
  tab selection, capture journals, and diagnostic tools.
- [`PlaywrightDriver`](ref:parrot_tools.scraping.drivers.playwright_driver) —
  the Playwright lifecycle used by the toolkit. In attach mode `start()`
  connects to the validated endpoint and `quit()` only disconnects.

The inspection surface is only exposed when `connection_mode: attach` is
configured. In the normal `launch` mode the existing catalog and browser
defaults remain unchanged. Attach mode excludes inherited `scrape`, `crawl`,
and `plan_create` tools so an inspection client cannot silently turn into a
general-purpose browser controller.

## Configuration & Parameters

### Keep the shipped launch configuration unchanged

The installed template and the example intentionally keep these live values:

```yaml
browsing:
  class: parrot_tools.browsing.toolkit.WebBrowsingToolkit
  kwargs:
    catalog_dir: .parrot/browsing_catalog
    headless: true
```

The `connection_mode` default is `launch`. Do not uncomment the attach block
in a shared installation. The attach settings shown in the two YAML files are
comments only; they are an operator recipe, not an enabled configuration.

### Dedicated Chrome profile and endpoint

Chrome 136 and later requires a dedicated data directory for remote debugging.
Do not use the ordinary profile that a person has open for daily browsing.
Create or copy a profile after quitting Chrome, omit lock files and caches,
and use that directory only for this debugging session. A same-user copy can
still use OS-keyring-encrypted cookies and passwords; copying it to another
host or account does not make those secrets portable.

Start the copy with remote debugging enabled, for example:

```bash
google-chrome \
  --user-data-dir="$HOME/.config/chrome-debug" \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9222
```

Before starting MCP, verify the local endpoint with an async HTTP client:

```bash
curl --fail --silent http://127.0.0.1:9222/json/version
```

The response must contain a browser WebSocket whose host is loopback and whose
port is `9222`. The toolkit performs the same bounded `/json/version` check and
then calls Playwright `connect_over_cdp` with `no_defaults=True`. It accepts
only a literal loopback `http://` endpoint with an explicit port from 1 through
65535 and an optional trailing slash. Credentials, paths, query strings,
fragments, redirects, non-loopback hosts, and a fallback to launching Chrome
are rejected.

Use one MCP process and one trusted client for the endpoint. An endpoint is not
an authorization mechanism: any process that can reach it can potentially see
the pages permitted by the Chrome connection. `allowed_origins` narrows this
toolkit's page and action scope, but it does not sandbox Chrome or stop a user
from navigating the page independently.

### Attach settings

The same commented block appears under `kwargs` in both
`packages/ai-parrot/src/parrot/mcp/_toolkit_templates/browsing.yaml` and
`examples/mcp-toolkits.yaml`:

```yaml
# driver_type: playwright
# browser: chrome
# connection_mode: attach
# cdp_endpoint_url: http://127.0.0.1:9222
# record_video: false
# capture_console: true
# capture_network: true
# max_console_messages: 1000
# max_network_requests: 500
# allowed_origins: ["http://localhost:5173"]
# allow_json_bodies: false
# capture_websockets: false
# allow_interception: false
```

| Setting | Default and effect | Attach-time rejection or boundary |
|---|---|---|
| `driver_type` / `browser` | Must select Playwright and Chrome for this workflow. | Selenium, Obscura, and non-Chrome backends are rejected. |
| `connection_mode` | `launch`; `attach` is the only mode that enables inspection. | No implicit attach, launch fallback, or per-call override. |
| `cdp_endpoint_url` | Required only in attach mode; local loopback endpoint above. | Missing, remote, malformed, credentialed, redirected, or path/query/fragment endpoints fail closed. |
| `record_video` | `false` in the attach recipe. | Recording is incompatible with external attachment; launch-mode recording behavior is unchanged. |
| `capture_console` | `true`; records console and page-error entries for the selected page. | When false, console reads are unavailable; no raw console arguments are evaluated. |
| `capture_network` | `true`; records request lifecycle entries for the selected page. | When false, network reads and HAR export are unavailable. |
| `max_console_messages` | `1000`, bounded to 1–5000. | Invalid or out-of-range values are rejected before connection. |
| `max_network_requests` | `500`, bounded to 1–5000. | Invalid or out-of-range values are rejected before connection. |
| `allowed_origins` | Empty means all eligible HTTP(S) origins for basic diagnostics. The example narrows it to localhost. | Values must be exact HTTP(S) scheme/host/effective-port origins; no wildcard, credentials, path, query, or fragment. Bodies, interception, and catalog execution require a non-empty allowlist. |
| `allow_json_bodies` | `false`; JSON body reads are opt-in. | Reads return `capability_disabled` unless enabled and separately confirmed. |
| `capture_websockets` | `false`; frames are not retained by default. | Frame listing is unavailable unless enabled; previews still require an allowed origin. |
| `allow_interception` | `false`; no request mutation by default. | Start/stop calls are unavailable unless enabled, confirmed, and scoped to one exact path. |
| `include_other_contexts` | `false` even though it is not shown in the minimal block. | Only the default context is eligible unless explicitly enabled in the trusted debugging configuration. |

The attach path requires the existing session reuse and action confirmation
settings. It rejects `session_based: false`, `confirm_runs: false`, profile,
binary, channel, emulation, and other launch-only overrides. `headless` is
ignored for attach; it does not change the externally owned Chrome window.
Use Playwright 1.60.0 in the workspace (or a standalone scraping install at
least 1.60.0) and a QuerySource release whose metadata is compatible with that
version. The approved upgrade is coordinated: do not add a local Playwright
override or claim that simulated QuerySource metadata is a runtime proof.

## Usage Examples

### Attach, select, reproduce, and read evidence

Start the dedicated profile, verify `/json/version`, and start the local MCP
server with a private copy of the commented configuration. Then use this
sequence through `tools/call`:

```text
get_browser_status()
  → {mode:"attach", connected:false, tab_id:null, capture_id:null}
list_tabs(title="Checkout")
  → {session_id:"sA", tabs:[{tab_id:"sA.tB", title:"Checkout", url:"http://localhost:5173/checkout", selected:false}, ...]}
select_tab(tab_id="sA.tB")
  → {session_id:"sA", tab_id:"sA.tB", capture_id:"cB", started_at:"..."}
[the operator reproduces the failure in the selected tab]
list_console_messages(capture_id="cB", levels=["error"], limit=50)
list_network_requests(capture_id="cB", resource_types=["xhr","fetch"], status_min=400, limit=50)
get_network_request(capture_id="cB", request_id="r7")
```

`get_browser_status` never connects. `list_tabs` connects lazily and lists
only eligible HTTP(S) pages with sanitized title and URL. Duplicate tabs with
the same URL or title remain separate records: select the opaque `tab_id`
returned for the exact row, never “the first tab”. Selection does not focus,
navigate, or modify the page. Selecting the same live page again is idempotent
and returns the same `capture_id`.

The operator should reproduce the problem manually in Chrome after selection;
the capture begins after listeners are installed and contains only events from
that page. A reload retains the capture and adds a navigation boundary:

```text
reload_tab(capture_id="cB", confirm=true)
  → {status:"ok", result:{session_id:"sA", tab_id:"sA.tB", capture_id:"cB", reloaded:true, ...}}
list_console_messages(capture_id="cB", text="failed", since="2026-12-27T10:00:00Z", cursor="...", limit=20)
list_network_requests(capture_id="cB", url="/api/", failed_only=false, since="...", cursor="...", limit=20)
```

Console filters are literal and case-insensitive; `levels` accepts
`debug`, `info`, `log`, `warning`, and `error`. Network filters accept literal
URL text, resource types, inclusive status bounds 100–599, `failed_only`, and
an RFC 3339 `since` timestamp. Both list calls return a bounded capture page
with items, `next_cursor`, `has_more`, `dropped`, and `gap`. Reads do not
consume records. Reuse a cursor only with the same capture, stream, and
normalized filters. If retention overtakes a cursor, the response reports a
gap and resumes at the oldest retained item; malformed, foreign, or mismatched
cursors are rejected.

### Advanced evidence and temporary control

Advanced capabilities are disabled in the example. Enable them only after
consent from the data owner and with a narrow origin allowlist. Every advanced
mutation or sensitive read is separately confirmed by MCP.

```text
export_har(capture_id="cB", confirm=true)
  → {status:"ok", result:{log:{version:"1.2", ...}, omitted:0, loss:0, truncated:false}}
get_response_json(capture_id="cB", request_id="r7", confirm=true)
  → {status:"ok", result:{...parsed JSON value...}}
list_websocket_frames(capture_id="cB", socket_id="ws1", direction="received", cursor="...", limit=50)
start_request_interception(capture_id="cB", path="/api/checkout", ttl_seconds=30, confirm=true)
  → {status:"ok", result:{rule_id:"rule1", hits:0, expires_at:"..."}}
stop_request_interception(capture_id="cB", rule_id="rule1", confirm=true)
get_page_metrics(capture_id="cB")
  → {status:"ok", result:{metrics:{JSHeapUsedSize:{value:..., unit:"bytes"}, ...}, missing:[...], timestamp:"..."}}
```

`export_har` returns a bounded HAR 1.2 object inline; it never writes a file,
restarts the context, or records traffic retroactively. It includes completed
HTTP responses only, uses `-1` for unknown optional values, and reports
omission, loss, and truncation outside `log`. `get_response_json` reads one
retained, finished response without replay. It requires the body opt-in,
confirmation, same allowed origin for the page and response, JSON or `+json`
MIME, identity encoding, a known length no larger than 64 KiB, valid JSON, and
nesting no deeper than 16. Binary, compressed, missing, expired, oversized,
invalid, or released bodies return an error rather than a raw fallback.

`list_websocket_frames` is paginated like the other streams. It keeps only
bounded sanitized metadata and, for explicitly allowed origins, a 512-byte
text preview; binary data remains metadata. `start_request_interception`
installs one confirmed abort rule for the selected capture only. `path` must
be an exact same-origin absolute path for GET fetch/XHR traffic, with no
wildcards, credentials, query, fragment, or traversal; `ttl_seconds` is 1–60.
Only the exact URL matches: a request that adds a query string to that path is
delivered normally and is not counted. Aborted requests are listed with
`intercepted: true`.
The rule is removed on explicit stop, expiry, navigation, tab switch, clear,
failure, or disconnect, and paused requests are always released. Cache and
service-worker traffic may bypass the route, so the absence of an intercepted
request is not proof that the server was never called. `get_page_metrics`
uses only the allowlisted performance counters and detaches its temporary CDP
session in all cases; it reports units and a `timestamp`, and lists unavailable
counters in `missing`.

### Catalog actions on a selected tab

The catalog remains the deterministic control plane. In launch mode these
calls keep their existing behavior and confirmation rules. In attach mode,
select a tab first and pass its current `capture_id` to every call:

```text
run_site_action(
  site="checkout", action="open-order",
  params={"order_id":"A-42"}, include_requires=true,
  stop_on_error=true, capture_id="cB"
)
run_site_sequence(
  site="checkout",
  plan=["login", {"action":"open-order", "params":{"order_id":"A-42"}}],
  params={}, include_requires=true, stop_on_error=true, capture_id="cB"
)
execute_web_task({
  "site":"checkout", "action":"open-order",
  "data":{"order_id":"A-42"}, "capture_id":"cB"
})
```

`run_site_action` takes a site slug/alias/domain/title, one catalog action,
optional declared parameters, `include_requires`, `stop_on_error`, and the
optional `capture_id` that is mandatory in attach mode. It expands
prerequisites and composites, runs on the selected page, and returns the
existing per-action outcomes and merged extraction. `run_site_sequence` takes
the same site, an ordered list of action names or `{action, params}` entries,
shared parameters, and the same control flags; prerequisites are deduplicated
across the sequence. `execute_web_task` takes a validated `{site, action |
plan, data, capture_id}` request and returns the structured sequence result.
Its repairable errors include `unknown_site` with known sites,
`unknown_action` with available actions, `missing_params` with expected
parameters, and `invalid_request`/`invalid_plan` validation details.

All three calls remain confirmation-gated, validate the selected capture and
allowed origin before setup, revalidate before every nested step and final
extraction, and refuse a changed or stale target. A failed or disallowed
catalog call has no replacement-tab fallback. Attach mode also rejects
cross-origin catalog steps and does not expose arbitrary scraping, crawling,
script execution, or CDP commands.

## Tool contract and failure handling

Inspection calls use `{status:"ok", result:...}` or
`{status:"error", error:{code, message, retryable}}`. Common errors are
`invalid_config`, `invalid_argument`, `unsupported_mode`, `cdp_unavailable`,
`cdp_timeout`, `disconnected`, `unknown_tab`, `tab_closed`,
`no_tab_selected`, `stale_capture`, `capture_disabled`, `invalid_cursor`,
`entry_unavailable`, `origin_denied`, `capability_disabled`,
`body_unavailable`, `route_busy`, and `cleanup_failed`. Error messages do not
include browser stacks, raw URLs, tokens, or payloads. Retry only a temporary
connection failure or timeout; never retry a mutation automatically.

`get_console_message` takes `capture_id` and a listed `message_id`; it returns
the bounded sanitized message and optional stack/source location, or
`entry_unavailable` without a payload. `get_network_request` takes
`capture_id` and a listed `request_id`; it returns one sanitized request hop,
status, timing, failure, and redirect links, never bodies or raw headers.
`clear_browser_logs` takes the current `capture_id`, requires confirmation,
disposes the toolkit journal, rotates to a new capture on the same tab, and
invalidates old IDs, cursors, details, and routes. It does not clear Chrome's
own logs. `close_browser` has no arguments and returns
`{closed, recording_path}`; in attach mode `recording_path` is `null` and
external Chrome survives.

## Privacy, retention, and recovery

Capture is bounded to configured counts, 4 MiB serialized evidence, 15
minutes per entry, 4 KiB individual strings, and 16 KiB stacks. Old entries
are evicted first and drops are counted. URLs lose credentials, query strings,
and fragments; textual tokens and sensitive fields are recursively scrubbed
before retention and output, including titles, embedded URLs, console text,
frames, and errors. The scrubber cannot guarantee recognition of an unlabeled
secret, so do not reproduce passwords, access tokens, or private payloads in
the page while capture is enabled. No cookies, raw headers, request post data,
remote handles, response cache, or persistent capture file is retained.

If the selected tab closes, reads return `tab_closed` until a fresh selection.
If Chrome disconnects, all mappings and capture IDs are purged; reconnect only
by calling `list_tabs` again, which issues fresh session and tab IDs. If a
capture is stale or evidence has been evicted, preserve the gap/error as part
of the diagnosis rather than guessing missing history. Close and reconnect
when the endpoint is unavailable, the selected page has navigated outside the
allowlist, or cleanup reports a failure. `close_browser`, MCP EOF, cancellation,
and repeated stop are idempotent cleanup paths that release listeners and
routes without terminating externally owned Chrome.

### Troubleshooting checklist

- `invalid_config` or `unsupported_mode`: confirm Playwright 1.60.0+, Chrome,
  `session_based: true`, confirmation enabled, no launch-only overrides, and
  `record_video: false`.
- `cdp_unavailable` or `cdp_timeout`: verify the dedicated Chrome process,
  loopback address, port, `/json/version`, and browser WebSocket; start a new
  MCP client rather than retrying with a weaker connection option.
- No tabs listed: use an HTTP(S) page in the eligible context and check the
  exact origin allowlist. Internal, extension, worker, and disallowed targets
  are intentionally omitted.
- Duplicate tabs: reproduce only in the selected opaque ID, then compare the
  returned sanitized title/URL and `context_id`; never rely on tab order.
- Missing network history: check capture start time, retention counters,
  cache, service workers, and whether the connection existed before selection.
  A missing response body is reported as unavailable; it is never replayed.
- `origin_denied`, `capability_disabled`, or `route_busy`: narrow the request,
  obtain the required explicit consent/confirmation, or stop the existing rule
  before trying again.
- To finish: call `close_browser()` and stop the MCP process. This clears the
  toolkit's in-memory evidence and is irreversible; it does not erase Chrome
  history, cookies, or the external tab.

## Architecture

```
"dame las citas del tag love"
        │
        ▼
WebNavigatorAgent (Agent + system prompt)
        │  WebTaskRequest {site: "quotes", action: "quotes-by-tag", data: {tag: "love"}}
        ▼
WebBrowsingToolkit.execute_web_task
        │  resolves site → loads catalog/<site>/<action>.json
        │  injects prerequisites (requires: [login]) once per sequence
        ▼
Playwright / Selenium driver (fixed at construction)
        │  user_data_dir + profile_directory + browser_channel="chrome"
        ▼
Google Chrome (your profile)
```

## The agent

```python
from parrot.bots.agent import Agent
from parrot_tools.browsing import WebBrowsingToolkit


class WebNavigatorAgent(Agent):
    def __init__(
        self,
        user_data_dir=None,
        profile_directory="Default",
        catalog_dir="examples/webbrowsing/catalog",
        driver_type="playwright",
        headless=True,
        **kwargs,
    ):
        self.browsing_toolkit = WebBrowsingToolkit(
            catalog_dir=catalog_dir,
            driver_type=driver_type,
            browser="chrome",
            headless=headless,
            user_data_dir=user_data_dir,
            profile_directory=profile_directory if user_data_dir else None,
            # Launch the system Chrome so keyring-encrypted data is readable
            browser_channel="chrome" if user_data_dir else None,
            confirm_runs=False,   # demo; keep True for production sites
        )
        super().__init__(
            name="WebNavigator",
            tools=[self.browsing_toolkit],
            system_prompt=SYSTEM_PROMPT,
            **kwargs,
        )

    async def close(self):
        await self.browsing_toolkit.close_browser()
```

| Constructor arg | Description |
|---|---|
| `user_data_dir` | Chrome user-data directory (`~/.config/google-chrome`, `~/Library/Application Support/Google/Chrome`, `%LOCALAPPDATA%\Google\Chrome\User Data`). `None` → clean, profile-less browser. |
| `profile_directory` | Profile folder inside `user_data_dir` (`Default`, `Profile 1`, …). |
| `catalog_dir` | Catalog root: one folder per site, one JSON per action. |
| `driver_type` | `"playwright"` or `"selenium"` — fixed for the agent's lifetime. |
| `headless` | Run without a window. |
| `**kwargs` | Forwarded to `Agent` (`llm`, `use_llm`, …). |

The system prompt tells the model to build one `WebTaskRequest`, to repair
it from the structured error hints when the toolkit returns
`status="error"`, and to use `list_sites` / `list_site_actions` when
unsure — never to invent steps.

## Running the example

```bash
source .venv/bin/activate
uv pip install ai-parrot-tools playwright
playwright install chromium

# Clean browser, headless
python examples/agents/webbrowser/webbrowsing_agent.py "dame las citas del tag love"

# Visible window
HEADLESS=0 python examples/agents/webbrowser/webbrowsing_agent.py "inicia sesión en quotes"

# Against your real Chrome profile
CHROME_USER_DATA=~/.config/google-chrome CHROME_PROFILE="Profile 1" HEADLESS=0 \
python examples/agents/webbrowser/webbrowsing_agent.py "inicia sesión en quotes y lista la portada"
```

| Env var | Default | Purpose |
|---|---|---|
| `CHROME_USER_DATA` | — | User-data directory; unset → profile-less browser. |
| `CHROME_PROFILE` | `Default` | Profile folder inside `CHROME_USER_DATA`. |
| `HEADLESS` | `1` | `0` shows the browser. |

!!! warning "Chrome locks a profile in use"
    Close Chrome before running with `CHROME_USER_DATA`, or point the agent
    at a copy of the directory (next section).

Programmatic use:

```python
agent = WebNavigatorAgent(
    user_data_dir="~/.config/google-chrome",
    profile_directory="Default",
    driver_type="playwright",
    headless=False,
    llm="google:gemini-3.8-flash",
)
await agent.configure()
answer, _ = await agent.invoke("dame las citas del tag love")
await agent.close()
```

## Copying your Chrome profile

Working on a copy avoids the profile lock and protects your real profile
from anything the agent does. Quit Chrome first (otherwise the SQLite
cookie/history databases may be copied mid-write) and skip the caches.

=== "Linux"

    ```bash
    SRC="$HOME/.config/google-chrome"      # chromium: ~/.config/chromium
    DST="$HOME/.config/chrome-debug"

    pkill -x chrome 2>/dev/null; sleep 2
    rsync -a --delete \
      --exclude='Singleton*' \
      --exclude='*/Cache/' --exclude='*/Code Cache/' --exclude='*/GPUCache/' \
      --exclude='*/Service Worker/CacheStorage/' --exclude='GrShaderCache/' \
      "$SRC/" "$DST/"
    ```

=== "macOS"

    ```bash
    SRC="$HOME/Library/Application Support/Google/Chrome"
    DST="$HOME/chrome-debug"

    osascript -e 'quit app "Google Chrome"'; sleep 2
    rsync -a --delete \
      --exclude='Singleton*' \
      --exclude='*/Cache/' --exclude='*/Code Cache/' --exclude='*/GPUCache/' \
      --exclude='*/Service Worker/CacheStorage/' --exclude='GrShaderCache/' \
      "$SRC/" "$DST/"
    ```

- `Singleton*` (`SingletonLock`, `SingletonSocket`, `SingletonCookie`) are
  Chrome's lock files — never copy them; delete them from `$DST` if Chrome
  claims the copy is already in use.
- Find which `Profile N` is which in `chrome://version` (*Profile Path*)
  or `jq '.profile.info_cache' "$SRC/Local State"`.
- Cookies and passwords are encrypted with the OS keyring
  (`libsecret` / Keychain), bound to the **user**, not the path: the copy
  stays readable on the same machine and account, not on another host.
  macOS may prompt for "Chrome Safe Storage" access the first time.
- Re-run the `rsync` to refresh the copy with new sessions.

Use `$DST` both as `CHROME_USER_DATA` here and as `--user-data-dir` when
[starting Chrome with remote debugging](web-agent.md#attaching-to-your-own-chrome-remote-debugging)
for `WebAgent`.

## The action catalog

The catalog is plain JSON on disk — `catalog/<site>/_site.json` plus one
file per action. Scripts use the same `BrowserAction` DSL as
`WebScrapingToolkit` (`navigate`, `click`, `fill`, `extract`, `loop`, …)
with `{{param}}` placeholders.

```json title="catalog/quotes-toscrape-com/_site.json"
{
  "site": "quotes-toscrape-com",
  "base_url": "https://quotes.toscrape.com",
  "title": "Quotes to Scrape",
  "aliases": ["quotes", "toscrape"]
}
```

```json title="catalog/quotes-toscrape-com/quotes-by-tag.json"
{
  "name": "quotes-by-tag",
  "kind": "operation",
  "params": {"tag": {"description": "Tag slug to browse", "required": true, "example": "love"}},
  "steps": [
    {"action": "navigate", "url": "https://quotes.toscrape.com/tag/{{tag}}/"},
    {"action": "extract", "selector": "div.quote", "multiple": true,
     "extract_name": "quotes",
     "fields": {"text": {"selector": "span.text"},
                "author": {"selector": "small.author"},
                "tags": {"selector": "div.tags a.tag", "multiple": true}}}
  ]
}
```

**Composite** actions chain other actions and declare prerequisites that
are injected **once per sequence** (a login runs a single time even if
several composed actions require it):

```json title="catalog/quotes-toscrape-com/login-and-list.json"
{
  "name": "login-and-list",
  "kind": "composite",
  "requires": ["login"],
  "compose": [{"action": "list-quotes", "params": {}}],
  "params": {"username": {"required": true, "default": "parrot"},
             "password": {"required": true, "default": "parrot"}}
}
```

Regenerate the sample catalog with `python examples/webbrowsing/seed_catalog.py`;
`examples/webbrowsing/local_demo.py` replays it offline (no LLM, no
network) and doubles as a smoke test.

## The structured contract (`execute_web_task`)

```json
{"site": "quotes", "action": "quotes-by-tag", "data": {"tag": "love"}}
```

Multi-step flows use `plan` instead of `action`:

```json
{"site": "quotes", "data": {"username": "parrot", "password": "parrot"},
 "plan": [{"action": "login"}, {"action": "top-tags"}]}
```

Failures come back **structured and repairable** instead of raising, so the
LLM self-corrects in one round-trip:

| `error.code` | Hint returned |
|---|---|
| `unknown_site` | `known_sites` (slug, title, aliases) |
| `unknown_action` | `available_actions` (name, description, params) |
| `missing_params` | `expected_params` per action + `provided_data` |
| `invalid_request` / `invalid_plan` | validation message |

`WebTaskRequest` is a Pydantic model, so it can also be used directly as a
structured-output schema.

### Toolkit tools

| Tool | Purpose |
|---|---|
| `execute_web_task` | The one-shot structured entry point described above. |
| `list_sites`, `list_site_actions`, `get_site_action` | Catalog discovery. |
| `run_site_action`, `run_site_sequence` | Run one action / an explicit sequence (gated by `confirm_runs`). |
| `register_site`, `save_site_action`, `delete_site_action` | Catalog authoring. `save_site_action` rejects literal credentials — use an `authenticate` step with `credential_provider` + a `credential_resolver` (CredentialBroker). |
| `close_browser` | End the persistent session. |

### `WebBrowsingToolkit` options

| Arg | Default | Notes |
|---|---|---|
| `catalog_dir` | `"browsing_catalog"` | Catalog root. |
| `driver_type` | — | `"playwright"` / `"selenium"`, fixed at construction. |
| `user_data_dir`, `profile_directory`, `browser_channel` | `None` | Real Chrome profile; `browser_channel="chrome"` launches system Chrome. |
| `session_based` | `True` | One browser instance across every run until `close_browser()`. |
| `headless` | `False` | Catalogued flows are visible by default. |
| `confirm_runs` | `True` | Marks `run_site_action` / `run_site_sequence` as HITL-confirmed tools. |
| `max_loop_iterations` | toolkit default | Hard cap on every `loop` step (save time + run time). |
| `credential_resolver`, `human_channel` | `None` | Credential broker and `await_human` channel. |

## Choosing between the two web agents

| | `WebNavigatorAgent` | `WebAgent` |
|---|---|---|
| Browser control | Playwright/Selenium launch Chrome | Attaches to a running Chrome via CDP (starts one asynchronously if none answers, unless `ensure_running=False`) |
| What the LLM does | Picks a catalogued action (deterministic replay) | Navigates freely with DevTools tools |
| Profile | `user_data_dir` + `profile_directory` in the constructor | `--user-data-dir` when starting Chrome |
| Extra deps | `playwright` or `selenium` | Node / `npx` (`chrome-devtools-mcp`) |
| Best for | Repeatable flows on known sites | Exploration, QA suites, debugging (console, network, screenshots) |

## See also

- `examples/agents/webbrowser/README.md` — runnable walkthrough (ES).
- `examples/webbrowsing/README.md` — catalog reference and offline demo.
- [WebAgent](web-agent.md)
- [Tools Reference](../tools/tools.md)
