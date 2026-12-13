# TASK-5913: STT model selection (`stt_model`, default `gemini-3.6-flash`)

**Feature**: FEAT-941 — Voice Speak & Transcribe Endpoints (HTTP + WebSocket)
**Spec**: `sdd/specs/voice-speak-transcribe-endpoints.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements spec §3 **Module 1** (goal G1, AC1–AC3). `AgentTranscribeOnly`
(`POST /api/v1/agents/transcribe/{agent_id}`) never sets `VoiceTranscriberConfig.model`, so every Gemini
transcription runs on `GoogleGenAIClient.transcribe_audio`'s default, `gemini-3.8-flash` (~2.5x slower
time-to-first-token than `gemini-3.6-flash`). This task adds a validated, per-request `stt_model` and makes
`gemini-3.6-flash` the default for `stt_backend=gemini`.

It also creates the shared option validation (`resolve_stt_options`, `build_transcriber_config`,
`VoiceOptionError`, `VoiceBackendUnavailable`) that TASK-5915 (narration) and TASK-5916 (`/ws/transcribe`)
import — so the HTTP and WebSocket transports validate client options in exactly one place.

---

## Scope

**Ladder**: R7 · reuses `_STT_BACKEND_ALIASES` (agent_voice.py:76), `_LANGUAGE_TAG_RE` (agent_voice.py:82), `VoiceTranscriberConfig.model` (transcriber/models.py:53) · est. 90 LOC

- Add to `agent_voice.py`: `GEMINI_STT_MODELS`, `DEFAULT_GEMINI_STT_MODEL`, `VoiceOptionError`,
  `VoiceBackendUnavailable`, `STTOptions`, `resolve_stt_options()`, `build_transcriber_config()`.
- `AgentVoiceTalk.post_init` gains `self._stt_model`; `_read_voice_options` pops `stt_model`.
- `_transcribe_attachment` validates through `resolve_stt_options` + `build_transcriber_config`
  and maps the errors to HTTP 400 / 503 with the existing `_json_error` body shape.
- `AgentTranscribeOnly` docstring documents the `stt_model` form field.
- Update `test_transcribe_stt.py`: the fake handler gains `_stt_model`; the two Gemini config
  assertions gain `"model": "gemini-3.6-flash"` (spec AC3); add the four new tests.

**NOT in scope**: the WebSocket transcriber (TASK-5916); narration (TASK-5915); changing
`GoogleGenAIClient.transcribe_audio`'s default; changing the default backend (`faster_whisper`);
removing or changing `_resolve_stt_backend` (kept with its current contract — the fake in
`test_transcribe_stt.py` calls it); a server-wide default-model setting.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py` | MODIFY | Allowlist, errors, `STTOptions`, `resolve_stt_options`, `build_transcriber_config`; `stt_model` plumbing |
| `packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py` | MODIFY | Fake gains `_stt_model`; two assertions gain the default model; four new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any, Dict, Optional, Tuple          # agent_voice.py:39 (this task adds Sequence)
from aiohttp import web                                 # agent_voice.py:41
from navigator_auth.decorators import is_authenticated, user_session   # agent_voice.py:43
from pydantic import BaseModel                          # pydantic v2, already a workspace dependency
# lazy — ONLY inside functions (server boot must not require ai-parrot-integrations):
from parrot.voice.transcriber.transcriber import VoiceTranscriber                     # used at agent_voice.py:267
from parrot.voice.transcriber.models import TranscriberBackend, VoiceTranscriberConfig  # transcriber/models.py:16,34
from parrot.conf import OPENAI_API_KEY                  # agent_voice.py:373 (lazy, inside _openai_api_key)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent_voice.py
_STT_BACKEND_ALIASES: Dict[str, str] = {"openai": "openai_whisper", "google": "gemini"}   # line 76
_LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{1,8}){0,3}$")           # line 82
def _json_error(exc_class: type, message: str, **extra: Any) -> web.HTTPException         # line 85 → body {"error": message, **extra}
class AgentVoiceTalk(AgentTalk):                                   # line 101
    def post_init(self, *args, **kwargs) -> None                   # sets self._stt_backend / self._stt_language (line 125)
    def _read_voice_options(self, data: dict) -> None              # line 182; `stt = data.pop("stt_backend", None)` line 191
    async def _transcribe_attachment(self, file_info: dict) -> str # line 242; imports at 266-271; language check 279-284;
                                                                   # config_kwargs block 286-292; transcribe_kwargs below
    def _resolve_stt_backend(self, backend_enum: Any) -> Optional[Any]   # line 331 — keep unchanged
    def _openai_api_key(self) -> str                               # line 364 — keep unchanged
