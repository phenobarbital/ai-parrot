# TASK-6347: RoostEndpoint serving guard and capability-based query grant

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 3**. Two additive, inert-by-default changes to `RoostEndpoint`:

1. A host-supplied `serve_guard` evaluated **before** the LLM is woken: today `_serve_wake`
   (endpoint.py:293) wakes the agent for any delivered query — the LLM path binds no identity check,
   unlike `_run_tool`, which already fails closed (endpoint.py:349-355). The hosting layer
   (TASK-6348) plugs the destination-policy check in here (AC 6).
2. `query(capability=...)`: today the caller's grant is checked against the **receiver name** only
   (endpoint.py:652), while `find_capability` filters grants by **capability id**. With
   `capability`, a grant scope `hr.*` reaches an agent that advertises `hr.people` (AC 10).

`endpoint.py` is a hot file (spec §7): keep both changes additive; with `serve_guard=None` and
`capability=None` behaviour is byte-for-byte today's (Matrix crew unaffected, AC 13).

---

## Scope

**Ladder**: R7 · reuses `RoostEndpoint._serve_wake` (roost/endpoint.py:293), `RoostEndpoint._refuse` (endpoint.py:340), `GrantPolicy.allows` (roost/grant.py:24) · est. ~25 LOC

- Add the `ServeGuard` type alias next to `WakeCallback`.
- Add the keyword-only constructor parameter `serve_guard: Optional[ServeGuard] = None`, stored as `self.serve_guard`.
- In `_serve_wake`, when the guard returns a detail: `_refuse(msg, detail)`, `_resolve_pending(msg)`, return without waking.
- Add `capability: Optional[str] = None` to `query()` and replace the grant line with the name-or-capability rule.
- Write `tests/roost/test_serve_guard.py`.

**NOT in scope**: `request()`, `send()`, `_run_tool`, the gating dispatcher, `RoostToolkit`,
`handle_roost_wake` — none change. `capability` is **not** sent on the wire.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/roost/endpoint.py` | MODIFY | `ServeGuard`, `serve_guard`, guarded `_serve_wake`, `query(capability=)` |
| `packages/ai-parrot/tests/roost/test_serve_guard.py` | CREATE | guard + capability-grant tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `5a3d71b5bd` (origin/dev, 2026-12-11).

### Verified Imports
```python
from parrot.roost.endpoint import RoostEndpoint, RoostFailure, WakeCallback   # roost/endpoint.py:71,63,44
from parrot.roost.carriers.inprocess import InProcessCarrier                   # roost/carriers/inprocess.py:22
from parrot.roost.directory import InterAgentGrant, RoostAgentConfig           # roost/directory.py:22,28
from parrot.roost.gating import GatingDispatcher, HandlerRegistry              # roost/gating.py:64,39
from parrot.roost.grant import GrantDenied, GrantPolicy                        # roost/grant.py:14,18
from parrot.roost.messages import AgentAddress, FailureInfo, RoostMessage      # roost/messages.py:42,50,58
from parrot.roost.performatives import CarrierKind, FailureCode, Performative  # roost/performatives.py
from parrot.roost.protocols import ProtocolEngine                              # roost/protocols.py:218
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/roost/endpoint.py
WakeCallback = Callable[[RoostMessage, Dispatch], Awaitable[Optional[RoostMessage]]]   # line 44
class RoostFailure(Exception):  .failure: FailureInfo                                    # line 63
class RoostEndpoint:                                                                     # line 71
    def __init__(self, *, agent_name, config, engine, dispatcher, carriers, tool_manager,
                 blackboard=None, ledger=None, working_memory=None,
                 wake: Optional[WakeCallback] = None,                   # line 86
                 registry: Optional["AgentRegistry"] = None, grant: Optional[GrantPolicy] = None,
                 permission_context: Any = None, auth_token: Optional[str] = None,
                 sweep_interval: float = 0.25) -> None
        # line 97: self.working_memory, self.wake, self.registry = working_memory, wake, registry
    async def _serve_wake(self, msg: RoostMessage, dispatch: Dispatch) -> None: ...      # line 293
        # body: if self.wake is not None: response = await self.wake(...) ...; await self._resolve_pending(msg)
    async def _refuse(self, msg: RoostMessage, detail: str) -> None: ...                 # line 340 (failure POLICY to sender)
    async def _resolve_pending(self, msg: RoostMessage) -> None: ...                     # line 421
    async def query(self, question: Any, *, receiver: AgentAddress, timeout: Optional[float] = None,
                    expected_schema: Optional[dict] = None, hops: int = 0, trace_id: str | None = None,
                    conversation_id: Optional[str] = None) -> Any: ...                   # line 618
        # line 652: if not self.grant.allows(self.config, receiver.name):
        # line 653:     raise GrantDenied(receiver.name)

