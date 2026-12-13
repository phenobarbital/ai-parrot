"""Tests for Lyria music generation models (3.5, 3 Pro, 3 Clip, RealTime, Batch)."""
import pytest
from parrot.models.google import (
    LyriaAudioFormat,
    LyriaAudioMimeType,
    LyriaGenerationRequest,
    LyriaGenerationResult,
    LyriaModel,
    LyriaMusicMode,
    LyriaScale,
    LyriaWeightedPrompt,
    MusicBatchRequest,
    MusicBatchResponse,
)


class TestLyriaModel:
    """Tests for LyriaModel enum."""

    def test_lyria_002_value(self):
        """LyriaModel.LYRIA_002 has correct value."""
        assert LyriaModel.LYRIA_002.value == "lyria-002"

    def test_lyria_realtime_value(self):
        """LyriaModel.LYRIA_REALTIME has correct value."""
        assert LyriaModel.LYRIA_REALTIME.value == "lyria-realtime-exp"

    def test_lyria_3_family_values(self):
        """Lyria 3.5, 3 Pro, and 3 Clip values match Gemini API wire IDs."""
        assert LyriaModel.LYRIA_3_5.value == "lyria-3.5"
        assert LyriaModel.LYRIA_3_PRO.value == "lyria-3-pro-preview"
        assert LyriaModel.LYRIA_3_CLIP.value == "lyria-3-clip-preview"

    def test_model_classification_helpers(self):
        """Classification helpers accurately distinguish Interactions vs RealTime."""
        assert LyriaModel.is_interactions_model("lyria-3.5") is True
        assert LyriaModel.is_interactions_model("lyria-3-pro-preview") is True
        assert LyriaModel.is_interactions_model("lyria-3-clip-preview") is True
        assert LyriaModel.is_interactions_model("lyria-realtime-exp") is False
        assert LyriaModel.is_realtime_model("lyria-realtime-exp") is True
        assert LyriaModel.is_realtime_model("models/lyria-realtime-exp") is True
        assert LyriaModel.is_realtime_model("lyria-3.5") is False

    def test_is_string_enum(self):
        """LyriaModel is a string enum."""
        assert isinstance(LyriaModel.LYRIA_002, str)
        assert LyriaModel.LYRIA_002 == "lyria-002"


class TestLyriaNewModels:
    """Tests for Lyria 3 / 3.5 and RealTime Pydantic models."""

    def test_weighted_prompt_validation(self):
        wp = LyriaWeightedPrompt(text="  deep bass  ", weight=1.5)
        assert wp.text == "deep bass"
        assert wp.weight == 1.5
        with pytest.raises(ValueError):
            LyriaWeightedPrompt(text="   ", weight=1.0)
        with pytest.raises(ValueError):
            LyriaWeightedPrompt(text="bass", weight=0.0)

    def test_audio_format_serialization(self):
        fmt = LyriaAudioFormat(
            mime_type=LyriaAudioMimeType.WAV,
            sample_rate=48000,
            delivery="inline",
        )
        assert fmt.to_response_format() == {
            "type": "audio",
            "mime_type": "audio/wav",
            "sample_rate": 48000,
            "delivery": "inline",
        }

    def test_lyria_generation_request_defaults_and_limits(self):
        req = LyriaGenerationRequest(prompt="Acoustic ballad")
        assert req.model == "lyria-3.5"
        assert req.instrumental is False
        with pytest.raises(ValueError):
            LyriaGenerationRequest(prompt="   ")
        with pytest.raises(ValueError):
            LyriaGenerationRequest(prompt="x", reference_images=["a.png"] * 11)

    def test_lyria_generation_result_and_enums(self):
        res = LyriaGenerationResult(model="lyria-3-clip-preview", duration_seconds=30.0, size_bytes=1234)
        assert res.mime_type == "audio/mp3"
        assert res.duration_seconds == 30.0
        assert LyriaScale.C_MAJOR_A_MINOR.value == "C_MAJOR_A_MINOR"
        assert LyriaMusicMode.VOCALIZATION.value == "VOCALIZATION"


class TestMusicBatchRequest:
    """Tests for MusicBatchRequest model."""

    def test_valid_request(self):
        """MusicBatchRequest validates with required fields."""
        req = MusicBatchRequest(prompt="Calm acoustic guitar")
        assert req.prompt == "Calm acoustic guitar"
        assert req.sample_count == 1
        assert req.seed is None

    def test_request_with_all_fields(self):
        """MusicBatchRequest accepts all optional fields."""
        req = MusicBatchRequest(
            prompt="Upbeat electronic",
            negative_prompt="drums",
            seed=42,
            sample_count=1
        )
        assert req.negative_prompt == "drums"
        assert req.seed == 42

    def test_sample_count_min(self):
        """sample_count must be >= 1."""
        with pytest.raises(ValueError):
            MusicBatchRequest(prompt="test", sample_count=0)

    def test_sample_count_max(self):
        """sample_count must be <= 4."""
        with pytest.raises(ValueError):
            MusicBatchRequest(prompt="test", sample_count=5)

    def test_sample_count_valid_range(self):
        """sample_count accepts values 1-4."""
        for count in [1, 2, 3, 4]:
            req = MusicBatchRequest(prompt="test", sample_count=count)
            assert req.sample_count == count

    def test_empty_prompt_raises(self):
        """Empty prompt raises validation error."""
        with pytest.raises(ValueError):
            MusicBatchRequest(prompt="")

    def test_negative_prompt_optional(self):
        """negative_prompt is optional."""
        req = MusicBatchRequest(prompt="test")
        assert req.negative_prompt is None

    def test_seed_optional(self):
        """seed is optional."""
        req = MusicBatchRequest(prompt="test")
        assert req.seed is None

    def test_seed_accepts_integers(self):
        """seed accepts integer values."""
        req = MusicBatchRequest(prompt="test", seed=12345)
        assert req.seed == 12345


class TestMusicBatchResponse:
    """Tests for MusicBatchResponse model."""

    def test_valid_response(self):
        """MusicBatchResponse parses correctly."""
        resp = MusicBatchResponse(
            audio_content="SGVsbG8=",
            mime_type="audio/wav"
        )
        assert resp.audio_content == "SGVsbG8="
        assert resp.mime_type == "audio/wav"

    def test_default_mime_type(self):
        """mime_type defaults to audio/wav."""
        resp = MusicBatchResponse(audio_content="SGVsbG8=")
        assert resp.mime_type == "audio/wav"

    def test_audio_content_required(self):
        """audio_content is required."""
        with pytest.raises(ValueError):
            MusicBatchResponse()

    def test_custom_mime_type(self):
        """Custom mime_type is accepted."""
        resp = MusicBatchResponse(
            audio_content="SGVsbG8=",
            mime_type="audio/mpeg"
        )
        assert resp.mime_type == "audio/mpeg"
