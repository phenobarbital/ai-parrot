# TASK-5958: Request-scoped user-memory toolkit

**Feature**: FEAT-942 — Evolving user memory — confirmation, prospective intentions, deterministic gate and Schema Ledger
**Spec**: `sdd/specs/memory-overlay.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-5954, TASK-5955, TASK-5956, TASK-5957
**Assigned-to**: unassigned

---

## Context

Module 6 of the spec (§3 "Module 6: Agent-facing toolkit", Phase 1). It adds synchronous,
request-scoped tools, so the user can confirm or reject an inferred fact in the same turn (G1). It also
lets the agent create, list, reschedule, complete and cancel intentions (G2). Scope comes only from
`current_memory_scope()`. `AgentMemoryToolkit` is not used, because its scope is a static namespace
(§8 R6). `AgentMemoryMixin._register_memory_tools` registers the toolkit next to
`EpisodicMemoryToolkit`.

**Planned deviation (decomposition):** the spec skeleton gives `UserMemoryToolkit.__init__` a
`schemas: SchemaStore | None` keyword. `SchemaStore` is a Phase 3 symbol (M11) that does not exist
yet, so this task omits that keyword, the schema tools and the `enable_user_schemas` registration
condition. M13 (Phase 3) adds them to the same two files.

---

## Scope

**Ladder**: R7 · reuses `AbstractToolkit` `tools/toolkit.py:225`; `current_memory_scope` `agent_memory/runtime.py:29`; `EpisodicMemoryToolkit` pattern `episodic/tools.py:22`; `_register_memory_tools` `agent_memory/mixin.py:202` · est. ~170 LOC

- Create `memory/user/tools.py` with `UserMemoryToolkit` and its eight tools.
- In `_register_memory_tools`: keep `EpisodicMemoryToolkit` registered only when `manager.episodic`
  exists. Register `UserMemoryToolkit` when `manager.user_memory_store` exists and
  `enable_user_memory_tools` or `enable_intentions` is set. Keep both toolkits' names in `_memory_tool_names`.
- Tests: `tests/memory/user/test_tools.py` (new) and `test_intention_round_trip` in `tests/memory/unified/test_manager.py`.

**NOT in scope**: schema tools and the `schemas` keyword (Phase 3, M13), any change to
`ReminderToolkit` (spec Non-Goals), and operator-side commands on `AgentMemoryToolkit`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/user/tools.py` | CREATE | `UserMemoryToolkit` |
| `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py` | MODIFY | Register the toolkit |
| `packages/ai-parrot/tests/memory/user/test_tools.py` | CREATE | AC13, retry, exclusion |
| `packages/ai-parrot/tests/memory/unified/test_manager.py` | MODIFY | `test_intention_round_trip` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.toolkit import AbstractToolkit                          # used at memory/episodic/tools.py:13
from parrot.memory.agent_memory.runtime import current_memory_scope       # memory/agent_memory/runtime.py:29
from parrot.memory.agent_memory.models import MemoryRequestScope          # memory/agent_memory/models.py:89
from parrot.memory.user.models import UserKnowledgeCommand                # memory/user/models.py:186
from parrot.memory.user.store import UserMemoryStore                      # memory/user/store.py:118
from parrot.memory.user.intentions import IntentionStore                  # created by TASK-5955
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/toolkit.py
class AbstractToolkit(ServerManagedToolkit, ABC):   # line 225
    exclude_tools: tuple[str, ...] = ()             # line 262 — method names skipped by get_tools (applied at 598)
    tool_prefix: str | None = None                  # line 276
    def __init__(self, **kwargs)                    # line 357
    def get_tools(...)                              # line 522

# packages/ai-parrot/src/parrot/memory/episodic/tools.py:22-46 — constructor pattern (store attrs, then super().__init__(**kwargs))

# packages/ai-parrot/src/parrot/memory/agent_memory/runtime.py
def current_memory_scope() -> MemoryRequestScope | None    # line 29

# packages/ai-parrot/src/parrot/memory/user/store.py
    async def list(self, *, scope, limit: int = 100) -> list[UserKnowledge]     # line 384 — all statuses
    async def resolve_pending(self, command, *, scope) -> UserMemoryReceipt     # created by TASK-5954

# packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py
    _memory_tool_names: tuple[str, ...] = ()                                    # line 39
    def _register_memory_tools(self, manager: UnifiedMemoryManager) -> None:    # line 202
        if self._memory_tool_names or tool_manager is None or getattr(manager, "episodic", None) is None:   # line 205 (anchor)
        from parrot.memory.episodic.tools import EpisodicMemoryToolkit          # line 207
        self._memory_tool_names = tuple(names)                                  # line 214

