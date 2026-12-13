"""Comprehensive unit and SDK contract tests for Google Lyria (3.5, 3 Pro, 3 Clip, RealTime, Batch)."""

from __future__ import annotations

import base64
import io
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from PIL import Image

from parrot.clients.google import GoogleGenAIClient, GoogleModel, LyriaLiveSession, LyriaStreamEvent
from parrot.clients.google.lyria import (
    LYRIA_CLIP_DURATION_SECONDS,
    LYRIA_CLIP_MODEL,
    LYRIA_DEFAULT_MODEL,
    LYRIA_PRO_MODEL,
    LYRIA_REALTIME_MODEL,
    build_interactions_input,
    build_live_music_config,
    build_wav_header,
    compose_lyria_prompt,
    extract_interaction_audio_and_text,
    normalize_weighted_prompts,
    parse_interactions_sse_event,
    pcm_to_wav_bytes,
)
from parrot.models import AIMessage
from parrot.models.google import (
    LyriaAudioFormat,
    LyriaAudioMimeType,
    LyriaGenerationRequest,
    LyriaGenerationResult,
    LyriaModel,
    LyriaMusicMode,
    LyriaScale,
    LyriaWeightedPrompt,
    MusicGenre,
    MusicMood,
)

# ---------------------------------------------------------------------------
# Helpers & Fixtures
# ---------------------------------------------------------------------------


def _make_interaction(
    *,
    audio_bytes: bytes = b"ID3fake-mp3-audio-payload",
    mime_type: str = "audio/mp3",
    lyrics: str | None = "[Verse 1]\nNeon lights under rain",
    interaction_id: str = "inter-lyria-001",
    status: str = "completed",
    sample_rate: int = 44100,
    channels: int = 2,
    uri: str | None = None,
    use_steps_only: bool = False,
    errors: list[Any] | None = None,
) -> SimpleNamespace:
    audio_content = SimpleNamespace(
        type="audio",
        data=base64.b64encode(audio_bytes).decode("ascii") if audio_bytes is not None and uri is None else None,
        uri=uri,
        mime_type=mime_type,
        sample_rate=sample_rate,
        channels=channels,
    )
    usage = SimpleNamespace(
        total_input_tokens=42,
        total_output_tokens=512,
        total_tokens=554,
    )
    if use_steps_only:
        step_content = [audio_content]
        if lyrics:
            step_content.append(SimpleNamespace(type="text", text=lyrics))
        return SimpleNamespace(
            id=interaction_id,
            status=status,
            output_audio=None,
            output_text=None,
            steps=[SimpleNamespace(type="model_output", content=step_content)],
            errors=errors,
            usage=usage,
        )
    return SimpleNamespace(
        id=interaction_id,
        status=status,
        output_audio=audio_content if status == "completed" else None,
        output_text=lyrics,
        steps=[],
        errors=errors,
        usage=usage,
    )


@pytest.fixture
def google_client() -> GoogleGenAIClient:
    """Create a GoogleGenAIClient without touching real network or credentials."""
    with patch("parrot.clients.google.client.genai.Client"):
        c = GoogleGenAIClient(api_key="test-api-key")
        c.logger = MagicMock()
        return c


def _make_mock_sdk_client(interaction_or_side_effect: Any) -> MagicMock:
    sdk = MagicMock()
    sdk.aio = MagicMock()
    sdk.aio.aclose = AsyncMock()
    sdk.aio.interactions = MagicMock()
    if callable(interaction_or_side_effect):
        sdk.aio.interactions.create = AsyncMock(side_effect=interaction_or_side_effect)
    else:
        sdk.aio.interactions.create = AsyncMock(return_value=interaction_or_side_effect)
    sdk.aio.interactions.get = AsyncMock(return_value=interaction_or_side_effect)
    return sdk


# ---------------------------------------------------------------------------
# 1. SDK Contract Tests (against installed google-genai 3.x)
# ---------------------------------------------------------------------------


