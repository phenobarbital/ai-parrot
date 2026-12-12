# TASK-6351: Integration tests — governed peer consultation end to end (Workday case)

**Feature**: FEAT-1009 — Consulta gobernada a agentes peer vía Roost
**Spec**: `sdd/specs/roost-governed-peer-consultation.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6346, TASK-6348, TASK-6350
**Assigned-to**: unassigned

---

## Context

Spec §4 Integration Tests. The unit tasks prove each key in isolation; this task proves the double
key end to end with **real** endpoints, a **real** `AgentRegistry` and a **real** navigator-auth
`PolicyEvaluator`: the restricted "workday-agent" is invisible and refuses a user without the
`hr_admin` role, answers a user with it, and the peer's turn runs as the caller — in process and
across the JSON codec (bus carrier). The spec assigns this file to Module 5; it is a separate task so
it can run in parallel with the mixin and the ontology factory.

---

## Scope

**Ladder**: R7 · reuses `build_bot_endpoint` (TASK-6348), `PeerToolkit` (TASK-6350), `JsonEnvelopeCodec` identity round trip (TASK-6346), `EventBusCarrier` (roost/carriers/bus.py:21) · est. test-only

- Write `tests/roost/test_peer_consultation_flow.py` with the three spec §4 integration tests.
- Use `build_bot_endpoint` with stub bots (no `RoostPeerMixin`, no real LLM).

**NOT in scope**: production code changes. If a test exposes a bug in TASK-6345…6350 code, stop and
report it in the Completion Note (do not fix code outside this task's file).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/roost/test_peer_consultation_flow.py` | CREATE | three integration tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `5a3d71b5bd` (origin/dev, 2026-12-11). Dependency symbols are marked *(dep)*.

### Verified Imports
```python
from navigator_auth.abac.policies.evaluator import PolicyEvaluator     # used by tests/registry/test_register_db_bot_policies.py:17
from navigator_eventbus import EventBus                                # used by tests/roost/test_codec_bus.py:7
from parrot.auth.context import _pctx_var                              # auth/context.py:33
from parrot.auth.permission import build_principal_context             # auth/permission.py:176
from parrot.bots.abstract import AbstractBot                           # used by tests/roost/test_gate_ls3_directory_lookup.py:5
from parrot.registry import AgentRegistry                              # registry/__init__.py:2
from parrot.roost.carriers.bus import EventBusCarrier                  # roost/carriers/bus.py:21 (kind = CarrierKind.NETWORK)
from parrot.roost.carriers.inprocess import InProcessCarrier           # roost/carriers/inprocess.py:22
from parrot.roost.directory import InterAgentGrant, RoostAgentConfig   # roost/directory.py:22,28
from parrot.roost.endpoint import RoostFailure                         # roost/endpoint.py:63
from parrot.roost.messages import AgentAddress                         # roost/messages.py:42
from parrot.roost.performatives import CarrierKind, FailureCode        # roost/performatives.py
from parrot.roost.hosting import build_bot_endpoint                    # (dep) TASK-6348
from parrot.roost.peers import PeerToolkit                             # (dep) TASK-6350
```

### Existing Signatures to Use
```python
# registry/registry.py
AgentRegistry(agents_dir=...)                                           # as test_gate_ls3_directory_lookup.py:18
registry.register(name, FactoryClass, roost=RoostAgentConfig(...))     # line 616
registry._evaluator = PolicyEvaluator()                                 # real PDP, as test_register_db_bot_policies.py:37
registry.register_db_bot_policies(name, {"permissions": [ {...rule...} ]}) -> int   # line 546
# rule shape: {"action": "agent:chat", "roles": ["hr_admin"]} — PolicyRuleConfig.roles (auth/models.py:34-55);
# navigator-auth matches rule roles against ctx.userinfo["roles"] (navigator_auth/abac/policies/resource_policy.py:114),
# which to_eval_context fills from session.roles (auth/permission.py:219-237).

# roost/carriers/bus.py
class EventBusCarrier(Carrier):  kind = CarrierKind.NETWORK              # line 21-24
    def __init__(self, bus: EventBus, *, topic_prefix="roost", dlq_topic="roost.dlq", codec=None, dedup_size=10_000)
# bus = EventBus(transport="memory")                                    # test_codec_bus.py:118-119 (see its setup/teardown)

# (dep) hosting / peers
build_bot_endpoint(agent, *, registry, carriers, wake_timeout=60.0) -> Optional[RoostEndpoint]
PeerToolkit(endpoint, *, allowed_peers=None, timeout=60.0); await find_peers(query); await ask_peer(peer, question, capability=None)
RoostEndpoint.query(question, *, receiver, timeout=None, ..., capability=None)       # (dep) TASK-6347
```

