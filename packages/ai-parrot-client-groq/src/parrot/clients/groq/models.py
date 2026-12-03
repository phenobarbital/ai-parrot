from enum import Enum


class GroqModel(Enum):
    """Description for Enabled Groq models.

    Source: https://console.groq.com/docs/models (verified 2026-12-03).

    Structured Output (JSON Schema) is supported by the GPT-OSS models,
    ``qwen/qwen3.8-27b`` and ``meta-models/muse-spark-open``. Streaming and
    tool use cannot be combined with structured outputs.
    """

    # Production
    OPENAI_GPT_OSS_120B = "openai/gpt-oss-120b"
    OPENAI_GPT_OSS_20B = "openai/gpt-oss-20b"
    # Preview
    OPENAI_GPT_OSS_SAFEGUARD_20B = "openai/gpt-oss-safeguard-20b"
    QWEN_3_8_27B = "qwen/qwen3.8-27b"
    # Enterprise accounts only (no public pricing)
    LLAMA_3_3_70B_VERSATILE = "llama-3.3-70b-versatile"
    LLAMA_3_1_8B_INSTANT = "llama-3.1-8b-instant"
    MINIMAX_M2_7 = "minimaxai/minimax-m2.7"
    MUSE_SPARK_OPEN = "meta-models/muse-spark-open"
