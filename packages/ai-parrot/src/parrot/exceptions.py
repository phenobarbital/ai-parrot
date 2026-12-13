# -*- coding: utf-8 -*-
"""Parrot exception hierarchy.

Provides the base exception class and all standard Parrot exceptions as pure
Python classes. This module replaces the previous Cython implementation
(``parrot/exceptions.pyx``) with an equivalent pure Python version that
requires no compilation and supports standard Python subclassing.
"""
import functools
import re
from collections.abc import Mapping
from typing import Any, Optional


class ParrotError(Exception):
    """Base class for Parrot exceptions.

    Args:
        message: The error message. If the object has a ``.message``
            attribute, that attribute value is used as the message string.
        *args: Ignored positional arguments (for compatibility with
            ``Exception`` call conventions).
        **kwargs: Optional keyword arguments. ``stacktrace`` is extracted and
            stored on ``self.stacktrace``; all kwargs are stored on
            ``self.args`` for backward compatibility with the Cython original.
    """

    def __init__(self, message: Any, *args, **kwargs) -> None:
        super().__init__(message)
        self.message: str = str(getattr(message, 'message', message))
        self.stacktrace: Optional[Any] = kwargs.get('stacktrace')
        self.args = kwargs  # type: ignore[assignment]

    def __repr__(self) -> str:
        return self.message

    __str__ = __repr__

    def get(self) -> str:
        """Return the message of the exception.

        Returns:
            The exception message as a string.
        """
        return self.message


class ConfigError(ParrotError):
    """Raised for configuration-related errors."""


class SpeechGenerationError(ParrotError):
    """Raised for errors related to speech generation."""


class DriverError(ParrotError):
    """Raised for errors related to driver operations."""


class ToolError(ParrotError):
    """Raised for errors related to tool operations."""


_PUBLIC_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_CHAIN_LIMIT = 8


class PublicAgentError(ParrotError):
    """An error an agent reports to its client on purpose (FEAT-973).

    Everything on it is shown to the caller: never put internal text, paths or secrets in it.

    Args:
        message: Text for the client.
        code: Machine-readable code, ``^[a-z][a-z0-9_]{0,63}$``.
        details: Extra public fields (JSON object). Copied into a plain dict.
        status: HTTP status of the non-streaming response (400–599).

    Raises:
        ValueError: ``code`` does not match the pattern, or ``status`` is out of range.
        TypeError: ``details`` is not a mapping.
    """

    def __init__(
        self, message: str, *, code: str, details: Optional[Mapping[str, Any]] = None, status: int = 422
    ) -> None:
        super().__init__(message)
        if not isinstance(code, str) or not _PUBLIC_CODE.fullmatch(code):
            raise ValueError(f"invalid public error code: {code!r}")
        if isinstance(status, bool) or not isinstance(status, int) or not 400 <= status <= 599:
            raise ValueError(f"invalid public error status: {status!r}")
        if details is not None and not isinstance(details, Mapping):
            raise TypeError("details must be a mapping")
        self.code: str = code
        self.details: dict[str, Any] = dict(details or {})
        self.status: int = status


@functools.cache
def typed_reply_errors() -> tuple[type[BaseException], ...]:
    """Exception types AgentTalk answers with a dedicated reply (FEAT-973 Q5).

    ``SessionDeletedError``, ``HydrationUnavailableError`` (``parrot.memory.hydration``),
    ``AuthorizationRequired`` (``parrot.auth.exceptions``), ``CredentialRequired``
    (``parrot.auth.credentials``), ``HumanInteractionInterrupt`` (``parrot.core.exceptions``).
    Imports are function-scoped: ``parrot.core.exceptions`` imports this module.
    """
    from parrot.auth.credentials import CredentialRequired
    from parrot.auth.exceptions import AuthorizationRequired
    from parrot.core.exceptions import HumanInteractionInterrupt
    from parrot.memory.hydration import HydrationUnavailableError, SessionDeletedError

    return (SessionDeletedError, HydrationUnavailableError, AuthorizationRequired, CredentialRequired,
            HumanInteractionInterrupt)


def find_public_error(exc: BaseException) -> Optional[PublicAgentError]:
    """Return the first ``PublicAgentError`` in ``exc`` or its ``__cause__``/``__context__`` chain.

    ``exc`` itself counts; at most 8 links; cycle-safe. None when there is none or when ``exc`` is an
    instance of ``typed_reply_errors()`` (Q5). Never raises.
    """
    try:
        if isinstance(exc, typed_reply_errors()):
            return None
        seen: set[int] = set()
        current: Optional[BaseException] = exc
        for _ in range(_CHAIN_LIMIT):
            if current is None or id(current) in seen:
                return None
            if isinstance(current, PublicAgentError):
                return current
            seen.add(id(current))
            current = current.__cause__ or current.__context__
    except Exception:  # noqa: BLE001 - contract: never raises
        return None
    return None


class InvokeError(ParrotError):
    """Raised when an ``invoke()`` call fails.

    Wraps provider-level exceptions so callers get a consistent error type
    regardless of which LLM backend was used.

    Args:
        message: Human-readable error description.
        *args: Forwarded to :class:`ParrotError`.
        original: The original provider exception, preserved for debugging.
        **kwargs: Forwarded to :class:`ParrotError`.

    Attributes:
        original: The original exception that caused this error, or ``None``.
    """

    def __init__(
        self,
        message: str,
        *args,
        original: Optional[Exception] = None,
        **kwargs
    ) -> None:
        super().__init__(message, *args, **kwargs)
        self.original: Optional[Exception] = original


class TruncatedResponseError(InvokeError):
    """Raised when a provider stopped generating because of the output-token limit.

    A response whose ``finish_reason`` / ``stop_reason`` reports truncation
    (``MAX_TOKENS``, ``max_tokens``, ``length``, ``REASON_MAX_LEN``, ...) is
    known to be incomplete *before* any structured-output parse is attempted.
    Surfacing it as an :class:`InvokeError` prevents the truncated text from
    silently leaking to callers as a plain ``str``.

    Args:
        message: Human-readable error description.
        *args: Forwarded to :class:`InvokeError`.
        finish_reason: The normalised provider finish reason that triggered the error.
        model: Model identifier used for the call, when known.
        **kwargs: Forwarded to :class:`InvokeError`.

    Attributes:
        finish_reason: Normalised finish reason (e.g. ``"max_tokens"``).
        model: Model identifier used for the call, or ``None``.
    """

    def __init__(
        self,
        message: str,
        *args,
        finish_reason: Optional[str] = None,
        model: Optional[str] = None,
        **kwargs
    ) -> None:
        super().__init__(message, *args, **kwargs)
        self.finish_reason: Optional[str] = finish_reason
        self.model: Optional[str] = model


class ResponseRefusedError(InvokeError):
    """Raised when a provider refuses a request instead of returning a parsed result.

    Attributes:
        category: Provider refusal category, when supplied.
        explanation: Provider explanation text, when supplied.
        model: Model identifier used for the call, when supplied.
    """

    def __init__(
        self,
        message: str,
        *args: Any,
        category: Optional[str] = None,
        explanation: Optional[str] = None,
        model: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(message, *args, **kwargs)
        self.category = category
        self.explanation = explanation
        self.model = model
