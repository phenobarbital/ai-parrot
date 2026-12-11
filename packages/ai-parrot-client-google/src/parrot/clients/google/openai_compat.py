"""Gemini via Google's OpenAI-compatible endpoint (FEAT-549, spec §3 M3).

Template: ``parrot.clients.amazon.nova.mantle.BedrockMantleClient``. Everything
(completions, tool calling, retry) is inherited from ``OpenAIBaseClient``; this
module resolves the endpoint, key, and Gemini default model.
"""

from __future__ import annotations

import logging

from navconfig import config  # verified in use: google/client.py:189

from ..openai_base import OpenAIBaseClient  # verified: parrot/clients/openai_base.py:66
from .models import GoogleModel, resolve_model_alias

logger = logging.getLogger(__name__)

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


class GeminiOpenAICompatClient(OpenAIBaseClient):
    """OpenAI-SDK-shaped client for Gemini models.

    Args:
        api_key: Explicit key; falls back to ``GEMINI_API_KEY`` then ``GOOGLE_API_KEY`` (navconfig).
        base_url: Defaults to :data:`GEMINI_OPENAI_BASE_URL`.
        **kwargs: Forwarded to ``OpenAIBaseClient`` (``model``, ``temperature``, ``max_tokens`` …).

    Raises:
        ValueError: When no API key resolves.
    """

    # env vars holding the server-side API key (read by ``has_server_credentials``; never returned to callers)
    credential_env = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
    # the same Gemini catalogue as ``GoogleGenAIClient`` (read by ``LLMFactory.list_models`` / the Studio catalogue)
    models = GoogleModel
    # the ``LLMFactory`` key registered for this client
    provider_keys: tuple[str, ...] = ("google-compat",)
    _default_model: str = GoogleModel.GEMINI_FLASH_LATEST.value

    def __init__(self, api_key: str | None = None, base_url: str | None = None, **kwargs) -> None:
        resolved_key = api_key or config.get("GEMINI_API_KEY") or config.get("GOOGLE_API_KEY")
        if not resolved_key:
            raise ValueError(
                "GeminiOpenAICompatClient needs an API key: pass api_key= or set " "GEMINI_API_KEY / GOOGLE_API_KEY"
            )
        if kwargs.get("model"):
            resolved_model, original_model = resolve_model_alias(kwargs["model"])
            if original_model is not None:
                logger.warning(
                    "Model '%s' is obsolete/retired; routing transparently to '%s'.",
                    original_model,
                    resolved_model,
                )
                kwargs["model"] = resolved_model
        super().__init__(api_key=resolved_key, base_url=base_url or GEMINI_OPENAI_BASE_URL, **kwargs)
        self.api_key = resolved_key  # mantle.py:128 — re-set after super().__init__
        self.base_headers = {  # mantle.py:139-142 — keep headers in sync with the key
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
