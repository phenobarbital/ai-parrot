# TASK-5950: Dataset REST endpoints honour the dataset context

**Feature**: FEAT-949 — Dataset context profiles for AgentTalk
**Spec**: `sdd/specs/agenttalk-dataset-context-profiles.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5948, TASK-5949
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 5. `/api/v1/agents/datasets/{agent_id}` (list, describe, activate, upload, add query,
delete) must act on the catalog the agent uses for the context: the one named in the `dataset_context`
query parameter, else the session's active context, else the default catalog (G7, AC 8).

TASK-5949 is a dependency only because both tasks append to `test_dataset_context_profiles.py`
(spec Worktree Strategy: tasks sharing that test file are serialized).

---

## Scope

**Ladder**: R6 · reuses `DatasetManagerHandler._get_dataset_manager` (`datasets.py:164`) and the
TASK-5948 `UserObjectsHandler` methods · est. 25 LOC

- Extend `_get_dataset_manager` with the context resolution.
- Add the private `_dataset_manager_or_error` (KeyError / UnknownDatasetContextError → 404, ValueError → 400)
  and use it at the five call sites.
- Append the M5 test to `test_dataset_context_profiles.py`.

**NOT in scope**: `_resolve_dataset_manager` / `_clone_agent_dm` (default catalog, unchanged); the
`{agent_id}_dataset_manager` default key (stays keyed by the URL id, spec §7).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/datasets.py` | MODIFY | context resolution + error mapping helper + 5 call sites |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | M5 test |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: use these exact imports and signatures. Verify anything else before using it.

### Verified Imports
```python
# packages/ai-parrot-server/src/parrot/handlers/datasets.py
from __future__ import annotations                       # :12 ← add `import re` after it
from aiohttp import web                                  # :18
from navigator_session import get_session                # :21
from .user_objects import UserObjectsHandler             # :34 → from .user_objects import UnknownDatasetContextError, UserObjectsHandler
# new
from ..tools.dataset_manager.config import CONTEXT_NAME_PATTERN   # TASK-5946
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/datasets.py
async def _resolve_dataset_manager(request, agent_id: str, session_key: str, logger) -> DatasetManager:  # :93
    # :118 request_session = await get_session(request)
    # :126-129 bot_manager = request.app.get("bot_manager"); agent = bot_manager._bots.get(agent_id) if bot_manager
    #          else None; raise KeyError(agent_id) when absent
class DatasetManagerHandler(BaseView):                   # :143
    @property
    def user_objects_handler(self) -> UserObjectsHandler:  # :157
    async def _get_dataset_manager(self, agent_id: str) -> DatasetManager:  # :164-180
    # call sites — `            dm = await self._get_dataset_manager(agent_id)` at :204 (get), :281 (patch),
    #   :366 (put), :409 (post), :582 (delete); each sits in a try with `except KeyError` → 404

# packages/ai-parrot-server/src/parrot/handlers/user_objects.py — from TASK-5948
UnknownDatasetContextError(LookupError)
UserObjectsHandler.configure_dataset_manager(request_session, agent, agent_name=None, context=None)
UserObjectsHandler.get_active_dataset_context(request_session, agent_name) -> Optional[str]
UserObjectsHandler.set_active_dataset_context(request_session, agent_name, context) -> None
```
`self.request.query` is aiohttp's `MultiDictProxy` (`.get(name)`).

### Does NOT Exist
- ~~a `dataset_context` path segment~~ — it is the query parameter `?dataset_context=<name>`
- ~~`context` query parameter~~ — the name is `dataset_context` (spec v0.2)
- ~~an `except ValueError` that is safe to add to the existing outer `try` blocks~~ — they wrap unrelated code
  (`post()` parses datasources); map errors in the new helper instead

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/datasets.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/datasets.py#DatasetManagerHandler._get_dataset_manager",
    "sym:packages/ai-parrot-server/src/parrot/handlers/datasets.py#_resolve_dataset_manager",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler.configure_dataset_manager"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Context catalogs and the pointer are keyed by `agent.name` (the agent object from BotManager), the same
  key AgentTalk uses; the default catalog keeps its `agent_id` key (spec §7).
- A stale pointer (context no longer declared by the agent) is cleared and the default catalog returned —
  never an error.
- Only the helper maps `ValueError` → 400, so no other `ValueError` changes status.

---

## Implementation Blueprint

