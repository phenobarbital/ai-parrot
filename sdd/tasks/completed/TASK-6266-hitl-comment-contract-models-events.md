# TASK-6266: Comment contract — models, events and exports

**Feature**: FEAT-996 — Reason / comment on HITL approval decisions
**Spec**: `sdd/specs/reject-reason-adaptive-card.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

FEAT-996 lets a human attach a reason (comment) to a HITL decision. This task is spec §3 Module 1:
the typed contract every other module builds on. The comment is a field **next to** the decision,
never inside it (spec Decisions `comment-separate-from-decision`): `HumanResponse.value` keeps its
type (`bool` for APPROVAL, option key for SINGLE_CHOICE), so consensus, `value is True` routing and
`HumanResponse._check_value_shape` stay untouched.

Phase 1 of a two-phase decomposition (spec §8 Q4): this task, TASK-6267, TASK-6268, TASK-6269 and
TASK-6270 run now; the manager (M2), Teams (M5), Telegram (M6) and documentation (M9) tasks are
appended after FEAT-995 merges.

---

## Scope

**Ladder**: R7 · reuses `ChoiceOption` / `HumanInteraction` / `HumanResponse` (models.py:126/543/662), `HitlTierEvent` (events.py:159), `_ALLOWED_DETAIL_KEYS` (events.py:244) · est. 70 LOC

- Add the module-level aliases `CommentMode`, `OptionCommentMode`, `CommentEnforcement` and the
  constant `COMMENT_MAX_LENGTH = 1000` to `models.py`.
- Add `ChoiceOption.comment`, `HumanInteraction.comment_mode` / `comment_enforcement` /
  `notify_comment`, and `HumanResponse.comment`.
- Add the exception `HitlCommentRequired(ValueError)` and the pure helper
  `comment_requirement(interaction, value)` to `models.py`.
- Add `"commented"` to `TierEventKind`, the model `ResponseComment`, the `HitlTierEvent` fields
  `comment` / `comment_missing` / `comments`, the journal topic `hitl.response.commented`, and the
  detail keys `comment`, `comment_missing`, `comment_truncated` to `events.py`.
- Export `HitlCommentRequired`, `comment_requirement` and `ResponseComment` from `parrot.human`
  (lazy map, `TYPE_CHECKING` block and `__all__`).
- Add the `hitl.response.commented` row to the topic table of `wiki/integrations/hitl-audit.md`.
- Write `packages/ai-parrot/tests/human/test_comment_models.py`.

**NOT in scope**:
- Any behavior in `HumanInteractionManager` (normalization, strict refusal, evidence, `attach_comment`): phase 2, M2.
- `HumanChannel.update_interaction(comment=)` / `register_comment_handler`: TASK-6267.
- Tool, web, CLI, Teams, Telegram changes: other tasks.
- The rest of the `hitl-audit.md` documentation (detail keys prose, amendment section): phase 2, M9.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/human/models.py` | MODIFY | aliases, constant, 5 fields, `HitlCommentRequired`, `comment_requirement` |
| `packages/ai-parrot/src/parrot/human/events.py` | MODIFY | `TierEventKind` "commented", `ResponseComment`, 3 `HitlTierEvent` fields, topic, 3 detail keys |
| `packages/ai-parrot/src/parrot/human/__init__.py` | MODIFY | export the 3 new public names |
| `wiki/integrations/hitl-audit.md` | MODIFY | one topic-table row (the catalogue test requires it) |
| `packages/ai-parrot/tests/human/test_comment_models.py` | CREATE | unit tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `a0e824922a` (origin/dev).

