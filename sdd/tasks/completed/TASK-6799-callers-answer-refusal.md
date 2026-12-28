# TASK-6799: Callers answer a refused Loop without a 500

**Feature**: FEAT-1083 — Loop question — a group of questions that repeats inside a form
**Spec**: `sdd/specs/nav-11019-loop-question.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6798
**Assigned-to**: unassigned

---

## Context

The render dispatcher turns the refusal into a 400. Five other callers do not catch it and would answer 500 or stay silent.

Implements spec §3 M7. Paths in the comments below are relative to `packages/parrot-formdesigner/src/parrot_formdesigner/` unless they start with `tests/` (`packages/parrot-formdesigner/tests/`) or `wiki/`.

---

## Scope

**Ladder**: R7 (part of M7) · est. 35 LOC

- Catch `RepeatNotSupportedError` in the six places below and answer with its message.
- Write the tests listed below.

**NOT in scope**: catching any other error; `list_forms`, the A2UI export and the voice optimizer, which already isolate or report it.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/parrot-formdesigner/src/parrot_formdesigner/api/handlers.py` | MODIFY | `?dialect=a2ui` → 400 |
| `packages/parrot-formdesigner/src/parrot_formdesigner/api/audio_ws.py` | MODIFY | WebSocket error |
| `packages/parrot-formdesigner/src/parrot_formdesigner/ui/handlers.py` | MODIFY | HTML page, GET and POST |
| `packages/parrot-formdesigner/src/parrot_formdesigner/ui/telegram.py` | MODIFY | WebApp page |
| `packages/parrot-formdesigner/src/parrot_formdesigner/renderers/telegram/router.py` | MODIFY | Chat message |
| `packages/parrot-formdesigner/tests/unit/api/test_repeat_refusal_callers.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

Verified at `18af964415`. Names marked "created by" come from a dependency.

### Verified Imports
```python
from parrot_formdesigner.core.repeat import RepeatNotSupportedError  # created by TASK-6790
from navigator.responses import JSONResponse  # verified: api/handlers.py:19
```

### Existing Signatures to Use
```python
# api/handlers.py:1155      envelopes, a2ui_rendered, a2ui_warnings = await render_a2ui_schema(form, locale=…, overrides=…)
# api/audio_ws.py:663       questions = renderer.split_into_questions(form, locale=locale)
#   async def _send_error(self, ws, code, message, *, session_id=None, form_uid=None)          # line 1534
# ui/handlers.py            page_shell(title, body, prefix=, tenant=), error_page(message, prefix=, tenant=)
#   render_form: line 173 · POST with errors: line 307
# ui/telegram.py:65         rendered = await self.renderer.render(form)
# renderers/telegram/router.py:114   result = await self.renderer.render(form, mode=mode)
```

### Does NOT Exist
- ~~a shared error middleware in this package~~
- ~~`web.HTTPBadRequest` as the pattern here~~ — these handlers return responses
- ~~`FieldType.LOOP`~~ — a Loop is an ARRAY with `repeat`; no field type is added

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/api/handlers.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/api/audio_ws.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/ui/handlers.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/ui/telegram.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/src/parrot_formdesigner/renderers/telegram/router.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/tests/unit/api/test_repeat_refusal_callers.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/api/handlers.py#FormAPIHandler.get_schema",
    "sym:packages/parrot-formdesigner/src/parrot_formdesigner/renderers/telegram/router.py#TelegramFormRouter.start_form"
  ]
}
```

---

## Implementation Notes

Catch the specific error only, and keep the `try` around the one call. `error_page` escapes its message; verify it in `ui/templates.py:463` before relying on it, and escape it yourself if it does not.

---

## Implementation Blueprint

### Steps (in order)

1. Read the spec section of M7 and the files listed above; confirm each anchor with `grep -cF`.
2. Catch `RepeatNotSupportedError` in the six places below and answer with its message.
3. Write the tests, and see each one fail without its change.
4. Run the validation commands, then `ruff check` on the files you touched. Do not reformat lines you did not change.

### `api/handlers.py` and `api/audio_ws.py` — MODIFY

