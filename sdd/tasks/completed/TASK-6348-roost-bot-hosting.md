# TASK-6348: Roost bot hosting — endpoint assembly, serving guard and caller-identity wake

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6345, TASK-6347
**Assigned-to**: unassigned

---

## Context

Spec §1: no production code builds a `RoostEndpoint` (verified again 2026-12-11: zero
`RoostEndpoint(` outside tests), and the LLM receiver wakes without the user's identity. Spec §3
**Module 4** (first half) adds `parrot/roost/hosting.py`: the functions that build a bot's endpoint
from its registry advert, refuse a query whose identity the agent's policy denies, and run the woken
turn **as the caller** (G1, G4, AC 6, AC 7). `RoostPeerMixin` (TASK-6349) and `PeerToolkit`
(TASK-6350) consume this module.

---

## Scope

**Ladder**: R7 · reuses `RoostEndpoint.__init__` (roost/endpoint.py:74), `GatingDispatcher` (roost/gating.py:64), `squawk_bridge.resolve_authority` (roost/squawk_bridge.py:155), `BaseBot.ask(permission_context=)` (bots/base.py:1418) · est. ~120 LOC of the module's ~170

- Create `parrot/roost/hosting.py` with `current_roost_hops`, `make_serve_guard`, `make_bot_wake`,
  `build_bot_endpoint` exactly as the spec skeleton fixes them.
- Write `tests/roost/test_hosting.py` (hosting tests; TASK-6349 appends the mixin test).

**NOT in scope**: `RoostPeerMixin` and the process-wide carrier (TASK-6349); `PeerToolkit`
(TASK-6350); any change to `handle_roost_wake` or the Matrix crew (spec Non-Goals).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/roost/hosting.py` | CREATE | hosting functions + `current_roost_hops` |
| `packages/ai-parrot/tests/roost/test_hosting.py` | CREATE | hosting unit tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `5a3d71b5bd` (origin/dev, 2026-12-11). TASK-6345 and TASK-6347 symbols are marked *(dep)*.

### Verified Imports
```python
from parrot.auth.agent_guard import agent_access_allowed          # (dep) TASK-6345
from parrot.auth.permission import PermissionContext, build_principal_context   # auth/permission.py:88,176
from parrot.roost import squawk_bridge                             # roost/squawk_bridge.py (module import, as endpoint.py:16)
from parrot.roost.carriers.base import Carrier                     # roost/carriers/base.py (as endpoint.py:19)
from parrot.roost.carriers.inprocess import InProcessCarrier       # roost/carriers/inprocess.py:22
from parrot.roost.directory import InterAgentGrant, RoostAgentConfig   # roost/directory.py:22,28
from parrot.roost.endpoint import RoostEndpoint, ServeGuard, WakeCallback   # endpoint.py:71, (dep) TASK-6347, :44
from parrot.roost.gating import Dispatch, GatingDispatcher, HandlerRegistry # roost/gating.py:54,64,39
from parrot.roost.grant import GrantPolicy                         # roost/grant.py:18
from parrot.roost.messages import AgentAddress, FailureInfo, LocalEnvelope, RoostMessage  # roost/messages.py:42,50,29,58
from parrot.roost.performatives import CarrierKind, FailureCode, InteractionProtocol, Performative  # roost/performatives.py
from parrot.roost.protocols import ProtocolEngine                  # roost/protocols.py:218
from parrot.registry import AgentRegistry                          # registry/__init__.py:2 (TYPE_CHECKING in hosting.py)
from parrot.bots.abstract import AbstractBot                       # bots/abstract.py (TYPE_CHECKING in hosting.py)
```

### Existing Signatures to Use
```python
# roost/squawk_bridge.py:155
def resolve_authority(msg: RoostMessage) -> Any: ...   # verified token authority, else msg.permission_context

# roost/gating.py:64
class GatingDispatcher:
    def __init__(self, *, self_name: str, config: Optional[RoostAgentConfig], engine: ProtocolEngine,
                 handlers: HandlerRegistry, grant: GrantPolicy) -> None: ...
class HandlerRegistry:  def __init__(self) -> None: ...                                # line 39-42

# roost/protocols.py:218
class ProtocolEngine:
    def __init__(self, *, default_hop_limit: int = 8, scorer=None, tie_epsilon: float = 1e-6, clock=...) -> None: ...

# roost/endpoint.py:74 — RoostEndpoint(*, agent_name, config, engine, dispatcher, carriers, tool_manager,
#   blackboard=None, ledger=None, working_memory=None, wake=None, serve_guard=None (dep), registry=None,
#   grant=None, permission_context=None, auth_token=None, sweep_interval=0.25)
# permission_context left None => _caller_authority() reads parrot.auth.context._pctx_var (endpoint.py:121-135)

