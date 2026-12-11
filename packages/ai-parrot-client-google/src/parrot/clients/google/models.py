"""Google provider model catalogue (FEAT-523 folder convention).

``GoogleModel`` and ``VertexAIModel`` relocated byte-identical from
``parrot/models/google.py`` (TASK-2841). Pure data — no I/O, no imports
from ``client.py``.
"""

from enum import Enum
from typing import Any, Dict, Optional, Tuple

# Obsolete / retired Gemini model IDs that return 404 or are permanently shut
# down on the Developer API. Callers still passing one of these strings (from
# legacy configs, env vars, or DB rows) are transparently routed to the active
# GA replacement with a one-time deprecation warning.
OBSOLETE_MODEL_ALIASES: Dict[str, str] = {
    # Rolling aliases that 404 on Developer API (verified live 2026-12-11)
    "gemini-flash-latest": "gemini-3.6-flash",
    "gemini-pro-latest": "gemini-4-neon",
    "gemini-flash-lite-latest": "gemini-3.5-flash-lite",
    # Retired 1.5 / 2.0 / 2.5-pro generations
    "gemini-1.5-flash": "gemini-3.6-flash",
    "gemini-1.5-flash-8b": "gemini-3.5-flash-lite",
    "gemini-1.5-pro": "gemini-4-neon",
    "gemini-2.0-flash": "gemini-3.6-flash",
    "gemini-2.0-flash-exp": "gemini-3.6-flash",
    "gemini-2.0-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.5-pro": "gemini-4-neon",
    # Retired 3.x preview IDs (note: gemini-3-flash-preview stays unmapped
    # because it is the legacy computer-use model identifier).
    "gemini-3-pro": "gemini-4-neon",
    "gemini-3-pro-preview": "gemini-4-neon",
    "gemini-3-flash": "gemini-3.6-flash",
    "gemini-3-flash-lite-preview": "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite-preview": "gemini-3.1-flash-lite",
    "gemini-3.1-flash-tts-preview": "gemini-3.8-flash-tts",
    "gemini-3.1-flash-live-preview": "gemini-3.8-live",
}

# Models that are still live on the API but officially deprecated, auto-routed,
# or scheduled for shutdown. Warn once per process/client without rewriting.
DEPRECATED_MODEL_WARNINGS: Dict[str, str] = {
    "gemini-4-argon": "Deprecated (auto-redirected Dec 15, 2026); migrate to 'gemini-4-hydrogen' or 'gemini-4-neon'.",
    "gemini-3.7-flash": "Auto-routes server-side to 'gemini-3.8-flash'; specify 'gemini-3.8-flash' or 'gemini-3.6-flash' explicitly.",
    "gemini-3.5-flash": "Auto-routes server-side to 'gemini-3.6-flash'; migrate to 'gemini-3.6-flash'.",
    "gemini-3.1-flash-lite": "Scheduled for shutdown May 7, 2027; migrate to 'gemini-3.5-flash-lite'.",
}


def resolve_model_alias(model: Any) -> Tuple[str, Optional[str]]:
    """Resolve an obsolete Gemini model ID to its active GA replacement.

    Args:
        model: Model identifier string, ``GoogleModel`` enum member, or ``None``.

    Returns:
        Tuple of ``(resolved_model, original_if_remapped)``. When ``model`` is
        not in :data:`OBSOLETE_MODEL_ALIASES`, ``original_if_remapped`` is
        ``None``.
    """
    if not model:
        return ("", None)
    raw = getattr(model, "value", model)
    model_str = raw if isinstance(raw, str) else str(raw)
    stripped = model_str.strip()
    canonical_key = stripped.removeprefix("models/").lower()
    replacement = OBSOLETE_MODEL_ALIASES.get(canonical_key)
    if replacement is not None and replacement != stripped:
        return (replacement, stripped)
    return (stripped, None)


