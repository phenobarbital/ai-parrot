---
# SDD flow type and base branch (FEAT-145).
# - type: feature  (default)  → base_branch: the base_branch in sdd/config.json (or any non-hotfix branch)
# - type: hotfix              → base_branch MUST be the hotfix_base in sdd/config.json
type: feature
base_branch: dev
# projects: parts of the codebase this doc concerns. Use the project areas of your
#   repository (`sdd/CONVENTIONS.md` § Project areas, or the `projects` list in
#   `sdd/config.json`). Unknown values warn, not fail.
projects: [ai-parrot, ai-parrot-integrations, ai-parrot-server]
# tags: free-form kebab-case keywords for organizing specs (e.g. memory, mcp).
tags: [hitl, approval, adaptive-cards, msteams, telegram, audit]
---

# Brainstorm: Reason / comment on HITL approval decisions (reject-reason-adaptive-card)

**Date**: 2026-12-08
**Author**: Jesus Lara
**Status**: exploration
**Recommended Option**: A
**Source**: GitHub issue #2320 ("HITL approval cards: optional reason/comment field (required on reject)", opened by jelitox), and its follow-up comment describing the consumer-side workaround (Trocdigital/navigator-agent-server#30, `agents/billing_approval.py`).

---

## Problem Statement

An `InteractionType.APPROVAL` interaction today offers Approve / Reject (+ Escalate for policy-bound
interactions), and the response carries only the decision: Teams submits `"value": "reject"`, which
`TeamsHumanChannel._parse_response_value` turns into `False`; Telegram maps its `yes`/`no` callback to a
bool; the web handler passes `body.value` through. Nothing records **why** someone rejected (or approved).

Who is affected:

- **Requesters / agents**: a finance flow (billing approval) gets "rejected" with no explanation, so the
  agent cannot tell the requester what to fix, and the LLM that asked for approval cannot adapt.
- **Auditors**: the HITL journal (FEAT-951) has durable evidence of the decision but not of its rationale.
- **Consumers (navigator-agent-server)**: to get a reason today they either send a second `FREE_TEXT`
  card ("You rejected …. Why?", correlated by `correlation_id`), which costs two cards, two clicks, and a
  reason that may never arrive, or they monkey-patch parrot: wrap `channel._renderer` to append an
  `Input.Text` (`id="billing_reason"`) to the approval card, and wrap `channel.on_turn` because
  `_parse_response_value` drops unknown submit fields. That works in staging with real approvers, but it
  depends on two private details (`channel._renderer` and the submit payload shape).

A second consumer case already exists: a **data-validation card** (a `SINGLE_CHOICE`) whose
"Issues found" option must carry a comment.

