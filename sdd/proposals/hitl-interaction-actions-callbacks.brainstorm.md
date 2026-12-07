---
# SDD flow type and base branch (FEAT-145).
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations, agents]
tags: [hitl, escalation, callbacks, audit, notify, msteams]
---

# Brainstorm: HITL Tier Lifecycle Callbacks, Requester Confirmation and Simplified Multi-Tier Definition

**Date**: 2026-12-02
**Author**: Jesus Lara (with Claude)
**Status**: exploration
**Recommended Option**: A

---

## Problem Statement

A multi-tier Human-in-the-Loop agent (reference: `agents/expense_approval.py`) can dispatch a
tier action (e.g. an MS Teams adaptive card to the Tier 1 approver) and wait for the answer, but
three things are missing or too expensive today:

1. **No per-agent hook on what happens to a tier.** When the approver approves, rejects or
   escalates — or the tier times out — the agent author has nowhere to attach code. Audit
   persistence (when the tier fired, who answered, approved or not, escalated or not) is a
   per-agent concern and must be configurable where the tier is built. The manager has a single
   process-wide `on_event` subscriber, and it does not even emit an event when a human *decides*
   (`receive_response` resolves the result without calling `_emit`).
2. **The person who triggered the HITL never gets a final confirmation.** The manager already
   tells the originator "your case was escalated" and "no answer in time", but when the request
   is actually approved or rejected nothing is sent. The requester must receive a notification
   (e.g. MS Teams, addressed to the email of their own session) with the final outcome,
   regardless of how the tier was triggered.
3. **Defining a multi-tier HITL agent takes ~590 lines of mostly boilerplate.** Each agent
   re-implements a notify config builder (`_notify_cfg`), an approval tool base class
   (`_TeamsApprovalToolBase`), Teams channel bootstrap, policy registration and tool wiring, and
   must spell out values that should have defaults (escalation timeouts, tier levels).

Affected: developers writing HITL agents (boilerplate, no audit hook), approvers' organisations
(no audit trail), and end users (no confirmation of the outcome).

The feature also re-configures `ExpenseApprovalAgent` as the reference implementation.

## Constraints & Requirements

- The callback is attached **when a tier is built** and is per-agent. It is an **in-process
  callable** (decided); it is never serialized to Redis with the interaction.
- The callback fires on the **whole tier lifecycle** (decided): tier dispatched, approved,
  rejected, manually escalated, timed out, NOTIFY/TICKET action executed or failed, chain
  exhausted, cancelled.
- **Decision events are mandatory** (decided): the manager must emit an event when a human
  decides. In scope now: APPROVAL interactions (approved / rejected). Decision events for
  single-choice and multi-choice interactions are a follow-up.
- Callbacks are **async only** (decided): a callback is an `async def`; sync callables are
  rejected at registration.
- Callbacks are **best-effort** (decided): run after the decision is resolved, fire-and-forget;
  an exception or a slow callback is logged and never blocks or alters the approval/escalation.
- The requester gets **interim + final** notices (decided): the existing "escalated" notices stay,
  plus a final one — approved, rejected, or "no decision; the responsibles were notified by
  email" when the chain ends on the NOTIFY tier.
- The final confirmation goes through the **Teams HITL bot** (decided): the registered `teams`
  `HumanChannel` and its `send_notification`, no extra credentials.
- The requester address is the **email of the user talking to the agent**, taken from their
  session. Two candidate paths, to be settled by spec research: (a) AgentTalk extracts the email
  from the session and passes it down to the tool — trusted, preferred; (b) the agent already
  receives the user's data in its user-data context, and the LLM is instructed to copy the email
  from there into the tool call — simpler, but the value then transits the LLM. When no email is
  available the confirmation is **skipped with a warning** (decided) and the request proceeds.
- **Notify configuration is per policy** (decided), not process-wide: two agents with different
  notify settings must coexist in one process.
- Interactive tiers built by the factories default to a **5-minute (300 s) timeout** (decided).
  The existing `EscalationTier.timeout` field default (3600 s) is not changed, so tiers built
  directly keep their current behaviour.
