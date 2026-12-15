---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations, ai-parrot-server]
tags: [hitl, approval, adaptive-cards, msteams, telegram, audit]
docs:
  policy: required
  pages: [wiki/integrations/hitl-decision-comments.md, wiki/integrations/hitl-teams-channel.md, wiki/integrations/hitl-audit.md]
  api_modules: [parrot.human.models, parrot.human.events, parrot.human.manager]
---

# Feature Specification: Reason / comment on HITL approval decisions

**Feature ID**: FEAT-996
**Date**: 2026-12-09
**Author**: Jesus Lara
**Status**: approved
**Target version**: 2.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

An `InteractionType.APPROVAL` interaction offers Approve / Reject (+ Escalate when policy-bound). Its
response carries only the decision:

- Teams submits `"value": "reject"`, which `TeamsHumanChannel._parse_response_value` turns into `False`.
- Telegram maps `yes`/`no` to a bool.
- The web handler passes `body.value` through.

Nothing records **why** someone rejected (or approved).

- **Requesters / agents**: a billing approval comes back "rejected" with no explanation. The agent cannot
  tell the requester what to fix, and the LLM cannot adapt.
- **Auditors**: the HITL journal (FEAT-951) holds the decision but not its rationale.
- **Consumers (navigator-agent-server#30)** have two ways to get a reason today:
  - send a second `FREE_TEXT` card: two cards, two clicks, and the reason may never come;
  - monkey-patch parrot: wrap `channel._renderer` to add an `Input.Text` (`id="billing_reason"`), and wrap
    `channel.on_turn`, because `_parse_response_value` drops unknown submit fields. This depends on private
    details (`channel._renderer` and the submit payload shape).
- **Second consumer case**: a data-validation `SINGLE_CHOICE` card whose "Issues found" option must carry a
  comment.

Source: GitHub issue #2320 (jelitox) and its follow-up; brainstorm
`sdd/proposals/reject-reason-adaptive-card.brainstorm.md` (Option A recommended).

### Goals
- **G1**: An APPROVAL interaction can ask for a comment with `comment_mode` ∈ `none | optional |
  required_on_reject | required`. With `none` (the default) the interaction renders and behaves exactly as
  today.
- **G2**: A SINGLE_CHOICE `ChoiceOption` can declare `comment` ∈ `none | optional | required`.
- **G3**: The comment travels as a typed field next to the decision. The decision value keeps its type and
  meaning (`bool` for APPROVAL, option key for SINGLE_CHOICE).
- **G4**: `comment_enforcement` ∈ `soft | strict`, default `soft`.
  - `soft`: a decision whose required comment is missing is accepted and marked `comment_missing`.
  - `strict`: the decision is refused, nothing is recorded, and the prompt stays live.
- **G5**: The comment reaches:
  - `on_event` callbacks: `HitlTierEvent.comment`, plus every vote in `comments`;
  - the agent / LLM tool result, in the compat shape;
  - the durable journal (`details.comment`);
  - the originator notice: on by default, opt-out, with a `{comment}` placeholder;
  - the resolved card of every synced approver (max 1000 characters).
- **G6**: Teams, Web, Telegram and CLI all support it.
- **G7**: A late comment can be attached to an already-recorded decision (an amendment), as durable evidence
  plus a `commented` tier event. Telegram's "record now, add the reason afterwards" flow uses it.
- **G8**: Configuration surface:
  - `HumanInteraction` fields;
  - `HumanApprovalTool` constructor arguments (wiring, never in the LLM schema);
  - `HumanTool`, where the LLM can pass `comment_mode` and a per-option `comment`.

### Non-Goals (explicitly out of scope)
- The external web frontend that renders `hitl:question`. It is not in this repository; this feature only
  extends the payload and the response body. Once FEAT-996 merges, an issue is opened for the consumer /
  frontend team (jelitox) with the contract (payload fields, `comment` in the body, 422 `comment_required`),
  and they build the UI (§8 Q2).
- Putting the comment inside the decision value (`{"decision", "comment"}` as `value`). The brainstorm
  rejected this (Option B): it breaks `HumanResponse._check_value_shape`, consensus counting, and every
  `value is True` consumer.
- Deferred: `hitl-comment-other-types` (MULTI_CHOICE / POLL / FORM comments). Build it when a consumer
  needs a rationale on those types; FORM can already carry a free-text field.
- Deferred: `hitl-comment-edit-history` (editing or deleting a comment after the one amendment). Build it
  when audit reviewers need corrections with history.
- Deferred: `hitl-late-comment-to-agent` (delivering an amended comment to an LLM that already resumed).
  Build it when agents demonstrably need late rationale.
- Deferred: rich text / attachments in comments. Build it when a flow needs evidence files.
- Deferred: an `EscalationPolicy` / `EscalationTier` default `comment_mode` (per-tier rationale, e.g. "tier
  2 must justify"). Build it when a policy needs it; v1 configures the mode per interaction / tool.
- Deferred: a comment on the Escalate action (an escalation note). Build it when escalation rationale is
  requested; v1 ignores any comment sent with the escalate sentinel.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:9bc7ae92e021c359b026adcad7b602d87e492fcc139b9597d55e201f16d116e5 evaluation_digest=sha256:ca32d84f6966d14a31620c94c240fbb9ba18a57de4355ba83c608b73f14a4bfc rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

The comment is a **first-class field next to the decision, never inside it** (brainstorm Option A).

**Request side**
- `HumanInteraction` gains:
  - `comment_mode`: APPROVAL only;
  - `comment_enforcement`: `soft` by default;
  - `notify_comment`: `True` by default.
- `ChoiceOption` gains a per-option `comment` requirement.
- A pure helper, `comment_requirement(interaction, value)`, turns the mode plus the decision into `none |
  optional | required`. The manager uses it, and so does any channel that must know whether to ask:
  - `required_on_reject` is `required` only when `value is False`;
  - SINGLE_CHOICE uses the chosen option;
  - every other type, and the escalate sentinel, give `none`.

**Response side**
- `HumanResponse` gains `comment: Optional[str]`. The model is `extra="forbid"`, and `metadata` is raw
  channel data that never reaches the journal, so a typed field is required.
- `value` is unchanged, so consensus (`_evaluate_consensus`), event routing (`value is True`) and
  `HumanResponse._check_value_shape` are untouched.

**Manager (`receive_response`)**
1. Normalizes the comment: strip; whitespace-only or non-string becomes `None`; truncate to
   `COMMENT_MAX_LENGTH = 1000` and flag `comment_truncated`. Truncation behaves the same in both
   enforcement modes. A comment sent to an interaction that asks for none (APPROVAL with
   `comment_mode="none"`, a SINGLE_CHOICE whose options all declare `comment="none"`, or any other
   interaction type) is discarded, so a default interaction behaves exactly as today even when a client
   sends a comment (G1). The normalized comment is written back to `response.comment`, so the channel that
   submitted it can read the stored text after the callback returns.
2. If the interaction is `strict`, the requirement is `required`, the comment is missing and the
   interaction has no result yet, it raises `HitlCommentRequired` **before** the receipt is journaled.
   Nothing is recorded:
   - Teams replies "write the reason" and leaves the card live;
   - Web returns 422;
   - CLI re-prompts;
   - Telegram never submits without a reason in strict mode (it holds the decision).
3. In `soft` mode the response is accepted. The response lifecycle events carry, under new allowlisted
   detail keys, `details.comment`, `details.comment_missing` and `details.comment_truncated`. The existing
   `reason` key keeps its meaning (machine causes on `hitl.interaction.*` terminal events).

**Decision**
- The `hitl.tier.decided` `HitlTierEvent` carries:
  - `comment` and `comment_missing`: from the **deciding response**, which is the same response whose
    respondent the event reports in `respondent` and the cards show in "Decided by". Today that is the last
    response. FEAT-995 is changing how the decider is picked, and the comment follows whatever it picks;
  - `comments`: one `ResponseComment` per accumulated vote (respondent, value, comment, comment_missing).
- `_build_user_decision_message` appends ` Motivo: <comment>` when `notify_comment` is set and a comment
  exists. A tier override (`approved_message` / `rejected_message`) that contains `{comment}` gets it
  substituted instead (plain `str.replace`, never `str.format`).
- `_update_prompts` passes the deciding comment to `HumanChannel.update_interaction(comment=…)`, so every
  synced approver's resolved card (FEAT-993) shows "Reason: …".

**Tool output (backward compatible)**
- `HumanTool` returns exactly today's value when no response carries a comment. Otherwise it returns:
  - APPROVAL: `{"approved": bool, "comment": str|None, "comments": [...]}`;
  - SINGLE_CHOICE: `{"choice": key, "comment": ..., "comments": [...]}`.
- `HumanApprovalTool` appends ` Motivo: <c1> | <c2> …` (the non-empty comments in vote order) to its
  `[approved]` / `[denied]` line.

**Amendment**
- `HumanInteractionManager.attach_comment(interaction_id, respondent, response_id, comment)` finds the
  decision receipt by its deterministic event id. It refuses when there is no receipt, when the decision
  already has a comment (in the receipt or a prior amendment), when the normalized comment is empty, or
  when the interaction has expired.
- On success it:
  - appends `hitl.response.commented` evidence;
  - emits `HitlTierEvent(kind="commented")`;
  - when the interaction is terminal, re-syncs the prompts with the comment and sends a follow-up
    originator notice (if `notify_comment`).
- It never changes the decision, the persisted `InteractionResult`, or consensus.
- Channels receive it through `HumanChannel.register_comment_handler`, which `startup()` wires next to the
  response and cancel handlers.

**Channels**
- **Teams**:
  - `optional` / `required`: `Input.Text id="comment"` above the buttons (`maxLength=1000`; `isRequired`
    when `required`).
  - `required_on_reject`: Approve stays a direct submit and may carry an optional `comment`; Reject becomes
    an `Action.ShowCard` whose sub-card holds `Input.Text id="reject_comment"` (`isRequired`) and a
    "Confirm reject" submit.
  - SINGLE_CHOICE with any commented option: `Input.Text id="comment"` whose label names the options that
    require it.
  - The comment is read with precedence `reject_comment` → `comment`.
- **Web**: the `hitl:question` payload advertises `comment_mode`, `comment_enforcement`,
  `comment_max_length` and per-option `comment`. `HITLResponseBody.comment` is passed through, and
  `HitlCommentRequired` maps to 422.
- **Telegram**:
  - `soft`: the tap records the decision as today. If the requirement is not `none`, the bot then sends a
    reason prompt with an inline *Skip* button, and the reply goes to `attach_comment`. Telegram allows one
    `reply_markup` per message, so this prompt carries the Skip button and no ForceReply; the per-chat
    text filter catches the reply either way.
  - `strict` + `required`: the tap holds the decision, and decision plus reason are submitted together
    when the reply arrives (§8 Q1). If the process restarts first, the held decision is lost and the
    interaction falls to its timeout.
- **CLI**: a `Prompt.ask` for the comment after the decision when the requirement is not `none`. In strict
  mode it re-prompts until non-empty.

### Component Diagram
```
Channel UI (Teams card · Web payload · Telegram prompt · CLI prompt)
   │  decision value + comment
   ▼
HumanResponse(value=<bool|key>, comment=<str|None>)
   ▼
HumanInteractionManager.receive_response
   ├─ _normalize_comment ─ strip · empty→None · ≤1000 (+comment_truncated)
   ├─ comment_requirement(interaction, value)
   │     strict ∧ required ∧ missing ∧ no result ──→ raise HitlCommentRequired (nothing journaled)
   ├─ _response_event(details += comment | comment_missing | comment_truncated) ──→ HitlEventJournal
   ├─ consensus on value (unchanged)
   └─ decided ──→ HitlTierEvent(approved|rejected, comment, comment_missing, comments[]) ──→ on_event
                ├─→ _build_user_decision_message(…, comment) ──→ _notify_originator
                ├─→ _update_prompts(…, comment) ──→ HumanChannel.update_interaction(comment=) ──→ resolved cards
                └─→ InteractionResult.responses[*].comment ──→ HumanTool / HumanApprovalTool output

Telegram (soft) ─ reason reply ─→ CommentCallback = HumanInteractionManager.attach_comment
   └─ hitl.response.commented evidence · HitlTierEvent(commented) · prompt re-sync · follow-up notice
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `HumanInteraction` / `ChoiceOption` / `HumanResponse` (`parrot/human/models.py`) | extends | new optional fields; defaults reproduce today's behavior |
| `HitlTierEvent` / `TierEventKind` / `HitlEventName` / `_ALLOWED_DETAIL_KEYS` (`parrot/human/events.py`) | extends | `comment`, `comment_missing`, `comments`; kind `commented`; topic `hitl.response.commented`; keys `comment`, `comment_missing`, `comment_truncated` |
| `HumanInteractionManager` (`parrot/human/manager.py`) | modifies | normalization, strict refusal, evidence, tier event, notice, prompt sync, `attach_comment`, handler wiring |
| `HumanChannel` (`parrot/human/channels/base.py`) | extends | `update_interaction(comment=)`, `register_comment_handler`, `CommentCallback` |
| `HumanTool` / `HumanApprovalTool` (`parrot/human/tool.py`, `approval.py`) | modifies | configuration surface and compat output |
| `CLIHumanChannel` / `WebHumanChannel` | modifies | comment prompt / payload fields |
| `TeamsCardRenderer` / `TeamsHumanChannel` (ai-parrot-integrations) | modifies | inputs, ShowCard, texts, comment parsing, strict refusal reply, resolved comment |
| `TelegramHumanChannel` (ai-parrot-integrations) | modifies | reason prompt, strict hold, comment handler, plain-text fallback for notices |
| `HITLResponseBody` / respond handler (`ai-parrot-server/.../handlers/web_hitl.py`) | extends | `comment` field, 422 on `HitlCommentRequired` |
| `PostgresHitlAuditSubscriber` (`parrot/human/audit.py`) | depends on | `event_name` is a `text` column: the new topic needs no migration |

### Data Models
```python
# parrot/human/models.py
CommentMode = Literal["none", "optional", "required_on_reject", "required"]
OptionCommentMode = Literal["none", "optional", "required"]
CommentEnforcement = Literal["soft", "strict"]
COMMENT_MAX_LENGTH: int = 1000

class ChoiceOption(BaseModel):          # + comment
    comment: OptionCommentMode = "none"

class HumanInteraction(BaseModel):      # + 3 fields
    comment_mode: CommentMode = "none"
    comment_enforcement: CommentEnforcement = "soft"
    notify_comment: bool = True

class HumanResponse(BaseModel):         # + comment (extra="forbid" stays)
    comment: Optional[str] = None

# parrot/human/events.py
class ResponseComment(BaseModel):
    respondent: str
    value: Any
    comment: Optional[str] = None
    comment_missing: bool = False

class HitlTierEvent(BaseModel):         # + 3 fields
    comment: Optional[str] = None
    comment_missing: bool = False
    comments: List[ResponseComment] = Field(default_factory=list)
```

### New Public Interfaces
```python
from parrot.human.models import HitlCommentRequired, comment_requirement, COMMENT_MAX_LENGTH
from parrot.human.events import ResponseComment
HumanInteractionManager.attach_comment(interaction_id, respondent, response_id, comment) -> bool
HumanChannel.register_comment_handler(callback: CommentCallback) -> None
HumanChannel.update_interaction(..., comment: Optional[str] = None) -> bool
HumanApprovalTool(..., comment_mode=..., comment_enforcement=..., notify_comment=...)
HumanToolInput.comment_mode            # LLM-facing; options dicts accept "comment"
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: comment contract (models + events) | R7 | `ChoiceOption` / `HumanInteraction` / `HumanResponse` — verified: `models.py:126/543/662`; `HitlTierEvent` — `events.py:159`; `_ALLOWED_DETAIL_KEYS` — `events.py:244`. Nothing covers a comment field: Does NOT Exist `HumanResponse.comment`, `comment_mode` (query: `grep -rnw comment_mode packages/ai-parrot/src/parrot/human`) | G1, G2, G3, G4, AC1–AC4 | 7 fields, 3 aliases, 1 constant, 1 exception, 1 helper, 1 model | ~70 |
| M2: manager comment flow | R7 | `_response_event` `manager.py:517`, `_emit` `:160`, `_update_prompts` `:461`, `_notify_originator` `:2873`, `HitlEventJournal.get/append` `journal.py:441/360`, deterministic `_response_event_id` `manager.py:506`. Does NOT Exist `attach_comment`, `hitl.response.commented` (query: `grep -rnw attach_comment packages/ai-parrot/src/parrot/human`) | G3, G4, G5, G7, AC4–AC11 | 2 private helpers, 1 public method, 5 site changes | ~170 |
| M3: channel base contract | R6 | `HumanChannel.update_interaction` `channels/base.py:170`, `register_cancel_handler` pattern `:214`, `ResponseCallback` alias `:47` | G5, G7, AC9, AC12 | 1 kwarg, 1 default method, 1 alias | ~25 |
| M4: tool configuration + output | R7 | `HumanToolInput` `tool.py:33`, option parsing `tool.py:242`, `HumanTool._format_result` `tool.py:381`, `HumanApprovalTool.__init__` / `build_interaction` / `format_result` `approval.py:37/133/178`. Does NOT Exist `HumanToolInput.comment_mode`, `HumanApprovalTool(comment_mode=)` (query: `grep -nw comment_mode packages/ai-parrot/src/parrot/human/tool.py packages/ai-parrot/src/parrot/human/approval.py` → 0) | G5, G8, AC13–AC15 | 1 schema field, ctor args, 2 output branches | ~60 |
| M5: Teams rendering + channel | R7 | `InputText` (`is_required`, `max_length`) `outputs/cards/inputs.py:17`, `ActionShowCard` `actions.py:38`, `ActionSubmit.associated_inputs` `actions.py:20`, `DEFAULT_TEXTS` `hitl_cards.py:67`, `render_resolved` `:201`, `on_turn` `teams.py:263`. Does NOT Exist: any input on `_render_approval` (query: `sed -n 414,452p hitl_cards.py`) | G1, G2, G4, G5, G6, AC16–AC19 | 3 render branches, 1 parser, 1 refusal reply, ~8 texts | ~120 |
| M6: Telegram reason flow | R7 | `_awaiting_text` state machine `telegram.py:114`, `_handle_callback` `:673`, `_finalize_text_response` `:903`, `_store_interaction_meta` `:1330`, `send_notification` `:259`. Does NOT Exist: any comment prompt (query: `grep -n comment telegram.py`) | G4, G6, G7, AC20–AC22 | awaiting-comment state, prompt + Skip, strict hold, comment handler, notice fallback | ~130 |
| M7: Web payload + respond endpoint | R6 | `_build_question_payload` `channels/web.py:169`, `HITLResponseBody` `web_hitl.py:254`, `HumanResponse(...)` `web_hitl.py:426`, error mapping `web_hitl.py:437` | G4, G6, AC23–AC24 | payload keys, 1 body field, 1 kwarg, 1 except clause | ~25 |
| M8: CLI comment prompt | R7 | `_capture_response` `channels/cli.py:266`, `rich.prompt.Prompt` `cli.py:37`, `HumanResponse(...)` `cli.py:133`. Does NOT Exist `CLIHumanChannel._prompt_comment` (query: `grep -n comment packages/ai-parrot/src/parrot/human/channels/cli.py` → 0) | G4, G6, AC25 | 1 prompt helper + call site | ~30 |
| M9: documentation | R7 | `wiki/integrations/hitl-teams-channel.md`, `wiki/integrations/hitl-audit.md` (existing pages). Does NOT Exist `wiki/integrations/hitl-decision-comments.md` (query: `ls wiki/integrations \| grep comment` → 0) | §10, AC27 | 1 new page, 2 page updates | docs |

Totals: 9 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 7 · deferred 6 · est. new LOC ~630

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not
  here goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | field names, types, defaults, exception, helper truth table fixed in the skeleton | — |
| M2 | no | — | journal ordering, receipt-id lookup, refusal placement before `journal.append` need judgement |
| M3 | yes | exact signatures fixed | — |
| M4 | yes | compat output shapes and the approval suffix fixed | — |
| M5 | no | — | card layout per mode (ShowCard + parent inputs) needs a renderer check |
| M6 | no | — | in-memory state machine and token lifecycle |
| M7 | yes | field, kwarg, 422 body fixed | — |
| M8 | yes | prompt wording and the strict loop fixed | — |
| M9 | no | — | prose |

### Module 1: Comment contract (models + events)
- **Path**: `packages/ai-parrot/src/parrot/human/models.py`, `packages/ai-parrot/src/parrot/human/events.py`,
  `packages/ai-parrot/src/parrot/human/__init__.py`
- **Responsibility**: the typed fields, the requirement helper, the strict-refusal exception, the per-vote
  event model, and the journal allowlist keys.
- **Depends on**: none.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/models.py  (modifies)
  CommentMode = Literal["none", "optional", "required_on_reject", "required"]
  OptionCommentMode = Literal["none", "optional", "required"]
  CommentEnforcement = Literal["soft", "strict"]
  COMMENT_MAX_LENGTH: int = 1000

  class ChoiceOption(BaseModel):  # verified: models.py:126
      comment: OptionCommentMode = "none"
      """Whether choosing this option allows ('optional') or demands ('required') a comment (SINGLE_CHOICE)."""

  class HumanInteraction(BaseModel):  # verified: models.py:543
      comment_mode: CommentMode = "none"
      """APPROVAL only; ignored for every other interaction type."""
      comment_enforcement: CommentEnforcement = "soft"
      """soft: accept a missing required comment and mark it; strict: refuse it (HitlCommentRequired)."""
      notify_comment: bool = True
      """Include the deciding comment in the originator notice."""

  class HumanResponse(BaseModel):  # verified: models.py:662 — model_config = ConfigDict(extra="forbid")
      comment: Optional[str] = None
      """Rationale captured with the decision. Channels pass the raw text; the manager normalizes it."""

  class HitlCommentRequired(ValueError):
      """Raised by HumanInteractionManager.receive_response when comment_enforcement='strict' and the
      decision requires a comment that is missing. Nothing was journaled; the prompt stays live."""
      def __init__(self, interaction_id: str, decision: Any) -> None: ...
      interaction_id: str
      decision: Any

  def comment_requirement(interaction: HumanInteraction, value: Any) -> OptionCommentMode:
      """Return the comment requirement of one decision.

      APPROVAL (value must be a bool, so the escalate sentinel string yields 'none'):
        none → 'none'; optional → 'optional'; required → 'required';
        required_on_reject → 'required' if value is False else 'optional'.
      SINGLE_CHOICE: the `comment` of the option whose key == value; 'none' if no option matches.
      Any other interaction type: 'none'.
      """

  # packages/ai-parrot/src/parrot/human/events.py  (modifies)
  TierEventKind = Literal[..., "cancelled", "commented"]           # verified: events.py:145
  HitlEventName = Literal[..., "hitl.response.commented", ...]      # verified: events.py:188
  _ALLOWED_DETAIL_KEYS = {..., "comment", "comment_missing", "comment_truncated"}  # verified: events.py:244

  class ResponseComment(BaseModel):
      """One vote's comment, as delivered in HitlTierEvent.comments."""
      respondent: str
      value: Any
      comment: Optional[str] = None
      comment_missing: bool = False

  class HitlTierEvent(BaseModel):  # verified: events.py:159
      comment: Optional[str] = None
      """approved/rejected: the comment of the response whose respondent this event reports (the decider);
      commented: the amended comment."""
      comment_missing: bool = False
      comments: List[ResponseComment] = Field(default_factory=list)
      """approved/rejected: every accumulated vote; commented: the amended vote only."""

  # packages/ai-parrot/src/parrot/human/__init__.py  (modifies the _LAZY_EXPORTS map, verified: __init__.py:33)
  #   + "HitlCommentRequired": ".models", "comment_requirement": ".models", "ResponseComment": ".events"
  ```

### Module 2: Manager comment flow
- **Path**: `packages/ai-parrot/src/parrot/human/manager.py`
- **Responsibility**: normalize, enforce, record, propagate and amend comments.
- **Depends on**: M1 (fields, `comment_requirement`, `HitlCommentRequired`, `ResponseComment`) and M3
  (`update_interaction(comment=)`, `register_comment_handler`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/manager.py  (modifies)
  class HumanInteractionManager:  # verified: manager.py:63
      @staticmethod
      def _normalize_comment(raw: Any) -> tuple[Optional[str], bool]:
          """Return (comment, truncated): non-str / empty / whitespace → (None, False); else stripped text,
          cut to COMMENT_MAX_LENGTH (truncated=True when cut)."""

      @staticmethod
      def _comment_details(interaction: HumanInteraction, response: HumanResponse, truncated: bool) -> dict[str, Any]:
          """Detail fragment for response evidence: {'comment': c} when present; {'comment_missing': True}
          when comment_requirement(...) == 'required' and c is None; {'comment_truncated': True} when cut."""

      async def receive_response(self, response: HumanResponse) -> Optional[PromptState]:  # verified: manager.py:1759
          """Unchanged contract, plus: normalizes response.comment right after the interaction loads; raises
          HitlCommentRequired (nothing journaled) when interaction.comment_enforcement == 'strict',
          comment_requirement(...) == 'required', the comment is None and get_result(...) is None. The check
          sits before `receipt = self._response_event(` (manager.py:1787)."""

      def _response_event(self, *, interaction, response, event_name, tier_level, channel, recipient,
                          causation_id=None, cause=None, attribution=None,
                          comment_truncated: bool = False) -> HitlLifecycleEvent:  # verified: manager.py:517
          """details also merge _comment_details(...); event_name Literal gains "hitl.response.commented".
          comment_truncated is private plumbing: receive_response passes the flag from _normalize_comment, and
          _append_ignored_response copies it from the receipt's details."""

      def _build_user_decision_message(self, interaction: HumanInteraction, approved: Optional[bool],
                                       comment: Optional[str] = None) -> str:  # verified: manager.py:2852
          """Tier override containing '{comment}' → override.replace('{comment}', comment or '').
          Otherwise default/override text + f' Motivo: {comment}' when interaction.notify_comment and comment."""

      async def _update_prompts(self, interaction_id: str, state: PromptState, *, tier_level: Optional[int] = None,
                                respondent: Optional[str] = None, decided_at: Optional[datetime] = None,
                                comment: Optional[str] = None) -> None:  # verified: manager.py:461
          """Passes comment= to channel.update_interaction(...) only when it is not None, so channel subclasses
          written before FEAT-996 keep working while no comment exists. _persist_result (manager.py:436) passes
          the comment of the same response it names as respondent ("Decided by"); after FEAT-995, whichever
          response that fix selects."""

      async def attach_comment(self, interaction_id: str, respondent: str, response_id: str, comment: str) -> bool:
          """Attach a late comment to respondent's recorded decision (G7).

          Looks up the decision receipt by its deterministic id
          (_response_event_id(<respondent, response_id>, 'hitl.response.received')). Returns False and writes
          nothing when: the interaction or receipt is missing (expired), the normalized comment is None,
          the receipt already carries details.comment, or a hitl.response.commented event already exists for
          that receipt (deterministic id, so a retry is idempotent). On success: appends
          hitl.response.commented (actor = respondent, causation_id = receipt.event_id, details.comment),
          emits HitlTierEvent(kind='commented', respondent, value=receipt.value, comment, comments=[one])
          under the manager event name "hitl.tier.commented" (the "hitl.tier.decided" pattern),
          and when get_result(...) is not None re-syncs prompts with the comment and, if notify_comment,
          sends a follow-up originator notice. Never changes the decision, the persisted InteractionResult or
          consensus.
          # shortcut: evidence-only amendment, get_result() does not show it; upgrade when a consumer needs
          #   the amended comment from the result API (Deferred: hitl-late-comment-to-agent).
          """

      async def startup(self) -> None:  # verified: manager.py:1171 — adds
          """... await channel.register_comment_handler(self.attach_comment) after register_cancel_handler."""
  ```
  The decided emit (`manager.py:2036`) adds `comment=`, `comment_missing=` (from the response behind the event's `respondent`) and
  `comments=[ResponseComment(...) for r in result.responses]`. The notice call (`manager.py:2049`) passes
  the deciding response's comment.

### Module 3: Channel base contract
- **Path**: `packages/ai-parrot/src/parrot/human/channels/base.py`
- **Responsibility**: let channels show the comment on resolved prompts and deliver late comments.
- **Depends on**: none.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/channels/base.py  (modifies)
  CommentCallback = Callable[[str, str, str, str], Awaitable[bool]]
  """(interaction_id, respondent, response_id, comment) → HumanInteractionManager.attach_comment."""
  # placed after ResponseCallback, verified: base.py:47

  class HumanChannel(ABC):
      async def update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str],
                                   state: "PromptState", respondent: Optional[str] = None,
                                   decided_at: Optional[datetime] = None,
                                   comment: Optional[str] = None) -> bool:  # verified: base.py:170
          """Unchanged default (no-op, False); `comment` is the deciding rationale to display."""

      async def register_comment_handler(self, callback: CommentCallback) -> None:
          """Default no-op. Channels that collect comments after the decision (Telegram) store it."""
  ```

### Module 4: Tool configuration + output
- **Path**: `packages/ai-parrot/src/parrot/human/tool.py`, `packages/ai-parrot/src/parrot/human/approval.py`
- **Responsibility**: let the wiring (and, for `HumanTool`, the LLM) ask for a comment; return it in the
  compat shape.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/human/tool.py  (modifies)
  class HumanToolInput(AbstractToolArgsSchema):  # verified: tool.py:33
      comment_mode: Literal["none", "optional", "required_on_reject", "required"] = Field(
          default="none", description="approval only: ask the human for a comment/reason ...")
      # options dict items additionally accept "comment": "none" | "optional" | "required" (tool.py:242)

  class HumanTool:
      @staticmethod
      def _format_result(result: InteractionResult) -> Any:  # verified: tool.py:381
          """Unchanged when no response carries a comment. Otherwise, for a COMPLETED result:
          APPROVAL → {"approved": value, "comment": last.comment, "comments": [{"respondent", "approved", "comment"}]};
          SINGLE_CHOICE → {"choice": value, "comment": ..., "comments": [{"respondent", "choice", "comment"}]};
          the shape follows the consolidated value (bool → APPROVAL, otherwise SINGLE_CHOICE): the manager keeps
          comments only for those two types, and a static method has no interaction to read the type from;
          the existing escalated wrapping still applies (non-str → {"escalated": True, "value": <dict>})."""

  # packages/ai-parrot/src/parrot/human/approval.py  (modifies)
  class HumanApprovalTool(AbstractTool):  # verified: approval.py:30
      def __init__(self, *, name, description, args_schema, question_template, context_field=None,
                   wait_strategy=WaitStrategy.BLOCK, notify_channel="teams", source_agent=None,
                   comment_mode: CommentMode = "none", comment_enforcement: CommentEnforcement = "soft",
                   notify_comment: bool = True, **kwargs) -> None:  # verified: approval.py:37
          """Wiring only — never added to args_schema; recorded in _init_kwargs like the others."""
      def build_interaction(self, requester, **kwargs) -> HumanInteraction:  # verified: approval.py:133
          """Passes comment_mode / comment_enforcement / notify_comment to HumanInteraction."""
      @staticmethod
      def format_result(result: InteractionResult) -> str:  # verified: approval.py:178
          """[approved]/[denied] lines + ' Motivo: ' + ' | '.join(non-empty comments in vote order) when any."""
  ```

### Module 5: Teams rendering + channel
- **Path**: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`,
  `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
- **Responsibility**: render the comment inputs per mode, read the comment, reply on strict refusal, and
  show the reason on resolved cards.
- **Depends on**: M1, M3.
- **Interface Skeleton**:
  ```python
  # hitl_cards.py  (modifies)
  DEFAULT_TEXTS  # verified: hitl_cards.py:67 — adds:
  #   "comment_label": "Comment", "comment_placeholder": "Add a comment (optional)",
  #   "comment_required_label": "Reason (required)", "comment_required_error": "Please write the reason.",
  #   "comment_required_for": "Comment (required for: {options})", "confirm_reject": "Confirm reject",
  #   "resolved_comment": "Reason: {comment}",
  #   "reply_comment_required": "Please write the reason in the card before deciding."
  _RESOLVED_COMMENT_DISPLAY: int = 500   # display cut on resolved cards ("…"); the journal keeps ≤1000

  class TeamsCardRenderer:  # verified: hitl_cards.py:113
      def render_resolved(self, interaction_id: str, state: PromptState, *, question=None, respondent=None,
                          decided_at=None, comment: Optional[str] = None) -> Dict[str, Any]:  # verified: :201
          """Adds TextBlock(resolved_comment, wrap=True) when comment (cut at _RESOLVED_COMMENT_DISPLAY)."""
      def _render_approval(self, interaction) -> tuple[List[CardSection], List[ActionSubmit]]:  # verified: :414
          """none: unchanged output. optional/required: InputText(id='comment', is_multiline=True,
          max_length=COMMENT_MAX_LENGTH, is_required=(mode=='required'), error_message=…) above the buttons.
          required_on_reject: optional InputText(id='comment') + Approve submit + Reject as ActionShowCard
          whose card holds InputText(id='reject_comment', is_required=True) and a 'confirm_reject'
          ActionSubmit with data value='reject'."""
      def _render_single_choice(self, interaction) -> tuple[...]:  # verified: :454
          """Adds InputText(id='comment') labelled with comment_required_for when any option.comment != 'none'."""

  # teams.py  (modifies)
  class TeamsHumanChannel:
      @staticmethod
      def _parse_comment(value: dict) -> Optional[str]:
          """Raw comment from the submit data: value['reject_comment'] if a non-empty str, else value['comment']."""
      # on_turn (verified: teams.py:263): HumanResponse(..., comment=self._parse_comment(value)) (teams.py:344);
      #   around `verdict = await self._response_callback(human_response)` (teams.py:365):
      #   except HitlCommentRequired → send_activity(text('reply_comment_required')); return (card untouched).
      async def update_interaction(..., comment: Optional[str] = None) -> bool:  # verified: teams.py:738
          """Passes comment to render_resolved."""
      async def _update_clicked_card(..., comment: Optional[str] = None) -> bool:  # verified: teams.py:404
          """Passes the submitted (normalized) comment to render_resolved."""
  ```

### Module 6: Telegram reason flow
- **Path**: `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py`
- **Responsibility**: collect the reason after a tap (soft: amend; strict: hold), Skip, and send
  comment-bearing notices safely.
- **Depends on**: M1, M3.
- **Interface Skeleton**:
  ```python
  # telegram.py  (modifies)
  class TelegramHumanChannel(HumanChannel):  # verified: telegram.py:58
      # English defaults that can be overridden as class attributes, like render_reject_button
      # (telegram.py:80). Issue #2319 later moves them into its locale catalog (§8 Q3).
      comment_prompt_required: str = "✍️ Please reply with the reason for your decision."
      comment_prompt_optional: str = "✍️ Reply with a comment, or tap Skip."
      comment_skip_label: str = "Skip"
      comment_recorded_ack: str = "✅ Comment recorded."
      _awaiting_comment: Dict[int, "_PendingComment"]   # beside _awaiting_text, verified: telegram.py:114
      _comment_callback: Optional[CommentCallback]

      async def register_comment_handler(self, callback: CommentCallback) -> None:
          """Store the manager's attach_comment."""
      # _store_interaction_meta (verified: telegram.py:1330): meta += comment_mode, comment_enforcement
      #   (options already serialize their new `comment` via model_dump()).
      # _handle_callback yes/no and pick: (verified: telegram.py:722), with req = comment_requirement(...):
      #   soft or req == 'none'  → today's submit; then if req != 'none' prompt with an inline Skip button
      #                            (no ForceReply: one reply_markup per message),
      #                            remembering (interaction_id, respondent, response_id).
      #   strict and req == 'required' → do NOT submit; hold the decision (value, response_type, token data)
      #                            and prompt with ForceReply (no Skip).
      # _handle_text_reply (verified: telegram.py:892): a chat in _awaiting_comment is routed first:
      #   soft → await self._comment_callback(interaction_id, respondent, response_id, text);
      #   strict hold → submit HumanResponse(value, comment=text) through _receive_response.
      # Skip button → clears the awaiting state, nothing attached.
      async def send_notification(self, recipient: str, message: str) -> bool:  # verified: telegram.py:259
          """On a Markdown entity-parse failure, retry once with parse_mode=None (comments are free text)."""
  ```

### Module 7: Web payload + respond endpoint
- **Path**: `packages/ai-parrot/src/parrot/human/channels/web.py`,
  `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py`
- **Responsibility**: expose the comment contract to the external frontend and accept the comment.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  # channels/web.py — _build_question_payload (verified: web.py:169) adds
  #   "comment_mode", "comment_enforcement", "comment_max_length": COMMENT_MAX_LENGTH (after "deadline", :196)
  #   and per-option "comment": opt.comment (after "description", :205)

  # web_hitl.py
  class HITLResponseBody(BaseModel):  # verified: web_hitl.py:254
      comment: Optional[str] = Field(default=None, description="Optional rationale for the decision.")
  # handler: HumanResponse(..., comment=body.comment) (verified: web_hitl.py:426);
  #   except HitlCommentRequired → 422 {"error": "comment_required", "interaction_id": ...}
  #   placed before `except HitlAuditUnavailable` (web_hitl.py:437)
  ```

### Module 8: CLI comment prompt
- **Path**: `packages/ai-parrot/src/parrot/human/channels/cli.py`
- **Responsibility**: ask for the comment after the decision.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  class CLIHumanChannel(HumanChannel):
      async def _prompt_comment(self, interaction: HumanInteraction, value: Any) -> Optional[str]:
          """req = comment_requirement(interaction, value). 'none' → None without prompting. Otherwise
          Prompt.ask('Reason' if req == 'required' else 'Comment (optional)', default='') in the executor;
          strict + required re-prompts until non-empty; returns the raw text or None."""
      # interactive path: HumanResponse(..., comment=await self._prompt_comment(...)) (verified: cli.py:133)
  ```

### Module 9: Documentation
- **Path**: `wiki/integrations/hitl-decision-comments.md` (new), `wiki/integrations/hitl-teams-channel.md`,
  `wiki/integrations/hitl-audit.md`
- **Responsibility**: user/operator documentation of modes, enforcement, channel UX, events, evidence keys,
  and the consumer migration (from the `billing_reason` wrapper to `comment`).
- **Depends on**: M1–M8 (documents final behavior).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_comment_fields_default_none` | M1 | new fields default to none/soft/True/None; `HumanResponse` still rejects unknown keys |
| `test_comment_requirement_matrix` | M1 | every APPROVAL mode × True/False/escalate-sentinel; SINGLE_CHOICE matched/unmatched option; other types → none |
| `test_allowed_detail_keys_include_comment` | M1 | a lifecycle event with `details.comment` / `comment_missing` / `comment_truncated` validates; topic `hitl.response.commented` validates |
| `test_tier_event_comment_fields` | M1 | `HitlTierEvent(kind="commented")` validates; `comments` defaults empty |
| `test_normalize_comment` | M2 | strip, whitespace → None, non-str → None, 1001 chars → 1000 + truncated |
| `test_soft_missing_comment_marked` | M2 | required_on_reject + reject without comment → accepted, `details.comment_missing` on the response events |
| `test_strict_missing_comment_refused_before_journal` | M2 | raises `HitlCommentRequired`; journal has no `hitl.response.received`; interaction still pending |
| `test_strict_late_submission_not_refused` | M2 | with a result present, a comment-less reject follows today's `late` path |
| `test_escalate_sentinel_ignores_comment_requirement` | M2 | strict + required: the escalate sentinel is never refused |
| `test_response_events_carry_comment` | M2 | received/approved/rejected events carry `details.comment` |
| `test_decided_event_comment_and_comments` | M2 | MAJORITY with 3 votes → `comment` from the deciding vote, `comments` lists all 3 |
| `test_notice_appends_reason` / `test_notice_opt_out` / `test_notice_placeholder` | M2 | ` Motivo: …` appended; `notify_comment=False` omits it; `{comment}` override substituted, braces elsewhere safe |
| `test_prompt_sync_passes_comment` | M2 | `update_interaction` receives `comment=` |
| `test_attach_comment_success` | M2 | evidence appended, `commented` tier event emitted, prompts re-synced, follow-up notice sent |
| `test_attach_comment_refusals` | M2 | unknown receipt / already commented / repeated amendment / empty → False, nothing written |
| `test_single_choice_option_requirement` | M2 | strict + required option without comment refused; other option accepted |
| `test_base_channel_comment_defaults` | M3 | base `update_interaction(comment=…)` returns False; `register_comment_handler` is a no-op |
| `test_human_tool_compat_without_comment` | M4 | returns the bare bool / key exactly as today |
| `test_human_tool_dict_with_comment` | M4 | APPROVAL and SINGLE_CHOICE dict shapes, including `comments`; escalated wrapping preserved |
| `test_human_tool_parses_comment_settings` | M4 | `comment_mode` arg and option `comment` reach `HumanInteraction` |
| `test_approval_tool_wires_comment_mode` | M4 | constructor args reach `build_interaction`; not present in `args_schema` |
| `test_approval_format_result_reason` | M4 | `[denied] Solicitud rechazada. Motivo: a \| b` |
| `test_render_approval_none_unchanged` | M5 | `comment_mode="none"` card JSON equals today's |
| `test_render_approval_optional_required` | M5 | `Input.Text id=comment`, `isRequired` only for required, `maxLength=1000` |
| `test_render_approval_required_on_reject_showcard` | M5 | Reject is `Action.ShowCard` with required `reject_comment` and a confirm submit (`value="reject"`); Approve is a direct submit |
| `test_render_single_choice_comment_input` | M5 | label names the options that require a comment |
| `test_render_resolved_comment` | M5 | "Reason: …" present, cut at 500 with an ellipsis |
| `test_on_turn_reads_comment_precedence` | M5 | `reject_comment` wins over `comment`; `HumanResponse.comment` set |
| `test_on_turn_strict_refusal_reply` | M5 | `HitlCommentRequired` → `reply_comment_required` sent, card not updated |
| `test_telegram_soft_prompt_then_attach` | M6 | tap submits; reason prompt sent with Skip; reply calls the comment handler with the tap's response_id |
| `test_telegram_skip_clears_state` | M6 | Skip clears state; no handler call |
| `test_telegram_strict_holds_decision` | M6 | no submit until the reply; then one `HumanResponse(value, comment=text)` |
| `test_telegram_meta_includes_comment_mode` | M6 | stored meta carries the mode, enforcement and option comments |
| `test_telegram_notification_plain_fallback` | M6 | Markdown parse error → one retry with `parse_mode=None` |
| `test_web_payload_comment_fields` | M7 | payload and options carry the comment fields |
| `test_web_respond_passes_comment` / `test_web_respond_comment_required_422` | M7 | body comment reaches the manager; `HitlCommentRequired` → 422 |
| `test_cli_prompts_comment` | M8 | prompts only when the requirement is not none; strict re-prompts until non-empty |

### Integration Tests
| Test | Description |
|---|---|
| `test_teams_reject_with_reason_end_to_end` | Teams submit with `reject_comment` → manager → decided `HitlTierEvent.comment`, journal `details.comment`, originator notice with `Motivo:`, resolved card shows "Reason:" (fakes for Bot Framework and journal, as in `test_teams_hitl_integration.py`) |
| `test_telegram_soft_amendment_end_to_end` | tap reject → decision recorded → reason reply → `hitl.response.commented` + `commented` tier event |

### Validation Contract

tests:
- packages/ai-parrot/tests/human/test_comment_models.py
- packages/ai-parrot/tests/human/channels/test_channel_comment_contract.py
- packages/ai-parrot/tests/human/test_tool_comments.py
- packages/ai-parrot/tests/human/test_web_hitl_comments.py
- packages/ai-parrot/tests/human/channels/test_cli_comments.py
- packages/ai-parrot/tests/human/test_tier_callbacks.py
- packages/ai-parrot/tests/human/test_tier_events.py
- packages/ai-parrot/tests/human/test_hitl_audit_events.py
- packages/ai-parrot/tests/human/test_prompt_updates.py
- packages/ai-parrot/tests/human/test_user_notifications.py
- packages/ai-parrot/tests/human/test_approval_tool.py
- packages/ai-parrot/tests/human/test_tool_severity.py
- packages/ai-parrot/tests/human/test_web_hitl.py
- packages/ai-parrot/tests/human/test_web_channel.py
- packages/ai-parrot/tests/handlers/test_web_hitl_reject.py
- packages/ai-parrot/tests/human/channels/test_telegram_reject_button.py
- packages/ai-parrot-integrations/tests/test_hitl_cards.py
- packages/ai-parrot-integrations/tests/test_teams_channel.py
- packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py
- packages/ai-parrot-integrations/tests/test_telegram_integration.py
- packages/ai-parrot/tests/human/test_hitl_bootstrap.py
- packages/ai-parrot/tests/human/test_decision_comments.py
- packages/ai-parrot-integrations/tests/test_teams_hitl_comments.py
- packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py
- packages/ai-parrot-integrations/tests/test_hitl_telegram_voice.py
markers: none

### Test Data / Fixtures
```python
# Reuse the fakes already used by the HITL suites: the in-memory journal / Redis fixtures in
# packages/ai-parrot/tests/human/conftest.py and the Bot Framework turn fakes in
# packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py.
@pytest.fixture
def approval_interaction():
    return HumanInteraction(question="Approve invoice 42?", interaction_type=InteractionType.APPROVAL,
                            comment_mode="required_on_reject")
```

---

## 5. Acceptance Criteria

- [ ] **AC1**: With every new field at its default, every existing HITL test passes unchanged, and
      `_render_approval` emits the same card JSON as before (`test_render_approval_none_unchanged`).
      *Note (2026-12-09)*: the web `hitl:question` payload is data, so the additive `comment` keys (top-level and
      per-option) are not a behaviour change; `test_web_channel_send_single_choice` is updated for them under AC23.
- [ ] **AC2**: `HumanInteraction` accepts `comment_mode` ∈ {none, optional, required_on_reject, required},
      `comment_enforcement` ∈ {soft, strict}, `notify_comment: bool`. `ChoiceOption.comment` ∈ {none,
      optional, required}. Other values fail validation.
- [ ] **AC3**: `HumanResponse.comment` exists. `HumanResponse` keeps `extra="forbid"`, and APPROVAL values
      are still required to be `bool`.
- [ ] **AC4**: `comment_requirement` follows the truth table in the M1 skeleton.
- [ ] **AC5**: The manager normalizes comments: strip, empty → `None`, cut to 1000 with
      `details.comment_truncated`.
- [ ] **AC6**: In soft mode a decision missing a required comment is recorded, with
      `details.comment_missing=true` on its response events.
- [ ] **AC7**: In strict mode the same decision raises `HitlCommentRequired` before anything is journaled,
      and the interaction stays pending. Late submissions (result present) and the escalate sentinel are
      never refused.
- [ ] **AC8**: Response lifecycle events carry `details.comment` under the new allowlisted key. `reason`
      is not used for human comments.
- [ ] **AC9**: The decided `HitlTierEvent` carries `comment` and `comment_missing` from the response behind the
      event's `respondent` (the decider), and `comments` for every accumulated vote.
- [ ] **AC10**: The originator notice appends ` Motivo: <comment>` by default, omits it with
      `notify_comment=False`, and substitutes `{comment}` in tier overrides.
- [ ] **AC11**: `attach_comment` records `hitl.response.commented` evidence and emits a `commented` tier
      event. It refuses a missing receipt, an already-commented decision, a repeated amendment and an empty
      comment, writing nothing. It never changes the decision or the persisted result.
- [ ] **AC12**: `HumanChannel` exposes `register_comment_handler` (default no-op) and
      `update_interaction(comment=)`. `startup()` wires `attach_comment` into every channel.
- [ ] **AC13**: `HumanTool` returns today's value when no response has a comment. Otherwise it returns the
      APPROVAL / SINGLE_CHOICE dict shapes defined in M4.
- [ ] **AC14**: `HumanToolInput.comment_mode` and option `comment` reach the interaction.
      `HumanApprovalTool` takes `comment_mode` / `comment_enforcement` / `notify_comment` as constructor
      arguments, and they are absent from its `args_schema`.
- [ ] **AC15**: `HumanApprovalTool.format_result` appends ` Motivo: …` when comments exist.
- [ ] **AC16**: Teams renders comment inputs per mode. `required_on_reject` uses an `Action.ShowCard` on
      Reject with a required `reject_comment`, plus an optional `comment` usable by Approve.
- [ ] **AC17**: Teams SINGLE_CHOICE cards with commented options render a comment input whose label names
      those options.
- [ ] **AC18**: The Teams channel reads `reject_comment` → `comment`. On `HitlCommentRequired` it replies
      `reply_comment_required` and does not touch the card.
- [ ] **AC19**: Resolved Teams cards (clicked and synced) show "Reason: …", cut for display at 500
      characters. The comment shown belongs to the response named in "Decided by".
- [ ] **AC20**: Telegram soft mode: the tap records the decision; a reason prompt with Skip follows when the
      requirement is not none; the reply is attached via the comment handler.
- [ ] **AC21**: Telegram strict + required: nothing is submitted until the reason arrives, then decision and
      comment are submitted together.
- [ ] **AC22**: Telegram notices fall back to plain text when Markdown parsing fails.
- [ ] **AC23**: The web `hitl:question` payload carries `comment_mode`, `comment_enforcement`,
      `comment_max_length` and per-option `comment`.
- [ ] **AC24**: `POST /api/v1/agents/hitl/respond` accepts `comment` and passes it to the manager.
      `HitlCommentRequired` returns 422 with `{"error": "comment_required"}`.
- [ ] **AC25**: CLI prompts for a comment only when the requirement is not none, and re-prompts in strict
      mode until it is non-empty.
- [ ] **AC26**: All Validation Contract tests pass. `ruff check` is clean on every touched file.
- [ ] **AC27**: The documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] **AC28**: No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7
      External Dependencies (the §3 Necessity Ladder holds).
- [ ] **AC29**: Every new user-facing string is an English default that can be overridden without code
      changes: Teams through `DEFAULT_TEXTS` / `TeamsCardRenderer(texts=…)`, Telegram through the
      `comment_*` class attributes.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Verified at origin/dev `64825e5482` (HITL code identical to
> `a1d6e8407b`, where the brainstorm's references were probe-verified).

### Verified Imports
```python
from parrot.human.models import HumanResponse, HumanInteraction, ChoiceOption, InteractionResult  # models.py:662/543/126/714
from parrot.human.models import InteractionType, InteractionStatus, PromptState, ConsensusMode   # models.py:64/75/87/117
from parrot.human.events import HitlTierEvent, HitlLifecycleEvent                               # events.py:159/301
from parrot.human.journal import HitlAuditUnavailable, HitlTransitionConflict                   # journal.py:18/22
from parrot.human.approval import HumanApprovalTool                                             # approval.py:30
from parrot.human.channels.base import HumanChannel, ESCALATE_OPTION_KEY                        # channels/base.py:17
from parrot.outputs.cards import ActionShowCard, ActionSubmit, InputText                        # cards/__init__.py (multi-line import, lines 11/36)
# All verified importable in the shared venv (python -I).
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/human/models.py
class ChoiceOption(BaseModel):                      # line 126
    key: str; label: str; description: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)   # line 132
class HumanInteraction(BaseModel):                  # line 543
    options: Optional[List[ChoiceOption]] = None    # line 560
    status: InteractionStatus = InteractionStatus.PENDING     # line 642
class HumanResponse(BaseModel):                     # line 662 — model_config = ConfigDict(extra="forbid")
    value: Any                                      # line 687
    metadata: Dict[str, Any] = Field(default_factory=dict)   # line 693
    # _check_value_shape: `if rt == InteractionType.APPROVAL and not isinstance(v, bool):`  line 705
class InteractionResult(BaseModel):                 # line 714 — responses: List[HumanResponse]; consolidated_value: Any

# packages/ai-parrot/src/parrot/human/events.py
TierEventKind = Literal["entered", ..., "cancelled"]          # line 145 ("cancelled" at line 155)
class HitlTierEvent(BaseModel):                     # line 159 — kind, interaction_id, policy_id, tier_level, tier_name,
    # cause, respondent, value, originator, source_agent, question, action_metadata (line 180), timestamp
HitlEventName = Literal[...]                        # line 188 ("hitl.response.escalated" at line 199)
_ANSWER_EVENT_NAMES = {...}                         # line 240
_ALLOWED_DETAIL_KEYS = {...}                        # line 244 — includes "reason" (machine causes)
class HitlLifecycleEvent(BaseModel):                # line 301 — unknown detail keys rejected

# packages/ai-parrot/src/parrot/human/manager.py
class HumanInteractionManager:                      # line 63
    async def _emit(self, event_name: str, payload: Any, interaction: Optional[HumanInteraction] = None) -> None  # line 160
    async def get_event_journal(self) -> HitlEventJournal                                   # line 316
    async def _load_interaction(self, interaction_id: str) -> Optional[HumanInteraction]   # line 377
    async def _persist_result(self, result, *, interaction, events) -> bool                # line 412 — spawns _update_prompts (line 436–444)
    async def _update_prompts(self, interaction_id, state, *, tier_level=None, respondent=None, decided_at=None) -> None  # line 461
    def _response_event_id(response: HumanResponse, event_name: str) -> str                # line 506 (staticmethod; uuid5 of interaction:respondent:response_id:event)
    def _response_event(self, *, interaction, response, event_name, tier_level, channel, recipient,
                        causation_id=None, cause=None, attribution=None) -> HitlLifecycleEvent   # line 517; details at line 566–569
    def _terminal_event(...)                        # line 572 — details {"result_status", "reason": cause}
    async def _append_ignored_response(self, *, interaction, response, receipt, tier_level, channel, recipient, reason: str) -> None  # line 718 (reason → cause)
    async def startup(self) -> None                 # line 1171 — register_response_handler / register_cancel_handler (lines 1174–1175)
    async def receive_response(self, response: HumanResponse) -> Optional[PromptState]     # line 1759; receipt built at line 1787
    async def get_result(self, interaction_id: str) -> Optional[InteractionResult]         # line 1664 (Redis hitl:result:<id>)
    # decided HitlTierEvent(kind="approved" if approved else "rejected", ...)  line 2036; notice spawn line 2049
    def _evaluate_consensus(interaction, responses) -> tuple[bool, Any]                    # line 2163
    def _build_user_decision_message(self, interaction: HumanInteraction, approved: Optional[bool]) -> str  # line 2852
    async def _notify_originator(self, interaction: HumanInteraction, message: str) -> None  # line 2873

# packages/ai-parrot/src/parrot/human/journal.py
class HitlEventJournal:  async def append(self, event) -> HitlLifecycleEvent  (line 360);  async def get(self, event_id: str) -> HitlLifecycleEvent | None  (line 441)

# packages/ai-parrot/src/parrot/human/channels/base.py
ESCALATE_OPTION_KEY: str = "__escalate__"           # line 17
ResponseCallback = Callable[["HumanResponse"], Awaitable[Optional["PromptState"]]]   # line 47
async def update_interaction(self, interaction_id, recipient, *, delivery_id, state, respondent=None, decided_at=None) -> bool  # line 170
async def register_response_handler(self, callback: ResponseCallback) -> None  # line 201 (abstract)
async def register_cancel_handler(self, callback: CancelCallback) -> None       # line 214 (default no-op)

# packages/ai-parrot/src/parrot/human/tool.py
class HumanToolInput(AbstractToolArgsSchema):       # line 33 — options Field line 74; severity Field line 128
# option dict parsing: ChoiceOption(key=..., label=..., description=opt.get("description"), metadata=...)  line 242
# HumanInteraction(..., severity=severity_enum,)    line 332
@staticmethod def _format_result(result: InteractionResult) -> Any   # line 381

# packages/ai-parrot/src/parrot/human/approval.py
class HumanApprovalTool(AbstractTool):              # line 30 — __init__ line 37 (source_agent kwarg line 47)
def build_interaction(self, requester, **kwargs) -> HumanInteraction   # line 133 (source_agent=self.source_agent, line 173)
@staticmethod def format_result(result: InteractionResult) -> str      # line 178 ("[denied] Solicitud rechazada." line 199)

# packages/ai-parrot/src/parrot/human/channels/web.py
def _build_question_payload(self, interaction: HumanInteraction) -> Dict[str, Any]   # line 169 ("deadline" line 196; option "description" line 205)
# packages/ai-parrot/src/parrot/human/channels/cli.py
from rich.prompt import Prompt, Confirm             # line 37
HumanResponse(... metadata={"channel": "cli", "terminal": True},)   # line 133/141
async def _capture_response(...)                    # line 266
async def _prompt_approval(self, interaction) -> bool   # line 298

# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py
DEFAULT_TEXTS: Dict[str, str] = {...}               # line 67 ("free_text_placeholder" line 88)
class TeamsCardRenderer:                            # line 113 — text() line 187
def render_resolved(self, interaction_id, state, *, question=None, respondent=None, decided_at=None) -> Dict[str, Any]  # line 201
def _render_free_text(...)                          # line 382 — InputText(id="response_text", is_multiline=True) pattern
def _render_approval(self, interaction) -> tuple[List[CardSection], List[ActionSubmit]]   # line 414
def _render_single_choice(self, interaction)        # line 454

# packages/ai-parrot-integrations/src/parrot/human/channels/teams.py
async def on_turn(self, turn_context: TurnContext) -> None   # line 263 — HumanResponse( line 344; metadata=metadata line 352;
                                                            #   verdict = await self._response_callback(human_response) line 365
async def _update_clicked_card(self, turn_context, interaction_id, delivery_id, verdict, respondent,
                               respondent_name, decided_at, question=None) -> bool   # line 404 (render_resolved call line 439)
def _infer_response_type(value: dict, parsed_value: Any) -> InteractionType   # line 468
def _parse_response_value(value: dict) -> Any       # line 498
async def update_interaction(self, interaction_id, recipient, *, delivery_id, state, respondent=None, decided_at=None) -> bool  # line 738

# packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py
class TelegramHumanChannel(HumanChannel):           # line 58 — parse_mode default "Markdown" (line 87)
self._awaiting_text: Dict[int, str] = {}            # line 114; _awaiting_delivery line 115
async def register_response_handler(...)            # line 196
async def send_notification(self, recipient: str, message: str) -> bool   # line 259 (parse_mode=self.parse_mode)
async def _send_approval(self, interaction, chat_id: int) -> None         # line 319
async def _handle_callback(self, callback_query: CallbackQuery) -> None   # line 673 — yes/no at line 722; ack line 756
async def _handle_text_reply(self, message: Message) -> None              # line 892
async def _finalize_text_response(self, message: Message, text: str) -> None   # line 903
async def _receive_response(self, response: HumanResponse) -> bool        # line 1022
async def _store_interaction_meta(self, interaction, recipient) -> None   # line 1330

# packages/ai-parrot-server/src/parrot/handlers/web_hitl.py
class HITLResponseBody(BaseModel):                  # line 254 — response_id Field line 282
# respond handler: HumanResponse( line 426, value=body.value line 432; except HitlAuditUnavailable line 437 (→ 503)

# packages/ai-parrot/src/parrot/outputs/cards/
class InputText(ACElement):    # inputs.py:17 — max_length, is_required, label, error_message, is_multiline
class ActionSubmit(ACAction):  # actions.py:17 — associated_inputs: Literal["Auto", "None"] | None (line 20)
class ActionShowCard(ACAction):  # actions.py:38 — card: Any; rendered by renderer.py:585
DEFAULT_ADAPTIVE_CARD_VERSION = config.get("ADAPTIVE_CARD_VERSION") or "1.4"   # spec.py:12 (≥1.3 needed for isRequired)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| strict refusal | `receive_response` before the receipt | raise before `receipt = self._response_event(` | `manager.py:1787` |
| comment evidence | `_response_event` details | dict merge | `manager.py:566` |
| decided comment | `HitlTierEvent(...)` decided emit | kwargs | `manager.py:2036` |
| notice comment | `_build_user_decision_message` | new kwarg | `manager.py:2852`, call `:2049` |
| card comment | `_persist_result` → `_update_prompts` → `update_interaction` | new kwarg | `manager.py:436`, `:461`, `:490` |
| amendment wiring | `startup()` | `register_comment_handler(self.attach_comment)` | `manager.py:1175` |
| amendment lookup | `HitlEventJournal.get` | deterministic `_response_event_id` | `journal.py:441`, `manager.py:506` |
| Teams refusal | `on_turn` callback call | try/except | `teams.py:365` |
| Web refusal | respond handler | except before 503 branch | `web_hitl.py:437` |

### Does NOT Exist (Anti-Hallucination)
- ~~`HumanInteraction.comment_mode` / `comment_enforcement` / `notify_comment`~~ (query: `grep -rnw comment_mode packages/ai-parrot/src/parrot/human` → 0)
- ~~`HumanResponse.comment`~~: `metadata` is raw channel data and is not journaled
- ~~`ChoiceOption.comment`~~
- ~~`HitlTierEvent.comment` / `.comments`~~, ~~`ResponseComment`~~
- ~~`TierEventKind` "commented"~~, ~~topic `hitl.response.commented`~~ (query: `grep -rnw hitl.response.commented …human` → 0)
- ~~detail keys `comment`, `comment_missing`, `comment_truncated`~~ (`comment_missing`: 0 hits in `packages/`)
- ~~`HumanInteractionManager.attach_comment`~~ (0 hits), ~~`HumanChannel.register_comment_handler`~~, ~~`CommentCallback`~~
- ~~`HitlCommentRequired`~~, ~~`comment_requirement`~~, ~~`COMMENT_MAX_LENGTH`~~
- ~~`HumanToolInput.comment_mode`~~, ~~`HumanApprovalTool(comment_mode=…)`~~ (query: `grep -nw comment_mode tool.py approval.py` → 0; the one `comment` hit in `tool.py:70` is prose)
- ~~`CLIHumanChannel._prompt_comment`~~ (query: `grep -n comment channels/cli.py` → 0)
- ~~any comment prompt / `_awaiting_comment` in `telegram.py`~~, ~~any comment text in `hitl_cards.py`~~ (`grep -n comment` → 0 in both)
- ~~`wiki/integrations/hitl-decision-comments.md`~~ (to be created by M9)
- ~~any input element on `_render_approval`~~: today it emits a header block plus two `ActionSubmit`s
- ~~a `hitl:question` consumer (web UI) in this repo~~: the frontend is external
- ~~`ESCALATE_OPTION_KEY` in `models.py`~~: it lives in `channels/base.py:17`. `models.py` must not import
  it (that would create a cycle); `comment_requirement` excludes the sentinel by type (APPROVAL needs a bool)
  and by key mismatch (SINGLE_CHOICE)

### Edit Sites (Blueprint Anchors)

Verified against: `64825e5482`; re-verified unchanged at task time against `7d1c32ec78`. The
`manager.py`, `hitl_cards.py`, `teams.py` and `telegram.py` rows are re-verified by the phase-2
`/sdd-task` run, after FEAT-995 merges (§8 Q4).

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | `class ChoiceOption(BaseModel):` | `models.py:126` | 1 |
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | `    options: Optional[List[ChoiceOption]] = None` | `models.py:560` | 1 |
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | `    value: Any` | `models.py:687` | 1 |
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | `class InteractionResult(BaseModel):` (insert helper/exception before it) | `models.py:714` | 1 |
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | `    "cancelled",` (TierEventKind) | `events.py:155` | 1 |
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | `class HitlTierEvent(BaseModel):` | `events.py:159` | 1 |
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | `    "hitl.response.escalated",` + next line `    "hitl.tier.advanced",` (HitlEventName) | `events.py:199` | 2 (use the 2-line context) |
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | `_ALLOWED_DETAIL_KEYS = {` | `events.py:244` | 1 |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | `    "HumanResponse": ".models",` | `__init__.py:33` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `                respondent = last_response.metadata.get("respondent_name") or last_response.respondent` | `manager.py:436` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    async def _update_prompts(` | `manager.py:461` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `                    decided_at=decided_at,` (update_interaction call) | `manager.py:496` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `            "hitl.response.escalated",` (_response_event Literal) | `manager.py:527` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `                "response_type": response.response_type.value,` | `manager.py:567` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `            await channel.register_cancel_handler(self.cancel_pending)` | `manager.py:1175` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `            event_name="hitl.response.received",` (refusal goes before this receipt) | `manager.py:1790` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `                        kind="approved" if approved else "rejected",` | `manager.py:2036` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `            self._spawn(self._notify_originator(interaction, self._build_user_decision_message(interaction, approved)))` | `manager.py:2049` | 1 |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `    def _build_user_decision_message(self, interaction: HumanInteraction, approved: Optional[bool]) -> str:` | `manager.py:2852` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/base.py` | MODIFY | `ResponseCallback = Callable[["HumanResponse"], Awaitable[Optional["PromptState"]]]` | `base.py:47` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/base.py` | MODIFY | `        decided_at: Optional[datetime] = None,` | `base.py:178` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/base.py` | MODIFY | `    async def register_cancel_handler(` | `base.py:214` | 1 |
| `packages/ai-parrot/src/parrot/human/tool.py` | MODIFY | `    options: Optional[List[Union[str, Dict[str, Any]]]] = Field(` | `tool.py:74` | 1 |
| `packages/ai-parrot/src/parrot/human/tool.py` | MODIFY | `                        description=opt.get("description"),` | `tool.py:242` | 1 |
| `packages/ai-parrot/src/parrot/human/tool.py` | MODIFY | `                severity=severity_enum,` | `tool.py:332` | 1 |
| `packages/ai-parrot/src/parrot/human/tool.py` | MODIFY | `    def _format_result(result: InteractionResult) -> Any:` | `tool.py:381` | 1 |
| `packages/ai-parrot/src/parrot/human/approval.py` | MODIFY | `        source_agent: Optional[str] = None,` | `approval.py:47` | 1 |
| `packages/ai-parrot/src/parrot/human/approval.py` | MODIFY | `            source_agent=self.source_agent,` | `approval.py:173` | 1 |
| `packages/ai-parrot/src/parrot/human/approval.py` | MODIFY | `    def format_result(result: InteractionResult) -> str:` | `approval.py:178` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/web.py` | MODIFY | `            "deadline": deadline,` | `web.py:196` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/web.py` | MODIFY | `                    "description": opt.description,` | `web.py:205` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/cli.py` | MODIFY | `            metadata={"channel": "cli", "terminal": True},` | `cli.py:141` | 1 |
| `packages/ai-parrot/src/parrot/human/channels/cli.py` | MODIFY | `    async def _prompt_approval(` | `cli.py:298` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | `    "free_text_placeholder": "Enter your response",` | `hitl_cards.py:88` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | `    def render_resolved(` | `hitl_cards.py:201` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | `    def _render_approval(` | `hitl_cards.py:414` | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | `    def _render_single_choice(` | `hitl_cards.py:454` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `            human_response = HumanResponse(` | `teams.py:344` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `            verdict = await self._response_callback(human_response)` | `teams.py:365` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `    async def _update_clicked_card(` | `teams.py:404` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `    async def update_interaction(` | `teams.py:738` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `    render_reject_button = True` (add the `comment_*` class attributes after it) | `telegram.py:80` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `        self._awaiting_delivery: Dict[int, Optional[str]] = {}` | `telegram.py:115` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `    async def register_response_handler(` | `telegram.py:196` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `    async def send_notification(self, recipient: str, message: str) -> bool:` | `telegram.py:259` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `        if action in ("yes", "no"):` | `telegram.py:722` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `    async def _handle_text_reply(self, message: Message) -> None:` | `telegram.py:892` | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `            "recipient": recipient,` (interaction meta) | `telegram.py:1339` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` | MODIFY | `    response_id: str \| None = Field(` | `web_hitl.py:282` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` | MODIFY | `            value=body.value,` | `web_hitl.py:432` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/web_hitl.py` | MODIFY | `        except HitlAuditUnavailable as exc:` | `web_hitl.py:437` | 1 |
| `packages/ai-parrot/tests/human/test_comment_models.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_decision_comments.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/channels/test_channel_comment_contract.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_tool_comments.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/test_web_hitl_comments.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/human/channels/test_cli_comments.py` | CREATE | — | — | — |
| `packages/ai-parrot-integrations/tests/test_teams_hitl_comments.py` | CREATE | — | — | — |
| `packages/ai-parrot-integrations/tests/test_telegram_hitl_comments.py` | CREATE | — | — | — |
| `wiki/integrations/hitl-decision-comments.md` | CREATE | — | — | — |
| `wiki/integrations/hitl-teams-channel.md` | MODIFY | (append a "Decision comments" section) | — | — |
| `wiki/integrations/hitl-audit.md` | MODIFY | (document the new detail keys and topic) | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Pydantic v2 fields with defaults that keep today's behavior. Literal aliases at module level, the way
  `TierEventKind` / `HitlEventName` are declared.
- Detail evidence goes only through `_ALLOWED_DETAIL_KEYS`, never through `metadata`, because
  `_FORBIDDEN_DETAIL_KEYS` rejects `metadata`.
- New strings are English defaults that can be overridden: Teams keys in `DEFAULT_TEXTS` (overridden
  through `TeamsCardRenderer(texts=…)`), and Telegram `comment_*` class attributes (the
  `render_reject_button` pattern). Issue #2319 later moves them into its en/es catalog; FEAT-996 does not
  wait for it (§8 Q3).
- Channel callbacks follow the `register_cancel_handler` pattern: a default no-op in the base class, and
  overrides store the callback.
- Deterministic event ids (`uuid5`) make the amendment idempotent, the same way `_response_event_id`
  dedupes redeliveries.
- Async-first, `self.logger`, no `print`. CLI input runs in the executor (`loop.run_in_executor`), like
  the existing prompts.

### Known Risks / Gotchas
- **Dependency on FEAT-995 (`human-manager-fixes`)**: an `/sdd-fix` group already claimed by another
  worker. Its issues:
  - TimeoutAction.DEFAULT cards;
  - "Decided by/at" lines on cards that were not decided;
  - "Decided by" naming a voter who voted against the outcome;
  - unordered prompt-update passes;
  - withdrawn-card text.
  It edits `_persist_result` (`manager.py:436`), `_update_prompts`, and `render_resolved` /
  `render_disabled`: the same anchors as M2 and M5, and its channel-cleanup task also edits `telegram.py`
  (M6). Decision (§8 Q4, refined at task time): two phases. M1, M3, M4, M7 and M8 are decomposed now; M2,
  M5, M6 and M9 are appended by a second `/sdd-task` run once FEAT-995 is in `dev`, so no line is edited
  by both features at once.
- **Topic catalogue test**: `test_hitl_audit_documentation_contract` (`test_hitl_bootstrap.py`) requires
  every `HitlEventName` topic as a row of `wiki/integrations/hitl-audit.md`. The M1 task adds the
  `hitl.response.commented` row together with the topic; M9 writes the rest of the page.
- **Teams ShowCard input gathering**: a submit inside a `ShowCard` also sends the parent card's inputs.
  That is why the ids differ (`comment` vs `reject_comment`) and the parser prefers `reject_comment`.
- **Old Teams clients** that ignore `isRequired`: soft mode records `comment_missing`, and strict mode
  refuses server-side. Neither depends on the client.
- **Telegram in-memory state** (`_awaiting_comment`) is lost on restart or on another worker:
  - soft: the decision is already recorded, so only the reason is lost and `comment_missing` stays true;
  - strict hold: the held decision is lost and the interaction falls to its timeout. Both are acceptable
    and documented.
- **Telegram Markdown**: `send_notification` uses `parse_mode="Markdown"`, so a comment with `_` or `*`
  can make the send fail. M6 retries once in plain text.
- **Escalate sentinel** with a comment: the comment is ignored in v1 and the sentinel is never refused
  (Non-Goal).
- **Consensus**: resolved cards and the notice show the **deciding** comment, meaning the comment of the
  response named as the decider. All votes are in `comments` and the journal.
- **The amendment is evidence-only**: `get_result()` does not show an amended comment. Consumers read
  `on_event` (`commented`) or the journal.
- **LLM-facing text**: the comment is untrusted human text. `HumanTool` returns it as a data field;
  `HumanApprovalTool` quotes it after `Motivo:` and never puts it in instructions.
- **HitlEventName growth**: tests that enumerate every topic (e.g. in `test_hitl_audit_events.py`) may
  need the new topic added. That is a test update, not a behavior change.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| — | — | none: pydantic, botbuilder, aiogram, rich and aiohttp are already declared |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | the amendment is evidence + event only; the persisted `InteractionResult` is not rewritten | `get_result()` omits late comments | a consumer needs the amended comment from the result API |
| M6 | the awaiting-comment state is in-memory per process | lost on restart or cross-worker | Telegram runs multi-worker with webhook fan-out |

---

## Decisions

```yaml
schema_version: 1
document_id: reject-reason-adaptive-card
entries:
  - id: comment-separate-from-decision
    statement: A HITL decision comment is carried in its own typed field (HumanResponse.comment, HitlTierEvent.comment/comments, journal details.comment), never inside the decision value, which stays a bool for APPROVAL and an option key for SINGLE_CHOICE.
    relation: constrains
    about: [integrations]
    targets: [file:packages/ai-parrot/src/parrot/human/models.py, file:packages/ai-parrot/src/parrot/human/events.py]
    contradicts: []
    supersedes: []
    rationale: "HumanResponse._check_value_shape, consensus counting and every value-is-True consumer depend on the decision type."
    rejected_alternatives: ["value = {'decision': ..., 'comment': ...} (issue #2320 sketch, brainstorm Option B)"]
  - id: comment-enforcement-in-manager
    statement: Comment requirements are enforced by HumanInteractionManager.receive_response (soft marks comment_missing, strict raises HitlCommentRequired before journaling); channel-side validation is UX only.
    relation: requires
    about: [integrations]
    targets: [file:packages/ai-parrot/src/parrot/human/manager.py]
    contradicts: []
    supersedes: []
    rationale: "The web respond endpoint is an API that can bypass any card validation."
    rejected_alternatives: ["per-channel validation only"]
  - id: comment-journal-key
    statement: Human comments are journaled under the dedicated detail keys comment, comment_missing and comment_truncated; the existing reason key stays reserved for machine causes.
    relation: constrains
    about: [integrations]
    targets: [file:packages/ai-parrot/src/parrot/human/events.py]
    contradicts: []
    supersedes: []
    rationale: "reason already carries terminal-event causes; mixing human text into it would make audit queries ambiguous."
    rejected_alternatives: ["reuse details.reason (issue #2320)"]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:9bc7ae92e021c359b026adcad7b602d87e492fcc139b9597d55e201f16d116e5 evaluation_digest=sha256:ca32d84f6966d14a31620c94c240fbb9ba18a57de4355ba83c608b73f14a4bfc rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, integrations, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: adaptive-cards, approval, audit, hitl, msteams, telegram
- Targets resolved: 3/3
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
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "integrations",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "adaptive-cards",
      "approval",
      "audit",
      "hitl",
      "msteams",
      "telegram"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:ca32d84f6966d14a31620c94c240fbb9ba18a57de4355ba83c608b73f14a4bfc",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:9bc7ae92e021c359b026adcad7b602d87e492fcc139b9597d55e201f16d116e5",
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
    "structural_revision": "sha256:1b3d22eb1e5b933adc1404c143a7885a157229972c716ac35572f263fee62a5a",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **Q1** Telegram with `comment_enforcement=strict`. *Resolved (Jesus Lara, 2026-12-09)*: hold the
      decision. The tap records nothing; decision and reason are submitted together when the reply
      arrives; there is no amendment. A held decision lost to a restart falls to the interaction timeout.
- [x] **Q2** Web frontend owner. *Resolved (Jesus Lara, 2026-12-09)*: the consumer builds it after the
      merge. FEAT-996 delivers the backend and the documented payload, and an issue with the contract is
      opened for jelitox / the frontend team once FEAT-996 merges.
- [x] **Q3** Coordination with issue #2319. *Resolved (Jesus Lara, 2026-12-09)*: English defaults that
      can be overridden now (Teams `DEFAULT_TEXTS`, Telegram `comment_*` class attributes). #2319 moves
      them into its locale catalog later; FEAT-996 does not wait for it.
- [x] **Q4** FEAT-995 overlap. *Resolved (Jesus Lara, 2026-12-09)*: FEAT-996 waits. *Refined (Jesus
      Lara, 2026-12-09, at task time)*: decompose in two phases. Phase 1 (now): M1, M3, M4, M7, M8, whose
      files FEAT-995 does not touch. Phase 2 (a second `/sdd-task` run once FEAT-995 is in `dev`): M2, M5,
      M6 and M9, with their Edit Sites re-verified against that `dev`; that run also adds the phase-2 test files
      (`test_decision_comments.py`, `test_teams_hitl_comments.py`, `test_telegram_hitl_comments.py`) back to the
      §4 Validation Contract and re-caches it, since no phase-1 task declares them. FEAT-995's tasks (TASK-6260–6265)
      edit `manager.py`, `teams.py`, `hitl_cards.py` and `telegram.py`. The deciding comment follows the
      decider FEAT-995 selects.
- [x] Flow type / base branch. *Resolved in brainstorm*: feature → dev
- [x] Comment modes. *Resolved in brainstorm*: `none | optional | required_on_reject | required`
- [x] Channels in scope. *Resolved in brainstorm*: Teams + Web + Telegram + CLI
- [x] Destinations. *Resolved in brainstorm*: on_event (HitlTierEvent), agent/LLM result, journal +
      originator notification, resolved card (FEAT-993)
- [x] Missing required comment. *Resolved in brainstorm*: configurable `comment_enforcement: soft|strict`,
      default soft (accept + `comment_missing`); strict = the manager refuses and the card stays live
- [x] LLM output shape. *Resolved in brainstorm*: compat; unchanged without a comment,
      `{"approved", "comment"}` / " Motivo: …" when present
- [x] Scope beyond APPROVAL. *Resolved in brainstorm*: APPROVAL + SINGLE_CHOICE with a per-option
      requirement
- [x] Consensus comments in on_event. *Resolved in brainstorm*: all votes (`comments`) + the deciding
      `comment`
- [x] Teams UX. *Resolved in brainstorm*: by mode. Input.Text above the buttons for optional/required;
      `Action.ShowCard` on Reject for required_on_reject, and Approve stays direct but may carry an
      optional comment
- [x] Telegram missing-reason flow. *Resolved in brainstorm*: record the decision on tap, attach the
      reason afterwards (amendment)
- [x] Visibility / limits. *Resolved in brainstorm*: shown on every synced approver's resolved card; max
      1000 characters (display cut on cards, full text in the journal)
- [x] Originator notice. *Resolved at spec time (Jesus Lara)*: the reason is appended by default and can
      be disabled (`notify_comment=False`); tier overrides accept `{comment}`
- [x] Configuration surface. *Resolved at spec time (Jesus Lara)*: `HumanInteraction` fields +
      `HumanApprovalTool` constructor args (wiring) + `HumanTool` LLM args (`comment_mode`, option
      `comment`)
- [x] Journal key. *Resolved at spec time (Jesus Lara)*: a new `comment` key (+ `comment_missing`,
      `comment_truncated`); `reason` stays for machine causes
- [x] Strict refusal signal. *Decided in spec*: the `HitlCommentRequired` exception (Teams reply, Web
      422, CLI re-prompt). `PromptState` describes what a prompt shows, so a new state would be the wrong
      tool
- [x] Amendment authority and window. *Decided in spec*: only the deciding respondent (via the
      deterministic receipt id), once, while the interaction is still loadable; follow-up notice when
      terminal and `notify_comment`
- [x] Optional comment on Approve in required_on_reject. *Resolved in brainstorm (Teams UX answer)*: yes,
      via the main `comment` input; the ShowCard uses `reject_comment`
- [x] Escalate comment. *Decided in spec*: ignored in v1 (Deferred)
- [x] Policy-level defaults. *Decided in spec*: deferred (Non-Goals); v1 configures per interaction /
      tool

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (exploration doc status is 'exploration', not 'accepted') · Transcript: —

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/integrations/hitl-decision-comments.md`: create. Modes, enforcement, per-channel UX, tool
    outputs, `on_event` fields, amendment, and migrating from the consumer's `billing_reason` wrapper.
  - `wiki/integrations/hitl-teams-channel.md`: update. Comment inputs, ShowCard, texts, resolved reason.
  - `wiki/integrations/hitl-audit.md`: update. `details.comment` / `comment_missing` /
    `comment_truncated` and `hitl.response.commented`.
- **API modules**: `parrot.human.models`, `parrot.human.events`, `parrot.human.manager`

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; each task gets its own sub-worktree inside it.
- **Module dependency graph**:
  - M2 → M1, M3 (uses `HumanResponse.comment`, `comment_requirement`, `HitlCommentRequired`,
    `ResponseComment`; calls `update_interaction(comment=)` and `register_comment_handler`)
  - M4 → M1 (fields, `CommentMode` aliases)
  - M5 → M1, M3 (`HitlCommentRequired`, `COMMENT_MAX_LENGTH`; overrides `update_interaction(comment=)`)
  - M6 → M1, M3 (`comment_requirement`; overrides `register_comment_handler`, `CommentCallback`)
  - M7 → M1 (`HitlCommentRequired`, `COMMENT_MAX_LENGTH`, `HumanResponse.comment`)
  - M8 → M1 (`comment_requirement`)
  - M9 → M1–M8
  - M1 and M3 have no dependency and can run concurrently. Once both are done, M2, M4, M5, M6, M7 and M8
    can run concurrently.
- **Shared files**: `wiki/integrations/hitl-audit.md` (M1 adds the topic row the catalogue test requires,
  M9 documents the rest). Each source file belongs to one module: `models.py`, `events.py` and
  `__init__.py` to M1; `manager.py` to M2; `channels/base.py` to M3; `tool.py` and `approval.py` to M4;
  `hitl_cards.py` and `teams.py` to M5; `telegram.py` to M6; `web.py` and `web_hitl.py` to M7; `cli.py` to
  M8. Each test file also belongs to one module.
- **Exclusive resources**: none (no lockfile, migration or extension rebuild).
- **Cross-feature dependencies**: FEAT-993 (`hitl-update-adaptive-cards`) is merged in `dev`. FEAT-995
  (`human-manager-fixes`) must be in `dev` before phase 2 (M2, M5, M6, M9) is decomposed (§7, §8 Q4).
  Phase 1 (M1, M3, M4, M7, M8) does not touch its files and starts now.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-09 | Jesus Lara (with Claude Code) | Initial draft from the reject-reason-adaptive-card brainstorm (issue #2320) |
| 0.2 | 2026-12-09 | Jesus Lara (with Claude Code) | Q1–Q4 resolved (Telegram strict holds the decision; consumer builds the web UI; English overridable strings now, #2319 later; M2/M5 wait for FEAT-995); AC29 added; status approved |
| 0.3 | 2026-12-09 | Jesus Lara (with Claude Code) | Task-time revision: Q4 refined into two phases (M1, M3, M4, M7, M8 now; M2, M5, M6, M9 after FEAT-995 merges); comments on interactions that ask for none are discarded; normalized comment written back to the response; Telegram soft prompt uses an inline Skip button without ForceReply (one reply_markup per message); `_response_event(comment_truncated=)`, `hitl.tier.commented` and the conditional `comment=` pass named in M2; HumanTool shape follows the value type; `test_hitl_bootstrap.py` added to the Validation Contract (topic-catalogue test); `hitl-audit.md` shared by M1 and M9; Validation Contract narrowed to files phase 1 declares (the three phase-2 test files return with phase 2) and `test_tool_severity.py` added |
| 0.4 | 2026-12-14 | Jesus Lara (with Claude Code) | Phase 2 decomposed after FEAT-995 merged (TASK-6459–6462); the three phase-2 test files and `test_hitl_telegram_voice.py` added back to the Validation Contract; M2/M5/M6 Edit Sites re-verified in the tasks against `c2cca21c36` |