class TestLyriaSDKContract:
    """Verify our enums and payload shapes match the installed google-genai SDK."""

    def test_interactions_model_literal_contains_lyria_3_family(self):
        from typing import get_args

        from google.genai import interactions

        model_annotation = interactions.Interaction.model_fields["model"].annotation
        # Flatten Union / Literal args to verify wire model IDs
        text_repr = str(model_annotation)
        assert "lyria-3.5" in text_repr
        assert "lyria-3-pro-preview" in text_repr
        assert "lyria-3-clip-preview" in text_repr
        assert get_args(model_annotation)  # sanity check

    def test_audio_response_format_contract(self):
        from google.genai import interactions

        fmt = LyriaAudioFormat(
            mime_type=LyriaAudioMimeType.WAV,
            sample_rate=48000,
            bit_rate=320000,
            delivery="inline",
        )
        sdk_fmt = interactions.AudioResponseFormat(**fmt.to_response_format())
        assert sdk_fmt.type == "audio"
        assert sdk_fmt.mime_type == "audio/wav"
        assert sdk_fmt.sample_rate == 48000
        assert sdk_fmt.bit_rate == 320000
        assert sdk_fmt.delivery == "inline"

    def test_live_music_scale_and_mode_enums_match_sdk(self):
        from google.genai import types

        sdk_scales = {s.value for s in types.Scale}
        parrot_scales = {s.value for s in LyriaScale}
        assert parrot_scales == sdk_scales

        sdk_modes = {m.value for m in types.MusicGenerationMode}
        parrot_modes = {m.value for m in LyriaMusicMode}
        assert parrot_modes == sdk_modes

    def test_live_music_generation_config_accepts_all_fields(self):
        cfg = build_live_music_config(
            bpm=128,
            temperature=1.2,
            density=0.7,
            brightness=0.6,
            guidance=4.5,
            top_k=40,
            seed=99,
            scale=LyriaScale.D_MAJOR_B_MINOR,
            mute_bass=False,
            mute_drums=True,
            only_bass_and_drums=False,
            music_generation_mode=LyriaMusicMode.QUALITY,
        )
        assert cfg.bpm == 128
        assert cfg.guidance == 4.5
        assert cfg.top_k == 40
        assert cfg.seed == 99
        assert cfg.scale.value == "D_MAJOR_B_MINOR"
        assert cfg.mute_drums is True
        assert cfg.music_generation_mode.value == "QUALITY"

    def test_google_model_enum_exposes_lyria_variants(self):
        assert GoogleModel.LYRIA_3_5.value == "lyria-3.5"
        assert GoogleModel.LYRIA.value == "lyria-3.5"
        assert GoogleModel.LYRIA_3_PRO.value == "lyria-3-pro-preview"
        assert GoogleModel.LYRIA_3_CLIP.value == "lyria-3-clip-preview"
        assert GoogleModel.LYRIA_CLIP.value == "lyria-3-clip-preview"
        assert GoogleModel.LYRIA_REALTIME.value == "lyria-realtime-exp"


# ---------------------------------------------------------------------------
# 2. Pure Helper Tests (Prompts, Multimodal Inputs, WAV Framing)
# ---------------------------------------------------------------------------