class AgentTranscribeOnly(AgentVoiceTalk):                         # line 553; docstring `language` field at line 574

# packages/ai-parrot-integrations/src/parrot/voice/transcriber/models.py
class TranscriberBackend(str, Enum): FASTER_WHISPER="faster_whisper", OPENAI_WHISPER="openai_whisper",
                                     MOONSHINE="moonshine", GEMINI="gemini"          # line 16
class VoiceTranscriberConfig(BaseModel):                           # line 34
    backend: TranscriberBackend = FASTER_WHISPER
    model: Optional[str] = None                                    # line 53 — honoured by GeminiTranscriberBackend (transcriber.py:108)
    openai_api_key: Optional[str] = None

# packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py
class _FakeAgentVoiceTalk:                                         # line 122
    def __init__(self, *, stt_backend: str | None = None, language: str | None = None):   # line 125
        self._stt_language: str | None = language                  # line 128
def _inject_fake_voice_stack(...) -> dict                          # line 44 — fakes TranscriberBackend/VoiceTranscriberConfig;
                                                                   # stack["configs"] records each config's kwargs
def _patch_multipart(files: dict, form: dict, seen: list):         # line 376
def _transcribe_only_handler():                                    # line 368
    assert stack["configs"] == [{"backend": _FakeTranscriberBackend.GEMINI}]   # lines 216 AND 407 (2 occurrences)
```

### Does NOT Exist
- ~~`stt_model`~~ anywhere in ai-parrot-server / ai-parrot-integrations — this task introduces it.
- ~~`gemini-3.5-flash-lite` in the allowlist~~ — dropped by the owner; the allowlist is exactly `gemini-3.6-flash`, `gemini-3.8-flash`.
- ~~A `SPEECH_TO_TEXT_MODEL` setting / env var in ai-parrot~~ — consumer-side only; do not add one.
- ~~`VoiceTranscriberConfig.stt_model`~~ — the field is `model`.
- ~~`TranscriberBackend.GOOGLE`~~ — `google` is only an alias in `_STT_BACKEND_ALIASES`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent_voice.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk.post_init",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk._read_voice_options",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk._transcribe_attachment",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentTranscribeOnly",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/transcriber/models.py#TranscriberBackend",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/transcriber/models.py#VoiceTranscriberConfig"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Lazy-import the voice stack inside functions only — server boot never requires `ai-parrot-integrations[voice]`.
- Never fall back silently: an unknown backend, an unknown model, a model with a non-gemini backend, an
  invalid language or a non-string value all raise `VoiceOptionError`.
- `build_transcriber_config` passes ONLY the keys that are set: with no backend the config is built with
  no kwargs (`stack["configs"] == [{}]` in `test_no_backend_uses_the_configured_default` must keep passing).
- Keep the existing HTTP error texts the tests assert: the unknown-backend message contains the requested
  value (`Unknown stt_backend '<value[:64]>'.`) plus `valid_backends`; the language message contains
  `language`; the OpenAI message contains `OPENAI_API_KEY`.
- `self.logger` only; never log the transcript.

### References in Codebase
- `agent_voice.py:331-362` (`_resolve_stt_backend`) — the alias/enum lookup to reproduce in `resolve_stt_options`.
- `agent_voice.py:364-380` (`_openai_api_key`) — the OpenAI key rule to reproduce in `build_transcriber_config`.

---

## Implementation Blueprint

### Steps (in order)
1. Widen the typing import and add the pydantic import — *why*: the new signatures use `Sequence` and `BaseModel`.
2. Insert the constants, the two exceptions, `STTOptions`, `resolve_stt_options` and `build_transcriber_config`
   below `_LANGUAGE_TAG_RE` — *why*: TASK-5915/5916 import them from this module; one validation path for every transport.
3. Add `self._stt_model` to `post_init` and pop `stt_model` in `_read_voice_options` — *why*: the voice and
   transcribe-only endpoints share this reader (G1 covers both).
4. Replace the language check + `config_kwargs` block of `_transcribe_attachment` with the new helpers and the
   error mapping — *why*: AC1/AC2; removing the inline logic avoids two diverging validators.
5. Document `stt_model` in the `AgentTranscribeOnly` docstring.
6. Update `test_transcribe_stt.py` and add the new tests; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/handlers/agent_voice.py` (MODIFY) — imports
```python
# occurrences: 1 (verified: grep -cF 'from typing import Any, Dict, Optional, Tuple' agent_voice.py → line 39)
# REPLACE that line with:
from typing import Any, Dict, Optional, Sequence, Tuple

# occurrences: 1 (verified: grep -cF 'from navigator_auth.decorators import is_authenticated, user_session' → line 43)
# AFTER — insert below that line:
from pydantic import BaseModel
```

