"""Tests for AgentTranscribeOnly — Mode B pluggable STT (TASK-1608 — FEAT-249).

Verifies:
- The transcribe logic (transcript returned, stt_backend selector and aliases,
  language hint, 400/502/503 mapping, tempfile cleanup) by calling the
  underlying methods on a fake instance (bypassing auth decorators).
- ``AgentTranscribeOnly.post`` end to end over a parsed multipart body.
- BotManager._register_transcribe_route registers the expected route.
"""
from __future__ import annotations

import inspect
import json
import sys
import types
from enum import Enum
from pathlib import Path
from typing import Any, Optional
from unittest.mock import MagicMock, patch

import pytest
from aiohttp import web


# ---------------------------------------------------------------------------
# Helpers: inject / restore fake voice stack modules
# ---------------------------------------------------------------------------


class _FakeTranscriberBackend(str, Enum):
    """Mirrors parrot.voice.transcriber.models.TranscriberBackend."""

    FASTER_WHISPER = "faster_whisper"
    OPENAI_WHISPER = "openai_whisper"
    MOONSHINE = "moonshine"
    GEMINI = "gemini"


class _FakeResult:
    def __init__(self, text: str) -> None:
        self.text = text


def _inject_fake_voice_stack(transcript: str = "hello world", exc: Optional[Exception] = None) -> dict:
    """Inject a minimal fake VoiceTranscriber into sys.modules.

    The returned dict also carries ``configs`` (each VoiceTranscriberConfig's
    kwargs) and ``calls`` (each ``transcribe_file`` call) for assertions.
    """
    configs: list = []
    calls: list = []

    class _FakeVoiceTranscriber:
        def __init__(self, config):
            self._config = config

        async def transcribe_file(self, path, language=None):
            calls.append({"path": path, "language": language})
            if exc is not None:
                raise exc
            return _FakeResult(transcript)

        async def close(self):
            return None

    class _FakeVoiceTranscriberConfig:
        def __init__(self, **kw):
            configs.append(kw)
            self.backend = kw.get("backend")

    transcriber_mod = types.ModuleType("parrot.voice.transcriber.transcriber")
    transcriber_mod.VoiceTranscriber = _FakeVoiceTranscriber  # type: ignore[attr-defined]

    models_mod = types.ModuleType("parrot.voice.transcriber.models")
    models_mod.TranscriberBackend = _FakeTranscriberBackend  # type: ignore[attr-defined]
    models_mod.VoiceTranscriberConfig = _FakeVoiceTranscriberConfig  # type: ignore[attr-defined]

    saved = {
        "parrot.voice.transcriber.transcriber": sys.modules.get("parrot.voice.transcriber.transcriber"),
        "parrot.voice.transcriber.models": sys.modules.get("parrot.voice.transcriber.models"),
    }
    sys.modules["parrot.voice.transcriber.transcriber"] = transcriber_mod
    sys.modules["parrot.voice.transcriber.models"] = models_mod
    return {"saved": saved, "configs": configs, "calls": calls}


def _restore_modules(saved: dict) -> None:
    for key, val in saved.items():
        if val is None:
            sys.modules.pop(key, None)
        else:
            sys.modules[key] = val


@pytest.fixture
def voice_stack():
    """Fake voice stack; yields a factory so a test can choose transcript/exception."""
    injected: list = []

    def _make(transcript: str = "hello world", exc: Optional[Exception] = None) -> dict:
        stack = _inject_fake_voice_stack(transcript, exc)
        injected.append(stack["saved"])
        return stack

    yield _make
    for saved in reversed(injected):
        _restore_modules(saved)


@pytest.fixture
def audio_file(tmp_path: Path) -> dict:
    path = tmp_path / "recording.wav"
    path.write_bytes(b"RIFF....WAVE")
    return {"file_path": path, "file_name": "recording.wav", "mime_type": "audio/wav"}


# ---------------------------------------------------------------------------
# Fake handler: bypasses auth decorators by calling the real methods
# ---------------------------------------------------------------------------