class TestLyriaHelpers:
    """Unit tests for prompt composition, multimodal inputs, and WAV framing."""

    def test_compose_lyria_prompt_full_options(self):
        composed = compose_lyria_prompt(
            "Upbeat synthwave roadtrip anthem",
            genre=MusicGenre.SYNTHPOP,
            mood=MusicMood.UPBEAT,
            bpm=122,
            language="Spanish",
            duration_hint="2 minutes with intro, verse, chorus, outro",
            negative_prompt="heavy metal guitars",
            lyrics="[Verse]\nLuces en la carretera",
            model=LYRIA_DEFAULT_MODEL,
        )
        assert "Upbeat synthwave roadtrip anthem" in composed
        assert "Genre: Synthpop" in composed
        assert "Mood: Upbeat" in composed
        assert "Tempo: 122 BPM" in composed
        assert "Language: Spanish" in composed
        assert "Duration / Structure: 2 minutes" in composed
        assert "Avoid: heavy metal guitars" in composed
        assert "Lyrics:\n[Verse]\nLuces en la carretera" in composed

    def test_compose_lyria_prompt_instrumental_omits_lyrics(self):
        composed = compose_lyria_prompt(
            "Warm ambient strings",
            instrumental=True,
            lyrics="Should be ignored",
        )
        assert "Instrumental only, no vocals" in composed
        assert "Should be ignored" not in composed

    def test_compose_lyria_prompt_clip_ignores_duration_hint(self):
        composed = compose_lyria_prompt(
            "Energetic loop",
            duration_hint="3 minutes",
            model=LYRIA_CLIP_MODEL,
        )
        assert "3 minutes" not in composed

    @pytest.mark.asyncio
    async def test_build_interactions_input_text_only(self):
        out = await build_interactions_input("Simple piano ballad")
        assert out == "Simple piano ballad"

    @pytest.mark.asyncio
    async def test_build_interactions_input_multimodal(self, tmp_path: Path):
        img_path = tmp_path / "cover.png"
        pil_img = Image.new("RGB", (8, 8), color="blue")
        pil_img.save(img_path)

        data_uri = "data:image/jpeg;base64," + base64.b64encode(b"jpgbytes").decode("ascii")
        blocks = await build_interactions_input(
            "Moody ocean soundtrack",
            reference_images=[
                img_path,
                pil_img,
                "https://example.com/mood.jpg",
                data_uri,
                b"rawpngbytes",
            ],
        )
        assert isinstance(blocks, list)
        assert len(blocks) == 6
        assert blocks[0] == {"type": "text", "text": "Moody ocean soundtrack"}
        assert blocks[1]["type"] == "image" and blocks[1]["mime_type"] == "image/png"
        assert blocks[2]["type"] == "image" and blocks[2]["mime_type"] == "image/png"
        assert blocks[3] == {"type": "image", "uri": "https://example.com/mood.jpg"}
        assert blocks[4]["mime_type"] == "image/jpeg"
        assert blocks[5]["type"] == "image" and blocks[5]["data"]

    @pytest.mark.asyncio
    async def test_build_interactions_input_rejects_over_10_images(self):
        with pytest.raises(ValueError, match="at most 10"):
            await build_interactions_input("prompt", reference_images=["https://x/a.png"] * 11)

    @pytest.mark.asyncio
    async def test_build_interactions_input_missing_file_raises(self):
        with pytest.raises(FileNotFoundError):
            await build_interactions_input("prompt", reference_images=["/nonexistent/path/img.png"])

    def test_wav_framing_helpers(self):
        pcm = b"\x00\x01" * 2400  # 1200 stereo frames (25ms @ 48kHz)
        wav_bytes = pcm_to_wav_bytes(pcm, sample_rate=48000, channels=2, sample_width=2)
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            assert wf.getframerate() == 48000
            assert wf.getnchannels() == 2
            assert wf.getsampwidth() == 2
            assert wf.getnframes() == 1200

        header = build_wav_header(sample_rate=48000, channels=2, sample_width=2)
        assert len(header) == 44
        assert header[:4] == b"RIFF"
        assert header[8:12] == b"WAVE"

    def test_normalize_weighted_prompts_accepts_mixed_inputs(self):
        prompts = normalize_weighted_prompts(
            prompt="Deep house",
            genre=MusicGenre.DEEP_HOUSE,
            mood=MusicMood.CHILL,
            weighted_prompts=[
                ("Warm Rhodes chords", 1.5),
                LyriaWeightedPrompt(text="Soft hi-hats", weight=0.4),
                {"text": "Analog bass", "weight": 0.9},
            ],
        )
        assert len(prompts) == 6
        assert prompts[0].text == "Deep house" and prompts[0].weight == 1.0
        assert prompts[3].text == "Warm Rhodes chords" and prompts[3].weight == 1.5
        assert prompts[4].text == "Soft hi-hats" and prompts[4].weight == 0.4


# ---------------------------------------------------------------------------
# 3. GoogleGenAIClient.generate_music (Lyria 3.5 / 3 Pro / 3 Clip)
# ---------------------------------------------------------------------------


