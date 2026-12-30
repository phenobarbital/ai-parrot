"""Navigator session round trips and trust boundaries for PATCH MCP descriptors."""

from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace
from typing import Any

import pytest
from navigator_session.conf import SESSION_ID
from navigator_session.data import SessionData

from parrot.handlers.session_mcp import read_servers, requested_servers, session_mcp_key, write_servers
from parrot.tools.manager import ToolManager

AGENT = SimpleNamespace(name="display", _tooling_ref="stable")
SERVER = {"name": "weather", "url": "https://example.org/mcp", "allowed_tools": ["forecast"]}


def scoped_key(session: SessionData) -> str:
    """Obtain the key for the test principal."""
    key = session_mcp_key(session, AGENT, "42", "tenant")
    assert key
    return key


@pytest.fixture
def saved() -> SessionData:
    """Seed a real Navigator session with a manager and two descriptors."""
    session = SessionData(data={SESSION_ID: "browser"})
    session["stable_tool_manager"] = ToolManager()
    write_servers(session, scoped_key(session), requested_servers({"mcp_servers": [SERVER, {"name": "host"}]}))
    return session


def test_cold_session(saved: SessionData) -> None:
    """Only descriptors survive JSON serialization."""
    assert saved.is_changed
    assert "stable_tool_manager" in saved.session_objects()
    raw = json.dumps(saved.session_data())
    assert "tool_manager" not in raw
    cold = SessionData(data=json.loads(raw))
    assert read_servers(cold, scoped_key(cold)) == requested_servers({"mcp_servers": [SERVER, {"name": "host"}]})
    assert not cold.session_objects()


@pytest.mark.parametrize("dimension", ["session", "agent", "tenant", "user"])
def test_scoped_replay(saved: SessionData, dimension: str) -> None:
    """A copied value also fails validation under the new key."""
    cold = SessionData(data={**saved.session_data(), SESSION_ID: "other" if dimension == "session" else "browser"})
    key = session_mcp_key(
        cold,
        SimpleNamespace(name="display") if dimension == "agent" else AGENT,
        "4" if dimension == "user" else "42",
        None if dimension == "tenant" else "tenant",
    )
    assert key and key != scoped_key(saved)
    assert not read_servers(cold, key)
    cold[key] = saved[scoped_key(saved)]
    assert not read_servers(cold, key)


def test_invalid_sessions(saved: SessionData) -> None:
    """Expired, revoked and anonymous sessions cannot restore a manager."""
    key = scoped_key(saved)
    assert session_mcp_key(saved, AGENT, None, "tenant") is None
    assert session_mcp_key({}, AGENT, "42", "tenant") is None
    assert not read_servers(saved, None)
    assert not read_servers(SessionData(data={**saved.session_data(), "renewal_expires_at": 1}), key)
    saved.invalidate()
    assert not read_servers(saved, key)


@pytest.mark.parametrize(
    "change",
    [{"version": "v2"}, {"extra": 0}, {"servers": [SERVER, SERVER]}, {"servers": [SERVER, {"name": "*"}]}],
)
def test_invalid_document(saved: SessionData, change: dict[str, Any]) -> None:
    """Corruption anywhere invalidates the entire stored value."""
    key = scoped_key(saved)
    saved[key] = {**saved[key], **change}
    assert read_servers(saved, key) == []


def test_update_precedence_and_clear(saved: SessionData) -> None:
    """An update preserves other names and a nested empty array explicitly clears."""
    key = scoped_key(saved)
    saved.is_changed = False
    write_servers(saved, key, requested_servers({"tool_config": {"tools": []}}))
    assert not saved.is_changed
    replacement = {"name": "weather", "blocked_tools": ["forecast"]}
    body = {"tool_config": {"mcp_servers": [SERVER, replacement]}, "mcp_servers": [{"name": "ignored"}]}
    original = deepcopy(body)
    updates = requested_servers(body)
    assert updates == requested_servers({"mcp_servers": [replacement]})
    for _ in range(2):
        before = saved[key]
        write_servers(saved, key, updates)
        assert saved.is_changed and saved[key] is not before
        assert saved[key]["servers"] == [replacement, {"name": "host"}]
    assert body == original
    write_servers(saved, key, requested_servers({"tool_config": {"mcp_servers": []}, "mcp_servers": [SERVER]}))
    assert read_servers(saved, key) == []


@pytest.mark.parametrize(
    "unsafe",
    [
        {"headers": {"Authorization": "PRIVATE"}},
        {"auth_config": {"token": "PRIVATE"}},
        {"auth_type": "bearer"},
        {"env": {"TOKEN": "PRIVATE"}},
        {"url": "https://user:PRIVATE@example.org/mcp"},
        {"url": "https://example.org/mcp?token=PRIVATE"},
        {"url": "https://example.org/mcp#PRIVATE"},
        {"url": "https://example.org/mcp/PRIVATE"},
        {"command": "PRIVATE"},
        {"client": object()},
        {"name": "*"},
    ],
)
def test_secrets(saved: SessionData, unsafe: dict[str, Any], caplog: pytest.LogCaptureFixture) -> None:
    """No exception, log, or persisted field discloses rejected input."""
    for body in ({"mcp_servers": [{**SERVER, **unsafe}]}, {"tool_config": {"mcp_servers": [unsafe]}}):
        with pytest.raises(ValueError) as caught:
            write_servers(saved, scoped_key(saved), requested_servers(body))
        assert caught.value.__context__ is None
        assert "PRIVATE" not in str(caught.value) + caplog.text + json.dumps(saved.session_data())


@pytest.mark.parametrize("invalid", [None, "server", {}, [None]])
def test_invalid_shapes(invalid: Any) -> None:
    """Malformed input never silently clears existing configuration."""
    with pytest.raises(ValueError):
        requested_servers({"mcp_servers": invalid})