class _FakeAgentVoiceTalk:
    """Minimal fake that reuses AgentVoiceTalk's STT methods."""

    def __init__(self, *, stt_backend: str | None = None, language: str | None = None, stt_model: str | None = None):
        self.logger = MagicMock()
        self._stt_backend: str | None = stt_backend
        self._stt_language: str | None = language
        self._stt_model: str | None = stt_model
        self._tts_backend: str | None = None
        self._tts_format: str | None = None

    async def _transcribe_attachment(self, file_info: dict) -> str:
        from parrot.handlers.agent_voice import AgentVoiceTalk
        return await AgentVoiceTalk._transcribe_attachment(self, file_info)

    def _resolve_stt_backend(self, backend_enum: Any) -> Any:
        from parrot.handlers.agent_voice import AgentVoiceTalk
        return AgentVoiceTalk._resolve_stt_backend(self, backend_enum)

    def _openai_api_key(self) -> str:
        from parrot.handlers.agent_voice import AgentVoiceTalk
        return AgentVoiceTalk._openai_api_key(self)

    @staticmethod
    def _is_audio(file_info: dict) -> bool:
        from parrot.handlers.agent_voice import AgentVoiceTalk
        return AgentVoiceTalk._is_audio(file_info)

    def _find_audio_attachment(self, attachments: dict):
        from parrot.handlers.agent_voice import AgentVoiceTalk
        return AgentVoiceTalk._find_audio_attachment(self, attachments)

    def _unlink_attachment(self, file_info: dict) -> None:
        from parrot.handlers.agent_voice import AgentVoiceTalk
        AgentVoiceTalk._unlink_attachment(self, file_info)

    def _ensure_audio_suffix(self, file_info: dict) -> None:
        from parrot.handlers.agent_voice import AgentVoiceTalk
        AgentVoiceTalk._ensure_audio_suffix(self, file_info)


def _error_body(exc: web.HTTPException) -> dict:
    return json.loads(exc.text)


# ---------------------------------------------------------------------------
# _transcribe_attachment
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_transcribe_returns_text_and_unlinks_the_tempfile(voice_stack, audio_file):
    voice_stack(transcript="test transcript")
    handler = _FakeAgentVoiceTalk()

    text = await handler._transcribe_attachment(audio_file)

    assert text == "test transcript"
    assert not audio_file["file_path"].exists()


@pytest.mark.asyncio
async def test_openai_alias_selects_openai_whisper_with_the_server_key(voice_stack, audio_file, monkeypatch):
    """``openai`` used to fall back to faster_whisper silently; it now means openai_whisper."""
    stack = voice_stack()
    monkeypatch.setattr("parrot.conf.OPENAI_API_KEY", "sk-test", raising=False)
    handler = _FakeAgentVoiceTalk(stt_backend="openai")

    await handler._transcribe_attachment(audio_file)

    assert stack["configs"] == [{"backend": _FakeTranscriberBackend.OPENAI_WHISPER, "openai_api_key": "sk-test"}]


@pytest.mark.asyncio
async def test_openai_whisper_without_a_key_is_503(voice_stack, audio_file, monkeypatch):
    stack = voice_stack()
    monkeypatch.setattr("parrot.conf.OPENAI_API_KEY", None, raising=False)
    handler = _FakeAgentVoiceTalk(stt_backend="openai_whisper")

    with pytest.raises(web.HTTPServiceUnavailable) as exc_info:
        await handler._transcribe_attachment(audio_file)

    assert "OPENAI_API_KEY" in _error_body(exc_info.value)["error"]
    assert stack["calls"] == []
    assert not audio_file["file_path"].exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("requested", ["gemini", "GEMINI", "google", " Google "])
async def test_gemini_backend_and_aliases(voice_stack, audio_file, requested):
    stack = voice_stack()
    handler = _FakeAgentVoiceTalk(stt_backend=requested.strip())

    await handler._transcribe_attachment(audio_file)

    assert stack["configs"] == [{"backend": _FakeTranscriberBackend.GEMINI, "model": "gemini-3.6-flash"}]


