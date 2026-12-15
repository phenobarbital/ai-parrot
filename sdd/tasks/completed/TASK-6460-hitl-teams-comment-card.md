# TASK-6460: Teams comment inputs, reject ShowCard, strict refusal reply and resolved reason

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6459
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 5** — the part of GitHub issue #2320 that the consumer (navigator-agent-server#30)
currently monkey-patches through `channel._renderer` and `channel.on_turn`. Once this lands, those
wrappers can be deleted. Implements AC16–AC19 and the Teams half of AC29.

Depends on TASK-6459 because:
- the strict refusal reply catches `HitlCommentRequired`, which only the manager raises (TASK-6459);
- the clicked-card "Reason" line reads the `"comment"` key TASK-6459 adds to the persisted `_prompt`
  snapshot (`_canonical_prompt_context`, teams.py:441);
- proactive resolved cards receive `update_interaction(comment=...)` from TASK-6459's `_update_prompts`.

**FEAT-995 changed these files (re-verified now)**: `_update_clicked_card` renders through the
server-owned canonical context (`_canonical_prompt_context`, teams.py:441) instead of the clicker's
identity. The reason shown on the clicked card must come from that same snapshot (AC19: "the comment shown
belongs to the response named in Decided by"), never from the clicker's submit.

---

## Scope

**Ladder**: R7 · reuses `InputText` (outputs/cards/inputs.py:17: `is_required`, `max_length`, `label`, `error_message`), `ActionShowCard` (actions.py:38, rendered by renderer.py:585), `DEFAULT_TEXTS` (hitl_cards.py:67), `render_resolved` (:203), `on_turn` (teams.py:271) · est. 120 LOC

- `hitl_cards.py`: add the 8 `DEFAULT_TEXTS` keys and `_RESOLVED_COMMENT_DISPLAY = 500`; `render_resolved(...,
  comment=None)` adds a wrapped `TextBlock` "Reason: …" (cut at 500 + "…") for APPROVED/REJECTED/COMPLETED;
  `_render_approval` renders per `comment_mode`; `_render_single_choice` adds a comment input when any
  option has `comment != "none"`.
- `teams.py`: `_parse_comment` static helper (`reject_comment` wins over `comment`); pass
  `comment=self._parse_comment(value)` to `HumanResponse(...)`; catch `HitlCommentRequired` around the
  response callback → reply `reply_comment_required`, return without touching the card;
  `_canonical_prompt_context` also returns the snapshot's `comment`; `_update_clicked_card` and
  `update_interaction(..., comment=None)` pass it to `render_resolved`.
- Write `packages/ai-parrot-integrations/tests/test_teams_hitl_comments.py`.

**NOT in scope**: manager logic (TASK-6459), Telegram (TASK-6461), docs (TASK-6462), localisation catalog
(issue #2319 — English overridable defaults only), escalate-action comments (Non-Goal).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | texts, comment inputs per mode, ShowCard reject, resolved reason |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | comment parsing, strict refusal reply, resolved reason on clicked/synced cards |
| `packages/ai-parrot-integrations/tests/test_teams_hitl_comments.py` | CREATE | unit tests (spec §4 M5 rows) |

---

## Codebase Contract (Anti-Hallucination)

Verified at `dev` @ `c2cca21c36`.

### Verified Imports
```python
# hitl_cards.py (lines 44–62) already imports:
from parrot.human.channels.base import ESCALATE_OPTION_KEY                                   # hitl_cards.py:47
from parrot.human.models import ChoiceOption, HumanInteraction, InteractionType, PromptState  # hitl_cards.py:48
from parrot.outputs.cards import (DEFAULT_ADAPTIVE_CARD_VERSION, ActionSubmit, CardSpec, FormFieldSpec,
    InputChoice, InputChoiceSet, InputText, RawElementsSection, TextBlock, render as render_card)  # :49–60
# ADD to hitl_cards.py:
from parrot.outputs.cards import ActionShowCard           # exported: outputs/cards/__init__.py:11
from parrot.human.models import COMMENT_MAX_LENGTH        # models.py:135

# teams.py already imports HitlAuditUnavailable (teams.py:66) and HumanResponse/InteractionResult/PromptState (:67–73)
# ADD to teams.py:
from parrot.human.models import HitlCommentRequired       # models.py:737
```

### Existing Signatures to Use
```python
# parrot/outputs/cards/inputs.py:17
class InputText(ACElement):  id: str; placeholder: str = ""; value: str = ""; is_multiline: bool = False
    max_length: int | None = None; is_required: bool = False; label: str | None = None; error_message: str | None = None
# parrot/outputs/cards/actions.py
class ActionSubmit(ACAction):  data; associated_inputs: Literal["Auto","None"] | None   # line 17/20
class ActionShowCard(ACAction):  card: Any    # line 38 — renderer.py:585 renders `card` with render(CardSpec)
# parrot/outputs/cards/spec.py:15
class CardSpec(BaseModel):  sections: list[CardSection] = []; actions: list[ACAction] = []

# hitl_cards.py
DEFAULT_TEXTS: Dict[str, str] = {...}   # line 67; last key "free_text_placeholder" line 90
class TeamsCardRenderer:
    def __init__(self, render_reject_button: bool = True, texts: Optional[Dict[str, str]] = None)  # line 128 — unknown text keys ignored
    def render(self, interaction, render_reject_button=None) -> Dict[str, Any]   # line 148; appends Escalate ActionSubmit to `actions`
    def text(self, key: str) -> str                                              # line 189
    def render_resolved(self, interaction_id, state, *, question=None, respondent=None, decided_at=None) -> Dict[str, Any]  # line 203
        # decision metadata only for APPROVED/REJECTED/COMPLETED (lines 238–245); then "ID: ..." TextBlock (line 247–253)
    def _render_approval(self, interaction) -> tuple[List[CardSection], List[ActionSubmit]]   # line 422
        # header RawElementsSection + Approve (value "approve") + Reject (value "reject") ActionSubmits with
        # data {"hitl": True, "interaction_id", "delivery_id", "value"}
    def _render_single_choice(self, interaction)                                 # line 462 — InputChoiceSet id="selected_option"
    def _submit_action(...)                                                       # line 345

# parrot/human/models.py
COMMENT_MAX_LENGTH = 1000 (line 135); ChoiceOption.comment (line 146); HumanInteraction.comment_mode / comment_enforcement (line 576/578)
class HitlCommentRequired(ValueError)  # line 737
class HumanResponse:  comment: Optional[str] = None   # line 709

# teams.py
class TeamsHumanChannel:
    async def on_turn(self, turn_context: TurnContext) -> None        # line 271
        # human_response = HumanResponse( line 352 … metadata=metadata, line 360 )
        # verdict = await self._response_callback(human_response)   line 374
        # except HitlAuditUnavailable:                                line 375 (reply_retry, raise)
    async def _canonical_prompt_context(self, interaction_id, verdict, respondent, respondent_name, decided_at
                                        ) -> tuple[Optional[str], Optional[datetime]]   # line 441 (return line 508)
    async def _update_clicked_card(self, turn_context, interaction_id, delivery_id, verdict, respondent,
                                   respondent_name, decided_at, question=None) -> bool  # line 510; canonical ctx call line 551; render_resolved line 559
    @staticmethod def _parse_response_value(value: dict) -> Any       # line 618
    async def update_interaction(self, interaction_id, recipient, *, delivery_id, state, respondent=None,
                                 decided_at=None) -> bool             # line 871; render_resolved line 937
```

### Does NOT Exist
- ~~any input element on `_render_approval`~~ — today: header + two `ActionSubmit`s only.
- ~~`TeamsHumanChannel._parse_comment`~~, ~~`_RESOLVED_COMMENT_DISPLAY`~~, ~~comment keys in `DEFAULT_TEXTS`~~ — this task adds them.
- ~~a `comment` element in the `_prompt` snapshot before TASK-6459~~ — TASK-6459 writes `"comment"`.
- ~~`TeamsCardRenderer.render_comment_input`~~ or any public helper — keep new logic inside the existing methods
  (AC28: no new public symbol beyond the spec skeleton).
- ~~`ActionShowCard.data`~~ — a ShowCard carries `card`, not `data`; the confirm submit inside it carries `data`.
- ~~`HumanResponse.metadata["comment"]`~~ — use the typed `comment=` field.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-integrations/src/parrot/human/channels/teams.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-integrations/tests/test_teams_hitl_comments.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer.render_resolved",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer._render_approval",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer._render_single_choice",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.on_turn",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel._canonical_prompt_context",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel._update_clicked_card",
    "sym:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py#TeamsHumanChannel.update_interaction",
    "sym:packages/ai-parrot/src/parrot/outputs/cards/inputs.py#InputText",
    "sym:packages/ai-parrot/src/parrot/outputs/cards/actions.py#ActionShowCard",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HitlCommentRequired"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **`comment_mode="none"` must emit byte-identical card JSON** (AC1, `test_render_approval_none_unchanged`):
  return early with today's sections/actions.
- **Input ids differ on purpose**: a submit inside a ShowCard also sends the parent card's inputs, so the
  main input is `comment` and the ShowCard's is `reject_comment`; the parser prefers `reject_comment`.
- `isRequired` needs Adaptive Card ≥ 1.3; `DEFAULT_ADAPTIVE_CARD_VERSION` is 1.4. Old clients that ignore
  it are covered server-side (soft marks `comment_missing`, strict refuses).
- `_render_approval`'s declared return type is `List[ActionSubmit]`; with a ShowCard it holds an
  `ACAction` — widen the annotation of the local list only if ruff/mypy complains, never the public API.
- Strict refusal: reply `self._renderer.text("reply_comment_required")` and `return` — no card update, no
  `reply_not_recorded`, no re-raise (nothing was recorded; the card stays live).
- Display cut 500 chars on cards; the journal keeps up to 1000 (TASK-6459).
- All new strings via `self.text(key)` so `TeamsCardRenderer(texts=...)` overrides them (AC29).

---

## Implementation Blueprint

### Steps (in order)
1. Add imports + `DEFAULT_TEXTS` keys + `_RESOLVED_COMMENT_DISPLAY` — *why*: every branch reads them.
2. Extend `render_resolved` — *why*: AC19, shared by clicked and proactive paths.
3. Rewrite `_render_approval` per mode; extend `_render_single_choice` — *why*: AC16, AC17.
4. Teams channel: `_parse_comment`, `HumanResponse(comment=)`, strict refusal — *why*: AC18.
5. Canonical context returns the comment; thread it to both `render_resolved` calls — *why*: AC19.
6. Tests + validation.

### `hitl_cards.py` (MODIFY) — imports, texts, constant
```python
# occurrences: 1 (verified: grep -c '    ActionSubmit,' hitl_cards.py) — line 51
# BEFORE — insert above `    ActionSubmit,` inside `from parrot.outputs.cards import (`
    ActionShowCard,
# occurrences: 1 (verified line 48) — REPLACE
from parrot.human.models import ChoiceOption, HumanInteraction, InteractionType, PromptState
# WITH
from parrot.human.models import COMMENT_MAX_LENGTH, ChoiceOption, HumanInteraction, InteractionType, PromptState
# occurrences: 1 (verified: grep -c '    "free_text_placeholder": "Enter your response",' hitl_cards.py) — line 90
# AFTER — insert below it
    "comment_label": "Comment",
    "comment_placeholder": "Add a comment (optional)",
    "comment_required_label": "Reason (required)",
    "comment_required_error": "Please write the reason.",
    "comment_required_for": "Comment (required for: {options})",
    "confirm_reject": "Confirm reject",
    "resolved_comment": "Reason: {comment}",
    "reply_comment_required": "Please write the reason in the card before deciding.",
# AFTER the DEFAULT_TEXTS docstring (ends line ~96), add:
_RESOLVED_COMMENT_DISPLAY: int = 500
"""Resolved cards cut the reason for display; the journal keeps up to COMMENT_MAX_LENGTH."""
```
Also extend the DEFAULT_TEXTS docstring: `comment_required_for` keeps `{options}`, `resolved_comment` keeps `{comment}`.

### `hitl_cards.py` (MODIFY) — `render_resolved`
```python
# signature (line 203): add after `decided_at: Optional[datetime] = None,`
        comment: Optional[str] = None,
# docstring Args: `comment: Deciding rationale; shown for decision states, cut at 500 characters.`
# inside `if state in (PromptState.APPROVED, PromptState.REJECTED, PromptState.COMPLETED):` (line 238),
# AFTER the decided_at block (line 245), add:
            if comment:
                shown = comment if len(comment) <= _RESOLVED_COMMENT_DISPLAY else comment[:_RESOLVED_COMMENT_DISPLAY] + "…"
                elements.append(TextBlock(text=self.text("resolved_comment").format(comment=shown), wrap=True))
```
# FILL IN: `.format(comment=shown)` breaks on a user comment containing `{`? No — the comment is the
argument, not the template; but an operator override of `resolved_comment` without `{comment}` must not
raise: guard with `str.replace("{comment}", shown)` instead of `.format` — bounded by AC29. Confirm
`TextBlock` accepts `wrap` (`grep -n "wrap" packages/ai-parrot/src/parrot/outputs/cards/elements.py`).

### `hitl_cards.py` (MODIFY) — `_render_approval` (line 422)
```python
    def _render_approval(
        self, interaction: HumanInteraction
    ) -> tuple[List[CardSection], List[ActionSubmit]]:
        """APPROVAL -> Approve / Reject, plus the comment inputs ``comment_mode`` asks for (FEAT-996).

        none: unchanged. optional / required: ``Input.Text id="comment"`` above the buttons
        (``isRequired`` only for required). required_on_reject: optional ``comment`` + direct Approve +
        Reject as ``Action.ShowCard`` holding a required ``reject_comment`` and a "Confirm reject" submit.
        """
        mode = interaction.comment_mode

        def data(value: str) -> Dict[str, Any]:
            return {
                "hitl": True,
                "interaction_id": interaction.interaction_id,
                "delivery_id": interaction.delivery_id,
                "value": value,
            }

        elements: List[Any] = [self._header_block(interaction.question)]
        if mode in ("optional", "required", "required_on_reject"):
            required = mode == "required"
            elements.append(
                InputText(
                    id="comment",
                    is_multiline=True,
                    max_length=COMMENT_MAX_LENGTH,
                    is_required=required,
                    label=self.text("comment_required_label" if required else "comment_label"),
                    placeholder=self.text("comment_placeholder"),
                    error_message=self.text("comment_required_error") if required else None,
                )
            )
        sections: List[CardSection] = [RawElementsSection(elements=elements)]
        approve = ActionSubmit(title=self.text("approve"), style="positive", data=data("approve"))
        if mode != "required_on_reject":
            reject = ActionSubmit(title=self.text("reject"), style="destructive", data=data("reject"))
            return sections, [approve, reject]
        # FILL IN: reject = ActionShowCard(title=self.text("reject"), style="destructive", card=CardSpec(
        #   sections=[RawElementsSection(elements=[InputText(id="reject_comment", is_multiline=True,
        #   max_length=COMMENT_MAX_LENGTH, is_required=True, label=self.text("comment_required_label"),
        #   error_message=self.text("comment_required_error"))])],
        #   actions=[ActionSubmit(title=self.text("confirm_reject"), style="destructive", data=data("reject"))]))
        #   — verify ActionShowCard accepts `style` (ACAction base) before passing it; bounded by AC16.
        return sections, [approve, reject]
```
**Why**: `mode == "none"` produces exactly today's elements/actions (AC1). The `data` dict shape is
unchanged so `_parse_response_value` / `_infer_response_type` keep working.

### `hitl_cards.py` (MODIFY) — `_render_single_choice` (line 462)
```python
# AFTER the InputChoiceSet(...) element inside the RawElementsSection, append when commented options exist:
        commented = [o for o in (interaction.options or []) if o.comment != "none"]
        # FILL IN: if commented: add InputText(id="comment", is_multiline=True, max_length=COMMENT_MAX_LENGTH,
        #   label=self.text("comment_required_for").replace("{options}", ", ".join(o.label for o in commented
        #   if o.comment == "required")) when any is required, else self.text("comment_label"));
        #   never is_required (it depends on the chosen option) — bounded by AC17.
```

### `teams.py` (MODIFY)
```python
# imports — occurrences: 1 (verified line 66): AFTER `from parrot.human.journal import HitlAuditUnavailable`
# add `HitlCommentRequired,` to the `from parrot.human.models import (` block (lines 67–73).

# new static helper, insert right BEFORE `    @staticmethod` above `def _parse_response_value(` (line 617–618):
    @staticmethod
    def _parse_comment(value: dict) -> Optional[str]:
        """Raw comment from the submit data: ``reject_comment`` when a non-empty str, else ``comment``.

        The manager normalizes it (strip / empty → None / 1000 cut); this only picks the field.
        """
        reject_comment = value.get("reject_comment")
        if isinstance(reject_comment, str) and reject_comment.strip():
            return reject_comment
        comment = value.get("comment")
        return comment if isinstance(comment, str) else None

# on_turn — occurrences: 1 (verified: grep -c '                metadata=metadata,' teams.py) — line 360
# AFTER it, inside HumanResponse(...):
                comment=self._parse_comment(value),
# occurrences: 1 (verified line 375) — BEFORE `            except HitlAuditUnavailable:` add:
            except HitlCommentRequired:
                # Nothing was recorded: ask for the reason and leave the card live (FEAT-996 AC18).
                await turn_context.send_activity(self._renderer.text("reply_comment_required"))
                return
```
```python
# _canonical_prompt_context (line 441): return type becomes
#   tuple[Optional[str], Optional[datetime], Optional[str]]  (respondent, decided_at, comment)
# FILL IN: every early `return x, decided_at` gains `, None`; the final return (line 508) adds the snapshot's
#   comment (`snapshot.get("comment")` when a non-empty str, else None). Update the docstring Returns.
# _update_clicked_card (line 551): unpack three values and pass `comment=display_comment` to
#   self._renderer.render_resolved(...) (line 559).
# update_interaction (line 871): add `comment: Optional[str] = None,` after `decided_at`; document it;
#   pass `comment=comment` to render_resolved (line 937).
```
**Why**: the clicked card shows the canonical decider's reason, never the clicker's (AC19, FEAT-995 rule).
`_canonical_prompt_context` is private; its only caller is `_update_clicked_card` (`grep -n
_canonical_prompt_context teams.py` → 2 hits: def + call) — re-check before changing the tuple.

### `packages/ai-parrot-integrations/tests/test_teams_hitl_comments.py` (CREATE)
```python
"""FEAT-996 M5 — Teams comment rendering and channel handling."""
import pytest

from parrot.human.models import ChoiceOption, HitlCommentRequired, HumanInteraction, InteractionType, PromptState
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer

# FILL IN: reuse the Bot Framework turn fakes from test_teams_hitl_integration.py / test_teams_channel.py
#   (read them first) for the on_turn tests.
```

### FILL IN checklist
- [ ] `render_resolved` reason line uses `replace`, cut at 500 + "…"; AC19, AC29
- [ ] ShowCard construction (`style` support verified); AC16
- [ ] SINGLE_CHOICE input label; AC17
- [ ] `_canonical_prompt_context` 3-tuple + both callers; AC19
- [ ] tests for every spec §4 M5 row

---

## Acceptance Criteria

- [ ] AC1 `comment_mode="none"` card JSON identical to today's; existing Teams tests unchanged and green.
- [ ] AC16 per-mode inputs; required_on_reject → Reject is `Action.ShowCard` with required `reject_comment`
      and a confirm submit (`value="reject"`); Approve is a direct submit.
- [ ] AC17 SINGLE_CHOICE comment input labelled with the options that require it.
- [ ] AC18 `reject_comment` → `comment` precedence; `HitlCommentRequired` → `reply_comment_required`, card untouched.
- [ ] AC19 clicked and synced resolved cards show "Reason: …" (≤500 + "…") of the "Decided by" response.
- [ ] AC29 every new string overridable via `TeamsCardRenderer(texts=...)`.
- [ ] `ruff check` clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot-integrations/tests/test_teams_hitl_comments.py -q`
- `pytest packages/ai-parrot-integrations/tests/test_hitl_cards.py -q`
- `pytest packages/ai-parrot-integrations/tests/test_teams_channel.py -q`
- `pytest packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py -q`

---

## Test Specification

Spec §4 M5 rows: `test_render_approval_none_unchanged`, `test_render_approval_optional_required`,
`test_render_approval_required_on_reject_showcard`, `test_render_single_choice_comment_input`,
`test_render_resolved_comment`, `test_on_turn_reads_comment_precedence`, `test_on_turn_strict_refusal_reply`,
plus `test_texts_override_comment_keys` (AC29) and the integration row
`test_teams_reject_with_reason_end_to_end` (submit with `reject_comment` → manager → decided event comment,
journal `details.comment`, notice `Motivo:`, resolved card "Reason:").

---

## Agent Instructions

Standard (see `sdd/templates/task.md`). Prefix pytest with
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src`.

---

## Completion Note


- Task: TASK-6460
- Feature: reject-reason-adaptive-card
- Implementation SHA: c0d32c98e6ef5e0bded986f88b9fe9480b5adabf
- Closed at (UTC): 2026-12-15T00:46:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 339s · Tokens: 3232602 in / 19844 out |
