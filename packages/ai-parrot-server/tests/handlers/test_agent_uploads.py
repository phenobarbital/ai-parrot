"""Regression coverage for AgentTalk upload persistence and responses."""

from __future__ import annotations

import logging
import asyncio
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from inspect import unwrap
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.handlers.agent import AgentTalk
from parrot.handlers.agent_voice import AgentVoiceTalk, AgentTranscribeOnly
from parrot.handlers.chat import ChatHandler, BotManagement
from parrot.handlers.comm_center import CommCenterHandler
from parrot.handlers.stores.handler import VectorStoreHandler

UPLOAD_HANDLERS = (
    AgentTalk,
    AgentVoiceTalk,
    AgentTranscribeOnly,
    ChatHandler,
    BotManagement,
    CommCenterHandler,
    VectorStoreHandler,
)


class _UploadPart:
    """Multipart part with real content and asynchronous chunk delivery."""

    def __init__(self, filename: str | None, content: bytes, name: str = "file") -> None:
        self.filename = filename
        self.name = name
        self.headers = {"Content-Type": "text/plain"}
        self.content = content

    async def read_chunk(self) -> bytes:
        """Yield once to allow concurrent upload writers to interleave."""
        await asyncio.sleep(0)
        content, self.content = self.content, b""
        return content

    async def text(self) -> str:
        """Return a textual form field."""
        return self.content.decode()


def _upload_request(parts: list[_UploadPart]) -> SimpleNamespace:
    """Build the multipart reader consumed by the installed Navigator writer."""

    async def reader() -> AsyncIterator[_UploadPart]:
        for part in parts:
            yield part

    return SimpleNamespace(
        headers={"Content-Type": "multipart/form-data; boundary=test"},
        multipart=AsyncMock(side_effect=reader),
    )