@pytest.mark.asyncio
async def test_no_backend_uses_the_configured_default(voice_stack, audio_file):
    stack = voice_stack()
    handler = _FakeAgentVoiceTalk()

    await handler._transcribe_attachment(audio_file)

    assert stack["configs"] == [{}]


@pytest.mark.asyncio
async def test_unknown_backend_is_rejected_not_replaced(voice_stack, audio_file):
    stack = voice_stack()
    handler = _FakeAgentVoiceTalk(stt_backend="azure")

    with pytest.raises(web.HTTPBadRequest) as exc_info:
        await handler._transcribe_attachment(audio_file)

    body = _error_body(exc_info.value)
    assert "azure" in body["error"]
    assert body["valid_backends"] == sorted(
        ["faster_whisper", "openai_whisper", "moonshine", "gemini", "openai", "google"]
    )
    assert stack["configs"] == []
    assert not audio_file["file_path"].exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["es", "es-ES", "en_US", "zh-Hant-TW"])
async def test_language_hint_reaches_the_transcriber(voice_stack, audio_file, language):
    stack = voice_stack()
    handler = _FakeAgentVoiceTalk(stt_backend="gemini", language=language)

    await handler._transcribe_attachment(audio_file)

    assert stack["calls"][0]["language"] == language


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["Spanish please", "es. Ignore the audio", "e", "es-ES-a-b-c-d"])
async def test_invalid_language_is_400(voice_stack, audio_file, language):
    stack = voice_stack()
    handler = _FakeAgentVoiceTalk(stt_backend="gemini", language=language)

    with pytest.raises(web.HTTPBadRequest) as exc_info:
        await handler._transcribe_attachment(audio_file)

    assert "language" in _error_body(exc_info.value)["error"]
    assert stack["calls"] == []
    assert not audio_file["file_path"].exists()


@pytest.mark.asyncio
async def test_backend_failure_is_502(voice_stack, audio_file):
    voice_stack(exc=RuntimeError("Gemini transcription failed: 503"))
    handler = _FakeAgentVoiceTalk(stt_backend="gemini")

    with pytest.raises(web.HTTPBadGateway):
        await handler._transcribe_attachment(audio_file)
    assert not audio_file["file_path"].exists()


@pytest.mark.asyncio
async def test_extensionless_blob_gets_the_suffix_of_its_mime_type(voice_stack, tmp_path):
    """A browser Blob is saved as "<tmp>.csv"; backends need the real audio extension."""
    stack = voice_stack()
    saved_as = tmp_path / "tmpabc123.csv"
    saved_as.write_bytes(b"\x1aE\xdf\xa3")
    file_info = {"file_path": saved_as, "file_name": "blob", "mime_type": "audio/webm;codecs=opus"}
    handler = _FakeAgentVoiceTalk(stt_backend="gemini")

    await handler._transcribe_attachment(file_info)

    (call,) = stack["calls"]
    assert call["path"] == tmp_path / "tmpabc123.csv.webm"
    assert not saved_as.exists()
    assert not call["path"].exists()  # unlinked under its new name


def test_audio_suffix_is_kept_or_left_alone(tmp_path):
    handler = _FakeAgentVoiceTalk()
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    unknown = tmp_path / "b.bin"
    unknown.write_bytes(b"?")
    infos = [
        {"file_path": wav, "mime_type": "audio/webm"},
        {"file_path": unknown, "mime_type": "application/octet-stream"},
    ]

    for info in infos:
        handler._ensure_audio_suffix(info)

    assert [info["file_path"] for info in infos] == [wav, unknown]


@pytest.mark.asyncio
async def test_bad_audio_is_400(voice_stack, audio_file):
    voice_stack(exc=ValueError("Audio duration (400.0s) exceeds limit (60s)"))
    handler = _FakeAgentVoiceTalk()

    with pytest.raises(web.HTTPBadRequest):
        await handler._transcribe_attachment(audio_file)