# packages/ai-parrot/src/parrot/memory/unified/manager.py
    self.intentions: IntentionStore | None                 # created by TASK-5957
    self.user_memory_store / self.config                   # lines 132, 129
```

### Does NOT Exist
- ~~`class UserMemoryToolkit`, `memory/user/tools.py`~~: `grep -rn "class UserMemoryToolkit" memory/` → 0.
- ~~`SchemaStore`~~: Phase 3. Do not import or reference it.
- ~~`AgentMemoryToolkit` request scope~~: its scope is the configured namespace (`memory/agent_memory/toolkit.py:247`).
- ~~identity arguments on any tool~~: tools never accept `user_id`/`tenant_id`/`agent_id` (AC13).
- ~~a notification on `create_intention`~~: it does not push; `ReminderToolkit` does (spec Non-Goals).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/user/tools.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/user/test_tools.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/memory/unified/test_manager.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/runtime.py#current_memory_scope",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py#AgentMemoryMixin._register_memory_tools",
    "sym:packages/ai-parrot/src/parrot/memory/user/store.py#UserMemoryStore.list",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/tools.py#EpisodicMemoryToolkit"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_scope()` (private): `current_memory_scope()`. It raises `ValueError` when the scope is `None` or `user_id is None`. Every tool calls it first (AC13).
- `event_id = f"um:{scope.turn_id}:{sha256(tool_name|json(args, sort_keys)).hexdigest()[:16]}"`, so the same call in the same turn is a `duplicate`.
- `due_at` strings: `datetime.fromisoformat(value)`; reject a value without a UTC offset with `ValueError`. `now = datetime.now(timezone.utc)`.
- Tool results are plain dicts: receipts as `model_dump(mode="json")`, and intentions as `{"intention_id", "revision", "statement", "due_at", "due": bool}`. Pending memories are `{"knowledge_id", "revision", "kind", "value"}`.
- Exclusion: the constructor computes `self.exclude_tools` before `super().__init__`. The intention tools are excluded when `intentions is None`. `list_pending_memories`/`confirm_memory`/`reject_memory` are excluded when `include_confirmation=False`. That is a private keyword (default `True`) the mixin sets from `enable_user_memory_tools`. It is passed through `**kwargs`, so the public signature stays as the skeleton.
- The docstring of every tool is the LLM-facing description: copy the spec's one-liners and state the boundary with `ReminderToolkit` on `create_intention`.
- The mixin's early `return` must no longer require `manager.episodic`. Register each toolkit under its own condition. Re-registration stays guarded by `self._memory_tool_names`.

---

## Implementation Blueprint

### Steps (in order)
1. Create `tools.py` with the class, the constructor, the private `_scope`/`_event_id`/`_parse_due` helpers and the eight tools. *Why*: G1, G2, AC13.
2. Rewrite `_register_memory_tools` so episodic and user toolkits register independently. *Why*: a user-memory-only agent has no episodic store.
3. Write the tests. *Why*: AC13, retry idempotency, exclusion, round trip.

