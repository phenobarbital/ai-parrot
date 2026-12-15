---
title: "Teams HITL Channel Setup Guide (FEAT 205)"
summary: "Configure private Teams HITL prompts, resolved-card updates, Redis delivery records, and operator-facing texts."
---

# Teams HITL Channel Setup Guide (FEAT-205)

Human-in-the-Loop over Microsoft Teams — setup, deployment prerequisites,
and usage reference.

---

## Purpose

`TeamsHumanChannel` extends the AI-Parrot HITL engine to deliver
interactions (approvals, free-text questions, choice polls, forms) to
humans via Microsoft Teams **private 1:1 chats**, rendered as Adaptive
Cards.  It mirrors the `TelegramHumanChannel` in functionality but uses
the Azure Bot Framework for transport.

Key design decisions:
- A **single, shared HITL bot identity** per process (dedicated, not the
  conversational `MSTeamsAgentWrapper` bot).
- Recipient is always an **email address**; the channel resolves it to an
  AAD object ID via Microsoft Graph.
- Proactive 1:1 bootstrap: warm path (cached `ConversationReference`) or
  cold path (`create_conversation`).
- All card submits embed `interaction_id` for deterministic correlation.
- `respondent` always taken from the BF-validated `activity.from_property`
  (never from the card payload).
- Accepted and lifecycle-completed prompts are replaced with action-free cards.
  These updates are cosmetic and best-effort; the manager's result tombstone and
  terminal claim remain authoritative.

## Public API

- [`HumanChannel.update_interaction`](ref:parrot.human.channels.base) — optional,
  channel-neutral hook for replacing a prompt already sent to one recipient.
- [`HumanInteractionManager.receive_response`](ref:parrot.human.manager) — records
  and classifies a response, returning the prompt state to display or `None` when ignored.
- [`TeamsCardRenderer.render_resolved`](ref:parrot.integrations.msteams.hitl_cards) —
  renders an action-free card for one of the seven prompt states.
- [`SentActivityStore`](ref:parrot.integrations.msteams.proactive) — stores the latest
  sent activity and delivery-specific records in Redis.
- [`TeamsHitlConfig`](ref:parrot.human.channels.teams) — environment-backed Teams
  configuration, including code-defined text overrides.

---

## Prerequisites

### Azure App Registration (HITL Bot)

1. Register a new **Bot Channel Registration** (or App Registration + Bot
   resource) in the Azure portal.
2. Note the **App ID** and **App Password** (client secret).
3. Set the messaging endpoint:
   `https://<your-host>/api/teams-hitl/messages` (or custom via `route`).

### Microsoft Graph App Registration

4. Register a separate (or the same) App Registration for Graph API access.
5. Grant the **application permission** `User.Read.All` (NOT delegated).
6. Grant admin consent.

### CRITICAL: Org-Wide Bot Installation (OQ-COLD)

> **This is a hard deployment prerequisite.**

The HITL channel bootstraps **proactive 1:1 conversations** — meaning it
initiates chats with users who have never messaged the bot.  This requires
the bot to be installed **org-wide** by a Teams tenant administrator:

1. In the Teams Admin Center, go to **Manage apps** → **Upload a custom app** (or
   publish via the app catalog).
2. Once published, go to **Setup policies** → add the app as a **pre-installed
   app** for all users (or the target group).

If the bot is NOT installed org-wide, `create_conversation` will fail and
`send_interaction` will return `False` (the engine will advance the
interaction chain with `action_failed`).  **There is no runtime fallback
in v1** — the org-wide install is required for the cold bootstrap path.

### Redis

A Redis instance is required for:
- `hitl:teams:convref:{email}` — ConversationReference cache (30-day TTL,
  refreshed on every inbound contact).
- `hitl:teams:sent:{interaction_id}` — latest-send compatibility record.
- `hitl:teams:sent:{interaction_id}:{delivery_id}` — one card delivery, used for
  targeted prompt updates.

---

## Configuration & Parameters

### Environment variables