- In the reference agent the approver addresses are **hardcoded in the tier definitions**
  (decided); no env vars for them.
- Abstraction scope (decided): a **channel-agnostic approval tool in core `parrot.human`** plus a
  **bootstrap helper** that registers the Teams channel, the NOTIFY action and the policy in one
  call. Teams-specific code stays in `ai-parrot-integrations`.
- `from parrot.human.actions.notify import NotifyConfig` must give a ready-to-use config; no
  per-agent `_notify_cfg()`.
- Backwards compatible: existing `EscalationTier(...)` / `EscalationPolicy(...)` /
  `NotifyAction(notify_cfg={...})` calls and the manager-wide `on_event` keep working.
- Importing `parrot.human.models` must stay free of navconfig and channel imports (the lazy
  export design in `parrot/human/__init__.py` exists for that reason).
- gunicorn runs several workers: the Teams webhook carrying the answer may land on a worker other
  than the one that created the interaction.
- Async-first; Pydantic v2 models; `self.logger`; no new dependency.

---

## Options Explored

### Option A: Tier-attached lifecycle hooks with a manager-side hook registry

Tiers and policies gain an optional lifecycle callback. Because the tier model travels to Redis
inside the interaction, the callable is not part of the serialized state: when a policy is
registered, the manager stores its callbacks in an in-memory registry keyed by
`(policy_id, tier level)`, with a policy-level callback as the default for tiers that declare
none. Every lifecycle transition builds one typed audit event (kind, interaction id, policy id,
tier level and name, respondent, decision value, cause, originator, source agent, question,
timestamp) and hands it to the resolved callback as a fire-and-forget task. The existing
manager-wide `on_event` subscriber is fed from the same emission point, and the two missing
transitions (tier decided, interaction cancelled) are added.

On top of that: the manager sends the final requester notice when an interaction completes
(reusing `_notify_originator`), tier factory helpers and default timeouts remove the mandatory
boilerplate, `NotifyConfig` becomes an importable pre-built model, a generic approval tool
replaces `_TeamsApprovalToolBase`, and one bootstrap helper replaces the hand-written
`configure()` wiring.

✅ **Pros:**
- Matches the requirement literally: the callback is declared where the tier is built.
- Per-agent isolation: two agents with different audit sinks never see each other's events.
- One emission point serves both the tier callbacks and the legacy `on_event`.
- Fully backwards compatible; every new field is optional.