### `packages/ai-parrot/src/parrot/memory/user/tools.py` (CREATE)
```python
"""Request-scoped user-memory tools (FEAT-942 M6): confirmation and prospective intentions."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.agent_memory.runtime import current_memory_scope
from parrot.memory.user.intentions import IntentionStore
from parrot.memory.user.models import UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore
from parrot.tools.toolkit import AbstractToolkit

_CONFIRMATION_TOOLS = ("list_pending_memories", "confirm_memory", "reject_memory")
_INTENTION_TOOLS = ("create_intention", "list_intentions", "reschedule_intention", "complete_intention", "cancel_intention")


class UserMemoryToolkit(AbstractToolkit):
    """Request-scoped user-memory tools. Scope comes only from ``current_memory_scope()``.

    Every tool fails closed with ``ValueError`` when no scope is bound or it has no user_id.
    Mutating tools mint ``event_id = "um:<turn_id>:<sha256(tool|args)[:16]>"`` so a retried
    call in the same turn is a duplicate. Tool arguments never carry identity.
    """

    tool_prefix: str = "um"

    def __init__(self, store: UserMemoryStore, *, intentions: IntentionStore | None = None, **kwargs: Any) -> None:
        """Exclude (``exclude_tools``) the tools of a capability whose store is None."""
        include_confirmation = bool(kwargs.pop("include_confirmation", True))
        self._store = store
        self._intentions = intentions
        excluded: tuple[str, ...] = () if include_confirmation else _CONFIRMATION_TOOLS
        if intentions is None:
            excluded += _INTENTION_TOOLS
        self.exclude_tools = (*type(self).exclude_tools, *excluded)
        self.logger = logging.getLogger(__name__)
        super().__init__(**kwargs)

    @staticmethod
    def _scope() -> MemoryRequestScope:
        """Return the bound request scope or fail closed."""
        scope = current_memory_scope()
        if scope is None or scope.user_id is None:
            raise ValueError("user memory tools require a bound request scope with a user")
        return scope

    @staticmethod
    def _event_id(scope: MemoryRequestScope, tool: str, args: dict[str, Any]) -> str:
        """Retry-stable event id for one tool call in one turn."""
        material = f"{tool}|{json.dumps(args, sort_keys=True, default=str)}"
        return f"um:{scope.turn_id}:{hashlib.sha256(material.encode('utf-8')).hexdigest()[:16]}"

    @staticmethod
    def _parse_due(value: str) -> datetime:
        """Parse ISO-8601 with a UTC offset; reject naive values."""
        # FILL IN: datetime.fromisoformat; ValueError when utcoffset() is None — bounded by AC5

    async def list_pending_memories(self, limit: int = 20) -> list[dict[str, Any]]:
        """List facts inferred about the user that await their confirmation (id, revision, kind, value)."""
        # FILL IN: store.list(scope=..., limit=100) filtered to status == "pending", first `limit`

    async def confirm_memory(self, knowledge_id: str, expected_revision: int) -> dict[str, Any]:
        """Confirm a pending inferred fact. Call only after the user explicitly agreed in this conversation."""
        # FILL IN: UserKnowledgeCommand(operation="confirm", ...) -> store.resolve_pending — bounded by AC2

    async def reject_memory(self, knowledge_id: str, expected_revision: int) -> dict[str, Any]:
        """Discard a pending inferred fact the user said is wrong; it will not be proposed again."""
        # FILL IN: operation="reject" — bounded by AC3

    async def create_intention(self, statement: str, due_at: str) -> dict[str, Any]:
        """Remember something the user intends to do, to bring it up in a later conversation when it is due.

        This does not send a notification. ``due_at`` must be an ISO-8601 datetime with a UTC
        offset (for example 2026-12-04T09:00:00+01:00); resolve relative dates yourself.
        """
        # FILL IN — bounded by AC5

    async def list_intentions(self) -> list[dict[str, Any]]:
        """List the user's open intentions with id, revision, due time and whether each is due."""
        # FILL IN

    async def reschedule_intention(self, intention_id: str, expected_revision: int, due_at: str) -> dict[str, Any]:
        """Move an open intention to a new ISO-8601 datetime with a UTC offset."""
        # FILL IN

    async def complete_intention(self, intention_id: str, expected_revision: int) -> dict[str, Any]:
        """Mark an intention as done once the user confirms it; it stops being brought up."""
        # FILL IN — bounded by AC7

    async def cancel_intention(self, intention_id: str) -> dict[str, Any]:
        """Cancel and erase an open intention at the user's request."""
        # FILL IN — bounded by AC7
```
**Why this shape**: the tool names, arguments and one-line descriptions are fixed by spec §3 M6.
The helpers are private and static, so `get_tools` never exposes them: `AbstractToolkit` skips
underscore names. The capability switch uses the toolkit's own `exclude_tools` mechanism instead of
conditional method definitions.

### `packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'if self._memory_tool_names or tool_manager is None or getattr(manager, "episodic", None) is None:' memory/agent_memory/mixin.py)
# REPLACE the body of _register_memory_tools (lines 203-214; anchor at 205)
        """Register the agent-facing memory tools once: episodic when a store exists, user-memory when enabled."""
        tool_manager = getattr(self, "tool_manager", None)
        if self._memory_tool_names or tool_manager is None:
            return
        toolkits: list[Any] = []
        if getattr(manager, "episodic", None) is not None:
            from parrot.memory.episodic.tools import EpisodicMemoryToolkit

            toolkits.append(EpisodicMemoryToolkit(store=manager.episodic, namespace=manager.namespace))
        # FILL IN: when manager.user_memory_store is not None and (config.enable_user_memory_tools or
        #   config.enable_intentions): import UserMemoryToolkit lazily and append
        #   UserMemoryToolkit(manager.user_memory_store, intentions=getattr(manager, "intentions", None),
        #   include_confirmation=config.enable_user_memory_tools) — bounded by Key Constraints
        names: list[str] = []
        for toolkit in toolkits:
            for tool in toolkit.get_tools():
                tool_manager.register_tool(tool)
                names.append(tool.name)
        self._memory_tool_names = tuple(names)
