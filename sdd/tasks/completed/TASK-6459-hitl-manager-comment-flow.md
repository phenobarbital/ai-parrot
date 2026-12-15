# TASK-6459: Manager comment flow — normalize, enforce, record, propagate and amend

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: none (phase-1 contract TASK-6266 / TASK-6267 is already `done` in `dev`)
**Assigned-to**: unassigned

---

## Context

Spec §3 **Module 2** (phase 2, decomposed after FEAT-995 merged; spec §8 Q4). Phase 1 delivered the
contract: `HumanResponse.comment`, `comment_requirement()`, `HitlCommentRequired`, `COMMENT_MAX_LENGTH`,
`ResponseComment`, `HitlTierEvent.comment/comment_missing/comments`, the `commented` tier kind, the
`hitl.response.commented` topic, the `comment`/`comment_missing`/`comment_truncated` detail keys
(TASK-6266) and `HumanChannel.update_interaction(comment=)` / `register_comment_handler` /
`CommentCallback` (TASK-6267). **Nothing in `manager.py` uses any of it yet**: a comment sent by any
channel is currently journaled nowhere, never enforced, never shown. This task is the core of GitHub
issue #2320.

Spec decisions this task implements: `comment-enforcement-in-manager` and `comment-journal-key`
(spec "Decisions"); AC4–AC12.

**FEAT-995 changed the decider (re-verified now).** `_persist_result` (manager.py:415) now names a
decider only for `ConsensusMode.FIRST_RESPONSE` (`accepted = result.responses[0]`, line 440) and writes a
canonical `_prompt` snapshot into `result.action_metadata` (line 445) that Teams reads back for the
clicked card. The deciding comment follows that decider: **for the cards** it is `accepted.comment`
under FIRST_RESPONSE and `None` otherwise (no "Decided by" line → no "Reason" line, AC19); **for the
decided `HitlTierEvent`** it is the comment of `response` — the response whose `respondent` the event
already reports (manager.py:2101, AC9).

---

## Scope

**Ladder**: R7 · reuses `_response_event` (manager.py:562), `_emit` (:163), `_update_prompts` (:482), `_notify_originator` (:2933), `HitlEventJournal.get/append` (journal.py:441/360), deterministic `_response_event_id` (:551) · est. 170 LOC

- Add `_normalize_comment` and `_comment_details` static helpers.
- `receive_response`: normalize `response.comment` right after the interaction loads (discard it when the
  interaction asks for none); raise `HitlCommentRequired` **before** the receipt is built/journaled when
  strict + required + missing + no result yet.
- `_response_event`: add `"hitl.response.commented"` to the `event_name` Literal, a private
  `comment_truncated: bool = False` kwarg, and merge `_comment_details(...)` into `details`.
  `_append_ignored_response` copies `comment_truncated` from the receipt's details.
- `_persist_result`: put the deciding comment (FIRST_RESPONSE `accepted.comment`, else `None`) into the
  `_prompt` snapshot as `"comment"` and pass it to `_update_prompts(comment=)`.
- `_update_prompts`: new `comment: Optional[str] = None` kwarg, forwarded to
  `channel.update_interaction(comment=...)` **only when not None** (pre-FEAT-996 channel subclasses keep
  working).
- Decided emit: `comment=`, `comment_missing=`, `comments=[ResponseComment(...) for r in result.responses]`.
- `_build_user_decision_message(interaction, approved, comment=None)`: `{comment}` substitution in tier
  overrides (plain `str.replace`), else append `" Motivo: <comment>"` when `notify_comment` and a comment
  exists. Call site passes `response.comment`.
- New public `attach_comment(interaction_id, respondent, response_id, comment) -> bool` (G7, AC11).
- `startup()`: `await channel.register_comment_handler(self.attach_comment)` after the cancel handler.
- Write `packages/ai-parrot/tests/human/test_decision_comments.py`.

**NOT in scope**:
- Any channel code (Teams = TASK-6460, Telegram = TASK-6461) and docs (TASK-6462).
- Editing models/events/base (phase 1, done). Rewriting the persisted `InteractionResult` on amendment
  (spec Known Shortcut M2: evidence-only).
