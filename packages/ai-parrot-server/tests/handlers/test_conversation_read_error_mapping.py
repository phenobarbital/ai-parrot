"""FEAT-886 — conversation read handlers map typed storage failures to 410 / 503 (never an empty 200)."""
from __future__ import annotations

import ast
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from parrot.auth.permission import build_principal_context
from aiohttp import web

import parrot.handlers.agent as agent_module
from parrot.handlers import chat_interaction, threads
from parrot.handlers.agent import AgentTalk
from parrot.memory.hydration import HydrationUnavailableError, SessionDeletedError
from parrot.storage.errors import ConversationDeletedError, StorageUnavailableError, StorageWriteError

SRC = Path(__file__).resolve().parents[2] / "src" / "parrot" / "handlers"


class _View:
    def error(self, response=None, status=500):
        return (status, response)


@pytest.mark.parametrize("module", [threads, chat_interaction])
def test_status_mapping(module):
    assert module._storage_error_response(_View(), ConversationDeletedError("x"))[0] == 410
    assert module._storage_error_response(_View(), StorageUnavailableError("x"))[0] == 503
    assert module._storage_error_response(_View(), StorageWriteError("x"))[0] == 503


@pytest.mark.parametrize("filename, expected", [("threads.py", 2), ("chat_interaction.py", 2)])
def test_every_storage_read_is_guarded(filename, expected):
    tree = ast.parse((SRC / filename).read_text(encoding="utf-8"))
    guarded = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and any(
                isinstance(h.type, ast.Name) and h.type.id == "StorageError" for h in node.handlers):
            calls = [n.func.attr for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
            if "list_user_conversations" in calls or "load_conversation" in calls:
                guarded += 1
    assert guarded == expected


def _delete_method():
    tree = ast.parse((SRC / "threads.py").read_text(encoding="utf-8"))
    return next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "delete")


def test_thread_delete_requires_an_agent_id_and_maps_storage_errors():
    fn = _delete_method()
    src = ast.unparse(fn)
    assert "if not agent_id" in src and "status=400" in src  # a delete without an agent would fence nothing
    handlers = [h for n in ast.walk(fn) if isinstance(n, ast.Try) for h in n.handlers]
    assert any(isinstance(h.type, ast.Name) and h.type.id == "StorageError" for h in handlers)


def _agenttalk_talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:
    """Build the narrow AgentTalk POST surface used by the history-failure tests."""
    handler = AgentTalk.__new__(AgentTalk)
    handler.logger = logging.getLogger("test.agenttalk.error_mapping")
    handler._request = SimpleNamespace(headers={}, app={})
    handler._get_output_format = lambda *_: "json"
    handler._filter_datasets_for_user = AsyncMock()
    handler._speak_text_to_avatar = AsyncMock()
    handler._turn_auth_requirement = MagicMock(return_value=None)
    handler._format_response = MagicMock(return_value=web.json_response({"status": "success"}))
    context = build_principal_context("user-1", channel="http", tenant_id="acme")
    monkeypatch.setattr(agent_module, "authorize_protected_action", AsyncMock(return_value=context))
    return handler


def _history_failing_agent(error: Exception) -> MagicMock:
    """Agent double whose turn raises the typed history failure from inside ask()."""
    agent = MagicMock()
    agent.name = "history-agent"
    agent.tool_manager = None
    agent.enable_tools = False

    class _Session:
        async def __aenter__(self):
            return agent

        async def __aexit__(self, *exc):
            return False

    agent.session = MagicMock(return_value=_Session())
    agent.ask = AsyncMock(side_effect=error)
    return agent


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error, expected_status, expected_message",
    [
        (SessionDeletedError("tombstoned"), 410, "This conversation was deleted"),
        (HydrationUnavailableError("backend down"), 503, "Conversation history is temporarily unavailable"),
    ],
)
async def test_agenttalk_maps_session_deleted_and_hydration_failures(
    monkeypatch: pytest.MonkeyPatch, error: Exception, expected_status: int, expected_message: str
) -> None:
    """A deleted session answers 410 and an unreadable history 503 — never the 400 BaseHandler.error falls back to."""
    talk = _agenttalk_talk(monkeypatch)
    agent = _history_failing_agent(error)

    response = await talk._post_with_agent(
        agent,
        data={"query": "hello"},
        attachments={},
        qs={},
        method_name=None,
        user_id="user-1",
        user_session="session-1",
        request_session=None,
        is_user_bot=True,
    )

    assert response.status == expected_status
    import json

    assert json.loads(response.body) == {"message": expected_message}


def _fn(filename, name, cls=None):
    tree = ast.parse((SRC / filename).read_text(encoding="utf-8"))
    scope = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == cls) if cls else tree
    return next(n for n in ast.walk(scope) if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name == name)


def _storage_calls_guarded(fn, methods):
    guarded = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Try) and any(isinstance(h.type, ast.Name) and h.type.id == "StorageError"
                                             for h in node.handlers):
            for call in ast.walk(node):
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in methods:
                    guarded.add(call.func.attr)
    return guarded


def test_message_reads_without_an_agent_are_refused():
    for filename, name, cls in (("threads.py", "get", "ThreadDetailView"),
                                ("chat_interaction.py", "_get_conversation_messages", None)):
        src = ast.unparse(_fn(filename, name, cls))
        assert "if not agent_id" in src and "status=400" in src, (filename, name)


def test_every_storage_write_of_the_chat_handlers_maps_storage_errors():
    chat = ast.parse((SRC / "chat_interaction.py").read_text(encoding="utf-8"))
    guarded = set()
    for node in ast.walk(chat):
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            guarded |= _storage_calls_guarded(node, {"delete_conversation", "delete_turn",
                                                     "update_conversation_title"})
    assert guarded == {"delete_conversation", "delete_turn", "update_conversation_title"}
    patch = _fn("threads.py", "patch", "ThreadDetailView")
    assert {"assert_conversation_active", "update_conversation_title"} <= _storage_calls_guarded(
        patch, {"assert_conversation_active", "update_conversation_title"})


def test_conversation_creates_and_the_direct_thread_write_map_storage_errors():
    for filename, _cls in (("threads.py", "ThreadListView"), ("chat_interaction.py", None)):
        tree = ast.parse((SRC / filename).read_text(encoding="utf-8"))
        guarded = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and node.name == "post":
                guarded |= _storage_calls_guarded(node, {"create_conversation"})
        assert guarded == {"create_conversation"}, filename
    patch = _fn("threads.py", "patch", "ThreadDetailView")
    assert _storage_calls_guarded(patch, {"update_thread"}) == {"update_thread"}