### Does NOT Exist
- ~~`parrot.roost.testing`~~ / ~~shared Roost fixtures in `tests/roost/conftest.py` for registries~~ — build them in the test module.
- ~~`PolicyEvaluator.add_policy`~~ — load rules through `register_db_bot_policies` (it also records `has_agent_policy`).
- ~~`EventBusCarrier.kind == SAME_HOST`~~ — it is `NETWORK`; the advert carrier must say `NETWORK` too.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/roost/test_peer_consultation_flow.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.register",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.register_db_bot_policies",
    "sym:packages/ai-parrot/src/parrot/roost/carriers/bus.py#EventBusCarrier",
    "sym:packages/ai-parrot/src/parrot/roost/carriers/inprocess.py#InProcessCarrier"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Two registry entries: `assistant` (caller; `grant=InterAgentGrant(scopes=["hr.*"])`, capability
  `assistant.chat`) and `workday-agent` (peer; capability `hr.people`, `backing="llm_backed"`).
  Only `workday-agent` gets a policy: `{"action": "agent:chat", "roles": ["hr_admin"]}`.
- Stub bots: `SimpleNamespace(name=..., tool_manager=MagicMock(), ask=AsyncMock(...))`; the peer's
  `ask` side effect records the `permission_context` it receives and returns an object with
  `to_text()` and `usage.total_tokens`.
- Publish the user identity the way a tool call does: `token = _pctx_var.set(pctx)` … `finally:
  _pctx_var.reset(token)` around the toolkit calls and the direct query.
- Use distinct user ids per test (the evaluator caches decisions per user, spec §7).
- Always stop both endpoints and close the carrier (and the bus) in `finally`.

---

## Implementation Blueprint

### Steps (in order)
1. Write the module helpers (`_registry`, `_bots`, `_endpoints`) — *why*: the three tests share one topology.
2. Write the three tests; run the Validation Commands.

