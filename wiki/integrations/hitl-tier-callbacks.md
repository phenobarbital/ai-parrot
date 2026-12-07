---
title: "HITL Tier Callbacks and Requester Confirmation (FEAT 940)"
summary: Per-tier async callbacks, decision events, requester confirmation and one-call multi-tier HITL setup.
---

# HITL Tier Callbacks and Requester Confirmation (FEAT-940)

## Purpose

A multi-tier Human-in-the-Loop agent can attach an async callback to a tier or to a whole policy and receive one
typed event for every transition: a tier is entered, a human approves or rejects, a request escalates or times out,
a tier action runs. The typical use is audit logging or persistence that is specific to one agent. The person who
triggered the request is also told the final outcome of an approval.

Use it when a request must pass through one or more reviewers and the agent author wants to declare the chain in a
few lines: tier builders with defaults, an env-driven notify configuration, a ready-made approval tool and a single
bootstrap call.

## Public API

- [`HitlTierEvent`, `TierCallback`](ref:parrot.human.events) — the event a callback receives and its type
- [`EscalationTier.interact`, `EscalationTier.notify`, `EscalationPolicy.build`](ref:parrot.human.models) — builders
- [`NotifyConfig`](ref:parrot.human.actions.notify) — ready-made async-notify configuration
- [`HumanApprovalTool`](ref:parrot.human.approval) — policy-bound approval tool (BLOCK / SUSPEND)
- [`setup_hitl_policy`](ref:parrot.human.bootstrap) — one-call wiring of channel, notify config, policy and tools

## Configuration & Parameters

### Callbacks

`EscalationTier.on_event` and `EscalationPolicy.on_event` accept an `async def` callable that takes one
`HitlTierEvent`.

- The tier callback wins over the policy callback. With neither, nothing is scheduled.
- Only async callables are accepted; a sync callable raises `ValueError` when the tier or policy is built.
- Callbacks are never serialized. `HumanInteractionManager.register_policy()` copies them into an in-memory
  registry keyed by policy id and tier level.
- Callbacks run as detached tasks. A slow or raising callback never changes or delays the interaction result;
  the error is logged with the interaction id and event kind.
- The callback is looked up by the event's `tier_level`, so the tier being left receives its own `escalated` or
  `timeout` event, and the destination tier receives `entered`.

The manager-wide `on_event` subscriber of `HumanInteractionManager` keeps working and is independent of these
callbacks.

### Event kinds

| `kind` | Fires when |
|---|---|
| `entered` | A tier starts handling the interaction, including the starting tier (`cause="start"`) |
| `approved` | A completed APPROVAL interaction resolves to the literal boolean `True` |
| `rejected` | A completed APPROVAL interaction resolves to the literal boolean `False` |
| `escalated` | A tier is left manually (`cause="reject"`, for example the Escalate button) |
| `timeout` | A tier is left because its timer expired |
| `advanced` | A tier is left for another reason, such as a failed tier action (`cause="action_failed"`) |
| `action_executed` | A NOTIFY or TICKET tier action succeeds; `action_metadata` holds the backend result |
| `action_failed` | A tier action raises or returns `error=True`; `action_metadata` is `{"reason": ...}` |
| `exhausted` | The chain ends with no tier left, or no tier is applicable at the start |
| `cancelled` | A winning `cancel_pending()` call; `action_metadata` is `{"reason": ...}` |

`approved` and `rejected` are only emitted for literal boolean APPROVAL outcomes. `respondent` and `value` are set
on those two kinds only. Every event also carries `interaction_id`, `policy_id`, `tier_level`, `tier_name`,
`originator`, `source_agent`, `question` and a UTC `timestamp` (some may be `None`).

### Builders and defaults

| Builder | Defaults |
|---|---|
| `EscalationTier.interact(name, targets)` | `channel="teams"`, `timeout=300` s (`DEFAULT_INTERACT_TIMEOUT`) |
| `EscalationTier.notify(name, to)` | `provider="email"`, `cc_originator=False`, optional `subject_template` and `user_message` |
| `EscalationPolicy.build(name, tiers)` | levels renumbered 1..n in list order; `policy_id` derived from the name |

The `EscalationTier.timeout` field default is unchanged (3600 s); only `interact()` uses 300 s. The `policy_id` from
`build()` is the lower-cased name with each run of non-alphanumeric characters replaced by a dash, so it is stable
across processes. `build()` raises `ValueError` for an empty tier list or a name that yields an empty id.