❌ **Cons:**
- Callbacks live only in process memory: each gunicorn worker must register the policy (already
  true, since every worker runs the agent's `configure()`), and the policy needs a **stable
  `policy_id`** — today it defaults to a per-process `uuid4`, so the registry key would differ
  between workers.
- Touches the two central files of the subsystem (`manager.py`, `models.py`).
- A tier model that carries a non-serializable attribute needs care (excluded from dumps,
  ignored on load).

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `pydantic` v2 | audit event model, `NotifyConfig`, tier factories | already a core dependency |
| `async-notify` | NOTIFY tier delivery (email) | already used by `NotifyBackend` |
| `navconfig` | env-driven defaults for `NotifyConfig` | read lazily, never at import time |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/human/manager.py` — `_emit`, `receive_response`, `_escalate_to_next_tier`, `_notify_originator`, `_finish_with_timeout`, `register_policy`
- `packages/ai-parrot/src/parrot/human/events.py` — the five `Hitl*Event` models as the base of the audit event vocabulary
- `packages/ai-parrot/src/parrot/human/models.py` — `EscalationTier`, `EscalationPolicy`, `HumanInteraction.originator` / `notify_channel` / `notify_recipient`
- `packages/ai-parrot/src/parrot/human/actions/notify.py` + `actions/backends/notify_provider.py` — `NotifyAction`, `NotifyBackend`
- `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` — `TeamsHumanChannel.send_notification`, `TeamsHitlConfig`, `setup_teams_hitl`
- `packages/ai-parrot/src/parrot/human/tool.py` — `HumanTool` (wait-strategy handling, result formatting) as the model for the generic approval tool

---

### Option B: Extend the manager-wide `on_event` stream; agents subscribe and filter

No per-tier API. The manager's existing `on_event` becomes a multi-subscriber list, the missing
events (decision, cancellation) are added, and each agent registers a subscriber that filters by
`policy_id` and tier level. The requester confirmation is itself implemented as a built-in
subscriber. Simplification helpers (factories, `NotifyConfig`, generic tool) are the same as in A.

✅ **Pros:**
- Smallest change to the models: `EscalationTier` stays pure data.
- One mechanism, already present and tested.
- No registry keyed by policy id, so no stable-id requirement for callbacks.

❌ **Cons:**
- The callback is *not* configured when the tier is built — it is a separate registration the
  author must remember and must filter by hand. This contradicts the stated requirement.
- Every subscriber sees every agent's events; isolation is by convention only.
- Current events carry ids but not the tier name, respondent or decision — payloads still need to
  be redesigned.

📊 **Effort:** Low–Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `pydantic` v2 | new event models | already a core dependency |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/human/manager.py` — `on_event` constructor argument and `_emit`
- `packages/ai-parrot/src/parrot/human/events.py` — event models

---

### Option C: Publish HITL lifecycle events on `navigator-eventbus`; audit as a bus consumer

The manager publishes every lifecycle transition as a bus event (`hitl.<policy>.<kind>`). Audit
persistence, requester confirmation and any future consumer (dashboards, metrics) are bus
subscribers, registered per agent by topic. Because the bus is shared across processes, the
consumer does not need to live in the worker that received the Teams webhook.

✅ **Pros:**
- Solves the multi-worker problem by construction; one worker can own audit persistence.
- Naturally extensible: more consumers without touching the manager.
- Uses a library already listed under "reuse first".

❌ **Cons:**
- The callback is no longer "a function attached to the tier"; it is infrastructure the agent
  author must understand (topics, subscription lifecycle, delivery guarantees).
- Adds an operational dependency (bus availability) to a path that today needs only Redis.
- An event delivered to every worker runs the audit callback N times unless consumer groups or
  deduplication are designed in — more design surface than the feature needs now.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `navigator-eventbus` | cross-process pub/sub | in the stack; not yet used by `parrot.human` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/human/manager.py` — `_emit` as the single publication point
- `packages/ai-parrot/src/parrot/human/events.py` — event payloads

---

## Recommendation

**Option A** is recommended because:

It is the only option where the audit callback is declared at tier construction, which is the
requirement as stated, and it keeps audit strictly per-agent. It reuses B's internals rather than
competing with them: the single emission point keeps feeding the manager-wide `on_event`, so
nothing existing breaks and a global subscriber is still possible.

What is traded off: callbacks are process-local. That is acceptable because every worker
registers the policy during `configure()`, and the cost is one explicit rule — a policy that
declares callbacks must have a stable `policy_id` (the policy builder derives it from the policy
name instead of a random `uuid4`). Option C's cross-process delivery is not needed for a
best-effort audit hook and is listed as deferred.

---

## Feature Description

### User-Facing Behavior

**Agent author.** Declares a multi-tier policy in a few lines: a Teams tier per approver and a
notify tier for the final email, each built by a factory that fills in level numbering, action
type and a default timeout. A callback is passed to a tier (or once to the policy as the default
for all tiers). The notify configuration is `NotifyConfig()` imported from
`parrot.human.actions.notify`. The approval tools are instances of a generic approval tool
configured with an args schema, a question template and a wait strategy (BLOCK or SUSPEND). One
bootstrap call registers the Teams channel, the NOTIFY action and the policy on the process-wide
manager and wires the tools.

**Approver.** No change: adaptive card with Approve / Reject / Escalate.

**Requester (the user talking to the agent over AgentTalk).** Receives on MS Teams, at the email
of their session: the existing interim notices when the case moves to the next reviewer, and a
final message — approved, rejected, or "no decision was reached; the responsibles were notified
by email". The chat answer from the agent is unchanged.

**Reference agent `ExpenseApprovalAgent`.**
- Tier 1: Teams adaptive card to `jlara@trocglobal.com`. Escalates on timeout or on the manual
  Escalate button.
- Tier 2: Teams adaptive card to `jleon@trocglobal.com`.
- Tier 3 (Tier 1 and Tier 2 both timed out): one-way email to both people.
- Requester confirmation by Teams to the session email.
- Callback: `logger.info` on approval, `logger.warning` on rejection (Postgres persistence comes
  later).
- Model: `gemini-3.6-flash` on the Google client.

### Internal Behavior

- **Hook registry.** `register_policy` records the policy's callbacks under
  `(policy_id, level)` plus a policy-level default. Resolution at emission time: tier callback →
  policy callback → none.
- **Single emission point.** Each transition produces one audit event and (a) hands it to the
  legacy `on_event` subscriber as today, (b) schedules the resolved tier callback as a detached
  task whose exceptions are caught and logged.
- **Transitions covered.** Tier dispatched; decision reached (approved / rejected, with
  respondent and value); manual escalation; timeout; action executed; action failed; chain
  exhausted; cancelled. Decision and cancellation are new emission sites.
- **Requester confirmation.** When an interaction completes with a decision, the manager sends
  the final notice through `_notify_originator` (fire-and-forget, after the waiting agent has
  been unblocked). Message text has sensible defaults and can be overridden per policy.
- **Requester identity.** The approval tool reads the authenticated session email at call time
  and sets `originator` / `notify_recipient`; `notify_channel` defaults to the registered Teams
  channel.
- **Defaults.** Tier factories number levels automatically, set the action type, and apply a
  default timeout; the policy builder derives a stable `policy_id` from the policy name.
- **`NotifyConfig`.** A model with `default_provider`, `default_from` and `provider_options`,
  whose defaults come from the environment (resolved lazily), accepted by `NotifyAction`
  alongside the current plain dict. A policy can carry its own `NotifyConfig`; like the
  callbacks, it is held in the manager's per-policy registry (it may contain credentials and is
  never serialized with the interaction).
- **Bootstrap helper.** Idempotent: registers the Teams channel only if absent (lazy import from
  the integrations package, degrading with a warning when unavailable), installs the NOTIFY
  action, registers the policy, and injects policy id / first-tier target / timeout into the
  tools.

### Edge Cases & Error Handling

- **Callback raises or hangs** → logged with interaction id and event kind; flow unaffected.
- **Answer handled by another worker** → that worker resolves the callback from its own registry;
  requires the stable `policy_id`. A policy registered with callbacks and a random id logs a
  warning.
- **Policy not registered in the handling worker** → no callback; debug log; flow unaffected.
- **Session without email** → no Teams confirmation, one warning, request proceeds.
- **Requester not resolvable in Teams** → `send_notification` already logs a warning and returns.
- **Requester is also an approver** → they receive both the card and the confirmation; acceptable.
- **Chain ends on the NOTIFY tier** → final notice says no decision was reached; the callback
  receives action-executed and chain-exhausted events.
- **Email backend fails on Tier 3** → existing behaviour (action-failed event, chain advances /
  exhausts); the callback sees the failure event.
- **Duplicate answers / late answer after timeout** → existing dedup and "result already
  persisted" guards mean a decision event fires at most once per interaction.
- **Two agents with different notify configs** → each policy carries its own `NotifyConfig`; the
  NOTIFY action resolves the config of the interaction's policy and falls back to the
  process-wide action (`manager.set_action`) only when the policy declares none.
- **Sync callable passed as callback** → rejected when the tier/policy is registered, with a
  clear error.
- **Non-APPROVAL interaction completes** (single choice, multi choice, form, free text) → no
  decision event in this feature; the other lifecycle events still fire.

---

## Capabilities

### New Capabilities
- `hitl-tier-lifecycle-callbacks`: per-tier / per-policy in-process callbacks fired on every tier
  transition with a typed audit event. *If not built*: agents cannot audit HITL decisions; the
  core requirement is unmet.
- `hitl-requester-confirmation`: final approved / rejected / no-decision notice to the user who
  triggered the HITL, via the Teams HITL bot at the session email. *If not built*: requesters
  never learn the outcome out of band.
- `hitl-policy-builders`: tier factories, default timeouts, automatic level numbering and stable
  policy ids. *If not built*: every agent keeps hand-writing tiers and timeouts.
- `hitl-decision-events`: approved / rejected events emitted by the manager for APPROVAL
  interactions, with respondent, value and tier. *If not built*: the audit callback cannot record
  the one fact it exists for.
- `hitl-notify-config`: importable `NotifyConfig` with env-driven defaults, attachable per
  policy. *If not built*: each agent keeps its own `_notify_cfg()` and agents overwrite each
  other's process-wide notify settings.
- `hitl-approval-tool`: channel-agnostic approval tool (BLOCK / SUSPEND) in core `parrot.human`.
  *If not built*: each agent keeps its own `_TeamsApprovalToolBase`.
- `hitl-policy-bootstrap`: one-call registration of Teams channel, NOTIFY action, policy and tool
  wiring. *If not built*: the ~100-line `configure()` is copied per agent.

### Modified Capabilities
- `hitl-escalation-tier` (`sdd/specs/hitl-escalation-tier.spec.md`): tier and policy models gain
  optional callbacks and factories; the manager emits decision and cancellation events.
- `hitl-teams-channel` (`sdd/specs/hitl-teams-channel.spec.md`): Teams channel bootstrap is
  reachable from the generic bootstrap helper.
- `ExpenseApprovalAgent` (`agents/expense_approval.py`): rebuilt on the new primitives with the
  jlara → jleon → email chain, session-email confirmation, logging callback, `gemini-3.6-flash`.

### Deferred Capabilities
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

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `parrot/human/models.py` | extends | optional callbacks on tier/policy, factories, default timeout constant; must stay import-light |
| `parrot/human/manager.py` | modifies | hook registry, emission on decision/cancel, final requester notice |
| `parrot/human/events.py` | extends | audit event carrying tier name, respondent, decision |
| `parrot/human/actions/notify.py` | extends | `NotifyConfig`; `NotifyAction` accepts it |
| `parrot/human/` (new modules) | adds | generic approval tool, bootstrap helper |
| `parrot/human/__init__.py` | extends | lazy exports for the new public names |
| `parrot/human/channels/teams.py` (integrations) | depends on | `setup_teams_hitl`, `TeamsHitlConfig`, `send_notification` reused as-is |
| `agents/expense_approval.py` | modifies | rewritten on the new primitives |
| `wiki/` HITL pages | modifies | document callbacks, builders, bootstrap |

No breaking change, no new dependency, no deployment change. The reference agent drops its
`EXPENSE_TIER1_APPROVER` / `EXPENSE_TIER2_APPROVER` / `EXPENSE_TIER3_EMAILS` env vars (approvers
are hardcoded in the tiers).

---

## Code Context

### User-Provided Code

```python
# Source: user-provided (desired import)
from parrot.human.actions.notify import NotifyConfig
```

### Verified Codebase References

#### Classes & Signatures
```python
# packages/ai-parrot/src/parrot/human/models.py
class EscalationActionType(str, Enum):          # line 270  INTERACT | NOTIFY | TICKET
class EscalationTier(BaseModel):                # line 278
    level: int = Field(ge=1)                    # line 281
    name: str                                   # line 282
    channel_type: Optional[str]                 # line 283
    target_humans: List[str]                    # line 290
    timeout: float = Field(default=3600.0, gt=0)  # line 291  (a default already exists)
    action_type: EscalationActionType = EscalationActionType.INTERACT  # line 292
    action_metadata: Dict[str, Any]             # line 293
class EscalationPolicy(BaseModel):              # line 325
    policy_id: str = Field(default_factory=lambda: str(uuid4()))  # line 328 (per-process random)
    name: str                                   # line 329
    tiers: List[EscalationTier]                 # line 330
class HumanInteraction(BaseModel):              # line 380
    originator: Optional[str]                   # line 433
    notify_channel: Optional[str]               # line 441
    notify_recipient: Optional[str]             # line 450
    notify_provider_options: Optional[Dict[str, Any]]  # line 458 (exclude=True)
class InteractionResult(BaseModel):             # line 541

# packages/ai-parrot/src/parrot/human/manager.py
class HumanInteractionManager:                  # line 51
    def __init__(self, channels=None, redis_url=None, reject_detector=None,
                 on_event: Optional[Callable[[str, Any], Awaitable[None]]] = None)  # line 73
    def register_policy(self, policy: EscalationPolicy) -> None      # line 99
    def set_action(self, action_type, action) -> None                # line 103 (process-wide)
    async def _emit(self, event_name: str, payload: Any) -> None     # line 113 (best-effort)
    async def request_human_input(...)                               # line 321
    async def request_human_input_async(...)                         # line 502
    async def advance_chain(self, interaction_id: str, cause: Literal[
        "timeout", "reject", "business_hours_off", "action_failed"] = "timeout")  # line 573
    async def receive_response(self, response: HumanResponse) -> None  # line 632 (no _emit, no originator notice on COMPLETED)
    async def _handle_timeout(self, interaction, channel)            # line 913
    async def _escalate_to_next_tier(...)                            # line 961
    def _build_user_escalation_message(self, interaction, tier, landed: str) -> str  # line 1232
    async def _notify_originator(self, interaction, message: str) -> None  # line 1272
    async def _finish_with_timeout(self, interaction) -> None        # line 1348

# packages/ai-parrot/src/parrot/human/events.py
class HitlTierEnteredEvent(BaseModel)           # line 37
class HitlTierAdvancedEvent(BaseModel)          # line 59
class HitlTierActionExecutedEvent(BaseModel)    # line 81
class HitlTierActionFailedEvent(BaseModel)
class HitlChainExhaustedEvent(BaseModel)

# packages/ai-parrot/src/parrot/human/actions/notify.py
class NotifyAction(EscalationAction):
    def __init__(self, *, email_cfg=None, webhook_cfg=None, notify_cfg: Optional[Dict[str, Any]] = None)

# packages/ai-parrot/src/parrot/human/actions/backends/notify_provider.py
class NotifyBackend(ActionBackend):
    def __init__(self, *, default_provider: str = "email", default_from: Optional[str] = None,
                 provider_options: Optional[Dict[str, Any]] = None)

# packages/ai-parrot/src/parrot/human/tool.py
class HumanTool(AbstractTool):                  # line 145
    def __init__(self, manager=None, *, default_channel="telegram", default_targets=None,
                 source_agent=None, wait_strategy: WaitStrategy = WaitStrategy.BLOCK, **kwargs)  # line 174

# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py
class TeamsHumanChannel(HumanChannel):          # line 72
    async def send_notification(self, recipient: str, message: str) -> None  # line 478 (recipient = email)
class TeamsHitlConfig(BaseModel)                # line 635
async def setup_teams_hitl(app, manager, config: TeamsHitlConfig, channel_name: str = "teams")  # line 713

# agents/expense_approval.py
def _notify_cfg() -> dict                       # line 133
class _TeamsApprovalToolBase(AbstractTool)      # line 195
class QuickTeamsApprovalTool(_TeamsApprovalToolBase)        # line 300 (BLOCK)
class EscalatingTeamsApprovalTool(_TeamsApprovalToolBase)   # line 341 (SUSPEND)
class ExpenseApprovalAgent(Agent)               # line 392
    llm: str = "anthropic"                      # line 401 (mismatched with the gemini model below)
    def _build_policy(...)                      # line 423
    async def configure(self, app=None)         # line 488
```

#### Verified Imports
```python
from parrot.human import (HumanInteraction, InteractionStatus, InteractionType, Severity,
                          TimeoutAction, get_default_human_manager)   # lazy exports, parrot/human/__init__.py
from parrot.human.actions.notify import NotifyAction
from parrot.human.models import EscalationActionType, EscalationPolicy, EscalationTier
from parrot.human.channels.teams import TeamsHitlConfig, setup_teams_hitl
from parrot.human.channels.base import ESCALATE_OPTION_KEY   # channels/base.py:16
from parrot.core.exceptions import HumanInteractionInterrupt
```

#### Key Attributes & Constants
- `ESCALATE_OPTION_KEY = "__escalate__"` (`parrot/human/channels/base.py:16`) — manual escalation sentinel handled in `receive_response`
- `"gemini-3.6-flash"` is a known model in `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:159`
- `AbstractTool.execute()` pops `_permission_context` before calling `_execute()` (`parrot/tools/abstract.py:1124`)
- `PermissionContext.session: UserSession(user_id, tenant_id, roles, metadata)` (`parrot/auth/permission.py:21`, `:81`)
- Agent handlers store `self._session['email']` from `userinfo` (`packages/ai-parrot-server/src/parrot/handlers/agents/abstract.py:506`)

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.human.actions.notify.NotifyConfig`~~ — does not exist yet (no `NotifyConfig` anywhere under `packages/*/src`)
- ~~`EscalationTier.on_event` / `callback` / `EscalationPolicy.on_event`~~ — no callback field exists
- ~~a HITL event for "decision reached" / "approved" / "rejected" / "cancelled"~~ — `events.py` has only the five events listed above
- ~~originator notification on `COMPLETED`~~ — `_notify_originator` is called only from `_escalate_to_next_tier` and `_finish_with_timeout`
- ~~a generic approval tool in `parrot.human`~~ — only `HumanTool` (`ask_human`) exists
- ~~`packages/ai-parrot-integrations/src/parrot/human/actions/`~~ — actions live only in core
- ~~a verified way for a tool's `_execute()` to read the session email~~ — not established (see Open Questions)
- ~~`agents/expenses_approval.py`~~ — the file is `agents/expense_approval.py`

---

## Parallelism Assessment

- **Internal parallelism**: limited. Callbacks, requester confirmation and builders all edit
  `manager.py` / `models.py`. `NotifyConfig`, the generic approval tool and the bootstrap helper
  are separate files and could run in parallel once the model changes land; the agent rewrite
  depends on everything.
- **Cross-feature independence**: no conflict found with the in-flight FEAT-938
  (graph-databasetoolkit). Any open work on `parrot/human/manager.py` must be checked at spec time.
- **Recommended isolation**: per-spec
- **Rationale**: one small subsystem with two hot files; sequential tasks in one worktree avoid
  merge churn, and the total size does not justify sub-worktrees.

---

## Open Questions

- [x] Flow type and base branch — *Owner: Jesus Lara*: feature on `dev`.
- [x] Which transitions fire the callback — *Owner: Jesus Lara*: the whole tier lifecycle, one callback receiving a typed event.
- [x] How the callback is bound — *Owner: Jesus Lara*: in-process callable, held in a manager registry, not serialized.
- [x] Callback failure semantics — *Owner: Jesus Lara*: best-effort, fire-and-forget, logged.
- [x] Requester confirmation transport — *Owner: Jesus Lara*: Teams HITL bot (`teams` channel `send_notification`).
- [x] Session without email — *Owner: Jesus Lara*: skip the confirmation with a warning.
- [x] Which notices the requester gets — *Owner: Jesus Lara*: interim escalation notices plus the final one, including "no decision" after Tier 3.
- [x] Abstraction scope — *Owner: Jesus Lara*: generic approval tool in core plus a bootstrap helper.
- [x] Are decision events required? — *Owner: Jesus Lara*: yes, mandatory; approved / rejected for APPROVAL now, single-choice and multi-choice in a follow-up.
- [ ] How does the tool obtain the requester's email? Two candidates from the owner: (a) AgentTalk extracts it from the session and sends it down (trusted; `_permission_context` is popped before `_execute()` and the handler keeps `self._session['email']`, so a path must be added); (b) the LLM reads it from the user-data context the agent already receives and passes it as a tool argument. The spec must verify what the agent actually receives in that context and pick one — *Owner: Jesus Lara / spec research*
- [x] Default timeout for INTERACT tiers built by the factories? — *Owner: Jesus Lara*: 5 minutes (300 s).
- [x] Approver addresses: hardcoded or env vars? — *Owner: Jesus Lara*: hardcoded in the tier definitions.
- [x] Async-only callbacks or sync too? — *Owner: Jesus Lara*: async only.
- [x] Should notify config be per policy instead of process-wide? — *Owner: Jesus Lara*: yes, per policy.
- [x] Keep both approval tools (BLOCK and SUSPEND) in the rebuilt agent? — *Owner: Jesus Lara*: yes.
