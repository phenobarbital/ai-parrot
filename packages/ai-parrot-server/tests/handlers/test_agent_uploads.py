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
from parrot.auth.permission import build_principal_context

from parrot.handlers.agent import AgentTalk
from parrot.handlers.agent_voice import AgentVoiceTalk, AgentTranscribeOnly
from parrot.handlers.chat import ChatHandler, BotManagement
from parrot.handlers.comm_center import CommCenterHandler
from parrot.handlers.stores.handler import VectorStoreHandler
from parrot.tools.manager import ToolManager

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
    handler._request = SimpleNamespace(app={}, headers={}, match_info={"agent_id": "upload-agent"})
    handler.query_parameters = lambda _: {}
    handler.handle_upload = AsyncMock(return_value=(attachments, data))
    handler._check_pbac_agent_access = AsyncMock(return_value=None)
    handler._turn_context = build_principal_context("user-1", channel="http", tenant_id="acme")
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


def _tool_manager(name: str) -> MagicMock:
    """Make a typed manager double with a visible registration identity."""
    manager = MagicMock(spec=ToolManager)
    manager.tool_count.return_value = 1
    manager.__len__.return_value = 1
    manager.list_tools.return_value = [name]
    manager._tools = {}
    return manager


class _ScopedAgent(_FakeAgent):
    """Shared bot whose methods observe the active agent and client tool state."""

    def __init__(self) -> None:
        super().__init__(self)
        self.tool_manager = _tool_manager("default")
        self._llm = SimpleNamespace(tool_manager=self.tool_manager, enable_tools=False)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.observed: list[tuple[Any, Any]] = []
        self.calls = 0

    def sync_tools(self) -> None:
        """Mirror the real ToolInterface's client assignment behavior."""
        self._llm.tool_manager = self.tool_manager
        self._llm.enable_tools = True

    async def ask(self, **_: Any) -> SimpleNamespace:
        """Hold the first call open and sample tool bindings on both sides."""
        self.calls += 1
        self.observed.append((self.tool_manager, self._llm.tool_manager))
        if self.calls == 1:
            self.entered.set()
            await self.release.wait()
        self.observed.append((self.tool_manager, self._llm.tool_manager))
        return SimpleNamespace(response="done")

    async def maintenance(self, **kwargs: Any) -> SimpleNamespace:
        """Exercise a background method under the same request scope."""
        return await self.ask(**kwargs)

    async def requires_argument(self, required: str) -> str:
        """Expose a required argument for synchronous validation coverage."""
        return required


def _scoped_handler(agent: _ScopedAgent, manager: Any, **data: Any) -> AgentTalk:
    """Set up a full POST with a user session and a selected manager."""
    handler = _make_post_handler(attachments={}, data={"query": "hello", **data}, agent=agent)
    handler._request.session = {"authenticated": True}
    handler._resolve_bot = AsyncMock(return_value=(agent, False))
    handler._hydrate_cold_session = AsyncMock(return_value=manager)
    handler._apply_user_toolkit_overrides = AsyncMock(return_value=manager)
    handler._sync_brain_admin_tools = AsyncMock()
    handler._filter_tools_for_user = AsyncMock()
    return handler


@pytest.mark.parametrize("default_second", [False, True])
async def test_concurrent_requests_cannot_observe_other_users_tools(default_second: bool) -> None:
    """Different handlers for the same bot serialize custom and default tools."""
    agent = _ScopedAgent()
    original = agent.tool_manager
    first_manager = _tool_manager("first-user")
    second_manager = None if default_second else _tool_manager("second-user")
    first = _scoped_handler(agent, first_manager)
    second = _scoped_handler(agent, second_manager)
    first_task = asyncio.create_task(unwrap(AgentTalk.post)(first))
    await asyncio.wait_for(agent.entered.wait(), 2)
    second_task = asyncio.create_task(unwrap(AgentTalk.post)(second))
    await asyncio.sleep(0)
    assert agent.calls == 1
    second._hydrate_cold_session.assert_not_awaited()
    agent.release.set()
    await asyncio.wait_for(asyncio.gather(first_task, second_task), 2)

    expected_second = original if default_second else second_manager
    assert agent.observed == [(first_manager, first_manager)] * 2 + [(expected_second, expected_second)] * 2
    assert agent.tool_manager is original
    assert agent._llm.tool_manager is original
    assert agent.enable_tools is False
    assert agent._llm.enable_tools is False