### Verified Imports
```python
from parrot.human.models import ChoiceOption, HumanInteraction, HumanResponse, InteractionType  # models.py:126/543/662/64
from parrot.human.events import HitlTierEvent, HitlLifecycleEvent, HitlEventName                # events.py:159/301/188
import parrot.human as human                                                                    # __init__.py:_LAZY_EXPORTS line 24
# models.py:8  — from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple   (no Literal yet)
# models.py:12 — from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
# events.py:32 — from typing import Any, Awaitable, Callable, Dict, Literal, Optional       (no List yet)
# events.py:35 — from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/models.py
class ChoiceOption(BaseModel):                       # line 126
    key: str; label: str; description: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)   # line 132 (same text also at line 693)
class HumanInteraction(BaseModel):                   # line 543
    interaction_type: InteractionType = InteractionType.FREE_TEXT
    options: Optional[List[ChoiceOption]] = None     # line 560
class HumanResponse(BaseModel):                      # line 662 — model_config = ConfigDict(extra="forbid")
    value: Any                                       # line 687
    # _check_value_shape: APPROVAL must be bool       # line 705
class InteractionResult(BaseModel):                  # line 714

# packages/ai-parrot/src/parrot/human/events.py
# module docstring line 22–23: - ``"hitl.tier.decided"`` …; - ``"hitl.interaction.cancelled"`` — ``HitlTierEvent`` (``kind`` ``cancelled``)
TierEventKind = Literal["entered", ..., "cancelled"]  # line 145; "cancelled", at line 155
class HitlTierEvent(BaseModel):                       # line 159
    question: Optional[str] = None                    # line 179
    action_metadata: Dict[str, Any] = Field(default_factory=dict)   # line 180 (same text also at line 105)
    timestamp: datetime = Field(default_factory=_utcnow)
HitlEventName = Literal[...]                          # line 188 — "hitl.response.escalated", line 199; "hitl.tier.advanced", line 200
_ALLOWED_DETAIL_KEYS = {                              # line 244 — "action_kind", line 245
class HitlLifecycleEvent(BaseModel):                  # line 301 — rejects detail keys outside _ALLOWED_DETAIL_KEYS

# packages/ai-parrot/src/parrot/human/__init__.py
_LAZY_EXPORTS: dict[str, str] = {                     # line 24
    "HumanResponse": ".models",                       # line 33
    "HitlTierEvent": ".events",                       # line 47
# TYPE_CHECKING block:
    from .models import EscalationActionType, EscalationPolicy, EscalationTier   # line 101
    from .events import HitlTierEvent, TierCallback                              # line 102
__all__ = [ ...  "HitlTierEvent",                     # line 163

# wiki/integrations/hitl-audit.md — topic table, line 424:
# | `hitl.response.escalated` | Escalate sentinel or detected escalation intent | `value` |

# packages/ai-parrot/tests/human/test_hitl_bootstrap.py:49
def test_hitl_audit_documentation_contract() -> None:   # requires every HitlEventName topic as "| `<topic>` |" in hitl-audit.md
# packages/ai-parrot/tests/human/test_hitl_audit_events.py:17
def _event(**overrides: object) -> HitlLifecycleEvent:   # pattern for building a valid lifecycle event in tests
```

