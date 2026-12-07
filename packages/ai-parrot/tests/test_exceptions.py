# -*- coding: utf-8 -*-
"""Unit tests for parrot/exceptions.py (pure Python implementation).

These tests target the pure Python source file directly via importlib so they
remain valid even while the legacy compiled ``exceptions.so`` is still present
in the package directory (before TASK-226 removes it).
"""
import importlib.util
import sys
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Load the .py module directly — bypasses the compiled .so if still present
# ---------------------------------------------------------------------------
# FEAT-617: the uv-workspace layout moved the package under src/; this test still
# loads the .py by path on purpose (bypassing any stale compiled .so -- see above).
_PY_PATH = Path(__file__).parent.parent / "src" / "parrot" / "exceptions.py"
_spec = importlib.util.spec_from_file_location("parrot.exceptions_py", _PY_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

ParrotError = _mod.ParrotError
ConfigError = _mod.ConfigError
SpeechGenerationError = _mod.SpeechGenerationError
DriverError = _mod.DriverError
ToolError = _mod.ToolError
PublicAgentError = _mod.PublicAgentError
find_public_error = _mod.find_public_error
typed_reply_errors = _mod.typed_reply_errors


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------
class FakeMsg:
    """Object with a .message attribute — tests object-based message extraction."""

    message = "from object"


# ---------------------------------------------------------------------------
# ParrotError base behaviour
# ---------------------------------------------------------------------------

def test_parrot_error_message_string():
    assert ParrotError("hello").message == "hello"


def test_parrot_error_message_object():
    e = ParrotError(FakeMsg())
    assert e.message == "from object"


def test_parrot_error_str():
    assert str(ParrotError("x")) == "x"


def test_parrot_error_repr():
    assert repr(ParrotError("x")) == "x"


def test_parrot_error_get():
    assert ParrotError("x").get() == "x"


def test_parrot_error_stacktrace():
    e = ParrotError("x", stacktrace="traceback here")
    assert e.stacktrace == "traceback here"


def test_parrot_error_stacktrace_default_none():
    assert ParrotError("x").stacktrace is None


def test_parrot_error_is_exception():
    assert isinstance(ParrotError("x"), Exception)


# ---------------------------------------------------------------------------
# Subclass hierarchy
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("cls", [
    ConfigError,
    SpeechGenerationError,
    DriverError,
    ToolError,
])
def test_subclass_is_parrot_error(cls):
    assert isinstance(cls("x"), ParrotError)


@pytest.mark.parametrize("cls", [
    ConfigError,
    SpeechGenerationError,
    DriverError,
    ToolError,
])
def test_subclass_is_exception(cls):
    assert isinstance(cls("x"), Exception)


# ---------------------------------------------------------------------------
# Catch semantics
# ---------------------------------------------------------------------------

def test_raise_and_catch_as_parrot_error():
    with pytest.raises(ParrotError):
        raise ConfigError("cfg error")


def test_raise_and_catch_as_exception():
    with pytest.raises(Exception):
        raise ToolError("tool error")


def test_catch_specific_subclass():
    with pytest.raises(DriverError):
        raise DriverError("driver error")


# ---------------------------------------------------------------------------
# Pure Python subclassability — would TypeError on Cython cdef class
# ---------------------------------------------------------------------------

def test_pure_python_subclassable():
    class MyError(ParrotError):
        pass

    e = MyError("custom")
    assert isinstance(e, ParrotError)
    assert e.message == "custom"
    assert str(e) == "custom"
    assert repr(e) == "custom"
    assert e.get() == "custom"


def test_public_agent_error_attributes():
    details = {"field": "x"}
    err = PublicAgentError("Doc changed", code="doc_conflict", details=details)
    assert err.message == "Doc changed"
    assert err.code == "doc_conflict"
    assert err.details == {"field": "x"}
    details["field"] = "y"
    assert err.details == {"field": "x"}
    assert err.status == 422
    assert str(err) == "Doc changed"


@pytest.mark.parametrize(
    "kwargs",
    [{"code": "Bad Code"}, {"code": ""}, {"code": "ok", "status": 200}, {"code": "ok", "status": 600}],
)
def test_public_agent_error_rejects_bad_code_and_status(kwargs):
    with pytest.raises(ValueError):
        PublicAgentError("m", **kwargs)


def test_find_public_error_wrapped_and_cycle():
    pub = PublicAgentError("p", code="c")
    # (a) __cause__
    try:
        try:
            raise pub
        except PublicAgentError as e:
            raise RuntimeError("wrap") from e
    except RuntimeError as wrapped:
        assert find_public_error(wrapped) is pub
    # (b) __context__ only
    try:
        try:
            raise pub
        except PublicAgentError:
            raise RuntimeError("ctx")  # noqa: B904 - context-only on purpose
    except RuntimeError as ctx:
        assert find_public_error(ctx) is pub
    # (c) cycle
    a, b = RuntimeError("a"), RuntimeError("b")
    a.__context__ = b
    b.__context__ = a
    assert find_public_error(a) is None
    # (d) depth: public error at link 9 is not found; at link 8 it is
    def chain(depth):
        cur = pub
        for i in range(depth - 1):
            nxt = RuntimeError(str(i))
            nxt.__cause__ = cur
            cur = nxt
        return cur
    assert find_public_error(chain(8)) is pub
    assert find_public_error(chain(9)) is None


def test_find_public_error_none_for_other():
    assert find_public_error(ValueError("secret")) is None


def test_typed_reply_errors_contents():
    from parrot.auth.credentials import CredentialRequired
    from parrot.auth.exceptions import AuthorizationRequired
    from parrot.core.exceptions import HumanInteractionInterrupt
    from parrot.memory.hydration import HydrationUnavailableError, SessionDeletedError

    types = typed_reply_errors()
    assert set(types) == {
        SessionDeletedError, HydrationUnavailableError, AuthorizationRequired,
        CredentialRequired, HumanInteractionInterrupt,
    }
    instances = [
        SessionDeletedError("x"),
        HydrationUnavailableError("x"),
        AuthorizationRequired("tool", "msg"),
        CredentialRequired("prov", "http://u", "oauth"),
        HumanInteractionInterrupt("prompt"),
    ]
    for inst in instances:
        inst.__cause__ = PublicAgentError("p", code="c")
        assert find_public_error(inst) is None