async def test_different_agents_are_not_serialized() -> None:
    """The isolation gate is per bot, not one global server lock."""
    agents = [_ScopedAgent(), _ScopedAgent()]
    tasks = [
        asyncio.create_task(unwrap(AgentTalk.post)(_scoped_handler(agent, _tool_manager(str(index)))))
        for index, agent in enumerate(agents)
    ]
    await asyncio.wait_for(asyncio.gather(*(agent.entered.wait() for agent in agents)), 2)
    for agent in agents:
        agent.release.set()
    await asyncio.wait_for(asyncio.gather(*tasks), 2)


async def test_empty_user_manager_does_not_fall_back_to_default_tools() -> None:
    """An explicitly empty user tool scope must not inherit the bot's tools."""
    agent = _ScopedAgent()
    agent.release.set()
    manager = _tool_manager("empty")
    manager.__len__.return_value = 0
    manager.tool_count.return_value = 0
    manager.list_tools.return_value = []
    await unwrap(AgentTalk.post)(_scoped_handler(agent, manager))
    assert agent.observed == [(manager, manager)] * 2


async def test_cancelled_request_restores_exact_client_bindings() -> None:
    """Cancellation restores even a client's distinct original manager/flag."""
    agent = _ScopedAgent()
    original = agent.tool_manager
    client_original = agent._llm.tool_manager = _tool_manager("client-default")
    handler = _scoped_handler(agent, _tool_manager("user"))
    task = asyncio.create_task(unwrap(AgentTalk.post)(handler))
    await asyncio.wait_for(agent.entered.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert agent.tool_manager is original
    assert agent._llm.tool_manager is client_original
    assert agent._llm.enable_tools is False
    assert agent.enable_tools is False
    assert not agent._http_request_lock.locked()


async def test_setup_failure_restores_bindings_and_pandas_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failure after the session REPL is bound but before session entry cannot leak it."""
    import parrot.bots.data as data_module

    agent = _ScopedAgent()
    original = agent.tool_manager
    original_tool = MagicMock(name="original-pandas")
    original_tool.name = "python_pandas"
    session_tool = MagicMock(name="session-pandas")
    session_tool.name = "python_pandas"
    original_tool.create_session_clone.return_value = session_tool
    original._tools["python_pandas"] = original_tool
    agent._get_python_pandas_tool = lambda: original_tool
    session_scope = MagicMock(name="session-scope")
    agent.session_data_tool_scope = MagicMock(return_value=session_scope)
    agent._dataset_manager = SimpleNamespace(set_on_change=MagicMock(side_effect=RuntimeError("setup failed")))
    monkeypatch.setattr(data_module, "PandasAgent", _ScopedAgent)
    handler = _scoped_handler(agent, None)
    handler._user_objects_handler = SimpleNamespace(configure_dataset_manager=AsyncMock(return_value=None))

    with pytest.raises(RuntimeError, match="setup failed"):
        await unwrap(AgentTalk.post)(handler)

    assert agent.tool_manager is original
    assert original._tools["python_pandas"] is original_tool
    original_tool.redirect_to.assert_called_once_with(session_tool)
    original_tool.redirect_to.return_value.__exit__.assert_called_once()
    session_scope.__exit__.assert_called_once()
    assert agent._llm.tool_manager is original
    assert agent._llm.enable_tools is False
    assert not agent._http_request_lock.locked()


async def test_setup_failure_after_user_manager_swap_restores_state(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dataset setup failures restore an already swapped user manager."""
    import parrot.bots.data as data_module

    agent = _ScopedAgent()
    original = agent.tool_manager
    monkeypatch.setattr(data_module, "PandasAgent", _ScopedAgent)
    handler = _scoped_handler(agent, _tool_manager("user"))
    handler._user_objects_handler = SimpleNamespace(
        configure_dataset_manager=AsyncMock(side_effect=RuntimeError("setup failed"))
    )
    with pytest.raises(RuntimeError, match="setup failed"):
        await unwrap(AgentTalk.post)(handler)
    assert agent.tool_manager is original
    assert agent._llm.tool_manager is original
    assert agent._llm.enable_tools is False
    assert agent.enable_tools is False
    assert not agent._http_request_lock.locked()


async def test_stream_holds_scope_until_drain_finishes() -> None:
    """A second request cannot enter while the first stream is being drained."""
    agent = _ScopedAgent()
    first_manager, second_manager = _tool_manager("stream"), _tool_manager("next")
    first = _scoped_handler(agent, first_manager, stream=True)

    async def drain(**_: Any) -> SimpleNamespace:
        await agent.ask()
        return SimpleNamespace(status=200)

    first._handle_stream_response = drain
    first_task = asyncio.create_task(unwrap(AgentTalk.post)(first))
    await asyncio.wait_for(agent.entered.wait(), 2)
    second_task = asyncio.create_task(unwrap(AgentTalk.post)(_scoped_handler(agent, second_manager)))
    await asyncio.sleep(0)
    assert agent.calls == 1
    agent.release.set()
    await asyncio.wait_for(asyncio.gather(first_task, second_task), 2)
    assert agent.observed == [(first_manager, first_manager)] * 2 + [(second_manager, second_manager)] * 2


async def test_background_method_owns_scope_until_execution_finishes() -> None:
    """Responding immediately does not release the running method's tool scope."""
    agent = _ScopedAgent()
    original = agent.tool_manager
    first_manager, second_manager = _tool_manager("background"), _tool_manager("next")
    first = _scoped_handler(agent, first_manager, method_name="maintenance", background=True)
    response = await asyncio.wait_for(unwrap(AgentTalk.post)(first), 2)
    assert response.status == 200
    await asyncio.wait_for(agent.entered.wait(), 2)
    second_task = asyncio.create_task(unwrap(AgentTalk.post)(_scoped_handler(agent, second_manager)))
    await asyncio.sleep(0)
    assert agent.calls == 1
    assert agent.tool_manager is first_manager
    agent.release.set()
    await asyncio.wait_for(second_task, 2)
    assert agent.observed == [(first_manager, first_manager)] * 2 + [(second_manager, second_manager)] * 2
    assert agent.tool_manager is original
    assert agent._llm.tool_manager is original
    assert agent._llm.enable_tools is False


@pytest.mark.parametrize("method", ["missing_method", "requires_argument"])
async def test_invalid_background_method_still_returns_client_error(method: str) -> None:
    """Invalid method names and arguments keep synchronous HTTP 400 responses."""
    agent = _ScopedAgent()
    handler = _scoped_handler(agent, None, method_name=method, background=True)
    response = await asyncio.wait_for(unwrap(AgentTalk.post)(handler), 2)
    assert response.status == 400
    assert agent.calls == 0
    assert not agent._http_request_lock.locked()


async def test_cancelled_background_waiter_observes_late_setup_failure() -> None:
    """A disconnected caller cannot leave a later setup exception unobserved."""
    agent = _ScopedAgent()
    handler = _scoped_handler(agent, None, method_name="maintenance", background=True)
    started, release, logged = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def fail_setup(*_: Any) -> None:
        started.set()
        await release.wait()
        raise RuntimeError("late setup failure")

    handler._hydrate_cold_session = fail_setup
    handler.logger.error.side_effect = lambda *args, **kwargs: logged.set()
    task = asyncio.create_task(unwrap(AgentTalk.post)(handler))
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await asyncio.wait_for(logged.wait(), 2)
    handler.logger.error.assert_called_once()
    assert str(handler.logger.error.call_args.kwargs["exc_info"][1]) == "late setup failure"
    assert not agent._http_request_lock.locked()
