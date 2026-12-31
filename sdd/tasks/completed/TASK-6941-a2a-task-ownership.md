# TASK-6941: Bind tasks and push configuration to the caller that created them

**Feature**: FEAT-1102 — A2A caller isolation and terminal task integrity
**Spec**: `sdd/specs/transport-lifecycle.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6939
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 (Task access). `A2AServer._tasks` is a per-instance dictionary keyed by task id and every
handler reads it directly: any caller who knows or guesses an id can read, list, cancel or subscribe to another
caller's task, and can create, read, list or delete push-notification configuration for it. This task records
an owner for every task and puts one owner predicate in front of every lookup, on both the REST and the
JSON-RPC binding.

**Private work.** This feature is under coordinated disclosure (advisory GHSA-chw9-6998-pjgr). Commit only in
this repository; never push to, or open a pull request on, any other remote.

---

## Scope

**Ladder**: R7 · reuses `A2AServer` (`packages/ai-parrot-server/src/parrot/a2a/server.py:87`) · est. 90 LOC

- Owner key: a private helper deriving an unambiguous tuple from the bound `CallerIdentity`.
- `self._task_owners: Dict[str, tuple]` next to `self._tasks`; `_register_owned_task(task)` and `_owned_task(task_id)`.
- Replace every `self._tasks[task.id] = task` and every `self._tasks.get(...)` in handlers with those two.
- Lists: filter by owner BEFORE context/state filters, page size and `totalSize`.
- Push CRUD (REST and RPC): resolve ownership of the task before any `PushNotificationStore` call; a body or
  params task id that conflicts with the route/outer task id → HTTP 400 / RPC -32602 with no store call.
- Missing, foreign and unowned tasks all give `TaskNotFoundError` (HTTP 404 / RPC -32001); for subscribe,
  before the SSE response is prepared.
- Tests.

**NOT in scope**: session ids and identity passed to the agent (TASK-6942); cancellation semantics, worker
handles and terminal guards (TASK-6943) — keep the existing cancel bodies, only swap their lookup; persistence
of ownership across processes (spec §7: ownership stays process-local).

---

## Files to Create / Modify

| File | Action | Purpose |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/a2a/server.py` | MODIFY | Owner registry and owner-checked lookups |
| `packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py` | MODIFY | Two-caller REST tests |
| `packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py` | MODIFY | Two-caller RPC tests |
| `packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py` | MODIFY | Owner-before-store tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# present in server.py after TASK-6939:
from parrot.a2a.security import CallerIdentity, get_request_identity
# already imported: Task, TaskState, TaskStatus, Message, TaskPushNotificationConfig, parse_task_state, web, json
```

### Existing Signatures to Use

```python
# packages/ai-parrot-server/src/parrot/a2a/server.py  (line numbers at the base commit; they shift after TASK-6939)
self._tasks: Dict[str, Task] = {}                                   # __init__, :188
def _current_caller(self) -> Optional[CallerIdentity]               # added by TASK-6939
async def process_message(self, message: Message, task: Optional[Task] = None) -> Task   # :899 — registers at :918
# other registration sites:  :1300 (_handle_send_message, returnImmediately)
#                            :1422 (_emit_message_stream)   :1367 (_emit_a2ui_stream)   :1958 (_rpc_send_message)
# lookup sites:  _handle_get_task :1696, _handle_list_tasks :1705, _handle_cancel_task :1733,
#                _handle_subscribe :1749, _rpc_get_task :1968, _rpc_list_tasks :1974, _rpc_cancel_task :1991,
#                _rpc_subscribe_task :2001
# push sites:    _handle_push_config_create/get/list/delete :1772-:1818, _rpc_push_create/get/list/delete :2018-:2045
def _a2a_http_error(self, error_name: str, message: str = "") -> web.Response             # :1234
class _A2ARpcError(Exception): __init__(self, error_name, message="", code=None)          # :71
@staticmethod
def _push_ids(params) -> tuple   # (task_id, config_id)                                    # :2013

# packages/ai-parrot-server/src/parrot/a2a/push_notifications.py:20
class PushNotificationStore:
    async def create(self, config) ...            # :33
    async def get(self, task_id, config_id) ...   # :51
    async def list_for_task(self, task_id) ...    # :57
    async def delete(self, task_id, config_id) -> bool   # :63

