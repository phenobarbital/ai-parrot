"""Tests for LyriaMusicHandler and MusicGenerationRequest (Lyria 3.5 / 3 Pro / 3 Clip / RealTime)."""

from __future__ import annotations

import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from parrot.clients.google.lyria import LyriaStreamEvent
from parrot.models import AIMessage, CompletionUsage
from parrot.models.google import (
    LyriaAudioMimeType,
    LyriaModel,
    LyriaMusicMode,
    LyriaScale,
    MusicGenerationRequest,
    MusicGenre,
    MusicMood,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def music_payload() -> dict:
    """Valid full payload for music generation."""
    return {
        "prompt": "Relaxing lo-fi beats for a rainy afternoon",
        "genre": "Lo-Fi Hip Hop",
        "mood": "Chill",
        "bpm": 85,
        "temperature": 1.0,
        "density": 0.4,
        "brightness": 0.3,
        "timeout": 60,
    }


@pytest.fixture
def handler():
    """Create a LyriaMusicHandler with mocked BaseView internals."""
    from parrot.handlers.lyria_music import LyriaMusicHandler

    h = LyriaMusicHandler.__new__(LyriaMusicHandler)
    h.logger = MagicMock()
    h._request = MagicMock()
    h.error = MagicMock(
        side_effect=lambda msg, status=400: _make_response(body=msg, status=status, content_type="application/json")
    )
    h.json_response = MagicMock(
        side_effect=lambda data, **kw: _make_response(body=data, status=200, content_type="application/json")
    )
    return h


def _make_response(body, status=200, content_type="application/json"):
    """Build a lightweight fake web.Response-like object."""
    resp = MagicMock()
    resp.status = status
    resp.body = body
    resp.content_type = content_type
    return resp


def _make_mock_client_cm(mock_client_instance: MagicMock) -> MagicMock:
    mock_client_instance.__aenter__ = AsyncMock(return_value=mock_client_instance)
    mock_client_instance.__aexit__ = AsyncMock(return_value=False)
    return mock_client_instance


# ---------------------------------------------------------------------------
# 1. Model validation tests
# ---------------------------------------------------------------------------


class TestMusicGenerationRequestModel:
    """Pydantic model tests for MusicGenerationRequest."""

    def test_model_valid_minimal(self):
        """MusicGenerationRequest with only a prompt succeeds."""
        req = MusicGenerationRequest(prompt="test music")
        assert req.prompt == "test music"
        assert req.bpm == 90
        assert req.temperature == 1.0
        assert req.density == 0.5
        assert req.brightness == 0.5
        assert req.timeout == 300
        assert req.genre is None
        assert req.mood is None

    def test_model_missing_prompt(self):
        """Missing prompt raises ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            MusicGenerationRequest()  # type: ignore[call-arg]
        assert "prompt" in str(exc_info.value)

    def test_model_bpm_out_of_range(self):
        """BPM outside 60–200 raises ValidationError."""
        with pytest.raises(ValidationError):
            MusicGenerationRequest(prompt="x", bpm=250)
        with pytest.raises(ValidationError):
            MusicGenerationRequest(prompt="x", bpm=10)

    def test_model_temperature_out_of_range(self):
        """Temperature outside 0.0–3.0 raises ValidationError."""
        with pytest.raises(ValidationError):
            MusicGenerationRequest(prompt="x", temperature=5.0)
        with pytest.raises(ValidationError):
            MusicGenerationRequest(prompt="x", temperature=-1.0)

    def test_model_density_out_of_range(self):
        """Density outside 0.0–1.0 raises ValidationError."""
        with pytest.raises(ValidationError):
            MusicGenerationRequest(prompt="x", density=2.0)

    def test_model_brightness_out_of_range(self):
        """Brightness outside 0.0–1.0 raises ValidationError."""
        with pytest.raises(ValidationError):
            MusicGenerationRequest(prompt="x", brightness=1.5)

    def test_model_json_schema(self):
        """JSON schema includes core and extended Lyria 3.5 / RealTime properties."""
        schema = MusicGenerationRequest.model_json_schema()
        props = set(schema["properties"].keys())
        required_core = {
            "prompt",
            "model",
            "genre",
            "mood",
            "bpm",
            "temperature",
            "density",
            "brightness",
            "timeout",
            "lyrics",
            "instrumental",
            "scale",
            "guidance",
            "audio_format",
            "previous_interaction_id",
        }
        assert required_core.issubset(props)

    def test_model_full_payload(self, music_payload):
        """Full payload constructs successfully with all fields."""
        req = MusicGenerationRequest(**music_payload)
        assert req.prompt == music_payload["prompt"]
        assert req.genre == MusicGenre.LO_FI_HIP_HOP
        assert req.mood == MusicMood.CHILL
        assert req.bpm == 85


# ---------------------------------------------------------------------------
# 2. Handler POST tests (Lyria 3.5 Interactions + Lyria RealTime)
# ---------------------------------------------------------------------------


class TestLyriaMusicHandlerPost:
    """Tests for LyriaMusicHandler.post()."""

    @pytest.mark.asyncio
    async def test_post_lyria_3_5_audio_download(self, handler, music_payload):
        """Default POST uses lyria-3.5 Interactions API and returns binary MP3 with headers."""
        handler.request.json = AsyncMock(return_value={**music_payload, "model": "lyria-3.5"})

        audio_bytes = b"MP3_BINARY_CONTENT"
        fake_msg = AIMessage(
            input=music_payload["prompt"],
            output=SimpleNamespace(),
            response="[Verse]\nRainy afternoon",
            data={"audio_base64": base64.b64encode(audio_bytes).decode("ascii"), "mime_type": "audio/mp3"},
            model="lyria-3.5",
            provider="google",
            usage=CompletionUsage(total_tokens=10),
            metadata={
                "lyria": {
                    "interaction_id": "inter-h-1",
                    "mime_type": "audio/mp3",
                    "size_bytes": len(audio_bytes),
                    "lyrics": "[Verse]\nRainy afternoon",
                }
            },
        )
        mock_client = _make_mock_client_cm(MagicMock())
        mock_client.generate_music = AsyncMock(return_value=fake_msg)

        with (
            patch("parrot.clients.google.GoogleGenAIClient", return_value=mock_client),
            patch("parrot.handlers.lyria_music.web.Response") as MockResponse,
        ):
            mock_resp = MagicMock(status=200)
            MockResponse.return_value = mock_resp
            result = await handler.post()

        assert result is mock_resp
        kwargs = MockResponse.call_args.kwargs
        assert kwargs["body"] == audio_bytes
        assert kwargs["content_type"] == "audio/mp3"
        assert kwargs["headers"]["X-Lyria-Model"] == "lyria-3.5"
        assert kwargs["headers"]["X-Lyria-Interaction-Id"] == "inter-h-1"
        assert kwargs["headers"]["Content-Length"] == str(len(audio_bytes))

    @pytest.mark.asyncio
    async def test_post_lyria_3_clip_json_metadata(self, handler, music_payload):
        """POST with response_type='json' returns lyrics, interaction_id, and metadata."""
        handler.request.json = AsyncMock(
            return_value={
                **music_payload,
                "model": "lyria-3-clip-preview",
                "response_type": "json",
                "as_base64": True,
            }
        )
        fake_msg = AIMessage(
            input=music_payload["prompt"],
            output=SimpleNamespace(),
            response="[Hook]\nShort clip",
            data={"audio_base64": "QUFB", "mime_type": "audio/mp3"},
            model="lyria-3-clip-preview",
            provider="google",
            usage=CompletionUsage(total_tokens=5),
            metadata={
                "lyria": {
                    "status": "completed",
                    "interaction_id": "inter-clip-9",
                    "file_path": "/tmp/clip.mp3",
                    "mime_type": "audio/mp3",
                    "size_bytes": 3,
                    "duration_seconds": 30.0,
                    "lyrics": "[Hook]\nShort clip",
                }
            },
        )
        mock_client = _make_mock_client_cm(MagicMock())
        mock_client.generate_music = AsyncMock(return_value=fake_msg)

        with patch("parrot.clients.google.GoogleGenAIClient", return_value=mock_client):
            await handler.post()

        handler.json_response.assert_called_once()
        payload = handler.json_response.call_args[0][0]
        assert payload["model"] == "lyria-3-clip-preview"
        assert payload["interaction_id"] == "inter-clip-9"
        assert payload["duration_seconds"] == 30.0
        assert payload["lyrics"] == "[Hook]\nShort clip"
        assert payload["audio_base64"] == "QUFB"

    @pytest.mark.asyncio
    async def test_post_lyria_3_5_interactions_stream(self, handler, music_payload):
        """POST with stream=True on lyria-3.5 streams audio chunks from Interactions SSE."""
        handler.request.json = AsyncMock(return_value={**music_payload, "model": "lyria-3.5", "stream": True})

        mock_stream = AsyncMock()
        mock_stream.prepare = AsyncMock()
        mock_stream.write = AsyncMock()
        mock_stream.write_eof = AsyncMock()

        async def _fake_sse(**kwargs):
            yield LyriaStreamEvent(event_type="text", text="[Verse]")
            yield LyriaStreamEvent(event_type="audio", audio_bytes=b"MP3CHUNK1", mime_type="audio/mp3")
            yield LyriaStreamEvent(event_type="completed", interaction_id="i-1")

        mock_client = _make_mock_client_cm(MagicMock())
        mock_client.generate_music_interactions_stream = _fake_sse

        with (
            patch("parrot.clients.google.GoogleGenAIClient", return_value=mock_client),
            patch("parrot.handlers.lyria_music.web.StreamResponse", return_value=mock_stream),
        ):
            result = await handler.post()

        assert result is mock_stream
        mock_stream.write.assert_awaited_once_with(b"MP3CHUNK1")
        mock_stream.write_eof.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_post_realtime_stream_writes_wav_header_and_pcm(self, handler, music_payload):
        """POST with model='lyria-realtime-exp' and stream=True writes WAV header + PCM chunks."""
        handler.request.json = AsyncMock(return_value={**music_payload, "model": "lyria-realtime-exp", "stream": True})

        mock_stream = AsyncMock()
        mock_stream.prepare = AsyncMock()
        mock_stream.write = AsyncMock()
        mock_stream.write_eof = AsyncMock()

        audio_chunk = b"\x00\x01\x02\x03"

        async def mock_generate_stream(**kwargs):
            yield audio_chunk

        mock_client = _make_mock_client_cm(MagicMock())
        mock_client.generate_music_stream = mock_generate_stream

        with (
            patch("parrot.clients.google.GoogleGenAIClient", return_value=mock_client),
            patch("parrot.handlers.lyria_music.web.StreamResponse", return_value=mock_stream),
        ):
            result = await handler.post()

        assert result is mock_stream
        mock_stream.prepare.assert_awaited_once_with(handler.request)
        assert mock_stream.write.await_count == 2
        header_written = mock_stream.write.await_args_list[0][0][0]
        assert header_written[:4] == b"RIFF"
        assert mock_stream.write.await_args_list[1][0][0] == audio_chunk
        mock_stream.write_eof.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_post_realtime_download_returns_valid_wav(self, handler, music_payload):
        """POST with model='lyria-realtime-exp' and stream=False frames PCM as valid WAV."""
        handler.request.json = AsyncMock(return_value={**music_payload, "model": "lyria-realtime-exp", "stream": False})

        async def mock_generate_stream(**kwargs):
            yield b"\x00\x01"
            yield b"\x02\x03"

        mock_client = _make_mock_client_cm(MagicMock())
        mock_client.generate_music_stream = mock_generate_stream

        with (
            patch("parrot.clients.google.GoogleGenAIClient", return_value=mock_client),
            patch("parrot.handlers.lyria_music.web.Response") as MockResponse,
        ):
            mock_resp = MagicMock(status=200)
            MockResponse.return_value = mock_resp
            result = await handler.post()

        assert result is mock_resp
        call_kwargs = MockResponse.call_args.kwargs
        assert call_kwargs["content_type"] == "audio/wav"
        assert call_kwargs["body"][:4] == b"RIFF"
        assert len(call_kwargs["body"]) == 44 + 4
        assert call_kwargs["headers"]["Content-Length"] == "48"

    @pytest.mark.asyncio
    async def test_post_invalid_payload(self, handler):
        """POST with missing prompt returns 400."""
        handler.request.json = AsyncMock(return_value={"bpm": 90})

        result = await handler.post()

        handler.error.assert_called_once()
        assert result.status == 400

    @pytest.mark.asyncio
    async def test_post_invalid_json(self, handler):
        """POST with unparseable body returns 400."""
        handler.request.json = AsyncMock(side_effect=Exception("bad json"))

        result = await handler.post()

        handler.error.assert_called_once()
        assert result.status == 400

    @pytest.mark.asyncio
    async def test_post_invalid_bpm(self, handler, music_payload):
        """POST with out-of-range BPM returns 400."""
        music_payload["bpm"] = 999
        handler.request.json = AsyncMock(return_value=music_payload)

        result = await handler.post()

        handler.error.assert_called_once()
        assert result.status == 400

    @pytest.mark.asyncio
    async def test_post_generation_error(self, handler, music_payload):
        """POST returns 500 when music generation raises."""
        handler.request.json = AsyncMock(return_value={**music_payload, "model": "lyria-3.5"})
        handler.error = MagicMock(side_effect=lambda msg, status=400: _make_response(body=msg, status=status))

        mock_client = _make_mock_client_cm(MagicMock())
        mock_client.generate_music = AsyncMock(side_effect=RuntimeError("Lyria API down"))

        with patch("parrot.clients.google.GoogleGenAIClient", return_value=mock_client):
            result = await handler.post()

        assert result.status == 500


# ---------------------------------------------------------------------------
# 3. Handler GET catalog test
# ---------------------------------------------------------------------------


class TestLyriaMusicHandlerGet:
    """Tests for LyriaMusicHandler.get()."""

    @pytest.mark.asyncio
    async def test_get_catalog(self, handler):
        """GET returns JSON with models, genres, moods, scales, modes, parameters, schema."""
        await handler.get()

        handler.json_response.assert_called_once()
        payload = handler.json_response.call_args[0][0]
        assert payload["default_model"] == "lyria-3.5"
        assert set(payload["models"]) == {m.value for m in LyriaModel}
        assert set(payload["scales"]) == {s.value for s in LyriaScale}
        assert set(payload["music_generation_modes"]) == {m.value for m in LyriaMusicMode}
        assert set(payload["audio_mime_types"]) == {mt.value for mt in LyriaAudioMimeType}
        assert "genres" in payload
        assert "moods" in payload
        assert "parameters" in payload
        assert "schema" in payload

    @pytest.mark.asyncio
    async def test_get_catalog_genres_complete(self, handler):
        """GET genres list contains all MusicGenre enum values."""
        await handler.get()
        payload = handler.json_response.call_args[0][0]
        assert set(payload["genres"]) == {g.value for g in MusicGenre}

    @pytest.mark.asyncio
    async def test_get_catalog_moods_complete(self, handler):
        """GET moods list contains all MusicMood enum values."""
        await handler.get()
        payload = handler.json_response.call_args[0][0]
        assert set(payload["moods"]) == {m.value for m in MusicMood}

    @pytest.mark.asyncio
    async def test_get_catalog_parameters(self, handler):
        """GET parameters include bpm, temperature, density, brightness, timeout."""
        await handler.get()
        payload = handler.json_response.call_args[0][0]
        assert set(payload["parameters"].keys()) == {"bpm", "temperature", "density", "brightness", "timeout"}

    @pytest.mark.asyncio
    async def test_get_catalog_parameter_ranges(self, handler):
        """GET parameter ranges match Pydantic field constraints."""
        await handler.get()
        params = handler.json_response.call_args[0][0]["parameters"]
        assert params["bpm"]["min"] == 60
        assert params["bpm"]["max"] == 200
        assert params["bpm"]["default"] == 90


# ---------------------------------------------------------------------------
# 4. Schema helper test
# ---------------------------------------------------------------------------


class TestSchemaHelper:
    """Test GoogleGenerationHelper.list_schemas includes music schema."""

    def test_schema_helper_includes_music(self):
        """list_schemas() dict has 'music_generation_request' key."""
        from parrot.handlers.google_generation import GoogleGenerationHelper

        schemas = GoogleGenerationHelper.list_schemas()
        assert "music_generation_request" in schemas

    def test_schema_helper_music_schema_has_properties(self):
        """Music schema in list_schemas() contains core and extended properties."""
        from parrot.handlers.google_generation import GoogleGenerationHelper

        schemas = GoogleGenerationHelper.list_schemas()
        props = set(schemas["music_generation_request"]["properties"].keys())
        expected = {
            "prompt",
            "model",
            "genre",
            "mood",
            "bpm",
            "temperature",
            "density",
            "brightness",
            "timeout",
            "lyrics",
        }
        assert expected.issubset(props)
