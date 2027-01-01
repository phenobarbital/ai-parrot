---
type: feature
base_branch: dev
status: approved
feature_id: FEAT-1106
projects: [ai-parrot-server, ai-parrot]
tags: [mcp, agenttalk, pbac, ssrf, secrets, tenant, ledger-fix]
e2e:
  policy: none
  reason: Handler, session and transport fixes covered by deterministic tests that drive the real handlers with request, store and transport doubles. No deployment or external service is involved.
docs:
  policy: none
---

# Feature Specification: Handlers and MCP activation fixes (group 5)

**Feature ID**: FEAT-1106
**Date**: 2027-01-01
**Author**: Claude (sdd-fix)
**Status**: approved
**Target version**: next patch release

---

## 1. Motivation & Business Requirements

### Problem Statement

`/sdd-fix` grouped 27 ledger issues about MCP-server activation, session state, PBAC coverage, SSRF and secret
logging in `packages/ai-parrot-server/src/parrot/handlers/`, `packages/ai-parrot/src/parrot/mcp/` and a few
bots/manager items. Each issue was checked against `origin/dev` `24c1eed180` before planning. The result:

**Already fixed on dev — a regression test is linked to the issue, no behaviour changes (10 issues).**

| Issue | Fixed by | Evidence task |
|---|---|---|
| `issue:88b3fc8b7599` (critical) chat `method_name` could call `add_*_mcp_server` | `d2e08ba8c6` | M1 |
| `issue:43a50dd8292c` POST/DELETE mcp-servers answered 401 | `6d2e4e0d03` | M1 |
| `issue:1812e7081f0b` POST skipped the PBAC MCP filter and the agent access check | `ee5e3542ed` | M1 |
| `issue:04ec405a2fa4` session-owned server usable after a tenant switch | `77ee9dc947` | M1 |
| `issue:a4fd282621cb` POST accepted stdio servers for tenants | `77ee9dc947` | M1 |
| `issue:3d6a5f91d4a0` PATCH accepted internal HTTPS destinations | `ff8958f828` | M1 |
| `issue:411681b74a55` AgentTalk dropped and leaked session-owned MCP clients | `4c9ca379e1`, `448adec0c0` | M1 |
| `issue:430b7cc2b487` `MCPClient.connect` left the transport open | `82d5f277a2` | M10 |
| `issue:9e9c7ea2105a` connect failures logged raw remote text | `82d5f277a2` | M10 |
| `issue:89f737c9e7c9` `test_stream_aclose_emits_failed_once` failed | passes on dev (41 passed, three runs); last changes to that path: `82b70c33f7`, `6e2d2c3dfb` | M4 |

**Resolved the other way (1 issue).** `issue:f010a27ccadd` asked for a `token_store` parameter on
`create_netsuite_mcp_server`. Commit `8c758aa3c1` made the factory reject it on purpose
(`test_token_store_kwarg_removed`). No parameter is added; M15 keeps that test green and records the commit.

**Still present (9 issues).**

- `issue:01d99fd8fd81` — after the destination check, chrome-devtools and QUIC resolve on their own: the catalog
  default `http://127.0.0.1:9222` is admitted unchecked, and the QUIC client resolves the host name again.
- `issue:fcdf25acdf61` — a saved MCP preference and its Vault credential are keyed by user, agent and server only, so a
  server activated under tenant A is restored, with A's credential, under tenant B.
- `issue:2260e96b14e7` — DELETE uses the path name for the live client, the preference and the credential, but POST
  registers the client under the config name and saves the rest under the registry slug.
- `issue:13bbb4f4df38` — a server activated by POST lives only in a `ToolManager` kept in process memory, so a
  session rebuilt from its serialized data (Redis session storage) has lost it.
- `issue:f17dfd98cedf` — a PATCH with `mcp_servers` restricts a clone of the manager and commits the unrestricted one.
- `issue:b1f6d281e039` — `WebSocketMCPSession` logs the full URL and the exception objects.
- `issue:66b5174d493d` — NetSuite activation takes `user_id` from the client, stores every user's tokens under the
  `"default"` scope and overwrites the process-wide OAuth provider entry.
- `issue:ba2ec0bff0af` — `BotManager` caches a crew with an empty tenant under `":name"`, which `remove_crew` never
  finds; the crew DELETE endpoint ignores the result.
- `issue:20263198e8c3` — `BaseBot` reads `_hitl_journal` with `getattr` in three places although the property
  exists; a DataFrame column-label collision is logged as "not serializable".

**Partially fixed — the remainder is planned (7 issues).**

- `issue:c18f1cca282f` — POST destination check exists (`ee5e3542ed`, `956b27b572`). Left: the QUIC `cert_path`
  parameter, a server-side file path the user chooses.
- `issue:4481d566aac4` — a failed scope resolution now answers 503/401 (`233460587a`). Left: restore answers 200
  without saying which saved servers it skipped, and a cancelled connect waits for the whole remote connect.
- `issue:ef0bd477f89f` — POST no longer echoes remote text (`82d5f277a2`). Left: `SseMCPSession`,
  `MCPServerItemHandler.delete`, `MCPToolProxy._execute` and the rate-limit warning of `MCPClient.call_tool`.
- `issue:18e38d6d4e9b` — restore filters saved params (`956b27b572`). Left: the `websocket` catalog entry types
  `auth_config` and `headers` as plain strings, so POST saves them in plaintext.
- `issue:47a1097366b3` — `DeepLinkResumeHandler.resume` authorizes (`f57fef3483`). Left: the invoker runs the turn
  without the admitted context or an agent session, and `handle()` is a public method that authorizes nothing.
- `issue:0628768e8967` — every route the issue names is gated since `f57fef3483`. Left in scope: a regression
  inventory that pins the current state. Left out of scope: the ungated routes listed in Non-Goals.
- `issue:b9eeeba54176` — seven review suggestions. In scope: item (5), the knowledge stream ends with no marker after
  a refusal. The other six are listed in Non-Goals.

### Goals

- G1. Every issue already fixed on dev has a named, passing regression test, so it can be closed with evidence.
- G2. A user cannot make the server process reach internal addresses through a chrome-devtools or QUIC MCP server.
- G3. A saved MCP preference, its Vault credential and its removal are bound to the tenant that activated it.
- G4. A server activated by POST keeps working when the session is rebuilt from its serialized data.
- G5. No MCP log line, tool result or error message carries remote error text, an event payload or a full URL, and
  WebSocket credentials are stored in Vault.
- G6. NetSuite activation always runs as the authenticated user.
- G7. The web deep-link resume turn runs under the admitted caller; the knowledge stream marks a refusal; crew cache
  keys match what removal looks for; the two `bots/base.py` and `handlers/agent.py` review leftovers are fixed.

### Non-Goals (explicitly out of scope)

- Gating the routes that still take no Navigator decision: `handlers/crew/execution_handler.py`,
  `handlers/flows/checkpoints.py`, `handlers/llm.py`, `handlers/agents/abstract.py`, `handlers/openai_compat.py`, and
  the handlers that rely on `bot.session()` alone (`prompt.py`, `studio/meta_agent.py`, `studio/testing/_ask.py`,
  `testing_handler.py`). They need owner decisions on action and resource names (§8 Q9).
- `issue:b9eeeba54176` items (1), (2), (3), (4), (6) and (7): cross-handler refactors, a security decision on the
  session-derived respondent check, and data-model work (§8 Q10).
- Migrating stored data: preferences saved before this feature, WebSocket credentials already saved in plaintext,
  and NetSuite tokens stored under the `"default"` scope.