### Multi-worker rule

Register the same policy (same name, therefore same id) in **every** worker, which `configure()` does. An answer may
be handled by a worker other than the one that created the request; that worker uses its own registry. If the
policy is not registered there, no callback runs and the flow is unaffected. Registering a policy that has a
callback and a random UUID `policy_id` logs a warning.

### `NotifyConfig`

`NotifyConfig()` needs no arguments; explicit arguments win over the environment (read through `navconfig`).

| Variable | Field / option | Default |
|---|---|---|
| `HITL_NOTIFY_PROVIDER` | `default_provider` | `email` |
| `HITL_SMTP_FROM` | `default_from` | `parrot-hitl@parrot.local` |
| `HITL_SMTP_HOST` | `provider_options["hostname"]` | `localhost` |
| `HITL_SMTP_PORT` | `provider_options["port"]` | `25` |
| `HITL_SMTP_USERNAME` | `provider_options["username"]` | none |
| `HITL_SMTP_PASSWORD` | `provider_options["password"]` | none |
| `HITL_SMTP_STARTTLS` | `provider_options["use_tls"]` | `False` |
| `HITL_SMTP_SSL` | `provider_options["use_ssl"]` | `False` |

Configuration is per policy: `manager.register_policy(policy, notify=cfg)` makes that policy's NOTIFY tiers use a
dedicated `NotifyAction` built from `cfg`; other policies are unaffected. It may hold credentials, so it is kept in
memory only and `provider_options` is hidden from `repr`. `NotifyAction(notify_cfg=...)` accepts a `NotifyConfig`
or a dict.

### Requester confirmation

`HumanApprovalTool` takes the requester's email from the authenticated session (`current_context()` plus
`resolve_session_email` from `parrot.auth.session_identity`), never from a tool argument. Without an email the
request proceeds, no notice is sent and a warning is logged. With one, it is set as `originator` and
`notify_recipient`, and `notify_channel` defaults to `"teams"`.

The requester keeps receiving the interim escalation notices. A completed approval adds one final notice:

| Outcome | Default text | Override in the deciding tier's `action_metadata` |
|---|---|---|
| Approved | `Tu solicitud fue aprobada.` | `approved_message` |
| Rejected | `Tu solicitud fue rechazada.` | `rejected_message` |
| No consensus | `No se alcanzó un consenso sobre tu solicitud.` | `conflict_message` |

### `HumanApprovalTool`

Required arguments are `name`, `description`, `args_schema` and `question_template` (formatted with the validated
tool arguments). Optional ones are `context_field` (argument used as context, truncated to 500 characters),
`wait_strategy`, `notify_channel` and `source_agent`. A `severity` argument, when valid, sets the interaction
severity; otherwise it is `normal`. The model never sees policy, targets, channel, timeout or requester.

- `WaitStrategy.BLOCK` (default) waits and returns one line starting with `[approved]`, `[denied]`, `[escalated]`,
  `[timeout]`, `[cancelled]` or `[no-response]`.
- `WaitStrategy.SUSPEND` registers the request with a timeout and raises `HumanInteractionInterrupt`.

