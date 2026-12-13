# TASK-5949: AgentTalk — dataset-context PATCH branch and POST context resolution

**Feature**: FEAT-949 — Dataset context profiles for AgentTalk
**Spec**: `sdd/specs/agenttalk-dataset-context-profiles.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5947, TASK-5948
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4. This is the HTTP surface the frontend calls: `PATCH /api/v1/agents/chat/{agent_id}` with
`{"dataset_context": "verizon", "query_slugs": [...]}` activates a context (G2, G4), and every `POST` binds
the right catalog for the turn — the one named in the body, else the session's active one (G6). PBAC uses
`agent:chat` for a dataset-only body and keeps `agent:configure` for everything else (AC 10).

---

## Scope

**Ladder**: R7 · reuses `AgentTalk.patch` (`agent.py:2266`), the session DM binding (`agent.py:1936`),
`UserObjectsHandler` methods from TASK-5948, `DatasetContextRequest` from TASK-5947 · est. 110 LOC

- Add `AgentTalk._setup_dataset_context` and `AgentTalk._resolve_dataset_context`.
- In `patch()`: parse the body before the PBAC check, choose the action from the body, run the dataset
  branch before the tool branch, merge its summary into a combined response.
- In `_post_with_agent()`: resolve the context right after the client `tenant` is dropped and pass it to
  `configure_dataset_manager`.
- Append the M4 integration tests to `test_dataset_context_profiles.py`.

**NOT in scope**: the dataset REST endpoints (TASK-5950); PBAC filtering of unloaded datasets (see Gotchas);
changing `_setup_agent_tools` or the `refresh_data` branch.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | two private methods, PATCH branch + PBAC action, POST resolution |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | M4 integration tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: use these exact imports and signatures. Verify anything else before using it.

### Verified Imports
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py — existing lines to extend
import json                                       # :10  ← add `import re` below it
from pydantic import BaseModel                    # :20  → from pydantic import BaseModel, ValidationError
from ..models.responses import AIMessage, AgentResponse   # :41 ← add the two imports below it
from .user_objects import UserObjectsHandler      # :45  → from .user_objects import UnknownDatasetContextError, UserObjectsHandler
# new (below :41)
from ..models.datasets import DatasetContextRequest            # TASK-5947
from ..tools.dataset_manager.config import CONTEXT_NAME_PATTERN  # TASK-5946
# already present and used: contextlib (:9), web (aiohttp, :18), get_session (:24), Dict/Any/Optional/Union (:11)
# PandasAgent stays a lazy import inside methods, as at agent.py:1933: `from ..bots.data import PandasAgent`
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk(SafeUploadMixin, BaseView):                     # :139
    @property
    def user_objects_handler(self) -> UserObjectsHandler:       # :162 — lazy; tests set self._user_objects_handler
    async def _check_pbac_agent_access(self, agent_id: str, action: str = "agent:chat") -> web.Response  # :173 (None = allowed)
    async def _setup_agent_tools(self, agent, data, request_session) -> Union[web.Response, None]:  # :1084 ← insert new methods above
    async def _post_with_agent(self, agent, data, attachments, qs, method_name, user_id,
                               user_session, request_session, is_user_bot) -> web.Response:  # :1750
        # :1768-1769
        if data.pop("tenant", None) is not None:
            self.logger.warning("Ignoring client-supplied 'tenant' for agent %s (FEAT-707)", agent_name)
        # :1933-1938
        from ..bots.data import PandasAgent
        if isinstance(agent, PandasAgent):
            user_dataset_manager = await self.user_objects_handler.configure_dataset_manager(
                request_session, agent, agent_name=agent.name
            )
        # :2033/:2047/:2068 — the remaining body is forwarded as **data to the agent method
    async def patch(self):                                      # :2266
        # :2301-2307 PBAC guard (agent:configure); :2309-2311 manager lookup; :2313-2316 body parse
        # :2318-2324 agent lookup; :2327 has_tool_config; :2328-2348 tool branch; :2348 return summary
    # inherited (navigator BaseView): self.error(reason, status=400) / self.json_response(dict, status=200)

# packages/ai-parrot-server/src/parrot/handlers/user_objects.py — from TASK-5948
class UnknownDatasetContextError(LookupError)
UserObjectsHandler.configure_dataset_manager(request_session, agent, agent_name=None, context=None) -> DatasetManager
UserObjectsHandler.get_active_dataset_context(request_session, agent_name) -> Optional[str]
UserObjectsHandler.set_active_dataset_context(request_session, agent_name, context) -> None
UserObjectsHandler.add_query_slugs(dataset_manager, query_slugs) -> tuple[list[str], list[str]]

# packages/ai-parrot/src/parrot/models/datasets.py — from TASK-5947
class DatasetContextRequest:  dataset_context: Optional[str]; query_slugs: list[ExtraQuerySlug]; clears_context (property)
```
Test fixture pattern (verified): `packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py:27-71` builds
`AgentTalk.__new__(AgentTalk)`, sets `handler._request = SimpleNamespace(...)`, stubs `_user_objects_handler`, and
calls `_post_with_agent(agent, data=..., attachments={}, qs={}, method_name=None, user_id=..., user_session=...,
request_session={}, is_user_bot=True)`. Those tests stub `_user_objects_handler` with ONLY
`configure_dataset_manager` — the POST path must not call any other handler method for an agent that declares
no contexts, or they break.

