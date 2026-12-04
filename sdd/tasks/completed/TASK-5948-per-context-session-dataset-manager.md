# TASK-5948: Per-context session DatasetManager in UserObjectsHandler

**Feature**: FEAT-949 — Dataset context profiles for AgentTalk
**Spec**: `sdd/specs/agenttalk-dataset-context-profiles.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5946, TASK-5947
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3. Every context gets its own `DatasetManager` in the user session, built once from the
agent's profile and never mixed with the agent's base catalog (G3, G5). A session pointer remembers the
last activated context (G6). Extra client slugs are added to a catalog without overwriting (G4). The HTTP
layers (TASK-5949, TASK-5950) only call what this task adds.

---

## Scope

**Ladder**: R7 · reuses `UserObjectsHandler.configure_dataset_manager` (`user_objects.py:283`),
`DatasetManager.add_query` (`tool.py:1686`), `DatasetManager.replay_datasources` (`tool.py:2373`),
`DatasetManager.get_dataset_entry` (`tool.py:2644`) · est. 110 LOC

- Add `UnknownDatasetContextError(LookupError)`.
- Add `get_dataset_session_key`, `get_active_dataset_context`, `set_active_dataset_context`,
  `add_query_slugs`, and the private helpers `_configure_context_dataset_manager` and
  `_register_context_datasources`.
- Add the `context` keyword to `configure_dataset_manager`; `context=None` keeps today's behaviour exactly.
- Create `test_dataset_context_profiles.py` with the M3 unit tests.

**NOT in scope**: HTTP handlers (TASK-5949, TASK-5950); rebuilding a stored context catalog after the
agent config changes (spec Non-Goal); PBAC filtering (unchanged, runs in AgentTalk).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | exception, keys, pointer, context build, extra slugs |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | CREATE | M3 unit tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: use these exact imports and signatures. Verify anything else before using it.

### Verified Imports
```python
# already in user_objects.py
from typing import Dict, Any, List, Optional, Union, TYPE_CHECKING  # :10 — add Sequence
from pydantic import ValidationError                                  # :11 — extend to: BaseModel, TypeAdapter, ValidationError
from ..tools.dataset_manager import DatasetEntry, DatasetManager      # :14
from ..tools.dataset_manager.sources import request_scoped_copy       # :15 ← anchor for the new import below
# new
from ..tools.dataset_manager.config import DatasourceSpec             # config.py:115
# under the existing `if TYPE_CHECKING:` block (:22-23)
from ..models.datasets import ExtraQuerySlug                          # created by TASK-5947
```
`TypeAdapter` is already used the same way in `tool.py:23` / `tool.py:2385`.

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/user_objects.py
class UserObjectsHandler:                                     # :26
    self.logger                                               # :52
    def get_session_key(self, agent_name: str, manager_type: str) -> str:  # :54 → "{agent_name}_{manager_type}" ("" / None → no prefix)
    async def configure_dataset_manager(
        self, request_session: Any, agent: "PandasAgent", agent_name: str = None
    ) -> DatasetManager:                                      # :283
        # :307-310  session_key = self.get_session_key(agent_name or getattr(agent, 'name', None), "dataset_manager")
        # :312-320  return an existing session DatasetManager
        # :322-328  user_dm = DatasetManager(df_prefix=getattr(agent_dm, 'df_prefix', 'df') if agent_dm else 'df',
        #               generate_guide=getattr(agent_dm, 'generate_guide', False) if agent_dm else False,
        #               auto_detect_types=getattr(agent_dm, 'auto_detect_types', True) if agent_dm else True)
        # :336-369  copy the agent's entries; :372-374 store in session; :377 return user_dm

# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager:
    contexts: Dict[str, List[Any]]                            # set by TASK-5946 (ctor keyword)
    def add_query(self, name: str, query_slug: str, description: Optional[str] = None,
                  metadata: Optional[Dict[str, Any]] = None, is_active: bool = True,
                  permanent_filter: Optional[Dict[str, Any]] = None, ...) -> str:  # :1686 — lazy, no fetch
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:   # :2373 — returns registered names
    def get_dataset_entry(self, name: str) -> Optional[DatasetEntry]:              # :2644 — resolves aliases
    self._datasets: Dict[str, DatasetEntry]                   # :761 — catalog incl. unloaded entries

# packages/ai-parrot/src/parrot/tools/dataset_manager/config.py — descriptor fields used here
class QuerySlugDatasource:  kind="query_slug"; name; slug; description; metadata; is_active; permanent_filter
```
`navigator_session.data.SessionData` is a `MutableMapping` (verified): `get`, `[key] = value` and
`pop(key, None)` work; tests pass a plain `dict`.