class TestGenerateMusicInteractions:
    """Tests for GoogleGenAIClient.generate_music() and generate_music_clip()."""

    @pytest.mark.asyncio
    async def test_generate_music_lyria_3_5_success(self, google_client: GoogleGenAIClient, tmp_path: Path):
        interaction = _make_interaction(
            audio_bytes=b"MP3_LYRIA_3_5_DATA",
            mime_type="audio/mp3",
            lyrics="[Verse]\nElectric dreams\n[Chorus]\nShine on",
            interaction_id="inter-35-abc",
        )
        sdk = _make_mock_sdk_client(interaction)
        google_client.get_client = AsyncMock(return_value=sdk)

        msg = await google_client.generate_music(
            prompt="Dreamy indie pop ballad",
            genre=MusicGenre.INDIE_POP,
            mood=MusicMood.DREAMY,
            bpm=108,
            language="English",
            output_directory=tmp_path,
            as_base64=True,
        )

        assert isinstance(msg, AIMessage)
        assert msg.model == "lyria-3.5"
        assert msg.provider == "google"
        assert isinstance(msg.output, LyriaGenerationResult)
        assert msg.output.interaction_id == "inter-35-abc"
        assert msg.output.mime_type == "audio/mp3"
        assert msg.output.size_bytes == len(b"MP3_LYRIA_3_5_DATA")
        assert msg.output.lyrics == "[Verse]\nElectric dreams\n[Chorus]\nShine on"
        assert msg.response == "[Verse]\nElectric dreams\n[Chorus]\nShine on"
        assert msg.files and msg.files[0].exists()
        assert msg.files[0].suffix == ".mp3"
        assert msg.files[0].read_bytes() == b"MP3_LYRIA_3_5_DATA"
        assert msg.data["audio_base64"] == base64.b64encode(b"MP3_LYRIA_3_5_DATA").decode("ascii")
        assert msg.usage.total_tokens == 554
        assert msg.metadata["interaction_id"] == "inter-35-abc"
        sdk.aio.aclose.assert_awaited_once()

        # Verify wire payload sent to interactions.create
        call_kwargs = sdk.aio.interactions.create.call_args.kwargs
        assert call_kwargs["model"] == "lyria-3.5"
        assert "Dreamy indie pop ballad" in call_kwargs["input"]
        assert "Genre: Indie Pop" in call_kwargs["input"]
        assert "Tempo: 108 BPM" in call_kwargs["input"]

    @pytest.mark.asyncio
    async def test_generate_music_clip_30s(self, google_client: GoogleGenAIClient, tmp_path: Path):
        interaction = _make_interaction(audio_bytes=b"CLIP_30S_MP3", interaction_id="inter-clip-1")
        sdk = _make_mock_sdk_client(interaction)

        msg = await google_client.generate_music_clip(
            prompt="Short funky bass loop",
            instrumental=True,
            output_directory=tmp_path,
            client=sdk,
        )

        assert msg.model == LYRIA_CLIP_MODEL
        assert msg.output.duration_seconds == LYRIA_CLIP_DURATION_SECONDS
        call_kwargs = sdk.aio.interactions.create.call_args.kwargs
        assert call_kwargs["model"] == "lyria-3-clip-preview"
        assert "Instrumental only, no vocals" in call_kwargs["input"]
        # Caller-injected client must NOT be closed
        sdk.aio.aclose.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_generate_music_pro_with_wav_format_and_refinement(
        self, google_client: GoogleGenAIClient, tmp_path: Path
    ):
        interaction = _make_interaction(
            audio_bytes=b"RIFF_WAV_DATA",
            mime_type="audio/wav",
            interaction_id="inter-pro-2",
        )
        sdk = _make_mock_sdk_client(interaction)

        req = LyriaGenerationRequest(
            prompt="Cinematic orchestral crescendo",
            model=LYRIA_PRO_MODEL,
            audio_format=LyriaAudioFormat(mime_type=LyriaAudioMimeType.WAV, sample_rate=48000),
            previous_interaction_id="inter-pro-1",
            temperature=0.8,
            seed=7,
            response_modalities=["audio", "text"],
            system_instruction="Keep dynamics wide and cinematic.",
        )

        msg = await google_client.generate_music(req, output_directory=tmp_path, client=sdk)

        assert msg.model == "lyria-3-pro-preview"
        assert msg.files[0].suffix == ".wav"
        call_kwargs = sdk.aio.interactions.create.call_args.kwargs
        assert call_kwargs["response_format"] == {
            "type": "audio",
            "mime_type": "audio/wav",
            "sample_rate": 48000,
        }
        assert call_kwargs["previous_interaction_id"] == "inter-pro-1"
        assert call_kwargs["response_modalities"] == ["audio", "text"]
        assert call_kwargs["generation_config"] == {"temperature": 0.8, "seed": 7}
        assert call_kwargs["system_instruction"] == "Keep dynamics wide and cinematic."

    @pytest.mark.asyncio
    async def test_generate_music_background_polling(self, google_client: GoogleGenAIClient, tmp_path: Path):
        in_progress = _make_interaction(status="in_progress", interaction_id="inter-bg-1")
        completed = _make_interaction(status="completed", interaction_id="inter-bg-1", audio_bytes=b"BG_AUDIO")
        sdk = _make_mock_sdk_client(in_progress)
        sdk.aio.interactions.get = AsyncMock(side_effect=[in_progress, completed])

        msg = await google_client.generate_music(
            prompt="Ambient space drone",
            background=True,
            poll_interval=0.01,
            output_directory=tmp_path,
            client=sdk,
        )

        assert sdk.aio.interactions.get.await_count == 2
        assert msg.output.status == "completed"
        assert msg.files[0].read_bytes() == b"BG_AUDIO"

    @pytest.mark.asyncio
    async def test_generate_music_extracts_from_model_output_steps(
        self, google_client: GoogleGenAIClient, tmp_path: Path
    ):
        interaction = _make_interaction(
            audio_bytes=b"STEP_AUDIO_BYTES",
            lyrics="[Chorus]\nFrom steps",
            use_steps_only=True,
        )
        sdk = _make_mock_sdk_client(interaction)

        msg = await google_client.generate_music("From steps test", output_directory=tmp_path, client=sdk)

        assert msg.files[0].read_bytes() == b"STEP_AUDIO_BYTES"
        assert msg.output.lyrics == "[Chorus]\nFrom steps"

    @pytest.mark.asyncio
    async def test_generate_music_terminal_failure_raises(self, google_client: GoogleGenAIClient):
        failed = _make_interaction(
            status="failed",
            errors=[SimpleNamespace(message="Content policy violation")],
        )
        sdk = _make_mock_sdk_client(failed)

        with pytest.raises(RuntimeError, match="Content policy violation"):
            await google_client.generate_music("Blocked prompt", client=sdk)

    @pytest.mark.asyncio
    async def test_generate_music_uri_delivery_downloads_via_aiohttp(
        self, google_client: GoogleGenAIClient, tmp_path: Path
    ):
        interaction = _make_interaction(
            audio_bytes=b"",
            uri="https://generativelanguage.googleapis.com/v1beta/files/audio123",
            mime_type="audio/mp3",
        )
        sdk = _make_mock_sdk_client(interaction)

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.content_type = "audio/mp3"
        mock_resp.read = AsyncMock(return_value=b"URI_DOWNLOADED_MP3")
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.get = MagicMock(return_value=mock_resp)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)

        with patch("parrot.clients.google.lyria.aiohttp.ClientSession", return_value=mock_session):
            msg = await google_client.generate_music("URI delivery test", output_directory=tmp_path, client=sdk)

        assert msg.files[0].read_bytes() == b"URI_DOWNLOADED_MP3"
        assert msg.media_urls == ["https://generativelanguage.googleapis.com/v1beta/files/audio123"]


