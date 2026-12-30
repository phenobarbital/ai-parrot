"""Regression tests for the authenticated user WebSocket registry."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from navigator_auth.conf import AUTH_SESSION_OBJECT

from parrot.handlers import user as user_module
from parrot.handlers.user import UserSocketManager


class FakeWebSocket:
    """Minimal socket used to exercise manager state without a network server."""

    def __init__(self) -> None:
        self.closed = False
        self.sent: list[str] = []

    async def send_str(self, message: str) -> None:
        """Record a delivered message."""
        self.sent.append(message)

    async def close(self, **kwargs: Any) -> None:
        """Mark the socket closed."""
        self.closed = True


class FakeRequest(dict):
    """Per-connection request: only its private mapping is used."""


def connection() -> dict[str, Any]:
    """Client info as the base manager builds it for one connection."""
    return {"request": FakeRequest()}


def fake_idp(monkeypatch: pytest.MonkeyPatch, tokens: dict[str, dict[str, Any]]) -> None:
    """Admit exactly the tokens in ``tokens``; removing one revokes it."""

    async def validate(request: Any, token: str) -> tuple[None, dict[str, Any]] | None:
        return (None, tokens[token]) if token in tokens else None

    monkeypatch.setattr(user_module, "validate_navigator_token", validate)


ALICE = {"user_id": 1, "username": "alice"}
BOB = {"user_id": 2, "username": "bob"}


async def authenticate(manager: UserSocketManager, socket: FakeWebSocket, info: dict[str, Any], token: str) -> bool:
    """Send an ``auth`` frame."""
    return await manager.on_message(socket, "default", "auth", {"token": token}, "", info, None)


def make_manager() -> UserSocketManager:
    """Build a manager without registering routes or external resources."""
    manager = object.__new__(UserSocketManager)
    manager.authenticated_users = {}
    manager.user_sockets = {}
    manager.pending_auth = set()
    manager.default_channels = []
    manager.channel_subscriptions = {}
    manager.channels = {}
    manager.custom_message_handlers = []
    manager.on_message_callbacks = {}
    manager.redis = None
    manager.logger = MagicMock()
    return manager


@pytest.mark.asyncio
async def test_repeated_authentication_of_one_socket_is_idempotent() -> None:
    """A duplicate auth frame must not mint a suffixed username or extra success frame."""
    manager = make_manager()
    socket = FakeWebSocket()
    manager._validate_token = AsyncMock(return_value={"username": "user@example.com", "user_id": "1"})
    manager._store_user_info = AsyncMock()

    info = connection()

    assert await manager._handle_auth(socket, {"token": "token"}, info)
    assert await manager._handle_auth(socket, {"token": "token"}, info)

    assert list(manager.user_sockets) == ["user@example.com"]
    assert manager.user_sockets["user@example.com"] == {socket}
    assert len(socket.sent) == 1
    manager._validate_token.assert_awaited_once()
    manager._store_user_info.assert_awaited_once()


@pytest.mark.asyncio
async def test_multiple_sockets_share_canonical_username_and_cleanup_last_socket() -> None:
    """Multiple tabs remain reachable as one user until the final disconnect."""
    manager = make_manager()
    first_socket = FakeWebSocket()
    second_socket = FakeWebSocket()
    user_info: dict[str, Any] = {"username": "user@example.com", "user_id": "1"}
    manager.authenticated_users[first_socket] = user_info.copy()
    manager.authenticated_users[second_socket] = user_info.copy()
    manager.user_sockets["user@example.com"] = {first_socket, second_socket}
    manager._remove_user_info = AsyncMock()

    assert await manager.send_direct_message("sender", "user@example.com", "hello")
    assert len(first_socket.sent) == 1
    assert len(second_socket.sent) == 1

    await manager.on_disconnect(first_socket, "default", {})
    assert manager.user_sockets["user@example.com"] == {second_socket}
    manager._remove_user_info.assert_not_awaited()

    await manager.on_disconnect(second_socket, "default", {})
    assert "user@example.com" not in manager.user_sockets
    manager._remove_user_info.assert_awaited_once_with("user@example.com")


@pytest.mark.asyncio
async def test_user_socket_rejects_changed_subject(monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither registry nor subscriptions change when the subject changes."""
    fake_idp(monkeypatch, {"alice": ALICE, "alice-2": ALICE, "bob": BOB})
    manager = make_manager()
    manager.default_channels = ["information"]
    socket, info = FakeWebSocket(), connection()

    assert await authenticate(manager, socket, info, "alice")
    assert not await authenticate(manager, socket, info, "bob")

    assert manager.authenticated_users[socket]["username"] == "alice"
    assert manager.user_sockets == {"alice": {socket}}
    assert manager.channel_subscriptions == {"information": [socket]}

    sent = len(socket.sent)
    assert await authenticate(manager, socket, info, "alice-2")
    assert len(socket.sent) == sent
    assert info["request"][user_module._TOKEN_KEY] == "alice-2"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "session",
    [{"username": "bob"}, {"user_id": 2}, {AUTH_SESSION_OBJECT: {"user_id": 2}}],
)
async def test_token_contradicting_the_session_is_not_registered(
    monkeypatch: pytest.MonkeyPatch, session: dict[str, Any]
) -> None:
    """The connection's session subject must match the token."""
    fake_idp(monkeypatch, {"alice": ALICE})
    manager = make_manager()
    socket = FakeWebSocket()

    assert not await manager.on_message(socket, "default", "auth", "alice", "", connection(), session)

    assert not manager.authenticated_users
    assert not manager.user_sockets