Set these in your navconfig / `.env` file. Every variable of the HITL channel is
named `MSTEAMS_HITL_*`, so it never collides with the conversational Teams bot.

| Variable | Required | Purpose |
|---|---|---|
| `MSTEAMS_HITL_APP_ID` | yes | App ID of the HITL bot |
| `MSTEAMS_HITL_APP_PASSWORD` | yes | Client secret of the HITL bot |
| `MSTEAMS_HITL_APP_TYPE` | no | `MultiTenant` (default) or `SingleTenant`, any letter case |
| `MSTEAMS_HITL_TENANT_ID` | single-tenant bots | AAD tenant of the bot |
| `MSTEAMS_HITL_GRAPH_CLIENT_ID` | no | Graph app registration (`User.Read.All`) |
| `MSTEAMS_HITL_GRAPH_CLIENT_SECRET` | no | Its client secret |
| `MSTEAMS_HITL_GRAPH_TENANT_ID` | no | Its tenant; defaults to the bot tenant |
| `MSTEAMS_HITL_REDIS_URL` | no | Redis URL; defaults to `REDIS_URL`, then `redis://localhost:6379/0` |

```bash
# Single-tenant bot whose own app registration also holds User.Read.All
MSTEAMS_HITL_APP_ID=<bot-app-id>
MSTEAMS_HITL_APP_PASSWORD=<bot-app-password>
MSTEAMS_HITL_APP_TYPE=SingleTenant
MSTEAMS_HITL_TENANT_ID=<aad-tenant-id>
```

Rules:

- A `SingleTenant` bot without a tenant id is a configuration error, and so is
  any other app type. `setup_hitl_policy` logs it and leaves the Teams tiers
  disabled.
- When neither Graph client id nor secret is set, Graph uses the bot's own app
  registration, which must then hold `User.Read.All`. A client id without a
  secret is left as it is.
- The shared names `MSTEAMS_TENANT_ID`, `MSTEAMS_GRAPH_CLIENT_ID`,
  `MSTEAMS_GRAPH_CLIENT_SECRET` and `MSTEAMS_GRAPH_TENANT_ID` are still read
  when the `MSTEAMS_HITL_*` one is absent.

Do **not** hardcode credentials in code.

### Card and reply texts

`TeamsHitlConfig.texts` is a `dict[str, str]` configured in code. It overrides
known keys only; unknown keys are ignored. Text overrides do not currently have
environment variables, and there is no per-recipient locale selection.

| Key | English default |
|---|---|
| `state_approved` | `Approved` |
| `state_rejected` | `Rejected` |
| `state_completed` | `Completed` |
| `state_recorded` | `Vote recorded` |
| `state_escalated` | `Escalated` |
| `state_expired` | `Expired` |
| `state_cancelled` | `Cancelled` |
| `decided_by` | `Decided by {respondent}` |
| `decided_at` | `Decided at {when}` |
| `disabled` | `This request is no longer active ({reason}).` |
| `reply_recorded` | `Response recorded.` |
| `reply_not_recorded` | `Response not recorded.` |
| `reply_retry` | `Response not recorded. Please try again.` |
| `reason_withdrawn` | `withdrawn` |
| `submit` | `Submit` |
| `approve` | `Approve` |
| `reject` | `Reject` |
| `confirm` | `Confirm` |
| `confirm_selection` | `Confirm selection` |
| `submit_form` | `Submit form` |
| `vote` | `Vote` |
| `escalate` | `Escalate` |
| `free_text_placeholder` | `Enter your response` |

Keep the `{respondent}`, `{when}`, and `{reason}` placeholders in translations;
the renderer fills them at runtime.

---

## Usage Examples

### 1. Install the `msteams` extra

```bash
pip install ai-parrot-integrations[msteams]
```

### 2. Wire the channel at application startup

