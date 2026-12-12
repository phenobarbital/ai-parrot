# TASK-6349: RoostPeerMixin — opt-in Roost endpoint tied to the bot lifecycle

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6348
**Assigned-to**: unassigned

---

## Context

Spec G1 / §3 **Module 4** (second half): any bot can, by opt-in, mount its own `RoostEndpoint` from
the `RoostAgentConfig` it is registered with, start it in `configure()` and stop it in `shutdown()`.
The mixin publishes the endpoint as `self.roost_endpoint` — the attribute `AgentTool` already reads
(tools/agent.py:181) — so hosted bots become consultable peers and get an endpoint to consult from.

---

## Scope

**Ladder**: R7 · reuses `build_bot_endpoint` (TASK-6348), `InProcessCarrier` (roost/carriers/inprocess.py:22), `AbstractBot.configure`/`shutdown` (bots/abstract.py:2246, :6141) · est. ~50 LOC of the module's ~170

- Create `parrot/bots/mixins/roost.py` with `RoostPeerMixin` (`enable_roost`, `roost_wake_timeout`,
  `roost_endpoint`, `roost_carriers()`, cooperative `configure()` / `shutdown()`), plus a private
  process-wide `InProcessCarrier` accessor.
- Append `test_mixin_starts_and_stops_endpoint` to `tests/roost/test_hosting.py`.

**NOT in scope**: exporting the mixin from `parrot/bots/mixins/__init__.py` (not an Edit Site —
import it as `parrot.bots.mixins.roost`); same-host/network carriers (applications override
`roost_carriers()`, spec §7 Known Shortcut M4); `PeerToolkit`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/mixins/roost.py` | CREATE | `RoostPeerMixin` |
| `packages/ai-parrot/tests/roost/test_hosting.py` | MODIFY | append the mixin lifecycle test |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `5a3d71b5bd` (origin/dev, 2026-12-11). TASK-6348 symbols are marked *(dep)*.

### Verified Imports
```python
from parrot.roost.hosting import build_bot_endpoint               # (dep) TASK-6348
from parrot.roost.endpoint import RoostEndpoint                   # roost/endpoint.py:71
from parrot.roost.carriers.base import Carrier                    # roost/carriers/base.py (as endpoint.py:19)
from parrot.roost.carriers.inprocess import InProcessCarrier      # roost/carriers/inprocess.py:22
from parrot.roost.performatives import CarrierKind                # roost/performatives.py
from parrot.roost.directory import RoostAgentConfig, InterAgentGrant   # roost/directory.py:28,22
# lazy, inside configure() only — avoids a bots <-> registry import cycle:
from parrot.registry import agent_registry                        # registry/__init__.py:7 (global default registry)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/abstract.py
class AbstractBot:
    self.name: str                                              # line 511
    self.tool_manager: ToolManager                              # line 545
    async def configure(self, app=None) -> None: ...            # line 2246 — idempotent per instance (counter)
    async def shutdown(self, **kwargs) -> None: ...             # line 6141

# packages/ai-parrot/src/parrot/roost/endpoint.py
class RoostEndpoint:
    async def start(self) -> None: ...                          # line 137 (returns early when already subscribed)
    async def stop(self) -> None: ...                           # line 148

# packages/ai-parrot/src/parrot/roost/carriers/inprocess.py:22
class InProcessCarrier:
    def __init__(self, *, maxsize: int = 1024) -> None: ...     # creates no task in __init__

# packages/ai-parrot/src/parrot/roost/hosting.py  (dep TASK-6348)
def build_bot_endpoint(agent, *, registry, carriers, wake_timeout: float = 60.0) -> Optional[RoostEndpoint]: ...

