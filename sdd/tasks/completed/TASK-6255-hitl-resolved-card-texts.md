# TASK-6255: Resolved Adaptive Cards and configurable English texts

**Feature**: FEAT-993 — Update Sent HITL Adaptive Cards in Teams
**Spec**: `sdd/specs/hitl-update-adaptive-cards.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6252
**Assigned-to**: unassigned

---

## Context

Implement spec §3 Module 4 for FEAT-993. A single renderer text table makes every Teams-facing label configurable while preserving existing card payloads and using the established shared card builder.

---

## Scope

**Ladder**: R7 · reuses `CardSpec` / `RawElementsSection` / `TextBlock` / `render_card` as used by `render_disabled` — verified: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:143`. Does NOT Exist `render_resolved`, any text table or locale mechanism (query: `grep -rnE 'render_resolved\|DEFAULT_TEXTS\|gettext\|i18n' packages/ai-parrot-integrations/src/parrot`) · serves G1, G4, G6, AC 1, 8 · new code 1 constant, 2 methods, literals replaced by lookups · est. ~90 LOC

Replace labels at the spec's sites: disabled, submit (including _submit_action's default), free_text_placeholder, approve, reject, confirm, confirm_selection, submit_form, vote, and escalate. Keep the core escalate_option label untouched. Assert all InteractionType renderings, optional-field omission, timezone conversion, configured reply texts, and unknown-key semantics. Reuse shared card builders rather than hand-building a competing schema.

### Binding module requirements (spec §3)

- **Path**: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
- **Responsibility**: the card shown after a prompt is closed, and one table of user-facing texts with
  English defaults.