# CallerIdentity fields used for the owner key: auth_scheme, principal_issuer, principal_subject,
# certificate_fingerprint, agent_name (security.py:120; subject/issuer added by TASK-6936)
```

### Does NOT Exist

- `A2AServer._owned_task`, `A2AServer._register_owned_task`, `self._task_owners` — this task adds them.
- `Task.owner`, `Task.owner_id`, an owner key inside `Task.metadata` — ownership never goes on the wire model.
- `PushNotificationStore.get_owner` or any owner awareness in the store — the check happens before the store.
- An "admin" identity that sees every task — none, and none is added.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/a2a/server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/a2a/server.py#A2AServer",
    "sym:packages/ai-parrot-server/src/parrot/a2a/push_notifications.py#PushNotificationStore",
    "sym:packages/ai-parrot-server/src/parrot/a2a/security.py#CallerIdentity"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Owner key = `(self.agent.name, auth_scheme value, issuer or "", stable subject)` where the stable subject is
  `principal_subject`, else `certificate_fingerprint`, else `agent_name`. Never raw credentials, headers, IP
  addresses or message claims.
- No caller bound (a direct in-process call) → the task is registered WITHOUT an owner and is invisible to every
  network caller. A network caller can never adopt it.
- Registration happens before the task is first exposed (before the first SSE frame, before returning).
- Foreign, missing and unowned must produce byte-identical responses. Do not put the task id in one message and
  not in the other.
- Never log owner keys.

---

## Implementation Blueprint

### Steps (in order)

1. Add `self._task_owners` next to `self._tasks` in `__init__`.
2. Add `_owner_key`, `_register_owned_task`, `_owned_task` and `_owned_tasks` above `process_message`.
3. Replace the five registration sites and the eight lookup sites.
4. Guard the eight push operations.
5. Tests.

### `packages/ai-parrot-server/src/parrot/a2a/server.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '        self._tasks: Dict\[str, Task\] = {}' <file>) — :188. Insert BELOW it:
        # FEAT-1102 — task id → owner key. Kept beside the registry, outside every wire model.
        self._task_owners: Dict[str, tuple] = {}

# Insert directly ABOVE `    async def process_message(self, message: Message, task: Optional[Task] = None) -> Task:`
# (occurrences: 1, :899):
    def _owner_key(self) -> Optional[tuple]:
        """Return the owner key of the verified caller, or ``None`` outside a network request."""
        caller = self._current_caller()
        if caller is None:
            return None
        subject = caller.principal_subject or caller.certificate_fingerprint or caller.agent_name
        scheme = caller.auth_scheme.value if caller.auth_scheme is not None else ""
        return (self.agent.name, scheme, caller.principal_issuer or "", subject)

    def _register_owned_task(self, task: Task) -> None:
        """Associate the authenticated owner before publication.

        Raises:
            ValueError: When the id is already registered to another owner.
        """
        owner = self._owner_key()
        existing = self._task_owners.get(task.id)
        if task.id in self._tasks and existing != owner:
            raise ValueError("task already registered")
        self._tasks[task.id] = task
        if owner is not None:
            self._task_owners[task.id] = owner

    def _owned_task(self, task_id: Optional[str]) -> Optional[Task]:
        """Return a task only for its owner. Missing, foreign and unowned entries look identical."""
        owner = self._owner_key()
        if owner is None or not isinstance(task_id, str):
            return None
        if self._task_owners.get(task_id) != owner:
            return None
        return self._tasks.get(task_id)

    def _owned_tasks(self) -> List[Task]:
        """Return the caller's tasks in registration order."""
        owner = self._owner_key()
        if owner is None:
            return []
        return [t for tid, t in self._tasks.items() if self._task_owners.get(tid) == owner]
```

```python
# Registration sites — replace each `self._tasks[task.id] = task` (5 occurrences; disambiguate by enclosing
# function: process_message, _handle_send_message, _emit_a2ui_stream, _emit_message_stream, _rpc_send_message):
            self._register_owned_task(task)

# In process_message, when a pre-created `task` IS supplied by a network path it is already registered by the
# caller; add at the top of the method, before `if task is None:`:
        if task is not None and self._owner_key() is not None and self._owned_task(task.id) is not task:
            raise ValueError("task is not owned by the caller")

# Lookup sites — replace `self._tasks.get(task_id)` / `self._tasks.get(params.get("id"))` with
# `self._owned_task(...)` in the 4 REST and 4 RPC handlers, and `list(self._tasks.values())` with
# `self._owned_tasks()` in _handle_list_tasks and _rpc_list_tasks (the owner filter then precedes the
# context/state filters, the page slice and totalSize, as the existing code order already guarantees).
# FILL IN: make the "not found" message identical for the 4 REST and 4 RPC sites (no task id in the text) —
# bounded by AC7.
```

```python
# Push operations — REST. Add after `task_id = request.match_info["task_id"]` in all four handlers:
        if self._owned_task(task_id) is None:
            return self._a2a_http_error("TaskNotFoundError")
# In _handle_push_config_create, replace `payload.setdefault("taskId", task_id)` with:
        body_task_id = payload.get("taskId") or payload.get("task_id")
        if body_task_id is not None and body_task_id != task_id:
            return web.json_response({"error": {"code": -32602, "message": "Conflicting task id"}}, status=400)
        payload["taskId"] = task_id
# FILL IN: the conflict check must run BEFORE the ownership check returns anything that depends on the body
# id, and both must run before any `self._push_store.` call — bounded by AC8. Decide the order so that a
# conflicting id is a 400 for the route owner and a 404 for everyone else.