### `agent_voice.py` (MODIFY) — shared STT option validation
```python
# occurrences: 1 (verified: grep -cF '_LANGUAGE_TAG_RE = re.compile(' agent_voice.py → line 82)
# AFTER — insert below `_LANGUAGE_TAG_RE = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{1,8}){0,3}$")`

#: Gemini models accepted as ``stt_model`` (FEAT-941).
GEMINI_STT_MODELS: frozenset = frozenset({"gemini-3.6-flash", "gemini-3.8-flash"})
#: Used for ``stt_backend=gemini`` without ``stt_model``: ~2.5x lower time-to-first-token than 3.8.
DEFAULT_GEMINI_STT_MODEL: str = "gemini-3.6-flash"


class VoiceOptionError(ValueError):
    """A client-supplied voice option is invalid (HTTP 400 / WS error ``BAD_REQUEST``).

    Attributes:
        field: The offending option (``stt_backend``, ``stt_model``, ``language``, ``tts_backend``, ``voice``…).
        valid: Sorted accepted values when the option is an enumeration, else an empty tuple.
    """

    def __init__(self, field: str, message: str, valid: Sequence[str] = ()) -> None:
        """Store the field, message and accepted values."""
        super().__init__(message)
        self.field = field
        self.valid = tuple(valid)


class VoiceBackendUnavailable(RuntimeError):
    """The selected backend is not installed or not configured (HTTP 503 / WS ``STT_UNAVAILABLE``)."""


class STTOptions(BaseModel):
    """Validated speech-to-text options shared by the HTTP and WebSocket transcribers."""

    backend: Optional[str] = None
    model: Optional[str] = None
    language: Optional[str] = None


def resolve_stt_options(stt_backend: Optional[str], stt_model: Optional[str], language: Optional[str]) -> STTOptions:
    """Validate STT options at the trust boundary (see spec §3 Module 1 for the full contract).

    Raises:
        VoiceOptionError: unknown backend (``valid`` = backend values + aliases), unknown model (``valid`` =
            models), ``stt_model`` with a non-gemini or absent backend, invalid language, non-string value.
        ImportError: the voice stack is not installed.
    """
    from parrot.voice.transcriber.models import TranscriberBackend

    backend: Optional[str] = None
    # FILL IN: backend — None/blank → None; non-str → VoiceOptionError("stt_backend", ...); else strip, lower,
    #   map through _STT_BACKEND_ALIASES, TranscriberBackend(name).value; ValueError → VoiceOptionError(
    #   "stt_backend", f"Unknown stt_backend '{raw[:64]}'.", sorted({m.value for m in TranscriberBackend}
    #   | set(_STT_BACKEND_ALIASES))) — bounded by AC3 (message + valid_backends unchanged).
    model: Optional[str] = None
    # FILL IN: model — None/blank → DEFAULT_GEMINI_STT_MODEL when backend == TranscriberBackend.GEMINI.value, else
    #   None; a given model (strip + lower) needs backend == gemini (else VoiceOptionError("stt_model", ...,
    #   sorted(GEMINI_STT_MODELS))) and membership in GEMINI_STT_MODELS (else the same error) — bounded by AC1/AC2.
    lang: Optional[str] = None
    # FILL IN: language — None/blank → None; non-str or no _LANGUAGE_TAG_RE match → VoiceOptionError("language",
    #   "Invalid 'language': expected a language tag such as 'es' or 'en-US'.") — bounded by AC3.
    return STTOptions(backend=backend, model=model, language=lang)


def build_transcriber_config(options: STTOptions) -> "VoiceTranscriberConfig":
    """Build the ``VoiceTranscriberConfig`` (backend, model, OpenAI key for ``openai_whisper``).

    Raises:
        VoiceBackendUnavailable: ``openai_whisper`` without ``OPENAI_API_KEY``.
        ImportError: the voice stack is not installed.
    """
    from parrot.voice.transcriber.models import TranscriberBackend, VoiceTranscriberConfig

    kwargs: Dict[str, Any] = {}
    if options.backend is not None:
        backend = TranscriberBackend(options.backend)
        kwargs["backend"] = backend
        if backend == TranscriberBackend.OPENAI_WHISPER:
            from parrot.conf import OPENAI_API_KEY

            if not OPENAI_API_KEY:
                raise VoiceBackendUnavailable(
                    "The openai_whisper backend is not configured on this server (OPENAI_API_KEY)."
                )
            kwargs["openai_api_key"] = OPENAI_API_KEY
    if options.model is not None:
        kwargs["model"] = options.model
    return VoiceTranscriberConfig(**kwargs)
