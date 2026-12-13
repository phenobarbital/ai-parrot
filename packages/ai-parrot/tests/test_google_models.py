"""Tests for GoogleModel enum entries."""

import pytest

from parrot.clients.google.models import GoogleModel, VertexAIModel  # FEAT-523 (TASK-2841): relocated


def test_google_model_enum_has_gemini_3_5_flash():
    """GEMINI_3_5_FLASH is registered with the canonical Google identifier."""
    assert GoogleModel.GEMINI_3_5_FLASH.value == "gemini-3.5-flash"


def test_google_model_enum_has_gemini_3_8_flash():
    """GEMINI_3_8_FLASH is registered with the canonical Google identifier."""
    assert GoogleModel.GEMINI_3_8_FLASH.value == "gemini-3.8-flash"


def test_google_model_enum_has_gemini_3_7_flash():
    """GEMINI_3_7_FLASH is registered with the canonical Google identifier."""
    assert GoogleModel.GEMINI_3_7_FLASH.value == "gemini-3.7-flash"


def test_google_model_enum_has_gemini_3_6_flash():
    """GEMINI_3_6_FLASH, GEMINI_3_5_FLASH_LITE, GEMINI_3_1_FLASH_LITE, and GEMINI_3_1_FLASH_LITE_IMAGE are registered."""
    assert GoogleModel.GEMINI_3_6_FLASH.value == "gemini-3.6-flash"
    assert GoogleModel.GEMINI_3_5_FLASH_LITE.value == "gemini-3.5-flash-lite"
    assert GoogleModel.GEMINI_3_1_FLASH_LITE.value == "gemini-3.1-flash-lite"
    assert GoogleModel.GEMINI_3_1_FLASH_LITE_IMAGE.value == "gemini-3.1-flash-lite-image"


def test_google_model_lookup_by_value():
    """The new entry is reachable via Enum(value) lookup."""
    assert GoogleModel("gemini-3.5-flash") is GoogleModel.GEMINI_3_5_FLASH
    assert GoogleModel("gemini-3.6-flash") is GoogleModel.GEMINI_3_6_FLASH
    assert GoogleModel("gemini-3.5-flash-lite") is GoogleModel.GEMINI_3_5_FLASH_LITE
    assert GoogleModel("gemini-3.1-flash-lite-image") is GoogleModel.GEMINI_3_1_FLASH_LITE_IMAGE
    assert GoogleModel("gemini-3.8-flash") is GoogleModel.GEMINI_3_8_FLASH
    assert GoogleModel("gemini-3.7-flash") is GoogleModel.GEMINI_3_7_FLASH


RETIRED_VALUES = (
    "gemini-3.7-pro",
    "gemini-3.7-flash-thinking",
    "gemini-3.7-flash-lite",
    "gemini-deep-research-preview-04-2026",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.5-flash-preview-tts",
    "gemini-2.5-pro-preview-tts",
    "gemini-2.5-computer-use-preview-10-2025",
)
RETIRED_NAMES = (
    "GEMINI_3_7_PRO",
    "GEMINI_3_7_FLASH_THINKING",
    "GEMINI_3_7_FLASH_LITE",
    "GEMINI_DEEP_RESEARCH",
    "GEMINI_DEEP_RESEARCH_PREVIEW",
    "GEMINI_2_5_FLASH",
    "GEMINI_2_5_FLASH_PREVIEW",
    "GEMINI_2_5_PRO",
    "GEMINI_2_5_FLASH_TTS",
    "GEMINI_2_5_PRO_TTS",
    "GEMINI_COMPUTER_USE",
)


def test_google_model_enum_has_gemini_4_argon():
    """GEMINI_4_ARGON is registered and reachable by value (FEAT-688)."""
    assert GoogleModel.GEMINI_4_ARGON.value == "gemini-4-argon"
    assert GoogleModel("gemini-4-argon") is GoogleModel.GEMINI_4_ARGON