- Comments on the escalate sentinel (Non-Goal: `comment_requirement` already returns `"none"` for it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | comment flow (helpers, enforcement, evidence, decided event, notice, prompt sync, `attach_comment`, startup wiring) |
| `packages/ai-parrot/tests/human/test_decision_comments.py` | CREATE | unit tests for M2 (spec §4 M2 rows) |

---

## Codebase Contract (Anti-Hallucination)

Verified at `dev` @ `c2cca21c36` (after FEAT-995 #2332 and FEAT-996 phase 1 #2333).

### Verified Imports
```python
# already imported in manager.py (lines 17–43) — reuse, do not duplicate:
from .channels.base import ESCALATE_OPTION_KEY, HumanChannel          # manager.py:17
from .events import (HitlLifecycleEvent, HitlTierEvent, ...)            # manager.py:19 (HitlTierEvent line 26)
from .journal import HitlEventJournal, HitlTransitionConflict           # manager.py:30
from .models import (ConsensusMode, ..., HumanInteraction, HumanResponse, InteractionResult,
                     InteractionStatus, InteractionType, PromptState, Severity, TimeoutAction)  # manager.py:31–43
# ADD (all exist, delivered by TASK-6266):
from .events import ResponseComment                     # events.py:161
from .models import COMMENT_MAX_LENGTH                  # models.py:135
from .models import HitlCommentRequired                 # models.py:737
from .models import comment_requirement                 # models.py:756
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/models.py
COMMENT_MAX_LENGTH: int = 1000                                            # line 135
class ChoiceOption:  comment: OptionCommentMode = "none"                  # line 146
class HumanInteraction:  comment_mode (CommentMode, "none"); comment_enforcement ("soft"|"strict", line 578); notify_comment: bool = True
class HumanResponse:  comment: Optional[str] = None                       # line 709 (model is extra="forbid")
class HitlCommentRequired(ValueError):
    def __init__(self, interaction_id: str, decision: Any) -> None        # line 744
def comment_requirement(interaction: HumanInteraction, value: Any) -> OptionCommentMode   # line 756
    # APPROVAL non-bool (escalate sentinel) → "none"; required_on_reject → "required" iff value is False else "optional"
    # SINGLE_CHOICE → matching option.comment; others → "none"

# packages/ai-parrot/src/parrot/human/events.py
class ResponseComment(BaseModel):  respondent: str; value: Any; comment: Optional[str] = None; comment_missing: bool = False   # line 161
class HitlTierEvent:  comment: Optional[str]; comment_missing: bool (line 195); comments: List[ResponseComment] (line 197)
TierEventKind includes "commented" (line 157); HitlEventName includes "hitl.response.commented" (line 218)
_ALLOWED_DETAIL_KEYS includes "comment", "comment_missing", "comment_truncated" (lines 265–267)

# packages/ai-parrot/src/parrot/human/channels/base.py
CommentCallback = Callable[[str, str, str, str], Awaitable[bool]]          # line 52
async def update_interaction(self, interaction_id, recipient, *, delivery_id, state, respondent=None,
                             decided_at=None, comment: Optional[str] = None) -> bool    # line 175
async def register_comment_handler(self, callback: CommentCallback) -> None             # line 239 (default no-op)

# packages/ai-parrot/src/parrot/human/journal.py
async def append(self, event) -> HitlLifecycleEvent                        # line 360
async def get(self, event_id: str) -> HitlLifecycleEvent | None            # line 441

# packages/ai-parrot/src/parrot/human/manager.py
class HumanInteractionManager:                                             # line 63
    async def _emit(self, event_name: str, payload: Any, interaction=None) -> None      # line 163
    def _spawn(self, coro) -> asyncio.Task                                  # line 192
    async def get_event_journal(self) -> HitlEventJournal
    async def _load_interaction(self, interaction_id: str) -> Optional[HumanInteraction]  # line 380
    async def _persist_result(self, result, *, interaction, events) -> bool  # line 415
        # line 440–447:
        #   if interaction.consensus_mode == ConsensusMode.FIRST_RESPONSE and result.responses:
        #       accepted = result.responses[0]
        #       respondent = accepted.metadata.get("respondent_name") or accepted.respondent   (line 441)
        #   prompt_context: Dict[str, Any] = { "state": ..., "respondent": respondent, "decided_at": ... }  (445–449)
        #   self._spawn(self._update_prompts(result.interaction_id, state, respondent=respondent, decided_at=decided_at))  (455–462)
    def _prompt_state_for(interaction, result) -> PromptState               # staticmethod, line 466
    async def _update_prompts(self, interaction_id, state, *, tier_level=None, respondent=None, decided_at=None) -> None  # line 482
        # channel.update_interaction(..., respondent=respondent, decided_at=decided_at,)  line 535–542
    def _response_event_id(response: HumanResponse, event_name: str) -> str  # staticmethod line 551; uuid5 of interaction:respondent:response_id:event
    def _response_event(self, *, interaction, response, event_name: Literal[... "hitl.response.escalated"],
                        tier_level, channel, recipient, causation_id=None, cause=None, attribution=None) -> HitlLifecycleEvent  # line 562
        # details={"response_type": response.response_type.value, **({"delivery_attribution": ...} ...)}  line 611–614
    async def _append_ignored_response(self, *, interaction, response, receipt, tier_level, channel, recipient, reason) -> None  # line 763
    async def startup(self) -> None                                         # line 1216 (register_cancel_handler line 1220)
    async def get_result(self, interaction_id: str) -> Optional[InteractionResult]   # line 1724
    async def receive_response(self, response: HumanResponse) -> Optional[PromptState]  # line 1819
        # interaction = await self._load_interaction(...) line 1826; response_id default line 1834
        # receipt = self._response_event(  line 1847  (event_name="hitl.response.received" line 1850)
    # decided emit: HitlTierEvent(kind="approved" if approved else "rejected", ... respondent=response.respondent, value=approved, ...)  lines 2093–2107
    # notice: self._spawn(self._notify_originator(interaction, self._build_user_decision_message(interaction, approved)))  line 2109
    def _build_user_decision_message(self, interaction: HumanInteraction, approved: Optional[bool]) -> str  # line 2912
        # override = (tier.action_metadata or {}).get(key) ...  line 2930; return str(override) if override else default  line 2931
    async def _notify_originator(self, interaction: HumanInteraction, message: str) -> None  # line 2933
```

### Does NOT Exist
- ~~`HumanInteractionManager.attach_comment`~~, ~~`_normalize_comment`~~, ~~`_comment_details`~~ — this task creates them.
- ~~a `comment` key in the `_prompt` snapshot~~ — this task adds it (TASK-6460 reads it).
- ~~`HumanResponse.metadata["comment"]`~~ — never use metadata for the comment; it is not journaled and
  `_FORBIDDEN_DETAIL_KEYS` rejects `metadata`.
- ~~`details["reason"]` for human comments~~ — `reason` stays for machine causes (decision `comment-journal-key`).
- ~~`ESCALATE_OPTION_KEY` handling inside `comment_requirement`~~ — the sentinel is excluded by type already.
- ~~`HitlEventJournal.find` / `.query`~~ — the only lookup is `get(event_id)`; use deterministic ids.
- ~~`str.format` on tier overrides~~ — use `str.replace("{comment}", ...)` (braces elsewhere must stay safe).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_decision_comments.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.receive_response",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._response_event",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._persist_result",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._update_prompts",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager._build_user_decision_message",
    "sym:packages/ai-parrot/src/parrot/human/manager.py#HumanInteractionManager.startup",
    "sym:packages/ai-parrot/src/parrot/human/models.py#comment_requirement",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HitlCommentRequired",
    "sym:packages/ai-parrot/src/parrot/human/events.py#ResponseComment",
    "sym:packages/ai-parrot/src/parrot/human/journal.py#HitlEventJournal.get"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Refusal before journaling** (AC7): the strict check must sit between the `response_id` default
  (line 1834) and `receipt = self._response_event(` (line 1847). It needs `get_result(...) is None` so a
  late submission keeps today's `late` path, and must never fire for the escalate sentinel
  (`comment_requirement` returns `"none"` for a non-bool APPROVAL value).
- **Discard when not asked** (G1): if `comment_requirement(interaction, response.value) == "none"` the
  normalized comment is set to `None`. A default interaction must behave byte-for-byte as today — every
  existing HITL test must pass unchanged (AC1).
- **Write back** the normalized comment to `response.comment` so the submitting channel (Teams clicked
  card) can read the stored text after the callback returns.
- **Redelivery identity**: `_same_submission` compares `details`. Normalization is deterministic, so a
  redelivered identical submission still matches; do not add timestamps to details.
- **Pre-FEAT-996 channels**: pass `comment=` to `update_interaction` only when not None.
- **Amendment** never changes the decision, the persisted `InteractionResult` or consensus. Idempotent
  through the deterministic event id of `hitl.response.commented` (built by `_response_event_id`).
- Async-first, `self.logger`, no `print`. Comments are untrusted human text: never log them at INFO.

### References in Codebase
- `manager.py:763` `_append_ignored_response` — pattern for "build evidence via `_response_event`, check
  `journal.get(event_id)`, then append".
- `manager.py:2093` decided emit — pattern for `HitlTierEvent` + `_emit("hitl.tier.<x>", ...)`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the four imports — *why*: everything below uses them and they already exist (TASK-6266).
2. Add `_normalize_comment` / `_comment_details` next to `_response_event_id` — *why*: one place owns
   the normalization rules (AC5) and the evidence keys (AC6, AC8).
3. Extend `_response_event` (Literal + `comment_truncated` kwarg + details merge) and make
   `_append_ignored_response` forward the receipt's `comment_truncated` — *why*: every response event of
   one submission must carry the same comment evidence.
4. Insert normalization + strict refusal in `receive_response`; pass `comment_truncated` to the receipt —
   *why*: AC5/AC7; the refusal must precede any journal write.
5. Extend the decided emit and the notice call; extend `_build_user_decision_message` — *why*: AC9, AC10.
6. Extend `_persist_result` + `_update_prompts` — *why*: resolved cards show the decider's reason (AC19 via TASK-6460).
7. Add `attach_comment` and wire it in `startup()` — *why*: AC11, AC12 (Telegram soft amendment uses it).
8. Write the tests, run validation — *why*: AC26.

### `packages/ai-parrot/src/parrot/human/manager.py` (MODIFY) — imports
```python
# occurrences: 1 (verified: grep -c '    HitlTierEvent,' manager.py) — line 26
# AFTER — insert below `    HitlTierEvent,` inside `from .events import (`
    ResponseComment,
# occurrences: 1 (verified: grep -c '    TimeoutAction,' manager.py) — line 42
# AFTER — insert below `    TimeoutAction,` inside `from .models import (`
    COMMENT_MAX_LENGTH,
    HitlCommentRequired,
    comment_requirement,
```
**Why**: keep the existing grouped-import style; ruff does not sort here, keep names grouped.

### `manager.py` (MODIFY) — helpers
```python
# occurrences: 1 (verified: grep -c '    def _response_event_id(' manager.py) — line 551
# BEFORE — insert above the `@staticmethod` that decorates `def _response_event_id(`
    @staticmethod
    def _normalize_comment(raw: Any) -> tuple[Optional[str], bool]:
        """Return ``(comment, truncated)`` for a raw channel comment (FEAT-996).

        Non-str, empty or whitespace-only input gives ``(None, False)``; otherwise the stripped text,
        cut to ``COMMENT_MAX_LENGTH`` with ``truncated=True`` when cut.
        """
        # FILL IN: implement exactly the rule above — bounded by AC5 (1001 chars → 1000 + truncated)

    @staticmethod
    def _comment_details(
        interaction: HumanInteraction, response: HumanResponse, truncated: bool
    ) -> Dict[str, Any]:
        """Detail fragment for response evidence (keys allowlisted in events._ALLOWED_DETAIL_KEYS)."""
        details: Dict[str, Any] = {}
        if response.comment is not None:
            details["comment"] = response.comment
        elif comment_requirement(interaction, response.value) == "required":
            details["comment_missing"] = True
        if truncated:
            details["comment_truncated"] = True
        return details
```

### `manager.py` (MODIFY) — `_response_event`
```python
# occurrences: 1 (verified: grep -c '            "hitl.response.escalated",' manager.py) — line 572
# AFTER — insert below it in the event_name Literal:
            "hitl.response.commented",
# occurrences: 1 — `        attribution: str | None = None,` inside the _response_event signature (line ~579)
# FILL IN: disambiguate — `grep -c '        attribution: str | None = None,'` before editing; add after it:
        comment_truncated: bool = False,
# occurrences: 1 (verified: grep -c '                "response_type": response.response_type.value,' manager.py) — line 612
# AFTER the `**({"delivery_attribution": attribution} ...)` line that follows it, add:
                **self._comment_details(interaction, response, comment_truncated),
```
In `_append_ignored_response` (line 763) add to its `self._response_event(` call:
`comment_truncated=bool(receipt.details.get("comment_truncated")),` (the anchor
`attribution=receipt.details.get("delivery_attribution"),` occurs **2** times — lines 784 and 2014; edit
the one at line 784, inside `_append_ignored_response`).
**Why**: keyword-only private plumbing; `_comment_details` reads `response.comment`, already normalized.
For `hitl.response.commented` the caller (`attach_comment`) sets `response.comment` to the amended text.

### `manager.py` (MODIFY) — `receive_response`
```python
# occurrences: 1 (verified: grep -c '        if response.response_id is None:' manager.py) — line 1834
# BEFORE — insert above `        if response.response_id is None:`
        comment, comment_truncated = self._normalize_comment(response.comment)
        requirement = comment_requirement(interaction, response.value)
        if requirement == "none":
            comment, comment_truncated = None, False
        response.comment = comment
        if (
            interaction.comment_enforcement == "strict"
            and requirement == "required"
            and comment is None
            and await self.get_result(interaction.interaction_id) is None
        ):
            self.logger.info(
                "HITL %s: decision %r refused, a comment is required (strict)",
                interaction.interaction_id,
                response.value,
            )
            raise HitlCommentRequired(interaction.interaction_id, response.value)
```
Then in the `receipt = self._response_event(` call (line 1847) add `comment_truncated=comment_truncated,`.
Every later `_response_event(...)` call in `receive_response` that builds an accepted/rejected/escalated
event for this same `response` must also pass `comment_truncated=comment_truncated`
(# FILL IN: locate them — `grep -n "self._response_event(" manager.py` and edit only those inside
`receive_response`; bounded by AC6: every response event of the submission carries the same keys).

### `manager.py` (MODIFY) — decided emit + notice
```python
# occurrences: 1 (verified: grep -c '                        respondent=response.respondent,' manager.py) — line 2101
# AFTER — insert below it, inside HitlTierEvent(...) of the decided emit:
                        comment=response.comment,
                        comment_missing=self._comment_details(interaction, response, False).get("comment_missing", False),
                        comments=[
                            ResponseComment(
                                respondent=r.respondent,
                                value=r.value,
                                comment=r.comment,
                                comment_missing=comment_requirement(interaction, r.value) == "required" and r.comment is None,
                            )
                            for r in result.responses
                        ],
# occurrences: 1 (verified: grep -cF 'self._build_user_decision_message(interaction, approved)' manager.py) — line 2109
# REPLACE that call with:
#   self._build_user_decision_message(interaction, approved, comment=response.comment)
```

### `manager.py` (MODIFY) — `_build_user_decision_message`
```python
    def _build_user_decision_message(
        self, interaction: HumanInteraction, approved: Optional[bool], comment: Optional[str] = None
    ) -> str:
        """... (keep docstring) ... A tier override containing ``{comment}`` gets it substituted
        (``str.replace``, never ``str.format``); otherwise `` Motivo: <comment>`` is appended when
        ``interaction.notify_comment`` is set and a comment exists (FEAT-996)."""
        # keep lines 2919–2930 unchanged
        # occurrences: 1 — REPLACE `        return str(override) if override else default` (line 2931) with:
        if override and "{comment}" in str(override):
            return str(override).replace("{comment}", comment or "")
        message = str(override) if override else default
        if interaction.notify_comment and comment:
            message = f"{message} Motivo: {comment}"
        return message
```
**Why**: AC10. The `{comment}` override is substituted even when `notify_comment=False`? —
# FILL IN: decide and test: substitute with `comment or ""` regardless of `notify_comment` only if the
operator wrote the placeholder (explicit opt-in); bounded by AC10 (`test_notice_placeholder`).

### `manager.py` (MODIFY) — `_persist_result` + `_update_prompts`
```python
# _persist_result — occurrences: 1 (verified line 441)
# AFTER `                respondent = accepted.metadata.get("respondent_name") or accepted.respondent`
                comment = accepted.comment
#   declare `comment: Optional[str] = None` next to `decided_at: Optional[datetime] = None` (line 437)
# occurrences: 1 — AFTER `            "respondent": respondent,` (line 447) inside prompt_context:
            "comment": comment,
#   and pass `comment=comment,` to the `self._update_prompts(` call at lines 455–462.

# _update_prompts — signature (line 482): add `comment: Optional[str] = None,` after `decided_at`.
# The anchor `                    decided_at=decided_at,` occurs 2 times (lines 459 and 541): edit ONLY
# the one inside `await channel.update_interaction(` (line 541). Replace that call's kwargs tail with:
                    extra: Dict[str, Any] = {"comment": comment} if comment is not None else {}
#   (declare `extra` just before the `try:` that wraps the call) and call
#   `await channel.update_interaction(..., respondent=respondent, decided_at=decided_at, **extra)`
```
**Why**: AC19 / spec M2 — only the decider named in "Decided by" contributes a reason; consensus modes
show none. Older channel subclasses without `comment=` keep working.

### `manager.py` (MODIFY) — `attach_comment` + `startup`
```python
# startup — occurrences: 1 (verified line 1220)
# AFTER `            await channel.register_cancel_handler(self.cancel_pending)`
            await channel.register_comment_handler(self.attach_comment)

# attach_comment — insert as a new public method directly after receive_response ends
# (just before the `# User-initiated cancellation` banner, ~line 2112)
    async def attach_comment(self, interaction_id: str, respondent: str, response_id: str, comment: str) -> bool:
        """Attach a late comment to ``respondent``'s recorded decision (FEAT-996 G7).

        Evidence-only: never changes the decision, the persisted result or consensus.
        Returns False and writes nothing when the interaction or the decision receipt is missing,
        the normalized comment is empty, or the decision already carries a comment (in the receipt
        or a prior amendment).
        """
        interaction = await self._load_interaction(interaction_id)
        if interaction is None:
            return False
        text, truncated = self._normalize_comment(comment)
        if text is None:
            return False
        journal = await self.get_event_journal()
        probe = HumanResponse(
            interaction_id=interaction_id, respondent=respondent, response_id=response_id, value=None
        )
        # FILL IN: build `probe` so it validates — HumanResponse._check_value_shape requires a bool for
        #   APPROVAL: rebuild it from the receipt (response_type, value) after the lookup below instead
        #   of value=None; bounded by AC11 and models.py:705.
        receipt = await journal.get(self._response_event_id(probe, "hitl.response.received"))
        if receipt is None or receipt.details.get("comment"):
            return False
        if await journal.get(self._response_event_id(probe, "hitl.response.commented")) is not None:
            return False
        # FILL IN: build the amended HumanResponse (value=receipt.value, response_type from
        #   receipt.details["response_type"], comment=text, delivery_id=receipt.delivery_id), then
        #   event = self._response_event(interaction=..., response=amended, event_name="hitl.response.commented",
        #   tier_level=receipt.tier_level, channel=receipt.channel, recipient=receipt.recipient,
        #   causation_id=receipt.event_id, comment_truncated=truncated); await journal.append(event).
        # FILL IN: await self._emit("hitl.tier.commented", HitlTierEvent(kind="commented", ..., respondent=respondent,
        #   value=receipt.value, comment=text, comments=[ResponseComment(respondent=respondent, value=receipt.value,
        #   comment=text)]), interaction=interaction)
        # FILL IN: result = await self.get_result(interaction_id); when not None: re-sync prompts with
        #   state=self._prompt_state_for(interaction, result), respondent/decided_at from
        #   result.action_metadata["_prompt"] and comment=text **only if** that snapshot's respondent is this
        #   respondent's decision (FIRST_RESPONSE decider) — else no card change; and if interaction.notify_comment:
        #   self._spawn(self._notify_originator(interaction, f"Motivo: {text}")).
        return True
```
**Why**: AC11/AC12. Lookup uses the deterministic id `uuid5(interaction:respondent:response_id:topic)`, so
only the original respondent with the original `response_id` can amend, once.

### `packages/ai-parrot/tests/human/test_decision_comments.py` (CREATE)
```python
"""FEAT-996 M2 — manager comment flow."""
import pytest

from parrot.human.models import (
    HitlCommentRequired,
    HumanInteraction,
    HumanResponse,
    InteractionType,
)

# FILL IN: reuse the in-memory journal / redis fixtures from packages/ai-parrot/tests/human/conftest.py
#   (read it first) and the manager-construction pattern of test_tier_callbacks.py / test_user_notifications.py.
```

### FILL IN checklist
- [ ] `_normalize_comment` — strip/empty/non-str/1000-cut; AC5
- [ ] every `_response_event` call in `receive_response` passes `comment_truncated`; AC6
- [ ] `{comment}` override vs `notify_comment`; AC10
- [ ] `attach_comment` — probe/amended response construction, evidence, tier event, re-sync, notice; AC11
- [ ] tests for every spec §4 M2 row (list in Test Specification)

---

## Acceptance Criteria

- [ ] AC5 normalization (strip, empty → None, ≤1000 + `details.comment_truncated`).
- [ ] AC6 soft: missing required comment accepted, `details.comment_missing=true` on its response events.
- [ ] AC7 strict: `HitlCommentRequired` raised before any journal write; interaction stays pending; late
      submissions and the escalate sentinel never refused.
- [ ] AC8 response events carry `details.comment`; `reason` never used for human comments.
- [ ] AC9 decided `HitlTierEvent` carries `comment`/`comment_missing` of `response` and `comments` for every vote.
- [ ] AC10 notice ` Motivo: …` by default, omitted with `notify_comment=False`, `{comment}` substituted.
- [ ] AC11 `attach_comment` evidence + `commented` tier event; refusals write nothing; decision untouched.
- [ ] AC12 `startup()` wires `attach_comment` into every channel.
- [ ] AC1 every pre-existing HITL test still passes unchanged.
- [ ] `ruff check packages/ai-parrot/src/parrot/human/manager.py packages/ai-parrot/tests/human/test_decision_comments.py` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_decision_comments.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_callbacks.py -q`
- `pytest packages/ai-parrot/tests/human/test_prompt_updates.py -q`
- `pytest packages/ai-parrot/tests/human/test_user_notifications.py -q`
- `pytest packages/ai-parrot/tests/human/test_hitl_audit_events.py -q`

---

## Test Specification

Cover every spec §4 M2 row: `test_normalize_comment`, `test_soft_missing_comment_marked`,
`test_strict_missing_comment_refused_before_journal`, `test_strict_late_submission_not_refused`,
`test_escalate_sentinel_ignores_comment_requirement`, `test_response_events_carry_comment`,
`test_decided_event_comment_and_comments` (MAJORITY, 3 votes), `test_notice_appends_reason`,
`test_notice_opt_out`, `test_notice_placeholder`, `test_prompt_sync_passes_comment` (FIRST_RESPONSE →
`update_interaction(comment=...)`; MAJORITY → no `comment` kwarg), `test_attach_comment_success`,
`test_attach_comment_refusals` (unknown receipt / already commented / repeated amendment / empty),
`test_single_choice_option_requirement`, plus `test_comment_discarded_when_not_requested` (G1).

---

## Agent Instructions

Standard (see `sdd/templates/task.md` § Agent Instructions). Worktree slug `reject-reason-adaptive-card`,
`FEAT-996`. Prefix pytest with `PYTHONPATH=packages/ai-parrot/src`.

---

## Completion Note


- Task: TASK-6459
- Feature: reject-reason-adaptive-card
- Implementation SHA: 2c02ca5229f6ef6f935033cfdaf294052ef43a80
- Closed at (UTC): 2026-12-15T00:34:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 352s · Tokens: 3545129 in / 17068 out |