# packages/ai-parrot/src/parrot/roost/grant.py
class GrantPolicy:
    def allows(self, config: Optional[RoostAgentConfig], cap_id: str) -> bool: ...      # line 24 (fnmatch over grant.scopes; fail-closed)

# packages/ai-parrot/src/parrot/registry/registry.py
def get_metadata(self, name: str) -> Optional[BotMetadata]: ...                          # line 741
class BotMetadata: roost: Optional[RoostAgentConfig] = None                              # line 92
# packages/ai-parrot/src/parrot/roost/directory.py
class RoostAgentConfig(BaseModel): capabilities: list[str]; grant: Optional[InterAgentGrant] = None   # line 28
```

### Does NOT Exist
- ~~`RoostEndpoint.serve_guard`~~, ~~`ServeGuard`~~, ~~`query(capability=...)`~~ — added by this task.
- ~~a capability field on `RoostMessage` for queries~~ — `capability` stays local to the grant check.
- ~~`GrantPolicy.allows_receiver`~~ / ~~`GrantPolicy.allows_capability`~~ — there is only `allows(config, cap_id)`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/roost/endpoint.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/roost/test_serve_guard.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint",
    "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint._serve_wake",
    "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint._refuse",
    "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint.query",
    "sym:packages/ai-parrot/src/parrot/roost/grant.py#GrantPolicy.allows",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.get_metadata"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Real two-endpoint tests over one `InProcessCarrier`: `tests/roost/test_endpoint_background_turns.py:35-112`
  (`_config`, `_endpoint`, `_start`, `_stop`, `@pytest.mark.asyncio`).

### Key Constraints
- The guard contract says it must not raise; still fail closed if it does: treat an exception as a
  refusal with the fixed detail `"not available"` and log at ERROR with the exception class name only.
- With `serve_guard is None` the `_serve_wake` body is exactly today's.
- Capability grant rule (spec §2): allowed when `grant.allows(config, receiver.name)`; **or** when
  `capability` is given **and** `grant.allows(config, capability)` **and** `self.registry is not None`
  **and** the receiver's `get_metadata(...).roost.capabilities` contains exactly `capability`.
  Without a registry a capability never authorizes. Otherwise `GrantDenied(receiver.name)`.
- Keep the grant check where it is today (before any id is minted) so a denied query has no side effects.

---

## Implementation Blueprint

### Steps (in order)
1. Add `ServeGuard` below `WakeCallback` — *why*: same contract family, same module.
2. Add the constructor parameter right below `wake:` and store it — *why*: keyword-only, default `None` (inert).
3. Guard `_serve_wake` — *why*: veto before the LLM runs (AC 6).
4. Add `capability` to `query()` and swap the grant line — *why*: AC 10.
5. Write the tests; run all Validation Commands (the existing endpoint suites guard AC 13).

### `packages/ai-parrot/src/parrot/roost/endpoint.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'WakeCallback = Callable\[\[RoostMessage, Dispatch\], Awaitable\[Optional\[RoostMessage\]\]\]' — line 44)
# AFTER — insert below the WakeCallback line:

#: Host veto evaluated before an LLM wake: return a refusal detail, or ``None`` to serve.
#: Must not raise; the endpoint treats an exception as a refusal.
ServeGuard = Callable[[RoostMessage], Optional[str]]

# occurrences: 1 (verified: grep -c 'wake: Optional\[WakeCallback\] = None,' — line 86)
# AFTER — insert below `        wake: Optional[WakeCallback] = None,`
        serve_guard: Optional[ServeGuard] = None,

# occurrences: 1 (verified: line 97)
# AFTER — insert below `        self.working_memory, self.wake, self.registry = working_memory, wake, registry`
        self.serve_guard = serve_guard
```
```python
# occurrences: 1 (verified: grep -c 'async def _serve_wake(self, msg: RoostMessage, dispatch: Dispatch) -> None:' — line 293)
# INSIDE `_serve_wake`, AFTER its docstring and BEFORE `if self.wake is not None:`
        if self.serve_guard is not None:
            try:
                detail = self.serve_guard(msg)
            except Exception as exc:  # noqa: BLE001 — a failing guard refuses (fail closed)
                self.logger.error("Roost serve guard for %s failed: %s", self.agent_name, type(exc).__name__)
                detail = "not available"
            if detail is not None:
                await self._refuse(msg, detail)
                await self._resolve_pending(msg)
                return
```
```python
# occurrences: 2 — disambiguate (verified: grep -c 'conversation_id: Optional\[str\] = None,' → lines 493, 627)
# Use the one INSIDE `async def query(` — preceded by `        trace_id: str | None = None,` (line 626).
# AFTER — insert below it:
        capability: Optional[str] = None,
# FILL IN: add `capability` to the docstring Args ("Capability id the grant may authorize instead of the
#   receiver name; the receiver must advertise it in the registry. Not sent on the wire.") and extend
#   `GrantDenied` in Raises — bounded by spec §3 M3 skeleton

# occurrences: 1 (verified: grep -c 'if not self.grant.allows(self.config, receiver.name):' — line 652)
# REPLACE lines 652-653 (`if not self.grant.allows(...)` + `raise GrantDenied(receiver.name)`) WITH:
        allowed = self.grant.allows(self.config, receiver.name)
        if not allowed and capability is not None and self.registry is not None:
            # FILL IN: allowed = grant.allows(self.config, capability) and the receiver's registry advert
            #   (self.registry.get_metadata(receiver.name).roost, None-safe) lists exactly `capability`
            #   — bounded by AC 10 (no registry or no advert -> not allowed)
            pass
        if not allowed:
            raise GrantDenied(receiver.name)
```
**Why this shape**: both changes default to today's behaviour; the refusal reuses `_refuse` so the
caller receives the same `failure(POLICY)` `_run_tool` already produces.

### `packages/ai-parrot/tests/roost/test_serve_guard.py` (CREATE)
```python
"""Serving guard and capability-based query grant on RoostEndpoint (FEAT-1009 M3)."""
from __future__ import annotations

from typing import Callable, Optional
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.roost.carriers.inprocess import InProcessCarrier
from parrot.roost.directory import InterAgentGrant, RoostAgentConfig
from parrot.roost.endpoint import RoostEndpoint, RoostFailure
from parrot.roost.gating import GatingDispatcher, HandlerRegistry
from parrot.roost.grant import GrantDenied, GrantPolicy
from parrot.roost.messages import AgentAddress
from parrot.roost.performatives import CarrierKind, FailureCode, Performative
from parrot.roost.protocols import ProtocolEngine