# ---------------------------------------------------------------------------
# 4. Interactions SSE Streaming Tests
# ---------------------------------------------------------------------------


class TestGenerateMusicInteractionsStream:
    """Tests for GoogleGenAIClient.generate_music_interactions_stream()."""

    @pytest.mark.asyncio
    async def test_interactions_sse_stream_events(self, google_client: GoogleGenAIClient):
        raw_events = [
            SimpleNamespace(
                event_type="interaction.created",
                interaction=SimpleNamespace(id="inter-sse-1", status="in_progress"),
            ),
            SimpleNamespace(
                event_type="step.delta",
                delta=SimpleNamespace(type="text", text="[Verse]\nHello world"),
            ),
            SimpleNamespace(
                event_type="step.delta",
                delta=SimpleNamespace(
                    type="audio",
                    data=base64.b64encode(b"CHUNK_1").decode("ascii"),
                    mime_type="audio/mp3",
                    sample_rate=44100,
                    channels=2,
                ),
            ),
            SimpleNamespace(
                event_type="interaction.completed",
                interaction=SimpleNamespace(id="inter-sse-1", status="completed"),
            ),
        ]

        async def _fake_stream():
            for ev in raw_events:
                yield ev

        sdk = _make_mock_sdk_client(_fake_stream())

        received: list[LyriaStreamEvent] = []
        async for ev in google_client.generate_music_interactions_stream("Stream me a song", client=sdk):
            received.append(ev)

        assert [e.event_type for e in received] == ["status", "text", "audio", "completed"]
        assert received[1].text == "[Verse]\nHello world"
        assert received[2].audio_bytes == b"CHUNK_1"
        assert received[2].mime_type == "audio/mp3"
        assert received[3].interaction_id == "inter-sse-1"

    def test_parse_interactions_sse_error_event(self):
        ev = parse_interactions_sse_event(
            SimpleNamespace(event_type="error", error=SimpleNamespace(message="Quota exceeded"))
        )
        assert ev is not None
        assert ev.event_type == "error"
        assert ev.error == "Quota exceeded"


