# TASK-6272: Fixed error messages on the legacy `/ws/speak` narration (G7)

**Feature**: FEAT-997 — Streamed (append-mode) narration on `/ws/speak`
**Spec**: `sdd/specs/speak-ws-append-mode.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §2.6, G7, AC14, §8 Q6 (resolved by Juan: in this feature). Today `_narrate` sends `str(exc)` for
`VoiceBackendUnavailable`/`ImportError` (`speak_ws.py:146`) and `RuntimeError`/`ValueError` (`:149`); Polly wraps its
provider text in a `RuntimeError` (`polly_backend.py:157-159`), so provider details reach the browser. This task
introduces the shared fixed messages and the error-mapping helper that TASK-6274's `_narrate_stream` reuses, so the two
paths cannot drift.

---

## Scope

**Ladder**: R7 (part of M2) · reuses `_narrate` error map `speak_ws.py:137-153`, `send_error` `voice_ws.py:188` · est. ~30 LOC

- Add module constants `_MSG_UNAVAILABLE = "Narration is not available."` and `_MSG_FAILED = "Narration failed."`.
- Add one private helper on `SpeakWSHandler`, `_send_narration_error(ctx, request_id, exc)`, that maps an exception to
  today's codes: `VoiceOptionError` → `BAD_REQUEST` with `str(exc)`, `field`, `valid` (server-built, unchanged);
  `ImportError`/`VoiceBackendUnavailable` → `TTS_UNAVAILABLE` + `_MSG_UNAVAILABLE`; anything else → `TTS_FAILED` +
  `_MSG_FAILED`. Logs carry `request_id` and the exception **type** only.
- Make `_narrate` use it for every non-cancel exception (the `CancelledError` branch stays as is).
- Add `test_speak_ws_legacy_error_sanitized`.

**NOT in scope**: the HTTP endpoint `agent_speak.py:231-237` (ledger `issue:45990f2314d7`); any streamed-mode code
(TASK-6273/6274); changing error **codes**.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` | MODIFY | constants, `_send_narration_error`, `_narrate` except branches |
| `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` | MODIFY | legacy sanitization test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from .agent_voice import VoiceBackendUnavailable, VoiceOptionError   # speak_ws.py:19 (already imported)
from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext            # speak_ws.py:20 (already imported)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/speak_ws.py
class SpeakWSHandler(AuthenticatedVoiceWS):                            # line 23; _logger_name line 26
    async def _narrate(self, ctx: VoiceWSContext, request_id: str, speak: SpeakRequest) -> None:  # line 108
        # except asyncio.CancelledError → speech_cancelled + raise      lines 137-139 (keep)
        # except VoiceOptionError → BAD_REQUEST str(exc), field, valid  lines 140-143
        # except (ImportError, VoiceBackendUnavailable) → str(exc)      lines 144-146  ← leak
        # except (RuntimeError, ValueError) → str(exc)                  lines 147-149  ← leak
        # except Exception → "Narration failed."                        lines 150-153
# packages/ai-parrot-server/src/parrot/handlers/agent_voice.py
class VoiceOptionError(ValueError): field, valid                       # line 96 — NOTE: subclass of ValueError,
                                                                       # so it must be matched BEFORE the generic branch
class VoiceBackendUnavailable(RuntimeError)                            # line 111 — subclass of RuntimeError, same caveat
# packages/ai-parrot-server/src/parrot/handlers/voice_ws.py
async def send_error(self, ws, code: str, message: str, **extra) -> None   # line 188
```
Test fixtures: `tts` (`test_speak_ws.py:23-60`, fake synthesizer — sentences starting `Falla` raise `_ProviderError`),
`ws` (`:63-87`), `_next` (`:90`), `_assert_idle` (`:95`). Existing assertion `test_speak_ws.py:165` already expects
`"Narration failed."` and must keep passing.

### Does NOT Exist
- ~~`_MSG_UNAVAILABLE`, `_MSG_FAILED`, `_send_narration_error`~~ — created here.
- ~~a fake TTS hook that raises an arbitrary exception type~~ — the `tts` fixture only raises `_ProviderError`; extend
  the fake in the test (e.g. a module-level mapping consulted by `synthesize`) rather than changing the fixture contract
  other tests rely on.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/speak_ws.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_speak_ws.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/speak_ws.py#SpeakWSHandler._narrate",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#VoiceOptionError",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#VoiceBackendUnavailable"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the two constants below the imports — *why*: TASK-6274 imports nothing new, it reuses these module names.
2. Add `_send_narration_error` after `_stop` — *why*: one mapping for both paths (spec §7 Patterns).
3. Replace `_narrate`'s branches 140-153 with one `except Exception as exc: await self._send_narration_error(...)` —
   keep the `CancelledError` branch first, because `CancelledError` must re-raise.
4. Write the test; run the whole `test_speak_ws.py`.

### `packages/ai-parrot-server/src/parrot/handlers/speak_ws.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext' speak_ws.py)
# AFTER — insert below `from .voice_ws import AuthenticatedVoiceWS, VoiceWSContext` (verified: speak_ws.py:20)

