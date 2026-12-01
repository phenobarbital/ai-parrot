from enum import Enum


class ClaudeModel(Enum):
    """Enum for Claude models.

    Aliases (no date suffix) always resolve to the latest version of that
    model family and may change as Anthropic releases updates.  Dated
    variants are pinned and will never change behaviour.
    """

    # ── Claude 5 family (2026) ───────────────────────────────────────────────
    FABLE_5_2 = "claude-fable-5-2"  # latest Fable (5.2)
    FABLE_5_1 = "claude-fable-5-1"  # Fable 5.1
    FABLE_5 = "claude-fable-5"  # Fable 5.0
    OPUS_5_5 = "claude-opus-5-5"  # latest Opus (5.5)
    OPUS_5 = "claude-opus-5"  # Opus 5
    SONNET_5_5 = "claude-sonnet-5-5"  # latest Sonnet (5.5)
    SONNET_5 = "claude-sonnet-5"  # Sonnet 5
    HAIKU_5_5 = "claude-haiku-5-5"  # latest Haiku (5.5)

    # ── Claude Opus 4.7 / 4.8 (2026) ─────────────────────────────────────────
    OPUS_4_8 = "claude-opus-4-8"  # Opus 4.8
    OPUS_4_7 = "claude-opus-4-7"  # Opus 4.7

    # ── Claude 4.6 (Feb 2026) ────────────────────────────────────────────────
    OPUS_4_6 = "claude-opus-4-6"  # alias → latest Opus 4.6
    SONNET_4_6 = "claude-sonnet-4-6"  # alias → latest Sonnet 4.6

    # ── Claude 4.5 (Oct–Nov 2025) ────────────────────────────────────────────
    OPUS_4_5 = "claude-opus-4-5-20251101"
    HAIKU_4_5 = "claude-haiku-4-5-20251001"
    SONNET_4_5 = "claude-sonnet-4-5-20250929"

    # ── Claude 4.1 / 4.0 (May–Aug 2025) ─────────────────────────────────────
    OPUS_4_1 = "claude-opus-4-1-20250805"
    OPUS_4_1_ALIAS = "claude-opus-4-1"  # alias → latest Opus 4.1
    SONNET_4 = "claude-sonnet-4-20250514"

    # ── Claude 3.x (still valid) ─────────────────────────────────────────────
    SONNET_3_7 = "claude-3-7-sonnet-20250219"
    HAIKU_3_5 = "claude-3-5-haiku-20241022"