# ---------------------------------------------------------------------------
# 5. Lyria RealTime (generate_music_stream & LyriaLiveSession)
# ---------------------------------------------------------------------------


def _make_live_music_sdk(messages: list[Any]) -> tuple[MagicMock, MagicMock]:
    session = MagicMock()
    session.set_weighted_prompts = AsyncMock()
    session.set_music_generation_config = AsyncMock()
    session.play = AsyncMock()
    session.pause = AsyncMock()
    session.stop = AsyncMock()
    session.reset_context = AsyncMock()

    async def _receive():
        for msg in messages:
            yield msg

    session.receive = _receive

    connect_cm = MagicMock()
    connect_cm.__aenter__ = AsyncMock(return_value=session)
    connect_cm.__aexit__ = AsyncMock(return_value=False)

    sdk = MagicMock()
    sdk.aio = MagicMock()
    sdk.aio.aclose = AsyncMock()
    sdk.aio.live = MagicMock()
    sdk.aio.live.music = MagicMock()
    sdk.aio.live.music.connect = MagicMock(return_value=connect_cm)
    return sdk, session


class TestLyriaRealTimeAndLiveSession:
    """Tests for upgraded generate_music_stream() and LyriaLiveSession."""

    @pytest.mark.asyncio
    async def test_generate_music_stream_passes_full_config_and_handles_filtered_prompt(
        self, google_client: GoogleGenAIClient
    ):
        messages = [
            SimpleNamespace(
                filtered_prompt=SimpleNamespace(text="restricted artist", filtered_reason="COPYRIGHT"),
                server_content=None,
            ),
            SimpleNamespace(
                filtered_prompt=None,
                server_content=SimpleNamespace(
                    audio_chunks=[
                        SimpleNamespace(data=b"\x01\x02\x03\x04", mime_type="audio/pcm;rate=48000"),
                    ]
                ),
            ),
        ]
        sdk, session = _make_live_music_sdk(messages)
        google_client.get_client = AsyncMock(return_value=sdk)

        chunks = []
        async for chunk in google_client.generate_music_stream(
            prompt="Minimal techno",
            bpm=126,
            guidance=4.5,
            top_k=50,
            seed=42,
            scale=LyriaScale.C_MAJOR_A_MINOR,
            mute_bass=True,
            mute_drums=False,
            music_generation_mode=LyriaMusicMode.QUALITY,
            weighted_prompts=[("Analog synth arp", 0.7)],
            timeout=5,
        ):
            chunks.append(chunk)

        assert chunks == [b"\x01\x02\x03\x04"]
        # Verify full LiveMusicGenerationConfig forwarded
        sent_config = session.set_music_generation_config.call_args.kwargs["config"]
        assert sent_config.bpm == 126
        assert sent_config.guidance == 4.5
        assert sent_config.top_k == 50
        assert sent_config.seed == 42
        assert sent_config.scale.value == "C_MAJOR_A_MINOR"
        assert sent_config.mute_bass is True
        assert sent_config.music_generation_mode.value == "QUALITY"

        sent_prompts = session.set_weighted_prompts.call_args.kwargs["prompts"]
        assert len(sent_prompts) == 2
        assert sent_prompts[1].text == "Analog synth arp"

        session.play.assert_awaited_once()
        session.stop.assert_awaited_once()
        sdk.aio.aclose.assert_awaited_once()
        google_client.logger.warning.assert_called()

    @pytest.mark.asyncio
    async def test_live_music_session_interactive_controls(self, google_client: GoogleGenAIClient):
        messages = [
            SimpleNamespace(
                filtered_prompt=SimpleNamespace(text="bad", filtered_reason="SAFETY"),
                server_content=None,
            ),
            SimpleNamespace(
                filtered_prompt=None,
                server_content=SimpleNamespace(
                    audio_chunks=[
                        SimpleNamespace(data=b"PCM1", mime_type="audio/pcm;rate=48000"),
                        SimpleNamespace(data=b"PCM2", mime_type="audio/pcm;rate=48000"),
                    ]
                ),
            ),
        ]
        sdk, session = _make_live_music_sdk(messages)
        google_client.get_client = AsyncMock(return_value=sdk)

        async with google_client.live_music_session() as live:
            assert isinstance(live, LyriaLiveSession)
            await live.set_weighted_prompts([("Acid jazz", 1.0), ("Rhodes piano", 0.5)])
            await live.set_config(
                bpm=112,
                density=0.6,
                scale=LyriaScale.F_MAJOR_D_MINOR,
                only_bass_and_drums=False,
                music_generation_mode=LyriaMusicMode.DIVERSITY,
            )
            await live.play()
            await live.pause()
            await live.reset_context()
            await live.play()

            received = []
            async for data, mime in live.receive_audio_chunks(max_seconds=5):
                received.append((data, mime))
            await live.stop()

        assert received == [
            (b"PCM1", "audio/pcm;rate=48000"),
            (b"PCM2", "audio/pcm;rate=48000"),
        ]
        assert live.filtered_prompts == [{"text": "bad", "reason": "SAFETY"}]
        session.pause.assert_awaited_once()
        session.reset_context.assert_awaited_once()
        session.stop.assert_awaited_once()
        sdk.aio.aclose.assert_awaited_once()
        sdk.aio.live.music.connect.assert_called_once_with(model=LYRIA_REALTIME_MODEL)

    def test_extract_interaction_audio_missing_raises(self):
        empty = SimpleNamespace(status="completed", output_audio=None, output_text=None, steps=[], usage=None)
        with pytest.raises(RuntimeError, match="no audio output"):
            extract_interaction_audio_and_text(empty)

    def test_extract_interleaved_steps_combines_multiple_text_blocks(self):
        inter = SimpleNamespace(
            status="completed",
            output_audio=SimpleNamespace(type="audio", data="QUFB", mime_type="audio/mp3"),
            output_text="[Outro]",
            steps=[
                SimpleNamespace(
                    type="model_output",
                    content=[
                        SimpleNamespace(type="text", text="[Verse 1]\nLine 1"),
                        SimpleNamespace(type="audio", data="QUFB", mime_type="audio/mp3"),
                        SimpleNamespace(type="text", text="[Outro]"),
                    ],
                )
            ],
            usage=None,
        )
        audio, lyrics, _usage = extract_interaction_audio_and_text(inter)
        assert audio.data == "QUFB"
        assert lyrics == "[Verse 1]\nLine 1\n[Outro]"

    def test_compose_prompt_with_timeline_cues(self):
        composed = compose_lyria_prompt(
            "Lo-fi study beat",
            timeline=[
                "[0:00 - 0:10] Intro: soft vinyl crackle",
                "[0:10 - 0:30] Verse 1: warm Fender Rhodes",
            ],
        )
        assert "[0:00 - 0:10] Intro: soft vinyl crackle" in composed
        assert "[0:10 - 0:30] Verse 1: warm Fender Rhodes" in composed

    @pytest.mark.asyncio
    async def test_live_session_update_config_merges_and_resets_on_bpm_change(self, google_client: GoogleGenAIClient):
        sdk, session = _make_live_music_sdk([])
        google_client.get_client = AsyncMock(return_value=sdk)

        async with google_client.live_music_session() as live:
            await live.set_config(bpm=90, density=0.4, brightness=0.5)
            await live.play()
            # Partial update: keeps density=0.4 and brightness=0.5, changes bpm -> auto reset_context!
            await live.update_config(bpm=128)

        # Verify v1beta was requested by default
        google_client.get_client.assert_awaited_once_with(http_options={"api_version": "v1beta"})
        last_cfg = session.set_music_generation_config.call_args_list[-1].kwargs["config"]
        assert last_cfg.bpm == 128
        assert last_cfg.density == 0.4
        assert last_cfg.brightness == 0.5
        session.reset_context.assert_awaited_once()