```python
# api/handlers.py — occurrences: 1 of `                envelopes, a2ui_rendered, a2ui_warnings = await render_a2ui_schema(` (line 1155)
                try:
                    envelopes, a2ui_rendered, a2ui_warnings = await render_a2ui_schema(
                        form, locale=locale, overrides=resolution.schema_overrides
                    )
                except RepeatNotSupportedError as exc:
                    return JSONResponse({"error": str(exc)}, status=400)

# api/audio_ws.py — occurrences: 1 of `        questions = renderer.split_into_questions(form, locale=locale)` (line 663)
        try:
            questions = renderer.split_into_questions(form, locale=locale)
        except RepeatNotSupportedError as exc:
            await self._send_error(ws, "FORM_NOT_SUPPORTED", str(exc))
            await ws.close(code=1008, message=b"form_not_supported")
            return
```

**Why**: The audio branch copies the `TENANT_MISMATCH` one a few lines above.

### `ui/handlers.py`, `ui/telegram.py`, `renderers/telegram/router.py` — MODIFY

```python
# ui/handlers.py — one helper, used at line 173 and line 307 (each anchor occurs once)
    @staticmethod
    def _not_supported(exc: RepeatNotSupportedError, prefix: str, tenant: str | None) -> web.Response:
        """400 page for a form this channel cannot fill (FEAT-1083)."""
        body = error_page(str(exc), prefix=prefix, tenant=tenant or "")
        return web.Response(
            text=page_shell("Not supported", body, prefix=prefix, tenant=tenant or ""),
            status=400,
            content_type="text/html",
        )

# ui/telegram.py — occurrences: 1 of `        rendered = await self.renderer.render(form)` (line 65)
        try:
            rendered = await self.renderer.render(form)
        except RepeatNotSupportedError as exc:
            return web.Response(text=str(exc), status=400)

# renderers/telegram/router.py — occurrences: 1 of `        result = await self.renderer.render(form, mode=mode)` (line 114)
        try:
            result = await self.renderer.render(form, mode=mode)
        except RepeatNotSupportedError as exc:
            await bot.send_message(chat_id, str(exc))
            return
```

**Why**: FILL IN: wrap both `render` calls of `ui/handlers.py` in `try/except RepeatNotSupportedError` and return `self._not_supported(exc, p, tenant)`.

### `tests/unit/api/test_repeat_refusal_callers.py` — CREATE

```python
"""A form with a Loop is refused with a message, never with a 500 (FEAT-1083)."""
# FILL IN: test_callers_answer_refusal — one test per caller: /render/html5, ?dialect=a2ui, HTML page GET, HTML page POST
#          with an invalid submission, Telegram WebApp page, Telegram chat and audio WebSocket.
#          Copy the setup of: test_render_dispatcher.py, test_get_schema_dialect.py, ../ui/test_telegram_tenant.py,
#          ../test_telegram_router.py and ../../formdesigner/audio_ws_harness.py.
```

**Why**: Use real forms and the real renderers; mock only the registry and the bot.

### FILL IN checklist

- [ ] two `try` blocks in `ui/handlers.py`
- [ ] test bodies

---

## Acceptance Criteria

- [ ] No caller answers 500 for a form with a Loop (AC11).
- [ ] Every new test was seen failing without its change.
- [ ] No public symbol, file or dependency beyond the ones listed here.

## Validation Commands

- `pytest packages/parrot-formdesigner/tests/unit/api/test_repeat_refusal_callers.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/api/test_get_schema_dialect.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/test_telegram_router.py -q`
- `pytest packages/parrot-formdesigner/tests/unit/ui/test_telegram_tenant.py -q`
- `pytest packages/parrot-formdesigner/tests/formdesigner/test_audio_ws_handler.py -q`

---

## Completion Note

Implemented as specified: `RepeatNotSupportedError` is caught around the one call in `?dialect=a2ui`, the audio WebSocket, the HTML page (GET and POST), the Telegram WebApp page and the Telegram chat.

- Validation: `test_repeat_refusal_callers.py`, `test_get_schema_dialect.py`, `test_telegram_router.py`, `tests/unit/ui`, `test_audio_ws_handler.py` passed (81). Lint pass and `ruff check` clean.
- Seen failing first: the six callers. The `/render/<format>` cases already passed through TASK-6798 and the existing `ValueError` → 400 mapping.
- The route key is `/render/html` (the spec writes `/render/html5`).
- `error_page` escapes its message; the page tests assert it with a label containing `<...>`.