# packages/ai-parrot/src/parrot/tools/agent.py:181
roost_target = getattr(self.agent, "roost_endpoint", None)     # the attribute this mixin publishes
```

### Does NOT Exist
- ~~`parrot.bots.mixins.roost`~~, ~~`RoostPeerMixin`~~ — created by this task.
- ~~`parrot.bots.mixins.RoostPeerMixin`~~ — not exported from the package `__init__` (keep it that way).
- ~~a process-wide carrier in `parrot.roost`~~ — none exists; this task adds a **private** accessor in the mixin module.
- ~~`AbstractBot.roost_endpoint`~~ — only the mixin defines it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/roost.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/roost/test_hosting.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.configure",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.shutdown",
    "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint.start",
    "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint.stop",
    "sym:packages/ai-parrot/src/parrot/roost/carriers/inprocess.py#InProcessCarrier"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Cooperative mixin placed before the bot class in the MRO, like `IdentityMixin` / `IntentRouterMixin`
  in `parrot/bots/ontology.py:44` (`class OntologyAgent(OntologyTurnToolsMixin, IdentityMixin, ...)`).

### Key Constraints
- `configure`: `await super().configure(app)` **first**, then build — *because* the agent's
  `tool_manager` and registry state must exist. Idempotent: skip when `roost_endpoint` is already set
  or `enable_roost` is false.
- A missing advert logs **one INFO** line and leaves `roost_endpoint = None` (AC 1); never raise.
- `shutdown`: stop the endpoint (log, don't raise, on error), clear `roost_endpoint`, **then**
  `await super().shutdown(**kwargs)`.
- Process-wide carrier: a module-level private singleton created on first use; every bot of the
  process shares it by default (spec §7 Known Shortcut M4). Tests override `roost_carriers()`.
- Use `self.logger` (every `AbstractBot` has one); fall back to a module logger only if absent.

---

## Implementation Blueprint

### Steps (in order)
1. Create `bots/mixins/roost.py` from the block below — *why*: fixed by the spec skeleton.
2. Append the mixin test to `tests/roost/test_hosting.py` (after the last test from TASK-6348) — *why*:
   spec §6 lists no separate mixin test file.
3. Run the Validation Commands.

### `packages/ai-parrot/src/parrot/bots/mixins/roost.py` (CREATE)
```python
"""Opt-in Roost peer hosting for core bots (FEAT-1009)."""
from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from parrot.roost.carriers.base import Carrier
from parrot.roost.carriers.inprocess import InProcessCarrier
from parrot.roost.endpoint import RoostEndpoint
from parrot.roost.hosting import build_bot_endpoint
from parrot.roost.performatives import CarrierKind

_module_logger = logging.getLogger(__name__)
_PROCESS_CARRIER: Optional[InProcessCarrier] = None


def _process_carrier() -> InProcessCarrier:
    """The in-process carrier shared by every bot of this process (created on first use)."""
    global _PROCESS_CARRIER
    if _PROCESS_CARRIER is None:
        _PROCESS_CARRIER = InProcessCarrier()
    return _PROCESS_CARRIER


class RoostPeerMixin:
    """Place before the bot class in the MRO. Opt-in peer consultation over Roost."""

    enable_roost: bool = True
    roost_wake_timeout: float = 60.0
    roost_endpoint: Optional[RoostEndpoint] = None

    def roost_carriers(self) -> Mapping[CarrierKind, Carrier]:
        """Carriers for this agent's endpoint. Default: the process-wide in-process carrier."""
        return {CarrierKind.IN_PROCESS: _process_carrier()}

    async def configure(self, app: Any = None) -> None:
        """Configure the bot, then build, start and publish its Roost endpoint. Idempotent."""
        await super().configure(app)  # type: ignore[misc]
        if not self.enable_roost or self.roost_endpoint is not None:
            return
        from parrot.registry import agent_registry  # noqa: PLC0415 — avoid a bots <-> registry import cycle

        # FILL IN: endpoint = build_bot_endpoint(self, registry=agent_registry, carriers=self.roost_carriers(),
        #   wake_timeout=self.roost_wake_timeout); None -> one INFO log ("no Roost advert for <name>") and return;
        #   else await endpoint.start() and set self.roost_endpoint — bounded by AC 1
        raise NotImplementedError

    async def shutdown(self, **kwargs: Any) -> None:
        """Stop and clear the Roost endpoint, then shut the bot down."""
        endpoint, self.roost_endpoint = self.roost_endpoint, None
        if endpoint is not None:
            try:
                await endpoint.stop()
            except Exception as exc:  # noqa: BLE001 — shutdown must continue
                getattr(self, "logger", _module_logger).warning("Roost endpoint stop failed: %s", type(exc).__name__)
        await super().shutdown(**kwargs)  # type: ignore[misc]
