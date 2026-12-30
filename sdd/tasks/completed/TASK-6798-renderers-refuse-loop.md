# TASK-6798: Renderers that cannot fill a Loop refuse it

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-6790
**Assigned-to**: unassigned

---

## Context

HTML5, A2UI, PDF, Adaptive Card, Teams, Telegram and audio draw nothing for an `ARRAY`. With a Loop the rep would get a form that can never be submitted.

Implements spec §3 M7. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 · reuses the `ValueError` → 400 mapping (`api/render.py:233`) · est. 30 LOC

- Add `ensure_repeat_supported` to `renderers/base.py`.
- Call it first in each of those renderers.
- Write the tests listed below.

**NOT in scope**: the callers that do not catch the error (TASK-6799); `xforms` and `jsonschema`, which can express a repetition.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/base.py` | MODIFY | Shared check |
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/html5.py` | MODIFY | Call it |
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/a2ui.py` | MODIFY | Call it |
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/adaptive_card.py` | MODIFY | Call it |
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/pdf.py` | MODIFY | Call it |
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/audio.py` | MODIFY | Call it |
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/telegram/renderer.py` | MODIFY | Call it |
| `packages/parrot-formdesigner/tests/unit/renderers/test_repeat_refusal.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.repeat import RepeatNotSupportedError  # created by TASK-6790
from parrot_formdesigner.renderers.base import AbstractFormRenderer  # verified: renderers/base.py:57
```

### Existing Signatures to Use
```python
# api/render.py:233 — `except ValueError` → 400 {"error": str(exc)}
# renderers/teams.py:145, 174 — calls super().render / super().render_section, so it inherits the check
```

### Does NOT Exist
- ~~`AbstractFormRenderer.supports()`~~
- ~~a capability registry for renderers~~
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/html5.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/a2ui.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/adaptive_card.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/pdf.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/audio.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/telegram/renderer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/renderers/test_repeat_refusal.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/base.py#AbstractFormRenderer",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/html5.py#HTML5Renderer.render",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/a2ui.py#A2UIFormRenderer.render",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/audio.py#AudioFormRenderer.split_into_questions"
  ]
}
```

---

## Implementation Notes

Import the function on the existing `from .base import …` line of each file.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M7 and the files listed above; confirm each anchor with `grep -cF`.
2. Add `ensure_repeat_supported` to `renderers/base.py`.
3. Call it first in each of those renderers.
4. Write the tests, and see each one fail without its change.
5. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `renderers/base.py` — MODIFY

```python
# occurrences: 1 (verified: grep -cF 'class AbstractFormRenderer(ABC):' renderers/base.py)
# BEFORE — insert above `class AbstractFormRenderer(ABC):` (verified: renderers/base.py:57)
def ensure_repeat_supported(form: FormSchema, renderer: str) -> None:
    """Refuse a form with a Loop in a channel that cannot fill it (FEAT-1083).

    Args:
        form: The form about to be rendered.
        renderer: Name of the channel for the message, e.g. ``"PDF"``.

    Raises:
        RepeatNotSupportedError: Naming the first Loop.
    """
    for field in form.iter_fields_recursive():
        if field.repeat is not None:
            label = field.label if isinstance(field.label, str) else field.label.get("en") or field.field_id
            raise RepeatNotSupportedError(f"'{label}' is a repeatable group, and {renderer} cannot fill it")


# Import: from ..core.repeat import RepeatNotSupportedError
```

**Why**: The class of the error is a `ValueError`, so the render dispatcher already answers 400.

### renderers — MODIFY

```python
# html5.py, in HTML5Renderer.render — BEFORE `        style = style or StyleSchema()` (occurrences: 1)
        ensure_repeat_supported(form, "HTML")
# a2ui.py, in render — BEFORE `        m = _a2ui_ns()` (occurrences: 1)
        ensure_repeat_supported(form, "A2UI")
# adaptive_card.py — BEFORE `        style = style or StyleSchema()` (occurrences: 2: `render` line ~213 and
# `render_section` line ~309; add it in BOTH)
        ensure_repeat_supported(form, "Adaptive Card")
# pdf.py, in render — BEFORE `        buffer = BytesIO()` (occurrences: 1)
        ensure_repeat_supported(form, "PDF")
# telegram/renderer.py, in render — BEFORE `        # Determine effective mode` (occurrences: 1)
        ensure_repeat_supported(form, "Telegram")
# audio.py, in split_into_questions — BEFORE `        questions: list[AudioQuestion] = []` (occurrences: 1)
        ensure_repeat_supported(form, "the audio form")
```

**Why**: `AudioFormRenderer.render` calls `split_into_questions`, so one check covers both.

### `tests/unit/renderers/test_repeat_refusal.py` — CREATE

```python
"""Renderers that cannot fill a Loop refuse the form (FEAT-1083)."""
# FILL IN: test_renderers_refuse_loop — parametrize over the listed renderers, Teams included (it needs a tenant), and
#          adaptive_card.render_section; expect RepeatNotSupportedError with the Loop's label.
# FILL IN: the same renderers accept a form with a plain ARRAY; XFormsRenderer and JsonSchemaRenderer accept a Loop.
```

**Why**: Copy the way `test_a2ui_renderer.py` and `test_teams_renderer.py` build their renderers.

### FILL IN checklist

- [ ] test bodies

---

## Acceptance Criteria

- [ ] Each listed renderer refuses a Loop with a message that names it (AC11).
- [ ] A form without Loops renders as before.
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/renderers/test_repeat_refusal.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_renderers.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/renderers/test_pdf.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/renderers/test_a2ui_renderer.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_teams_renderer.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_telegram_renderer.py -q`
- `pytest packages/parrot-formdesigner/tests/formdesigner/test_audio_form_renderer.py -q`

---

## Completion Note

Implemented as specified: `ensure_repeat_supported` in `renderers/base.py`, called first by HTML5, A2UI, Adaptive Card (`render` and `render_section`, which Teams inherits), PDF, Telegram and audio.

- Validation: `test_repeat_refusal.py` and the renderer suites in the task passed (196). Lint pass clean; `ruff check` on the touched files is clean (`xforms.py`, untouched, has an older C420).
- Seen failing first: the 10 refusal cases.
- Reuse: R7 — the error is a `ValueError`, which `api/render.py` already maps to 400.