```
**Why**: the old guard returned when there was no episodic store, which would hide the user tools from
a user-memory-only agent. Lazy imports match the existing style and avoid an import cycle with
`memory/user/tools.py`. Check that `Any` is imported in `mixin.py`; add it to the existing `typing`
import if not.

### `packages/ai-parrot/tests/memory/user/test_tools.py` (CREATE)
```python
"""UserMemoryToolkit (FEAT-942 M6)."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.agent_memory.runtime import bind_memory_scope, reset_memory_scope
from parrot.memory.user.intentions import IntentionStore
from parrot.memory.user.store import UserMemoryStore
from parrot.memory.user.tools import UserMemoryToolkit


async def test_tools_fail_closed_without_scope(tmp_path: Path) -> None:
    """No bound scope or no user_id -> ValueError (AC13)."""
    # FILL IN


async def test_tool_retry_is_duplicate(tmp_path: Path) -> None:
    """Same call in the same turn returns duplicate."""
    # FILL IN: bind_memory_scope(scope) / reset_memory_scope(token) around two identical create_intention calls


async def test_capability_tools_excluded_when_disabled(tmp_path: Path) -> None:
    """Tool list follows the flags (intentions store present/absent, include_confirmation)."""
    # FILL IN: compare {tool.name for tool in toolkit.get_tools()} across the combinations


def test_no_tool_accepts_identity_arguments(tmp_path: Path) -> None:
    """No tool signature has user_id, tenant_id or agent_id (AC13)."""
    # FILL IN
```

### `packages/ai-parrot/tests/memory/unified/test_manager.py` (MODIFY)
```python
# APPEND at end of file
async def test_intention_round_trip(tmp_path: Path) -> None:
    """Tool create -> due in prepare_context -> complete -> absent; real SQLite in tmp_path."""
    # FILL IN: manager with enable_user_memory + enable_intentions; toolkit over manager.user_memory_store
    #   and manager.intentions; bind scope; create_intention due in 1h; prepare_context shows it as
    #   [upcoming]; complete_intention; prepare_context no longer shows it (AC6, AC7)
```

### FILL IN checklist
- [ ] `tools.py`: `_parse_due` and the eight tool bodies.
- [ ] `mixin.py`: the user-toolkit registration branch.
- [ ] `test_tools.py`: four test bodies.
- [ ] `test_manager.py::test_intention_round_trip`.

---

## Acceptance Criteria

- [ ] AC13: every `UserMemoryToolkit` tool raises without a bound request scope with a user; no tool accepts identity arguments.
- [ ] AC2/AC3/AC5/AC7 reachable through the tools (confirm, reject, create, complete/cancel).
- [ ] A retried call in the same turn returns `duplicate`.
- [ ] The tool list follows `enable_user_memory_tools` and `enable_intentions`; an episodic-only agent registers exactly the tools it registered before.
- [ ] Existing mixin and agent tests still pass.
- [ ] `ruff check` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/user/test_tools.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_mixin.py -q`
- `pytest packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `user/test_tools.py::test_tools_fail_closed_without_scope` | AC13 |
| `user/test_tools.py::test_tool_retry_is_duplicate` | same-turn retry |
| `user/test_tools.py::test_capability_tools_excluded_when_disabled` | flag-driven tool list |
| `user/test_tools.py::test_no_tool_accepts_identity_arguments` | AC13 |
| `unified/test_manager.py::test_intention_round_trip` | create → due → complete → absent |

---

## Agent Instructions

1. **Work in the feature worktree**: never on `base_branch`
   (`parrot sdd worktree ensure --slug memory-overlay --feature-id FEAT-942`).
2. **Read the spec** at `sdd/specs/memory-overlay.spec.md` (§3 Module 6, §7 Known Risks, §8 R6).
3. **Check dependencies**: TASK-5954, TASK-5955, TASK-5956 and TASK-5957 must be `done`.
4. **Verify the Codebase Contract**; confirm `bind_memory_scope`/`reset_memory_scope` exist (`memory/agent_memory/runtime.py:11,16`).
5. **Update status** in `sdd/tasks/index/memory-overlay.json` to `"in-progress"`.
6. **Implement** from the blueprint, completing every `# FILL IN:` marker.
7. **Verify**: run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
8. **Commit the code**: stage only the files listed above.
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5958 memory-overlay verified` from the worktree.
10. **Fill in the Completion Note**, then commit the SDD state.

---

## Completion Note


- Task: TASK-5958
- Feature: memory-overlay
- Implementation SHA: 17d833dd257bb88e301925a93db7ee0b9bf80cfd
- Closed at (UTC): 2026-12-03T18:52:26+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 396.3s · Tokens: n/a |