Why now: the consumer is shipping with private wrappers, and FEAT-993 (`hitl-update-adaptive-cards`,
merged 2026-12-08, PR #2328) just gave us resolved-card replacement and cross-approver sync. That is the
natural place to display the reason.

## Constraints & Requirements

- **Opt-in, backward compatible.** Default `comment_mode="none"` renders today's cards byte-for-byte.
  `HumanResponse.value` stays a `bool` for APPROVAL (its `_check_value_shape` validator enforces it), and
  `HitlTierEvent.value`, `InteractionResult.consolidated_value`, `_evaluate_consensus` and every
  `value is True` check keep their meaning.
- **Comment modes** (decided): `none | optional | required_on_reject | required` (required = for
  both approve and reject).
- **Enforcement** (decided): configurable `comment_enforcement: soft | strict`, **default `soft`**.
  - `soft`: a required comment is enforced only by the channel UI. If a decision arrives without one
    (API client, old client, Telegram reply never sent), the server **accepts and marks it**:
    `comment=None` plus `comment_missing=true` in the evidence and events.
  - `strict`: the manager refuses the submission, nothing is recorded, the card stays active, and
    the channel replies with a short "write the reason" message (the behavior issue #2320 asks for).
- **Channels** (decided): Teams, Web, Telegram and CLI all support it.
- **Destinations** (decided): the comment reaches (1) `on_event` callbacks (`HitlTierEvent`), (2) the
  agent / LLM tool result, (3) the durable journal plus the originator notification, and (4) the resolved
  card (FEAT-993).
- **Scope** (decided): APPROVAL (4 modes) and SINGLE_CHOICE with a **per-option** comment requirement.
- **Consensus** (decided): `on_event` carries every vote's comment, not only the deciding one.
- **LLM output** (decided): backward compatible. The tool output changes shape only when a comment
  exists.
- **Visibility and limits** (decided): the reason is shown on the resolved card of **every** synced
  approver. Max **1000 characters**: the card truncates for display, and the journal keeps the full
  (≤1000) text.
- **Telegram flow** (decided): **register the decision immediately, attach the reason afterwards** as
  an amendment. The decision is never held hostage by a missing reply.
- Async-first, Pydantic v2, aiohttp only. The journal's detail allowlist and forbidden-key screen
  (`_ALLOWED_DETAIL_KEYS` / `_FORBIDDEN_DETAIL_KEYS`) must still hold, so no raw channel metadata
  reaches durable evidence.
- The comment is untrusted human text. It must not be able to inject Markdown or card JSON into
  Teams/Telegram messages, and it is presented to the LLM as data, not instructions.
- Localizable: new card/reply strings go through `TeamsCardRenderer`'s `DEFAULT_TEXTS` override table
  (and the Telegram equivalents), consistent with issue #2319.

---

## Options Explored

### Option A: Typed comment side channel on the response (recommended)

Treat the comment as a **first-class field next to the decision**, never inside it.

- **Request side.** `HumanInteraction` gains `comment_mode` (the 4 modes) and `comment_enforcement`
  (`soft`/`strict`). `ChoiceOption` gains a per-option `comment` requirement (`none|optional|required`)
  for SINGLE_CHOICE.
- **Response side.** `HumanResponse` gains a typed `comment: str | None` field. This is required
  because the model is `extra="forbid"`, and it is preferred over `metadata`, which is raw channel data
  and is screened out of the journal. `value` stays `bool` / option key.
- **Manager.** `receive_response` normalizes the comment (strip, empty → `None`, cap 1000), evaluates
  the requirement against the decision (`required_on_reject` → only when `value is False`; per-option
  for SINGLE_CHOICE), then either refuses (strict) or accepts and marks `comment_missing` (soft).
- **Evidence.** The response lifecycle events (`hitl.response.received/approved/rejected/ignored`)
  record the comment in `details` under a **new allowlisted key `comment`** (plus `comment_missing`),
  not under the existing `reason` key. `reason` already carries machine causes such as `"duplicate"` /
  `"late"` on `hitl.response.ignored` and cancel reasons, so reusing it would collide.
- **Events.** `HitlTierEvent` gains `comment` (the deciding respondent's) and `comments` (every vote:
  respondent, decision, comment, missing flag) for `approved` / `rejected`.
- **Amendment.** A new manager entry point attaches a late comment to an already-recorded response:
  durable `hitl.response.commented` evidence, a new `commented` tier-event kind, and a resolved-card
  re-sync. Telegram uses it (decided "register now, attach later"), and any consumer can use it too,
  which replaces the "second FREE_TEXT card" workaround.
- **Channels** render per mode:
  - **Teams**: `optional` / `required` → `Input.Text id="comment"` (multiline, `maxLength=1000`,
    `isRequired` when required) above the buttons. `required_on_reject` → **Reject becomes an
    `Action.ShowCard`** that unfolds a sub-card with the required reason input and a "Confirm reject"
    submit, while Approve stays a direct submit. `_parse_response_value` keeps returning the decision,
    and the comment is read separately.
  - **Web**: the `hitl:question` payload advertises `comment_mode` and per-option requirements.
    `HITLResponseBody` accepts `comment`.
  - **Telegram**: the decision is recorded on tap. If the mode asks for a comment, the bot then
    sends a ForceReply "Reason?" prompt with a *Skip* option, and the text reply is attached via the
    amendment path.
  - **CLI**: after `Confirm.ask`, a `Prompt.ask` for the comment when the mode calls for it
    (synchronous, so the comment is atomic).
- **Outputs.**
  - `HumanTool`: returns a bare `bool` / key when there is no comment, and
    `{"approved": bool, "comment": str, ...}` (or `{"choice": key, "comment": str}`) when there is one.
  - `HumanApprovalTool`: appends ` Motivo: …` to its `[approved]` / `[denied]` string.
  - Originator notice: `_build_user_decision_message` adds the reason, and a `{comment}` placeholder
    is honored in the `approved_message` / `rejected_message` overrides.
  - Resolved card: `render_resolved` / `update_interaction` take an optional `comment`.

✅ **Pros:**
- Zero semantic change for existing consumers: the decision stays a bool, so consensus, events and
  tool outputs are untouched when no comment is configured.
- One validation point (the manager) for every channel. Strict mode works even for API-only web
  clients that bypass the UI.
- Clean audit trail: a dedicated `comment` detail key, and amendments are separate immutable events.
- Lets the consumer delete both private wrappers (`_renderer`, `on_turn`).
- Reuses what already exists: `InputText` already has `is_required` / `max_length` / `error_message`;
  `ActionSubmit.associated_inputs` and `ActionShowCard` already exist and render.

❌ **Cons:**
- Touches many files across three distributions (models, events, manager, two tools, four channels,
  the server handler).
- The Telegram amendment path adds a new lifecycle topic and tier-event kind.
- A late (amended) comment cannot reach an LLM agent that has already resumed with the decision.
  This is a documented limitation.

📊 **Effort:** Medium–High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `pydantic` (v2, existing) | New typed fields / validators on `HumanInteraction`, `ChoiceOption`, `HumanResponse`, `HitlTierEvent` | no new dependency |
| `botbuilder-core` (existing, Teams) | `Action.ShowCard`, `Input.Text` `isRequired` (Adaptive Cards ≥1.3) | parrot defaults to AC 1.4 (`DEFAULT_ADAPTIVE_CARD_VERSION`) |
| `aiogram` (existing, Telegram) | `ForceReply` for the reason prompt | already used for `_awaiting_text` flows |
| `rich` (existing, CLI) | `Prompt.ask` after `Confirm.ask` | already used by `CLIHumanChannel` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/outputs/cards/inputs.py` — `InputText` (`is_required`, `max_length`, `error_message`, `label`)
- `packages/ai-parrot/src/parrot/outputs/cards/actions.py` — `ActionSubmit.associated_inputs`, `ActionShowCard`
- `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` — `DEFAULT_TEXTS` override table, `render_resolved`, `_render_free_text` (the existing `Input.Text` pattern)
- `packages/ai-parrot/src/parrot/human/manager.py` — `_response_event`, `_update_prompts`, `_build_user_decision_message`, `_notify_originator`
- `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` — `_awaiting_text` / `_finalize_text_response` state machine (pattern for the reason prompt)

---

### Option B: Issue's literal shape — comment inside `value`

Do what issue #2320 sketches literally: the response value becomes
`{"decision": "reject", "comment": "…"}` in `HumanResponse.value` and `HitlTierEvent.value`.

✅ **Pros:**
- Smallest model diff: no new fields on `HumanResponse` / `HitlTierEvent`.
- Matches the issue text verbatim.

❌ **Cons:**
- Breaks `HumanResponse._check_value_shape` ("approval responses must be a bool"), the manager's
  `response.value is True` routing (`hitl.response.approved` vs `rejected`), `_evaluate_consensus` vote
  counting, `HitlTierEvent.value=approved`, `HumanApprovalTool`'s `consolidated_value is True` checks, and
  every external `on_event` consumer that reads `value` as a bool.
- Would need a dual-shape transition (bool or dict) everywhere, which is exactly the ambiguity the
  validator exists to prevent.
- SINGLE_CHOICE would need yet another dict shape.

📊 **Effort:** Low to start, High to make safe (large blast radius).

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| — | — | no new packages |

🔗 **Existing Code to Reuse:**
- Same channel code as Option A; the difference is only where the comment lives.

---

### Option C: Generic "companion inputs" on any interaction

Generalize: an interaction declares extra inputs (`extra_inputs: list[field spec]`, reusing the FORM
field vocabulary) plus per-decision requirement rules, and the response carries `annotations: dict`.
A comment is just one annotation. Severity pickers, attachments and cost centers would come later.

✅ **Pros:**
- Future-proof: covers the next "add a field to the approval card" request without a new feature.
- One mechanism for APPROVAL, SINGLE_CHOICE and anything else.

❌ **Cons:**
- Over-general for the stated need. Requirement rules ("required only when decision = reject / option
  = issues_found") become a mini rule language.
- Telegram cannot render arbitrary inline inputs, so each annotation becomes a follow-up prompt.
- The journal allowlist would have to admit an open-ended dict, which weakens the FEAT-951 evidence
  hygiene.
- Larger UI surface for the external web frontend.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| — | reuse FORM field mapping (`_HITL_TYPE_MAP`, `_form_field_to_spec`) | no new packages |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` — `_render_form` / `_form_field_to_spec`

---

### Option D (unconventional): Manager-chained follow-up interaction

Formalize the consumer's *first* workaround inside parrot. When a decision needs a comment, the
manager itself spawns a linked `FREE_TEXT` interaction ("Why?") with `correlation_id` set to the
original, and the answer is folded back into the original's evidence and events. Channels need no
changes, since every channel already renders FREE_TEXT.

✅ **Pros:**
- No channel-specific UI work; works identically on Teams, Web, Telegram and CLI.
- The decision is never blocked: it is recorded first, and the reason follows.

❌ **Cons:**
- Two cards and two clicks: exactly the UX issue #2320 complains about, and what the consumer
  already moved away from on Teams.
- Strict enforcement cannot be expressed: the decision is already final when the follow-up goes out.
- Each follow-up is a full interaction (timeouts, delivery attempts, journal topics), which is
  heavy for one text field.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| — | — | no new packages |

🔗 **Existing Code to Reuse:**
- `HumanInteraction.correlation_id`, the FREE_TEXT renderers of every channel.

---

## Recommendation

**Option A** is recommended because:

- It is the only option that keeps the decision's type and meaning intact (`bool` / option key) while
  delivering the comment to all four destinations the user asked for. Option B's dict value breaks
  the validator, consensus counting, event routing and every external `on_event` consumer.
- It puts validation in one place (the manager). That is what makes `comment_enforcement=strict`
  meaningful for the web API, and it keeps `soft` (the chosen default) consistent across channels via
  the `comment_missing` flag.
- It borrows Option D's good idea, *record the decision first and attach the reason later*, but only
  where the channel needs it (Telegram, as decided). Teams/Web/CLI stay single-step and atomic.
- It covers the second consumer case (SINGLE_CHOICE "Issues found") with a per-option flag, without
  Option C's rule language or open-ended journal payloads.

What we trade off: a wider diff (three distributions, ~12 files) and a new lifecycle topic plus
tier-event kind for amendments. Both are additive and covered by the existing journal/event test
patterns. The one real limitation is that an amended (late) comment cannot reach an LLM that already
resumed. Today's workaround has the same limitation, and it applies only to Telegram's two-step flow.

---

## Feature Description

### User-Facing Behavior

**Agent / flow author** (opt-in per interaction, or via `HumanApprovalTool` / policy defaults):
- `comment_mode="required_on_reject"`: the approver must give a reason to reject; approve stays one
  click.
- `comment_mode="optional"`: a comment box is shown for both decisions; it may be left empty.
- `comment_mode="required"`: a reason is needed for both approve and reject.
- SINGLE_CHOICE: each `ChoiceOption` can say `comment="required"` (e.g. "Issues found") or
  `"optional"`.
- `comment_enforcement="strict"` turns "required" into a server guarantee. With `"soft"` (default) a
  missing comment is recorded and flagged.

**Approver**
- **Teams**:
  - optional / required: a "Comment" text box above Approve / Reject.
  - required_on_reject: Reject unfolds an inline panel with "Reason (required)" and a
    "Confirm reject" button; Approve submits directly.
  - Teams' own validation blocks an empty required field. The resolved card (FEAT-993) shows
    "Rejected · Decided by … · Reason: …" on every synced approver's card, truncated for display.
- **Web**: the frontend receives `comment_mode` / per-option requirements in `hitl:question` and posts
  `comment` with the decision. The UI lives in the external frontend.
- **Telegram**: Approve / Reject act immediately ("✅ Response recorded"). If a comment is wanted,
  the bot asks "Reason?" (ForceReply) with a *Skip* button, and the reply is attached to the
  already-recorded decision.
- **CLI**: after the yes/no confirmation, a "Reason:" prompt appears when the mode asks for one.

**Requester**: the decision notice includes the reason ("Tu solicitud fue rechazada. Motivo: …"),
or the tier's `rejected_message` override with `{comment}` interpolated.

**Agent / LLM**:
- `HumanTool` returns `False` as today when there is no comment, and
  `{"approved": false, "comment": "Missing PO number"}` when there is one.
- `HumanApprovalTool` returns `"[denied] Solicitud rechazada. Motivo: Missing PO number"`.

### Internal Behavior

1. **Render.** Each channel reads `interaction.comment_mode` (APPROVAL) or `option.comment`
   (SINGLE_CHOICE) and renders the input as described above. `none` keeps today's output unchanged.
2. **Submit.**
   - Teams: the channel builds `HumanResponse(value=<bool|key>, comment=<text|None>)`. The comment
     is read from the submit field, never from `metadata`.
   - Web: the handler copies `body.comment`.
   - CLI: the comment is set inline.
   - Telegram: the response is submitted without a comment, and the reason is attached later.
3. **Manager (`receive_response`).**
   - Normalize the comment: strip it, treat whitespace-only as `None`, and cap it at 1000.
   - Compute `comment_required` from the mode and the decision.
   - `strict` with a required comment missing: refuse before the journal writes anything, and
     signal the channel. The card stays live; Web returns 422.
   - `soft`: accept, with `comment_missing=True`.
   - Record `comment` / `comment_missing` in the response events' `details`.
   - Consensus logic is unchanged and still runs on `value`.
4. **Decision.** On reaching consensus, the `hitl.tier.decided` `HitlTierEvent` carries
   `comment` (the deciding respondent's) and `comments` (all accumulated votes).
   `_build_user_decision_message` appends or interpolates the reason, and `_update_prompts` passes it
   to `update_interaction` so every synced card shows it.
5. **Tool output.** `InteractionResult.responses[*].comment` is available to `HumanTool._format_result`
   / `HumanApprovalTool.format_result`. They return the compat shape: unchanged without a comment,
   enriched with one.
6. **Amendment (Telegram, and any consumer).** `attach_comment(interaction_id, respondent, comment,
   response_id=…)`:
   - checks that the respondent is the one who decided and that the interaction is still in Redis
     (result TTL);
   - appends `hitl.response.commented` evidence;
   - emits a `commented` tier event (with the same `comment` / `comments` shape);
   - re-syncs the resolved cards;
   - optionally sends a follow-up originator notice.
   It does not change the decision.

### Edge Cases & Error Handling

- **Whitespace-only or empty comment**: treated as `None` (counts as missing).
- **Over 1000 characters**:
  - Teams blocks it client-side (`maxLength`).
  - On the server, soft truncates to 1000 and flags `comment_truncated`; strict refuses.
  - Resolved cards truncate further for display.
- **Escalate button**: carries no decision. In v1 the comment is not required, and whether to keep
  it is an Open Question.
- **Duplicate or late submission**: the comment is still recorded in the `hitl.response.ignored`
  evidence (useful audit), next to the machine `reason` ("duplicate"/"late"). The two keys do not
  collide because they are distinct.
- **Strict + Telegram**: "register now" contradicts strict refusal. Proposed default: under strict,
  Telegram holds the decision until the reason arrives (no amendment). See Open Questions.
- **Telegram process restart / multi-worker**: the reason prompt state is in-memory
  (`_awaiting_text` pattern). After a restart only the *reason* is lost, not the decision, and
  `comment_missing` stays `true`. This is a robustness argument for "register now".
- **Amendment after the result TTL, or by a different user**: refused and logged; it never changes
  the decision.
- **Timeout with `TimeoutAction.DEFAULT` / cancellation**: no comment; events carry `comment=None`
  without `comment_missing` (no human decided).
- **Injection**:
  - Teams/Telegram: escape Markdown / `parse_mode` entities, and put the text in a `TextBlock`
    value, never in card JSON templates.
  - LLM: the comment is returned as a data field (`"comment": …`), not concatenated into
    instructions. `HumanApprovalTool`'s string form quotes it.
- **Credential screen**: the `comment` detail key is a plain string, so the
  `_FORBIDDEN_DETAIL_KEYS` / `_token` screen still applies to nested keys and does not trip on it.
- **Old Teams clients without `isRequired`**: soft mode records `comment_missing`; strict mode
  refuses server-side.

---

## Capabilities

### New Capabilities
- `hitl-approval-comment`: comment modes (`none|optional|required_on_reject|required`) plus
  `comment_enforcement` (`soft|strict`) on APPROVAL interactions. Carried end-to-end: channel input →
  `HumanResponse.comment` → journal (`details.comment` / `comment_missing`) → `HitlTierEvent.comment` /
  `comments` → tool output → originator notice → resolved card. *If not built*: issue #2320 stays open
  and navigator-agent-server keeps depending on private `channel._renderer` / `on_turn` wrappers.
- `hitl-choice-option-comment`: a per-`ChoiceOption` comment requirement for SINGLE_CHOICE, with the
  same response, evidence and event path. *If not built*: the consumer's data-validation card ("Issues
  found" requires a comment) still needs a private wrapper or a second FREE_TEXT card.
- `hitl-response-comment-amendment`: attach a late comment to an already-recorded response
  (`hitl.response.commented` evidence, `commented` tier event, resolved-card re-sync). *If not built*:
  the decided Telegram flow ("register now, attach later") has no way to deliver the reason, and
  consumers keep using the two-card FREE_TEXT follow-up.

### Modified Capabilities
- `hitl-update-adaptive-cards` (FEAT-993): `render_resolved` / `HumanChannel.update_interaction` gain an
  optional `comment`, so synced resolved cards show the reason.
- `hitl-audit` (FEAT-951): the detail allowlist gains `comment`, `comment_missing` (and
  `comment_truncated`); new lifecycle topic `hitl.response.commented`.
- `hitl-interaction-actions-callbacks` (FEAT-940): `HitlTierEvent` gains `comment` / `comments`;
  `TierEventKind` gains `commented`.
- `hitl-teams-channel` (FEAT-205): approval and single-choice cards render comment inputs / ShowCard,
  and the parser reads `comment`.
- `hitl_web` (FEAT-204): the `hitl:question` payload and `HITLResponseBody` carry comment fields.
- `hitl-escalation-tier` (FEAT-194): `HumanApprovalTool` output and the tier message overrides gain
  `{comment}`.

### Deferred Capabilities
- Deferred: `hitl-comment-other-types` (MULTI_CHOICE / POLL / FORM comments) — build it when a consumer
  needs a rationale on those types. FORM can already include a free-text field.
- Deferred: `hitl-comment-edit-history` (editing or deleting a comment after the one amendment) —
  build it when audit reviewers need corrections with history.
- Deferred: `hitl-late-comment-to-agent` (delivering an amended comment to an LLM that already
  resumed, e.g. as an injected follow-up message) — build it when agents demonstrably need late
  rationale.
- Deferred: rich text or attachments in comments — build it when a flow needs evidence files (e.g.
  invoices).

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `parrot/human/models.py` (`HumanInteraction`, `ChoiceOption`, `HumanResponse`) | extends | new optional fields; defaults keep current behavior; `extra="forbid"` on `HumanResponse` means the typed field is mandatory for transport |
| `parrot/human/events.py` (`HitlTierEvent`, `TierEventKind`, `HitlEventName`, `_ALLOWED_DETAIL_KEYS`) | extends | new fields / kind / topic / allowlisted keys; additive |
| `parrot/human/manager.py` (`receive_response`, `_response_event`, decided emit, `_build_user_decision_message`, `_update_prompts`) | modifies | normalization + requirement check + strict refusal + new `attach_comment` |
| `parrot/human/tool.py` (`HumanTool._format_result`) | modifies | compat output shape when a comment exists |
| `parrot/human/approval.py` (`HumanApprovalTool.format_result`) | modifies | appends the reason |
| `parrot/human/channels/base.py` (`HumanChannel.update_interaction`) | extends | optional `comment` kwarg; default implementation ignores it |
| `parrot/human/channels/cli.py`, `web.py` | modifies | comment prompt / payload fields |
| `ai-parrot-integrations` `msteams/hitl_cards.py`, `human/channels/teams.py` | modifies | Input.Text / ShowCard rendering, `DEFAULT_TEXTS` keys, comment parsing, strict refusal reply |
| `ai-parrot-integrations` `human/channels/telegram.py` | modifies | reason prompt (ForceReply + Skip) → amendment |
| `ai-parrot-server` `handlers/web_hitl.py` (`HITLResponseBody`) | extends | `comment` field; 422 on strict refusal |
| External web frontend (not in this repo) | depends on | must render the comment input from the new payload fields |
| navigator-agent-server (consumer) | depends on | can delete its `_renderer` / `on_turn` wrappers after release; its input id `billing_reason` becomes parrot's `comment` |

No new dependencies. No breaking API change while `comment_mode="none"`.

---

## Code Context

### User-Provided Code

```text
# Source: GitHub issue #2320 (jelitox) — proposed shapes, NOT adopted verbatim (see Option B)
HumanInteraction.comment: "none" | "optional" | "required_on_reject"
TeamsCardRenderer._render_approval → Input.Text (id="comment") above the buttons
HumanResponse / HitlTierEvent.value = {"decision": "reject", "comment": "…"}
journal: details.reason (already allowlisted)
```

```text
# Source: issue #2320 follow-up comment — consumer workaround (navigator-agent-server#30)
- wraps channel._renderer, appends Input.Text id="billing_reason" to its approval cards
- wraps channel.on_turn: reject + empty reason → reply "Please write the reason in the card
  before rejecting", turn not forwarded, card stays active; otherwise stores reason by
  interaction_id and forwards; on_event('rejected') reads it
```

### Verified Codebase References

#### Classes & Signatures
```python
# From packages/ai-parrot/src/parrot/human/models.py
class ChoiceOption(BaseModel):                     # line 126
    key: str; label: str; description: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
class ConsensusMode(str, Enum):                    # line 117 — FIRST_RESPONSE, ALL_REQUIRED, MAJORITY, QUORUM
class PromptState(str, Enum):                      # line 87 — APPROVED, REJECTED, COMPLETED, RECORDED, ESCALATED, EXPIRED, CANCELLED
class HumanInteraction(BaseModel):                 # line 543
    interaction_type: InteractionType = InteractionType.FREE_TEXT
    options: Optional[List[ChoiceOption]] = None
    def _check_payload(self) -> "HumanInteraction"  # model_validator(mode="after")
class HumanResponse(BaseModel):                    # line 662
    model_config = ConfigDict(extra="forbid")
    interaction_id: str; response_id: str | None; delivery_id: str | None
    respondent: str; response_type: InteractionType; value: Any
    timestamp: datetime; metadata: Dict[str, Any]
    def _check_value_shape(self) -> "HumanResponse"
        # if rt == InteractionType.APPROVAL and not isinstance(v, bool): raise ValueError   (line 705)
class InteractionResult(BaseModel):                # line 714
    interaction_id: str; status: InteractionStatus
    responses: List[HumanResponse]; consolidated_value: Any = None
    timed_out: bool; escalated: bool; tier_level: int; action_metadata: Dict[str, Any]

# From packages/ai-parrot/src/parrot/human/events.py
TierEventKind = Literal["entered", "approved", "rejected", "escalated", "timeout", "advanced",
                        "action_executed", "action_failed", "exhausted", "cancelled"]   # line 145
class HitlTierEvent(BaseModel):                    # line 159
    kind: TierEventKind; interaction_id: str; policy_id: Optional[str]
    tier_level: int; tier_name: Optional[str]; cause: Optional[str]
    respondent: Optional[str]; value: Any; originator: Optional[str]
    source_agent: Optional[str]; question: Optional[str]
    action_metadata: Dict[str, Any]; timestamp: datetime
HitlEventName = Literal["hitl.message.received", ..., "hitl.response.received",
    "hitl.response.ignored", "hitl.response.approved", "hitl.response.rejected",
    "hitl.response.escalated", ...]                # line 188
_ALLOWED_DETAIL_KEYS = {"action_kind", "delivery_attribution", "error", "error_code", "form",
    "purpose", "question", "reason", "recipients", "requested_targets", "result_status",
    "result_summary", "response_type", "skipped"}  # line 244
_FORBIDDEN_DETAIL_KEYS = {...}                     # line 260
class HitlLifecycleEvent(BaseModel):               # line 301 — unknown detail keys rejected (line ~359)

# From packages/ai-parrot/src/parrot/human/manager.py  (class HumanInteractionManager)
_COMPATIBLE_TYPES = {...}                          # line 76
async def _emit(...)                               # line 160
def _prompt_state_for(interaction, result) -> PromptState          # line 448
async def _update_prompts(...)                     # line 461 — calls channel.update_interaction(..., state=, respondent=, decided_at=) ~line 490
def _response_event(self, *, interaction, response, event_name, tier_level, channel, recipient,
                    causation_id=None, cause=None, attribution=None) -> HitlLifecycleEvent   # line 517
    # details={"response_type": ..., "delivery_attribution": ...}  (~line 566)
async def receive_response(self, response: HumanResponse) -> Optional[PromptState]           # line 1759
    # event_name="hitl.response.approved" if response.value is True else "hitl.response.rejected"  (~line 1949)
    # HitlTierEvent(kind="approved" if approved else "rejected", respondent=..., value=approved)  (~line 2036)
def _evaluate_consensus(interaction, responses) -> tuple[bool, Any]                          # line 2163
def _build_user_decision_message(self, interaction: HumanInteraction, approved: Optional[bool]) -> str  # line 2852
    # override keys: approved_message / rejected_message / conflict_message (tier.action_metadata)
async def _notify_originator(self, interaction: HumanInteraction, message: str) -> None      # line 2873

# From packages/ai-parrot/src/parrot/human/tool.py
class HumanTool:  @staticmethod def _format_result(result: InteractionResult) -> Any         # line 381
# From packages/ai-parrot/src/parrot/human/approval.py
class HumanApprovalTool(AbstractTool):  # line 30 — format_result returns "[approved] Solicitud aprobada." (line 197) / "[denied] Solicitud rechazada." (line 199)

# From packages/ai-parrot/src/parrot/human/channels/base.py
async def update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str],
                             state: "PromptState", respondent: Optional[str] = None,
                             decided_at: Optional[datetime] = None) -> bool               # line 170
# From packages/ai-parrot/src/parrot/human/channels/web.py
class WebHumanChannel(HumanChannel):               # line 26
    def _build_question_payload(self, interaction: HumanInteraction) -> Dict[str, Any]     # line 169
# From packages/ai-parrot/src/parrot/human/channels/cli.py
    async def _prompt_approval(self, interaction: HumanInteraction) -> bool               # line 298 — rich Confirm.ask

# From packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py
DEFAULT_TEXTS: Dict[str, str] = {...}              # line 67 — approve/reject/escalate/free_text_placeholder/reply_recorded/...
class TeamsCardRenderer:                           # line 113
    def text(self, key: str) -> str                # line 187
    def render_resolved(self, interaction_id: str, state: PromptState, *, question=None,
                        respondent=None, decided_at=None) -> Dict[str, Any]   # line 201
    def _render_free_text(self, interaction)       # line 382 — InputText(id="response_text", is_multiline=True)
    def _render_approval(self, interaction) -> tuple[List[CardSection], List[ActionSubmit]]  # line 414
        # ActionSubmit data={"hitl": True, "interaction_id", "delivery_id", "value": "approve"|"reject"}
    def _render_single_choice(self, interaction)   # line 454

# From packages/ai-parrot-integrations/src/parrot/human/channels/teams.py  (class TeamsHumanChannel)
async def on_turn(self, turn_context: TurnContext) -> None                    # line 263
    # builds HumanResponse(value=parsed_value, metadata={"channel": "teams", ...}); replies reply_not_recorded / reply_recorded
@staticmethod def _infer_response_type(value: dict, parsed_value: Any) -> InteractionType   # line 468
@staticmethod def _parse_response_value(value: dict) -> Any                   # line 498
    # "value" → True/False/sentinel; selected_option; selected_options; poll_choice; response_text; else form dict
    # form fall-through strips only ("hitl", "interaction_id", "delivery_id", "field")

# From packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py  (class TelegramHumanChannel)
self._awaiting_text: Dict[int, str] = {}           # line 114 (+ _awaiting_delivery)
async def _send_approval(self, interaction, chat_id: int) -> None            # line 319 — yes/no tokens
async def _handle_callback(self, callback_query: CallbackQuery) -> None      # line 673
    # if action in ("yes", "no"): value = action == "yes"; response_type = APPROVAL  (~line 722)
async def _finalize_text_response(self, message: Message, text: str) -> None # line 903

# From packages/ai-parrot-server/src/parrot/handlers/web_hitl.py
class HITLResponseBody(BaseModel):                 # line 254 — interaction_id, value, response_type, delivery_id, response_id
    # handler builds HumanResponse(... value=body.value) (~line 426)

# From packages/ai-parrot/src/parrot/outputs/cards/
class InputText(ACElement):                        # inputs.py line 17 — max_length, is_required, label, error_message, is_multiline
class ActionSubmit(ACAction):                      # actions.py line 17 — associated_inputs: Literal["Auto", "None"] | None
class ActionShowCard(ACAction):                    # actions.py line 38 — card: Any
DEFAULT_ADAPTIVE_CARD_VERSION: str = config.get("ADAPTIVE_CARD_VERSION") or "1.4"   # spec.py line 12
# renderer.py ~line 585: elif isinstance(action, ActionShowCard): result["card"] = render(action.card)
```

#### Verified Imports
```python
from parrot.human.models import HumanResponse, HumanInteraction, ChoiceOption, InteractionResult  # models.py:662/543/126/714
from parrot.human.events import HitlTierEvent          # events.py:159
from parrot.human.approval import HumanApprovalTool    # approval.py:30
from parrot.outputs.cards import ActionShowCard, InputText  # re-exported in cards/__init__.py:11 / :36 (multi-line import)
# All of the above were import-checked against the shared venv at HEAD a1d6e8407b.
```

#### Key Attributes & Constants
- `HumanResponse.model_config` → `ConfigDict(extra="forbid")`: a new transport field must be declared (packages/ai-parrot/src/parrot/human/models.py)
- `_ALLOWED_DETAIL_KEYS` → `set[str]`; `"reason"` is already present but used for machine causes (packages/ai-parrot/src/parrot/human/events.py:244)
- `DEFAULT_ADAPTIVE_CARD_VERSION` → `"1.4"` (≥1.3 needed for `isRequired` / `associatedInputs`) (packages/ai-parrot/src/parrot/outputs/cards/spec.py:12)
- `TelegramHumanChannel.render_reject_button` → `True` (telegram.py:80) — gates the escalate row

### Does NOT Exist (Anti-Hallucination)
- ~~`HumanInteraction.comment_mode` / `comment_enforcement`~~ — not present (to be added)
- ~~`HumanResponse.comment`~~ — not present; `metadata` is raw channel data, not journaled
- ~~`ChoiceOption.comment`~~ — not present
- ~~`HitlTierEvent.comment` / `.comments`~~ — not present
- ~~`TierEventKind` value `"commented"`~~ — not present
- ~~lifecycle topic `hitl.response.commented`~~ — not present
- ~~`comment_missing` detail key~~ — not present anywhere in `packages/`
- ~~`HumanInteractionManager.attach_comment`~~ — not present
- ~~A web HITL frontend in this repo~~ — no `hitl:question` consumer under `packages/`; the UI is external
- ~~`TeamsCardRenderer` support for any input on approval cards~~ — `_render_approval` emits only the header block and two submits

---

## Parallelism Assessment

- **Internal parallelism**: there is one blocking core task: models + events + manager (fields,
  normalization, enforcement, evidence, tier event, `attach_comment`). After it lands, these tasks
  touch disjoint files and can run in parallel:
  - Teams (`hitl_cards.py`, `teams.py`)
  - Telegram (`telegram.py`)
  - Web (`web.py` + server `web_hitl.py`)
  - CLI (`cli.py`)
  - Tool outputs (`tool.py`, `approval.py`)
  - The resolved-card comment (`base.py` `update_interaction` + Teams `render_resolved`)

  The resolved-card task overlaps the Teams task on `hitl_cards.py`, so sequence those two.
- **Cross-feature independence**:
  - FEAT-993 (`hitl-update-adaptive-cards`) is merged, so there is no live conflict, but this
    feature edits the same `render_resolved` / `update_interaction` / `_update_prompts` code.
  - Issue #2319 (card label localization) will touch `DEFAULT_TEXTS` and the Telegram labels. If
    it is worked on concurrently, expect conflicts in `hitl_cards.py` and `telegram.py`.
  - FEAT-235 (`hitl-confirmation`) has all tasks done but no `completed_at`; it does not touch
    approval rendering.
  - **FEAT-995 `human-manager-fixes`** was reserved on 2026-12-08 22:44 UTC by a parallel session,
    with no spec on `origin/dev` yet. Open ledger issues in this area are about resolved-card states
    after `TimeoutAction.DEFAULT`, expired/escalated/recorded card text, and unordered
    prompt-update passes. Those touch `manager.py` (`_update_prompts`, `_prompt_state_for`) and
    Teams `render_resolved`, the same code this feature extends. Check its scope before `/sdd-spec`,
    and land after it or rebase onto it.
- **Recommended isolation**: `mixed`.
- **Rationale**: the core contract (models/events/manager) must be settled first. After that, the
  channels are independent files in two distributions, which suits parallel coder sub-worktrees, with
  only the Teams card work serialized.

---

## Open Questions

- [x] Flow type / base branch — *Owner: Jesus Lara*: feature → dev
- [x] Comment modes — *Owner: Jesus Lara*: `none | optional | required_on_reject | required`
- [x] Channels in scope — *Owner: Jesus Lara*: Teams + Web + Telegram + CLI
- [x] Destinations of the comment — *Owner: Jesus Lara*: on_event (HitlTierEvent), agent/LLM result, journal + originator notification, resolved card (FEAT-993)
- [x] Missing required comment — *Owner: Jesus Lara*: configurable `comment_enforcement: soft|strict`, default soft (accept + `comment_missing`); strict = manager refuses, card stays live
- [x] LLM output shape — *Owner: Jesus Lara*: compat — unchanged without a comment; `{"approved", "comment"}` / " Motivo: …" when present
- [x] Scope beyond APPROVAL — *Owner: Jesus Lara*: APPROVAL + SINGLE_CHOICE with a per-option requirement
- [x] Consensus comments in on_event — *Owner: Jesus Lara*: all votes (`comments`) + the deciding `comment`
- [x] Teams UX — *Owner: Jesus Lara*: by mode — Input.Text above the buttons for optional/required; `Action.ShowCard` on Reject for required_on_reject
- [x] Telegram missing-reason flow — *Owner: Jesus Lara*: record the decision on tap, attach the reason afterwards (amendment)
- [x] Visibility / limits — *Owner: Jesus Lara*: reason shown on every synced approver's resolved card; max 1000 chars (display truncation, full text in the journal)
- [ ] Strict enforcement on Telegram: "register now" contradicts strict refusal. Proposed: under `strict`, Telegram holds the decision until the reason arrives (no amendment); under `soft`, it registers now and amends — *Owner: Jesus Lara*
- [ ] Strict refusal signal: a dedicated exception (e.g. raised by `receive_response`) that channels map to a "write the reason" reply and Web maps to 422, versus a new non-terminal `PromptState`. Proposed: an exception, because `PromptState` describes what a prompt *shows* — *Owner: spec author*
- [ ] Journal key: new allowlisted `comment` (+ `comment_missing`, `comment_truncated`) versus the issue's `details.reason`. Proposed: a new key, because `reason` already carries "duplicate"/"late"/cancel causes — *Owner: Jesus Lara / jelitox*
- [ ] Originator notice: append the reason by default, or only through a `{comment}` placeholder in the tier overrides (an approver's comment may be internal-only)? — *Owner: Jesus Lara / jelitox*
- [ ] Amendment authority and window: only the deciding respondent, at most once, until the result TTL? Should it also notify the originator? — *Owner: spec author*
- [ ] Teams `required_on_reject`: should Approve also offer an optional comment (an extra Input.Text in the main body)? Inputs in the ShowCard sub-card and in the parent are both submitted, so they need distinct ids or one shared id — *Owner: spec author*
- [ ] Escalate: keep an optional comment as an escalation note (`hitl.response.escalated` details) or ignore it in v1? — *Owner: Jesus Lara*
- [ ] Policy-level defaults: should `EscalationPolicy` / `EscalationTier` / `HumanApprovalTool` expose a default `comment_mode` so that per-call configuration is not needed? — *Owner: spec author*
- [ ] External web frontend: who implements the comment input for the new `hitl:question` fields, and when? — *Owner: jelitox / frontend team*
- [ ] Coordination with issue #2319 (localization): the new strings (comment label/placeholder, required error, "Confirm reject", "Reason: {comment}", strict-refusal reply, Telegram prompt/Skip) need translation entries — *Owner: Jesus Lara*
