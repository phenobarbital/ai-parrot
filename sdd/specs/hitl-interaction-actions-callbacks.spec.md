---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations, agents]
tags: [hitl, escalation, callbacks, audit, notify, msteams]
docs:
  policy: required
  pages: [wiki/integrations/hitl-tier-callbacks.md]
  api_modules: [parrot.human.models, parrot.human.events, parrot.human.approval, parrot.human.bootstrap, parrot.human.actions.notify]
---

# Feature Specification: HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition

**Feature ID**: FEAT-940
**Date**: 2026-12-02
**Author**: Jesus Lara (with Claude)
**Status**: approved
**Target version**: TBD (next minor)

---

## 1. Motivation & Business Requirements

### Problem Statement

A multi-tier Human-in-the-Loop agent (reference: `agents/expense_approval.py`) can dispatch a
tier action (an MS Teams adaptive card to the Tier 1 approver) and wait for the answer, but:

1. **No per-agent hook on what happens to a tier.** When the approver approves, rejects or
   escalates — or the tier times out — the agent author has nowhere to attach code. Audit
   persistence is a per-agent concern and must be configurable where the tier is built. The
   manager has one process-wide `on_event` subscriber, and it emits nothing when a human
   *decides* (`receive_response` resolves the result without calling `_emit`).
2. **The person who triggered the HITL never gets a final confirmation.** The manager tells the
   originator "your case was escalated" and "no answer in time", but nothing when the request is
   approved or rejected.
3. **Defining a multi-tier HITL agent takes ~590 lines of mostly boilerplate**: a notify config
   builder (`_notify_cfg`), an approval tool base class (`_TeamsApprovalToolBase`), Teams channel
   bootstrap, policy registration and tool wiring, plus values that should have defaults.

### Goals

- G1. A tier (or a policy, as default for its tiers) accepts an **async in-process callback**
  that receives one typed event on every tier transition: entered, approved, rejected, manually
  escalated, timed out, advanced, action executed, action failed, chain exhausted, cancelled.
- G2. The manager **emits decision events** (approved / rejected) for APPROVAL interactions, and
  a cancellation event. Only literal boolean decisions qualify; a consensus conflict is never
  reported as approval or rejection.
- G3. Callbacks are **best-effort**: scheduled after the decision is resolved, never awaited by
  the flow; an exception is logged and changes nothing.
- G4. The requester receives, on MS Teams through the Teams HITL bot, the existing interim
  notices plus a **final approved / rejected notice**, or a neutral no-consensus notice for a
  completed approval with conflicting votes; the address is the email of their authenticated
  session, resolved server-side. Only the winning terminal transition schedules the notice.
- G5. Tier factories with defaults (300 s for interactive tiers), automatic level numbering and a
  stable `policy_id`.
- G6. `from parrot.human.actions.notify import NotifyConfig` gives a ready-to-use, env-driven
  config; notify configuration is **per policy**.
- G7. A channel-agnostic approval tool (BLOCK and SUSPEND) in core `parrot.human` replaces
  `_TeamsApprovalToolBase`; one bootstrap call replaces the hand-written `configure()` wiring.
- G8. `ExpenseApprovalAgent` is rebuilt on these primitives: Tier 1 Teams card to
  `jlara@trocglobal.com` (escalates on timeout or manual Escalate), Tier 2 Teams card to
  `jleon@trocglobal.com`, Tier 3 one-way email to both; requester confirmation by Teams; a
  callback that logs `info` on approval and `warning` on rejection; model `gemini-3.6-flash`;
  both approval tools kept.

### Non-Goals (explicitly out of scope)

- Changing the default of the existing `EscalationTier.timeout` field (stays 3600 s).
- Changing the Teams adaptive card, the consensus logic or the suspend/resume protocol.
- Durable callback/notification delivery or exactly-once transport delivery across process
  crashes. This feature guarantees one terminal result and at-most-once scheduling of its
  side effects during the result's retention window; delivery remains best-effort.
- Option B (subscribers on the manager-wide `on_event` instead of tier callbacks) and Option C
  (event bus) were rejected in the brainstorm — see
  `sdd/proposals/hitl-interaction-actions-callbacks.brainstorm.md`.
- Deferred: `hitl-decision-events-choice-types` — decision events for single-choice and
  multi-choice (then form / free-text) interactions; agreed follow-up once the APPROVAL events
  are in place.
- Deferred: `hitl-audit-postgres-persistence` — the stated next step; the callback is the seam,
  the table and writer are a follow-up feature.
- Deferred: `hitl-callback-by-reference` — string / import-path callbacks that survive
  serialization; justified only if policies must be defined outside Python code.
- Deferred: `hitl-strict-callbacks` — awaited or failing-closed callbacks; justified by a
  compliance requirement that a decision must not take effect unaudited.
- Deferred: `hitl-eventbus-publication` — Option C; justified when a consumer in another process
  needs the lifecycle stream.
- Deferred: `hitl-approval-mixin` — declarative class-attribute mixin for `Agent`; justified once
  several agents share the bootstrap pattern.
- Deferred: `hitl-requester-email-from-llm` — letting the LLM copy the requester email from the
  prompt's user context; not needed because the session email is reachable server-side (§8 Q14).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:666e5c852cd60c7dcd3996377e25e049a36140b09246b50d975ea6dcd8fd3ff2 evaluation_digest=sha256:e6f5b87ec30208cde1117395f4758ab4b9d61d92bd24b384b450f9768b98a7f9 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Tier-attached lifecycle hooks with a manager-side hook registry** (brainstorm Option A).

`EscalationTier` and `EscalationPolicy` gain an optional `on_event` async callback. The tier
model travels to Redis inside the interaction, so the callable is excluded from serialization;
`HumanInteractionManager.register_policy()` copies the callbacks into an in-memory registry
keyed by `(policy_id, tier level)`, with the policy callback as default. `_emit()` stays the
single emission point: it keeps feeding the manager-wide `on_event` subscriber and additionally
translates each emission into one `HitlTierEvent`, which it hands to the resolved callback as a
detached task. Emissions are added for the starting tier, boolean decision reached, interaction
cancelled, and the missing source-tier manual advance. Callback lookup uses the mapped event's
tier level, so a transition leaving tier 1 is delivered to tier 1's callback even after the
interaction cursor moves to tier 2.

When an APPROVAL interaction completes, the manager sends the final notice through the existing
`_notify_originator()` path. `consolidated_value is True` means approved and `is False` means
rejected. A conflict dictionary preserves the existing consensus result, emits no decision
event, and produces a neutral no-consensus notice. No truthiness conversion is permitted.

**Terminal ownership.** `_persist_result()` atomically creates the existing Redis result key
with `SET ... NX EX 86400` and returns whether this caller won. Every terminal path must use
that result before resolving a waiter, publishing rehydration, or scheduling terminal events
and notices. An early `get_result()` check avoids known late responses but is not the concurrency
guard. Losing attempts preserve the stored winner and cannot emit another terminal outcome.
This applies across workers and to approval, cancellation, timeout, and terminal hand-off races.
Callbacks and notices remain best-effort after persistence; a process crash can prevent delivery.

Authoring is simplified by `EscalationTier.interact()` / `EscalationTier.notify()` factories,
`EscalationPolicy.build()` (numbers the tiers, derives a stable `policy_id` from the name),
`NotifyConfig`, the generic `HumanApprovalTool`, and `setup_hitl_policy()`.

**Agent author** — declares tiers with the factories, passes a callback, instantiates
`HumanApprovalTool` twice (BLOCK / SUSPEND) and calls `setup_hitl_policy()` in `configure()`.
**Approver** — no change. **Requester** — gets interim notices (existing) and a final approved /
rejected message on Teams (or a neutral notice for conflicting votes); when the chain ends on the email tier they get the existing
"responsibles were notified" notice.

**Requester identity.** The approval tool reads the email from the authenticated session at call
time: `current_context()` returns the `RequestContext` that `AbstractBot.session(request=...)`
binds for the AgentTalk turn, and `resolve_session_email()` reads the email from that request.
It is never an LLM-supplied argument. No email ⇒ no confirmation, one warning, request proceeds.

**Multi-worker.** Every gunicorn worker runs the agent's `configure()`, so every worker holds the
registry. The key must be identical across workers, hence the stable `policy_id`.

### Component Diagram
```
agent.configure()
   └─ setup_hitl_policy(policy, notify=NotifyConfig(), tools=[...], app=app)
         ├─ setup_teams_hitl()            (only when a tier uses "teams" and it is not registered)
         ├─ manager.register_policy(policy, notify=...)
         │       ├─ _tier_callbacks[(policy_id, level)] / _policy_callbacks[policy_id]
         │       └─ _policy_actions[policy_id] = NotifyAction(notify_cfg=notify)
         └─ tool.bind_policy(policy, manager=manager)

HumanApprovalTool._execute()
   ├─ current_context() ─→ resolve_session_email(request)  ─→ originator / notify_recipient
   └─ bound_manager.request_human_input[_async](interaction, channel)

HumanInteractionManager
   _resolve_interaction_policy ──┐
   _escalate_to_next_tier ───────┤
   _handle_timeout ──────────────┼─→ _emit(name, payload, interaction)
   receive_response (decided) ───┤        ├─→ on_event(name, payload)            (unchanged)
   cancel_pending ───────────────┘        └─→ create_task(callback(HitlTierEvent))  (best-effort)
   terminal paths ─→ _persist_result(result) [atomic first writer wins]
                      └─ winner: unblock / publish → terminal event → schedule final notice
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot/human/models.py` | extends | `on_event` on tier and policy, factories, `DEFAULT_INTERACT_TIMEOUT`; stays import-light (no navconfig, no channel import) |
| `parrot/human/events.py` | extends | `HitlTierEvent`, `TierCallback` |
| `parrot/human/manager.py` | modifies | registry, `_emit(interaction=)`, lifecycle emissions, atomic terminal persistence and guarded effects, boolean/conflict notice classification, per-policy NOTIFY action |
| `parrot/human/actions/notify.py` | extends | `NotifyConfig`; `NotifyAction` accepts it |
| `parrot/auth/session_identity.py` | extends | `resolve_session_email()` next to `resolve_user_id()` |
| `parrot/human/channels/teams.py` (integrations) | uses | `setup_teams_hitl`, `TeamsHitlConfig`, `send_notification` unchanged |
| `agents/expense_approval.py` | modifies | rewritten on the new primitives |

