"""Unit tests for Google obsolete model alias policy and bounded thinking_config policy."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import types

from parrot.clients.google import GeminiOpenAICompatClient, GoogleGenAIClient, GoogleModel
from parrot.clients.google.models import (
    DEPRECATED_MODEL_WARNINGS,
    OBSOLETE_MODEL_ALIASES,
    resolve_model_alias,
)


def _dummy_response(text: str = "ok") -> SimpleNamespace:
    """Create a minimal GenerateContentResponse-shaped object without network I/O."""
    part = SimpleNamespace(
        function_call=None,
        text=text,
        thought=False,
        executable_code=None,
        code_execution_result=None,
    )
    candidate = SimpleNamespace(
        content=SimpleNamespace(parts=[part]),
        finish_reason=SimpleNamespace(name="STOP"),
    )
    return SimpleNamespace(candidates=[candidate], usage_metadata=None, text=text)


def _mock_google_client(**kwargs) -> tuple[GoogleGenAIClient, MagicMock, MagicMock]:
    """Create an unopened GoogleGenAIClient wired to mock SDK chat + generate_content."""
    client = GoogleGenAIClient(api_key="fake", **kwargs)
    sdk = MagicMock()
    chat = MagicMock()
    chat.send_message = AsyncMock(return_value=_dummy_response())
    sdk.aio.chats.create = MagicMock(return_value=chat)
    sdk.aio.models.generate_content = AsyncMock(return_value=_dummy_response())
    client.get_client = AsyncMock(return_value=sdk)
    return client, sdk, chat


class TestObsoleteModelAliasPolicy:
    """Verify GEMINI_FLASH_LATEST target, canonical enum order, and runtime alias rewriting."""

    def test_gemini_flash_latest_points_to_3_6_flash_and_preserves_canonical_member(self) -> None:
        assert GoogleModel.GEMINI_FLASH_LATEST.value == "gemini-3.6-flash"
        assert GoogleModel("gemini-3.6-flash") is GoogleModel.GEMINI_3_6_FLASH
        assert GoogleGenAIClient._default_model == "gemini-3.6-flash"
        assert GeminiOpenAICompatClient._default_model == "gemini-3.6-flash"

    @pytest.mark.parametrize(
        ("obsolete", "expected"),
        [
            ("gemini-flash-latest", "gemini-3.6-flash"),
            ("models/gemini-flash-latest", "gemini-3.6-flash"),
            ("gemini-2.0-flash", "gemini-3.6-flash"),
            ("gemini-1.5-flash", "gemini-3.6-flash"),
            ("gemini-2.5-pro", "gemini-4-neon"),
            ("gemini-pro-latest", "gemini-4-neon"),
            ("gemini-flash-lite-latest", "gemini-3.5-flash-lite"),
            ("gemini-3.1-flash-lite-preview", "gemini-3.1-flash-lite"),
        ],
    )
    def test_resolve_model_alias_rewrites_obsolete_ids(self, obsolete: str, expected: str) -> None:
        resolved, original = resolve_model_alias(obsolete)
        assert resolved == expected
        assert original == obsolete

    def test_active_and_computer_use_ids_are_not_rewritten(self) -> None:
        for model in (
            "gemini-3.6-flash",
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
            "gemini-3-flash-preview",
            "gemini-4-neon",
            "gemini-4-argon",
        ):
            resolved, original = resolve_model_alias(model)
            assert resolved == model
            assert original is None

    def test_client_resolve_model_alias_warns_once_for_obsolete_and_deprecated(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        client = GoogleGenAIClient(api_key="fake")
        with caplog.at_level(logging.WARNING):
            assert client._resolve_model_alias("gemini-flash-latest") == "gemini-3.6-flash"
            assert client._resolve_model_alias("gemini-flash-latest") == "gemini-3.6-flash"
            assert client._resolve_model_alias("gemini-4-argon") == "gemini-4-argon"
            assert client._resolve_model_alias("gemini-4-argon") == "gemini-4-argon"

        obsolete_msgs = [r.message for r in caplog.records if "gemini-flash-latest" in r.message]
        deprecated_msgs = [r.message for r in caplog.records if "gemini-4-argon" in r.message]
        assert len(obsolete_msgs) == 1
        assert len(deprecated_msgs) == 1
        assert "gemini-flash-latest" in OBSOLETE_MODEL_ALIASES
        assert "gemini-4-argon" in DEPRECATED_MODEL_WARNINGS

    @pytest.mark.asyncio
    async def test_ask_and_invoke_rewrite_obsolete_alias_at_call_time(self) -> None:
        client, sdk, _chat = _mock_google_client(model="gemini-flash-latest")
        # Constructor does not mutate self.model, but API dispatch rewrites to gemini-3.6-flash.
        await client.ask("hello", use_tools=False)
        assert sdk.aio.chats.create.call_args.kwargs["model"] == "gemini-3.6-flash"

        await client.invoke("hello", model="gemini-2.0-flash")
        assert sdk.aio.models.generate_content.call_args.kwargs["model"] == "gemini-3.6-flash"

    def test_openai_compat_rewrites_obsolete_model_kwarg(self) -> None:
        compat = GeminiOpenAICompatClient(api_key="fake", model="gemini-flash-latest")
        assert compat.model == "gemini-3.6-flash"


class TestBoundedThinkingConfigPolicy:
    """Verify live-verified ThinkingLevel constraints, thinking_budget bounds, and full coverage."""

    @pytest.mark.parametrize("model", ["gemini-3.8-flash", "gemini-3.7-flash"])
    @pytest.mark.parametrize("level", ["MINIMAL", "XHIGH"])
    def test_3_8_and_3_7_flash_reject_minimal_and_xhigh_levels(self, model: str, level: str) -> None:
        client = GoogleGenAIClient(api_key="fake")
        with pytest.raises(ValueError, match="Unsupported thinking_level"):
            client._build_thinking_config(model, thinking_level=level)

    @pytest.mark.parametrize("model", ["gemini-3.8-flash", "gemini-3.7-flash"])
    @pytest.mark.parametrize("level", ["LOW", "MEDIUM", "HIGH"])
    def test_3_8_and_3_7_flash_accept_low_medium_high_levels(self, model: str, level: str) -> None:
        client = GoogleGenAIClient(api_key="fake")
        cfg = client._build_thinking_config(model, thinking_level=level)
        assert cfg is not None
        assert cfg.thinking_level == types.ThinkingLevel[level]

    def test_thinking_budget_validation(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        with pytest.raises(ValueError, match="non-negative integer"):
            GoogleGenAIClient(api_key="fake", thinking_budget=-1)
        with pytest.raises(ValueError, match="non-negative integer"):
            GoogleGenAIClient(api_key="fake", thinking_budget=True)
        with pytest.raises(ValueError, match="Cannot specify both"):
            GoogleGenAIClient(api_key="fake", thinking_level="LOW", thinking_budget=1024)
        with pytest.raises(ValueError, match="Cannot specify both"):
            client._build_thinking_config("gemini-3.6-flash", thinking_level="LOW", thinking_budget=1024)
        with pytest.raises(ValueError, match="not supported for Gemini 4.x"):
            client._build_thinking_config("gemini-4-neon", thinking_budget=1024)
        with pytest.raises(ValueError, match="thinking_budget=0 is rejected"):
            client._build_thinking_config("gemini-3.5-flash-lite", thinking_budget=0)

    def test_explicit_thinking_budget_applies_to_3_x_models(self) -> None:
        client = GoogleGenAIClient(api_key="fake", thinking_budget=2048)
        cfg = client._build_thinking_config("gemini-3.6-flash", use_thinking=True)
        assert cfg is not None
        assert cfg.thinking_budget == 2048
        assert cfg.include_thoughts is True

        # Per-call thinking_level overrides instance thinking_budget cleanly.
        lvl_cfg = client._build_thinking_config("gemini-3.6-flash", thinking_level="MINIMAL")
        assert lvl_cfg is not None
        assert lvl_cfg.thinking_level == types.ThinkingLevel.MINIMAL
        assert lvl_cfg.thinking_budget is None

    def test_use_thinking_and_computer_use_are_bounded_on_3_x(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        cfg = client._build_thinking_config("gemini-3.6-flash", use_thinking=True)
        assert cfg is not None
        assert cfg.thinking_budget == GoogleGenAIClient._default_thinking_budget
        assert cfg.include_thoughts is True

        cu_client = GoogleGenAIClient(api_key="fake")
        cu_client.computer_use = True
        cu_cfg = cu_client._build_thinking_config("gemini-3.8-flash")
        assert cu_cfg is not None
        assert cu_cfg.thinking_budget == GoogleGenAIClient._default_thinking_budget
        assert cu_cfg.include_thoughts is True

        # Gemini 4.x never receives thinking_budget even when use_thinking=True.
        v4_cfg = client._build_thinking_config("gemini-4-neon", use_thinking=True)
        assert v4_cfg is not None
        assert v4_cfg.thinking_budget is None
        assert v4_cfg.include_thoughts is True

    def test_thinking_off_matrix(self) -> None:
        cfg_36 = GoogleGenAIClient._thinking_off("gemini-3.6-flash", include_thoughts=False)
        assert cfg_36 is not None and cfg_36.thinking_budget == 0 and cfg_36.include_thoughts is False

        cfg_35_lite = GoogleGenAIClient._thinking_off("gemini-3.5-flash-lite", include_thoughts=False)
        assert cfg_35_lite is not None
        assert cfg_35_lite.thinking_level == types.ThinkingLevel.MINIMAL
        assert cfg_35_lite.thinking_budget is None
        assert cfg_35_lite.include_thoughts is False

        cfg_v4 = GoogleGenAIClient._thinking_off("gemini-4-carbon")
        assert cfg_v4 is not None
        assert cfg_v4.thinking_level == types.ThinkingLevel.LOW
        assert cfg_v4.thinking_budget is None

        assert GoogleGenAIClient._thinking_off("gemini-3.1-pro-preview") is None

    def test_invoke_thinking_config_disables_for_unstructured_flash(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        cfg_36 = client._invoke_thinking_config("gemini-3.6-flash", structured=False)
        assert cfg_36 is not None and cfg_36.thinking_budget == 0

        cfg_35_lite = client._invoke_thinking_config("gemini-3.5-flash-lite", structured=False)
        assert cfg_35_lite is not None and cfg_35_lite.thinking_level == types.ThinkingLevel.MINIMAL

        cfg_custom = client._invoke_thinking_config("gemini-3.6-flash", structured=False, thinking_budget=512)
        assert cfg_custom is not None and cfg_custom.thinking_budget == 512

        # Pro thinking-only remains None; Gemini 4 unstructured remains None.
        assert client._invoke_thinking_config("gemini-3.1-pro-preview", structured=False) is None
        assert client._invoke_thinking_config("gemini-4-neon", structured=False) is None

    @pytest.mark.asyncio
    async def test_question_forwards_per_call_thinking_controls(self) -> None:
        """question() accepts the same thinking controls as ask()."""
        client, sdk, _chat = _mock_google_client()

        await client.question("hi", model="gemini-3.6-flash", thinking_budget=1024)
        cfg = sdk.aio.models.generate_content.call_args.kwargs["config"].thinking_config
        assert cfg.thinking_budget == 1024
        assert cfg.include_thoughts is False

        # thinking_level case
        await client.question("hi", model="gemini-3.6-flash", thinking_level="LOW")
        cfg = sdk.aio.models.generate_content.call_args.kwargs["config"].thinking_config
        assert cfg.thinking_level == types.ThinkingLevel.LOW
        assert cfg.thinking_budget is None

        # use_thinking=True case
        await client.question("hi", model="gemini-3.6-flash", use_thinking=True)
        cfg = sdk.aio.models.generate_content.call_args.kwargs["config"].thinking_config
        assert cfg.include_thoughts is True
        assert cfg.thinking_budget == GoogleGenAIClient._default_thinking_budget

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("model", "kwargs", "match"),
        [
            ("gemini-3.6-flash", {"thinking_level": "LOW", "thinking_budget": 1024}, "Cannot specify both"),
            ("gemini-4-neon", {"thinking_budget": 1024}, "not supported for Gemini 4.x"),
            ("gemini-3.5-flash-lite", {"thinking_budget": 0}, "thinking_budget=0 is rejected"),
        ],
    )
    async def test_question_rejects_invalid_thinking_controls(self, model: str, kwargs: dict, match: str) -> None:
        """Invalid combinations fail before the SDK is called."""
        client, sdk, _chat = _mock_google_client()
        with pytest.raises(ValueError, match=match):
            await client.question("hi", model=model, **kwargs)
        # sdk.aio.models.generate_content was not awaited
        assert not sdk.aio.models.generate_content.called

    @pytest.mark.asyncio
    async def test_question_and_resume_apply_thinking_config(self) -> None:
        client, sdk, chat = _mock_google_client(model="gemini-3.6-flash")

        await client.question("What is 2+2?", model="gemini-3.6-flash")
        q_cfg = sdk.aio.models.generate_content.call_args.kwargs["config"]
        assert q_cfg.thinking_config is not None
        assert q_cfg.thinking_config.thinking_budget == 0

        await client.resume(
            session_id="s1",
            user_input="yes",
            state={
                "agent_name": "gemini-3.5-flash-lite",
                "tool_call_id": "tc1",
                "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}],
            },
        )
        r_cfg = chat.send_message.call_args.kwargs["config"]
        assert r_cfg.thinking_config is not None
        assert r_cfg.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
        assert r_cfg.thinking_config.thinking_budget is None