def _endpoint(name: str, carrier: InProcessCarrier, *, scopes: list[str], capabilities: list[str] | None = None,
              wake: Optional[Callable] = None, serve_guard: Optional[Callable] = None,
              registry: object = None) -> RoostEndpoint:
    """Same wiring as tests/roost/test_endpoint_background_turns.py::_endpoint, plus guard/registry."""
    cfg = RoostAgentConfig(capabilities=capabilities or [f"{name}.answer"], grant=InterAgentGrant(scopes=scopes))
    engine = ProtocolEngine()
    dispatcher = GatingDispatcher(self_name=name, config=cfg, engine=engine, handlers=HandlerRegistry(), grant=GrantPolicy())
    return RoostEndpoint(
        agent_name=name, config=cfg, engine=engine, dispatcher=dispatcher,
        carriers={CarrierKind.IN_PROCESS: carrier}, tool_manager=MagicMock(), wake=wake,
        serve_guard=serve_guard, registry=registry, permission_context=object(), sweep_interval=0,
    )


@pytest.mark.asyncio
async def test_serve_guard_refuses_without_waking() -> None:
    # FILL IN: b has wake=AsyncMock and serve_guard=lambda msg: "not available"; a.query(..., receiver=b.address(),
    #   timeout=2.0) raises RoostFailure whose .failure.code is FailureCode.POLICY and detail "not available";
    #   the wake mock was never awaited; stop endpoints and close the carrier in finally
    raise NotImplementedError


@pytest.mark.asyncio
async def test_serve_guard_absent_keeps_behaviour() -> None:
    # FILL IN: no guard -> wake returns msg.reply(Performative.INFORM, content="ok", tokens=1); answer == "ok"
    raise NotImplementedError


@pytest.mark.asyncio
async def test_query_grant_by_capability() -> None:
    # FILL IN: caller scopes ["hr.*"]; receiver "workday-agent" advertising "hr.people"; registry =
    #   MagicMock whose get_metadata(name) returns an object with .roost = the receiver's config;
    #   query(..., capability="hr.people") succeeds; without capability -> GrantDenied
    raise NotImplementedError


@pytest.mark.asyncio
async def test_query_capability_not_advertised_denied() -> None:
    # FILL IN: capability="hr.payroll" (granted by "hr.*" but not advertised) -> GrantDenied;
    #   registry=None with an advertised capability -> GrantDenied
    raise NotImplementedError
```

### FILL IN checklist
- [ ] `endpoint.py::query` — docstring Args/Raises for `capability`
- [ ] `endpoint.py::query` — capability branch of the grant rule; bounded by AC 10
- [ ] four test bodies; bounded by spec §4 M3 rows and AC 6/AC 13

---

## Acceptance Criteria

- [ ] AC 6 (endpoint half) — a guard that returns a detail yields `failure(POLICY)` with that detail; the wake is not called.
- [ ] AC 10 (endpoint half) — grant `hr.*` reaches an agent advertising `hr.people` via `capability="hr.people"`; an unadvertised capability or a missing registry raises `GrantDenied`.
- [ ] AC 13 — every existing endpoint suite below passes unchanged.
- [ ] `ruff check packages/ai-parrot/src/parrot/roost/endpoint.py` is clean.
- [ ] Regression suites outside the spec's Validation Contract also pass (run as one command): pytest packages/ai-parrot/tests/roost/test_endpoint_background_turns.py packages/ai-parrot/tests/roost/test_query_conversation_id.py packages/ai-parrot/tests/roost/test_query_trace.py packages/ai-parrot/tests/roost/test_toolkit.py -q

## Validation Commands

- `pytest packages/ai-parrot/tests/roost/test_serve_guard.py -q`
- `pytest packages/ai-parrot/tests/roost/test_endpoint.py -q`

---

## Test Specification

`test_serve_guard_refuses_without_waking`, `test_serve_guard_absent_keeps_behaviour`,
`test_query_grant_by_capability`, `test_query_capability_not_advertised_denied` (blocks above).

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
9. **Close the task** with `parrot sdd task close TASK-6347 roost-governed-peer-consultation verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6347
- Feature: roost-governed-peer-consultation
- Implementation SHA: c3b38a755f91e5f982019d457d2038d7672251f8
- Closed at (UTC): 2026-12-11T16:13:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 136.4s · Tokens: 94025/11860 |