### Does NOT Exist
- ~~`UnknownDatasetContextError`~~, ~~`get_dataset_session_key`~~, ~~`get_active_dataset_context`~~,
  ~~`set_active_dataset_context`~~, ~~`add_query_slugs`~~ — created here
- ~~`DatasetManager.replace_datasets()` / `clear()` / `set_context()`~~ — no bulk API; a context gets a fresh instance
- ~~lazy query slugs via `replay_datasources`~~ — it calls `add_dataset(query_slug=...)`, which EXECUTES the
  query (verified 2026-12-03); use `add_query` for `query_slug` descriptors
- ~~`list_dataframes()` as the catalog~~ — it lists only LOADED entries (`tool.py:2649-2672`); lazily
  registered slugs are absent from it. Read names from `_datasets`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/user_objects.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler.get_session_key",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler.configure_dataset_manager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_query",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.replay_datasources",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_dataset_entry"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Session keys: default `{agent}_dataset_manager` (unchanged), context `{agent}_dataset_manager:{context}`,
  pointer `{agent}_dataset_context`. All built from `get_session_key`.
- The profile is read from the agent's own DatasetManager: `getattr(agent, "_dataset_manager", None)`.
  This is called before AgentTalk binds a session scope, so the property returns the agent's own one.
- The context catalog never contains the agent's base entries (G3) — do not reuse lines 336-369.
- A failing descriptor is logged by name and exception type only (never its values: it may carry a DSN)
  and skipped.
- `add_query_slugs` never overwrites: a name already in the catalog (`get_dataset_entry(name) is not None`)
  is reported as skipped.

---

## Implementation Blueprint

### Steps (in order)
1. Extend imports — *why*: `TypeAdapter`/`BaseModel` validate descriptors; `DatasourceSpec` is the union.
2. Add `UnknownDatasetContextError` above the class — *why*: the HTTP layers map it to 404.
3. Add the key/pointer helpers after `get_session_key` — *why*: one place builds every session key.
4. Add the `context` keyword and the early branch in `configure_dataset_manager` — *why*: `context=None`
   must stay byte-for-byte the current path (AC 3).
5. Add `_configure_context_dataset_manager`, `_register_context_datasources`, `add_query_slugs` at the end of
   the class.
6. Write the tests; run ruff and the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` (MODIFY) — imports and exception
```python
# occurrences: 1 (verified: grep -c 'from ..tools.dataset_manager.sources import request_scoped_copy' user_objects.py)
# AFTER — insert below `from ..tools.dataset_manager.sources import request_scoped_copy` (verified: user_objects.py:15)
from ..tools.dataset_manager.config import DatasourceSpec
```
Change `:10` to add `Sequence`, `:11` to `from pydantic import BaseModel, TypeAdapter, ValidationError`, and add
`from ..models.datasets import ExtraQuerySlug` inside the existing `if TYPE_CHECKING:` block.
```python
# occurrences: 1 (verified: grep -c '^class UserObjectsHandler:' user_objects.py)
# BEFORE — insert above `class UserObjectsHandler:` (verified: user_objects.py:26)
class UnknownDatasetContextError(LookupError):
    """The agent declares no dataset context with the requested name (FEAT-949)."""


```

### `user_objects.py` (MODIFY) — keys and pointer
```python
# occurrences: 1 (verified: grep -c '    def get_session_key(self, agent_name: str, manager_type: str) -> str:' user_objects.py)
# AFTER — insert after the body of `get_session_key` (ends `return f"{prefix}{manager_type}"`, user_objects.py:66)
    def get_dataset_session_key(self, agent_name: str, context: Optional[str] = None) -> str:
        """Session key of a DatasetManager: the default one, or ``{default}:{context}`` for a dataset context."""
        key = self.get_session_key(agent_name, "dataset_manager")
        return f"{key}:{context}" if context else key

    def get_active_dataset_context(self, request_session: Any, agent_name: str) -> Optional[str]:
        """The session's last activated dataset context for this agent, or None."""
        if request_session is None:
            return None
        value = request_session.get(self.get_session_key(agent_name, "dataset_context"))
        return value if isinstance(value, str) and value else None

    def set_active_dataset_context(self, request_session: Any, agent_name: str, context: Optional[str]) -> None:
        """Store the active dataset context under ``{agent_name}_dataset_context``; None removes it."""
        if request_session is None:
            return
        key = self.get_session_key(agent_name, "dataset_context")
        if context is None:
            request_session.pop(key, None)
        else:
            request_session[key] = context