### `packages/ai-parrot/tests/roost/test_peer_consultation_flow.py` (CREATE)
```python
"""Governed peer consultation end to end: the Workday double key (FEAT-1009 integration)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from navigator_auth.abac.policies.evaluator import PolicyEvaluator

from parrot.auth.context import _pctx_var
from parrot.auth.permission import build_principal_context
from parrot.bots.abstract import AbstractBot
from parrot.registry import AgentRegistry
from parrot.roost.carriers.inprocess import InProcessCarrier
from parrot.roost.directory import InterAgentGrant, RoostAgentConfig
from parrot.roost.endpoint import RoostFailure
from parrot.roost.hosting import build_bot_endpoint
from parrot.roost.messages import AgentAddress
from parrot.roost.peers import PeerToolkit
from parrot.roost.performatives import CarrierKind, FailureCode

WORKDAY_RULES = {"permissions": [{"action": "agent:chat", "roles": ["hr_admin"]}]}


class _DummyBot(AbstractBot):
    """Registration-only bot class."""


def _registry(tmp_path: Path, carrier: CarrierKind) -> AgentRegistry:
    registry = AgentRegistry(agents_dir=tmp_path / "agents")
    registry.register("assistant", _DummyBot, roost=RoostAgentConfig(
        capabilities=["assistant.chat"], carrier=carrier, grant=InterAgentGrant(scopes=["hr.*"])))
    registry.register("workday-agent", _DummyBot, roost=RoostAgentConfig(
        capabilities=["hr.people"], keywords=["employee"], carrier=carrier))
    registry._evaluator = PolicyEvaluator()
    assert registry.register_db_bot_policies("workday-agent", WORKDAY_RULES) == 1
    return registry


def _bots() -> tuple[SimpleNamespace, SimpleNamespace, list]:
    seen: list = []

    async def peer_ask(prompt, permission_context=None, **kwargs):
        seen.append(permission_context)
        return SimpleNamespace(to_text=lambda: "Ana earns 10", usage=SimpleNamespace(total_tokens=3))

    caller = SimpleNamespace(name="assistant", tool_manager=MagicMock(), ask=AsyncMock())
    peer = SimpleNamespace(name="workday-agent", tool_manager=MagicMock(), ask=AsyncMock(side_effect=peer_ask))
    return caller, peer, seen


@pytest.mark.asyncio
async def test_workday_agent_hidden_and_refused_without_role(tmp_path: Path) -> None:
    # FILL IN: in-process topology via build_bot_endpoint for both bots (start both); pctx without hr_admin on
    #   _pctx_var; PeerToolkit(caller_ep, allowed_peers=["hr.*"]).find_peers("hr.people") == [];
    #   ask_peer("workday-agent", "q") == {"status": "unavailable"}; a direct caller_ep.query("q",
    #   receiver=AgentAddress(name="workday-agent"), capability="hr.people", timeout=2.0) raises RoostFailure with
    #   code POLICY and detail "not available"; the peer's ask was never awaited — AC 3, AC 5, AC 6
    raise NotImplementedError


@pytest.mark.asyncio
async def test_workday_agent_answers_with_role(tmp_path: Path) -> None:
    # FILL IN: same topology; pctx with roles {"hr_admin"}; find_peers returns workday-agent/hr.people with
    #   locality "in_process"; ask_peer -> {"status": "ok", "answer": "Ana earns 10", ...}; seen[0] is a
    #   PermissionContext whose session.user_id is the caller's — AC 4, AC 7
    raise NotImplementedError


@pytest.mark.asyncio
async def test_peer_over_bus_carrier_keeps_identity(tmp_path: Path) -> None:
    # FILL IN: registry with carrier=CarrierKind.NETWORK; one EventBusCarrier(EventBus(transport="memory")) shared by
    #   both endpoints under CarrierKind.NETWORK (follow tests/roost/test_codec_bus.py:118-140 for bus setup and
    #   teardown); with hr_admin, ask_peer answers and seen[0] is a rebuilt PermissionContext (not a str) carrying the
    #   caller's user_id, tenant_id and roles — AC 8
    raise NotImplementedError
```
**Why this shape**: the registry, policy and endpoints are all real, so the tests exercise both keys
and the codec exactly as production does; only the LLM is stubbed.

### FILL IN checklist
- [ ] `test_workday_agent_hidden_and_refused_without_role` — bounded by AC 3/AC 5/AC 6
- [ ] `test_workday_agent_answers_with_role` — bounded by AC 4/AC 7
- [ ] `test_peer_over_bus_carrier_keeps_identity` — add the `EventBus` / `EventBusCarrier` imports; bounded by AC 8

---

## Acceptance Criteria

- [ ] The three integration tests pass with the real `PolicyEvaluator`.
- [ ] AC 3 / AC 6 hold end to end: hidden from discovery, `unavailable` from the toolkit, `failure(POLICY)` with `not available` on a direct query, LLM not woken.
- [ ] AC 7 / AC 8 hold end to end: the peer turn sees the caller's `PermissionContext`, also over the bus carrier.
- [ ] `ruff check packages/ai-parrot/tests/roost/test_peer_consultation_flow.py` is clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/roost/test_peer_consultation_flow.py -q`

---

## Test Specification

`test_workday_agent_hidden_and_refused_without_role`, `test_workday_agent_answers_with_role`,
`test_peer_over_bus_carrier_keeps_identity` (block above).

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
9. **Close the task** with `parrot sdd task close TASK-6351 roost-governed-peer-consultation verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6351
- Feature: roost-governed-peer-consultation
- Implementation SHA: 94e8b26fc6e7ab43ffaffbef95c2eb6689fe96ef
- Closed at (UTC): 2026-12-11T16:36:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 395.0s · Tokens: n/a |
