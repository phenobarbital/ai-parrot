"""FEAT-966 M6/M7: the google_antigravity seat (extended by TASK-6066 and TASK-6067)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile


def test_profile_defaults() -> None:
    profile = GoogleAntigravityDispatchProfile()
    assert profile.bridge_mode == "remote_sync" and profile.thinking_level is None
    assert profile.llm == "google_antigravity:gemini-4-carbon"


async def test_list_environment_files_strict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Page cap reached -> raises with strict=True, returns with the default."""
    pytest.importorskip("parrot.clients.google")
    from parrot.clients.google import gemini4_agents
    from parrot.clients.google.gemini4 import GeminiClient

    client = GeminiClient(api_key="test-key")
    sdk = MagicMock()
    sdk.aio.environments.files.list = AsyncMock(
        side_effect=[
            {"files": [{"path": "strict-1"}], "next_page_token": "strict-p2"},
            {"files": [{"path": "strict-2"}], "next_page_token": "strict-p3"},
            {"files": [{"path": "default-1"}], "next_page_token": "default-p2"},
            {"files": [{"path": "default-2"}], "next_page_token": "default-p3"},
        ]
    )
    client.get_client = AsyncMock(return_value=sdk)
    monkeypatch.setattr(gemini4_agents, "_MAX_FILE_PAGES", 2)

    with pytest.raises(RuntimeError, match="listing exceeded 2 pages; listing incomplete"):
        await client.list_environment_files("env", strict=True)

    assert await client.list_environment_files("env") == [{"path": "default-1"}, {"path": "default-2"}]


@pytest.mark.parametrize(
    ("pages", "reason"),
    [
        ([{"files": [], "next_page_token": "same"}, {"files": [], "next_page_token": "same"}], "repeated"),
        ([{"unexpected": True}], "no file list"),
    ],
)
async def test_list_environment_files_strict_rejects_incomplete(pages: list, reason: str) -> None:
    """A repeated page token or a response without a file list raises under strict=True."""
    pytest.importorskip("parrot.clients.google")
    from parrot.clients.google.gemini4 import GeminiClient

    client = GeminiClient(api_key="test-key")
    sdk = MagicMock()
    sdk.aio.environments.files.list = AsyncMock(side_effect=pages)
    client.get_client = AsyncMock(return_value=sdk)

    with pytest.raises(RuntimeError, match=reason):
        await client.list_environment_files("env", strict=True)