```
**Why this shape**: the allowlist, the default and the "never fall back" rule are spec decisions
(`gemini-stt-default-model`). Only-set keys keep the no-backend config identical to today (AC3). The
OpenAI key is read from `parrot.conf` lazily so `monkeypatch.setattr("parrot.conf.OPENAI_API_KEY", ...)` in
the existing tests keeps working. Do not rename anything: TASK-5915/5916 import these exact names.

### `agent_voice.py` (MODIFY) — `post_init` and `_read_voice_options`
```python
# occurrences: 1 (verified: grep -cF '        self._stt_language: Optional[str] = None' → line 125)
# AFTER — insert below that line:
        # Gemini STT model, optionally set per request body (FEAT-941); validated at transcription time.
        self._stt_model: Optional[str] = None

# occurrences: 1 (verified: grep -cF '            self._stt_backend = stt.strip()' → line 193)
# AFTER — insert below that line (dedent to the method body, 8 spaces):
        model = data.pop("stt_model", None)
        if model is not None and (not isinstance(model, str) or model.strip()):
            # A non-string value is kept (stringified) so validation rejects it instead of silently defaulting.
            self._stt_model = model.strip() if isinstance(model, str) else str(model)
```
Also add `stt_model` to the `Args:` text of `_read_voice_options` ("``stt_backend``, ``stt_model``, ``tts_backend``
and ``audio_format`` are consumed (popped)"). Do NOT validate here — `test_avatar_endpoint.py` passes
`stt_backend="local"` through this reader and expects it stored verbatim.

### `agent_voice.py` (MODIFY) — `_transcribe_attachment`
```python
# occurrences: 1 each (verified: lines 268-271 import block; 279 `            language = self._stt_language`;
#   292 `            transcriber = VoiceTranscriber(VoiceTranscriberConfig(**config_kwargs))`)
# 1) REPLACE the inner import block (lines 267-271) with only:
                from parrot.voice.transcriber.transcriber import VoiceTranscriber
# 2) REPLACE lines 279-292 (from `language = self._stt_language` through the `transcriber = ...` line) with:
            try:
                options = resolve_stt_options(self._stt_backend, self._stt_model, self._stt_language)
                config = build_transcriber_config(options)
            except VoiceOptionError as exc:
                extra: Dict[str, Any] = {"field": exc.field}
                # FILL IN: valid lists — "stt_backend" → extra["valid_backends"] = list(exc.valid);
                #   "stt_model" → extra["valid_models"] = list(exc.valid) — bounded by AC2/AC3 body shapes.
                raise _json_error(web.HTTPBadRequest, str(exc), **extra) from None
            except VoiceBackendUnavailable as exc:
                raise _json_error(web.HTTPServiceUnavailable, str(exc)) from None
            language = options.language
            transcriber = VoiceTranscriber(config)
```
**Why**: `language` stays defined for the unchanged `transcribe_kwargs` line below. Importing
`TranscriberBackend`/`VoiceTranscriberConfig` here would now be unused (ruff F401) — they moved into the helpers.
The outer `except ImportError` already maps a missing backend to 503.

### `agent_voice.py` (MODIFY) — `AgentTranscribeOnly` docstring
```python
# occurrences: 1 (verified: grep -cF '        ``language`` (optional): language hint as an ISO 639-1 code (``es``)' → line 574)
# BEFORE — insert above that line:
        ``stt_model`` (optional, ``gemini`` only): ``gemini-3.6-flash`` (the default for
            ``gemini``) or ``gemini-3.8-flash``. Any other value, or a model with another
            backend, is rejected with HTTP 400 and ``valid_models``.
```

### `packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py` (MODIFY)
```python
# occurrences: 1 (verified: line 125) — REPLACE the fake's __init__ signature and add the attribute:
    def __init__(self, *, stt_backend: str | None = None, language: str | None = None, stt_model: str | None = None):
        ...                                   # keep the existing body lines, then add:
        self._stt_model: str | None = stt_model

# occurrences: 2 (verified: lines 216 and 407) — replace BOTH with:
    assert stack["configs"] == [{"backend": _FakeTranscriberBackend.GEMINI, "model": "gemini-3.6-flash"}]