# roost/messages.py
class RoostMessage(BaseModel):                                                           # line 58
    performative; protocol; conversation_id: str; sender: AgentAddress; receivers: list[AgentAddress] = []
    content: Any = None; envelope: Any = None; permission_context: Any = None; hops: int = 0; tokens: int = 0
    def reply(self, performative, *, content=None, body=None, failure=None, tokens: int = 0) -> RoostMessage  # line 88
class LocalEnvelope(BaseModel): correlation_id: str; caller: str; budget_ms: Optional[int] = None   # line 29
class FailureInfo(BaseModel): code: FailureCode; detail: str ...                        # line 50
# roost/performatives.py: FailureCode.TIMEOUT / INTERNAL / POLICY; Performative.QUERY / INFORM / FAILURE

# registry/registry.py
def get_metadata(self, name: str) -> Optional[BotMetadata]: ...                          # line 741
class BotMetadata: roost: Optional[RoostAgentConfig] = None                              # line 92
@property evaluator -> Any                                                               # line 424
def has_agent_policy(self, name: str) -> bool                                            # (dep) TASK-6345

# bots
class AbstractBot: self.name: str (abstract.py:511); self.tool_manager: ToolManager (abstract.py:545)
async def ask(self, question, ..., permission_context: Optional[Any] = None, ...)       # bots/base.py:1404 (param 1418)
class AIMessage: def to_text(self) -> str (models/responses.py:263); usage: CompletionUsage (:144)
class CompletionUsage: total_tokens: int = 0                                             # models/basic.py:82
```

### Does NOT Exist
- ~~`parrot.roost.hosting`~~ — created by this task.
- ~~a core hop-depth ContextVar~~ — `ctx.current_hops` belongs to the Matrix crew package only; do not import it.
- ~~`RoostEndpoint.from_bot(...)`~~ / ~~`AbstractBot.roost_endpoint` in core~~ — nothing builds endpoints today.
- ~~`AgentRegistry.get_roost_config`~~ — read `get_metadata(name).roost`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/roost/hosting.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/roost/test_hosting.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint",
    "sym:packages/ai-parrot/src/parrot/roost/gating.py#GatingDispatcher",
    "sym:packages/ai-parrot/src/parrot/roost/gating.py#HandlerRegistry",
    "sym:packages/ai-parrot/src/parrot/roost/protocols.py#ProtocolEngine",
    "sym:packages/ai-parrot/src/parrot/roost/grant.py#GrantPolicy",
    "sym:packages/ai-parrot/src/parrot/roost/squawk_bridge.py#resolve_authority",
    "sym:packages/ai-parrot/src/parrot/roost/messages.py#RoostMessage",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.get_metadata",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Wake callback model: `handle_roost_wake` —
  `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py:236-300`
  (addressed-QUERY check, budget-derived timeout, hop seeding, typed TIMEOUT/INTERNAL failures,
  never raises). Copy its structure; replace `ctx.current_hops` with `current_roost_hops` and pass
  `permission_context=` to `agent.ask`.

### Key Constraints
- `make_serve_guard` returns the **fixed** detail `"not available"` for every refusal (missing
  identity or policy denial) — it never names the agent or the reason (spec §2 "Sin fuga de existencia").
- Identity source is `squawk_bridge.resolve_authority(msg)` — the same as `_run_tool` (endpoint.py:351).
  Anything that is not a `PermissionContext` is "no identity".
- `make_bot_wake` sets `current_roost_hops` to `msg.hops` for the turn and resets it in `finally`.
  Timeout: `envelope.budget_ms / 1000` when present, else `timeout`.
- Reply `INFORM` with `content=response.to_text()` and `tokens=response.usage.total_tokens`
  (both read defensively: a response without them yields `str(response)` / `0`); failures carry only
  the exception **class name**. The wake never raises.
- `build_bot_endpoint` passes the **same** `RoostAgentConfig` object to the endpoint and the
  dispatcher, one `ProtocolEngine`, one `GrantPolicy()`, and leaves `permission_context=None` (spec §7
  "Two grant sources").

---

## Implementation Blueprint

### Steps (in order)
1. Create `hosting.py` from the block below — *why*: signatures are fixed by the spec skeleton.
2. Fill the wake body following `handle_roost_wake` — *why*: same contract (WakeCallback, endpoint.py:33-44).
3. Write `test_hosting.py` (four tests); run the Validation Commands.

### `packages/ai-parrot/src/parrot/roost/hosting.py` (CREATE)
```python
"""Host a core bot on Roost: endpoint assembly, identity-checked serving, caller-identity wake (FEAT-1009)."""
from __future__ import annotations

