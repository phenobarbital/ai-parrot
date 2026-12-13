"""Gemini transcription backend and language-tag handling across the STT backends."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from parrot.voice.transcriber import GeminiTranscriberBackend
from parrot.voice.transcriber.backend import AbstractTranscriberBackend, primary_language_subtag
from parrot.voice.transcriber.faster_whisper_backend import FasterWhisperBackend
from parrot.voice.transcriber.models import (
    TranscriberBackend,
    TranscriptionResult,
    VoiceTranscriberConfig,
)
from parrot.voice.transcriber.openai_backend import OpenAIWhisperBackend
from parrot.voice.transcriber.transcriber import VoiceTranscriber


class _FakeGoogleClient:
    """Records ``transcribe_audio`` calls and returns a canned ``AIMessage``-like object."""

    def __init__(self, output="hola mundo", exc: Exception | None = None):
        self.calls: list[tuple[Path, dict]] = []
        self.output = output
        self.exc = exc
        self.close = AsyncMock()

    async def transcribe_audio(self, audio, **kwargs):
        self.calls.append((audio, kwargs))
        if self.exc is not None:
            raise self.exc
        return SimpleNamespace(output=self.output)


@pytest.fixture
def audio_file(tmp_path: Path) -> Path:
    path = tmp_path / "clip.wav"
    path.write_bytes(b"RIFF....WAVE")
    return path


@pytest.mark.parametrize(
    ("value", "expected"),
    [("es-ES", "es"), ("en_US", "en"), ("ES", "es"), ("zh-Hant-TW", "zh"), (" pt ", "pt"), ("", None), (None, None)],
)
def test_primary_language_subtag(value, expected):
    assert primary_language_subtag(value) == expected


def test_gemini_is_a_transcriber_backend():
    assert TranscriberBackend("gemini") is TranscriberBackend.GEMINI
    config = VoiceTranscriberConfig(backend="gemini", model="gemini-3.8-flash")
    assert config.backend is TranscriberBackend.GEMINI
    assert config.model == "gemini-3.8-flash"
    assert issubclass(GeminiTranscriberBackend, AbstractTranscriberBackend)


def test_voice_transcriber_builds_gemini_backend_with_configured_model():
    transcriber = VoiceTranscriber(VoiceTranscriberConfig(backend=TranscriberBackend.GEMINI, model="gemini-x"))
    backend = transcriber._get_backend()
    assert isinstance(backend, GeminiTranscriberBackend)
    assert backend.model == "gemini-x"


@pytest.mark.asyncio
async def test_transcribe_passes_language_and_model(audio_file):
    client = _FakeGoogleClient(output="  hola mundo  ")
    backend = GeminiTranscriberBackend(client=client, model="gemini-x")

    result = await backend.transcribe(audio_file, language="es-ES")

    assert isinstance(result, TranscriptionResult)
    assert result.text == "hola mundo"
    assert result.language == "es"
    assert result.duration_seconds == 0.0
    assert client.calls == [(audio_file, {"language": "es-ES", "model": "gemini-x"})]


@pytest.mark.asyncio
async def test_transcribe_without_hint_reports_undetermined_language(audio_file):
    client = _FakeGoogleClient(output="")
    backend = GeminiTranscriberBackend(client=client)

    result = await backend.transcribe(audio_file)

    assert result.text == ""
    assert result.language == "und"
    # No model configured: the client method's own default applies.
    assert client.calls == [(audio_file, {"language": None})]


@pytest.mark.asyncio
async def test_transcribe_missing_file(tmp_path):
    backend = GeminiTranscriberBackend(client=_FakeGoogleClient())
    with pytest.raises(FileNotFoundError):
        await backend.transcribe(tmp_path / "missing.wav")


@pytest.mark.asyncio
async def test_provider_error_becomes_runtime_error(audio_file):
    backend = GeminiTranscriberBackend(client=_FakeGoogleClient(exc=ConnectionError("503 from Gemini")))
    with pytest.raises(RuntimeError, match="Gemini transcription failed"):
        await backend.transcribe(audio_file)


@pytest.mark.asyncio
async def test_invalid_input_stays_a_value_error(audio_file):
    backend = GeminiTranscriberBackend(client=_FakeGoogleClient(exc=ValueError("Invalid language tag")))
    with pytest.raises(ValueError, match="Invalid language tag"):
        await backend.transcribe(audio_file, language="es")


@pytest.mark.asyncio
async def test_close_leaves_an_injected_client_open():
    client = _FakeGoogleClient()
    backend = GeminiTranscriberBackend(client=client)
    await backend.close()
    client.close.assert_not_awaited()


@pytest.mark.asyncio
async def test_close_closes_a_client_it_created(audio_file):
    google_clients = pytest.importorskip("parrot.clients.google")
    created = _FakeGoogleClient()
    backend = GeminiTranscriberBackend(api_key="k")
    with patch.object(google_clients, "GoogleGenAIClient", return_value=created) as factory:
        await backend.transcribe(audio_file)
    factory.assert_called_once_with(api_key="k")
    await backend.close()
    created.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_faster_whisper_receives_the_primary_subtag(audio_file):
    backend = FasterWhisperBackend()
    seen: list = []

    def _fake_sync(_path, language):
        seen.append(language)
        return TranscriptionResult(
            text="hola", language="es", duration_seconds=1.0, confidence=0.9, processing_time_ms=0
        )

    backend._transcribe_sync = _fake_sync
    await backend.transcribe(audio_file, language="es-ES")
    assert seen == ["es"]


@pytest.mark.asyncio
async def test_openai_whisper_sends_an_iso_code(audio_file):
    response = AsyncMock()
    response.status = 200
    response.json = AsyncMock(return_value={"text": "hola", "languages": [{"code": "es"}]})
    session = MagicMock()
    session.closed = False
    session.post = MagicMock(return_value=AsyncMock())
    session.post.return_value.__aenter__.return_value = response

    backend = OpenAIWhisperBackend(api_key="sk-test")
    backend._session = session
    with patch("parrot.voice.transcriber.openai_backend.aiohttp.FormData") as form_cls:
        await backend.transcribe(audio_file, language="es-ES")

    fields = {call.args[0]: call.args[1] for call in form_cls.return_value.add_field.call_args_list}
    assert fields["language"] == "es"