@pytest.mark.parametrize("handler_type", UPLOAD_HANDLERS)
@pytest.mark.parametrize("absolute", [False, True])
async def test_upload_filename_cannot_select_path(
    handler_type: type, absolute: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even an explicit preserve request cannot overwrite a client-selected path."""
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(upload_dir))
    sentinel = tmp_path / "outside.txt"
    sentinel.write_bytes(b"original")
    filename = str(sentinel) if absolute else "../outside.txt"
    handler = handler_type.__new__(handler_type)
    request = _upload_request([_UploadPart(filename, b"untrusted")])

    files, fields = await handler.handle_upload(request, preserve_filenames=True)

    uploaded = files["file"][0]
    assert sentinel.read_bytes() == b"original"
    assert uploaded["file_path"].parent == upload_dir
    assert uploaded["file_path"].read_bytes() == b"untrusted"
    assert uploaded["file_name"] == filename
    assert uploaded["mime_type"] == "text/plain"
    assert fields == {}


@pytest.mark.parametrize("handler_type", UPLOAD_HANDLERS)
async def test_duplicate_upload_names_are_independent(
    handler_type: type, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same-name files remain independent both within and across requests."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    first = handler_type.__new__(handler_type)
    second = handler_type.__new__(handler_type)
    results = await asyncio.gather(
        first.handle_upload(_upload_request([_UploadPart("same.txt", b"one"), _UploadPart("same.txt", b"two")])),
        second.handle_upload(_upload_request([_UploadPart("same.txt", b"three")])),
    )
    entries = [entry for files, _ in results for entry in files["file"]]
    assert len({entry["file_path"] for entry in entries}) == 3
    assert [entry["file_path"].read_bytes() for entry in entries] == [b"one", b"two", b"three"]
    assert all(entry["file_name"] == "same.txt" for entry in entries)


async def test_upload_filter_fields_and_default_extension(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Safe allocation preserves Navigator's field filter and extension contracts."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    handler = AgentTalk.__new__(AgentTalk)
    handler._request = _upload_request(
        [
            _UploadPart("ignored.txt", b"skip", name="other"),
            _UploadPart("report", b"kept"),
            _UploadPart(None, b"summarize", name="query"),
        ]
    )

    files, fields = await handler.handle_upload(form_key="file", ext=".data")

    assert set(files) == {"file"}
    assert files["file"][0]["file_path"].suffix == ".data"
    assert files["file"][0]["file_path"].read_bytes() == b"kept"
    assert fields == {"query": "summarize"}
    assert len(list(tmp_path.iterdir())) == 1


def _make_handler() -> AgentTalk:
    """Build an AgentTalk instance without navigator's application setup."""
    handler = AgentTalk.__new__(AgentTalk)
    handler.logger = MagicMock(spec=logging.Logger)
    handler.json_response = lambda content, status=200: SimpleNamespace(content=content, status=status)
    return handler


class _FakeAgent:
    """Minimal agent that binds a supplied bot for one request."""

    def __init__(self, bot: Any) -> None:
        self.name = "upload-agent"
        self.tool_manager = MagicMock()
        self.enable_tools = False
        self._bot = bot

    @asynccontextmanager
    async def session(self, **_: Any):
        """Yield the request-scoped bot."""
        yield self._bot


def _make_post_handler(*, attachments: dict[str, Any], data: dict[str, Any], agent: _FakeAgent) -> AgentTalk:
    """Build the narrow POST surface needed to exercise the upload branch."""
    handler = _make_handler()
    handler._request = SimpleNamespace(app={}, match_info={"agent_id": "upload-agent"})
    handler.query_parameters = lambda _: {}
    handler.handle_upload = AsyncMock(return_value=(attachments, data))
    handler._check_pbac_agent_access = AsyncMock(return_value=None)
    handler._get_user_session = AsyncMock(return_value=("user-1", "session-1"))
    handler._resolve_bot = AsyncMock(return_value=(agent, True))
    handler._get_output_format = lambda *_: "json"
    handler._speak_text_to_avatar = AsyncMock()
    handler._format_response = MagicMock(return_value=SimpleNamespace(status=200))
    return handler


class TestUploadPersistence:
    """Uploads persist before AgentTalk branches on a chat query."""

    @pytest.mark.asyncio
    async def test_upload_with_query_persists_file(self) -> None:
        """Spec AC2: a file-plus-prompt request persists the file."""
        bot = SimpleNamespace(
            handle_files=AsyncMock(return_value={"files": [{"file_id": "file-1"}], "dataframes": [], "errors": []}),
            ask=AsyncMock(return_value=SimpleNamespace(response="done")),
        )
        handler = _make_post_handler(
            attachments={"report.docx": b"document"}, data={"query": "attach this"}, agent=_FakeAgent(bot)
        )

        response = await unwrap(AgentTalk.post)(handler)

        assert response.status == 200
        bot.handle_files.assert_awaited_once_with({"report.docx": b"document"})
        bot.ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_upload_only_reports_stored_files(self) -> None:
        """Upload responses expose files, dataframes, errors, and agent."""
        handler = _make_handler()

        response = await handler._handle_attachments(
            SimpleNamespace(name="upload-agent"),
            {"files": [{"file_id": "file-1"}], "dataframes": ["sheet"], "errors": []},
        )

        assert response.status == 200
        assert response.content == {
            "files": [{"file_id": "file-1"}],
            "dataframes": ["sheet"],
            "errors": [],
            "agent": "upload-agent",
        }
        assert "added_files" not in response.content

    @pytest.mark.asyncio
    async def test_nothing_stored_is_not_success(self) -> None:
        """Spec AC3: an upload that stores nothing returns a client error."""
        handler = _make_handler()

        response = await handler._handle_attachments(
            SimpleNamespace(name="upload-agent"),
            {"files": [], "dataframes": [], "errors": [{"filename": "bad.docx", "error": "invalid"}]},
        )

        assert response.status == 400
        assert response.content["errors"] == [{"filename": "bad.docx", "error": "invalid"}]

    @pytest.mark.asyncio
    async def test_persistence_failure_does_not_break_chat(self) -> None:
        """A handle_files failure is logged while the prompt still runs."""
        bot = SimpleNamespace(
            handle_files=AsyncMock(side_effect=RuntimeError("storage unavailable")),
            ask=AsyncMock(return_value=SimpleNamespace(response="answer")),
        )
        handler = _make_post_handler(
            attachments={"report.docx": b"document"}, data={"query": "summarize"}, agent=_FakeAgent(bot)
        )

        response = await unwrap(AgentTalk.post)(handler)

        assert response.status == 200
        bot.ask.assert_awaited_once()
        handler.logger.error.assert_called_once()