### Data Models
```python
class HitlTierEvent(BaseModel):
    kind: Literal["entered", "approved", "rejected", "escalated", "timeout", "advanced",
                  "action_executed", "action_failed", "exhausted", "cancelled"]
    interaction_id: str
    policy_id: Optional[str]
    tier_level: int
    tier_name: Optional[str]
    cause: Optional[str]
    respondent: Optional[str]
    value: Any
    originator: Optional[str]
    source_agent: Optional[str]
    question: Optional[str]
    action_metadata: Dict[str, Any]
    timestamp: datetime

class NotifyConfig(BaseModel):
    default_provider: str
    default_from: Optional[str]
    provider_options: Dict[str, Any]
```

### New Public Interfaces
```python
EscalationTier.interact(name, targets, *, channel="teams", timeout=DEFAULT_INTERACT_TIMEOUT, on_event=None)
EscalationTier.notify(name, to, *, provider="email", cc_originator=False, subject_template=None, on_event=None)
EscalationPolicy.build(name, tiers, *, on_event=None)
HumanInteractionManager.register_policy(policy, *, notify=None)
NotifyConfig()
resolve_session_email(request, session=None)
HumanApprovalTool(...)
HumanApprovalTool.bind_policy(policy, *, manager=None)
await setup_hitl_policy(policy, *, app=None, manager=None, notify=None, tools=())
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: tier event model | R7 | Pattern of the five `Hitl*Event` models — verified: `packages/ai-parrot/src/parrot/human/events.py:37`. None carries respondent / decision / tier name: Does NOT Exist "a HITL event for decision reached" (query: `grep -n "^class " packages/ai-parrot/src/parrot/human/events.py`) | G1, G2, AC1–AC3 | 1 model, 1 type alias | ~45 |
| M2: tier/policy callbacks and builders | R7 | `EscalationTier` — verified: `models.py:278`; `EscalationPolicy` — verified: `models.py:325`. No callback field or factory: Does NOT Exist `EscalationTier.on_event` (query: `grep -n "on_event\|classmethod" packages/ai-parrot/src/parrot/human/models.py`) | G1, G5, AC4–AC7 | 2 fields, 1 validator, 3 classmethods, 1 constant | ~95 |
| M3: manager registry, emissions, final notice | R7 | `_emit` — verified: `manager.py:113`; `_notify_originator` — verified: `manager.py:1272`; `register_policy` — verified: `manager.py:99`; `_persist_result` — verified: `manager.py:226` currently overwrites with SETEX. No terminal claim or normal manual-advance emission exists. | G1–G4, G6, AC1–AC3, AC8–AC12, AC30–AC33 | registries, callback/notice helpers, lifecycle emissions, atomic result write and guards at every terminal site | ~250 |
| M4: `NotifyConfig` | R7 | `NotifyBackend.__init__` keyword set — verified: `actions/backends/notify_provider.py:64`; `navconfig.config` (declared dependency, used at `agents/expense_approval.py:71`). Does NOT Exist `parrot.human.actions.notify.NotifyConfig` (query: `grep -rn "NotifyConfig" packages/*/src`) | G6, AC13–AC14 | 1 model, 1 method, 1 normalisation in `NotifyAction.__init__` | ~55 |
| M5: session email resolver | R7 | `resolve_session_user` — verified: `packages/ai-parrot/src/parrot/auth/session_identity.py:56`; `_conf` — verified: `session_identity.py:38`. Only the user id is resolved: Does NOT Exist `resolve_session_email` (query: `grep -rn "def resolve_" packages/ai-parrot/src/parrot/auth/session_identity.py`) | G4, AC15 | 1 function | ~30 |
| M6: `HumanApprovalTool` | R7 | `AbstractTool` — verified: `packages/ai-parrot/src/parrot/tools/abstract.py:418`; wait-strategy flow of `HumanTool._execute` — verified: `tool.py:252`; `current_context` — verified: `packages/ai-parrot/src/parrot/utils/helpers.py:62`. `HumanTool` lets the LLM choose type, targets and policy, so it cannot bind a fixed policy: Does NOT Exist "a generic approval tool in `parrot.human`" (query: `grep -rn "^class .*Tool" packages/ai-parrot/src/parrot/human/`) | G4, G7, AC15–AC18, AC34 | 1 class, policy/manager binding, conflict-safe result formatting | ~180 |
| M7: `setup_hitl_policy` | R7 | `setup_teams_hitl` — verified: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:713`; `get_default_human_manager` — verified: `packages/ai-parrot/src/parrot/human/__init__.py`. Wiring exists only inline in the agent (`agents/expense_approval.py:488`): Does NOT Exist `parrot.human.bootstrap` (query: `ls packages/ai-parrot/src/parrot/human/`) | G7, AC19–AC20 | 1 function | ~75 |
| M8: lazy exports | R6 | `_LAZY_EXPORTS` — verified: `packages/ai-parrot/src/parrot/human/__init__.py:40` | G7 | dict and `__all__` entries | ~12 |
| M9: `ExpenseApprovalAgent` rewrite | R2 | M2, M4, M6, M7 of this spec; `Agent`, `register_agent` — verified: `agents/expense_approval.py:76,78` | G8, AC21–AC25 | net reduction (590 → ~230 lines) | ~230 |
| M10: wiki page | R7 | `wiki/integrations/hitl-teams-channel.md` (sibling page, exists). No page covers callbacks or builders (query: `grep -rl "EscalationPolicy" wiki`) | AC26 | 1 page | ~120 |

Totals: 10 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 1 · new 8 · deferred 7 · est. new LOC ~1090

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: tier event model | yes | fields and `kind` literals fixed in the skeleton | |
| M2: callbacks and builders | yes | field names, exclusion from dumps, validator rule, factory signatures, `policy_id` derivation fixed | |
| M3: manager | no | | lifecycle emissions and atomic terminal ownership across all result-writing paths, with ordering constraints (claim result, unblock waiter, then notify) |
| M4: `NotifyConfig` | yes | field names, env keys and defaults fixed | |
| M5: session email resolver | yes | lookup order fixed | |
| M6: `HumanApprovalTool` | yes | constructor, methods and result strings fixed | |
| M7: `setup_hitl_policy` | yes | order of steps and failure handling fixed | |
| M8: lazy exports | yes | exact names fixed | |
| M9: agent rewrite | yes | tiers, recipients, callback and model fixed in §2 and AC21–AC25 | |
| M10: wiki page | yes | sections listed in §10 | |

### Module 1: Tier event model
- **Path**: `packages/ai-parrot/src/parrot/human/events.py`
- **Responsibility**: the single payload delivered to tier callbacks, and the callback type.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/events.py  (modifies; append before `__all__ = [`  — verified: events.py:140)
  TierEventKind = Literal[
      "entered", "approved", "rejected", "escalated", "timeout", "advanced",
      "action_executed", "action_failed", "exhausted", "cancelled",
  ]

  class HitlTierEvent(BaseModel):
      """One tier transition, as delivered to a tier/policy ``on_event`` callback.

      ``tier_level`` is the level the transition happened on (0 when no tier applies).
      ``respondent`` and ``value`` are set for ``approved`` / ``rejected`` only.
      ``cause`` carries the manager's cause string for ``entered`` / ``advanced`` /
      ``escalated`` / ``timeout``; ``action_metadata`` is set for ``action_executed``
      and carries ``{"reason": ...}`` for ``action_failed`` and ``cancelled``.
      """
      kind: TierEventKind
      interaction_id: str
      policy_id: Optional[str] = None
      tier_level: int = 0
      tier_name: Optional[str] = None
      cause: Optional[str] = None
      respondent: Optional[str] = None
      value: Any = None
      originator: Optional[str] = None
      source_agent: Optional[str] = None
      question: Optional[str] = None
      action_metadata: Dict[str, Any] = Field(default_factory=dict)
      timestamp: datetime = Field(default_factory=_utcnow)   # _utcnow verified: events.py:33

  TierCallback = Callable[[HitlTierEvent], Awaitable[None]]
  ```
  `__all__` gains `"HitlTierEvent"`, `"TierCallback"`, `"TierEventKind"`.

### Module 2: Tier/policy callbacks and builders
- **Path**: `packages/ai-parrot/src/parrot/human/models.py`
- **Responsibility**: carry the callback on the tier/policy without serializing it; factories with defaults; stable policy id.
- **Depends on**: — (the callback is typed with `Callable[[Any], Awaitable[None]]`; `models.py` does not import `events.py`)
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/models.py  (modifies)
  DEFAULT_INTERACT_TIMEOUT: float = 300.0
  """Seconds an interactive tier built by ``EscalationTier.interact`` waits before escalating."""

  class EscalationTier(BaseModel):  # verified: models.py:278
      on_event: Optional[Callable[[Any], Awaitable[None]]] = Field(default=None, exclude=True, repr=False)
      """Async callback for this tier's transitions. Never serialized; a tier loaded
      from Redis has ``on_event=None`` — the manager resolves callbacks from its registry."""

      @field_validator("on_event")
      @classmethod
      def _check_on_event_is_async(cls, v):
          """Raise ``ValueError`` unless ``v`` is ``None`` or ``inspect.iscoroutinefunction(v)``."""

      @classmethod
      def interact(cls, name: str, targets: List[str], *, channel: str = "teams",
                   timeout: float = DEFAULT_INTERACT_TIMEOUT,
                   on_event: Optional[Callable[[Any], Awaitable[None]]] = None) -> "EscalationTier":
          """Interactive tier (``action_type=INTERACT``) with ``level=1`` as a placeholder
          that ``EscalationPolicy.build`` renumbers. Raises ``ValueError`` when ``targets`` is empty
          (existing ``_check_interact_has_targets`` — verified: models.py:313)."""

      @classmethod
      def notify(cls, name: str, to: List[str], *, provider: str = "email",
                 cc_originator: bool = False, subject_template: Optional[str] = None,
                 on_event: Optional[Callable[[Any], Awaitable[None]]] = None) -> "EscalationTier":
          """One-way tier (``action_type=NOTIFY``) whose ``action_metadata`` is
          ``{"kind": "notify", "provider": provider, "to": to, "cc_originator": cc_originator}``
          plus ``subject_template`` when given. ``level=1`` placeholder; ``timeout`` keeps the field default."""

  class EscalationPolicy(BaseModel):  # verified: models.py:325
      on_event: Optional[Callable[[Any], Awaitable[None]]] = Field(default=None, exclude=True, repr=False)
      """Default async callback for tiers that declare none. Same validator rule as the tier."""

      @classmethod
      def build(cls, name: str, tiers: List[EscalationTier], *,
                on_event: Optional[Callable[[Any], Awaitable[None]]] = None) -> "EscalationPolicy":
          """Return a policy whose tiers are renumbered 1..n in list order (callbacks preserved)
          and whose ``policy_id`` is ``name`` lower-cased with every run of non-alphanumerics
          replaced by ``-``. Raises ``ValueError`` when ``tiers`` is empty or the id is empty."""
  ```

### Module 3: Manager registry, emissions and final requester notice
- **Path**: `packages/ai-parrot/src/parrot/human/manager.py`
- **Responsibility**: resolve and run callbacks, emit missing lifecycle transitions, claim terminal results atomically, send the correct final requester notice only from the winning terminal path, use a per-policy NOTIFY action.
- **Depends on**: Module 1, Module 2, Module 4
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/manager.py  (modifies)
  class HumanInteractionManager:  # verified: manager.py:51
      # __init__ adds (after `self._on_event ... = on_event`, verified: manager.py:93):
      #   self._tier_callbacks: Dict[Tuple[str, int], TierCallback] = {}
      #   self._policy_callbacks: Dict[str, TierCallback] = {}
      #   self._policy_actions: Dict[str, NotifyAction] = {}
      #   self._callback_tasks: Set[asyncio.Task] = set()

      def register_policy(self, policy: EscalationPolicy, *, notify: Optional["NotifyConfig"] = None) -> None:  # verified: manager.py:99
          """Register the policy, its tier/policy callbacks and, when ``notify`` is given, a
          ``NotifyAction(notify_cfg=notify)`` used for this policy's NOTIFY tiers instead of the
          process-wide action. Re-registering the same ``policy_id`` replaces all three.
          Logs a warning when the policy has a callback and ``policy_id`` parses as a UUID
          (a random id differs between gunicorn workers)."""

      async def _emit(self, event_name: str, payload: Any,
                      interaction: Optional[HumanInteraction] = None) -> None:  # verified: manager.py:113
          """Existing behaviour unchanged for ``on_event``. Additionally, when ``interaction`` is
          given and a callback resolves for (policy_id, tier level), build a ``HitlTierEvent`` and
          schedule the callback as a detached task. Never raises."""

      def _resolve_tier_callback(self, policy_id: Optional[str], level: int) -> Optional[TierCallback]:
          """Tier callback, else policy callback, else ``None``."""

      def _to_tier_event(self, event_name: str, payload: Any, interaction: HumanInteraction) -> Optional[HitlTierEvent]:
          """Map an emission to a ``HitlTierEvent`` (table in §7). ``None`` for unknown names."""

      async def _run_tier_callback(self, callback: TierCallback, event: HitlTierEvent) -> None:
          """Await ``callback(event)``; catch and log any exception with interaction id and kind."""

      async def _persist_result(self, result: InteractionResult) -> bool:  # modifies manager.py:226
          """Atomically create ``hitl:result:{interaction_id}`` using Redis SET NX EX 86400.
          Return True only for the first successful writer; False when a result already exists.
          Never overwrite or refresh an existing result. Redis errors propagate, so callers do
          not resolve a new outcome or schedule terminal effects without a successful claim."""

      async def _finish_with_timeout(self, interaction: HumanInteraction, *,
                                     emit_exhausted: bool = False) -> None:  # modifies manager.py:1348
          """Claim the terminal timeout, resolve/publish, optionally emit the existing exhausted
          event, and schedule the timeout notice. Losing attempts honor §7 and emit nothing."""

      def _build_user_decision_message(self, interaction: HumanInteraction,
                                       approved: Optional[bool]) -> str:
          """Final requester notice. True / False / None select approved / rejected / no-consensus.
          The deciding tier's ``action_metadata["approved_message"]`` / ``["rejected_message"]`` /
          ``["conflict_message"]`` overrides the corresponding default Spanish text (same
          convention as ``user_message`` — verified: manager.py:1232)."""
  ```
  Behavioural contract (bodies in the task blueprint):
  - every existing `_emit(...)` call passes `interaction=interaction`;
  - `_resolve_interaction_policy` emits `hitl.tier.entered` with `cause="start"` right after it seeds the starting tier;
  - `receive_response` returns early when a terminal result already exists, before accumulating a late response, after reconciling any local waiter/timer with that stored winner as required by §7. Once consensus completes, it must win `_persist_result` before terminal effects. For APPROVAL, only `consolidated_value is True` / `is False` emits `hitl.tier.decided` (`approved` / `rejected`) and schedules the corresponding notice after the waiter is unblocked / rehydration is triggered. A conflict dictionary emits neither decision kind and schedules one neutral no-consensus notice with `approved=None`; preserve the dictionary in the result. Any other non-boolean completed approval value follows the same neutral path and logs a warning. Non-APPROVAL interactions keep their existing result semantics and emit no approval decision/notice;
  - `cancel_pending` first requires an existing interaction or pending future and a successful terminal claim. Only then cancel its timer, resolve its waiter or trigger rehydration, emit `hitl.interaction.cancelled` with `HitlTierEvent(kind="cancelled", action_metadata={"reason": reason})`, and return `True`. Unknown, already terminal, or losing-race calls return `False`, without replacing a result or emitting cancellation;
  - all terminal writers and result-forwarding paths obey the ownership and ordering contract in §7, including timeout, no-applicable-tier, NOTIFY hand-off and legacy escalation. A check followed by unconditional SETEX, or a process-local lock, is insufficient;
  - `_escalate_to_next_tier` adds the missing source-tier `hitl.tier.advanced(cause="reject")` on the top-level manual advance, before moving the cursor and before entering the destination or exhausting the chain. The existing off-hours branch must not repeat this emission; timeout and action-failure paths retain their existing single advance emission. See §7 for exact placement and tests;
  - `_escalate_to_next_tier` uses `self._policy_actions[interaction.policy_id]` for a `NOTIFY` tier when present, otherwise `self._actions[...]` as today (verified: manager.py:1095).

### Module 4: `NotifyConfig`
- **Path**: `packages/ai-parrot/src/parrot/human/actions/notify.py`
- **Responsibility**: importable, env-driven notify configuration; accepted by `NotifyAction`.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/actions/notify.py  (modifies)
  class NotifyConfig(BaseModel):
      """Ready-to-use configuration for the async-notify backend.

      Defaults are read from the environment through ``navconfig.config`` when the instance is
      created (navconfig is imported inside the default factories, never at module import):
      ``HITL_NOTIFY_PROVIDER`` (``"email"``), ``HITL_SMTP_FROM`` (``"parrot-hitl@parrot.local"``),
      and ``provider_options`` = ``hostname`` ``HITL_SMTP_HOST`` (``"localhost"``), ``port``
      ``HITL_SMTP_PORT`` (``25``), ``username`` ``HITL_SMTP_USERNAME``, ``password``
      ``HITL_SMTP_PASSWORD``, ``use_tls`` ``HITL_SMTP_STARTTLS`` (``False``), ``use_ssl``
      ``HITL_SMTP_SSL`` (``False``). ``repr`` hides ``provider_options``. Explicit arguments win.
      """
      default_provider: str
      default_from: Optional[str]
      provider_options: Dict[str, Any] = Field(repr=False)

      def backend_kwargs(self) -> Dict[str, Any]:
          """The three fields as the keyword dict ``NotifyBackend(**kwargs)`` takes."""

  class NotifyAction(EscalationAction):  # verified: notify.py:22
      def __init__(self, *, email_cfg: Optional[Dict[str, Any]] = None,
                   webhook_cfg: Optional[Dict[str, Any]] = None,
                   notify_cfg: Optional[Union[Dict[str, Any], NotifyConfig]] = None) -> None:  # verified: notify.py:47
          """A ``NotifyConfig`` is converted with ``backend_kwargs()``; a dict is used as today."""
  ```

### Module 5: Session email resolver
- **Path**: `packages/ai-parrot/src/parrot/auth/session_identity.py`
- **Responsibility**: resolve the authenticated user's email from a request, backend-independently.
- **Depends on**: —
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/auth/session_identity.py  (modifies; add after resolve_user_id — verified: session_identity.py:90)
  def resolve_session_email(request: Any, session: Any = None) -> str | None:
      """Return the authenticated user's email, or ``None``.

      Order: ``email`` attribute of ``resolve_session_user(request)``; then, when ``session`` is
      ``None``, ``getattr(request, "session", None)``; then ``session["email"]``; then
      ``session[AUTH_SESSION_OBJECT]["email"]`` (key from ``_conf("AUTH_SESSION_OBJECT", "session")``).
      A value without ``"@"`` is treated as absent. Never raises (fail-open, debug log)."""
  ```

### Module 6: `HumanApprovalTool`
- **Path**: `packages/ai-parrot/src/parrot/human/approval.py` (new)
- **Responsibility**: policy-bound APPROVAL request with BLOCK or SUSPEND wait, requester wiring and result formatting.
- **Depends on**: Module 2, Module 5
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/approval.py  (new)
  class HumanApprovalTool(AbstractTool):  # AbstractTool verified: parrot/tools/abstract.py:418
      """Ask the first tier of a bound escalation policy to approve or reject a request.

      The LLM supplies only the fields of ``args_schema``; policy, targets, channel, timeout and
      requester identity are wiring and never appear in the schema."""

      def __init__(self, *, name: str, description: str, args_schema: Type[BaseModel],
                   question_template: str, context_field: Optional[str] = None,
                   wait_strategy: WaitStrategy = WaitStrategy.BLOCK,
                   notify_channel: Optional[str] = "teams",
                   source_agent: Optional[str] = None, **kwargs: Any) -> None:
          """``question_template`` is formatted with the validated tool arguments
          (``str.format(**kwargs)``). ``context_field`` names the argument used as the
          interaction context (truncated to 500 characters)."""

      def bind_policy(self, policy: EscalationPolicy, *,
                      manager: Optional["HumanInteractionManager"] = None) -> None:
          """Store ``policy_id`` and the first tier's targets, timeout and channel. Bind the
          supplied manager, or resolve the default once when omitted. Store that exact instance
          in ``self._manager``; do not re-resolve it during execution. Rebinding replaces both
          policy fields and manager. An unbound tool starts with ``self._manager = None``."""

      async def _requester_email(self) -> Optional[str]:
          """``resolve_session_email(current_context().request)``; ``None`` (and one warning)
          when there is no bound context, no request, or no email."""

      def build_interaction(self, requester: Optional[str], **kwargs: Any) -> HumanInteraction:
          """APPROVAL interaction with ``timeout_action=ESCALATE``, the bound policy, severity from
          ``kwargs.get("severity")`` (invalid ⇒ NORMAL), and — only when ``requester`` is set —
          ``originator``, ``notify_recipient`` = requester and ``notify_channel``."""

      @staticmethod
      def format_result(result: InteractionResult) -> str:
          """One line starting with ``[approved]``, ``[denied]``, ``[escalated]``, ``[timeout]``,
          ``[cancelled]`` or ``[no-response]``; ``[escalated]`` appends
          ``result.action_metadata["message"]`` when present. For completed human decisions,
          only literal True / False produce ``[approved]`` / ``[denied]``. Conflicts and other
          non-boolean decision values produce ``[no-response] No se alcanzó un consenso.``;
          preserve the terminal status/hand-off branches before classifying a decision."""

      async def _execute(self, **kwargs: Any) -> str:
          """Use ``self._manager`` for channel checks and both request modes; never fall back to
          a different default manager. Return an actionable error string when there is no bound
          manager, no bound policy, or the bound channel is not registered on that manager.
          SUSPEND: ``request_human_input_async(...,
          schedule_timeout=True)`` then raise ``HumanInteractionInterrupt``. Otherwise
          ``request_human_input`` and ``format_result``."""
  ```

### Module 7: `setup_hitl_policy`
- **Path**: `packages/ai-parrot/src/parrot/human/bootstrap.py` (new)
- **Responsibility**: one-call wiring of channel, notify config, policy and tools.
- **Depends on**: Module 3, Module 4, Module 6
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/bootstrap.py  (new)
  async def setup_hitl_policy(policy: EscalationPolicy, *, app: Any = None, manager: Any = None,
                              notify: Optional[NotifyConfig] = None,
                              tools: Sequence[HumanApprovalTool] = ()) -> bool:
      """Wire ``policy`` on ``manager`` (default: ``get_default_human_manager()``).

      1. Resolve the supplied manager, or ``get_default_human_manager()`` only when the argument
         is ``None``. No manager ⇒ log a warning, return ``False``; fresh tools stay unbound,
         and an existing binding is not changed by a failed setup.
      2. When a tier has ``channel_type == "teams"`` and ``"teams"`` is not a registered channel:
         import ``TeamsHitlConfig`` / ``setup_teams_hitl`` from ``parrot.human.channels.teams``,
         and when ``app`` is given and the config has an ``app_id``, register the channel and
         ``await manager.startup()``. ImportError, missing app/app_id or any setup error is logged
         and does not abort.
      3. ``manager.register_policy(policy, notify=notify)``.
      4. ``tool.bind_policy(policy, manager=manager)`` for each tool, using the exact instance
         from step 1 for channel setup, registration, binding and subsequent execution.
      Returns ``True`` when the policy was registered and tools bound. Idempotent for the same
      inputs. It does not replace the global default manager."""
  ```

### Module 8: Lazy exports
- **Path**: `packages/ai-parrot/src/parrot/human/__init__.py`
- **Responsibility**: expose the new public names without eager imports.
- **Depends on**: Modules 1, 2, 6, 7
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/__init__.py  (modifies _LAZY_EXPORTS — verified: __init__.py:40 — and __all__)
  #   "EscalationTier": ".models", "EscalationPolicy": ".models", "EscalationActionType": ".models",
  #   "HitlTierEvent": ".events", "TierCallback": ".events",
  #   "HumanApprovalTool": ".approval", "setup_hitl_policy": ".bootstrap",
  ```

### Module 9: `ExpenseApprovalAgent` rewrite
- **Path**: `agents/expense_approval.py` (re-added to git with `git add -f`: `.gitignore` ignores `/agents/*`
  and the file was removed from git in `1fac04add8`; it exists only in local checkouts, so the feature
  worktree does not have it — §8 Q18)
- **Responsibility**: reference implementation of the feature (G8).
- **Depends on**: Modules 2, 4, 6, 7, 8
- **Interface Skeleton**:
  ```python
  # agents/expense_approval.py  (modifies; removes _notify_cfg, _tier3_emails, _TeamsApprovalToolBase,
  #   QuickTeamsApprovalTool, EscalatingTeamsApprovalTool, _build_policy)
  TIER1_APPROVER = "jlara@trocglobal.com"
  TIER2_APPROVER = "jleon@trocglobal.com"

  async def audit_expense_decision(event: HitlTierEvent) -> None:
      """``logger.info`` when ``event.kind == "approved"``, ``logger.warning`` when ``"rejected"``;
      other kinds are ignored."""

  def build_expense_policy() -> EscalationPolicy:
      """``EscalationPolicy.build("expense-tiered-approval", [interact(TIER1), interact(TIER2),
      notify([TIER1, TIER2], provider="email")], on_event=audit_expense_decision)``."""

  class ExpenseApprovalAgent(Agent):  # verified: agents/expense_approval.py:392
      llm: str = "google"
      model: str = "gemini-3.6-flash"
      def agent_tools(self) -> List[AbstractTool]: ...   # two HumanApprovalTool instances:
      #   request_quick_approval (BLOCK) and request_approval_with_escalation (SUSPEND)
      async def configure(self, app: Any = None) -> None:
          """``await super().configure(app)`` then ``await setup_hitl_policy(build_expense_policy(),
          app=app or getattr(self, "app", None), notify=NotifyConfig(), tools=[...])``."""
  ```
  `_ExpenseApprovalArgs` (verified: `agents/expense_approval.py:169`) and `_BACKSTORY` stay.

### Module 10: Wiki page
- **Path**: `wiki/integrations/hitl-tier-callbacks.md` (new)
- **Responsibility**: document callbacks, event kinds, builders, `NotifyConfig`, the approval tool, the bootstrap helper, the multi-worker rule and the expense agent as worked example, including conflict handling, terminal ownership/delivery limits and manager binding.
- **Depends on**: Modules 1–9

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_tier_event_defaults` | M1 | `HitlTierEvent` builds with only `kind` + `interaction_id`; unknown `kind` rejected |
| `test_on_event_rejects_sync_callable` | M2 | sync function on tier and on policy raises `ValueError` |
| `test_on_event_not_serialized` | M2 | `model_dump()` / `model_dump_json()` omit `on_event`; round-trip yields `None` |
| `test_interact_factory_defaults` | M2 | `timeout == 300`, `action_type == INTERACT`, `channel_type == "teams"`; empty targets raise |
| `test_notify_factory_metadata` | M2 | `action_metadata` keys and `action_type == NOTIFY` |
| `test_build_renumbers_and_stable_id` | M2 | levels 1..n, callbacks preserved, `policy_id` derived from name and equal across two builds |
| `test_callback_resolution_order` | M3 | tier callback wins over policy callback; none ⇒ no task |
| `test_callback_fires_entered_on_start` | M3 | starting tier produces `entered` with `cause="start"` |
| `test_callback_fires_approved_and_rejected` | M3 | APPROVAL `True` ⇒ `approved`, `False` ⇒ `rejected`, with respondent and tier name |
| `test_conflicting_approval_is_not_a_decision` | M3 | split ALL_REQUIRED votes and terminal MAJORITY/QUORUM ties retain their conflict dict, emit no approved/rejected event, and schedule the neutral notice; unexpected non-boolean values also stay neutral and log a warning |
| `test_terminal_result_claim` | M3 | Redis SET uses the existing result key with `nx=True, ex=86400`; first writer returns True, later writes return False without overwriting or extending retention; Redis failure yields no terminal effects |
| `test_late_response_has_no_terminal_effects` | M3 | FIRST_RESPONSE with two targets: a second respondent after completion cannot change the result, resolve another outcome, publish rehydration, emit a decision or schedule another notice |
| `test_terminal_paths_respect_claim` | M3 | response, cancellation, timeout, no-applicable-tier, NOTIFY hand-off and legacy escalation honor winning/losing claims; losing calls preserve the stored outcome, including a locally waiting caller |
| `test_existing_result_reconciles_local_waiter` | M3 | another manager has already completed before the response/cancel/timeout/advance early check; resolve the local BLOCK future with that stored winner and clean up its timer without a new claim, publication, callback or notice; timeout cleanup must not cancel its currently running task |
| `test_cancel_already_completed_or_unknown` | M3 | returns False with no cancellation event, publication or result overwrite; winning cancellation returns True and emits once |
| `test_no_decision_event_for_non_approval` | M3 | single-choice completion produces no `approved`/`rejected` |
| `test_callback_fires_escalated_and_timeout` | M3 | real Escalate-sentinel path ⇒ one `escalated` on the source tier before destination `entered`; timeout ⇒ one `timeout`; do not stub `_escalate_to_next_tier` |
| `test_manual_advance_skip_and_exhaustion` | M3 | manual advance through an off-hours tier does not duplicate its source event; manual advance from the final tier emits source `escalated` then terminal `exhausted` if its timeout result wins |
| `test_source_tier_callback_receives_advance` | M3 | distinct tier callbacks: only the source callback receives its `escalated`/`timeout` event; the destination receives its own `entered` |
| `test_callback_fires_action_and_exhausted` | M3 | NOTIFY tier ⇒ `action_executed`; failing backend ⇒ `action_failed`; end ⇒ `exhausted` |
| `test_callback_fires_cancelled` | M3 | `cancel_pending` ⇒ `cancelled` with reason |
| `test_callback_exception_is_swallowed` | M3 | raising callback: result still resolved, error logged |
| `test_slow_callback_does_not_block_result` | M3 | waiter resolves before a sleeping callback finishes |
| `test_on_event_still_receives_legacy_events` | M3 | manager-wide subscriber gets the same legacy names plus the new ones |
| `test_final_notice_on_approval_and_rejection` | M3 | winning boolean result schedules `_notify_originator` once after waiter resolution; approved/rejected overrides honoured; losing result schedules nothing |
| `test_final_notice_on_conflict` | M3 | winning conflict result schedules the neutral notice exactly once after waiter resolution; `conflict_message` override honoured |
| `test_no_final_notice_without_notify_channel` | M3 | no channel/recipient ⇒ nothing sent |
| `test_per_policy_notify_action` | M3 | two policies with different `NotifyConfig` use their own backend; policy without one uses the process-wide action |
| `test_uuid_policy_id_with_callback_warns` | M3 | warning logged |
| `test_notify_config_env_defaults` | M4 | defaults come from env; explicit args win; `repr` hides options |
| `test_notify_action_accepts_config_and_dict` | M4 | both forms build the same backend kwargs |
| `test_resolve_session_email_order` | M5 | identity attr, flat session key, nested session object; non-email and missing ⇒ `None` |
| `test_approval_tool_unbound_or_no_manager` | M6 | actionable error strings for missing bound manager or policy |
| `test_approval_tool_builds_interaction` | M6 | question template, context truncation, severity fallback, policy and first-tier wiring |
| `test_approval_tool_requester_from_session` | M6 | email from bound `RequestContext`; LLM-supplied `requestor` never used as recipient |
| `test_approval_tool_no_email_skips_notify` | M6 | originator fields unset, warning logged, request still sent |
| `test_approval_tool_block_and_suspend` | M6 | BLOCK returns formatted result; SUSPEND raises `HumanInteractionInterrupt` |
| `test_format_result_variants` | M6 | each status prefix; completed conflict dict produces `[no-response]` and never `[approved]` |
| `test_bound_manager_is_stable` | M6 | default captured at bind time; later default replacement cannot reroute the tool; explicit rebind replaces policy and manager together |
| `test_setup_hitl_policy_no_manager` | M7 | returns `False`, fresh tools unbound; failed setup preserves an existing binding |
| `test_setup_hitl_policy_registers_and_binds` | M7 | policy registered with notify, tools bound, idempotent on second call |
| `test_setup_hitl_policy_custom_manager` | M6/M7 | supplied manager is used for registration, channel checks and BLOCK/SUSPEND execution both without a default and with a different default; the default is untouched |
| `test_setup_hitl_policy_teams_unavailable` | M7 | ImportError / missing app id logged, policy still registered |
| `test_expense_policy_shape` | M9 | three tiers, recipients, 300 s on tiers 1–2, email provider on tier 3, stable id |
| `test_expense_audit_callback_logs` | M9 | `info` on approved, `warning` on rejected, silent otherwise |
| `test_expense_agent_model` | M9 | `llm == "google"`, `model == "gemini-3.6-flash"`, two tools with the existing names |
| `test_hitl_tier_callbacks_docs_page` | M10 | the wiki page exists, its frontmatter title carries no hyphen, and it names the public symbols of M1, M2, M4, M6 and M7 |

The three M9 tests live in `packages/ai-parrot/tests/agents/test_expense_approval.py`, rewritten in place
(it keeps its load-by-path helper and its skip when the agent file is absent) — §8 Q19. The M10 test is
appended to `test_tier_callbacks.py`.

### Integration Tests
| Test | Description |
|---|---|
| `test_three_tier_chain_end_to_end` | fake channel + fake notify backend: tier 1 timeout → tier 2 timeout → tier 3 email; callback sequence `entered, timeout, entered, timeout, entered, action_executed`; requester gets the tier-2 escalation notice and the terminal handed-off notice |
| `test_manual_escalation_then_approval` | tier 1 Escalate → tier 2 approves; callback sees `escalated` then `approved` at level 2; requester gets the approved notice |
| `test_concurrent_terminal_claims` | two manager instances share Redis; synchronize response/response, response/cancel and response/timeout contenders before terminal persistence; exactly one result wins and only the winning path publishes/emits/schedules its terminal effects |
| `test_custom_manager_bootstrap_to_tool` | bootstrap a supplied manager with policy callbacks and notify config, then execute both tool strategies; all requests reach that same manager, including when another global default exists |

In `test_manual_escalation_then_approval`, assert `escalated` belongs to **level 1**, then
`entered` and `approved` belong to **level 2**. Check exact source-event counts in both manual
and timeout chains. The concurrency test belongs in `test_requester_confirmation.py` and uses
the existing `redis.asyncio` dependency against an isolated test Redis with unique interaction
IDs and fixture cleanup; two independent managers must contend on the same key. An in-memory
mock alone is insufficient evidence for the cross-worker claim. If Redis is unavailable, record
the missing integration evidence rather than reporting the atomicity criterion as passed.

### Validation Contract

tests:
- packages/ai-parrot/tests/human/test_tier_events.py
- packages/ai-parrot/tests/human/test_user_notifications.py
- packages/ai-parrot/tests/human/test_advance_chain_failure.py
- packages/ai-parrot/tests/human/actions/test_notify_action.py
- packages/ai-parrot/tests/human/actions/test_backend_notify.py
- packages/ai-parrot/tests/test_human_manager.py
- packages/ai-parrot/tests/test_human_models.py
- packages/ai-parrot/tests/human/test_tier_callbacks.py
- packages/ai-parrot/tests/human/test_policy_builders.py
- packages/ai-parrot/tests/human/test_requester_confirmation.py
- packages/ai-parrot/tests/human/actions/test_notify_config.py
- packages/ai-parrot/tests/human/test_approval_tool.py
- packages/ai-parrot/tests/human/test_hitl_bootstrap.py
- packages/ai-parrot/tests/agents/test_expense_approval.py
- packages/ai-parrot/tests/auth/test_session_email.py
markers: none

### Test Data / Fixtures
```python
# packages/ai-parrot/tests/human/conftest.py already provides `notify_log` (conftest.py:11).
# New fixtures (same file): a recording async callback, a fake HumanChannel that records
# send_interaction / send_notification, and a manager built on it.
@pytest.fixture
def tier_events():
    events: list = []
    async def _record(event): events.append(event)
    _record.events = events
    return _record
```

---

## 5. Acceptance Criteria

- [ ] AC1. A callback on a tier receives a `HitlTierEvent` for each of the ten kinds in the situations listed in §7 "Event mapping".
- [ ] AC2. For a winning terminal APPROVAL result, literal `True` emits `hitl.tier.decided(kind="approved")` and literal `False` emits `kind="rejected"`, with respondent and value. Conflict/non-boolean results and other interaction types emit neither decision kind.
- [ ] AC3. Only a winning `cancel_pending` emits `hitl.interaction.cancelled` and returns True; unknown/already-terminal/losing attempts return False. The starting tier emits `hitl.tier.entered` with `cause="start"`.
- [ ] AC4. A sync callable passed as `on_event` to a tier or a policy raises `ValueError` at construction.
- [ ] AC5. `on_event` never appears in `model_dump()` / `model_dump_json()` of a tier, a policy or an interaction.
- [ ] AC6. `EscalationTier.interact(...)` defaults to a 300 s timeout; the `EscalationTier.timeout` field default is still 3600.
- [ ] AC7. `EscalationPolicy.build(name, tiers)` numbers tiers 1..n and yields the same `policy_id` in two processes.
- [ ] AC8. A tier callback takes precedence over the policy callback; without either, no task is scheduled.
- [ ] AC9. A raising or slow callback never changes or delays the interaction result; the failure is logged with the interaction id and event kind.
- [ ] AC10. The manager-wide `on_event` subscriber still receives every event it received before, with unchanged names and payload types.
- [ ] AC11. A winning terminal APPROVAL result with `notify_channel` and a recipient schedules one final approved/rejected notice for a literal boolean, or one neutral no-consensus notice for a conflict/non-boolean value, after unblocking the local waiting caller or publishing rehydration. Late/duplicate/losing terminal attempts schedule none. Successful transport delivers one notice; worker crashes or transport failures may prevent delivery, with no exactly-once delivery guarantee. Interim escalation notices retain their existing content and triggers.
- [ ] AC12. `register_policy(policy, notify=cfg)` makes that policy's NOTIFY tiers use `cfg`; another policy registered with a different config, or with none, is unaffected.
- [ ] AC13. `from parrot.human.actions.notify import NotifyConfig` works and `NotifyConfig()` is usable with no arguments; `import parrot.human.models` does not import `navconfig`.
- [ ] AC14. `NotifyAction(notify_cfg=...)` accepts a `NotifyConfig` or a dict.
- [ ] AC15. The requester address comes from the authenticated session (`current_context()` + `resolve_session_email`), never from a tool argument; without an email the request proceeds, no confirmation is sent and one warning is logged.
- [ ] AC16. `HumanApprovalTool` lives in core (`parrot.human.approval`) and imports nothing from `parrot.human.channels.teams`.
- [ ] AC17. `HumanApprovalTool` supports BLOCK (returns a formatted result) and SUSPEND (raises `HumanInteractionInterrupt`).
- [ ] AC18. An unbound tool, a missing bound manager or a channel unregistered on that bound manager returns an actionable error string, not an exception; execution never switches to a different global default.
- [ ] AC19. `setup_hitl_policy(...)` resolves its manager once, registers the Teams channel only when needed and absent on that manager, registers the policy with its notify config and binds each tool to the same manager. It is idempotent for the same inputs and leaves the global default unchanged.
- [ ] AC20. A missing integrations package, app or `MSTEAMS_HITL_APP_ID` is logged and does not prevent policy registration.
- [ ] AC21. `ExpenseApprovalAgent`: tier 1 Teams → `jlara@trocglobal.com`, tier 2 Teams → `jleon@trocglobal.com`, tier 3 email → both; addresses hardcoded in the tier definitions.
- [ ] AC22. Tier 1 escalates to tier 2 on timeout and on the manual Escalate button; tier 3 fires when tiers 1 and 2 both time out.
- [ ] AC23. The agent's callback logs `info` on approval and `warning` on rejection.
- [ ] AC24. The agent uses `llm = "google"` and `model = "gemini-3.6-flash"` and exposes `request_quick_approval` and `request_approval_with_escalation`.
- [ ] AC25. `agents/expense_approval.py` no longer defines `_notify_cfg`, `_TeamsApprovalToolBase` or `_build_policy`, and reads no `EXPENSE_TIER*` variable.
- [ ] AC26. `wiki/integrations/hitl-tier-callbacks.md` exists (`parrot sdd techwiki check`).
- [ ] AC27. The Validation Contract tests pass.
- [ ] AC28. Existing `EscalationTier(...)`, `EscalationPolicy(...)`, `register_policy(policy)` and `NotifyAction(notify_cfg={...})` calls retain their public signatures and normal behavior. Repeated terminal writes now preserve the first result; conflicting votes retain their existing consensus result and never become approval through new formatting/events/notices.
- [ ] AC29. No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies.
- [ ] AC30. `_persist_result` atomically claims the existing Redis result key with NX and its 24-hour TTL, returns a boolean winner indicator, and never overwrites or refreshes an existing result. All terminal paths and forwarded legacy results honor it before terminal side effects; storage failures cannot produce unpersisted outcomes.
- [ ] AC31. Sequential late responses and concurrent response/response, response/cancel and response/timeout contenders across two managers preserve one terminal outcome and schedule terminal effects only from its winner. Both a failed claim and an early existing-result check must resolve any local waiter with the stored winner and clean up its local timer, without republishing or notifying; a running timeout must not cancel itself during cleanup.
- [ ] AC32. ALL_REQUIRED disagreement and terminal MAJORITY/QUORUM ties remain conflict dictionaries, produce no approved/rejected event, use the neutral requester notice (`conflict_message` override), and format as `[no-response]`. The consensus algorithm is unchanged.
- [ ] AC33. A top-level manual advance emits one source-tier `hitl.tier.advanced(cause="reject")` before destination entry or exhaustion. Source callbacks receive `escalated` at the source level; off-hours handling does not duplicate it and normal timeouts retain exactly one `timeout` callback.
- [ ] AC34. With no global default or with a different default, bootstrap using `manager=custom` binds both BLOCK and SUSPEND tools to `custom`, including its policy, callbacks, channel registry and notify config. Rebinding updates policy and manager together; replacing the default alone cannot reroute an existing binding.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.human import (HumanInteraction, InteractionStatus, InteractionType, Severity,
                          TimeoutAction, WaitStrategy, InteractionResult,
                          get_default_human_manager)          # lazy exports: parrot/human/__init__.py:40 region
from parrot.human.models import EscalationActionType, EscalationPolicy, EscalationTier  # models.py:270,325,278
from parrot.human.actions.notify import NotifyAction          # actions/notify.py:22
from parrot.human.channels.base import ESCALATE_OPTION_KEY, HumanChannel   # channels/base.py:16,47
from parrot.human.channels.teams import TeamsHitlConfig, setup_teams_hitl  # integrations teams.py:635,713
from parrot.core.exceptions import HumanInteractionInterrupt  # core/exceptions.py:12
from parrot.tools.abstract import AbstractTool, AbstractToolArgsSchema     # tools/abstract.py:418
from parrot.utils.helpers import current_context, RequestContext           # utils/helpers.py:62,7
from parrot.auth.session_identity import resolve_session_user, resolve_user_id  # session_identity.py:56,90
from parrot.bots import Agent                                  # as used in agents/expense_approval.py:76
from parrot.registry import register_agent                     # agents/expense_approval.py:78
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/human/models.py
class EscalationTier(BaseModel):                               # line 278
    level: int = Field(ge=1)                                   # line 281
    name: str                                                  # line 282
    channel_type: Optional[str]                                # line 283
    target_humans: List[str]                                   # line 290
    timeout: float = Field(default=3600.0, gt=0)               # line 291
    action_type: EscalationActionType = EscalationActionType.INTERACT   # line 292
    action_metadata: Dict[str, Any]                            # line 293
    def _check_interact_has_targets(self) -> "EscalationTier"  # line 313
class EscalationPolicy(BaseModel):                             # line 325
    policy_id: str = Field(default_factory=lambda: str(uuid4()))        # line 328
    name: str                                                  # line 329
    tiers: List[EscalationTier]                                # line 330
class HumanInteraction(BaseModel):                             # line 380
    policy_id / policy / current_tier_level                    # lines 403-405
    originator / notify_channel / notify_recipient             # lines 433, 441, 450
class InteractionResult(BaseModel):                            # line 541
    status, responses, consolidated_value, escalated, tier_level, action_metadata

# packages/ai-parrot/src/parrot/human/manager.py
class HumanInteractionManager:                                 # line 51
    def __init__(self, channels=None, redis_url=None, reject_detector=None, on_event=None)  # line 73
    self._actions: Dict[EscalationActionType, Any]             # line 87 region
    self._policies: Dict[str, EscalationPolicy]
    def register_policy(self, policy: EscalationPolicy) -> None                 # line 99
    def set_action(self, action_type, action) -> None                           # line 103
    async def _emit(self, event_name: str, payload: Any) -> None                # line 113
    async def _persist_result(self, result: InteractionResult) -> None         # line 226; CURRENT unconditional SETEX, changes to bool/SET NX in M3
    async def _terminate_no_applicable_tier(self, interaction) -> InteractionResult  # line 283
    async def request_human_input(self, interaction, channel=...) -> InteractionResult   # line 321
    async def _resolve_interaction_policy(self, interaction) -> None            # line 378 (called at 339, 488, 524)
    async def _dispatch_to_channel(...)                                         # line 422
    async def request_human_input_async(self, interaction, channel="telegram", schedule_timeout=True) -> str  # line 502
    async def advance_chain(self, interaction_id, cause=...) -> None            # line 573
    async def receive_response(self, response: HumanResponse) -> None           # line 632
    async def cancel_pending(self, interaction_id: str, reason: str = "user_cancelled") -> bool  # line 747
    async def _handle_timeout(self, interaction, channel) -> None               # line 913
    async def _escalate_to_next_tier(...)                                       # line 961 (action lookup at 1095)
    def _build_user_escalation_message(self, interaction, tier, landed: str) -> str   # line 1232
    async def _notify_originator(self, interaction, message: str) -> None       # line 1272
    async def _finish_with_timeout(self, interaction) -> None                   # line 1348
    async def _escalate(self, interaction, channel) -> None                     # line 1371; legacy child-to-parent result forwarding

# packages/ai-parrot/src/parrot/human/events.py
def _utcnow() -> datetime                                      # line 33
class HitlTierEnteredEvent(BaseModel)                          # line 37  (interaction_id, policy_id, tier_level, cause)
class HitlTierAdvancedEvent(BaseModel)                         # line 59  (from_level, to_level, cause)
class HitlTierActionExecutedEvent(BaseModel)                   # line 81  (tier_level, kind, action_metadata)
class HitlTierActionFailedEvent(BaseModel)                     # (tier_level, kind, reason)
class HitlChainExhaustedEvent(BaseModel)                       # (interaction_id, policy_id)

# packages/ai-parrot/src/parrot/human/actions/notify.py
class NotifyAction(EscalationAction):                          # line 22
    def __init__(self, *, email_cfg=None, webhook_cfg=None, notify_cfg: Optional[Dict[str, Any]] = None)  # line 47
    async def execute(self, interaction, tier) -> Dict[str, Any]                # line 84
# packages/ai-parrot/src/parrot/human/actions/backends/notify_provider.py
class NotifyBackend(ActionBackend):
    def __init__(self, *, default_provider="email", default_from=None, provider_options=None)  # line 64 region

# packages/ai-parrot/src/parrot/human/tool.py
class HumanTool(AbstractTool):                                 # line 145; _execute at 252 (SUSPEND / BLOCK branches)

# packages/ai-parrot/src/parrot/tools/abstract.py
class AbstractTool(EventEmitterMixin, ABC):                    # line 418
    def __init__(self, name: Optional[str] = None, description: Optional[str] = None, ..., **kwargs)  # line 505

# packages/ai-parrot/src/parrot/utils/helpers.py
class RequestContext:                                          # line 7  (request, app, llm, user_id, session_id, kwargs)
def current_context() -> Optional[RequestContext]              # line 62

# packages/ai-parrot/src/parrot/bots/abstract.py
async def session(self, ctx=None, *, request=None, app=None, llm=None, user_id=None, session_id=None, **ctx_kwargs)  # line 5293

# packages/ai-parrot/src/parrot/auth/session_identity.py
def _conf(name: str, fallback: str) -> str                     # line 38
def resolve_session_user(request: Any) -> Any | None           # line 56
def resolve_user_id(request: Any, session: Any = None) -> str | None   # line 90

# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py
class TeamsHumanChannel(HumanChannel):                         # line 72
    async def send_notification(self, recipient: str, message: str) -> None    # line 478 (recipient is an email)
class TeamsHitlConfig(BaseModel)                               # line 635
async def setup_teams_hitl(app, manager, config: TeamsHitlConfig, channel_name: str = "teams")  # line 713
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| tier callback dispatch | `HumanInteractionManager._emit` | extra `interaction` argument | `manager.py:113` |
| decision emission + final notice | `receive_response` completion block | after waiter resolution | `manager.py:730` |
| terminal ownership | `_persist_result` and every terminal caller | Redis SET NX EX; branch on claim result before terminal side effects | `manager.py:226`; callers at 318, 728, 784, 792, 953, 1219, 1351, 1378, 1428 |
| cancel emission | `cancel_pending` | only after successful result claim and waiter resolution/rehydration | `manager.py:747` |
| manual advance | `_escalate_to_next_tier` | source-tier advanced event on top-level `cause="reject"`, before cursor mutation; suppress duplicate in off-hours branch | `manager.py:1003`, `manager.py:1036` |
| start emission | `_resolve_interaction_policy` | after starting tier is seeded | `manager.py:378` |
| per-policy notify | `_escalate_to_next_tier` action lookup | dict lookup before `self._actions` | `manager.py:1095` |
| final notice transport | `_notify_originator` → `TeamsHumanChannel.send_notification` | registered channel `"teams"` | `manager.py:1272`, `teams.py:478` |
| requester email | `current_context().request` | `resolve_session_email` | `helpers.py:62` |
| tool manager binding | `setup_hitl_policy` → `HumanApprovalTool.bind_policy` | `manager=resolved_manager`; execution uses the stored instance | new modules M6/M7 |
| AgentTalk binding | `agent.session(request=self.request, ...)` | already binds the context for the turn | `packages/ai-parrot-server/src/parrot/handlers/agent.py:1997` |
| session email source | `self._session['email'] = userinfo.get('email')` | navigator session user object | `packages/ai-parrot-server/src/parrot/handlers/agents/abstract.py:506` |
| model | `"gemini-3.6-flash"` | known Google model | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:159` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.human.actions.notify.NotifyConfig`~~ — created by M4
- ~~`EscalationTier.on_event`, `EscalationPolicy.on_event`, `EscalationTier.interact`, `EscalationTier.notify`, `EscalationPolicy.build`~~ — created by M2
- ~~a HITL event for decision reached / approved / rejected / cancelled~~ — `events.py` has only the five events above; `hitl.tier.entered` is not emitted for the starting tier today
- ~~originator notification on `COMPLETED`~~ — `_notify_originator` is called only from `_escalate_to_next_tier` (lines 1185, 1198) and `_finish_with_timeout` (line 1365)
- ~~a generic approval tool in `parrot.human`~~ — only `HumanTool` (`ask_human`)
- ~~`parrot.human.bootstrap`, `parrot.human.approval`~~ — created by M7, M6
- ~~`resolve_session_email`~~ — created by M5
- ~~`packages/ai-parrot-integrations/src/parrot/human/actions/`~~ — actions live only in core
- ~~a `PermissionContext` in the AgentTalk ask path~~ — `bot.ask()` is called without `permission_context` (`handlers/agent.py:2055`), and `AbstractTool.execute()` pops `_permission_context` before `_execute()` (`tools/abstract.py:1124`); do not use it to reach the session
- ~~user data in the prompt's user context by default~~ — `AbstractBot.get_user_context()` returns `""` (`bots/abstract.py:4611`)
- ~~`agents/expenses_approval.py`~~ — the file is `agents/expense_approval.py`
- ~~`HumanInteractionManager._policy_actions` / `_tier_callbacks` / `_policy_callbacks`~~ — created by M3
- ~~a terminal-result guard in `receive_response`~~ — current per-respondent dedup does not prevent a second respondent from completing again; `_persist_result` currently overwrites with SETEX. M3 must add the atomic ownership contract.
- ~~a normal manual-advance `hitl.tier.advanced` emission~~ — `advance_chain` delegates without emitting; normal `_escalate_to_next_tier` emits destination `entered` only. M3 must add the source event.
- ~~a boolean-only `consolidated_value` for APPROVAL~~ — `_evaluate_consensus` returns conflict dictionaries for disagreement/ties (`manager.py:843,855,871`); new decision/notice formatting must handle them explicitly.

### Edit Sites (Blueprint Anchors)

Verified against: `e3d87139` (origin/dev)

Review additions verified against `f7e407900a`: terminal writers, conflict outcomes, manual
escalation emissions and streaming context. These anchors describe current code; the M3
signatures and behavior above describe the required implementation.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | `__all__ = [` | `events.py:140` | 1 |
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | `class EscalationTier(BaseModel):` | `models.py:278` | 1 |
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | `class EscalationPolicy(BaseModel):` | `models.py:325` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `        self._on_event: Optional[Callable[[str, Any], Awaitable[None]]] = on_event` | `manager.py:93` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    def register_policy(self, policy: EscalationPolicy) -> None:` | `manager.py:99` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _emit(self, event_name: str, payload: Any) -> None:` | `manager.py:113` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _persist_result(self, result: InteractionResult) -> None:` | `manager.py:226` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _terminate_no_applicable_tier(` | `manager.py:283` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `        # Cancel timeout task in both modes — suspend/resume also schedules one.` | `manager.py:730` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def cancel_pending(` | `manager.py:747` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _handle_timeout(` | `manager.py:913` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _escalate_to_next_tier(` | `manager.py:961` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `            action = self._actions[next_tier.action_type]` | `manager.py:1095` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    def _build_user_escalation_message(` | `manager.py:1232` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _finish_with_timeout(self, interaction: HumanInteraction) -> None:` | `manager.py:1348` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _escalate(` | `manager.py:1371` | 1 |
| `packages/ai-parrot/src/parrot/human/actions/notify.py` | MODIFY | `        notify_cfg: Optional[Dict[str, Any]] = None,` | `notify.py:52` | 1 |
| `packages/ai-parrot/src/parrot/auth/session_identity.py` | MODIFY | `def resolve_user_id(request: Any, session: Any = None) -> str | None:` | `session_identity.py:90` | 1 |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | `    "HumanTool": ".tool",` | `__init__.py:40` | 1 |
| `agents/expense_approval.py` | CREATE | — (untracked; written whole and re-added with `git add -f`, §8 Q18) | local checkout `expense_approval.py:392` | — |
| `packages/ai-parrot/src/parrot/human/approval.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/human/bootstrap.py` | CREATE | — | — | — |
| `wiki/integrations/hitl-tier-callbacks.md` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_tier_callbacks.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_policy_builders.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_requester_confirmation.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/actions/test_notify_config.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_approval_tool.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_hitl_bootstrap.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/agents/test_expense_approval.py` | MODIFY | `def _load_agent_module():` | rewrite in place against the new agent (§8 Q19) | 1 |
| `packages/ai-parrot/tests/auth/test_session_email.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/conftest.py` | MODIFY | shared fixtures | add recording callbacks/channels and isolated Redis fixture for claim races | — |
| `packages/ai-parrot/tests/human/test_tier_events.py` | MODIFY | existing lifecycle tests | add real manual-advance assertions; update successful `_persist_result` fakes to return True | — |
| `packages/ai-parrot/tests/human/test_user_notifications.py` | MODIFY | existing notice tests | terminal winner/loser ordering and successful persistence fakes | — |
| `packages/ai-parrot/tests/human/test_advance_chain_failure.py` | MODIFY | existing failure tests | preserve chain behavior with boolean persistence contract | — |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | existing manager tests | terminal paths, cancellation and legacy escalation claims; persistence fakes return explicit booleans | — |

The nine existing `_emit(` call sites (`grep -n "_emit(" manager.py`: lines 306, 932, 1014, 1036,
1063, 1106, 1117, 1134, 1147) each gain `interaction=interaction`; `/sdd-task` re-greps them.
M3 also audits **every** `_persist_result` caller and terminal side effect, including the legacy
hot-wait forwarding branch that currently resolves its parent without persisting a parent result.
An existing fixture returning `None` from `_persist_result` must be changed to return `True` on
success, or the implementation would incorrectly exercise the losing path in legacy tests.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Event mapping (`_to_tier_event`):

  | Emission | `kind` | `tier_level` |
  |---|---|---|
  | `hitl.tier.entered` | `entered` | payload `tier_level` |
  | `hitl.tier.advanced`, cause `reject` | `escalated` | payload `from_level` |
  | `hitl.tier.advanced`, cause `timeout` | `timeout` | payload `from_level` |
  | `hitl.tier.advanced`, other cause | `advanced` | payload `from_level` |
  | `hitl.tier.action_executed` | `action_executed` | payload `tier_level` |
  | `hitl.tier.action_failed` | `action_failed` | payload `tier_level` |
  | `hitl.chain.exhausted` | `exhausted` | `interaction.current_tier_level` |
  | `hitl.tier.decided` | payload `kind` (`approved` / `rejected`) | `interaction.current_tier_level` |
  | `hitl.interaction.cancelled` | `cancelled` | `interaction.current_tier_level` |

  For the two new emissions the payload handed to `on_event` is the `HitlTierEvent` itself.
  `hitl.tier.decided` is emitted only for literal boolean approval outcomes; a completed
  conflict/non-boolean outcome does not produce either decision kind.
- `tier_name` is looked up in `interaction.policy.tiers` by level; `originator`, `source_agent`
  and `question` come from the interaction. Resolve the callback by `HitlTierEvent.tier_level`,
  not by the interaction's possibly advanced cursor.
- Callback tasks are created with `asyncio.create_task`, kept in `self._callback_tasks` and
  discarded on completion, so they are not garbage-collected mid-flight.
- Order in `receive_response`: check for an existing result → validate/accumulate/evaluate as
  today → atomically claim result → only the winner cancels the timeout task, resolves its
  future or triggers rehydration, emits a boolean decision if applicable, and schedules the
  appropriate final notice. The existing comment in `_finish_with_timeout` ("Unblock the
  waiting agent FIRST") governs the ordering of terminal effects after the claim.
- Default notice texts are Spanish, like the existing ones in `_build_user_escalation_message`:
  approved — "Tu solicitud fue aprobada."; rejected — "Tu solicitud fue rechazada.";
  conflict — "No se alcanzó un consenso sobre tu solicitud.". Tier metadata overrides are
  `approved_message`, `rejected_message`, and `conflict_message`, respectively.
- `models.py` must not import `events.py`, `navconfig` or any channel module.
- `NotifyConfig` reads `navconfig` inside its default factories (lazy), following the reason
  documented at the top of `parrot/human/__init__.py`.
- `self.logger` for all logging; Google-style docstrings; type hints on every function.

### Atomic terminal transition contract (M3)

- Use the **result key itself** as the atomic claim; do not introduce a separate lock/claim key
  with a crash window between claiming and writing. `_persist_result` calls
  `await redis.set(key, result.model_dump_json(), nx=True, ex=86400)` and normalizes its return
  to `bool`. An existing result is immutable for that key's lifetime. No unconditional terminal
  write may remain, and the original 24-hour result retention is preserved.
- Early reads in `receive_response`, `cancel_pending`, timeout and advance paths avoid known
  late work but do not replace the atomic claim. Every early exit that finds an existing result
  must first reconcile any local waiter/timer with that stored winner, exactly as for a failed
  claim below. This includes `_handle_timeout` observing completion by another worker; it must
  not leave its local BLOCK caller waiting indefinitely. The claim covers terminal ownership, not a
  redesign of consensus accumulation or transactional execution of external tier actions.
- A losing terminal path does not publish rehydration, emit a terminal lifecycle event, send
  a terminal notice, or resolve a locally pending future with its proposed result. If it owns
  a still-pending local future, load the stored winner, resolve that future with the winner and
  clean up its local timer; do not cancel `asyncio.current_task()` when that task is the timer
  performing reconciliation. Do not duplicate the winning worker's side effects. If no winner
  can be loaded after a failed claim, report the storage inconsistency and do not invent an
  outcome. `_terminate_no_applicable_tier` returns the stored winner when it loses; cancellation
  still returns False when another path won.
- Move the no-applicable-tier `exhausted` emission after its successful result claim. When
  `_escalate_to_next_tier` exhausts the chain, coordinate its `exhausted` emission with
  `_finish_with_timeout` so only the winner emits it. Extend `_finish_with_timeout` with an
  optional `emit_exhausted: bool = False` keyword for those existing exhaustion sites; emit it
  after claiming and resolving/publishing, before the terminal timeout notice. Preserve which
  paths previously emitted exhaustion rather than inventing additional exhaustion cases.
- Move the non-INTERACT terminal hand-off requester notice below `_persist_result` and waiter
  resolution/rehydration. Its external action still executes before the result is available;
  this feature does not promise exactly-once email/ticket execution. An `action_executed` or
  `action_failed` callback reports that actual action, independently of terminal ownership.
- In legacy `_escalate`, both the no-target terminal path and child-to-parent result forwarding
  must claim before resolving or publishing. Persist the forwarded result under the original
  interaction ID for both BLOCK and SUSPEND; retain existing child and public return semantics.
- Redis persistence errors propagate before new terminal effects. Never unblock with an
  unpersisted proposed result. Existing logging/error handling may report the failure but may
  not turn it into a successful claim.
- Scheduling is at most once while the terminal result key exists. A crash between persistence
  and side-effect scheduling can lose a callback/notice; there is no outbox or retry guarantee.
  Legacy manager-wide subscribers retain their existing await behavior and payload types.

### Manual source-tier advance contract (M3)

- In `_escalate_to_next_tier`, after validating that a policy exists and the depth guard permits
  traversal, capture the current level before mutating the cursor. For `cause == "reject"`
  and `_depth == 0`, emit `HitlTierAdvancedEvent(from_level=source_level,
  to_level=source_level + 1, cause="reject")` with the interaction before looking up/entering
  the next tier. This describes leaving the source tier even if the chain then exhausts.
- Remove the duplicate for that same manual step from the existing off-hours branch; that
  branch keeps its existing advancement emission for other causes. Recursion does not repeat
  the initial manual event. Preserve current off-hours traversal behavior.
- Keep `_handle_timeout`'s existing source advance emission; do not add another timeout advance
  in `_escalate_to_next_tier`. Action-failure advancement retains its existing site. Normal
  manual and timeout transitions must each produce one source callback before destination
  entry. Legacy names and payload types remain unchanged; normal manual advancement gains the
  previously missing event.

### Known Risks / Gotchas
- **Callback raises or hangs** → logged; flow unaffected (AC9).
- **Answer handled by another worker** → that worker resolves the callback from its own registry;
  needs the stable `policy_id`. A random id with callbacks logs a warning at registration.
- **Policy not registered in the handling worker** → no callback, debug log, flow unaffected.
- **Existing event-sequence tests** (`tests/human/test_tier_events.py`) may assert exact lists;
  the new `hitl.tier.entered` (`cause="start"`), `hitl.tier.decided` and
  `hitl.interaction.cancelled` emissions are additive and those assertions must be updated in
  the same task, not worked around.
- **Session without email / requester not resolvable in Teams** → no confirmation; warning
  (tool) or existing warning in `send_notification`.
- **Requester is also an approver** → receives the card and the confirmation; accepted.
- **Chain ends on the NOTIFY tier** → requester gets the existing "notify" notice; callback gets
  `action_executed`. No approved/rejected notice is possible because nobody decides.
- **Email backend fails on tier 3** → existing `action_failed` path; callback sees it.
- **Duplicate / late answers** → existing respondent dedup is insufficient. M3 adds early
  terminal checks and the cross-worker atomic result claim; every terminal path must honor it.
- **Conflicting approvals** → a conflict dictionary is truthy but is not approval. Preserve it,
  emit no boolean decision, and use the neutral notice/result formatting.
- **Custom manager** → bootstrap binds the exact manager to tools. Replacing the default later
  must not change an existing tool's routing.
- **SUSPEND timers** live in the worker that created the interaction (existing behaviour;
  `schedule_timeout=True` as the current agent does). Not changed by this feature.
- **`NotifyConfig` may hold credentials** → kept only in the manager's in-memory
  `_policy_actions`; never placed on a model that is serialized; hidden from `repr`.
- **Callbacks see approver identity and the question text** → the reference callback logs the
  interaction id, tier and respondent only, not the free-text context.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `pydantic` | existing | models |
| `navconfig` | existing | `NotifyConfig` env defaults |
| `async-notify` | existing | NOTIFY tier delivery (unchanged) |
| `redis` (`redis.asyncio`) | existing | atomic terminal result SET NX EX; isolated Redis integration tests |

No new dependency.

---

## Consequences

<!-- decision-audit: input_digest=sha256:666e5c852cd60c7dcd3996377e25e049a36140b09246b50d975ea6dcd8fd3ff2 evaluation_digest=sha256:e6f5b87ec30208cde1117395f4758ab4b9d61d92bd24b384b450f9768b98a7f9 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/hitl-interaction-actions-callbacks.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, integrations, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: audit, callbacks, escalation, hitl, msteams, notify
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "integrations",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "audit",
      "callbacks",
      "escalation",
      "hitl",
      "msteams",
      "notify"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/hitl-interaction-actions-callbacks.spec.md"
    }
  ],
  "evaluation_digest": "sha256:e6f5b87ec30208cde1117395f4758ab4b9d61d92bd24b384b450f9768b98a7f9",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:666e5c852cd60c7dcd3996377e25e049a36140b09246b50d975ea6dcd8fd3ff2",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Flow type and base branch — *Resolved in brainstorm*: feature on `dev`.
- [x] Q2. Which transitions fire the callback — *Resolved in brainstorm*: the whole tier lifecycle, one callback receiving a typed event.
- [x] Q3. How the callback is bound — *Resolved in brainstorm*: in-process callable, held in a manager registry, not serialized.
- [x] Q4. Callback failure semantics — *Resolved in brainstorm*: best-effort, fire-and-forget, logged.
- [x] Q5. Requester confirmation transport — *Resolved in brainstorm*: Teams HITL bot (`teams` channel `send_notification`).
- [x] Q6. Session without email — *Resolved in brainstorm*: skip the confirmation with a warning.
- [x] Q7. Which notices the requester gets — *Resolved in brainstorm*: interim escalation notices plus the final one, including "no decision" after Tier 3.
- [x] Q8. Abstraction scope — *Resolved in brainstorm*: generic approval tool in core plus a bootstrap helper.
- [x] Q9. Are decision events required? — *Resolved in brainstorm*: yes, mandatory; approved / rejected for APPROVAL now, single-choice and multi-choice in a follow-up.
- [x] Q10. Default timeout for INTERACT tiers built by the factories? — *Resolved in brainstorm*: 5 minutes (300 s).
- [x] Q11. Approver addresses: hardcoded or env vars? — *Resolved in brainstorm*: hardcoded in the tier definitions.
- [x] Q12. Async-only callbacks or sync too? — *Resolved in brainstorm*: async only.
- [x] Q13. Should notify config be per policy instead of process-wide? — *Resolved in brainstorm*: yes, per policy.
- [x] Q14. How does the tool obtain the requester's email? — *Resolved by spec research*: server-side, candidate (a). `AgentTalk` already wraps the turn in `agent.session(request=self.request, ...)` (`handlers/agent.py:1997`), which binds a `RequestContext` readable anywhere below through `current_context()` (`utils/helpers.py:62`); the tool reads the email from that request's session with the new `resolve_session_email`. No AgentTalk change is needed. Candidate (b) (the LLM copies it from the user context) is not used: `get_user_context()` returns `""` by default, and the value would transit the LLM.
- [x] Q15. Keep both approval tools (BLOCK and SUSPEND)? — *Resolved in brainstorm*: yes.
- [x] Q16. Streaming requester context — *Resolved by review against `f7e407900a`*: `agent.session(request=self.request, ...)` at `handlers/agent.py:1997` encloses the awaited `_handle_stream_response` call at lines 2015–2035, which iterates `bot.ask_stream` at line 2912. The streaming tool therefore inherits the bound `RequestContext`; no handler change is required.
- [x] Q18. `agents/expense_approval.py` is untracked (`/agents/*` gitignored, removed in `1fac04add8`): how is M9 delivered? — *Resolved in /sdd-task, 2026-12-02*: re-add the rewritten file with `git add -f`, so it reaches `dev` through the feature PR and its tests run in CI.
- [x] Q19. The tracked `packages/ai-parrot/tests/agents/test_expense_approval.py` tests the classes M9 removes — *Resolved in /sdd-task, 2026-12-02*: rewrite it in place as the M9 test file; the planned `tests/human/test_expense_approval_agent.py` is dropped.
- [x] Q17. When the chain ends on the email tier, the requester text is the existing "Hemos notificado a los responsables…" notice. Is that wording acceptable as the "no decision" message, or should tier 3 of the expense agent set `user_message`? — *Resolved by Jesus Lara, 2026-12-03*: tier 3 sets its own `user_message`, in English (`TIER3_USER_MESSAGE`: "All approval routes have been exhausted and the responsible approvers have been notified."), through the new `user_message` argument of `EscalationTier.notify`.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (exploration document status is `exploration`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

### Specification code-review corrections (revision 0.2)

The later code review verified current source contracts at `f7e407900a` and reproduced split
approval conflicts, repeated completion by a second respondent, and absent normal manual
advance emissions. The independent reviewer confirmed conflict classification, terminal
deduplication and custom-manager binding; the manual path was also checked with an executable
reproduction. This table records specification corrections, **not completed implementation**.

| Finding / ledger issue | Disposition | Binding correction | Required validation |
|---|---|---|---|
| Conflicting votes treated as approved — `issue:0a21555fa7a2` | CONFIRM; applied to spec | M3 literal boolean classification, neutral notice; M6 conflict-safe formatting | AC2, AC11, AC32; split ALL_REQUIRED/MAJORITY/QUORUM tests |
| Missing terminal guard — `issue:a1cbd7fd8160` | CONFIRM; applied to spec | M3 atomic result claim and all terminal writer/side-effect ordering in §7 | AC3, AC30–AC31; sequential late response and cross-manager race tests |
| Missing manual escalation event — `issue:0ffc62b0be2a` | CONFIRM; applied to spec | M3 source-tier manual advance and callback lookup by event level | AC1, AC33; real sentinel path, timeout count, off-hours and exhaustion tests |
| Custom manager not bound to tools — `issue:7e1b74cef401` | CONFIRM; applied to spec | M6 `bind_policy(..., manager=...)`; M7 resolves once and passes the exact manager | AC18–AC19, AC34; BLOCK/SUSPEND with absent/different defaults |

No finding is deferred outside FEAT-940. All implementation acceptance criteria remain unchecked
until the feature tasks implement and validate these contracts.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/integrations/hitl-tier-callbacks.md` — create: tier/policy callbacks and the event kinds, policy builders and defaults, `NotifyConfig` (env keys), `HumanApprovalTool`, `setup_hitl_policy`, the stable-`policy_id` rule for multi-worker deployments, explicit manager binding, literal boolean/conflict handling, atomic terminal ownership and best-effort delivery limits, requester confirmation, and the expense agent as worked example.
- **API modules**:
  - `parrot.human.models`
  - `parrot.human.events`
  - `parrot.human.approval`
  - `parrot.human.bootstrap`
  - `parrot.human.actions.notify`

---

## Worktree Strategy

- **Isolation**: one feature worktree (`feat-FEAT-940-hitl-interaction-actions-callbacks`); the coder engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M3 → M1 (uses `HitlTierEvent`, `TierCallback`), M3 → M2 (reads `on_event`), M3 → M4 (`register_policy(notify=NotifyConfig)`)
  - M6 → M2 (`bind_policy` reads the policy/tier), M6 → M5 (`resolve_session_email`)
  - M7 → M3 (`register_policy(notify=)`), M7 → M4, M7 → M6
  - M8 → M1, M2, M6, M7 (exports their names)
  - M9 → M2, M4, M6, M7, M8
  - M10 → M1–M9
  - M1, M2, M4 and M5 have no edge between them and are expected to run concurrently.
- **Shared files**: `manager.py` is modified only by M3; `models.py` only by M2; `tests/human/conftest.py` gains fixtures used by the M3, M6 and M7 tests (serialize those additions into the M3 task).
- **Exclusive resources**: no lockfile, migration or native build. Terminal-claim integration tests require isolated Redis keys/interaction IDs shared only by the two contending test managers, with fixture cleanup.
- **Cross-feature dependencies**: none. FEAT-938 (graph-databasetoolkit) touches no file listed here.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara (with Claude) | Initial draft from the brainstorm; requester-email path resolved by research |
| 0.2 | 2026-12-02 | Codex, at Jesus Lara's request | Applied all four code-review findings: conflict-safe decisions, atomic terminal ownership, source-tier manual escalation events, explicit manager binding; aligned tests, acceptance criteria, edit scope and docs; resolved streaming Q16 |
| 0.3 | 2026-12-02 | Jesus Lara (with Claude) | /sdd-task findings: M9 re-tracks the gitignored agent file with `git add -f` (Q18); the agent tests are rewritten in `tests/agents/test_expense_approval.py` instead of a new file (Q19); docs content test added to §4 |