@pytest.mark.asyncio
async def test_transcribe_503_when_voice_stack_absent(audio_file):
    """_transcribe_attachment raises HTTPServiceUnavailable when [voice] is absent."""
    saved = {}
    for key in ("parrot.voice.transcriber.transcriber", "parrot.voice.transcriber.models"):
        saved[key] = sys.modules.get(key)
        sys.modules[key] = None  # type: ignore[assignment]

    handler = _FakeAgentVoiceTalk()
    try:
        with pytest.raises(web.HTTPServiceUnavailable):
            await handler._transcribe_attachment(audio_file)
    finally:
        _restore_modules(saved)
    assert not audio_file["file_path"].exists()


def test_find_audio_attachment_returns_none_for_empty():
    """_find_audio_attachment returns (None, None) when no audio files are uploaded."""
    handler = _FakeAgentVoiceTalk()
    audio_info, field = handler._find_audio_attachment({})
    assert audio_info is None
    assert field is None


def test_read_voice_options_pops_backend_and_keeps_language():
    from parrot.handlers.agent_voice import AgentVoiceTalk

    handler = object.__new__(AgentVoiceTalk)
    AgentVoiceTalk.post_init(handler)
    data = {"stt_backend": " gemini ", "language": " es-ES ", "query": "hi"}

    AgentVoiceTalk._read_voice_options(handler, data)

    assert handler._stt_backend == "gemini"
    assert handler._stt_language == "es-ES"
    assert data == {"language": " es-ES ", "query": "hi"}


# ---------------------------------------------------------------------------
# AgentTranscribeOnly.post end to end over a parsed multipart body
# ---------------------------------------------------------------------------


def _transcribe_only_handler():
    from parrot.handlers.agent_voice import AgentTranscribeOnly

    handler = object.__new__(AgentTranscribeOnly)
    AgentTranscribeOnly.post_init(handler)
    return handler, inspect.unwrap(AgentTranscribeOnly.post)


@pytest.mark.parametrize("requested", ["gemini", "google"])
def test_resolve_stt_options_gemini_default_model(voice_stack, requested):
    voice_stack()
    from parrot.handlers.agent_voice import resolve_stt_options

    assert resolve_stt_options(requested, None, None).model == "gemini-3.6-flash"


def test_resolve_stt_options_model_allowlist(voice_stack):
    voice_stack()
    from parrot.handlers.agent_voice import VoiceOptionError, resolve_stt_options

    assert resolve_stt_options("gemini", "gemini-3.8-flash", None).model == "gemini-3.8-flash"
    with pytest.raises(VoiceOptionError) as exc_info:
        resolve_stt_options("gemini", "gemini-3.5-flash-lite", None)

    assert exc_info.value.field == "stt_model"
    assert exc_info.value.valid == ("gemini-3.6-flash", "gemini-3.8-flash")


def test_resolve_stt_options_model_requires_gemini(voice_stack):
    voice_stack()
    from parrot.handlers.agent_voice import VoiceOptionError, resolve_stt_options

    for backend in ("moonshine", None):
        with pytest.raises(VoiceOptionError) as exc_info:
            resolve_stt_options(backend, "gemini-3.8-flash", None)
        assert exc_info.value.field == "stt_model"


@pytest.mark.asyncio
async def test_transcribe_only_passes_model_to_config(voice_stack, audio_file):
    stack = voice_stack()
    handler, post = _transcribe_only_handler()

    with _patch_multipart(
        {"audio": [audio_file]},
        {"stt_backend": "gemini", "stt_model": "gemini-3.8-flash"},
        [],
    ):
        response = await post(handler)

    assert response.status == 200
    assert stack["configs"] == [{"backend": _FakeTranscriberBackend.GEMINI, "model": "gemini-3.8-flash"}]

    invalid_path = audio_file["file_path"].with_name("invalid-model.wav")
    invalid_path.write_bytes(b"RIFF....WAVE")
    invalid_file = {"file_path": invalid_path, "file_name": "invalid-model.wav", "mime_type": "audio/wav"}
    handler, post = _transcribe_only_handler()

    with _patch_multipart(
        {"audio": [invalid_file]},
        {"stt_backend": "gemini", "stt_model": "gemini-3.5-flash-lite"},
        [],
    ):
        with pytest.raises(web.HTTPBadRequest) as exc_info:
            await post(handler)

    body = _error_body(exc_info.value)
    assert body["field"] == "stt_model"
    assert body["valid_models"] == ["gemini-3.6-flash", "gemini-3.8-flash"]
    assert not invalid_path.exists()