```

### `user_objects.py` (MODIFY) — `configure_dataset_manager`
```python
# occurrences: 1 (verified: grep -c '    async def configure_dataset_manager(' user_objects.py)
# CHANGE the signature at user_objects.py:283-288 to:
    async def configure_dataset_manager(
        self,
        request_session: Any,
        agent: "PandasAgent",
        agent_name: str = None,
        context: Optional[str] = None,
    ) -> DatasetManager:
```
```python
# occurrences: 2 for `session_key = self.get_session_key(` — disambiguate with the next line:
# BEFORE — insert above
#         session_key = self.get_session_key(
#             agent_name or getattr(agent, 'name', None),
#             "dataset_manager"
# (verified: user_objects.py:307-309)
        if context is not None:
            return await self._configure_context_dataset_manager(request_session, agent, agent_name, context)
```
Add to the docstring: `context`: a dataset context name — builds or returns that context's DatasetManager;
`Raises: UnknownDatasetContextError` when the agent's own DatasetManager does not declare it.

### `user_objects.py` (MODIFY) — new methods at the end of the class
```python
# occurrences: 1 (verified: grep -c '        return user_dm' user_objects.py)
# AFTER — append below `        return user_dm` (verified: user_objects.py:377, end of file)

    async def _configure_context_dataset_manager(
        self, request_session: Any, agent: "PandasAgent", agent_name: Optional[str], context: str
    ) -> DatasetManager:
        """Return the session DatasetManager of ``context``, building it once from the agent's profile.

        Raises:
            UnknownDatasetContextError: the agent's own DatasetManager declares no such context.
        """
        name = agent_name or getattr(agent, "name", None)
        agent_dm = getattr(agent, "_dataset_manager", None)
        profiles = getattr(agent_dm, "contexts", None) or {}
        if context not in profiles:
            raise UnknownDatasetContextError(f"Agent '{name}' declares no dataset context '{context}'.")
        session_key = self.get_dataset_session_key(name, context)
        if request_session is not None:
            existing = request_session.get(session_key)
            if isinstance(existing, DatasetManager):
                return existing
        user_dm = DatasetManager(
            df_prefix=getattr(agent_dm, "df_prefix", "df") if agent_dm else "df",
            generate_guide=getattr(agent_dm, "generate_guide", False) if agent_dm else False,
            auto_detect_types=getattr(agent_dm, "auto_detect_types", True) if agent_dm else True,
        )
        registered = await self._register_context_datasources(user_dm, profiles[context], context)
        self.logger.debug("Built DatasetManager for context '%s' (%d datasets): %s", context, len(registered), session_key)
        if request_session is not None:
            request_session[session_key] = user_dm
        return user_dm

    async def _register_context_datasources(
        self, dataset_manager: DatasetManager, profile: Sequence[Any], context: str
    ) -> List[str]:
        """Register a context profile: query slugs lazily via add_query, other kinds via replay_datasources."""
        adapter = TypeAdapter(DatasourceSpec)
        registered: List[str] = []
        for raw in profile:
            # FILL IN: ds = raw if isinstance(raw, BaseModel) else adapter.validate_python(raw);
            #   kind "query_slug" → dataset_manager.add_query(ds.name, ds.slug, description=ds.description,
            #   metadata=ds.metadata, is_active=ds.is_active, permanent_filter=ds.permanent_filter), append ds.name;
            #   any other kind → registered.extend(await dataset_manager.replay_datasources([ds]));
            #   on any Exception: self.logger.warning("Dataset context '%s': skipped '%s' (%s)", context, <name>,
            #   type(exc).__name__) and continue — never log the descriptor's values (Key Constraints)
            pass
        return registered

    def add_query_slugs(
        self, dataset_manager: DatasetManager, query_slugs: Sequence["ExtraQuerySlug"]
    ) -> tuple[List[str], List[str]]:
        """Add client query slugs without overwriting; returns (added dataset names, skipped dataset names)."""
        added: List[str] = []
        skipped: List[str] = []
        for item in query_slugs:
            name = item.dataset_name
            if dataset_manager.get_dataset_entry(name) is not None:
                skipped.append(name)
                continue
            dataset_manager.add_query(name, item.slug, description=item.description)
            added.append(name)
        return added, skipped