- Pinning the resolved address inside the QUIC transport, or a configuration switch that re-enables user-chosen
  chrome-devtools servers.
- Changing the key of the saved-preference stores or of the OAuth provider registry.
- Making `enable_mcp_restore` the default.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a1744c829152f57ce0ab5be0b51a8aba55e1f3d7138fc32016630c4157a525f3 evaluation_digest=sha256:a2226fc5e171b3c9978d5dbd81b8b8fec4fd1d128c3f56096d5252aaf6c70be7 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Security choices with an open design question take the deny-by-default side. Each is listed in §8.

**MCP destinations (M2).** `session_mcp.admit_destination` is the single check for servers a user activates and for
saved preferences restored afterwards. It now refuses every user-chosen `chrome-devtools` server, and admits a
user-chosen `quic` server only when its host is a public IP literal and no `cert_path` is given. Servers an operator
registered in the tenant tooling policy never reach this function and keep working.

**Tenant binding (M3, M5, M6).** `UserMCPServerConfig` gains two optional fields, `tenant` and `config_name`. POST
writes both, and names the Vault credential with `session_mcp.credential_name(server, agent_id, tenant)`. Restore
keeps only the preferences whose `tenant` equals the request tenant. DELETE loads the caller's record, matches the
path name against the slug and the config name, removes only live clients activated by the current tenant, and
deletes the credential the record names. A record with `tenant is None` is restored for tenantless requests only.

**Session activation descriptor (M7).** POST also writes a data-only list into the Navigator session under
`{ref}_mcp_activations`: `[{"server": slug, "name": client name, "tenant": tenant}]`. A request whose session
carries entries for its tenant reconnects exactly those servers from the saved preference, through the existing
restore path, whether or not the agent sets `enable_mcp_restore`. The descriptor grants nothing: restore still
applies PBAC, the tenant filter, the tenant policy and the destination check.

**Restore feedback and cancellation (M8).** Restore records the slugs it was asked to connect and could not, and the
PATCH tool-configuration response lists them as `mcp_skipped`. A cancelled `connect_server` waits at most
`_CANCEL_GRACE_SECONDS`; a connect that finishes afterwards is unregistered and disconnected by a done-callback.

**Stored manager restriction (M9).** `_setup_agent_tools` applies `_restrict_configured_tools` to the manager staged
for the session as well as to the effective clone.

**Redaction (M11, M12, M13).** Log calls pass the server name and `type(exc).__name__`; URLs are reduced to their
host; `MCPConnectionError` messages carry the exception type with the original chained as `__cause__`;
`MCPToolProxy._execute` returns a fixed-format error naming the tool, the server and the exception type.

**WebSocket secrets (M14).** The `websocket` catalog entry types `auth_config` and `headers` as `SECRET`. POST sends
to Vault only the secret params whose value is not `None`, so an activation without credentials does not depend on
Vault.

**NetSuite identity (M15, M16).** The factory writes `user_id` to the config and registers the OAuth provider only
in delegated mode or when `mcp:<name>` is not registered yet. The catalog stops declaring `user_id`; POST and
restore set it from the authenticated identity with `bind_session_identity`.

**Deep-link resume (M17).** `_inject` passes the admitted `PermissionContext` to the invoker. The invoker refuses
without one, and otherwise runs the turn inside `agent.session(authorized_identity=context)` and passes the context
and its tenant to `ask`. `handle` becomes the private `_handle`.

**Remaining items (M4, M18, M19, M20).** `BaseBot` reads the journal through `hitl_journal`; a column-label collision
logs its cause; the knowledge stream writes `[error] Access denied` after a refusal; crew cache keys use the
normalized tenant and removal purges the id alias; a textual inventory test pins which handler modules reference a
Navigator gate.

### Component Diagram

```
POST /{agent}/mcp-servers ──→ admit_destination (M2) ──→ Vault: credential_name (M5)
        │                                                   │
        ├──→ UserMCPServerConfig{tenant, config_name} (M3) ─┘
        └──→ session[{ref}_mcp_activations] (M7)
                         │
chat turn / PATCH ──→ _request_mcp_tools ──→ _restore_user_mcp_servers(only_names) ──→ connect_server (M8)
                                                    │ tenant filter (M5)
DELETE /{agent}/mcp-servers/{name} ──→ record lookup by slug or config name (M6) ──→ drop_activation (M7)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `session_mcp.admit_destination` | modified | chrome-devtools refused; QUIC literal-only, no `cert_path` |
| `UserMCPServerConfig` | extended | two optional fields; both stores write them |
| `AgentTalk._restore_user_mcp_servers` | modified | tenant filter, `only_names`, skipped bookkeeping, session identity |
| `MCPHelperHandler.post` / `MCPServerItemHandler.delete` / `MCPActiveHandler.get` | modified | tenant credential name, slug binding, activation descriptor, redaction |
| `authorize_protected_action` | used unchanged | the admitted context is what the deep-link invoker receives |
| `BotManager._normalize_tenant` | used | crew cache keys |

### Data Models

```python
# packages/ai-parrot/src/parrot/mcp/registry.py
class UserMCPServerConfig(BaseModel):
    tenant: Optional[str] = None        # tenant that activated the server
    config_name: Optional[str] = None   # name of the live client the factory produced