# occurrences: 1 (verified: line 376) — BEFORE `def _patch_multipart(files: dict, form: dict, seen: list):`
#   insert the new tests (they use the existing voice_stack / audio_file fixtures):
@pytest.mark.parametrize("requested", ["gemini", "google"])
def test_resolve_stt_options_gemini_default_model(voice_stack, requested):
    voice_stack()
    from parrot.handlers.agent_voice import resolve_stt_options

    assert resolve_stt_options(requested, None, None).model == "gemini-3.6-flash"


def test_resolve_stt_options_model_allowlist(voice_stack):
    voice_stack()
    # FILL IN: "gemini-3.8-flash" passes through; "gemini-3.5-flash-lite" → VoiceOptionError(field="stt_model",
    #   valid=("gemini-3.6-flash", "gemini-3.8-flash")) — bounded by AC2.


def test_resolve_stt_options_model_requires_gemini(voice_stack):
    voice_stack()
    # FILL IN: stt_model with "moonshine" and with no backend → VoiceOptionError(field="stt_model") — AC2.


async def test_transcribe_only_passes_model_to_config(voice_stack, audio_file):
    # FILL IN: post() with form {"stt_backend": "gemini", "stt_model": "gemini-3.8-flash"} → configs ==
    #   [{"backend": GEMINI, "model": "gemini-3.8-flash"}]; a second post with an unknown model → HTTPBadRequest
    #   whose body has field == "stt_model" and valid_models, and the audio tempfile is unlinked — AC2.
    #   Reuse _transcribe_only_handler() and _patch_multipart() exactly as test_post_returns_the_transcript does.
```
**Why**: AC3 permits exactly these two assertion changes; everything else in the file stays as is.

### FILL IN checklist
- [ ] `resolve_stt_options` backend branch — aliases, case, non-str, `valid` list; AC3
- [ ] `resolve_stt_options` model branch — default for gemini only, allowlist, gemini-only; AC1/AC2
- [ ] `resolve_stt_options` language branch — regex, non-str; AC3
- [ ] `_transcribe_attachment` `valid_backends` / `valid_models` extras; AC2/AC3
- [ ] Four new test bodies; AC1–AC3

---

## Acceptance Criteria

- [ ] AC1: `stt_backend=gemini` (or `google`) without `stt_model` builds `VoiceTranscriberConfig(backend=GEMINI, model="gemini-3.6-flash")`.
- [ ] AC2: an allowlisted `stt_model` passes through; an unknown one → 400 `{"error", "field": "stt_model", "valid_models": [...]}`; `stt_model` with a non-gemini or absent backend → 400.
- [ ] AC3: no `stt_backend` → config built with no kwargs; unknown backend → 400 with `valid_backends`; `test_agent_voice.py` passes unchanged; `test_agent_voice_integration.py` and `test_avatar_endpoint.py` still pass (`pytest packages/ai-parrot-server/tests/handlers/test_agent_voice_integration.py packages/ai-parrot-server/tests/handlers/test_avatar_endpoint.py -q`).
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/agent_voice.py packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py` clean.
- [ ] `from parrot.handlers.agent_voice import resolve_stt_options, build_transcriber_config, VoiceOptionError, VoiceBackendUnavailable, STTOptions, GEMINI_STT_MODELS, DEFAULT_GEMINI_STT_MODEL` works.

---

## Validation Commands
- `pytest packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_voice.py -q`

---

## Test Specification

New tests (all in `test_transcribe_stt.py`, driven by the existing fake voice stack — no real provider):
`test_resolve_stt_options_gemini_default_model`, `test_resolve_stt_options_model_allowlist`,
`test_resolve_stt_options_model_requires_gemini`, `test_transcribe_only_passes_model_to_config`.
Changed: the two Gemini config assertions (lines 216, 407). Every other existing test passes unchanged.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug voice-speak-transcribe-endpoints --feature-id FEAT-941`)
2. **Read the spec** (§3 Module 1, §5 AC1–AC3)
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing code; fix a stale entry in this file first
5. **Update status** in `sdd/tasks/index/voice-speak-transcribe-endpoints.json` → `"in-progress"` and commit only that file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or name
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — stage only the two files above
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5913 voice-speak-transcribe-endpoints verified` (from a worktree)
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5913
- Feature: voice-speak-transcribe-endpoints
- Implementation SHA: f24635ae517529ca607d1cef8f9af555132f04f7
- Closed at (UTC): 2026-12-02T22:51:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | STT model selection delivered as specified. Worker lint fix: TYPE_CHECKING import of VoiceTranscriberConfig (F821, f24635ae51). Merge-tier: 52 passed. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 428.9s · Tokens: n/a |