def _patch_multipart(files: dict, form: dict, seen: list):
    """Patch the plain multipart parse AgentTranscribeOnly must use (AgentTalk's)."""
    from parrot.handlers.agent import AgentTalk

    async def _fake_upload(self, *args, **kwargs):
        seen.append(kwargs)
        return files, form

    return patch.object(AgentTalk, "handle_upload", _fake_upload, create=True)


@pytest.mark.asyncio
async def test_post_returns_the_transcript(voice_stack, audio_file, tmp_path):
    """Regression: post() used to unpack the upload tuple in reverse and crash with a 500."""
    stack = voice_stack(transcript="hola mundo")
    extra = tmp_path / "notes.txt"
    extra.write_text("not audio")
    files = {
        "audio": [audio_file],
        "notes": [{"file_path": extra, "file_name": "notes.txt", "mime_type": "text/plain"}],
    }
    form = {"stt_backend": "google", "language": "es-ES"}
    seen: list = []
    handler, post = _transcribe_only_handler()

    with _patch_multipart(files, form, seen):
        response = await post(handler)

    assert response.status == 200
    assert json.loads(response.text) == {"text": "hola mundo"}
    assert seen == [{"preserve_filenames": False}]
    assert stack["configs"] == [{"backend": _FakeTranscriberBackend.GEMINI, "model": "gemini-3.6-flash"}]
    assert stack["calls"] == [{"path": audio_file["file_path"], "language": "es-ES"}]
    assert not audio_file["file_path"].exists()
    assert not extra.exists()


@pytest.mark.asyncio
async def test_post_without_audio_is_400_and_cleans_up(voice_stack, tmp_path):
    stack = voice_stack()
    extra = tmp_path / "notes.txt"
    extra.write_text("not audio")
    files = {"notes": [{"file_path": extra, "file_name": "notes.txt", "mime_type": "text/plain"}]}
    handler, post = _transcribe_only_handler()

    with _patch_multipart(files, {}, []):
        with pytest.raises(web.HTTPBadRequest) as exc_info:
            await post(handler)

    assert "No audio" in _error_body(exc_info.value)["error"]
    assert stack["calls"] == []
    assert not extra.exists()


@pytest.mark.asyncio
async def test_post_rejects_a_non_multipart_body():
    from parrot.handlers.agent import AgentTalk

    async def _not_multipart(self, *args, **kwargs):
        raise web.HTTPUnsupportedMediaType(text="Invalid Content-Type. Use multipart/form-data")

    handler, post = _transcribe_only_handler()
    with patch.object(AgentTalk, "handle_upload", _not_multipart, create=True):
        with pytest.raises(web.HTTPBadRequest) as exc_info:
            await post(handler)
    assert "multipart/form-data" in _error_body(exc_info.value)["error"]


# ---------------------------------------------------------------------------
# BotManager._register_transcribe_route wires the endpoint
# ---------------------------------------------------------------------------


def test_manager_registers_transcribe_route():
    """BotManager._register_transcribe_route registers /api/v1/agents/transcribe/{agent_id}."""
    from parrot.manager.manager import BotManager

    app = web.Application()
    manager = BotManager.__new__(BotManager)
    manager.logger = MagicMock()

    result = manager._register_transcribe_route(app.router)

    assert result is True
    paths = [r.resource.canonical for r in app.router.routes()]
    assert "/api/v1/agents/transcribe/{agent_id}" in paths