# Navigator session, key f"{ref}_mcp_activations" — JSON-serializable, no URL, parameter or secret
[{"server": "<registry slug>", "name": "<live client name>", "tenant": "<tenant or None>"}]
```

### New Public Interfaces

The HTTP surface gains one optional response key: the PATCH tool-configuration summary carries
`"mcp_skipped": [<slug>, ...]` when restore could not connect a saved server. `POST /{agent}/mcp-servers` answers 400
for `netsuite` when the body carries `user_id`. Function signatures are in the §3 Interface Skeletons.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Regression evidence for fixed MCP issues | R6 | existing tests of `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | G1, AC1 | docstring sentences | ~0 |
| M2: User-chosen destination hardening | R6 | `parrot.tools.egress.resolve_check`, `_quic_url` in `session_mcp.py` | G2, AC2, AC3, AC4 | two branches | ~10 |
| M3: Preference record fields | R6 | `UserMCPServerConfig` | G3, AC5 | two fields, two store writes | ~12 |
| M4: Journal property and collision log | R6 | `BaseBot.hitl_journal` property; module logger of `handlers/agent.py` | G7, AC29, AC30, AC32 | three right-hand sides, one log call | ~8 |
| M5: Tenant-scoped activation and restore | R7 | `hashlib` and `UserMCPServerConfig.tenant` (M3). Nothing names a tenant-scoped credential: Does NOT Exist `session_mcp.credential_name` (query: `grep -rn "def credential_name" packages/`) | G3, AC6, AC7 | 1 function, 2 call sites, 1 filter | ~20 |
| M6: DELETE resolves slug, config name and tenant | R7 | `MCPPersistenceService.load_user_mcp_configs`, `session_mcp.activator_tenant`. Nothing links a live client to its slug: Does NOT Exist `session_mcp.activator_slug` (query: `grep -rn "activator_slug" packages/`) | G3, AC8 | 2 functions, DELETE body | ~45 |
| M7: Session activation descriptor | R7 | `AgentTalk._restore_user_mcp_servers`, `session_mcp.write_servers` pattern. Nothing records a POST activation as data: Does NOT Exist `session_mcp.read_activations` (query: `grep -rn "_mcp_activations\|read_activations" packages/`) | G4, AC9 | 5 functions, 1 keyword, 3 call sites | ~70 |
| M8: Restore feedback and bounded cancel | R6 | `asyncio.wait`; the PATCH summary dict | AC10, AC11 | bookkeeping, 1 callback | ~35 |
| M9: PATCH restricts the stored manager | R6 | `AgentTalk._restrict_configured_tools` | AC12 | one conditional call | ~5 |
| M10: MCPClient.connect regression tests | R2 | `MCPClient._close_failed_session` — verified: `packages/ai-parrot/src/parrot/mcp/integration.py:445` | G1, AC13, AC14 | tests only | ~0 |
| M11: Core error-text redaction | R6 | two existing sites in `mcp/integration.py` | G5, AC15, AC16 | two expressions | ~6 |
| M12: WebSocket session log redaction | R6 | existing log sites in `transports/websocket.py` | G5, AC19 | seven expressions | ~9 |
| M13: SSE session and DELETE log redaction | R6 | existing log sites in `transports/sse.py` and `mcp_helper.py` | G5, AC17, AC18 | nine expressions | ~14 |
| M14: WebSocket secret params | R6 | `MCPParamType.SECRET`; the Vault write of `MCPHelperHandler.post` | G5, AC20 | two enum values, one filter | ~5 |
| M15: NetSuite factory user scoping | R7 | `OAuth2ProviderRegistry.get`, `MCPClientConfig.user_id`. Nothing binds a catalog parameter to the session identity: Does NOT Exist `parrot.mcp.registry.bind_session_identity` (query: `grep -rn "bind_session_identity\|session_identity_params" packages/*/src`) | G6, AC21 | 1 function, 2 conditions | ~18 |
| M16: NetSuite session identity wiring | R6 | `bind_session_identity` (M15), the undeclared-parameter refusal of POST, `session_mcp.declared_params` | G6, AC22 | two call sites, one descriptor row removed | ~6 |
| M17: Deep-link resume context | R6 | `AbstractBot.session(authorized_identity=)`, `BaseBot.ask(permission_context=, tenant=)` | G7, AC23, AC24 | one keyword, invoker body, one rename | ~20 |
| M18: Knowledge refusal marker | R6 | the `[error]` marker convention of `knowledge.py` | G7, AC25 | one statement | ~2 |
| M19: Crew cache keys | R6 | `BotManager._normalize_tenant` | G7, AC26, AC27, AC28 | normalized key, 4 comparisons, alias purge, one `if` | ~15 |
| M20: Protected-route inventory test | R7 | Nothing pins which handler modules take a Navigator decision: Does NOT Exist a handler authorization inventory test (query: `grep -rln "route_inventory\|protected_route\|GATED_HANDLERS" packages/ai-parrot-server/tests`) | AC31 | one test module, no production code | ~0 |

Totals: 20 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 14 · new 5 · deferred 0 · est. new LOC 300

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here goes
  back to the spec; it is not added during implementation.
- New test files are declared in §6 "New Test Files"; they are test code, not counted in "Est. LOC".

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1–M20 | no | — | every module has FILL IN steps that need the surrounding code read at execution time |

### Module 1: Regression evidence for fixed MCP issues
- **Path**: `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py`
- **Responsibility**: append `Regression for issue:<id> (fixed by <sha>).` to the docstring of each test that pins
  one of the seven issues fixed on dev. No test body changes.
- **Depends on**: nothing.

### Module 2: User-chosen destination hardening
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py`
- **Responsibility**: `admit_destination` refuses chrome-devtools; QUIC needs a public IP literal and no `cert_path`.
- **Depends on**: Module 1 (same test file).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/session_mcp.py  (modifies session_mcp.py:329, :334)
  # admit_destination — signature unchanged.
  #   "quic": True only for a public IP literal host and no cert_path parameter.
  #   "chrome-devtools": always False, the catalog default browser_url included.
  ```

### Module 3: Preference record fields
- **Path**: `packages/ai-parrot/src/parrot/mcp/registry.py`,
  `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py`,
  `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence_redis.py`
- **Responsibility**: add `tenant` and `config_name` to `UserMCPServerConfig`; both stores write and read them.
- **Depends on**: nothing.
- **Interface Skeleton**: see §2 Data Models. A record without the fields loads with both `None`.

### Module 4: Journal property and collision log
- **Path**: `packages/ai-parrot/src/parrot/bots/base.py`, `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: `BaseBot.conversation`, `ask` and `ask_stream` read `self.hitl_journal`;
  `_stream_data_payload` logs one warning naming the column-label collision. Also runs the existing
  `test_invoke_event_content.py` as evidence for `issue:89f737c9e7c9`.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/agent.py  (modifies agent.py:197)
  def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:  # verified: agent.py:175 — unchanged
      """... A column-label collision also logs one warning with the column and distinct-label counts.
      The wire value stays ``"not_serializable"``; no label is logged."""
  ```

### Module 5: Tenant-scoped activation and restore
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py`,
  `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py`,
  `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: tenant-scoped Vault name; POST saves `tenant`; restore keeps only the request tenant's records.
- **Depends on**: Modules 2, 3, 4 (shared files).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/session_mcp.py  (new function)
  def credential_name(server: str, agent_id: str, tenant: str | None) -> str:
      """Name the Vault entry holding a user's secrets for *server* on *agent_id*, one per activating tenant.

      Returns ``mcp_{server}_{agent_id}`` without a tenant (the historical name), otherwise that name
      followed by ``_`` and the first 16 hex digits of the tenant's SHA-256."""
  ```

### Module 6: DELETE resolves slug, config name and tenant
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py`,
  `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py`
- **Responsibility**: POST binds the slug on the live config and saves `config_name`; DELETE matches the path name
  against both names and acts only on what the caller's current tenant activated. Answers 503 when the scope cannot
  be resolved.
- **Depends on**: Module 5.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/session_mcp.py  (new functions, next to bind_activator_tenant)
  def bind_activator_slug(config: MCPServerConfig, slug: str) -> None:
      """Record the registry slug *config* was activated from; its own name may be one the user chose."""
  def activator_slug(config: MCPServerConfig) -> str | None:
      """Return the registry slug *config* was activated from, or ``None`` when none was recorded."""
  ```

### Module 7: Session activation descriptor
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py`,
  `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py`,
  `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: POST records, DELETE drops and GET active lists the session's activations; a request whose
  session carries them restores exactly those servers.
- **Depends on**: Module 6.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/session_mcp.py  (new functions, end of module)
  def activations_key(ref: str) -> str:
      """Session key of the data-only list of servers activated through ``POST /{agent}/mcp-servers``."""
  def read_activations(session: Any, ref: str, tenant: str | None) -> dict[str, str]:
      """Map registry slug to live client name for the servers *tenant* activated in this session.
      Returns an empty mapping for a missing session or key and for a malformed value."""
  def record_activation(session: Any, ref: str, slug: str, name: str, tenant: str | None) -> None:
      """Remember that *tenant* activated *slug* (live client *name*) in this session."""
  def drop_activation(session: Any, ref: str, slug: str, tenant: str | None) -> None:
      """Forget *tenant*'s activation of *slug*; does nothing when there is none."""
  # packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py  (new private helper)
  async def _activation_scope(request: web.Request, agent_id: str) -> tuple[Any, str]:
      """Return the request's session (or ``None``) and the agent's tooling reference."""
  # packages/ai-parrot-server/src/parrot/handlers/agent.py
  #   AgentTalk._restore_user_mcp_servers(..., only_names: set[str] | None = None)
  #   When given, restore only the saved preferences with these registry slugs. PBAC, the tenant filter,
  #   the tenant policy and the destination check still apply to each of them.
  ```

