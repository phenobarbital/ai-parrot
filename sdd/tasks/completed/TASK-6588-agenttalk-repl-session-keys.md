# TASK-6588: Trusted REPL session keys and access revision in AgentTalk

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6582, TASK-6587
**Assigned-to**: unassigned

---

## Context

Spec §2 **B** (identity-bound leases), §2 **Data Models** (`ReplSessionKey`, access revision), §3 **Module 4** ("Pass an
authorized binding to the clone only within the locked request. Compute access revision from effective permissions,
dataset context and allowed sources. Absence of a reliable revision requires A."), AC4/AC5. After TASK-6582 the HTTP
turn owns its clone through `ReplTurn`; after TASK-6585/6587 the application owns one `ReplPoolRegistry`
(`app["repl_pool_registry"]`) and registered agents can lease identity-bound workers. This task builds the trusted key and
the access revision for each HTTP turn and attaches the lease provider to the clone before its first use.

---

## Scope

**Ladder**: M4 · R7 · reuses `_bind_session_datasets` at `packages/ai-parrot-server/src/parrot/handlers/agent.py:1582` and `ReplPoolRegistry.lease` (TASK-6585) · est. ~45 of M4's 180 LOC

- In `_post_with_agent()` (:2581) build the key ONCE per request from server-resolved values only, right after
  `tenant = await resolve_request_tenant(app, self.request)` (:2612) and the `permission_context` resolution:
  `ReplSessionKey(agent=<logical agent id>, tenant=tenant, principal=user_id, login=request_session.session_id,
  conversation=user_session)`. The logical agent id is the base agent's `name` — the name BotManager registered and
  `BotScope(base.name, ...)` keys scoped instances by (manager.py:1376) — never a scoped instance's own id.
  The login is the server-side navigator session id (`SessionData.session_id`, navigator_session/data.py:209), the SAME
  value TASK-6587's logout middleware captures, so `invalidate(tenant, principal, login)` matches. Any missing part
  (no tenant, anonymous user, no server session, key validation error) → no key → the turn stays on A.
  Never read any part from the body, query string or headers (the body's `tenant` and `permission_context` are already
  dropped at :2599-2601).
- Pass the key and the permission context to BOTH binder calls (:2793 HITL resume — a fresh turn binding — and :2803) as
  new keyword-only binder parameters `repl_key` and `permission_context` (default `None`, so other callers are unchanged).
- In `_bind_session_datasets()`: once the clone exists (after TASK-6582: right after `ReplTurn` yields it) and BEFORE
  `session_data_tool_scope`/`redirect_to` and before `_sync_session_pandas` (that injects frames and would acquire a
  worker), attach `session_pandas_tool._repl_lease_provider = lambda: registry.lease(repl_key, revision)` only when all
  hold: `registry = self.request.app.get("repl_pool_registry")` is not `None`; `getattr(agent, "_repl_pool_scope", None)
  == "agent"`; `registry._is_registered(<logical agent id>)`; the clone's `execution_mode == "worker"`; a key exists; and
  a reliable revision exists. Otherwise leave the provider unset (A).
- Private module-level `_repl_access_revision(permission_context, dataset_context, dataset_manager) -> Optional[str]`:
  a sha256 hex digest of a canonical JSON (sorted keys) of the effective permissions (tenant and sorted roles from
  `permission_context.session`), the effective `dataset_context` and the allowed sources (sorted dataset names left in
  the session `DatasetManager` AFTER `_filter_datasets_for_user` — `list_dataframes()` keys). Return `None` (→ A) when
  `permission_context` is `None` or any input cannot be read reliably. Never put user ids or the key in the digest
  input beyond what determines authorization; never log the digest together with the key.
- Ownership edges stay as TASK-6582 left them: the lease is entered lazily by the clone and returned by its `aclose()`
  when `turn_scope` unwinds (stream completion/abandonment, background continuation, HITL resume).

**NOT in scope**: registry internals and lease semantics (TASK-6585); registration and logout invalidation (TASK-6587);
non-HTTP channels — direct `PandasAgent.ask()` calls have no trusted login identity or access revision in this spec, so
they stay on A (spec: "Absence of a reliable revision requires A"; see Implementation Notes).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Key building in `_post_with_agent`, revision helper, provider attach in the binder |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | Identity, revision and fallback-to-A tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import contextlib                                                   # agent.py:9
import json                                                         # agent.py:10
from typing import AsyncIterator, Awaitable, Callable, Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING  # agent.py:12
from .scope import resolve_request_tenant, get_scope_resolver       # agent.py:54
from parrot.auth.session_identity import resolve_user_id            # agent.py:73
from parrot.auth.permission import PermissionContext                # agent.py:92 (under TYPE_CHECKING — annotate as a string)
import hashlib                                                      # stdlib — NEW import line in agent.py
from parrot.tools.repl_worker.registry import ReplSessionKey        # created by TASK-6584 — import lazily inside the method
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
async def _filter_datasets_for_user(self, dataset_manager: Any) -> list[str]:        # :612 (PBAC filter, fail closed)
async def _get_user_session(self, data: dict) -> tuple[Union[str, None], Union[str, None]]:  # :1278 (user_id from trusted identity; session_id = body conversation or new uuid)
async def _bind_session_datasets(self, agent: AbstractBot, request_session: Any, dataset_context: Optional[str],
                                 turn_scope: contextlib.ExitStack, *, evict_tables: bool = True) -> None:   # :1582
                                 # (TASK-6582 changes turn_scope to contextlib.AsyncExitStack)
async def _post_with_agent(self, agent: AbstractBot, *, data: Dict[str, Any], attachments: Dict[str, Any],
                           qs: Dict[str, Any], method_name: Optional[str], user_id: Optional[str],
                           user_session: Optional[str], request_session: Any, is_user_bot: bool) -> web.Response:  # :2581
    tenant = await resolve_request_tenant(app, self.request)       # :2612
    permission_context = await permission_context_for(...)          # :2616 (None on failure, :2627)
# packages/ai-parrot/src/parrot/auth/permission.py
class UserSession:  user_id: str; tenant_id: str; roles: frozenset[str]   # :47-49
class PermissionContext:  session: UserSession; channel: Optional[str]    # :88, :131
# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
def list_dataframes(self) -> Dict[str, Dict[str, Any]]:            # :3607
# packages/ai-parrot/src/parrot/tools/pythonrepl.py
def execution_mode(self) -> str:                                    # :988 (property)
# navigator_session/data.py (installed)
@property
def session_id(self) -> str:                                        # :209
# TASK-6585: ReplPoolRegistry.lease(key, access_revision) -> AsyncContextManager[WorkerHandle];
#            ReplPoolRegistry._is_registered(agent) -> bool; PythonREPLTool._repl_lease_provider (private attr)
# TASK-6586: PandasAgent._repl_pool_scope; TASK-6587: app["repl_pool_registry"]
```

### Does NOT Exist
- ~~`_repl_access_revision`~~, ~~binder params `repl_key` / `permission_context`~~ — created here
- ~~`request_session.login`~~, ~~`PermissionContext.revision`~~, ~~`DatasetManager.access_revision`~~ — no such fields; compute the digest here
- ~~`ReplPoolRegistry.is_registered`~~ (public) — only the private `_is_registered` (TASK-6585)
- ~~a trusted login identity for direct `PandasAgent.ask()` calls~~ — none in this spec; direct calls stay on A

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._bind_session_datasets",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_datasets_for_user",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.list_dataframes"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Fail toward A, never toward sharing: every doubt (missing identity part, no revision, unregistered agent, in-process
  mode) leaves the provider unset, which keeps today's private per-turn pool.
- The provider is a zero-argument callable returning a NEW async context manager on each call; the clone enters it once.
- Compute the revision AFTER PBAC filtering and after the dataset context is resolved — revision drift between turns is
  how the registry decides to retire a worker (spec "On changed access … retire and reap").
- `ReplSessionKey.__repr__` is redacted (TASK-6584); still never log key fields.
- **Spec gap, recorded, not designed around**: spec §2 says "every other channel through idle TTL", but it defines
  neither a trusted login identity nor an access revision for non-HTTP channels. This task keeps them on A; if B is
  wanted for them, that needs a spec revision.

---

## Implementation Blueprint

### Steps (in order)
1. Add `import hashlib` and the private `_repl_access_revision` helper — *why*: one canonical digest for both binder calls.
2. Build the key in `_post_with_agent` — *why*: identity comes only from server-resolved values.
3. Thread `repl_key`/`permission_context` into both binder calls — *why*: HITL resume binds a fresh turn too.
4. Attach the provider in the binder before first use — *why*: the clone must lease before its first handle access.
5. Tests.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '        tenant = await resolve_request_tenant(app, self.request)' agent.py) — :2612
# AFTER the permission_context try/except that follows it (ends at :2627) — insert:
        repl_key = None
        # FILL IN: lazily import ReplSessionKey; when tenant, user_id, getattr(request_session, "session_id", None) and
        #          user_session are all non-empty, build ReplSessionKey(agent=<base agent name>, tenant=..., principal=user_id,
        #          login=request_session.session_id, conversation=user_session); on ValidationError leave None (A)
        #          — bounded by spec §2 Data Models "Registry key ReplSessionKey"
```
```python
# occurrences: 1 each (verified: grep -Fc) — :2803 '            await self._bind_session_datasets(agent, request_session, dataset_context, turn_scope)'
#                                            and :2793 '                    agent, request_session, dataset_context, turn_scope, evict_tables=False'
# REPLACE both calls so they also pass: repl_key=repl_key, permission_context=permission_context
```
```python
# occurrences: 1 (verified: grep -Fc '    async def _bind_session_datasets(' agent.py) — :1582
# Signature: add keyword-only params after evict_tables:
        repl_key: Optional[Any] = None,
        permission_context: Optional["PermissionContext"] = None,
# occurrences: 1 (verified: grep -Fc '            turn_scope.enter_context(agent.session_data_tool_scope(session_pandas_tool))' agent.py) — :1646
# BEFORE — insert right after the clone is created (TASK-6582's ReplTurn entry):
            registry = self.request.app.get("repl_pool_registry")
            if registry is not None and repl_key is not None and getattr(agent, "_repl_pool_scope", None) == "agent":
                revision = _repl_access_revision(permission_context, dataset_context, user_dataset_manager)
                # FILL IN: when revision is not None, session_pandas_tool.execution_mode == "worker" and
                #          registry._is_registered(repl_key.agent): set
                #          session_pandas_tool._repl_lease_provider = lambda: registry.lease(repl_key, revision)
                #          — bounded by spec §3 M4 "Absence of a reliable revision requires A"
```
```python
# Module level, near the other private helpers (e.g. above class AgentTalk) — NEW private function
def _repl_access_revision(
    permission_context: Optional["PermissionContext"], dataset_context: Optional[str], dataset_manager: Any
) -> Optional[str]:
    """Digest of what authorizes a REPL turn; None means no reliable revision (stay on A)."""
    if permission_context is None:
        return None
    # FILL IN: payload = {"tenant": session.tenant_id, "roles": sorted(session.roles), "context": dataset_context,
    #          "sources": sorted(dataset_manager.list_dataframes()) if dataset_manager else []}; return
    #          hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest(); any read error → None
    return None
```
**Why**: the key and the revision are separate on purpose (spec §2 "Keep access scope/version separately for
revalidation"): the key picks the assignment, the revision decides whether its worker may still serve.

### `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'async def test_session_repl_is_invisible_to_other_callers() -> None:' test_dataset_context_profiles.py) — :808
# AFTER — add tests at module end
async def test_agent_scope_turn_attaches_lease_with_trusted_identity() -> None: ...   # FILL IN
async def test_spoofed_body_identity_never_reaches_the_key() -> None: ...             # FILL IN: tenant/user_id/session in body
async def test_missing_identity_or_revision_keeps_turn_scope() -> None: ...           # FILL IN: anonymous, no session, PBAC ctx None
async def test_changed_permissions_change_the_revision() -> None: ...                 # FILL IN: same names, different roles/sources
async def test_unregistered_or_inprocess_agent_stays_on_a() -> None: ...              # FILL IN
async def test_two_tenants_sharing_a_conversation_id_get_distinct_keys() -> None: ... # FILL IN
```

### FILL IN checklist
- [ ] key construction (all parts trusted, missing → A)
- [ ] both binder calls pass the new keyword arguments
- [ ] provider attach guard (registry, scope, registration, worker mode, revision)
- [ ] `_repl_access_revision` body
- [ ] six tests

---

## Acceptance Criteria

- [ ] An agent-scoped, registered, worker-mode PandasAgent HTTP turn leases its worker under a key built only from server-resolved values.
- [ ] Two tenants or principals sharing a conversation id get distinct keys; body-supplied identity is ignored.
- [ ] A missing identity part, a `None` revision, an unregistered agent or in-process mode keeps the turn on A.
- [ ] Changing roles, dataset context or allowed sources changes the revision.
- [ ] TASK-6582's ownership tests still pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`

---

## Test Specification

Spec §4 Unit "Identity and lifecycle" (spoofed IDs) and §4 Test Data "two tenants and principals sharing conversation
IDs"; AC4 "Different tenants, principals and logins cannot see variables, files or frames".

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6582`, `TASK-6587` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6588 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6588
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 624fb7cdec3d71cd3d8467d955551fb02e1fb625
- Closed at (UTC): 2026-12-19T12:00:14+00:00
- Fix commits: 624fb7cdec3d71cd3d8467d955551fb02e1fb625

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 707.0s · Tokens: n/a |
