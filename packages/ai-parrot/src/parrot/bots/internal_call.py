"""Re-entrancy guard for internal LLM calls made while a turn is prepared.

Some framework internals (the intent router's LLM fallbacks, the store
router's LLM ranking) call ``self.invoke()`` while an ``ask()`` /
``ask_stream()`` turn is being assembled. ``invoke()`` otherwise delegates to
``ask()``, which would recurse into routing and run tools on a prompt that
embeds user text. This module marks such a call: ``invoke()`` then makes a
bare LLM call, and an ``ask()`` / ``ask_stream()`` reached anyway skips
output-mode resolution and intent routing.

The flag is a :class:`contextvars.ContextVar`, so it propagates into tasks
created inside the guard (e.g. by ``asyncio.wait_for``) and never leaks
across concurrent turns.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

_INTERNAL_LLM_CALL: ContextVar[bool] = ContextVar("_INTERNAL_LLM_CALL", default=False)


@contextmanager
def internal_llm_call() -> Iterator[None]:
    """Mark the current context as an internal LLM call.

    Inside the ``with`` block :func:`in_internal_llm_call` returns ``True``;
    the flag is reset with the token on exit, including when the block
    raises. Nesting is allowed: an inner block restores the outer ``True``.

    Yields:
        None.
    """
    token = _INTERNAL_LLM_CALL.set(True)
    try:
        yield
    finally:
        _INTERNAL_LLM_CALL.reset(token)


def in_internal_llm_call() -> bool:
    """Return whether the current context is an internal LLM call.

    Returns:
        ``True`` inside :func:`internal_llm_call`, ``False`` otherwise.
    """
    return _INTERNAL_LLM_CALL.get()