### Module 8: Restore feedback and bounded cancel
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py`,
  `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: `self._mcp_restore_skipped`, `mcp_skipped` in the PATCH summary, `_CANCEL_GRACE_SECONDS` and
  the late release in `connect_server`.
- **Depends on**: Module 7.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/session_mcp.py  (modifies session_mcp.py:358-369)
  _CANCEL_GRACE_SECONDS = 5.0
  async def connect_server(manager: ToolManager, config: MCPServerConfig) -> list[str]:  # signature unchanged
      """... A cancelled caller waits at most ``_CANCEL_GRACE_SECONDS``; a connect that finishes afterwards is
      unregistered and disconnected. The shielded connect task is never cancelled."""
  ```

### Module 9: PATCH restricts the stored manager
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: `_setup_agent_tools` also restricts the manager staged for the session.
- **Depends on**: Module 8.

### Module 10: MCPClient.connect regression tests
- **Path**: `packages/ai-parrot/tests/mcp/test_mcp_client_connect_cleanup.py`
- **Responsibility**: core-level regression tests for the cleanup and the log redaction fixed by `82d5f277a2`.
- **Depends on**: nothing.

### Module 11: Core error-text redaction
- **Path**: `packages/ai-parrot/src/parrot/mcp/integration.py`
- **Responsibility**: `MCPToolProxy._execute` returns a fixed-format error; the rate-limit warning logs the type.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/mcp/integration.py  (modifies integration.py:317, :494 — no signature change)
  #   MCPToolProxy._execute: on failure ToolResult(status="error", error=<tool, server and exception type only>);
  #   AuthorizationRequired still propagates.
  #   MCPClient.call_tool: the rate-limit give-up warning carries the exception type, never its text.
  ```

### Module 12: WebSocket session log redaction
- **Path**: `packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py`
- **Responsibility**: `WebSocketMCPSession` logs the server name and URL host on connect and exception types on
  failure; `MCPConnectionError` carries the type with `__cause__` set.
- **Depends on**: nothing.

### Module 13: SSE session and DELETE log redaction
- **Path**: `packages/ai-parrot-server/src/parrot/mcp/transports/sse.py`,
  `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py`
- **Responsibility**: `SseMCPSession` always logs like its public-only branch; the three best-effort log calls of
  `MCPServerItemHandler.delete` pass `type(exc).__name__`.
- **Depends on**: Module 7 (same handler file and unit-test file).

### Module 14: WebSocket secret params
- **Path**: `packages/ai-parrot/src/parrot/mcp/registry.py`,
  `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py`
- **Responsibility**: `auth_config` and `headers` become `SECRET`; POST stores only non-`None` secrets in Vault and
  creates no credential when none remains.
- **Depends on**: Module 13.

### Module 15: NetSuite factory user scoping
- **Path**: `packages/ai-parrot/src/parrot/mcp/integration.py`, `packages/ai-parrot/src/parrot/mcp/registry.py`
- **Responsibility**: per-user token scope; no overwrite of a registered provider by a per-user activation;
  `bind_session_identity`.
- **Depends on**: Modules 11, 14.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/mcp/integration.py  (modifies integration.py:858-933)
  def create_netsuite_mcp_server(
      *, account_id: str, client_id: str, user_id: Optional[str] = None, name: str = "netsuite",
      headers: Optional[Dict[str, Any]] = None, credential_provider: Optional[str] = None,
  ) -> MCPServerConfig:  # signature UNCHANGED: still no token_store, no **kwargs
      """Sets ``cfg.user_id = str(user_id)`` when given; registers the OAuth provider only in delegated mode
      or when ``mcp:<name>`` is not registered yet."""
  # packages/ai-parrot/src/parrot/mcp/registry.py  (new, above get_factory_map)
  def bind_session_identity(slug: str, params: Dict[str, Any], user_id: str) -> Dict[str, Any]:
      """Return the factory keywords with identity parameters taken from the authenticated session.

      For ``netsuite`` returns ``{**params, "user_id": user_id}`` (never mutates ``params``); for every other
      slug returns ``params`` unchanged."""
  ```

### Module 16: NetSuite session identity wiring
- **Path**: `packages/ai-parrot/src/parrot/mcp/registry.py`,
  `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py`,
  `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: the `netsuite` descriptor stops declaring `user_id`; POST and restore bind it from the
  authenticated identity.
- **Depends on**: Modules 9, 14, 15.

### Module 17: Deep-link resume context
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/deeplink.py`,
  `packages/ai-parrot-server/src/parrot/manager/manager.py`
- **Responsibility**: the invoker receives the admitted context and refuses without one; `handle` becomes `_handle`.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-server/src/parrot/handlers/deeplink.py  (modifies deeplink.py:113, :139)
  class DeepLinkResumeHandler:
      async def _handle(self, token: str) -> tuple[dict[str, Any], int]:  # renamed from handle
          """Consume ``token`` and inject the action WITHOUT authorizing a caller. Private; never routed."""
  # packages/ai-parrot-server/src/parrot/manager/manager.py  (modifies manager.py:2095)
  class BotManager:
      async def _a2ui_deeplink_invoker(
          self, *, agent_name: str, query: str, session_id: str, user_id: str,
          permission_context: Optional["PermissionContext"] = None,
      ):
          """Run the resumed turn inside ``agent.session(authorized_identity=permission_context)`` and pass the
          context and its tenant to ``ask``. Raises ``web.HTTPForbidden`` before resolving the agent when
          ``permission_context`` is ``None``."""
  ```

### Module 18: Knowledge refusal marker
- **Path**: `packages/ai-parrot-server/src/parrot/handlers/knowledge.py`
- **Responsibility**: `_ask_stream` writes `\n[error] Access denied` and stops when a tool is refused.
- **Depends on**: nothing.

### Module 19: Crew cache keys
- **Path**: `packages/ai-parrot-server/src/parrot/manager/manager.py`,
  `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py`
- **Responsibility**: `_get_crew_key` normalizes the tenant; comparisons use the normalized tenant; `remove_crew`
  purges the id alias; the crew DELETE endpoint answers 404 in Redis mode when removal returns `False`.
- **Depends on**: Module 17 (same file).

### Module 20: Protected-route inventory test
- **Path**: `packages/ai-parrot-server/tests/handlers/test_protected_route_inventory.py`
- **Responsibility**: a textual regression test that fails when a handler module that takes a Navigator decision
  loses every gate reference, or when a module outside the audited list runs an agent or tool without one.