```
**Why this shape**: the `super()` order is the lifecycle judgement the spec reserved for this task
(§3 delegation table); the endpoint is published only after `start()` succeeds.

### `packages/ai-parrot/tests/roost/test_hosting.py` (MODIFY)
```python
# APPEND at the end of the file (after the last test written by TASK-6348).
# Add these imports to the file's import block (FILL IN: merge, do not duplicate existing ones):
#   import logging
#   from parrot.bots.mixins.roost import RoostPeerMixin
#   from parrot.roost.carriers.inprocess import InProcessCarrier
#   from parrot.roost.directory import InterAgentGrant, RoostAgentConfig
#   from parrot.roost.endpoint import RoostEndpoint
#   from parrot.roost.performatives import CarrierKind


class _BaseBot:
    """Stands in for AbstractBot: configure/shutdown counters plus the attributes hosting reads."""

    def __init__(self, name: str) -> None:
        self.name, self.tool_manager, self.logger = name, MagicMock(), logging.getLogger("test.roost")
        self.ask = AsyncMock()
        self.configured = self.shut_down = 0

    async def configure(self, app=None) -> None:
        self.configured += 1

    async def shutdown(self, **kwargs) -> None:
        self.shut_down += 1


@pytest.mark.asyncio
async def test_mixin_starts_and_stops_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    # FILL IN: class _Bot(RoostPeerMixin, _BaseBot) overriding roost_carriers() with a fresh InProcessCarrier;
    #   monkeypatch "parrot.registry.agent_registry" with a MagicMock whose get_metadata("hr") returns
    #   SimpleNamespace(roost=RoostAgentConfig(capabilities=["hr.people"], grant=InterAgentGrant(scopes=["*"])))
    #   and None for other names; patch RoostEndpoint.start/stop with AsyncMock.
    #   configure() -> roost_endpoint set, start awaited once; a second configure() keeps the same object;
    #   shutdown() -> stop awaited, roost_endpoint None, base shutdown ran; a bot named "nobody" -> None (AC 1)
    raise NotImplementedError
```

### FILL IN checklist
- [ ] `roost.py::RoostPeerMixin.configure` — build/start/publish or INFO; bounded by AC 1
- [ ] `test_hosting.py` — merge imports; test body; bounded by AC 1

---

## Acceptance Criteria

- [ ] AC 1 — with an advert, `roost_endpoint` is a started endpoint after `configure()` and `None` after `shutdown()`; without an advert it stays `None`.
- [ ] `configure()` is idempotent; `shutdown()` never raises on a failing `stop()`.
- [ ] `ruff check packages/ai-parrot/src/parrot/bots/mixins/roost.py` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/roost/test_hosting.py -q`
- `pytest packages/ai-parrot/tests/roost/test_agent_tool_roost.py -q`

---

## Test Specification

`test_mixin_starts_and_stops_endpoint` (block above).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug roost-governed-peer-consultation --feature-id FEAT-1009`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/roost-governed-peer-consultation.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/roost-governed-peer-consultation.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6349 roost-governed-peer-consultation verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6349
- Feature: roost-governed-peer-consultation
- Implementation SHA: 32094752c3298736344911f5b20ce7fa63220c8a
- Closed at (UTC): 2026-12-11T16:26:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 109.4s · Tokens: 246716/3855 |