```python
from aiohttp import web
from parrot.human import get_default_human_manager
from parrot.human.channels.teams import TeamsHitlConfig, setup_teams_hitl

app = web.Application()
manager = get_default_human_manager()

# Config reads from environment variables automatically.
config = TeamsHitlConfig()

# One call registers the webhook route and channel.
channel = await setup_teams_hitl(app, manager, config)

# Wires response/cancel handlers on all channels.
await manager.startup()
```

### Preserve Spanish labels and replies

Credentials still come from the `MSTEAMS_HITL_*` environment variables. Pass a
complete text table in code when the deployment should retain Spanish UI:

```python
from aiohttp import web

from parrot.human import get_default_human_manager
from parrot.human.channels.teams import TeamsHitlConfig, setup_teams_hitl

SPANISH_HITL_TEXTS: dict[str, str] = {
    "state_approved": "Aprobada",
    "state_rejected": "Rechazada",
    "state_completed": "Completada",
    "state_recorded": "Voto registrado",
    "state_escalated": "Escalada",
    "state_expired": "Expirada",
    "state_cancelled": "Cancelada",
    "decided_by": "Decidida por {respondent}",
    "decided_at": "Decidida el {when}",
    "disabled": "Esta solicitud ya no está activa ({reason}).",
    "reply_recorded": "Respuesta registrada.",
    "reply_not_recorded": "Respuesta no registrada.",
    "submit": "Enviar",
    "approve": "Aprobar",
    "reject": "Rechazar",
    "confirm": "Confirmar",
    "confirm_selection": "Confirmar selección",
    "submit_form": "Enviar formulario",
    "vote": "Votar",
    "escalate": "↑ Escalar",
    "free_text_placeholder": "Escriba su respuesta",
}

app = web.Application()
manager = get_default_human_manager()
config = TeamsHitlConfig(texts=SPANISH_HITL_TEXTS)
channel = await setup_teams_hitl(app, manager, config)
await manager.startup()
```

### 3. Expose the webhook

Your aiohttp app must be reachable at `config.route` (default:
`/api/teams-hitl/messages`).  `setup_teams_hitl` excludes that route from
the navigator-auth middleware: the Bot Framework signs each request with its
own JWT, which the channel validates, and the middleware would otherwise
answer 401 to it.  If you use a reverse proxy or API gateway,
ensure HTTPS termination is in place — the Bot Framework validates the
JWT from Teams and rejects non-HTTPS endpoints in production.

---

## Per-Agent Override (OQ-9)

By default, all HITL interactions use the single shared HITL bot identity
(registered as `"teams"` on the manager).

When a specific agent or tier must present a **distinct Teams identity**
(e.g. for brand separation), create a second `TeamsHumanChannel` with
dedicated credentials and register it under a keyed name:

```python
# Default shared identity
config_default = TeamsHitlConfig()   # uses MSTEAMS_HITL_APP_ID etc.
await setup_teams_hitl(app, manager, config_default, channel_name="teams")

# Per-agent override — e.g. for "HR Escalation Bot"
config_hr = TeamsHitlConfig(
    app_id=os.environ["HR_BOT_APP_ID"],
    app_password=os.environ["HR_BOT_APP_PASSWORD"],
    # ...
)
await setup_teams_hitl(app, manager, config_hr, channel_name="teams:hr-agent")
```

In the interaction or tier config, reference the channel by key:

```python
interaction = HumanInteraction(
    channel="teams:hr-agent",
    ...
)
```

The default `"teams"` key is used for all interactions that do not specify
a named override.

---

## Interaction Types

All six `InteractionType` values are supported and rendered as Adaptive Cards:

| Type | Card UI |
|---|---|
| `FREE_TEXT` | Multiline `Input.Text` + Submit |
| `APPROVAL` | Approve (positive) / Reject (destructive) submit buttons |
| `SINGLE_CHOICE` | Compact `Input.ChoiceSet` + Submit |
| `MULTI_CHOICE` | Expanded multi-select `Input.ChoiceSet` + Submit |
| `FORM` | Per-field `Input.*` elements mapped from `form_schema` |
| `POLL` | Expanded single-select `Input.ChoiceSet` + Vote button |