- **Depends on**: nothing.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_post_binds_preference_and_credential_to_tenant`, `test_restore_skips_preferences_of_another_tenant` | M5 | tenant on the record, tenant-scoped Vault name, restore filter |
| `test_delete_by_slug_and_by_config_name`, `test_delete_leaves_another_tenant_untouched` | M6 | both names resolve; another tenant's record and client stay |
| `test_post_activation_survives_a_rebuilt_session` | M7 | a session rebuilt from `session_data()` serves, lists and removes the server |
| `test_user_id_scopes_token_storage`, `test_user_activation_keeps_registered_provider`, `test_netsuite_user_id_is_overwritten`, `test_other_servers_are_untouched` | M15 | factory scope, registry guard, helper |
| `test_gated_modules_keep_their_gate`, `test_ungated_modules_are_exactly_the_audited_ones`, `test_named_entry_points_take_a_decision` | M20 | inventory |

### Integration Tests

| Test | Description |
|---|---|
| eleven existing tests of `test_agent_mcp_redis_session.py` (Module 1) | each names the issue it pins |
| parametrized destination tests (Module 2) | chrome-devtools and unpinned or `cert_path` QUIC rows move to "refused" |
| `test_save_config_writes_tenant_and_config_name`, Redis round trip (Module 3) | both stores keep the two fields |
| `test_journal_is_read_through_the_property_only`, `test_stream_data_collision_is_logged_by_cause` (Module 4) | single read path; log names the collision |
| `test_patch_reports_saved_servers_it_could_not_restore`, `test_cancelled_connect_stops_waiting_and_releases_late_client` (Module 8) | `mcp_skipped`; bounded wait |
| `test_mcp_patch_stores_no_denied_tool` (Module 9) | stored manager holds no denied tool |
| `test_failed_list_tools_closes_session_once`, `test_add_mcp_server_failure_logs_name_and_type_only` (Module 10) | regression for `82d5f277a2` |
| `test_tool_failure_returns_type_only`, `test_rate_limit_give_up_log_has_no_error_text` (Module 11) | no remote text |
| `test_successful_connect_logs_host_only`, `test_connect_failure_logs_and_raises_type_only` (Module 12) | WebSocket session |
| `test_connect_failure_message_has_type_only`, `test_listener_logs_no_payload_and_host_only`, `test_delete_logs_error_types_only` (Module 13) | SSE session and DELETE |
| `test_websocket_credentials_are_secret`, `test_post_websocket_credentials_go_to_vault` (Module 14) | Vault routing |
| `test_post_netsuite_binds_session_user`, `test_post_netsuite_refuses_client_user_id`, `test_restore_netsuite_binds_session_user` (Module 16) | session identity |
| `test_web_deeplink_invoker_runs_as_the_authorized_caller`, `test_web_deeplink_invoker_refuses_without_context` (Module 17) | admitted context |
| `test_knowledge_stops_after_swallowed_tool_denial` (Module 18, updated) | body ends with the `[error]` line |
| `test_empty_tenant_crew_is_cached_and_removed`, `test_redis_delete_reports_a_failed_removal` (Module 19) | `global:<name>` key; 200 or 404 |

### Validation Contract

tests:
- packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py
- packages/ai-parrot/tests/unit/test_mcp_helper_handler.py
- packages/ai-parrot/tests/unit/test_mcp_restore_hook.py
- packages/ai-parrot/tests/unit/test_mcp_persistence.py
- packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py
- packages/ai-parrot/tests/unit/test_mcp_registry.py
- packages/ai-parrot/tests/mcp/test_mcp_client_connect_cleanup.py
- packages/ai-parrot/tests/mcp/test_mcp_error_redaction.py
- packages/ai-parrot/tests/test_mcp_rate_limit.py
- packages/ai-parrot/tests/mcp/test_mcp_delegated_principal.py
- packages/ai-parrot-server/tests/mcp/test_sse_session_log_redaction.py
- packages/ai-parrot-server/tests/mcp/test_websocket_session_log_redaction.py
- tests/mcp/test_netsuite_mcp.py
- tests/mcp/test_factory_migration.py
- packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py
- packages/ai-parrot-server/tests/test_deeplink_resume_web.py
- packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py
- packages/ai-parrot-server/tests/manager/test_deeplink_routes_mounted.py
- packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py
- packages/ai-parrot-server/tests/manager/test_crew_cache_keys.py
- packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py
- packages/ai-parrot-server/tests/manager/test_crew_storage_wiring.py
- packages/ai-parrot/tests/unit/bots/test_hitl_journal_property.py
- packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py
- packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
- packages/ai-parrot-server/tests/handlers/test_protected_route_inventory.py
markers: none

### Validation Notes

Seven of the listed files are created by this feature (see §6 "New Test Files"). The others exist on dev. The
integration file uses the `Harness` doubles of the test module: no Redis server and no network.

### Test Data / Fixtures

Existing helpers only: `Harness`, `_turn`, `_active`, `_post_server`, `_http_factory`, `_external_stores` in
`test_agent_mcp_redis_session.py`; `_make_mock_request`, `_make_handler` in `test_mcp_helper_handler.py`.

---

## 5. Acceptance Criteria

- [ ] **AC1** Each of `issue:88b3fc8b7599`, `issue:43a50dd8292c`, `issue:1812e7081f0b`, `issue:04ec405a2fa4`,
      `issue:a4fd282621cb`, `issue:3d6a5f91d4a0` and `issue:411681b74a55` is named, with its fixing commit, in the
      docstring of at least one passing test of `test_agent_mcp_redis_session.py`.
- [ ] **AC2** `admit_destination` refuses every user-chosen `chrome-devtools` server, the catalog default
      `browser_url` included, at activation and at restore.
- [ ] **AC3** `admit_destination` admits a user-chosen `quic` server only when its host is a public IP literal; a
      host name is refused.
- [ ] **AC4** `admit_destination` refuses a user-chosen `quic` server that carries a `cert_path` parameter.
- [ ] **AC5** `UserMCPServerConfig` has optional `tenant` and `config_name` fields, the DocumentDB and Redis stores
      write and read both, and a record without them loads with both `None`.
- [ ] **AC6** `POST /{agent}/mcp-servers` saves the activating tenant on the preference and stores the secrets under
      `credential_name(server, agent_id, tenant)`, so two tenants never share a Vault entry.
- [ ] **AC7** Restore connects only the saved preferences whose `tenant` equals the request tenant; a record with
      `tenant is None` is restored for tenantless requests only.
- [ ] **AC8** `DELETE /{agent}/mcp-servers/{name}` by registry slug and by config name each disconnect the live
      client, deactivate the preference and delete the credential the record names; nothing activated by another
      tenant is removed, and `removed_from_db` is `false` in that case.
- [ ] **AC9** After a POST activation, a session rebuilt from its serialized data serves the server on the next
      turn without `enable_mcp_restore`, `GET .../mcp-servers/active` lists it, DELETE removes it, and a session
      that did not activate it does not get it.
- [ ] **AC10** The PATCH tool-configuration response lists under `mcp_skipped` the registry slugs of saved servers
      restore could not connect, carries no reason or remote text, and has no such key when none was skipped.
- [ ] **AC11** A request cancelled during an MCP connect stops waiting after `_CANCEL_GRACE_SECONDS`; a client that
      connects afterwards is disconnected exactly once and the shielded connect task is never cancelled.
- [ ] **AC12** After a PATCH with `mcp_servers`, the tool manager stored in the session holds no tool the caller's
      `tool:execute` grants deny.
- [ ] **AC13** When `list_tools` fails after the transport connected, `MCPClient.connect` closes the session exactly
      once and re-raises the original exception (regression for `82d5f277a2`).
- [ ] **AC14** The failure logs of `MCPClient.connect` and `MCPToolManagerMixin.add_mcp_server` contain the server
      name and the exception type and no exception text.
- [ ] **AC15** A failed MCP tool call returns a `ToolResult.error` that names the tool, the server and the exception
      type only; `AuthorizationRequired` still propagates.
- [ ] **AC16** The rate-limit give-up warning of `MCPClient.call_tool` contains no exception text.
- [ ] **AC17** `SseMCPSession` never logs an exception text, an event payload or more than the host of the events
      URL, and its `MCPConnectionError` message carries the exception type only with `__cause__` set.
- [ ] **AC18** The three best-effort log calls of `MCPServerItemHandler.delete` carry the exception type only.
- [ ] **AC19** `WebSocketMCPSession` logs the server name and URL host on connect and exception types on failure;
      its `MCPConnectionError` message carries the type only with `__cause__` set.
- [ ] **AC20** WebSocket `auth_config` and `headers` are `SECRET`: a POST stores them in Vault and never in the
      persisted `params`; a POST without credentials makes no Vault call.
- [ ] **AC21** `create_netsuite_mcp_server(user_id=...)` scopes the config to that user and does not replace an
      already registered `mcp:<name>` provider; `token_store` is still rejected with `TypeError`;
      `bind_session_identity` overwrites `user_id` for `netsuite` only.
- [ ] **AC22** NetSuite activation (POST and restore) calls the factory with the authenticated user's id; a
      client-sent `user_id` is refused with 400 and a saved one is ignored; `user_id` is not persisted.
- [ ] **AC23** The web deep-link invoker runs the resumed turn inside
      `agent.session(authorized_identity=<admitted context>)` and passes that context and its tenant to `ask`;
      called without a context it raises `HTTPForbidden` before resolving the agent.
- [ ] **AC24** `DeepLinkResumeHandler` has no public method that consumes a token without
      `authorize_protected_action` (`handle` no longer exists).
- [ ] **AC25** When a tool is refused during `GET agents/knowledge/{id}/ask`, the streamed body ends with the line
      `[error] Access denied` and contains no agent text produced after the refusal.
- [ ] **AC26** In Redis mode a crew whose stored tenant is empty is cached under `global:<name>` and `remove_crew`
      by name or id returns `True`; an unknown identifier returns `False` and changes nothing.
- [ ] **AC27** After `remove_crew`, the cache holds no entry with the removed crew's `crew_id` in that tenant.
- [ ] **AC28** In Redis mode the crew DELETE endpoint answers 404 when `remove_crew` returns `False`.
- [ ] **AC29** `BaseBot.conversation`, `ask` and `ask_stream` read the HITL journal through the `hitl_journal`
      property; the private attribute is read in the property only.
- [ ] **AC30** A DataFrame with colliding column labels is still reported as `data_omitted: "not_serializable"`,
      and one warning states that the labels collide, with counts and no labels.
- [ ] **AC31** A regression test fails when a handler module that takes a Navigator decision loses every gate
      reference, or when a handler module outside the audited list runs an agent or tool without one.
- [ ] **AC32** `packages/ai-parrot/tests/unit/bots/test_invoke_event_content.py` passes, including
      `test_stream_aclose_emits_failed_once`.
- [ ] **AC33** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites, §6 New Test Files
      and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

Verified at `24c1eed180` (`origin/dev`). Earlier tasks of this feature shift line numbers; the quoted anchor text
is what locates an edit.

### Verified Imports

```python
from parrot.handlers import session_mcp  # verified: packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:35
from navigator_session import get_session  # verified: packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:30
from parrot.tools.spec import agent_tooling_ref  # verified: packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:51
from parrot.tools.manager import ToolManager  # verified: packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:27
from parrot.mcp.integration import MCPServerConfig, MCPToolProxy  # verified: packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:23
from parrot.mcp.integration import MCPClient, create_netsuite_mcp_server  # verified: packages/ai-parrot/src/parrot/mcp/integration.py:380, :858
from parrot.mcp.client import MCPClientConfig, MCPConnectionError, MCPRateLimitError  # verified: packages/ai-parrot/src/parrot/mcp/client.py:133, :481
from parrot.mcp.registry import MCPParamType, MCPServerRegistry, UserMCPServerConfig, get_factory_map  # verified: packages/ai-parrot/src/parrot/mcp/registry.py:30, :393, :96, :481
from parrot.mcp.transports.sse import SseMCPSession  # verified: packages/ai-parrot-server/src/parrot/mcp/transports/sse.py:264
from parrot.mcp.transports.websocket import WebSocketMCPSession  # verified: packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py:291
from parrot.auth.oauth2.registry import OAuth2ProviderRegistry  # verified: packages/ai-parrot/src/parrot/auth/oauth2/registry.py:69
from parrot.auth.permission import PermissionContext, build_principal_context  # verified: packages/ai-parrot-server/src/parrot/handlers/deeplink.py:30
from parrot.handlers.navigator_access import ToolGate, authorize_protected_action  # verified: packages/ai-parrot-server/src/parrot/handlers/deeplink.py:31
from parrot.tools.manager import protected_dispatch, protected_turn_denied  # verified: packages/ai-parrot-server/src/parrot/handlers/knowledge.py:41
from parrot.manager.manager import BotManager  # verified: packages/ai-parrot-server/tests/manager/test_crew_storage_wiring.py:12
from parrot.bots.base import BaseBot  # verified: packages/ai-parrot/src/parrot/bots/base.py:250
```

### Existing Class Signatures

```python
# packages/ai-parrot-server/src/parrot/handlers/session_mcp.py
def write_servers(session: Any, key: str, updates: list[SessionServer] | None) -> None:  # line 121
def declared_params(...)  # line 284
def bind_activator_tenant(config, tenant) -> None:  # line 348
def activator_tenant(config) -> str | None:  # line 353
async def connect_server(manager: ToolManager, config: MCPServerConfig) -> list[str]:  # line 358
def inherited_names(manager: ToolManager | None) -> set[str]:  # line 453 — last function of the module
# admit_destination: "quic" branch at line 329, "chrome-devtools" branch at line 334

# packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py
def _get_user_id_from_handler(handler: BaseView) -> str:  # line 62
async def _get_tool_manager(request: web.Request, agent_id: str) -> ToolManager:  # line 82
async def _is_mcp_server_permitted(request: web.Request, name: str) -> bool:  # line 122
class MCPHelperHandler(BaseView):  # line 143 — post at line 162
class MCPActiveHandler(BaseView):  # line 396 — get at line 403
class MCPServerItemHandler(BaseView):  # line 440 — delete at line 447

# packages/ai-parrot-server/src/parrot/handlers/agent.py
def _stream_data_payload(message: Any) -> tuple[Any, Optional[str]]:  # line 175
class AgentTalk:
    async def _filter_tools_for_user(self, tool_manager: "ToolManager") -> None:  # line 535
    async def _request_mcp_tools(self, stack, agent, request_session, base, configs, tenant, descriptors) -> ToolManager:  # line 1795
    async def _setup_agent_tools(self, agent, data, request_session):  # line 1834
    async def _restore_user_mcp_servers(self, tool_manager, request_session, agent_name, *, tenant=None, reserved_names=None) -> None:  # line 2007
    async def _restrict_configured_tools(self, tool_manager: Optional[ToolManager]) -> None:  # line 3474
    async def patch(self):  # line 3486

# packages/ai-parrot/src/parrot/mcp/registry.py
class UserMCPServerConfig(BaseModel):  # line 96 — last field `active: bool = True` at line 126
def get_factory_map() -> Dict[str, Any]:  # line 481

# packages/ai-parrot/src/parrot/mcp/integration.py
class MCPToolProxy(AbstractTool):  # line 97 — _execute at line 259
class MCPClient:  # line 380 — _close_failed_session at line 445, call_tool at line 470
def create_netsuite_mcp_server(*, account_id, client_id, user_id=None, name="netsuite", headers=None, credential_provider=None) -> MCPServerConfig:  # line 858

# packages/ai-parrot/src/parrot/tools/mcp_mixin.py
async def add_mcp_server(self, config, context=None) -> List[str]:  # line 57
async def remove_mcp_server(self, server_name: str) -> bool:  # line 363

