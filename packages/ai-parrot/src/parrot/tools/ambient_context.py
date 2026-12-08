"""Per-task permission context for the LLM tool loop.

A bot hands the caller's identity to its LLM client through an attribute, and one client serves
many concurrent callers. The attribute therefore holds only :data:`AMBIENT_PERMISSION_CONTEXT`;
the identity itself lives in a ContextVar, so each task resolves its own.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

#: Marker meaning "use the permission context of the running task".
AMBIENT_PERMISSION_CONTEXT: Any = object()

_ambient: ContextVar[Any] = ContextVar("parrot_ambient_permission_context", default=None)


def bind_ambient_permission_context(pctx: Any) -> Any:
    """Bind ``pctx`` for this task and return the marker to store on the client.

    ``None`` keeps an enclosing binding, so a nested agent runs as the same caller.
    """
    if pctx is not None:
        _ambient.set(pctx)
    return AMBIENT_PERMISSION_CONTEXT


def ambient_permission_context() -> Any:
    """Return the permission context bound for this task, or ``None``."""
    return _ambient.get()


def scoped_permission_context(method: Callable[..., Any]) -> Callable[..., Any]:
    """Keep a method's binding to itself: coroutines restore it, async generators hold their own.

    A generator's identity is bound only while one of its steps runs, so it follows the stream
    across tasks and never stays with the consumer. Closing the wrapper closes the stream.
    """
    if inspect.isasyncgenfunction(method):

        @functools.wraps(method)
        async def generator(*args: Any, **kwargs: Any) -> Any:
            stream = method(*args, **kwargs)
            identity = _ambient.get()
            try:
                while True:
                    token = _ambient.set(identity)
                    try:
                        item = await stream.__anext__()
                    except StopAsyncIteration:
                        return
                    finally:
                        identity = _ambient.get()
                        _ambient.reset(token)
                    yield item
            finally:
                token = _ambient.set(identity)
                try:
                    await stream.aclose()
                finally:
                    _ambient.reset(token)

        return generator

    @functools.wraps(method)
    async def coroutine(*args: Any, **kwargs: Any) -> Any:
        previous = _ambient.get()
        try:
            return await method(*args, **kwargs)
        finally:
            _ambient.set(previous)

    return coroutine