@pytest.mark.parametrize(
    ("member_name", "expected_value"),
    [
        ("GEMINI_4_NEON", "gemini-4-neon"),
        ("GEMINI_4_ARGON", "gemini-4-argon"),
        ("GEMINI_4_CARBON", "gemini-4-carbon"),
        ("GEMINI_4_HYDROGEN", "gemini-4-hydrogen"),
    ],
)
def test_google_model_enum_has_gemini_4_family(member_name: str, expected_value: str):
    """Gemini 4.x models are registered as canonical members reachable by name and value."""
    member = getattr(GoogleModel, member_name)
    assert member.value == expected_value
    assert member.name == member_name
    assert GoogleModel(expected_value) is member


def test_vertex_ai_model_enum_has_gemini_4_family():
    """VertexAIModel exposes Gemini 4 family members."""
    for member_name, expected in (
        ("GEMINI_4_NEON", "gemini-4-neon"),
        ("GEMINI_4_HYDROGEN", "gemini-4-hydrogen"),
        ("GEMINI_4_CARBON", "gemini-4-carbon"),
        ("GEMINI_4_ARGON", "gemini-4-argon"),
    ):
        member = getattr(VertexAIModel, member_name)
        assert member.value == expected
        assert VertexAIModel(expected) is member


def test_google_model_enum_has_3_8_tts_and_live():
    """FEAT-798 & Dec 2026 refresh: 3.8 TTS/Live and new GA successors are reachable."""
    assert GoogleModel.GEMINI_3_8_FLASH_TTS.value == "gemini-3.8-flash-tts"
    assert GoogleModel.GEMINI_3_8_FLASH_LITE_TTS.value == "gemini-3.8-flash-lite-tts"
    assert GoogleModel.GEMINI_3_8_LIVE.value == "gemini-3.8-live"
    assert GoogleModel.GEMINI_3_8_LIVE_EXTENDED_THINKING.value == "gemini-3.8-live-extended-thinking"
    assert GoogleModel.GEMINI_NANO_BANANA_2_1.value == "gemini-nano-banana-2.1"
    assert GoogleModel.GEMINI_OMNI_1_2_FLASH.value == "gemini-omni-1.2-flash"
    assert GoogleModel.LYRIA_3_5.value == "lyria-3.5"
    assert GoogleModel.GEMINI_EMBEDDING_2.value == "gemini-embedding-2"
    # Dec 18, 2026 TTS preview alias points at GA successor
    assert GoogleModel.GEMINI_3_1_FLASH_TTS_PREVIEW.value == "gemini-3.8-flash-tts"
    assert GoogleModel.GEMINI_3_FLASH_TTS.value == "gemini-3.8-flash-tts"
    assert GoogleModel.GEMINI_PRO_LATEST is GoogleModel.GEMINI_4_NEON
    assert GoogleModel.GEMINI_FLASH_LITE_LATEST is GoogleModel.GEMINI_3_5_FLASH_LITE
    assert GoogleModel("gemini-3.8-flash-tts") is GoogleModel.GEMINI_3_8_FLASH_TTS
    assert GoogleModel("gemini-3.8-live") is GoogleModel.GEMINI_3_8_LIVE


@pytest.mark.parametrize("value", RETIRED_VALUES)
def test_google_model_retired_values_raise(value):
    """Ids no longer served by the Gemini API are deleted outright (FEAT-688 U2)."""
    with pytest.raises(ValueError):
        GoogleModel(value)


def test_google_model_retired_names_absent():
    """The eleven retired member names are gone from GoogleModel."""
    assert not set(RETIRED_NAMES) & GoogleModel.__members__.keys()


def test_google_model_alias_count():
    """Guards against a new member silently collapsing onto an existing value."""
    assert len(GoogleModel.__members__) == 56
    assert len({model.value for model in GoogleModel}) == 33