- **Depends on**: Module 1 (`PromptState`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py  (modifies)
  DEFAULT_TEXTS: Dict[str, str]
  """English defaults. Keys:
  state_approved, state_rejected, state_completed, state_recorded, state_escalated, state_expired,
  state_cancelled   — headline of the resolved card, one per PromptState value;
  decided_by        — "{respondent}" placeholder; decided_at — "{when}" placeholder;
  disabled          — render_disabled line, "{reason}" placeholder;
  reply_recorded, reply_not_recorded — text replies of the channel;
  submit, approve, reject, confirm, confirm_selection, submit_form, vote, escalate,
  free_text_placeholder — labels of the live card.
  """

  class TeamsCardRenderer:  # verified: hitl_cards.py:83
      def __init__(self, render_reject_button: bool = True, texts: Optional[Dict[str, str]] = None) -> None:  # verified: hitl_cards.py:96
          """``texts`` overrides entries of DEFAULT_TEXTS; unknown keys are ignored."""

      def text(self, key: str) -> str:
          """Return the configured text for ``key``; raises KeyError for a key not in DEFAULT_TEXTS."""

      def render_resolved(
          self,
          interaction_id: str,
          state: PromptState,
          *,
          question: Optional[str] = None,
          respondent: Optional[str] = None,
          decided_at: Optional[datetime] = None,
      ) -> Dict[str, Any]:
          """Render the card for a closed prompt: no actions (``card["actions"] == []``).

          Body, in order: the question (when given, same header style as the live card), the state
          headline, "decided by" (when ``respondent`` is given), the time (when ``decided_at`` is
          given, UTC), and the interaction id in small subtle text.
          """
  ```
  Every Spanish literal of the file is replaced by a `self.text(...)` lookup: `hitl_cards.py:167`
  (`disabled`), `:230` and `:293` (`submit`), `:284` (`free_text_placeholder`), `:317` (`approve`), `:327`
  (`reject`), `:365` (`confirm`), `:397` (`confirm_selection`), `:440` (`submit_form`), `:518` (`vote`). The
  escalate button title at `:129` uses `self.text("escalate")` instead of `escalate.label`.
  `render_disabled` keeps its signature.

**NOT in scope**: other modules' production changes, new dependencies, retry infrastructure, event-bus redesign, Action.Execute, locale frameworks or changes to server-side authorization/consensus.

**Parallelism**: Consumes PromptState from TASK-6252 in render_resolved; owns only hitl_cards.py and its existing renderer tests, independent of manager and storage changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | Module 4 deliverable |
| `packages/ai-parrot-integrations/tests/test_hitl_cards.py` | MODIFY | Focused regression coverage |

---

## Codebase Contract (Anti-Hallucination)

Verified against `ca6be54e2284836cc9039aa370f5a6cc9a4790a4` on dev. Dependency-created symbols are explicitly marked below; recheck after dependencies land.

### Verified Imports

```python
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import pytest
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer
from parrot.outputs.cards import CardSpec, RawElementsSection, TextBlock, render as render_card
# PromptState is created by TASK-6252; add it to the existing parrot.human.models import.
from parrot.human.models import PromptState  # supplied by TASK-6252
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml; Pydantic in core; Bot Framework is provided by the existing integrations msteams dependencies. Repository import evidence is in the signatures below and the existing import blocks of each target.

### Existing Signatures to Use

```python
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:83
class TeamsCardRenderer():
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:96
def __init__(self, render_reject_button: bool=True) -> None:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:101
def render(self, interaction: HumanInteraction, render_reject_button: Optional[bool]=None) -> Dict[str, Any]:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:143
def render_disabled(self, interaction_id: str, reason: str='expired') -> Dict[str, Any]:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:211
def _header_block(self, question: str) -> TextBlock:
# packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:226
def _submit_action(self, interaction_id: str, delivery_id: Optional[str], title: str='Enviar', extra_data: Optional[Dict[str, Any]]=None) -> ActionSubmit:
```

```python
# packages/ai-parrot-integrations/tests/test_hitl_cards.py:27
def renderer() -> TeamsCardRenderer:
# packages/ai-parrot-integrations/tests/test_hitl_cards.py:32
def _make_interaction(itype: InteractionType, interaction_id: str='test-id-001', question: str='¿Apruebas esto?', options: list | None=None, form_schema: dict | None=None, policy: str | None=None) -> HumanInteraction:
# packages/ai-parrot-integrations/tests/test_hitl_cards.py:233
def test_disabled_card_variant(renderer: TeamsCardRenderer) -> None:
```

### Does NOT Exist

- DEFAULT_TEXTS, TeamsCardRenderer.text and render_resolved are new.
- HitlCardRenderer is not a class in this module; use TeamsCardRenderer.
- No locale/gettext framework exists in HITL, and this feature adds none.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/tests/test_hitl_cards.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer.__init__",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer.render",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer.render_disabled",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer._header_block",
    "sym:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py#TeamsCardRenderer._submit_action",
    "sym:packages/ai-parrot-integrations/tests/test_hitl_cards.py#renderer",
    "sym:packages/ai-parrot-integrations/tests/test_hitl_cards.py#_make_interaction",
    "sym:packages/ai-parrot-integrations/tests/test_hitl_cards.py#test_disabled_card_variant"
  ]
}
```

---

## Implementation Notes

Keep changes limited to declared files. Use typed functions and Google-style docstrings; preserve existing import conventions. Use the shared activated venv and prefix worktree tests with PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src. Do not uv sync in a worktree. Store validation output under artifacts/logs/FEAT-993/. No source implementation is part of this planning run.

No Delegation Contract is signed: the blueprints retain bounded test/behavior or documentation decisions and therefore use the normal implementation route.

---

## Implementation Blueprint

These are scoped edit fragments, not replacement files unless marked CREATE. Complete every FILL IN before finalizing implementation.

### Steps (in order)

1. Recheck the listed anchors and dependency contracts — source freshness protects against unrelated changes.
2. Apply the mechanical signatures, imports and wiring below — the spec fixes their public contract.
3. Complete the bounded behaviors and test cases from Scope — tests must exercise the stated outcomes.
4. Run this task's Validation Commands and changed-file lint — verify the contract without widening scope.

### `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``    def __init__(self, render_reject_button: bool = True) -> None:``; occurrences: 1; `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:96`.
- Anchor: ``    def render_disabled(``; occurrences: 1; `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:143`.

```python
# Anchor: '    def __init__(self, render_reject_button: bool = True) -> None:'; occurrences: 1; verified: packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:96
# Anchor: '    def render_disabled('; occurrences: 1; verified: packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:143
# Add datetime/timezone and PromptState to imports; retain the shared card builder.
from datetime import datetime, timezone

DEFAULT_TEXTS: Dict[str, str] = {
    "state_approved": "Approved", "state_rejected": "Rejected",
    "state_completed": "Completed", "state_recorded": "Vote recorded",
    "state_escalated": "Escalated", "state_expired": "Expired",
    "state_cancelled": "Cancelled", "decided_by": "Decided by {respondent}",
    "decided_at": "Decided at {when}", "disabled": "This request is no longer active ({reason}).",
    "reply_recorded": "Response recorded.", "reply_not_recorded": "Response not recorded.",
    "submit": "Submit", "approve": "Approve", "reject": "Reject", "confirm": "Confirm",
    "confirm_selection": "Confirm selection", "submit_form": "Submit form", "vote": "Vote",
    "escalate": "Escalate", "free_text_placeholder": "Enter your response",
}

# INSIDE TeamsCardRenderer, replace constructor and add the two public methods.
def __init__(self, render_reject_button: bool = True, texts: Optional[Dict[str, str]] = None) -> None:
    """Initialize isolated English defaults with overrides for known keys only."""
    self._render_reject_button = render_reject_button
    self._texts = {**DEFAULT_TEXTS, **{k: v for k, v in (texts or {}).items() if k in DEFAULT_TEXTS}}

def text(self, key: str) -> str:
    """Return a configured text, raising KeyError for unknown keys."""
    return self._texts[key]

def render_resolved(
    self, interaction_id: str, state: PromptState, *, question: Optional[str] = None,
    respondent: Optional[str] = None, decided_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Render question, state, optional decider/time and subtle id without actions."""
    # FILL IN: use _header_block, TextBlock, RawElementsSection, CardSpec/render_card;
    # preserve required body order; format aware timestamps in UTC; actions MUST equal [].

# FILL IN: replace all listed Spanish labels with text(key), including escalate.
# _submit_action's implicit title must resolve self.text("submit") at call time.
# Keep render_disabled(interaction_id, reason="expired") signature unchanged;
# use text("disabled").format(reason=reason), preserve the subtle id and actions=[].
```

**Why**: A single renderer text table makes every Teams-facing label configurable while preserving existing card payloads and using the established shared card builder.

### `packages/ai-parrot-integrations/tests/test_hitl_cards.py` (MODIFY)

Verified attachment points (fixed-string `grep -F -c`):

- Anchor: ``def test_disabled_card_variant``; occurrences: 1; `packages/ai-parrot-integrations/tests/test_hitl_cards.py:233`.

```python
# Anchor: 'def test_disabled_card_variant'; occurrences: 1; verified: packages/ai-parrot-integrations/tests/test_hitl_cards.py:233
from parrot.human.models import PromptState

# Append tests beside the verified anchor; retain the existing regression suite.
def test_render_resolved_has_no_actions() -> None:
    """every `PromptState` renders with `actions == []` and its headline."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

def test_render_resolved_shows_question_respondent_time() -> None:
    """optional parts appear only when given."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.

def test_default_texts_are_english_and_overridable() -> None:
    """live card labels are English; a `texts` override replaces one label; an unknown key raises KeyError."""
    # FILL IN: arrange existing helpers, exercise the behavior, assert the stated outcome.
```

**Why**: A single renderer text table makes every Teams-facing label configurable while preserving existing card payloads and using the established shared card builder. Reuse the fixtures and helpers listed in the contract; assert outcomes rather than copying the implementation.

### FILL IN checklist

- [ ] `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.
- [ ] `packages/ai-parrot-integrations/tests/test_hitl_cards.py` — finish the bounded edits/scenarios in the block and Scope; satisfy the criteria below.

---

## Acceptance Criteria

- [ ] Each of the seven states renders actions == [] and its configured headline.
- [ ] Optional question, respondent and UTC time appear in the specified order; id stays small/subtle.
- [ ] Every live-card label and disabled-card text uses English defaults or configured overrides.
- [ ] Unknown override keys are ignored; text(unknown) raises KeyError; instances do not mutate global defaults.
- [ ] render_disabled keeps its public signature and all Action.Submit payload correlation remains unchanged.
- [ ] All task validation commands pass; ruff check passes on changed Python files; no unfinished placeholders remain.

---

## Validation Commands

- `pytest packages/ai-parrot-integrations/tests/test_hitl_cards.py -q`

---

## Test Specification

Use the per-file test blueprints and scope cases above. Keep existing regressions, add negative/failure cases for the new contract, and use deterministic async doubles without external services. The feature-wide Validation Contract is cached once in the task index, not duplicated in each task.

---

## Agent Instructions

1. Use `$sdd-start TASK-6255` to provision the feature worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/hitl-update-adaptive-cards.json`.
3. Verify the Codebase Contract, implement only declared files, and run task validation.
4. Commit scoped implementation and use `parrot sdd task finalize` with real TaskCompletionEvidence and the implementation HEAD. It owns the Completion Note and active-to-completed move; do not move task files or fabricate completion evidence.

## Completion Note


- Task: TASK-6255
- Feature: hitl-update-adaptive-cards
- Implementation SHA: ca196f57146f5ed66d889e41dd14a3cac346016b
- Closed at (UTC): 2026-12-08T19:43:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 385.3s · Tokens: n/a |