### Does NOT Exist
- ~~`AgentTalk._setup_dataset_context`~~, ~~`AgentTalk._resolve_dataset_context`~~ — created here
- ~~a `context` / `dataset_context` key read anywhere in `agent.py`~~ — none before this task; an unpopped key
  flows into the agent method through `**data`
- ~~`DatasetManager.list_dataframes()` as the catalog~~ — loaded entries only; use `list(dm._datasets)`
- ~~`self.request.match_info["dataset_context"]`~~ — the context is a body key (and a query parameter only on
  the dataset endpoints, TASK-5950)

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
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.patch",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._check_pbac_agent_access",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._setup_agent_tools",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler.configure_dataset_manager"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- PBAC: `agent:chat` only when the body has dataset keys (`dataset_context`, `query_slugs`) and no tool key
  (`tools`, `mcp_servers`, `tool_config`). Empty, unparseable, refresh, tool-only and mixed bodies keep
  `agent:configure`. The check still runs before the agent lookup and before any session write.
- `_setup_dataset_context` pops both dataset keys from `data` before validating, so the tool branch of a mixed
  body never sees them.
- Never echo client input in a 400: use `exc.errors(include_url=False, include_input=False, include_context=False)`.
- `_resolve_dataset_context` always pops `dataset_context`, for every agent type, before any early return.
- An unknown explicit context is a 404 decided BEFORE the request's `try:` block (`agent.py:1893`), because
  that block lets unexpected exceptions escape as 500.

### Gotchas
- `AgentTalk._filter_datasets_for_user` (`agent.py:367`) filters `list_dataframes()` — loaded entries only — so
  lazily registered datasets (context query slugs, and every lazy entry today) are not PBAC-filtered at turn
  start. Pre-existing; do not change it here; mention it in the Completion Note.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the imports — *why*: the new methods validate with `DatasetContextRequest` and the name pattern.
2. Add both private methods above `_setup_agent_tools` — *why*: same placement as the tool helper they mirror.
3. Rewrite the head of `patch()` (body first, then PBAC) — *why*: the action depends on the body (AC 10).
4. Add the dataset branch in place of the `has_tool_config` line and merge the summary — *why*: G2/G4 and a
   mixed body keeps both results.
