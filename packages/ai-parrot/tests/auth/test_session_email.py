"""FEAT-940 Module 5: resolve_session_email lookup order."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from parrot.auth.session_identity import _conf, resolve_session_email


class _BrokenSession:
    """A session whose ``get`` always fails."""

    def get(self, key: str, default: Any = None) -> Any:
        """Raise instead of returning a value."""
        raise TypeError("broken session")


def test_resolve_session_email_order() -> None:
    """Identity attr, then flat session key, then nested session object; invalid/missing ⇒ None."""
    nested_key = _conf("AUTH_SESSION_OBJECT", "session")
    anonymous = SimpleNamespace(user=SimpleNamespace())

    # Identity attribute wins over the session.
    identified = SimpleNamespace(user=SimpleNamespace(email="a@x.com"))
    assert resolve_session_email(identified, session={"email": "other@x.com"}) == "a@x.com"

    # Flat session key, preferred over the nested object.
    session = {"email": "b@x.com", nested_key: {"email": "other@x.com"}}
    assert resolve_session_email(anonymous, session=session) == "b@x.com"

    # Nested session object.
    assert resolve_session_email(anonymous, session={nested_key: {"email": "c@x.com"}}) == "c@x.com"

    # ``request.session`` is used when no session is passed.
    with_session = SimpleNamespace(user=None, session={"email": "d@x.com"})
    assert resolve_session_email(with_session) == "d@x.com"

    # Invalid or missing values.
    invalid = SimpleNamespace(user=SimpleNamespace(email="not-an-email"))
    assert resolve_session_email(invalid, session={"email": "not-an-email"}) is None
    assert resolve_session_email(anonymous, session={}) is None
    assert resolve_session_email(None) is None
    assert resolve_session_email(anonymous, session=_BrokenSession()) is None
