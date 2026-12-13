# TASK-5924: Manager callback registry, tier-event dispatch and per-policy NOTIFY action

**Feature**: FEAT-940 — HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition
**Spec**: `sdd/specs/hitl-interaction-actions-callbacks.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5920, TASK-5921, TASK-5922
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3, first of five serialized manager tasks (5924 → 5925 → 5926 → 5927 → 5928, all edit
`manager.py`). This one builds the dispatch machinery: `register_policy` copies tier/policy callbacks into an
in-memory registry keyed by `(policy_id, level)` (callables never travel to Redis), `_emit` keeps feeding the
manager-wide `on_event` subscriber unchanged and additionally maps each emission to one `HitlTierEvent` that it
hands to the resolved callback as a detached, best-effort task. It also emits the missing start event and lets a
policy carry its own `NotifyConfig`.

---

## Scope

**Ladder**: R7 (Module 3, part 1 of 5) · reuses `_emit` (verified: `manager.py:113`), `register_policy` (verified: `manager.py:99`) · est. ~90 of the module's ~250 LOC

- `__init__`: add `_tier_callbacks`, `_policy_callbacks`, `_policy_actions`, `_callback_tasks`.
- `register_policy(policy, *, notify=None)`: registry + per-policy `NotifyAction(notify_cfg=notify)`; re-registering replaces all three; warn when a policy with callbacks has a UUID `policy_id`.
- `_emit(event_name, payload, interaction=None)` + `_resolve_tier_callback`, `_to_tier_event`, `_run_tier_callback`, and a private
  `_tier_name(interaction, level)` helper (TASK-5925/5927 reuse it to fill `tier_name` on the `HitlTierEvent` payloads they build).
- Pass `interaction=interaction` at all nine existing `self._emit(` call sites.
- `_resolve_interaction_policy`: emit `hitl.tier.entered` with `cause="start"` right after the starting tier is seeded.
- `_escalate_to_next_tier` action lookup: use `self._policy_actions[policy_id]` for a NOTIFY tier when present.
- Add shared fixtures to `tests/human/conftest.py`; append callback tests to `test_tier_callbacks.py`.

**NOT in scope** (later manager tasks — do not start them here): atomic result claim and terminal-path guards
(TASK-5925, 5926); `hitl.tier.decided`, `hitl.interaction.cancelled`, the final requester notice (TASK-5925 emits
cancelled, TASK-5927 the decisions/notice); the manual source-tier `advanced(cause="reject")` (TASK-5928).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | registry, `_emit(interaction=)`, helpers, start emission, per-policy NOTIFY action |
| `packages/ai-parrot/tests/human/conftest.py` | MODIFY | `tier_events`, `FakeHumanChannel`, `InMemoryRedis`, `hitl_manager` fixtures (additive only) |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | MODIFY | dispatch / mapping / registry tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# manager.py — existing
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional   # line 8 (extend with Set, Tuple)
from uuid import uuid4                                  # line 9 (extend with UUID)
from .actions.notify import NotifyAction                # line 13 (extend with NotifyConfig — TASK-5922)
from .events import (HitlChainExhaustedEvent, HitlTierActionExecutedEvent, HitlTierActionFailedEvent,
                     HitlTierAdvancedEvent, HitlTierEnteredEvent)   # lines 17-23 (extend with HitlTierEvent, TierCallback — TASK-5920)
from .models import (ConsensusMode, EscalationActionType, EscalationPolicy, HumanInteraction, HumanResponse,
                     InteractionResult, InteractionStatus, Severity, TimeoutAction)   # lines 24-34
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/manager.py
class HumanInteractionManager:                                            # line 51
    def __init__(self, channels=None, redis_url=None, reject_detector=None, on_event=None)   # line 73
        self._actions: Dict[EscalationActionType, Any] = {TICKET: TicketAction(), NOTIFY: NotifyAction()}   # line 87
        self._policies: Dict[str, EscalationPolicy] = {}                 # line 91
        self._on_event: Optional[Callable[[str, Any], Awaitable[None]]] = on_event   # line 93 (anchor)
    def register_policy(self, policy: EscalationPolicy) -> None:          # line 99
    async def _emit(self, event_name: str, payload: Any) -> None:          # line 113 — awaits self._on_event, logs exceptions
    async def _resolve_interaction_policy(self, interaction) -> None:      # line 378 — seeds starting tier; anchor line 420:
            interaction.timeout = starting_tier.timeout                   # line 420 (last line of the seeding block)
    async def _escalate_to_next_tier(self, interaction, channel, cause="timeout", _depth=0) -> None   # line 961
        if next_tier.action_type in self._actions:                        # line 1094
            action = self._actions[next_tier.action_type]                 # line 1095 (anchor)
# the nine `self._emit(` call sites: lines 306, 932, 1014, 1036, 1063, 1106, 1117, 1134, 1147
# (each is inside a method whose local variable is named `interaction`)

# packages/ai-parrot/src/parrot/human/events.py — payload fields used by the mapping
HitlTierEnteredEvent(interaction_id, policy_id, tier_level: int, cause: str)          # line 37
HitlTierAdvancedEvent(interaction_id, policy_id, from_level: int, to_level: int, cause: str)   # line 59
HitlTierActionExecutedEvent(interaction_id, policy_id, tier_level, kind, action_metadata)      # line 81
HitlTierActionFailedEvent(interaction_id, policy_id, tier_level, kind, reason: str)
HitlChainExhaustedEvent(interaction_id, policy_id)
HitlTierEvent / TierCallback                                              # TASK-5920
# packages/ai-parrot/src/parrot/human/models.py — TASK-5921
EscalationTier.on_event / EscalationPolicy.on_event  (async callable or None, excluded from dumps)
# packages/ai-parrot/src/parrot/human/actions/notify.py — TASK-5922
NotifyConfig; NotifyAction(notify_cfg=NotifyConfig | dict)
# packages/ai-parrot/tests/human/conftest.py
def notify_log(monkeypatch):                                              # line 11 — keep untouched
```

### Does NOT Exist
- ~~`HumanInteractionManager._tier_callbacks` / `_policy_callbacks` / `_policy_actions` / `_callback_tasks`~~ — created here
- ~~a `hitl.tier.entered` emission for the starting tier~~ — added here (`cause="start"`)
- ~~`HumanInteractionManager.unregister_policy`~~ — not in the spec; do not add
- ~~serializing `NotifyConfig` onto a model~~ — it lives only in `_policy_actions` (may hold credentials)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/conftest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_tier_callbacks.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.register_policy",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._emit",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._resolve_interaction_policy",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._escalate_to_next_tier",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlTierEnteredEvent",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlTierAdvancedEvent",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlTierActionExecutedEvent",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlTierActionFailedEvent",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlChainExhaustedEvent"
  ]
}
```

---

## Implementation Notes

### Event mapping (spec §7, binding)
| Emission | `kind` | `tier_level` | extra |
|---|---|---|---|
| `hitl.tier.entered` | `entered` | payload `tier_level` | `cause` |
| `hitl.tier.advanced`, cause `reject` | `escalated` | payload `from_level` | `cause` |
| `hitl.tier.advanced`, cause `timeout` | `timeout` | payload `from_level` | `cause` |
| `hitl.tier.advanced`, other cause | `advanced` | payload `from_level` | `cause` |
| `hitl.tier.action_executed` | `action_executed` | payload `tier_level` | `action_metadata` = payload's |
| `hitl.tier.action_failed` | `action_failed` | payload `tier_level` | `action_metadata` = `{"reason": payload.reason}` |
| `hitl.chain.exhausted` | `exhausted` | `interaction.current_tier_level` | |
| `hitl.tier.decided` / `hitl.interaction.cancelled` | payload is already a `HitlTierEvent` — return it | | |

`tier_name` = name of the tier with that level in `interaction.policy.tiers` (None when absent); `originator`,
`source_agent`, `question` come from the interaction. **Resolve the callback by `event.tier_level`**, never by the
interaction's cursor (a transition leaving tier 1 belongs to tier 1's callback even after the cursor moved).

### Key Constraints
- `_emit` never raises and never awaits the tier callback: `asyncio.create_task`, keep the task in
  `self._callback_tasks`, `add_done_callback(self._callback_tasks.discard)` so it is not garbage-collected (spec §7).
- The manager-wide `on_event` path keeps its current await semantics, names and payload types (AC10).
- UUID warning: `UUID(policy.policy_id)` parses ⇒ `self.logger.warning(...)` only when the policy or a tier has a callback.
- Existing tests in `test_tier_events.py` call `_escalate_to_next_tier` directly (no start emission) and keep passing unchanged.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the imports (typing `Set, Tuple`; `UUID`; `NotifyConfig`; `HitlTierEvent, TierCallback`) — *why*: new attributes and helpers.
2. Add the four registries in `__init__` after line 93 — *why*: spec §3 Module 3 skeleton.
3. Replace `register_policy` — *why*: copy callbacks, per-policy notify action, UUID warning.
4. Replace `_emit` and add the three helpers right after it — *why*: one emission point, best-effort dispatch.
5. Add `interaction=interaction` to the nine `self._emit(` calls — *why*: without it no callback can resolve.
6. Add the start emission after line 420 — *why*: AC3 second sentence, `test_callback_fires_entered_on_start`.
7. Use the per-policy NOTIFY action at line 1095 — *why*: AC12.
8. Add the conftest fixtures and the tests — *why*: spec §4 M3 rows listed in the FILL IN checklist.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        self._on_event: Optional\[Callable\[\[str, Any\], Awaitable\[None\]\]\] = on_event' manager.py)
# AFTER — insert below that line (verified: manager.py:93)
        self._tier_callbacks: Dict[Tuple[str, int], TierCallback] = {}
        self._policy_callbacks: Dict[str, TierCallback] = {}
        self._policy_actions: Dict[str, NotifyAction] = {}
        self._callback_tasks: Set[asyncio.Task] = set()

# REPLACE register_policy (verified: manager.py:99, occurrences: 1) with:
    def register_policy(self, policy: EscalationPolicy, *, notify: Optional[NotifyConfig] = None) -> None:
        """Register the policy, its tier/policy callbacks and, when ``notify`` is given, a
        ``NotifyAction(notify_cfg=notify)`` used for this policy's NOTIFY tiers instead of the
        process-wide action. Re-registering the same ``policy_id`` replaces all three.
        Logs a warning when the policy has a callback and ``policy_id`` parses as a UUID
        (a random id differs between gunicorn workers)."""
        pid = policy.policy_id
        self._policies[pid] = policy
        for key in [k for k in self._tier_callbacks if k[0] == pid]:
            del self._tier_callbacks[key]
        self._policy_callbacks.pop(pid, None)
        self._policy_actions.pop(pid, None)
        # FILL IN: store tier.on_event under (pid, tier.level) for every tier that has one; store policy.on_event;
        #   store NotifyAction(notify_cfg=notify) when notify is not None; warn (self.logger.warning) when any
        #   callback was stored and UUID(pid) parses — bounded by the docstring above and spec §7 Known Risks

# REPLACE `_emit` (verified: manager.py:113, occurrences: 1) with the version below and add the helpers after it:
    async def _emit(self, event_name: str, payload: Any,
                    interaction: Optional[HumanInteraction] = None) -> None:
        """Emit to the manager-wide subscriber (unchanged) and schedule the tier callback.

        When ``interaction`` is given and a callback resolves for (policy_id, event tier level),
        build a ``HitlTierEvent`` and run the callback as a detached task. Never raises.
        """
        if self._on_event is not None:
            try:
                await self._on_event(event_name, payload)
            except Exception:
                self.logger.exception("HITL event subscriber raised for event %r", event_name)
        if interaction is None:
            return
        try:
            event = self._to_tier_event(event_name, payload, interaction)
            callback = self._resolve_tier_callback(interaction.policy_id, event.tier_level) if event else None
            if callback is not None:
                task = asyncio.create_task(self._run_tier_callback(callback, event))
                self._callback_tasks.add(task)
                task.add_done_callback(self._callback_tasks.discard)
        except Exception:
            self.logger.exception("HITL tier callback dispatch failed for event %r", event_name)

    def _resolve_tier_callback(self, policy_id: Optional[str], level: int) -> Optional[TierCallback]:
        """Tier callback, else policy callback, else ``None``."""
        if not policy_id:
            return None
        return self._tier_callbacks.get((policy_id, level)) or self._policy_callbacks.get(policy_id)

    def _to_tier_event(self, event_name: str, payload: Any,
                       interaction: HumanInteraction) -> Optional[HitlTierEvent]:
        """Map an emission to a ``HitlTierEvent`` (table in spec §7). ``None`` for unknown names."""
        if isinstance(payload, HitlTierEvent):
            return payload
        # FILL IN: the mapping table of this task's Implementation Notes; return None for unknown names
        #   — bounded by spec §7 "Event mapping"; tier_name via self._tier_name(interaction, level)

    @staticmethod
    def _tier_name(interaction: HumanInteraction, level: int) -> Optional[str]:
        """Name of the tier with ``level`` in the interaction's policy, or ``None``."""
        policy = interaction.policy
        if policy is None:
            return None
        return next((tier.name for tier in policy.tiers if tier.level == level), None)

    async def _run_tier_callback(self, callback: TierCallback, event: HitlTierEvent) -> None:
        """Await ``callback(event)``; catch and log any exception with interaction id and kind."""
        try:
            await callback(event)
        except Exception:
            self.logger.exception("HITL tier callback failed (interaction=%s, kind=%s)",
                                  event.interaction_id, event.kind)

# AFTER — insert below `            interaction.timeout = starting_tier.timeout` (verified: manager.py:420, occurrences: 1)
            await self._emit(
                "hitl.tier.entered",
                HitlTierEnteredEvent(interaction_id=interaction.interaction_id, policy_id=interaction.policy_id,
                                     tier_level=starting_tier.level, cause="start"),
                interaction=interaction,
            )

# REPLACE `            action = self._actions[next_tier.action_type]` (verified: manager.py:1095, occurrences: 1) with:
            action = self._actions[next_tier.action_type]
            if next_tier.action_type == EscalationActionType.NOTIFY and interaction.policy_id in self._policy_actions:
                action = self._policy_actions[interaction.policy_id]
```
At each of the nine `self._emit(` calls add a final keyword argument `interaction=interaction,` — re-grep
`grep -n "self._emit(" manager.py` first (expected lines 306, 932, 1014, 1036, 1063, 1106, 1117, 1134, 1147).
**Why this shape**: the skeleton's signatures are verbatim (spec §3 Module 3). `_to_tier_event` returning a
`HitlTierEvent` payload as-is is how the two new emissions (TASK-5925, 5927) reach callbacks without a second model.

### `packages/ai-parrot/tests/human/conftest.py` (MODIFY — append only; do not touch `notify_log`)
```python
# AFTER the end of `notify_log` (verified: conftest.py:11 is its def line, occurrences: 1) append:
class FakeHumanChannel:
    """Records send_interaction / send_notification calls; delivers successfully."""

    def __init__(self) -> None:
        self.sent: list = []
        self.notifications: list = []

    async def send_interaction(self, interaction, human_id) -> bool:
        self.sent.append((interaction.interaction_id, human_id))
        return True

    async def send_notification(self, recipient, message) -> None:
        self.notifications.append((recipient, message))

    async def register_response_handler(self, callback) -> None:
        return None

    async def register_cancel_handler(self, callback) -> None:
        return None


class InMemoryRedis:
    """Minimal async Redis stand-in: get / set(nx, ex) / setex / publish / delete / close."""
    # FILL IN: dict-backed store; set(key, value, nx=False, ex=None) returns True when written and None when
    #   nx=True and the key exists (redis-py semantics); setex(key, ttl, value); publish records (channel, message)
    #   in self.published; delete(*keys); close() no-op — bounded by the redis.asyncio call shapes used in manager.py


@pytest.fixture
def tier_events():
    """A recording async tier callback; recorded events are in ``tier_events.events``."""
    events: list = []

    async def _record(event):
        events.append(event)

    _record.events = events
    return _record


@pytest.fixture
def hitl_manager():
    """A HumanInteractionManager on an InMemoryRedis with one FakeHumanChannel registered as "fake"."""
    from parrot.human.manager import HumanInteractionManager

    manager = HumanInteractionManager(channels={"fake": FakeHumanChannel()})
    manager._redis = InMemoryRedis()
    return manager
```

### `packages/ai-parrot/tests/human/test_tier_callbacks.py` (MODIFY — append)
```python
async def _drain() -> None:
    """Let detached callback tasks run."""
    import asyncio
    for _ in range(3):
        await asyncio.sleep(0)

# FILL IN: test_callback_resolution_order — tier callback wins over the policy callback; neither ⇒ no task (AC8)
# FILL IN: test_callback_fires_entered_on_start — request_human_input_async on a registered policy ⇒ one
#   `entered` with cause "start" at the starting level (AC3)
# FILL IN: test_to_tier_event_mapping — parametrize every row of the mapping table, incl. tier_name lookup (AC1)
# FILL IN: test_callback_exception_is_swallowed — raising callback; the result still resolves; caplog has the
#   interaction id and kind (AC9)
# FILL IN: test_slow_callback_does_not_block_result — NOTIFY hand-off with a callback awaiting a never-set Event:
#   the pending future is done while the callback task is still pending (AC9)
# FILL IN: test_on_event_still_receives_legacy_events — manager-wide subscriber gets the same names/payload types (AC10)
# FILL IN: test_callback_fires_action_and_exhausted — NOTIFY ⇒ action_executed; failing backend ⇒ action_failed;
#   end of chain ⇒ exhausted (AC1) — exhausted is emitted by the current code here; TASK-5926 moves it after the claim
# FILL IN: test_per_policy_notify_action — two policies with different NotifyConfig use their own backend; a policy
#   without one uses manager._actions[NOTIFY] (AC12)
# FILL IN: test_uuid_policy_id_with_callback_warns — EscalationPolicy(name=..., on_event=cb) (uuid id) ⇒ warning
```

### FILL IN checklist
- [ ] `register_policy` body — bounded by its docstring and AC8/AC12
- [ ] `_to_tier_event` mapping — bounded by spec §7 Event mapping
- [ ] `InMemoryRedis` — bounded by the redis.asyncio call shapes in `manager.py`
- [ ] nine tests in `test_tier_callbacks.py` — bounded by spec §4 M3 rows named above

---

## Acceptance Criteria

- [ ] AC1 (mapping part), AC3 (start emission), AC8, AC9, AC10, AC12 covered by passing tests
- [ ] Existing `register_policy(policy)` calls keep working (AC28)
- [ ] `test_tier_events.py`, `test_user_notifications.py`, `test_advance_chain_failure.py` and `test_human_manager.py` still pass
- [ ] `ruff check` clean on the three files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_events.py -q`
- `pytest packages/ai-parrot/tests/human/test_user_notifications.py -q`
- `pytest packages/ai-parrot/tests/human/test_advance_chain_failure.py -q`
- `pytest packages/ai-parrot/tests/test_human_manager.py -q`

---

## Test Specification

See the conftest and test blocks above.

---

## Agent Instructions

1. **Work in the feature worktree** `feat-FEAT-940-hitl-interaction-actions-callbacks`
   (`parrot sdd worktree ensure --slug hitl-interaction-actions-callbacks --feature-id FEAT-940`) — never on `dev`.
2. Read the spec (§2 Overview, §3 Module 3, §7 Patterns + Known Risks) and check `Depends-on` in the per-spec index.
3. Verify the Codebase Contract before writing code; fix a stale entry in this file first.
4. Mark the task `in-progress`, implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the files listed above; close with `parrot sdd task close TASK-5924 hitl-interaction-actions-callbacks verified`
   (from inside a worktree use `scripts/sdd/close_task.sh`), fill in the Completion Note, commit the SDD state.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**:

**Deviations from spec**: none | describe if any

Delivered by the coder seat and merged by the engine; reviewed against the task.
Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 530s · Tokens: n/a
Review: coder-review:e7cdaa75c399d4b7670290dc

**Verification is partial.** The merge-tier gate returned `failed` (fail-closed), not green: 143 passed, 0 failed, 1 skipped;
the skip is the module-level skip in `tests/agents/test_expense_approval.py`
(`agents/expense_approval.py` is absent until TASK-5931), whose junit testcase cannot be mapped to a node id
(issue:b4c8d0c4c57b). The engine's task-tier gate ran before merge.

**Re-verified at eb630b7b73** (after TASK-5931): merge-tier validation `8be53e1d:TASK-5931:merge` ran the spec's
whole test contract with outcome `completed` — 180 passed, 0 failed, 0 skipped. Verification raised from partial to verified.