import asyncio
import json
import logging
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any, Mapping, Optional

from parrot.auth.agent_guard import agent_access_allowed
from parrot.auth.permission import PermissionContext
from parrot.roost import squawk_bridge
from parrot.roost.carriers.base import Carrier
from parrot.roost.endpoint import RoostEndpoint, ServeGuard, WakeCallback
from parrot.roost.gating import Dispatch, GatingDispatcher, HandlerRegistry
from parrot.roost.grant import GrantPolicy
from parrot.roost.messages import FailureInfo, RoostMessage
from parrot.roost.performatives import CarrierKind, FailureCode, Performative
from parrot.roost.protocols import ProtocolEngine

if TYPE_CHECKING:
    from parrot.bots.abstract import AbstractBot
    from parrot.registry import AgentRegistry

logger = logging.getLogger(__name__)

_NOT_AVAILABLE = "not available"

current_roost_hops: ContextVar[int] = ContextVar("current_roost_hops", default=0)
"""Chain depth of the Roost turn being served; 0 outside one. Read by PeerToolkit."""


def make_serve_guard(agent_name: str, registry: "AgentRegistry") -> ServeGuard:
    """Refuse a wake when the message carries no identity or ``agent_name``'s policy denies it."""

    def guard(msg: RoostMessage) -> Optional[str]:
        authority = squawk_bridge.resolve_authority(msg)
        # FILL IN: return _NOT_AVAILABLE when authority is not a PermissionContext, or when
        #   agent_access_allowed(registry.evaluator, agent_name, authority,
        #   has_policy=registry.has_agent_policy(agent_name)) is False; else None — bounded by AC 5/AC 6
        raise NotImplementedError

    return guard


def make_bot_wake(agent: "AbstractBot", *, timeout: float = 60.0) -> WakeCallback:
    """WakeCallback that answers an addressed QUERY by running ``agent.ask`` as the caller. Never raises."""

    async def wake(msg: RoostMessage, dispatch: Dispatch) -> Optional[RoostMessage]:
        if msg.performative is not Performative.QUERY or not msg.receivers:
            return None
        question = msg.content if isinstance(msg.content, str) else json.dumps(msg.content, default=str)
        budget_ms = getattr(msg.envelope, "budget_ms", None)
        turn_timeout = budget_ms / 1000 if budget_ms else timeout
        authority = squawk_bridge.resolve_authority(msg)
        hops_token = current_roost_hops.set(msg.hops)
        try:
            prompt = f"A peer agent ({msg.sender.name}) asks you: {question}"
            response = await asyncio.wait_for(agent.ask(prompt, permission_context=authority), turn_timeout)
            # FILL IN: text = response.to_text() when available else str(response);
            #   tokens = response.usage.total_tokens when available else 0 (None-safe getattr chain);
            #   return msg.reply(Performative.INFORM, content=text, tokens=tokens) — bounded by AC 7
            raise NotImplementedError
        except asyncio.TimeoutError:
            logger.warning("Roost wake for %s timed out after %.1fs", agent.name, turn_timeout)
            return msg.reply(Performative.FAILURE, failure=FailureInfo(code=FailureCode.TIMEOUT, detail="agent turn timed out"))
        except Exception as exc:  # noqa: BLE001 — never propagate into the carrier's delivery loop
            logger.error("Roost wake failed for %s: %s", agent.name, type(exc).__name__)
            return msg.reply(Performative.FAILURE, failure=FailureInfo(code=FailureCode.INTERNAL, detail=type(exc).__name__))
        finally:
            current_roost_hops.reset(hops_token)

    return wake


def build_bot_endpoint(
    agent: "AbstractBot",
    *,
    registry: "AgentRegistry",
    carriers: Mapping[CarrierKind, Carrier],
    wake_timeout: float = 60.0,
) -> Optional[RoostEndpoint]:
    """Endpoint for ``agent`` built from its registry Roost advert, or ``None`` without an advert."""
    metadata = registry.get_metadata(agent.name)
    config = metadata.roost if metadata is not None else None
    if config is None:
        return None
    # FILL IN: engine = ProtocolEngine(); grant = GrantPolicy(); dispatcher = GatingDispatcher(self_name=agent.name,
    #   config=config, engine=engine, handlers=HandlerRegistry(), grant=grant); return RoostEndpoint(agent_name=agent.name,
    #   config=config, engine=engine, dispatcher=dispatcher, carriers=carriers, tool_manager=agent.tool_manager,
    #   wake=make_bot_wake(agent, timeout=wake_timeout), serve_guard=make_serve_guard(agent.name, registry),
    #   registry=registry, grant=grant) — permission_context stays None (endpoint.py:121)
    raise NotImplementedError
