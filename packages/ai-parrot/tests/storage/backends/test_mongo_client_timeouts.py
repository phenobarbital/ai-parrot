"""issue:f6f1ae2ad07d — the Mongo/DocumentDB client fails fast on an unreachable server (no server needed)."""

from __future__ import annotations

from parrot.storage.backends.mongodb import ConversationMongoBackend


def test_defaults_bound_server_selection_and_connect():
    backend = ConversationMongoBackend(dsn="mongodb://host:27017/parrot")
    assert backend._client_timeouts() == {"serverSelectionTimeoutMS": 5000, "connectTimeoutMS": 5000}


def test_constructor_values_are_used():
    backend = ConversationMongoBackend(
        dsn="mongodb://host:27017/parrot", server_selection_timeout_ms=1500, connect_timeout_ms=700
    )
    assert backend._client_timeouts() == {"serverSelectionTimeoutMS": 1500, "connectTimeoutMS": 700}


def test_dsn_options_win_over_the_defaults():
    backend = ConversationMongoBackend(
        dsn="mongodb://host:27017/parrot?tls=true&serverselectiontimeoutms=30000&retryWrites=false"
    )
    assert backend._client_timeouts() == {"connectTimeoutMS": 5000}
    both = ConversationMongoBackend(dsn="mongodb://h/db?connectTimeoutMS=1&serverSelectionTimeoutMS=2")
    assert both._client_timeouts() == {}


def test_zero_leaves_the_driver_default():
    backend = ConversationMongoBackend(dsn="mongodb://h/db", server_selection_timeout_ms=0, connect_timeout_ms=0)
    assert backend._client_timeouts() == {}