`bind_policy(policy, manager=...)` captures the first tier and one exact manager instance (the current default when
`manager` is omitted). Replacing the global default later does not reroute the tool; call `bind_policy` again.
Instead of raising, execution returns an actionable error string when no manager is bound ("approval system
unavailable"), no policy is bound ("approval system not configured") or the first tier's channel is not connected
on the bound manager ("approval channel ... is not connected").

### `setup_hitl_policy`

`await setup_hitl_policy(policy, app=None, manager=None, notify=None, tools=())`:

1. Uses `manager`, or the default human manager when omitted. With none, logs a warning and returns `False`.
2. If a tier uses the `teams` channel and it is not registered, sets up the Teams HITL channel. This needs `app` and
   `MSTEAMS_HITL_APP_ID`; any failure is logged and does not stop registration.
3. Registers the policy with `notify`.
4. Binds every tool to the policy and the same manager, then returns `True`.

A `True` result therefore does not prove that Teams is connected; the tool reports that when it runs.

## Usage Examples

A condensed version of `agents/expense_approval.py`: two interactive Teams tiers, then an email to both approvers.

```python
import logging
from typing import Any

from pydantic import Field

from parrot.bots import Agent
from parrot.human import (
    EscalationPolicy,
    EscalationTier,
    HitlTierEvent,
    HumanApprovalTool,
    WaitStrategy,
    setup_hitl_policy,
)
from parrot.human.actions.notify import NotifyConfig
from parrot.tools.abstract import AbstractToolArgsSchema

logger = logging.getLogger(__name__)

TIER1_APPROVER = "jlara@trocglobal.com"
TIER2_APPROVER = "jleon@trocglobal.com"
TIER3_USER_MESSAGE = "All approval routes have been exhausted and the responsible approvers have been notified."


class ExpenseArgs(AbstractToolArgsSchema):
    amount: float = Field(..., gt=0)
    reason: str
    requestor: str
    currency: str = "USD"
    severity: str = "normal"


async def audit_expense_decision(event: HitlTierEvent) -> None:
    if event.kind == "approved":
        logger.info("Approved %s at tier %s by %s", event.interaction_id, event.tier_level, event.respondent)
    elif event.kind == "rejected":
        logger.warning("Rejected %s at tier %s by %s", event.interaction_id, event.tier_level, event.respondent)


def build_expense_policy() -> EscalationPolicy:
    return EscalationPolicy.build(
        "expense-tiered-approval",
        [
            EscalationTier.interact("Teams Approval (Manager A)", [TIER1_APPROVER]),
            EscalationTier.interact("Teams Approval (Manager B)", [TIER2_APPROVER]),
            EscalationTier.notify(
                "Notification Escalation",
                [TIER1_APPROVER, TIER2_APPROVER],
                provider="email",
                subject_template="Expense escalation: {question}",
                user_message=TIER3_USER_MESSAGE,
            ),
        ],
        on_event=audit_expense_decision,
    )


class ExpenseApprovalAgent(Agent):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        common = dict(
            args_schema=ExpenseArgs,
            question_template="Approve {currency} {amount:,.2f} expense for {requestor}?",
            context_field="reason",
            source_agent="expense_approval",
        )
        self._quick_tool = HumanApprovalTool(
            name="request_quick_approval",
            description="Request a quick yes/no approval and wait for the answer.",
            wait_strategy=WaitStrategy.BLOCK,
            **common,
        )
        self._escalating_tool = HumanApprovalTool(
            name="request_approval_with_escalation",
            description="Request an approval and suspend the conversation until decided.",
            wait_strategy=WaitStrategy.SUSPEND,
            **common,
        )
        super().__init__(*args, **kwargs)

    def agent_tools(self) -> list:
        return [self._quick_tool, self._escalating_tool]

    async def configure(self, app: Any = None) -> None:
        await super().configure(app)
        ok = await setup_hitl_policy(
            build_expense_policy(),
            app=app or getattr(self, "app", None),
            notify=NotifyConfig(),
            tools=[self._quick_tool, self._escalating_tool],
        )
        if not ok:
            logger.warning("Expense approval HITL policy could not be configured.")
```

## Gotchas

- **Conflicting votes are not a decision.** A split vote keeps its `{"conflict": True, ...}` result, emits neither
  `approved` nor `rejected`, sends the neutral notice and formats as `[no-response]`. Any other non-boolean approval
  value is treated the same way and logs a warning.
- **Terminal ownership.** The first terminal result wins, claimed atomically with Redis `SET NX` and a 24 h TTL.
  Late or losing attempts do not overwrite it or schedule a decision, cancellation or final notice. Scheduling is
  at most once; there is no exactly-once delivery, and a crash or transport failure can lose a callback or notice.
- **Action events report actions.** `action_executed` and `action_failed` describe the email or ticket attempt
  itself, whether or not that worker then wins the terminal result.
- **Chain ending on a NOTIFY tier.** Nobody decides, so there is no `approved` or `rejected`. The callback gets
  `action_executed` and the requester gets the "responsibles were notified" notice (override with the tier's `user_message`, as the expense agent does).
- **SUSPEND timers** live in the worker that created the interaction.
- **First tier needs a channel.** `HumanApprovalTool` sends through the first tier's `channel_type`;
  `EscalationTier.interact` sets `teams` by default. A first tier that names no channel works only when the
  bound manager has exactly one channel.
- **Sensitive data.** Callbacks see the approver identity and the question text. Log identifiers, not free text.

## Related

- [Teams HITL Channel Setup Guide](hitl-teams-channel.md) — the Teams channel the interactive tiers and the requester notice use
- [HITL Tool Call Confirmation](hitl-confirmation.md) — another HITL entry point