5. Wire `_post_with_agent()` — *why*: G6, AC 6.
6. Update the `patch()` docstring (keys, PBAC rule); append tests; run ruff and the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY) — new methods
```python
# occurrences: 1 (verified: grep -c '^    async def _setup_agent_tools($' agent.py)
# BEFORE — insert above `    async def _setup_agent_tools(` (verified: agent.py:1084)
    async def _setup_dataset_context(
        self, agent: AbstractBot, data: Dict[str, Any], request_session: Any
    ) -> Union[web.Response, Dict[str, Any]]:
        """Dataset-context branch of PATCH (FEAT-949): activate a context and/or add query slugs.

        Returns the summary dict, or an error response: 400 invalid payload or not a PandasAgent,
        404 unknown context. Never logs slug descriptions or datasource values.
        """
        raw = {key: data.pop(key) for key in ("dataset_context", "query_slugs") if key in data}
        try:
            request_body = DatasetContextRequest(**raw)
        except ValidationError as exc:
            errors = exc.errors(include_url=False, include_input=False, include_context=False)
            return self.json_response({"error": "Invalid dataset context request", "detail": errors}, status=400)
        from ..bots.data import PandasAgent

        if not isinstance(agent, PandasAgent):
            return self.error(f"Agent '{agent.name}' has no DatasetManager; dataset contexts need a PandasAgent.", status=400)
        handler = self.user_objects_handler
        # FILL IN: context — None and clear the pointer when request_body.clears_context; else
        #   request_body.dataset_context or handler.get_active_dataset_context(request_session, agent.name);
        #   a pointer naming a context the agent no longer declares (getattr(agent._dataset_manager, "contexts",
        #   None) or {}) is cleared and treated as None — spec §2 Errors
        context: Optional[str] = None
        try:
            dataset_manager = await handler.configure_dataset_manager(
                request_session, agent, agent_name=agent.name, context=context
            )
        except UnknownDatasetContextError as exc:
            return self.error(str(exc), status=404)
        if request_body.dataset_context is not None:
            handler.set_active_dataset_context(request_session, agent.name, request_body.dataset_context)
        added, skipped = handler.add_query_slugs(dataset_manager, request_body.query_slugs)
        self.logger.info(
            "Dataset context '%s' active for agent '%s' (%d added slugs).", context, agent.name, len(added)
        )
        return {
            "agent": agent.name,
            "dataset_context": context,
            "datasets": list(dataset_manager._datasets),
            "added_query_slugs": added,
            "skipped_query_slugs": skipped,
            "message": "Dataset context saved to session.",
        }

    async def _resolve_dataset_context(
        self, agent: AbstractBot, data: Dict[str, Any], request_session: Any
    ) -> Optional[str]:
        """Pop ``dataset_context`` from a POST body and return this turn's dataset context (FEAT-949).

        Raises:
            ValueError: the body names a context that does not match CONTEXT_NAME_PATTERN.
            UnknownDatasetContextError: the body names a context the agent does not declare.
        """
        requested = data.pop("dataset_context", None)
        from ..bots.data import PandasAgent

        if not isinstance(agent, PandasAgent):
            return None
        declared = getattr(getattr(agent, "_dataset_manager", None), "contexts", None) or {}
        # FILL IN: requested not None → must be a str matching re.fullmatch(CONTEXT_NAME_PATTERN, …) else ValueError;
        #   not in declared → UnknownDatasetContextError; else return it.
        #   requested None and not declared → return None WITHOUT touching self.user_objects_handler (Contract note).
        #   else active = handler.get_active_dataset_context(request_session, agent.name); stale (not in declared) →
        #   handler.set_active_dataset_context(..., None), log at info, return None; else return active.
        return None
```

### `agent.py` (MODIFY) — head of `patch()`
```python
# occurrences: 1 (verified: grep -c '        # PBAC agent access guard — agent:configure action' agent.py)
# REPLACE agent.py:2301-2316 (from `# PBAC agent access guard — agent:configure action` through the
#   `data = {}` of the body parse) with:
        try:
            data = await self.request.json()
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        has_tool_config = any(key in data for key in ("tools", "mcp_servers", "tool_config"))
        has_dataset_context = any(key in data for key in ("dataset_context", "query_slugs"))

        # PBAC agent access guard — agent:chat for a dataset-context-only body (FEAT-949), agent:configure otherwise
        pbac_denied = await self._check_pbac_agent_access(
            agent_id=agent_name,
            action="agent:chat" if has_dataset_context and not has_tool_config else "agent:configure",
        )
        if pbac_denied is not None:
            return pbac_denied

        manager: BotManager = self.request.app.get("bot_manager")
        if not manager:
            return self.json_response({"error": "BotManager is not installed."}, status=500)
```

### `agent.py` (MODIFY) — dataset branch and merged summary
```python
# occurrences: 1 (verified: grep -c 'has_tool_config = any(key in data for key in ("tools", "mcp_servers", "tool_config"))' agent.py)
# REPLACE the line `        has_tool_config = any(...)` at agent.py:2327 (now computed above) with:
        # --- Dataset context branch (FEAT-949) ---
        dataset_summary: Optional[Dict[str, Any]] = None
        if has_dataset_context:
            request_session = None
            with contextlib.suppress(AttributeError):
                request_session = self.request.session or await get_session(self.request)
            dataset_result = await self._setup_dataset_context(agent, data, request_session)
            if isinstance(dataset_result, web.Response):
                return dataset_result
            dataset_summary = dataset_result
            if not has_tool_config:
                return self.json_response(dataset_summary, status=200)
```
```python
# occurrences: 1 (verified: grep -c '            return self.json_response(summary, status=200)' agent.py)
# BEFORE — insert above `            return self.json_response(summary, status=200)` (verified: agent.py:2348)
            if dataset_summary is not None:
                summary.update({k: v for k, v in dataset_summary.items() if k not in ("agent", "message")})
```

### `agent.py` (MODIFY) — POST
```python
# occurrences: 1 (verified: grep -c 'Ignoring client-supplied .tenant. for agent %s (FEAT-707)' agent.py)
# AFTER — insert below `            self.logger.warning("Ignoring client-supplied 'tenant' for agent %s (FEAT-707)", agent_name)` (agent.py:1769)
        try:
            dataset_context = await self._resolve_dataset_context(agent, data, request_session)
        except UnknownDatasetContextError as exc:
            return self.error(str(exc), status=404)
        except ValueError as exc:
            return self.error(str(exc), status=400)
```
```python
# occurrences: 1 (verified: grep -c '                    request_session, agent, agent_name=agent.name$' agent.py)
# CHANGE agent.py:1937 to:
                    request_session, agent, agent_name=agent.name, context=dataset_context
```
**Why this shape**: signatures fixed by spec §3 M4; the early 404 mapping keeps an unknown context out of the
request's `try:` block, where it would surface as a 500.

### `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` (MODIFY)
```python
# APPEND (file created by TASK-5948). Add imports: json, logging, MagicMock, pandas as pd,
#   from parrot.bots.data import PandasAgent; from parrot.handlers.agent import AgentTalk; import parrot.handlers.agent as agent_module


def _pandas_agent() -> PandasAgent:
    """Offline PandasAgent (pattern: tests/test_agenttalk_dataset_router.py:42) carrying CONTEXTS."""
    agent = PandasAgent(name="sales_agent", df=pd.DataFrame({"value": [1, 2]}), generate_eda=False)
    agent._dataset_manager.contexts = dict(CONTEXTS)
    return agent


def _patch_talk(agent, body, session: dict, *, pbac=None) -> AgentTalk:
    """AgentTalk wired for patch(): match_info, json body, bot manager, session, PBAC stub."""
    # FILL IN: AgentTalk.__new__(AgentTalk); logger MagicMock; _request = SimpleNamespace(match_info={"agent_id":
    #   agent.name}, json=AsyncMock(return_value=body), app={"bot_manager": SimpleNamespace(get_bot=AsyncMock(
    #   return_value=agent))}, session=session); _check_pbac_agent_access = AsyncMock(return_value=pbac);
    #   _user_objects_handler = UserObjectsHandler()
    raise NotImplementedError


# FILL IN — one test per row of spec §4 Integration Tests for M4:
#   test_patch_activates_context, test_patch_context_with_extra_slugs, test_patch_switch_context_keeps_each_catalog,
#   test_patch_clear_context, test_patch_unknown_context_404, test_patch_non_pandas_agent_400,
#   test_patch_invalid_payload_400, test_patch_tools_only_unchanged (patch _setup_dataset_context as AsyncMock and
#   assert not awaited), test_patch_pbac_action_by_body (assert the action passed to _check_pbac_agent_access; a
#   denied check leaves the session dict empty), test_post_uses_active_context, test_post_explicit_context_wins
#   (capture agent.ask kwargs: "dataset_context" not among them), test_post_stale_pointer_falls_back.
#   POST tests: build the handler like tests/test_agenttalk_dataset_router.py:_new_talk, set
#   handler._user_objects_handler = UserObjectsHandler() and replace only its configure_dataset_manager with
#   AsyncMock(return_value=None); assert the awaited `context=` value. Read responses with json.loads(resp.text).
```

### FILL IN checklist
- [ ] `_setup_dataset_context` — context resolution incl. clear and stale pointer
- [ ] `_resolve_dataset_context` — validation, 404/400 cases, no handler call for agents without contexts
- [ ] `_patch_talk` helper and the twelve tests — AC 2, AC 4, AC 5, AC 6, AC 7, AC 9, AC 10

---

## Acceptance Criteria

- [ ] AC 2: `PATCH {"dataset_context": "verizon"}` → 200 with the context's dataset names; the next `POST`
      without the key binds that catalog.
- [ ] AC 4 (HTTP part): extra slugs added, nothing overwritten; invalid payload → 400.
- [ ] AC 5: switching contexts keeps each catalog, including its extra slugs.
- [ ] AC 6: a `POST` with `dataset_context` uses it and the key never reaches the agent method.
- [ ] AC 7: unknown context → 404; non-`PandasAgent` → 400 on `PATCH`.
- [ ] AC 9: tool-only / empty `PATCH` bodies behave as before.
- [ ] AC 10: dataset-only body → `agent:chat`; every other body → `agent:configure`.
- [ ] Existing `tests/test_agenttalk_dataset_router.py` passes unchanged; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`
- `pytest packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py -q`

---

## Test Specification

Spec §4 Integration Tests rows for M4 plus `test_patch_pbac_action_by_body` (listed in the FILL IN block above).

---

## Agent Instructions

1. Work in the feature worktree; TASK-5947 and TASK-5948 must be `done`.
2. Verify the Codebase Contract (line numbers drift in this 3.5k-line file — re-grep every anchor).
3. Mark the task `in-progress`; implement from the blueprint; complete every `FILL IN`.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.
5. Commit only the listed files; close with `scripts/sdd/close_task.sh` from the worktree; fill in the Completion Note
   (include the PBAC-filtering gotcha).

---

## Completion Note


- Task: TASK-5949
- Feature: agenttalk-dataset-context-profiles
- Implementation SHA: 081cea2439f18793f0a8f520c3e12aedee1894e8
- Closed at (UTC): 2026-12-03T18:43:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| known_gap | Pre-existing and unchanged: AgentTalk._filter_datasets_for_user filters list_dataframes() (loaded entries only), so lazily registered datasets, including context query slugs, are not PBAC-filtered at turn start |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 616.9s · Tokens: n/a |