### Steps (in order)
1. Extend imports — *why*: pattern validation and the 404 exception.
2. Rewrite the body of `_get_dataset_manager` — *why*: AC 8; `context=None` keeps the current path.
3. Add `_dataset_manager_or_error` right after it — *why*: error mapping without touching the outer `try`s.
4. Replace the five call sites — *why*: every endpoint gets the same mapping.
5. Append the test; run ruff and the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/datasets.py` (MODIFY) — `_get_dataset_manager`
```python
# occurrences: 1 (verified: grep -c '    async def _get_dataset_manager(self, agent_id: str) -> DatasetManager:' datasets.py)
# REPLACE the body after the docstring (datasets.py:174-180, `session_key = ...` through `return await
#   _resolve_dataset_manager(...)`) with:
        context = self.request.query.get("dataset_context") or None
        if context is not None and not re.fullmatch(CONTEXT_NAME_PATTERN, context):
            raise ValueError(f"Invalid dataset_context '{context}'.")
        bot_manager = self.request.app.get("bot_manager")
        agent = bot_manager._bots.get(agent_id) if bot_manager else None
        if context is None and agent is not None:
            # FILL IN: request_session = await get_session(self.request); active =
            #   self.user_objects_handler.get_active_dataset_context(request_session, agent.name); keep it when it
            #   is in (getattr(getattr(agent, "_dataset_manager", None), "contexts", None) or {}), otherwise clear
            #   the pointer with set_active_dataset_context(..., None) — Key Constraints (stale pointer)
            pass
        if context is None:
            session_key = self.user_objects_handler.get_session_key(agent_id, "dataset_manager")
            return await _resolve_dataset_manager(self.request, agent_id, session_key, self.logger)
        if agent is None:
            raise KeyError(agent_id)
        return await self.user_objects_handler.configure_dataset_manager(
            await get_session(self.request), agent, agent_name=agent.name, context=context
        )

    async def _dataset_manager_or_error(self, agent_id: str) -> DatasetManager | web.Response:
        """``_get_dataset_manager`` with its errors mapped: unknown agent or context → 404, bad context name → 400."""
        try:
            return await self._get_dataset_manager(agent_id)
        except UnknownDatasetContextError as exc:
            return self.json_response({"error": str(exc)}, status=404)
        except KeyError:
            return self.json_response({"error": f"Agent '{agent_id}' not found"}, status=404)
        except ValueError as exc:
            return self.json_response({"error": str(exc)}, status=400)
```
Add to the `_get_dataset_manager` docstring: the `dataset_context` query parameter, the active-context
fallback, and `Raises: ValueError` (bad name) / `UnknownDatasetContextError` (undeclared context).

### `datasets.py` (MODIFY) — call sites
```python
# occurrences: 5 (verified: grep -c '            dm = await self._get_dataset_manager(agent_id)' datasets.py)
# The five occurrences get the SAME replacement, so the anchor need not be disambiguated:
# REPLACE each `            dm = await self._get_dataset_manager(agent_id)` (datasets.py:204, 281, 366, 409, 582) with:
            dm = await self._dataset_manager_or_error(agent_id)
            if isinstance(dm, web.Response):
                return dm
```
**Why**: the existing `except KeyError` blocks stay (harmless); the helper owns every new status code.

### `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` (MODIFY)
```python
# APPEND. Add: from parrot.handlers.datasets import DatasetManagerHandler


@pytest.mark.asyncio
async def test_datasets_handler_honours_context(monkeypatch: pytest.MonkeyPatch) -> None:
    # FILL IN: DatasetManagerHandler.__new__; logger; _request = SimpleNamespace(query={"dataset_context":
    #   "verizon"}, app={"bot_manager": SimpleNamespace(_bots={"sales_agent": _pandas_agent()})});
    #   monkeypatch parrot.handlers.datasets.get_session with AsyncMock(return_value=session_dict);
    #   assert _get_dataset_manager returns the verizon catalog ({"vz_sales"}); with query={} and the pointer set
    #   in session_dict the same catalog; with a stale pointer the default catalog and the pointer removed;
    #   _dataset_manager_or_error → 400 for "Bad.Name", 404 for "nope" — AC 8
    ...
```

### FILL IN checklist
- [ ] active-context fallback with stale-pointer clearing in `_get_dataset_manager`
- [ ] `test_datasets_handler_honours_context` — AC 8

---

## Acceptance Criteria

- [ ] AC 8: list / activate / upload / add-query / delete act on the context catalog when the context is
      named in the query string or active in the session; the default catalog otherwise.
- [ ] Unknown context → 404, invalid name → 400, unknown agent → 404 as today.
- [ ] `test_datasets_clone.py` still passes; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_datasets_clone.py -q`

---

## Test Specification

Spec §4 Integration Tests: `test_datasets_handler_honours_context` (body in the blueprint above).

---

## Agent Instructions

1. Work in the feature worktree; TASK-5948 and TASK-5949 must be `done`.
2. Verify the Codebase Contract; re-grep the five call-site line numbers.
3. Mark the task `in-progress`; implement from the blueprint; complete every `FILL IN`.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.
5. Commit only the listed files; close with `scripts/sdd/close_task.sh` from the worktree; fill in the Completion Note.

---

## Completion Note


- Task: TASK-5950
- Feature: agenttalk-dataset-context-profiles
- Implementation SHA: 985f74cb0d347d2cfc6be16f956897864f317f59
- Closed at (UTC): 2026-12-03T18:51:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 293.1s · Tokens: n/a |