Every card submit payload includes:

```json
{
    "hitl": true,
    "interaction_id": "<uuid>",
    // type-specific fields
}
```

### Policy-bound interactions (escalation)

When `interaction.policy is not None` and `TeamsHumanChannel.render_reject_button`
is `True` (the default), an `Escalate` button is appended to the card. Its label
comes from the `escalate` text key, so the Spanish example above renders
`↑ Escalar` instead:

```json
{
    "type": "Action.Submit",
    "title": "Escalate",
    "style": "destructive",
    "data": {
        "hitl": true,
        "interaction_id": "<uuid>",
        "value": "__escalate__"
    }
}
```

The `ESCALATE_OPTION_KEY` sentinel (`"__escalate__"`) is intercepted by
`manager.receive_response`, routed to `advance_chain(cause="reject")`, and
returns the `ESCALATED` prompt verdict when accepted.

---

## FORM Schema Field Mapping (OQ-5)

`form_schema` fields are mapped to Adaptive Card `Input.*` elements by their
`type` key:

| Schema `type` | Adaptive Card element |
|---|---|
| `"string"` (default) | `Input.Text` (single-line) |
| `"text"` / `"textarea"` | `Input.Text` (multiline) |
| `"integer"` / `"number"` | `Input.Number` |
| `"boolean"` | `Input.Toggle` |
| `"choice"` / `"select"` | `Input.ChoiceSet` (compact, single) |
| `"multi_choice"` / `"multi_select"` | `Input.ChoiceSet` (expanded, multi) |
| `"date"` | `Input.Date` |
| `"time"` | `Input.Time` |
| Unknown | `Input.Text` (fallback) |

Fields support `label`, `placeholder`, and `required` keys.

---

## Decision comments

The Teams channel supports decision comments (FEAT-996) through the following inputs and behaviors:

- `optional` / `required`: `Input.Text id="comment"` above the buttons (`isRequired` only for required).
- `required_on_reject`: Approve stays a direct submit and may carry an optional `comment`; Reject becomes an `Action.ShowCard` whose sub-card holds `Input.Text id="reject_comment"` (`isRequired`) and a "Confirm reject" submit.
- SINGLE_CHOICE with any commented option: `Input.Text id="comment"` whose label names the options that require it.

The comment is read with precedence `reject_comment` → `comment`.

### Text overrides

The following keys are available in `TeamsHitlConfig.texts` for customization:

| Key | English default |
|---|---|
| `comment_label` | `Comment` |
| `comment_placeholder` | `Add a comment (optional)` |
| `comment_required_label` | `Reason (required)` |
| `comment_required_error` | `Please write the reason.` |
| `comment_required_for` | `Comment (required for: {options})` |
| `confirm_reject` | `Confirm reject` |
| `resolved_comment` | `Reason: {comment}` |
| `reply_comment_required` | `Please write the reason in the card before deciding.` |

### Strict refusal

When `comment_enforcement="strict"` and a required comment is missing, Teams replies with the configured `reply_comment_required` text and leaves the card live.

### Resolved cards

Resolved cards show the deciding comment as `Reason: {comment}` when `notify_comment` is set.

## Cancel / Update

The manager calls the optional `HumanChannel.update_interaction(...)` hook for
each recorded delivery after it wins a terminal result, and for the tier being
left after escalation. Channels that do not implement the hook inherit a no-op
that returns `False`.

Teams renders every replacement with no actions:

| `PromptState` | Meaning | Delivery record after a successful update |
|---|---|---|
| `APPROVED` | A boolean approval completed as approved. | Deleted |
| `REJECTED` | A boolean approval completed as rejected. | Deleted |
| `COMPLETED` | A non-boolean interaction completed. | Deleted |
| `RECORDED` | A vote was accepted but consensus remains open. | Retained for the final result |
| `ESCALATED` | The delivery's tier was left. | Retained for the final result |
| `EXPIRED` | The interaction timed out or the escalation chain was exhausted. | Deleted |
| `CANCELLED` | The interaction was cancelled. | Deleted |