```
**Why this shape**: three functions and one ContextVar are the whole public surface (spec §3 M4,
AC 14). `Any` is imported for the FILL IN's defensive reads; drop it if unused (ruff F401).

### `packages/ai-parrot/tests/roost/test_hosting.py` (CREATE)
```python
"""Roost bot hosting: endpoint assembly, serving guard and caller-identity wake (FEAT-1009 M4)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.auth.permission import build_principal_context
from parrot.roost.hosting import build_bot_endpoint, current_roost_hops, make_bot_wake, make_serve_guard
from parrot.roost.messages import AgentAddress, LocalEnvelope, RoostMessage
from parrot.roost.performatives import FailureCode, InteractionProtocol, Performative


def _query(pctx: object = None, hops: int = 2) -> RoostMessage:
    return RoostMessage(
        performative=Performative.QUERY, protocol=InteractionProtocol.QUERY, conversation_id="c-1",
        envelope=LocalEnvelope(correlation_id="c-1", caller="caller"), sender=AgentAddress(name="caller"),
        receivers=[AgentAddress(name="hr")], content="who?", permission_context=pctx, hops=hops,
    )


def _agent(ask: AsyncMock) -> SimpleNamespace:
    return SimpleNamespace(name="hr", tool_manager=MagicMock(), ask=ask)


def test_build_endpoint_none_without_advert() -> None:
    # FILL IN: registry = MagicMock(); registry.get_metadata.return_value = None (and a metadata with roost=None)
    #   -> build_bot_endpoint(_agent(AsyncMock()), registry=registry, carriers={}) is None
    raise NotImplementedError


@pytest.mark.asyncio
async def test_wake_runs_as_caller() -> None:
    # FILL IN: ask returns SimpleNamespace(to_text=lambda: "answer", usage=SimpleNamespace(total_tokens=7)) and records
    #   current_roost_hops.get(); reply is INFORM "answer" with tokens 7; ask got permission_context=pctx; hops seen == 2
    #   and current_roost_hops.get() == 0 after the wake — bounded by AC 7
    raise NotImplementedError


@pytest.mark.asyncio
async def test_wake_typed_failures() -> None:
    # FILL IN: ask raising RuntimeError -> FAILURE INTERNAL detail "RuntimeError"; ask sleeping 1s with
    #   make_bot_wake(agent, timeout=0.01) -> FAILURE TIMEOUT; a non-QUERY message -> None
    raise NotImplementedError


def test_serve_guard_requires_identity() -> None:
    # FILL IN: registry with has_agent_policy -> False: no identity -> "not available", PermissionContext -> None;
    #   has_agent_policy -> True with an evaluator denying -> "not available" — bounded by AC 5/AC 6
    raise NotImplementedError
```

### FILL IN checklist
- [ ] `hosting.py::make_serve_guard.guard` — identity + policy check; bounded by AC 5/AC 6
- [ ] `hosting.py::make_bot_wake.wake` — INFORM text/tokens; bounded by AC 7
- [ ] `hosting.py::build_bot_endpoint` — wiring; bounded by spec §7 "Two grant sources"
- [ ] four test bodies; bounded by spec §4 M4 rows

---

## Acceptance Criteria

- [ ] AC 6 (hosting half) — the guard refuses with `not available` without identity or on policy denial.
- [ ] AC 7 — the woken turn calls `agent.ask(..., permission_context=<caller identity>)`.
- [ ] `build_bot_endpoint` returns `None` without a Roost advert and shares one config between endpoint and dispatcher.
- [ ] Timeout and exceptions become typed `TIMEOUT` / `INTERNAL` failures; the wake never raises.
- [ ] `ruff check packages/ai-parrot/src/parrot/roost/hosting.py` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/roost/test_hosting.py -q`
- `pytest packages/ai-parrot/tests/roost/test_agent_tool_roost.py -q`

---

## Test Specification

`test_build_endpoint_none_without_advert`, `test_wake_runs_as_caller`, `test_wake_typed_failures`,
`test_serve_guard_requires_identity` (blocks above). `test_mixin_starts_and_stops_endpoint` is added by TASK-6349.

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
9. **Close the task** with `parrot sdd task close TASK-6348 roost-governed-peer-consultation verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6348
- Feature: roost-governed-peer-consultation
- Implementation SHA: 479d73aa2bd3f778b319ba526153de28106c3b2c
- Closed at (UTC): 2026-12-11T16:17:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 139.4s · Tokens: 604672/6935 |