class GoogleModel(Enum):
    """Enum for Google AI models."""

    GEMINI_PRO_CUSTOMTOOLS = "gemini-3.1-pro-preview-customtools"
    # Gemini 4.x series (canonical members declared before *_LATEST aliases)
    GEMINI_4_NEON = "gemini-4-neon"
    GEMINI_4_HYDROGEN = "gemini-4-hydrogen"
    GEMINI_4_CARBON = "gemini-4-carbon"
    # Deprecated: auto-redirected Dec 15, 2026 (migrate to GEMINI_4_HYDROGEN / GEMINI_4_NEON)
    GEMINI_4_ARGON = "gemini-4-argon"
    # Gemini 3.8 series
    GEMINI_3_8_FLASH = "gemini-3.8-flash"
    GEMINI_3_8_FLASH_TTS = "gemini-3.8-flash-tts"
    GEMINI_3_8_FLASH_LITE_TTS = "gemini-3.8-flash-lite-tts"
    GEMINI_3_8_LIVE = "gemini-3.8-live"
    GEMINI_3_8_LIVE_EXTENDED_THINKING = "gemini-3.8-live-extended-thinking"
    # Gemini 3.7 series (auto-routes to gemini-3.8-flash)
    GEMINI_3_7_FLASH = "gemini-3.7-flash"
    # Gemini 3.6 / 3.5 / 3.1 series
    GEMINI_3_6_FLASH = "gemini-3.6-flash"
    GEMINI_3_5_FLASH = "gemini-3.5-flash"  # auto-routes to gemini-3.6-flash
    GEMINI_3_5_FLASH_LITE = "gemini-3.5-flash-lite"
    GEMINI_3_5_TRANSCRIBE = "gemini-3.5-transcribe"
    GEMINI_3_5_TRANSCRIBE_LIVE = "gemini-3.5-transcribe-live"
    GEMINI_3_1_FLASH_LITE = "gemini-3.1-flash-lite"  # scheduled shutdown May 7, 2027
    GEMINI_3_1_PRO_PREVIEW = "gemini-3.1-pro-preview"
    # Rolling latest aliases (declared AFTER canonical members so reverse enum
    # lookup returns the canonical member, e.g. GoogleModel("gemini-3.6-flash")
    # is GoogleModel.GEMINI_3_6_FLASH).
    GEMINI_PRO_LATEST = "gemini-4-neon"
    GEMINI_FLASH_LATEST = "gemini-3.6-flash"  # noqa: PIE796
    GEMINI_FLASH_LITE_LATEST = "gemini-3.5-flash-lite"
    # Aliases for retired / preview 3.x models mapped to active GA equivalents
    GEMINI_3_PRO = "gemini-4-neon"
    GEMINI_3_PRO_PREVIEW = "gemini-4-neon"
    GEMINI_3_FLASH = "gemini-3.6-flash"
    GEMINI_3_FLASH_PREVIEW = "gemini-3.6-flash"
    GEMINI_3_1_FLASH_LITE_PREVIEW = "gemini-3.5-flash-lite"
    GEMINI_3_FLASH_LITE_PREVIEW = "gemini-3.5-flash-lite"
    GEMINI_3_1_FLASH_TTS_PREVIEW = "gemini-3.8-flash-tts"  # preview shuts down Dec 18, 2026
    GEMINI_3_FLASH_TTS = "gemini-3.8-flash-tts"
    GEMINI_3_1_FLASH_LIVE_PREVIEW = "gemini-3.8-live"
    # Gemini 2.5 series (flash-lite gated to prior 2.5 users; image shuts down Mar 15, 2027)
    GEMINI_2_5_FLASH_LITE = "gemini-2.5-flash-lite"
    GEMINI_2_5_FLASH_LITE_PREVIEW = "gemini-2.5-flash-lite"
    GEMINI_2_5_FLASH_IMAGE = "gemini-2.5-flash-image"
    GEMINI_3_FLASH_COMPUTER_USE = "gemini-3-flash-preview"
    GEMINI_3_5_FLASH_COMPUTER_USE = "gemini-3.8-flash"
    # Specialized, Vision & Nano Banana image models
    GEMINI_NANO_BANANA_2_1 = "gemini-nano-banana-2.1"
    GEMINI_3_PRO_IMAGE = "gemini-3-pro-image"
    GEMINI_3_PRO_IMAGE_PREVIEW = "gemini-3-pro-image"
    GEMINI_3_1_PRO_IMAGE_PREVIEW = "gemini-3-pro-image"
    GEMINI_3_1_FLASH_IMAGE = "gemini-3.1-flash-image"
    GEMINI_3_1_FLASH_IMAGE_PREVIEW = "gemini-nano-banana-2.1"
    GEMINI_3_1_FLASH_LITE_IMAGE = "gemini-3.1-flash-lite-image"
    GEMINI_2_5_FLASH_IMAGE_PREVIEW = "gemini-2.5-flash-image"
    GEMINI_FLASH_IMAGE = "gemini-nano-banana-2.1"
    # Video (Gemini Omni), Audio & Embedding models
    GEMINI_OMNI_1_2_FLASH = "gemini-omni-1.2-flash"
    VEO_3_1 = "gemini-omni-1.2-flash"  # veo-3.1-*-preview shut down Oct 22, 2026 on Dev API
    VEO_3_1_FAST = "gemini-omni-1.2-flash"
    VEO_3_1_LITE = "gemini-omni-1.2-flash"
    LYRIA_3_5 = "lyria-3.5"
    LYRIA = "lyria-3.5"
    LYRIA_3_PRO = "lyria-3-pro-preview"
    LYRIA_3_PRO_PREVIEW = "lyria-3-pro-preview"
    LYRIA_3_CLIP = "lyria-3-clip-preview"
    LYRIA_CLIP = "lyria-3-clip-preview"
    LYRIA_REALTIME = "lyria-realtime-exp"
    LYRIA_002 = "lyria-002"
    GEMINI_EMBEDDING_2 = "gemini-embedding-2"
    # Legacy Imagen IDs (shut down on Gemini Developer API; Vertex AI only)
    IMAGEN_3 = "imagen-3.0-generate-002"
    IMAGEN_4 = "imagen-4.0-generate-001"
    IMAGE_4_ULTRA = "imagen-4.0-ultra-generate-001"
    IMAGEN_4_ULTRA = "imagen-4.0-ultra-generate-001"