# Push operations — RPC (_rpc_push_create/get/list/delete):
# FILL IN: resolve the outer task id (`params["taskId"]`/`task_id`) and, for create, the nested
# `pushNotificationConfig.taskId`; if both are present and differ raise
# _A2ARpcError("InvalidParams", "Conflicting task id", code=-32602); then
# `if self._owned_task(task_id) is None: raise _A2ARpcError("TaskNotFoundError")` before `store.` is touched.
```

**Why this shape**: one predicate (`_owned_task`) and one list source (`_owned_tasks`) so no handler can
forget the filter; `_register_owned_task` is the only writer of both dictionaries.

### Tests (MODIFY)

```python
# packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py — append. Uses the header helper from TASK-6939.
ALICE = {TEST_CALLER_HEADER: "alice"}
BOB = {TEST_CALLER_HEADER: "bob"}


class TestTaskOwnership:
    """TASK-6941 — AC6/AC7."""

    async def test_task_scope_precedes_pagination(self, aiohttp_client, a2a_app):
        # FILL IN: alice creates 3 tasks, bob 2 (message/send). GET /a2a/tasks?pageSize=2 as bob →
        # 2 tasks, all bob's, totalSize == 2; with contextId of an alice task as bob → 0 — bounded by AC6.
        ...

    @pytest.mark.parametrize("method,suffix", [
        ("get", ""), ("post", "/cancel"), ("post", ":cancel"), ("get", "/subscribe"), ("post", ":subscribe"),
    ])
    async def test_foreign_task_looks_absent(self, aiohttp_client, a2a_app, method, suffix):
        # FILL IN: alice's task id requested by bob vs a random uuid requested by bob → same status (404),
        # same body, same Content-Type (no text/event-stream); alice's task state is unchanged — AC7.
        ...

    async def test_unowned_task_is_invisible(self, aiohttp_client, mock_agent):
        # FILL IN: call server.process_message(...) directly (no bound caller), then GET that id as alice → 404.
        ...
```

`test_a2a_v1_jsonrpc.py`: the same three scenarios through `/a2a/rpc` for both method spellings, expecting
`error.code == -32001`. `test_a2a_push_notifications.py` (anchor `def push_app(mock_agent):`, occurrences 1):
seed with real owned tasks, then `test_push_owner_before_store` — wrap the server's store methods with
`AsyncMock(wraps=...)` and assert zero store calls for a foreign task on create/get/list/delete (REST and RPC),
and zero store calls plus 400 / -32602 for conflicting ids.

### FILL IN checklist

- [ ] Identical not-found messages at all eight lookup sites.
- [ ] Check order in `_handle_push_config_create`; RPC push guards.
- [ ] Three REST test bodies, the RPC equivalents and `test_push_owner_before_store`.
- [ ] Existing push tests seeded with owned tasks (they currently use ids no caller owns).

---

## Acceptance Criteria

Covers: AC6, AC7, AC8

- [ ] Lists, filters, counts and pages contain only the caller's tasks on both bindings.
- [ ] A foreign or unowned task is indistinguishable from an absent one on get, continuation, cancel,
      subscribe and push CRUD (404 / -32001), with no side effect and no SSE preparation.
- [ ] Conflicting push task ids return 400 / -32602 with no store call.
- [ ] A task created by a direct in-process call is never visible to or adoptable by a network caller.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_v1_jsonrpc.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_a2a_push_notifications.py -q`

Run with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.

---

## Test Specification

See the blueprint.

---

## Agent Instructions

1. Read this file and spec §2 Data Models and §3 Module 3.
2. Verify the Codebase Contract; TASK-6939 must be merged (`_current_caller` exists). Re-locate every site by
   its enclosing function: line numbers moved.
3. Implement exactly the four files above.
4. After editing, run `grep -n "self._tasks" packages/ai-parrot-server/src/parrot/a2a/server.py`: the only
   remaining uses must be in `__init__` and in the four helper methods. Report any other in the Completion Note.
5. Run every Validation Command.
6. Commit only these files: `feat(transport-lifecycle): TASK-6941 — owner-scoped A2A tasks and push config`.
7. Do not push to any remote other than this repository's `origin`.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-31
**Notes**: Tasks and push config are owner-scoped on both bindings; `taskId` / `referenceTaskIds` inside messages are
checked on every send path before SSE preparation. `self._tasks` is used in `__init__`, the helper methods and the
supplied-task ownership check in `process_message`.
Reuse Assessment | task access | A2AServer._tasks, _current_caller | every handler and push route
Decision | R7 | no owner predicate existed | private helpers
Close | omitted: none | unverified: none | residual: no tenant in the owner key (CallerIdentity has no tenant field)

**Deviations from spec**: `tests/integration/test_a2a_v1_roundtrip.py` was also edited (not in this task's list, but
in spec §6 and §4): its push test used a task id nobody owns. A task passed to `process_message` must now belong to
the bound caller even for direct calls.