`RECORDED` and `ESCALATED` are deliberately non-terminal. Their cards have no
buttons, but their delivery records remain so the eventual terminal result can
replace them. After a successful terminal replacement, the per-delivery Redis
record is deleted. The latest-send compatibility record is separate.

When a user submits a card, `HumanInteractionManager.receive_response` returns
the state for an accepted response or `None` for an unknown, late, duplicate,
wrong-recipient, stale-tier, incompatible, or transition-losing response. For a
state verdict, Teams tries to replace `activity.reply_to_id` during the same
turn. On success it sends no extra message; if replacement fails it sends the
configured `reply_recorded` text. A `None` verdict leaves the card unchanged and
sends `reply_not_recorded`.

`cancel_interaction(interaction_id, recipient)` remains available for the older
channel-cancellation path. It replaces the latest live card with the configured
disabled/withdrawn card. It is idempotent and returns `False` when there is no
record, the recipient does not match, or the update fails.

### What a resolved card says

- Only `APPROVED`, `REJECTED` and `COMPLETED` cards show `decided_by` and
  `decided_at`. `RECORDED`, `ESCALATED`, `EXPIRED` and `CANCELLED` cards show
  neither, even if a caller passes the values.
- A decision under `FIRST_RESPONSE` names the accepted respondent and the time of
  their answer. `ALL_REQUIRED`, `MAJORITY` and `QUORUM` outcomes name nobody; the
  time is that of the terminal event.
- A timed-out interaction shows `EXPIRED`, including with `TimeoutAction.DEFAULT`.
  Only the card changes: the agent still receives the `COMPLETED` result carrying
  the default value.
- The manager stores this context with the result, in
  `action_metadata["_prompt"]` (`state`, `respondent`, `decided_at`). A clicked
  terminal card reads it from there rather than naming the clicker. If the stored
  result is missing, unreadable or predates this field, no decider is named.

### Ordering and withdrawal

Clicked, proactive and cancellation writes for one interaction are serialized, and
a `RECORDED` or `ESCALATED` write that finds a stored result is skipped. The lock
is held per manager and per channel instance: separate workers are not
coordinated.

`cancel_interaction` puts `reason_withdrawn` into the `disabled` template. If the
template cannot be rendered it returns `False` and keeps the sent record.

### When the audit journal is unavailable

On `HitlAuditUnavailable` the channel sends `reply_retry`, leaves the card and its
delivery record untouched, and re-raises. Submitting the card again answers the
same delivery, as a new submission with its own `response_id`; only a transport
redelivery of the same activity keeps that identity.

---

## ConversationReference Cache

- Key: `hitl:teams:convref:{email}` → JSON-serialised `ConversationReference`
- TTL: 30 days (configurable via `TeamsHitlConfig.convref_ttl`)
- Refreshed on every inbound contact (OQ-4)
- `service_url` updated from latest activity to avoid pinning stale URLs

---

## Sent Activity Map

- Latest-send key: `hitl:teams:sent:{interaction_id}`.
- Delivery key: `hitl:teams:sent:{interaction_id}:{delivery_id}`.
- Value: `{conversation_reference, activity_id, recipient, question}`; `question`
  is omitted only when the caller did not supply it.
- TTL: 7 days for both key forms (the `SentActivityStore` default).
- Every send writes the latest-send key; sends with a `delivery_id` also write
  the delivery key.
- A lookup with `delivery_id` falls back to the latest-send key only when that
  record names no delivery, which covers records written before per-delivery
  storage. The caller still verifies `recipient` before updating a card.
- Once `hitl:result:{interaction_id}` exists, `RECORDED` and `ESCALATED` never
  replace a card, so a late update cannot overwrite the final outcome.
- Redis provides cross-worker access; the process does not keep an in-memory sent-card map.

---

## Troubleshooting

### `send_interaction` returns `False` immediately