### Does NOT Exist
- ~~`HumanInteraction.comment_mode` / `comment_enforcement` / `notify_comment`~~, ~~`HumanResponse.comment`~~, ~~`ChoiceOption.comment`~~ — this task adds them
- ~~`HitlCommentRequired`~~, ~~`comment_requirement`~~, ~~`COMMENT_MAX_LENGTH`~~, ~~`CommentMode`~~, ~~`OptionCommentMode`~~, ~~`CommentEnforcement`~~ — this task adds them
- ~~`ResponseComment`~~, ~~`HitlTierEvent.comment` / `.comment_missing` / `.comments`~~, ~~`TierEventKind` "commented"~~, ~~topic `hitl.response.commented`~~ — this task adds them
- ~~`ESCALATE_OPTION_KEY` in `models.py`~~ — it lives in `channels/base.py:17`; `models.py` must NOT import it (import cycle). `comment_requirement` excludes the sentinel by type (APPROVAL needs a bool) and by key mismatch (SINGLE_CHOICE).
- ~~a `"hitl.tier.commented"` journal topic~~ — that string is a manager *emit* name (phase 2), documented in the events.py module docstring only; it is NOT a `HitlEventName` value.
- ~~reusing the `reason` detail key for human comments~~ — `reason` stays for machine causes (spec Decisions `comment-journal-key`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/human/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/human/events.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/human/__init__.py", "action": "MODIFY"},
    {"path": "wiki/integrations/hitl-audit.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/human/test_comment_models.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/human/models.py#ChoiceOption",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanInteraction",
    "sym:packages/ai-parrot/src/parrot/human/models.py#HumanResponse",
    "sym:packages/ai-parrot/src/parrot/human/models.py#InteractionResult",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlTierEvent",
    "sym:packages/ai-parrot/src/parrot/human/events.py#HitlLifecycleEvent"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Every new field has a default that reproduces today's behavior (spec AC1): `comment_mode="none"`,
  `comment_enforcement="soft"`, `notify_comment=True`, `comment=None` / `"none"`.
- `HumanResponse` keeps `model_config = ConfigDict(extra="forbid")` (AC3).
- Literal aliases live at module level, the way `TierEventKind` / `HitlEventName` are declared
  (spec §7 Patterns to Follow).
- `models.py` uses `from __future__ import annotations`; pydantic still resolves the module-level
  aliases, so declare them **above** `class ChoiceOption` (the first model that uses one).
- Tests import from the worktree: `PYTHONPATH=packages/ai-parrot/src pytest …` (the shared venv is
  editable-installed against the main checkout).

### References in Codebase
- `packages/ai-parrot/src/parrot/human/events.py:145` — `TierEventKind` alias pattern.
- `packages/ai-parrot/tests/human/test_hitl_audit_events.py:17` — `_event()` helper pattern for a valid `HitlLifecycleEvent`.
- `packages/ai-parrot/tests/human/test_hitl_bootstrap.py:405-490` — export-map assertions (subset checks; adding names is safe).

---

## Implementation Blueprint

### Steps (in order)
1. Add `Literal` to the `typing` import of `models.py` — *why*: the new aliases are `Literal` types.
2. Insert the aliases and `COMMENT_MAX_LENGTH` above `class ChoiceOption` — *why*: `ChoiceOption` is the first model to use `OptionCommentMode`.
3. Add the fields to `ChoiceOption`, `HumanInteraction`, `HumanResponse` — *why*: spec §2 Data Models.
4. Insert `HitlCommentRequired` and `comment_requirement` above `class InteractionResult` — *why*: they need `HumanInteraction` and `InteractionType`, both defined above that line.
5. Edit `events.py` (import, docstring, kind, model, fields, topic, keys) — *why*: spec §3 M1 skeleton.
6. Export the three names from `parrot/human/__init__.py` in all three places — *why*: the lazy map serves runtime access, the `TYPE_CHECKING` block serves type checkers, and `__all__` serves `from parrot.human import *`.
7. Add the `hitl.response.commented` row to `hitl-audit.md` — *why*: `test_hitl_audit_documentation_contract` fails for any topic missing from that table.
8. Write the tests, run the Validation Commands, `ruff check` the touched Python files.

### `packages/ai-parrot/src/parrot/human/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple' models.py)
# REPLACE line 8 (verified: models.py:8) with:
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Tuple
```
```python
# occurrences: 1 (verified: grep -c 'class ChoiceOption(BaseModel):' models.py)
# BEFORE — insert above `class ChoiceOption(BaseModel):` (verified: models.py:126), keeping two blank lines around
CommentMode = Literal["none", "optional", "required_on_reject", "required"]
"""How an APPROVAL interaction asks for a comment with the decision (FEAT-996)."""

OptionCommentMode = Literal["none", "optional", "required"]
"""Comment requirement of one decision, or of one SINGLE_CHOICE option (FEAT-996)."""

CommentEnforcement = Literal["soft", "strict"]
"""soft: accept a decision whose required comment is missing and mark it; strict: refuse it (FEAT-996)."""

COMMENT_MAX_LENGTH: int = 1000
"""Longest comment the manager keeps; longer text is cut and flagged ``comment_truncated``."""
```
```python
# occurrences: 2 for the metadata line (models.py:132 and :693) — disambiguate by context:
# AFTER — inside class ChoiceOption, insert below its `    metadata: Dict[str, Any] = Field(default_factory=dict)`
#         (the one at models.py:132, directly under `    description: Optional[str] = None`)
    comment: OptionCommentMode = "none"
    """Whether choosing this option allows ('optional') or demands ('required') a comment (SINGLE_CHOICE)."""
```
```python
# occurrences: 1 (verified: grep -c '    options: Optional\[List\[ChoiceOption\]\] = None' models.py)
# AFTER — insert below `    options: Optional[List[ChoiceOption]] = None` (verified: models.py:560)
    comment_mode: CommentMode = "none"
    """Ask for a comment with the decision. APPROVAL only; ignored for every other interaction type."""
    comment_enforcement: CommentEnforcement = "soft"
    """soft: accept a missing required comment and mark it; strict: refuse it (HitlCommentRequired)."""
    notify_comment: bool = True
    """Include the deciding comment in the originator notice."""
```
```python
# occurrences: 1 (verified: grep -c '    value: Any' models.py)
# AFTER — insert below `    value: Any` (verified: models.py:687), before `timestamp`
    comment: Optional[str] = None
    """Rationale captured with the decision. Channels pass the raw text; the manager normalizes it."""
```
```python
# occurrences: 1 (verified: grep -c 'class InteractionResult(BaseModel):' models.py)
# BEFORE — insert above `class InteractionResult(BaseModel):` (verified: models.py:714)
class HitlCommentRequired(ValueError):
    """A decision that requires a comment arrived without one, under ``comment_enforcement="strict"``.

    Raised by ``HumanInteractionManager.receive_response`` before anything is journaled, so the prompt
    stays live: Teams replies asking for the reason, the web endpoint answers 422, the CLI re-prompts.
    """

    def __init__(self, interaction_id: str, decision: Any) -> None:
        """Record which interaction and which decision were refused.

        Args:
            interaction_id: Interaction whose decision was refused.
            decision: The refused decision value (bool for APPROVAL, option key for SINGLE_CHOICE).
        """
        super().__init__(f"interaction {interaction_id}: a comment is required for decision {decision!r}")
        self.interaction_id = interaction_id
        self.decision = decision


def comment_requirement(interaction: HumanInteraction, value: Any) -> OptionCommentMode:
    """Return the comment requirement of one decision.

    APPROVAL (the value must be a bool, so the escalate sentinel string yields ``"none"``):
    ``none`` → ``"none"``; ``optional`` → ``"optional"``; ``required`` → ``"required"``;
    ``required_on_reject`` → ``"required"`` when ``value is False``, else ``"optional"``.
    SINGLE_CHOICE: the ``comment`` of the option whose ``key == value``; ``"none"`` when no option matches.
    Every other interaction type: ``"none"``.

    Args:
        interaction: The interaction the decision belongs to.
        value: The decision value as delivered in ``HumanResponse.value``.

    Returns:
        ``"none"``, ``"optional"`` or ``"required"``.
    """
    if interaction.interaction_type == InteractionType.APPROVAL:
        if not isinstance(value, bool):
            return "none"
        if interaction.comment_mode == "required_on_reject":
            return "required" if value is False else "optional"
        return interaction.comment_mode
    if interaction.interaction_type == InteractionType.SINGLE_CHOICE:
        for option in interaction.options or []:
            if option.key == value:
                return option.comment
        return "none"
    return "none"
```
**Why this shape**: the aliases and fields are the spec §2 Data Models verbatim. The helper is the
single place that turns a mode plus a decision into a requirement; the manager (phase 2), the CLI
(TASK-6270) and Telegram (phase 2) all call it, so its truth table must match the docstring exactly
(AC4). It reads no `ESCALATE_OPTION_KEY` (import cycle): the bool check already excludes the sentinel.

### `packages/ai-parrot/src/parrot/human/events.py` (MODIFY)
```python
# occurrences: 1 — REPLACE line 32 (verified: events.py:32) with:
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional
```
```python
# occurrences: 1 — AFTER the module-docstring line (verified: events.py:23)
#   - ``"hitl.interaction.cancelled"`` — ``HitlTierEvent`` (``kind`` ``cancelled``)
- ``"hitl.tier.commented"`` — ``HitlTierEvent`` (``kind`` ``commented``): a comment attached after the decision
```
```python
# occurrences: 1 — AFTER `    "cancelled",` (verified: events.py:155), still inside TierEventKind
    "commented",
```
```python
# occurrences: 1 — BEFORE `class HitlTierEvent(BaseModel):` (verified: events.py:159)
class ResponseComment(BaseModel):
    """One vote's comment, as delivered in :attr:`HitlTierEvent.comments` (FEAT-996)."""

    respondent: str
    value: Any
    comment: Optional[str] = None
    comment_missing: bool = False
```
```python
# occurrences: 2 for the action_metadata line (events.py:105 and :180) — disambiguate by context:
# AFTER — inside class HitlTierEvent, below
#     question: Optional[str] = None                                  (events.py:179)
#     action_metadata: Dict[str, Any] = Field(default_factory=dict)   (events.py:180)
    comment: Optional[str] = None
    """approved/rejected: the comment of the response this event reports as ``respondent`` (the decider);
    commented: the amended comment."""
    comment_missing: bool = False
    """True when the decision required a comment and none was given (soft enforcement)."""
    comments: List[ResponseComment] = Field(default_factory=list)
    """approved/rejected: every accumulated vote; commented: the amended vote only."""
```
```python
# occurrences: 1 — BEFORE `    "hitl.tier.advanced",` (verified: events.py:200), i.e. right after
#   `    "hitl.response.escalated",` at line 199 (that text occurs twice: 199 and 242 — do not anchor on it)
    "hitl.response.commented",
```
```python
# occurrences: 1 — AFTER `    "action_kind",` (verified: events.py:245), the first entry of `_ALLOWED_DETAIL_KEYS = {` (line 244)
    "comment",
    "comment_missing",
    "comment_truncated",
```
**Why**: spec §3 M1 skeleton. `ResponseComment` is defined before `HitlTierEvent` because the field
annotation names it. The topic sits next to the other response topics. FILL IN: also add one sentence
to the `HitlTierEvent` class docstring naming `comment` / `comment_missing` / `comments` — bounded by
the field docstrings above.

### `packages/ai-parrot/src/parrot/human/__init__.py` (MODIFY)
```python
# occurrences: 1 — AFTER `    "HumanResponse": ".models",` (verified: __init__.py:33)
    "HitlCommentRequired": ".models",
    "comment_requirement": ".models",
```
```python
# occurrences: 1 — AFTER `    "HitlTierEvent": ".events",` (verified: __init__.py:47)
    "ResponseComment": ".events",
```
```python
# occurrences: 1 — AFTER `    from .events import HitlTierEvent, TierCallback` (verified: __init__.py:102), inside `if TYPE_CHECKING:`
    from .events import ResponseComment
    from .models import HitlCommentRequired, comment_requirement
```
```python
# occurrences: 1 — AFTER `    "HitlTierEvent",` (verified: __init__.py:163), inside __all__
    "ResponseComment",
    "HitlCommentRequired",
    "comment_requirement",
```

### `wiki/integrations/hitl-audit.md` (MODIFY)
```markdown
<!-- occurrences: 1 — AFTER the row (verified: hitl-audit.md:424)
| `hitl.response.escalated` | Escalate sentinel or detected escalation intent | `value` | -->
| `hitl.response.commented` | a comment attached to an already-recorded decision (FEAT-996 amendment); `details.comment`, `causation_id` = the decision receipt | |
```
**Why**: the catalogue test checks every `HitlEventName` topic against this table. Only this row
belongs to this task; the prose for the new detail keys is phase-2 documentation.

### `packages/ai-parrot/tests/human/test_comment_models.py` (CREATE)
```python
"""FEAT-996 comment contract: models, requirement helper, events and exports."""
from __future__ import annotations

from typing import get_args

import pytest
from pydantic import ValidationError

import parrot.human as human
from parrot.human.events import HitlEventName, HitlLifecycleEvent, HitlTierEvent, ResponseComment
from parrot.human.models import (
    COMMENT_MAX_LENGTH,
    ChoiceOption,
    HitlCommentRequired,
    HumanInteraction,
    HumanResponse,
    InteractionType,
    comment_requirement,
)


def _approval(mode: str = "none") -> HumanInteraction:
    return HumanInteraction(question="Approve?", interaction_type=InteractionType.APPROVAL, comment_mode=mode)


def test_comment_fields_default_none() -> None:
    """New fields default to none/soft/True/None; HumanResponse still rejects unknown keys."""
    # FILL IN: assert the defaults of HumanInteraction, ChoiceOption, HumanResponse;
    #          HumanResponse(..., unknown_key=1) raises ValidationError; APPROVAL value "yes" still raises — AC2/AC3


def test_invalid_comment_values_rejected() -> None:
    """comment_mode / comment_enforcement / ChoiceOption.comment reject values outside their Literal."""
    # FILL IN: ValidationError for comment_mode="maybe", comment_enforcement="hard", ChoiceOption(comment="always") — AC2


@pytest.mark.parametrize(
    ("mode", "value", "expected"),
    [
        ("none", True, "none"),
        ("none", False, "none"),
        ("optional", True, "optional"),
        ("optional", False, "optional"),
        ("required", True, "required"),
        ("required", False, "required"),
        ("required_on_reject", True, "optional"),
        ("required_on_reject", False, "required"),
        ("required", "__escalate__", "none"),
        ("required_on_reject", "__escalate__", "none"),
    ],
)
def test_comment_requirement_matrix(mode: str, value: object, expected: str) -> None:
    """APPROVAL truth table, including the escalate sentinel (a str, never a bool)."""
    assert comment_requirement(_approval(mode), value) == expected


def test_comment_requirement_single_choice_and_other_types() -> None:
    """SINGLE_CHOICE uses the chosen option; unmatched keys and other types give 'none'."""
    # FILL IN: options ok(none) / issues(required) / maybe(optional); unknown key → "none";
    #          FREE_TEXT with comment_mode="required" → "none" — AC4


def test_hitl_comment_required_carries_context() -> None:
    """HitlCommentRequired is a ValueError carrying interaction_id and decision."""
    # FILL IN: isinstance ValueError; attributes set; str() mentions the interaction id


def test_allowed_detail_keys_include_comment() -> None:
    """A lifecycle event with details.comment / comment_missing / comment_truncated validates; the topic exists."""
    assert "hitl.response.commented" in get_args(HitlEventName)
    # FILL IN: build a valid HitlLifecycleEvent (pattern: tests/human/test_hitl_audit_events.py::_event) with
    #          event_name="hitl.response.received", value=False and
    #          details={"response_type": "approval", "comment": "x", "comment_missing": False, "comment_truncated": True};
    #          also one with event_name="hitl.response.commented" — AC8


def test_tier_event_comment_fields() -> None:
    """HitlTierEvent(kind='commented') validates; comment fields default empty."""
    # FILL IN: defaults (None / False / []); kind="commented" with comments=[ResponseComment(...)] validates


def test_comment_exports() -> None:
    """parrot.human exports the new public names."""
    for name in ("HitlCommentRequired", "comment_requirement", "ResponseComment"):
        assert name in human.__all__
        assert getattr(human, name) is not None
    assert COMMENT_MAX_LENGTH == 1000
```

### FILL IN checklist
- [ ] `events.py::HitlTierEvent` docstring — one sentence on the comment fields
- [ ] `test_comment_models.py` — every `# FILL IN` test body; bounded by AC2, AC3, AC4, AC8

---

## Acceptance Criteria

- [ ] Spec AC2: `HumanInteraction` accepts `comment_mode` ∈ {none, optional, required_on_reject, required},
      `comment_enforcement` ∈ {soft, strict}, `notify_comment: bool`; `ChoiceOption.comment` ∈ {none,
      optional, required}; other values fail validation.
- [ ] Spec AC3: `HumanResponse.comment` exists; `extra="forbid"` and the APPROVAL bool check remain.
- [ ] Spec AC4: `comment_requirement` follows the truth table in its docstring.
- [ ] Spec AC8 (contract part): the detail keys `comment`, `comment_missing`, `comment_truncated` and
      the topic `hitl.response.commented` validate on `HitlLifecycleEvent`.
- [ ] `from parrot.human import HitlCommentRequired, comment_requirement, ResponseComment` works.
- [ ] Existing suites pass unchanged (AC1): `test_tier_events.py`, `test_hitl_audit_events.py`, `test_hitl_bootstrap.py`.
- [ ] `ruff check` clean on the three touched Python files and the new test file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/human/test_comment_models.py -q`
- `pytest packages/ai-parrot/tests/human/test_tier_events.py -q`
- `pytest packages/ai-parrot/tests/human/test_hitl_audit_events.py -q`
- `pytest packages/ai-parrot/tests/human/test_hitl_bootstrap.py -q`

---

## Test Specification

See the `test_comment_models.py` block in the Implementation Blueprint: it is the scaffold. Every
test named in spec §4 for M1 (`test_comment_fields_default_none`, `test_comment_requirement_matrix`,
`test_allowed_detail_keys_include_comment`, `test_tier_event_comment_fields`) is present.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug reject-reason-adaptive-card --feature-id FEAT-996`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** — re-run `grep -c` for every anchor before editing
5. **Update status** in `sdd/tasks/index/reject-reason-adaptive-card.json` → `"in-progress"`
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6266 reject-reason-adaptive-card verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6266
- Feature: reject-reason-adaptive-card
- Implementation SHA: c0fd07121c0ff2984d9126ce769bdf1883f50a35
- Closed at (UTC): 2026-12-09T12:45:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (a1,a2 kimi-k3 failed/timeout; a3 gpt-5.6-sol merged) · Duration: 442s (a3) · Tokens: n/a |