```
**Why this shape**: interface fixed by spec §3 M3; lazy `add_query` for query slugs is spec v0.4 (an eager
`replay_datasources` would run every dashboard query inside the activation request).

### `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` (CREATE)
```python
"""FEAT-949 — dataset context profiles: session DatasetManagers, AgentTalk and dataset endpoints."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from parrot.handlers.user_objects import UnknownDatasetContextError, UserObjectsHandler
from parrot.models.datasets import ExtraQuerySlug
from parrot.tools.dataset_manager import DatasetManager

CONTEXTS = {
    "verizon": [{"kind": "query_slug", "name": "vz_sales", "slug": "vz_sales_daily"}],
    "pokemon": [{"kind": "query_slug", "name": "pk_sales", "slug": "pk_sales_daily"}],
}


def _agent(name: str = "sales_agent") -> SimpleNamespace:
    """Agent stand-in: a name and its own DatasetManager with one base dataset and the contexts."""
    dm = DatasetManager(generate_guide=False, contexts=CONTEXTS)
    dm.add_query("base_orders", "orders_daily")
    return SimpleNamespace(name=name, _dataset_manager=dm)


@pytest.mark.asyncio
async def test_context_dm_built_from_profile_only() -> None:
    # FILL IN: configure_dataset_manager({}, agent, agent.name, context="verizon") → set(dm._datasets) ==
    #   {"vz_sales"}; "base_orders" absent; nothing fetched (entry not loaded) — AC 3
    ...


@pytest.mark.asyncio
async def test_context_dm_reused_from_session() -> None:
    # FILL IN: second call returns the same object; patch DatasetManager.add_query to count calls → not re-run
    ...


@pytest.mark.asyncio
async def test_contexts_isolated_per_key() -> None:
    # FILL IN: verizon and pokemon objects differ; keys "sales_agent_dataset_manager:verizon" / ":pokemon";
    #   default key "sales_agent_dataset_manager" untouched — G5
    ...


@pytest.mark.asyncio
async def test_unknown_context_raises() -> None:
    # FILL IN: pytest.raises(UnknownDatasetContextError) for context="nope"
    ...


@pytest.mark.asyncio
async def test_non_slug_descriptor_goes_through_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    # FILL IN: a "table" descriptor in a context; patch DatasetManager.replay_datasources with
    #   AsyncMock(return_value=["t"]); assert it was awaited with one validated model
    ...


def test_add_query_slugs_skips_existing() -> None:
    # FILL IN: dm with "vz_sales"; add [ExtraQuerySlug(slug="vz_sales"), ExtraQuerySlug(slug="vz.extra")]
    #   → (["vz_extra"], ["vz_sales"]) — AC 4
    ...


def test_active_context_pointer_roundtrip() -> None:
    # FILL IN: set → get returns it; set None → key removed; get on None session → None
    ...
```

### FILL IN checklist
- [ ] `_register_context_datasources` loop body — lazy query slugs, replay for the rest, tolerant logging
- [ ] seven test bodies — AC 3, AC 4, AC 5 (session part)

---

## Acceptance Criteria

- [ ] AC 3 (session part): a context DatasetManager holds only its profile's datasets; `context=None`
      behaves exactly as before.
- [ ] AC 5 (session part): two contexts use different instances under different keys; a stored instance is
      returned unchanged on the next call.
- [ ] Unknown context raises `UnknownDatasetContextError`; extra slugs never overwrite.
- [ ] Existing `test_user_objects_handler.py` still passes; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`
- `pytest packages/ai-parrot/tests/handlers/test_user_objects_handler.py -q`

---

## Test Specification

Spec §4 Unit Tests, Module M3 (`test_context_dm_built_from_profile_only`, `test_context_dm_reused_from_session`,
`test_contexts_isolated_per_key`, `test_unknown_context_raises`, `test_add_query_slugs_skips_existing`,
`test_active_context_pointer_roundtrip`) plus `test_non_slug_descriptor_goes_through_replay` for the
non-query-slug branch. Bodies in the blueprint above.

---

## Agent Instructions

1. Work in the feature worktree; TASK-5946 and TASK-5947 must be `done`.
2. Verify the Codebase Contract before writing code.
3. Mark the task `in-progress`; implement from the blueprint; complete every `FILL IN`.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`.
5. Commit only the listed files; close with `scripts/sdd/close_task.sh` from the worktree; fill in the Completion Note.

---

## Completion Note


- Task: TASK-5948
- Feature: agenttalk-dataset-context-profiles
- Implementation SHA: 28af74364611a413613ae13a62f3dcaf63b53cbc
- Closed at (UTC): 2026-12-03T18:30:36+00:00
- Fix commits: 28af74364611a413613ae13a62f3dcaf63b53cbc

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_feedback | coder-feedback:443774ba5d48e4374e020bb2 — dict descriptor name was lost in the skip warning; fixed in 28af74364611, verified by test_invalid_dict_descriptor_is_skipped_and_logged_by_name (merge tier 8 passed) |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 296.7s · Tokens: n/a |