1. Check that the recipient email resolves via Graph (`User.Read.All` permission).
2. Check that the HITL bot is installed org-wide in Teams.
3. Look for `ProactiveDeliveryError` in the logs.

### Card submits are not received

1. Verify the webhook URL (`/api/teams-hitl/messages`) is reachable from the
   Bot Framework service.
2. Verify the app ID and password match the Bot Channel Registration.
3. Check the `Authorization` header is forwarded by your reverse proxy.

### Webhook answers 401

The log line `Teams HITL webhook: request rejected before the turn started (...)`
means the Bot Framework adapter refused the request: a missing or malformed
`Authorization` header, or a token for another app ID or tenant. Check that
`MSTEAMS_HITL_APP_ID`, `MSTEAMS_HITL_APP_TYPE` and `MSTEAMS_HITL_TENANT_ID`
match the bot registration. A hand-made probe with a fake token gets this
answer by design. A failure inside the turn is logged with its traceback as
`Error processing Teams HITL activity` and answers 500.

### Late replies after timeout

Expected behavior: the manager appends the attributable response to the audit
journal as `hitl.response.received`, classifies it as
`hitl.response.ignored` with cause `late`, and returns `None`. The channel leaves
the stale card unchanged and sends the configured `reply_not_recorded` text
(`Response not recorded.` by default). The authoritative result tombstone
`hitl:result:{interaction_id}` remains unchanged.

---

## Security Notes

- Never log `app_password`, `graph_client_secret`, or Redis credentials.
- `respondent` identity always comes from the BF-validated
  `activity.from_property.aad_object_id`.  Card payload is untrusted.
- `is_valid_respondent` in the manager enforces that the respondent is in
  `interaction.target_humans`.

---

## Gotchas

- Card replacement is best-effort and has no retry queue. Transport failures are
  logged and never reverse, delay, or fail the manager's authoritative decision.
- Proactive replacement requires an already cached
  `hitl:teams:convref:{email}`. It never bootstraps a new conversation merely to
  update a card.
- A prompt update does not invalidate a submit. A late click can still reach the
  webhook, but the manager rejects it from authoritative state and the channel
  displays the not-recorded reply.
- The clicked card can be updated once in the inbound turn and again by the
  manager's lifecycle pass. Both render the same state and are intended to be
  idempotent.
- The legacy non-policy escalation path does not immediately withdraw the
  primary target's card; the terminal lifecycle update still replaces it later.
- Unit and integration tests do **not** verify that Teams personal-chat submits
  populate `activity.reply_to_id`, that `activity.from_property.name` contains a
  display name, or that `update_activity(reply_to_id)` behaves correctly in a
  real tenant. Validate these in the development tenant. The implementation
  falls back to a text acknowledgement, and records the authenticated respondent
  ID when there is no display name.

---

## Related

- [FEAT-993 specification](https://github.com/phenobarbital/ai-parrot/blob/51c3e18bf3c3212492f01bf1a9d6a7de64191a53/sdd/specs/hitl-update-adaptive-cards.spec.md) — resolved-card lifecycle and text contracts.
- [HITL audit](hitl-audit.md) — lifecycle event topics and ordering.
- [HITL tier callbacks](hitl-tier-callbacks.md) — policy-tier event callbacks.
- [HITL decision comments](hitl-decision-comments.md) — comment modes, enforcement, and migration.
- [Telegram channel reference](https://github.com/phenobarbital/ai-parrot/blob/f5118410ed55ed6bb6bca2f91068cdf76c60b802/packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py) — another channel implementation.
- [Teams channel tests](https://github.com/phenobarbital/ai-parrot/blob/f5118410ed55ed6bb6bca2f91068cdf76c60b802/packages/ai-parrot-integrations/tests/test_teams_channel.py) — in-turn replacement coverage.
- [Teams HITL integration tests](https://github.com/phenobarbital/ai-parrot/blob/f5118410ed55ed6bb6bca2f91068cdf76c60b802/packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py) — manager-to-channel verdict coverage.
