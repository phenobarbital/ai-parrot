# TASK-7031: Refuse user-chosen chrome-devtools servers and unpinned QUIC destinations

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7030
**Assigned-to**: unassigned
**Discovered-from**: `issue:01d99fd8fd81`
**Discovered-from**: `issue:c18f1cca282f`

---

## Context

`session_mcp.admit_destination` is the destination check for servers a user activates through
`POST /{agent}/mcp-servers` and for saved preferences restored later. It checks a destination
once, but two transports resolve on their own afterwards (ledger `issue:01d99fd8fd81`):

- **chrome-devtools** starts a Node process that connects to `browser_url`, follows
  `webSocketDebuggerUrl` and resolves names again. The catalog default `http://127.0.0.1:9222` is
  admitted without any check, so a Chrome listening on the server host lets a user with
  `agent:configure` browse internal addresses.
- **quic**: the QUIC client resolves the host name again when it connects (DNS rebinding).

`issue:c18f1cca282f` (POST accepts any destination) is fixed for `websocket`, QUIC loopback and
internal addresses by `ee5e3542ed` and `956b27b572`; `fireflies` no longer declares `api_base` and
POST refuses undeclared parameters (`mcp_helper.py:214`). What is left of it is the QUIC
`cert_path` parameter, a server-side file path the user chooses.