# packages/ai-parrot/src/parrot/bots/base.py
class BaseBot(AbstractBot):  # line 250 — hitl_journal property at line 279; ask at line 1543; ask_stream at line 2570
# packages/ai-parrot/src/parrot/bots/abstract.py
async def session(self, ctx=None, *, request=None, app=None, ..., authorized_identity: Optional[PermissionContext] = None, **ctx_kwargs)  # line 6273

# packages/ai-parrot-server/src/parrot/handlers/deeplink.py
class DeepLinkResumeHandler:  # line 86 — handle at line 113, _inject at line 131, resume at line 189
# packages/ai-parrot-server/src/parrot/manager/manager.py
class BotManager:  # _normalize_tenant :361, _get_crew_key :364, _a2ui_deeplink_invoker :2095, remove_crew :4106
# packages/ai-parrot-server/src/parrot/handlers/knowledge.py
class AgentKnowledgeHandler(BaseView):  # line 54 — _ask_stream at line 173
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `session_mcp.credential_name` | `MCPHelperHandler.post` | replaces the inline Vault name | `mcp_helper.py:316` |
| `session_mcp.record_activation` | `MCPHelperHandler.post` | called after `save_user_mcp_config` | `mcp_helper.py:365` |
| `session_mcp.read_activations` | `AgentTalk._request_mcp_tools`, chat turn | decides that restore runs | `agent.py:1816`, `agent.py:3111` |
| `bind_session_identity` | `MCPHelperHandler.post`, `AgentTalk._restore_user_mcp_servers` | wraps `factory_kwargs` | `mcp_helper.py:228`, `agent.py:2151` |
| `permission_context` keyword | `BotManager._a2ui_deeplink_invoker` | passed by `DeepLinkResumeHandler._inject` | `deeplink.py:139` |

### Does NOT Exist (Anti-Hallucination)

- ~~`session_mcp.credential_name`, `bind_activator_slug`, `activator_slug`, `activations_key`, `read_activations`,
  `record_activation`, `drop_activation`~~ — created by Modules 5, 6 and 7
- ~~`parrot.mcp.registry.bind_session_identity`~~ — created by Module 15; ~~`session_mcp.bind_session_identity`~~
- ~~`AgentTalk._restore_user_mcp_servers(only_names=...)`~~, ~~`AgentTalk._mcp_restore_skipped`~~ — Modules 7 and 8
- ~~a handler authorization inventory test~~ (`PROTECTED_ROUTES`, `route_inventory`, `GATED_HANDLERS`) — Module 20
- ~~`SessionData.persist()` / `request_session.save()`~~ — assign the key; Navigator's middleware saves a changed session
- ~~`ToolManager.to_dict()`~~, ~~`ToolManager.restrict()`~~, ~~`ToolManager.cancel_mcp_connect()`~~
- ~~`create_netsuite_mcp_server(token_store=...)`~~ — rejected with `TypeError` by design
- ~~`OAuth2ProviderRegistry.register_if_absent()` / `.has()` / `.unregister()`~~
- ~~a redaction helper~~ (`redact_error`, `safe_url`, `redact_url`) — each site formats its own message
- ~~`MCPParamType.JSON` / `.DICT`~~; ~~`MCPServerParam.secret`~~; ~~`MCPClient.close()`~~ (it is `disconnect()`)
- ~~`agent.session(permission_context=...)`~~ — the keyword is `authorized_identity`; ~~`PermissionContext.tenant`~~ — it is `tenant_id`
- ~~`BotManager._crew_aliases` / `_crews_by_id`~~ — one dict `_crews`
- ~~`data_omitted: "duplicate_columns"`~~ — the only wire value is `"not_serializable"`
- ~~`BaseBot.get_hitl_journal()`~~ — the accessor is the property `hitl_journal`
- ~~`fakeredis`~~ — not installed

### Edit Sites (Blueprint Anchors)