_MSG_UNAVAILABLE: str = "Narration is not available."
_MSG_FAILED: str = "Narration failed."
```
```python
# occurrences: 1 (verified: grep -c '    async def _narrate(self, ctx: VoiceWSContext, request_id: str, speak: SpeakRequest) -> None:' speak_ws.py)
# BEFORE — insert above that line (verified: speak_ws.py:108)
    async def _send_narration_error(self, ctx: VoiceWSContext, request_id: str, exc: Exception) -> None:
        """Report a failed narration with today's codes and fixed messages; never sends or logs ``str(exc)``.

        Args:
            ctx: Authenticated connection context.
            request_id: Identifier of the failed narration.
            exc: The exception that ended it (not ``CancelledError``).
        """
        if isinstance(exc, VoiceOptionError):
            await self.send_error(
                ctx.ws, "BAD_REQUEST", str(exc), request_id=request_id, field=exc.field, valid=list(exc.valid)
            )
            return
        # FILL IN: (ImportError, VoiceBackendUnavailable) → logger.warning("Narration %r unavailable (%s)", request_id,
        # type(exc).__name__) + TTS_UNAVAILABLE/_MSG_UNAVAILABLE; else → warning "failed" + TTS_FAILED/_MSG_FAILED —
        # bounded by AC14 (no provider text in frame or log).
```
```python
# REPLACE speak_ws.py:140-153 (the four `except` branches after `except asyncio.CancelledError:` … `raise`) with:
        except Exception as exc:  # noqa: BLE001 - the client must always learn that its narration ended
            await self._send_narration_error(ctx, request_id, exc)
```
**Why**: `VoiceOptionError` is a `ValueError` and `VoiceBackendUnavailable` a `RuntimeError`, so isinstance order in
the helper matters — check the specific classes first.

### `packages/ai-parrot-server/tests/handlers/test_speak_ws.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_ws_end_to_end(tts: SimpleNamespace, ws: Any) -> None:' test_speak_ws.py)
# AFTER — append at end of file, below test_ws_end_to_end (verified: test_speak_ws.py:153-166)
async def test_speak_ws_legacy_error_sanitized(
    tts: SimpleNamespace, ws: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Legacy ``speak``: provider-derived exception text reaches no frame and no log record (AC14)."""
    # FILL IN: make the fake synthesizer raise, in turn, RuntimeError("Amazon Polly synthesis failed (X): SECRET"),
    # ValueError("SECRET") and VoiceBackendUnavailable("SECRET"); assert frames == TTS_FAILED "Narration failed." /
    # TTS_UNAVAILABLE "Narration is not available."; "SECRET" not in any frame nor caplog.text; a VoiceOptionError
    # still yields BAD_REQUEST with its message, field and valid.
```

### FILL IN checklist
- [ ] `_send_narration_error` — unavailable/failed branches; AC14
- [ ] test body — three exception types + `VoiceOptionError`; AC14

---

## Acceptance Criteria

- [ ] AC14: legacy `speak` sends `TTS_FAILED "Narration failed."` / `TTS_UNAVAILABLE "Narration is not available."`;
      provider text in no frame and no log record; `VoiceOptionError` unchanged.
- [ ] AC11: existing `test_speak_ws.py` tests pass unchanged.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_speak_ws.py -q`

---

## Test Specification

See the blueprint test stub (`test_speak_ws_legacy_error_sanitized`).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug speak-ws-append-mode --feature-id FEAT-997`).
2. Read spec §2.6 and §7 Patterns. Verify the contract lines before editing.
3. Run Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src:packages/ai-parrot/src`.
4. Commit only the two files; close with `parrot sdd task close TASK-6272 speak-ws-append-mode verified`.

---

## Completion Note

**Completed**: 2026-12-09 — implemented directly by sdd-worker (MCP coder server unavailable → sequential fallback).

- Added `_MSG_UNAVAILABLE` / `_MSG_FAILED` and `SpeakWSHandler._send_narration_error` (VoiceOptionError first, then
  ImportError/VoiceBackendUnavailable, else TTS_FAILED); `_narrate` now has a single `except Exception` after the
  `CancelledError` branch. Logs carry request_id and exception type only.
- `test_speak_ws_legacy_error_sanitized` covers RuntimeError/ValueError/VoiceBackendUnavailable/ImportError/VoiceOptionError
  and asserts the log is captured (non-vacuous) with no SECRET. 5 passed in `test_speak_ws.py`; ruff clean.
- Env: tests ran with navigator-report-builder venv python (has pytest-aiohttp) + worktree PYTHONPATH.