The spec picks the deny-by-default side (§2 Overview, §8): a user-chosen `chrome-devtools` server
is never admitted; a user-chosen QUIC server is admitted only for a public IP literal and without
`cert_path`. Operator-registered servers (a name in the tooling policy's `mcp_servers`) never reach
`admit_destination` and keep working. Implements spec §3 Module 2.

Line numbers in this file are those of `origin/dev` `24c1eed180`. The tasks this one depends on shift
them: locate every edit by the quoted anchor text and re-run the `grep -c` given with it.

---

## Scope

**Ladder**: R6 · reuses `parrot.tools.egress.resolve_check` (verified: `packages/ai-parrot/src/parrot/tools/egress.py:131`) and `_quic_url` (verified: `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:297`) · est. 10 LOC

- Change the `quic` and `chrome-devtools` branches of `admit_destination`.
- Update its docstring.
- Move the affected rows of three parametrized tests from "kept" to "refused".
- Replace the chrome-devtools record in one restore unit test.

**NOT in scope**: the `websocket` branch; pinning inside the QUIC transport; a configuration switch
that re-enables user-chosen chrome-devtools; `resolve_preference`; the catalog in
`parrot/mcp/registry.py` (the descriptors stay listed by `GET /mcp-servers`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | `admit_destination`: QUIC literal-only and no `cert_path`; chrome-devtools refused |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | Parametrize rows of three destination tests |
| `packages/ai-parrot/tests/unit/test_mcp_restore_hook.py` | MODIFY | `test_continues_after_individual_server_failure` no longer restores chrome-devtools |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported at the top of packages/ai-parrot-server/src/parrot/handlers/session_mcp.py
import ipaddress  # verified: session_mcp.py:11
from parrot.mcp.integration import MCPServerConfig, MCPToolProxy  # verified: session_mcp.py:23
from parrot.mcp.registry import MCPServerRegistry  # verified: session_mcp.py:24
from parrot.tools.egress import resolve_check  # verified: session_mcp.py:26
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/session_mcp.py
def _quic_url(host: Any) -> str | None:  # line 297 — None unless host is a plain name or an IP literal;
    # for an IP literal it returns "https://<ip>" ("https://[<ip>]" for IPv6)
async def admit_destination(slug: str, params: dict[str, Any], config: MCPServerConfig) -> bool:  # line 308
    # current branches (lines 322-342):
    #     try:
    #         if slug == "websocket": ...
    #         elif slug == "quic":
    #             url = _quic_url(getattr(config.quic_config, "host", None))
    #             if url is None:
    #                 return False
    #             await resolve_check(url)
    #         elif slug == "chrome-devtools":
    #             catalog = MCPServerRegistry().get_server(slug).params
    #             default = next(param.default for param in catalog if param.name == "browser_url")
    #             url = params.get("browser_url", default)
    #             if url != default:
    #                 await resolve_check(url)
    #     except (OSError, ValueError):  # EgressBlocked is an OSError
    #         return False
    #     return True

# packages/ai-parrot/src/parrot/tools/egress.py
async def resolve_check(url: Any, resolver: Optional[AbstractResolver] = None) -> None:  # line 131
    # raises EgressBlocked (an OSError) for a non-public literal; returns without resolving for a public literal

# packages/ai-parrot/src/parrot/mcp/integration.py
def create_quic_mcp_server(name: str, host: str, port: int, cert_path: Optional[str] = None, serialization: str = "msgpack", **kwargs)  # line 1358

# callers (unchanged): handlers/mcp_helper.py:287 (POST) and handlers/agent.py:2165 (restore); both call
# admit_destination only when the tenant policy did NOT replace the candidate with an operator server.

# packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py
_WS = {"name": "user-server"}  # line 1464
_QUIC = {"name": "user-server", "port": 4433}  # line 1465
async def test_post_refuses_internal_destinations(...)  # line 1491, parametrize list at 1469-1490
async def test_post_keeps_public_and_default_destinations(...)  # line 1516, parametrize list at 1504-1515
async def test_restore_checks_saved_destinations(...)  # line 1556, parametrize list at 1546-1555
```

### Does NOT Exist
- ~~`QuicMCPConfig.server_name` / `QuicMCPConfig.resolved_address`~~ — the QUIC config has only `host` and `port`; there is no field to pin an address separately from the name
- ~~`session_mcp.ALLOW_USER_CHROME_DEVTOOLS` / an `MCP_ALLOW_*` setting~~ — no switch exists and none is added
- ~~`egress.is_ip_literal`~~ — use `ipaddress.ip_address(host)` and catch `ValueError`
- ~~`admit_destination(..., tenant=...)`~~ — the signature has three parameters and does not change

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/session_mcp.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_restore_hook.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#admit_destination",
    "sym:packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py#test_post_refuses_internal_destinations",
    "sym:packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py#test_post_keeps_public_and_default_destinations",
    "sym:packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py#test_restore_checks_saved_destinations"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `admit_destination` keeps returning `bool` and never raises for a bad destination.
- `params` is the factory keyword dict: `params.get("cert_path")` is what the user sent (or saved).
- Do not touch the `websocket` branch.
- After the change `MCPServerRegistry` is no longer used by `admit_destination`, but `declared_params`
  (line 290) still uses it: keep the import.

---

## Implementation Blueprint

### Steps (in order)
1. Replace the two branches in `admit_destination` — *why*: a name the client resolves again and a loopback Chrome are not destinations the server can vouch for.
2. Update the docstring — *why*: it currently says the QUIC and Chrome checks "resolve the name once".
3. Move the test rows — *why*: the old rows assert the behaviour this task removes.
4. Run the Validation Command.

### `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'elif slug == "quic":' packages/ai-parrot-server/src/parrot/handlers/session_mcp.py)
# REPLACE the body of `        elif slug == "quic":` (verified: session_mcp.py:329-333) with:
        elif slug == "quic":
            # The QUIC client resolves a name again, so only a literal address is the one that was checked.
            host = getattr(config.quic_config, "host", None)
            if params.get("cert_path") is not None or not isinstance(host, str):
                return False
            ipaddress.ip_address(host)  # ValueError for a host name or a zone id: refused below
            url = _quic_url(host)
            if url is None:
                return False
            await resolve_check(url)
# occurrences: 1 (verified: grep -c 'elif slug == "chrome-devtools":' packages/ai-parrot-server/src/parrot/handlers/session_mcp.py)
# REPLACE the body of `        elif slug == "chrome-devtools":` (verified: session_mcp.py:334-339) with:
        elif slug == "chrome-devtools":
            # Its Node process connects and resolves on its own; only an operator may register it.
            return False
```
Docstring: replace the sentence "The QUIC and Chrome checks resolve the name once; only the
websocket transport also guards redirects and the addresses it connects to." with: "A QUIC server
is admitted only for a public IP literal and without ``cert_path``; a ``chrome-devtools`` server
is never admitted. Only the websocket transport guards redirects and the addresses it connects to."

**Why**: `ipaddress.ip_address` raises `ValueError`, which the existing `except (OSError, ValueError)`
turns into `False`; `resolve_check` refuses a non-public literal. No new helper is needed.

### `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_post_keeps_public_and_default_destinations(' packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py)
# 1. In the parametrize list of test_post_refuses_internal_destinations (verified: lines 1469-1490) ADD:
        ("quic", {**_QUIC, "host": "public.example"}),
        ("quic", {**_QUIC, "host": "2606:4700::1111", "cert_path": "/etc/ssl/certs/ca.pem"}),
        ("chrome-devtools", {}),
        ("chrome-devtools", {"browser_url": "http://127.0.0.1:9222"}),
        ("chrome-devtools", {"browser_url": "http://public.example:9222"}),
# 2. In the parametrize list of test_post_keeps_public_and_default_destinations (verified: lines 1504-1515)
#    REMOVE these four rows and keep the two websocket rows and the `2606:4700::1111` QUIC row:
#        ("quic", {**_QUIC, "host": "public.example"}, False),
#        ("chrome-devtools", {}, False),
#        ("chrome-devtools", {"browser_url": "http://127.0.0.1:9222"}, False),
#        ("chrome-devtools", {"browser_url": "http://public.example:9222"}, False),
#    and change its docstring to:
#        """Public websocket destinations and a literal public QUIC address still activate; only websockets are pinned."""
# 3. In the parametrize list of test_restore_checks_saved_destinations (verified: lines 1546-1555) ADD:
        ("quic", {**_QUIC, "host": "public.example"}, False),
        ("chrome-devtools", {}, False),
```
**Why**: the same rows, asserted from the other side. `test_post_operator_server_is_exempt_from_destination_check`
(line 1532) stays unchanged and keeps proving the operator exemption.

### `packages/ai-parrot/tests/unit/test_mcp_restore_hook.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_make_sample_config("chrome-devtools", vault_name=None, params={}),' packages/ai-parrot/tests/unit/test_mcp_restore_hook.py)
# REPLACE `            _make_sample_config("chrome-devtools", vault_name=None, params={}),`
# (verified: test_mcp_restore_hook.py:300, inside test_continues_after_individual_server_failure) with a
# second restorable server:
            # FILL IN: a catalog server other than chrome-devtools and google-maps whose factory runs with
            #   the params you pass and that is not a user-chosen destination, e.g.
            #   _make_sample_config("alphavantage", vault_name=None, params={"api_key": "k"}) — bounded by the
            #   test's own assertion `tool_manager.add_mcp_server.call_count == 2`
```
**Why**: that test restores two servers to show that one failure does not stop the next; it used
chrome-devtools only because it needs no secret. Restoring chrome-devtools is now refused (AC2).

### FILL IN checklist
- [ ] `test_mcp_restore_hook.py::test_continues_after_individual_server_failure` — the replacement server; bounded by `call_count == 2`
- [ ] if another test of the file fails after the change, adjust only its chrome-devtools / QUIC expectation; bounded by AC2 and AC3

---

## Acceptance Criteria

Covers: AC2, AC3, AC4

- [ ] `admit_destination("chrome-devtools", ...)` returns `False` for every `browser_url`, including the catalog default
- [ ] `admit_destination("quic", ...)` returns `True` only for a public IP literal without `cert_path`
- [ ] `test_post_operator_server_is_exempt_from_destination_check` passes unchanged
- [ ] `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`

---

## Test Specification

The parametrize rows in the blueprint are the tests. Each refused row must leave no client, no
Vault write, no saved preference and no session manager (`_assert_no_effects`, line 1420, already
asserted by `test_post_refuses_internal_destinations`).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-7030 must be `"done"` in `sdd/tasks/index/handlers-agent-fixes-5.json`
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement. Never reference an import,
   attribute or method that is not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:`
   marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7031 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