Verified against: `24c1eed180`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | `async def test_post_server_is_bound_to_its_tenant(` | `:1211` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | `elif slug == "chrome-devtools":` | `:334` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | `_ACTIVATOR_TENANT = "_activator_tenant"` | `:345` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | `await asyncio.gather(pending, return_exceptions=True)` | `:368` | 1 |
| `packages/ai-parrot/src/parrot/mcp/registry.py` | MODIFY | `active: bool = True` | `:126` | 1 |
| `packages/ai-parrot/src/parrot/mcp/registry.py` | MODIFY | `name="auth_config",` | `:364` | 1 |
| `packages/ai-parrot/src/parrot/mcp/registry.py` | MODIFY | `name="user_id",` | `:250` | 1 |
| `packages/ai-parrot/src/parrot/mcp/registry.py` | MODIFY | `def get_factory_map() -> Dict[str, Any]:` | `:481` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py` | MODIFY | `"vault_credential_name": config.vault_credential_name,` | `:99` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence_redis.py` | MODIFY | `"vault_credential_name": config.vault_credential_name,` | `:29` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `journal = getattr(self, "_hitl_journal", None)` | `:546`, `:1635`, `:2635` | 3 — all replaced |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `return None, "not_serializable"` | `:197` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `if getattr(agent, "enable_mcp_restore", False):` | `:1816` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `await self._restrict_configured_tools(manager)` | `:1892` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `tools = await session_mcp.connect_server(tool_manager, mcp_config)` | `:2170` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `if not session_mcp.valid_account_id(config.server_name, factory_kwargs):` | `:2151` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | `vault_name = f"mcp_{req.server}_{agent_id}"` | `:316` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | `session_mcp.bind_activator_tenant(mcp_config, tenant)` | `:331` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | `async def _is_mcp_server_permitted(request: web.Request, name: str) -> bool:` | `:122` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | `factory_kwargs = {**non_secret_params, **secret_params}` | `:228` | 1 |
| `packages/ai-parrot/src/parrot/mcp/integration.py` | MODIFY | `error=str(e),` | `:317` | 1 |
| `packages/ai-parrot/src/parrot/mcp/integration.py` | MODIFY | `register_mcp_oauth2_provider(server_name=name, config=oauth2)` | `:932` | 2 — the one inside `create_netsuite_mcp_server` |
| `packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py` | MODIFY | `self.logger.info("Connected to WebSocket MCP server: %s", url)` | `:357` | 1 |
| `packages/ai-parrot-server/src/parrot/mcp/transports/sse.py` | MODIFY | `raise MCPConnectionError(f"SSE connection failed: {e}") from e` | `:318` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/deeplink.py` | MODIFY | `async def handle(self, token: str) -> tuple[dict[str, Any], int]:` | `:113` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `async def _a2ui_deeplink_invoker(self, *, agent_name: str, query: str, session_id: str, user_id: str):` | `:2095` | 1 |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `return f"{tenant}:{name}"` | `:365` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/crew/handler.py` | MODIFY | `await self.bot_manager.remove_crew(identifier, tenant=tenant)` | `:560` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/knowledge.py` | MODIFY | `if protected_turn_denied():` | `:197` | 1 |
| `packages/ai-parrot-server/tests/handlers/test_protected_route_inventory.py` | CREATE | — | — | — |

Existing test files the modules modify: `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py`,
`packages/ai-parrot/tests/unit/test_mcp_restore_hook.py`, `packages/ai-parrot/tests/unit/test_mcp_persistence.py`,
`packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py`,
`packages/ai-parrot/tests/unit/test_mcp_registry.py`, `tests/mcp/test_netsuite_mcp.py`,
`packages/ai-parrot-server/tests/test_deeplink_resume_web.py`,
`packages/ai-parrot-server/tests/integration/test_a2ui_e2e.py`,
`packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py`,
`packages/ai-parrot-server/tests/handlers/test_knowledge_handler.py`,
`packages/ai-parrot-server/tests/handlers/test_crew_storage_errors.py`,
`packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py`. Each task file carries their anchors.

### New Test Files

Test modules this feature creates, besides the inventory test of Module 20:

- `packages/ai-parrot/tests/mcp/test_mcp_client_connect_cleanup.py` (Module 10)
- `packages/ai-parrot/tests/mcp/test_mcp_error_redaction.py` (Module 11)
- `packages/ai-parrot-server/tests/mcp/test_websocket_session_log_redaction.py` (Module 12)
- `packages/ai-parrot-server/tests/mcp/test_sse_session_log_redaction.py` (Module 13)
- `packages/ai-parrot/tests/unit/bots/test_hitl_journal_property.py` (Module 4)
- `packages/ai-parrot-server/tests/manager/test_crew_cache_keys.py` (Module 19)

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Log calls pass `type(exc).__name__`, never the exception object. URLs in logs are reduced to their host.
- Session documents are reassigned whole (`session[key] = [...]`), never mutated in place, so Navigator's change
  tracking sees them.
- A security check that cannot run refuses (503 or 403); it never falls through to the permissive path.
- Tasks that edit the same file are serialized through `depends_on`.

### Known Risks / Gotchas

- M2: a user who activated chrome-devtools or a QUIC server by host name loses it at the next restore.
- M5: a preference saved before this feature has `tenant is None`; a user working under a tenant re-activates the
  server once. The credential a previous activation under another tenant left in the Vault is not deleted.
- M7: the activation descriptor makes one restore per request for sessions that carry it, as
  `enable_mcp_restore` agents already do.
- M11: callers that matched on the remote text in `ToolResult.error` lose it; the exception type remains.
- M14: preferences saved with a plaintext `auth_config` stay in storage until the next activation rewrites them.
- M15: users whose NetSuite tokens were stored under the `"default"` scope authorize again. A per-user activation
  with a different `account_id` under the same server name does not replace the registered provider entry; the
  per-session config still carries its own `oauth2`.
- M16: API clients that still send `user_id` for `netsuite` get 400.
- M17: `agent.session(authorized_identity=...)` evaluates `agent:chat` a second time; a policy revoked between the
  two checks yields 401 after the single-use token was consumed, as AgentTalk's own resume does. An out-of-tree
  `ResumeInvoker` with a fixed keyword list breaks; in-tree there is one implementer.
- M18: after a refusal the 200 body carries a trailing `[error]` line, as it already does after an exception.
- M19: running processes hold `":name"` keys until restart.
- M20: the inventory test is textual. It proves a gate is referenced, not that it is correct.
- `ruff` may report pre-existing findings in untouched lines of `sse.py` and `websocket.py`; tasks report them and
  do not fix them.

### External Dependencies

None.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | QUIC accepts IP literals only instead of pinning the resolved address in the transport | users cannot name a QUIC server by host name | the QUIC transport can connect to a pre-resolved address |
| M5 | the store key stays `(user_id, agent_id, server_name)` | one saved preference per server, bound to the tenant that activated it last | a user needs the same server under two tenants at once |
| M15 | the OAuth provider registry key stays `mcp:<name>` | the first per-user activation's entry is kept | consumers can look a provider up per user |

---

## Consequences

<!-- decision-audit: input_digest=sha256:a1744c829152f57ce0ab5be0b51a8aba55e1f3d7138fc32016630c4157a525f3 evaluation_digest=sha256:a2226fc5e171b3c9978d5dbd81b8b8fec4fd1d128c3f56096d5252aaf6c70be7 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/261130053850/scratchpad/clone-FEAT-1106/sdd/specs/handlers-agent-fixes-5.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: agenttalk, ledger-fix, pbac, secrets, ssrf, tenant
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
      "agenttalk",
      "ledger-fix",
      "pbac",
      "secrets",
      "ssrf",
      "tenant"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/261130053850/scratchpad/clone-FEAT-1106/sdd/specs/handlers-agent-fixes-5.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a2226fc5e171b3c9978d5dbd81b8b8fec4fd1d128c3f56096d5252aaf6c70be7",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a1744c829152f57ce0ab5be0b51a8aba55e1f3d7138fc32016630c4157a525f3",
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

All resolved without an owner present, on the conservative side. The owner may revisit any of them.

- [x] Q1. Should a user-chosen chrome-devtools server be allowed when its `browser_url` is local? — *Resolved*: no.
  Every user-chosen chrome-devtools server is refused; operator-registered ones are unaffected.
- [x] Q2. Should QUIC host names be allowed after a resolve check? — *Resolved*: no. Public IP literals only, and no
  `cert_path`.
- [x] Q3. Which requests may restore a preference with no recorded tenant? — *Resolved*: tenantless requests only.
- [x] Q4. Should the session activation descriptor bypass any restore check? — *Resolved*: no. It only decides that
  restore runs and for which slugs.
- [x] Q5. Should a restore that skipped servers fail the PATCH? — *Resolved*: no. It stays best-effort and reports
  the slugs in `mcp_skipped`, with no reason text.
- [x] Q6. Where does NetSuite `user_id` come from? — *Resolved*: the authenticated session only; the catalog stops
  declaring it and a client-sent value is refused with 400.
- [x] Q7. Should the OAuth provider registry be keyed per user? — *Resolved*: not in this feature. The key stays
  `mcp:<name>` and a per-user activation never overwrites an existing entry.
- [x] Q8. Should `create_netsuite_mcp_server` accept `token_store` (`issue:f010a27ccadd`)? — *Resolved*: no; dev
  rejects it on purpose (`8c758aa3c1`).
- [x] Q9. Which action and resource names gate crew execution, flow checkpoint resume, raw LLM calls and the other
  ungated handlers (remainder of `issue:0628768e8967`)? — *Not decided here*: no policy is invented. Module 20 pins
  the current state; the remainder needs a follow-up issue. *Owner: Jesus Lara*
- [x] Q10. `issue:b9eeeba54176` items (1), (2), (3), (4), (6), (7) — *Not planned*: refactors or owner decisions,
  in particular whether the session-derived respondent check of AgentTalk resume may go. Needs a follow-up issue.
  *Owner: Jesus Lara*
- [x] Q11. Should the invoker run as before when called without a context? — *Resolved*: no; it raises
  `HTTPForbidden`.
- [x] Q12. Documentation policy — *Resolved*: `none`. No wiki page documents per-session MCP activation today, and
  this feature adds no page.

---

## 9. Design Research Cross-Check

Status: skipped (ledger fix group planned by `/sdd-fix`; there is no exploration document to review).

---

## 10. Documentation

- **Policy**: `none`
- **Pages**: none.
- **API modules** (informational): `parrot.mcp.registry`, `parrot.handlers.session_mcp`.

---

## Worktree Strategy

One feature worktree `feat-FEAT-1106-handlers-agent-fixes-5` off `origin/dev`. Twenty tasks in three chains
(MCP handlers, MCP core and transports, PBAC and bots); tasks that share a file are serialized.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2027-01-01 | Claude (sdd-fix) | Created by /sdd-fix for the 27-issue handlers/MCP group; every issue verified against `origin/dev` `24c1eed180` |