@pytest.mark.asyncio
@pytest.mark.parametrize("claims", [None, {"user_id": 1}])
async def test_refused_or_nameless_token_is_not_registered(
    monkeypatch: pytest.MonkeyPatch, claims: dict[str, Any] | None
) -> None:
    """A rejected token, or one naming no user, never registers anyone."""
    fake_idp(monkeypatch, {} if claims is None else {"token": claims})
    manager = make_manager()
    manager.default_channels = ["information"]
    socket = FakeWebSocket()

    assert not await authenticate(manager, socket, connection(), "token")

    assert not manager.authenticated_users
    assert not manager.user_sockets
    assert not manager.channel_subscriptions


@pytest.mark.asyncio
@pytest.mark.parametrize("handler", ["on_message", "_on_message", "_on_direct"])
async def test_revocation_closes_only_the_revoked_socket(monkeypatch: pytest.MonkeyPatch, handler: str) -> None:
    """Protected activity with a revoked token sends nothing and unregisters that socket."""
    tokens = {"first": ALICE, "second": ALICE}
    fake_idp(monkeypatch, tokens)
    manager = make_manager()
    manager.default_channels = ["information"]
    manager._remove_user_info = AsyncMock()
    first, second = FakeWebSocket(), FakeWebSocket()
    first_info = connection()
    assert await authenticate(manager, first, first_info, "first")
    assert await authenticate(manager, second, connection(), "second")
    manager.channels = {"default": [first, second]}
    received = len(second.sent)

    del tokens["first"]
    if handler == "_on_direct":
        await manager._on_direct(first, "default", "alice", {"content": "hi"}, first_info)
    else:
        await getattr(manager, handler)(first, "default", "message", "hi", "", first_info, None)

    assert first.closed and not second.closed
    assert len(second.sent) == received
    assert manager.user_sockets == {"alice": {second}}
    assert manager.channel_subscriptions["information"] == [second]
    manager._remove_user_info.assert_not_awaited()


@pytest.mark.asyncio
async def test_base_manager_paths_require_authentication(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unauthenticated sockets neither send through nor receive from the base relays."""
    fake_idp(monkeypatch, {"alice": ALICE, "bob": BOB})
    manager = make_manager()
    alice, bob, anonymous = FakeWebSocket(), FakeWebSocket(), FakeWebSocket()
    alice_info = connection()
    assert await authenticate(manager, alice, alice_info, "alice")
    assert await authenticate(manager, bob, connection(), "bob")
    manager.channels = {"default": [alice, bob, anonymous]}
    for socket in (alice, bob, anonymous):
        socket.sent.clear()

    await manager._on_message(anonymous, "default", "message", "spam", "alice", connection(), None)
    await manager._on_direct(anonymous, "default", "bob", {"content": "spam"}, connection())
    assert not alice.sent and not bob.sent
    assert len(anonymous.sent) == 2

    anonymous.sent.clear()
    await manager._on_message(alice, "default", "message", "hello", "spoofed", alice_info, None)
    assert bob.sent and not anonymous.sent

    bob.sent.clear()
    await manager._on_direct(alice, "default", "bob", {"from": "spoofed", "content": "psst"}, alice_info)
    assert len(bob.sent) == 1 and "spoofed" not in bob.sent[0] and "alice" in bob.sent[0]