class VertexAIModel(Enum):
    """Enum for Vertex AI models.

    Note: Gemini 3.x/4.x models require location='global' on Vertex AI.
    Preview models additionally require api_version='v1beta1'.
    """

    GEMINI_4_NEON = "gemini-4-neon"
    GEMINI_4_HYDROGEN = "gemini-4-hydrogen"
    GEMINI_4_CARBON = "gemini-4-carbon"
    GEMINI_4_ARGON = "gemini-4-argon"
    GEMINI_3_8_FLASH = "gemini-3.8-flash"
    GEMINI_3_7_FLASH = "gemini-3.7-flash"
    GEMINI_3_6_FLASH = "gemini-3.6-flash"
    GEMINI_3_5_FLASH = "gemini-3.5-flash"
    GEMINI_3_5_FLASH_LITE = "gemini-3.5-flash-lite"
    GEMINI_3_1_PRO_PREVIEW = "gemini-3.1-pro-preview"
    GEMINI_3_1_FLASH_LITE = "gemini-3.1-flash-lite"
    GEMINI_NANO_BANANA_2_1 = "gemini-nano-banana-2.1"
    GEMINI_3_PRO_IMAGE = "gemini-3-pro-image"
    GEMINI_3_1_FLASH_IMAGE = "gemini-3.1-flash-image"
    GEMINI_3_1_FLASH_LITE_IMAGE = "gemini-3.1-flash-lite-image"
    GEMINI_2_5_FLASH_LITE = "gemini-2.5-flash-lite"
    IMAGEN_3 = "imagen-3.0-generate-002"
    IMAGEN_4 = "imagen-4.0-generate-001"
    IMAGEN_4_ULTRA = "imagen-4.0-ultra-generate-001"


class Gemini4Model(Enum):
    """Active Gemini 4.x model catalogue (excludes deprecated gemini-4-argon)."""

    GEMINI_4_NEON = "gemini-4-neon"
    GEMINI_4_HYDROGEN = "gemini-4-hydrogen"
    GEMINI_4_CARBON = "gemini-4-carbon"


class ManagedAgent(Enum):
    """Google-hosted managed agent identifiers for the Interactions API."""

    ANTIGRAVITY = "antigravity-preview-09-2026"
    DEEP_RESEARCH = "deep-research-preview-04-2026"
    DEEP_RESEARCH_MAX = "deep-research-max-preview-04-2026"


__all__ = [
    "GoogleModel",
    "VertexAIModel",
    "Gemini4Model",
    "ManagedAgent",
    "OBSOLETE_MODEL_ALIASES",
    "DEPRECATED_MODEL_WARNINGS",
    "resolve_model_alias",
]
