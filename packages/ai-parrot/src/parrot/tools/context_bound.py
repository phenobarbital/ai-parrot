"""Instance attributes that one execution context can override without writing the shared instance.

Bots and LLM clients are shared by every caller. A request that needs its own ``tool_manager`` binds it with
:func:`local_attributes`: inside the block reads and writes use a context-local value, while other tasks,
schedulers and programmatic callers keep reading the instance's own.
"""

from __future__ import annotations

import contextlib
import inspect
from contextvars import ContextVar
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple


class _Override:
    """The context-local value of one attribute of one instance."""

    __slots__ = ("value", "active")

    def __init__(self, value: Any) -> None:
        self.value = value
        self.active = True


#: Value of an override whose attribute was deleted inside its block.
_DELETED = object()

_OVERRIDES: ContextVar[Optional[Mapping[Tuple[int, str], _Override]]] = ContextVar(
    "_parrot_context_bound_attributes", default=None
)


class ContextBoundAttribute:
    """Descriptor of an instance attribute that :func:`local_attributes` can make context-local.

    Args:
        storage: Name under which the shared value is kept in the instance ``__dict__``.
    """

    def __init__(self, storage: str) -> None:
        self.storage = storage
        self.name = storage

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    def _override(self, instance: Any) -> Optional[_Override]:
        overrides = _OVERRIDES.get()
        override = overrides.get((id(instance), self.name)) if overrides else None
        return override if override is not None and override.active else None

    def __get__(self, instance: Any, owner: Optional[type] = None) -> Any:
        if instance is None:
            return self
        override = self._override(instance)
        if override is not None:
            if override.value is _DELETED:
                raise self._missing(instance)
            return override.value
        try:
            return instance.__dict__[self.storage]
        except KeyError:
            raise self._missing(instance) from None

    def __set__(self, instance: Any, value: Any) -> None:
        override = self._override(instance)
        if override is not None:
            override.value = value
        else:
            instance.__dict__[self.storage] = value

    def __delete__(self, instance: Any) -> None:
        # ``del`` and ``unittest.mock.patch.object`` (which deletes, then re-assigns) must keep working.
        override = self._override(instance)
        if override is not None:
            if override.value is _DELETED:
                raise self._missing(instance)
            override.value = _DELETED
            return
        try:
            del instance.__dict__[self.storage]
        except KeyError:
            raise self._missing(instance) from None

    def _missing(self, instance: Any) -> AttributeError:
        return AttributeError(f"'{type(instance).__name__}' object has no attribute '{self.name}'")


#: The attributes a request binds to give a shared bot, and the LLM clients running its tools, its own tool manager.
TOOL_SETTINGS: Tuple[str, ...] = ("tool_manager", "enable_tools")


def tool_manager_targets(bot: Any) -> List[Tuple[Any, Tuple[str, ...]]]:
    """Return the :func:`local_attributes` targets that keep a request's tool manager off a shared bot.

    They are the bot and every LLM client that runs its tools (``bot.tool_clients()``, a model-switching secondary
    included), so none of them keeps serving the shared tool set inside the request. A bot without
    ``tool_clients`` contributes its ``_llm``.

    Args:
        bot: The shared bot.

    Returns:
        ``(instance, TOOL_SETTINGS)`` pairs, the bot first.
    """
    clients = bot.tool_clients() if hasattr(bot, "tool_clients") else [getattr(bot, "_llm", None)]
    return [(bot, TOOL_SETTINGS), *((client, TOOL_SETTINGS) for client in clients)]


@contextlib.contextmanager
def local_attributes(*targets: Tuple[Any, Tuple[str, ...]]) -> Iterator[None]:
    """Keep changes to the named attributes inside the current context until the block exits.

    For a :class:`ContextBoundAttribute` the block starts from the current value, assignments stay local and
    the shared instance is never written. Tasks created inside the block see the local values until it exits.
    The binding follows the ``contextvars`` context: a thread that does not copy it (a bare
    ``run_in_executor``) reads the shared value, and a callback or timer armed inside the block reads the
    local value only until the block exits.

    Any other attribute (an object that does not declare the descriptor) is saved and put back on exit, which
    does not isolate it from other callers.

    Args:
        *targets: ``(instance, attribute names)`` pairs; a ``None`` instance is skipped.

    Yields:
        Nothing.
    """
    bound: Dict[Tuple[int, str], _Override] = {}
    saved: List[Tuple[Any, str, Any]] = []
    missing = object()
    for instance, names in targets:
        if instance is None:
            continue
        for name in names:
            if isinstance(inspect.getattr_static(type(instance), name, None), ContextBoundAttribute):
                bound[(id(instance), name)] = _Override(getattr(instance, name, None))
            else:
                saved.append((instance, name, getattr(instance, name, missing)))
    token = _OVERRIDES.set({**(_OVERRIDES.get() or {}), **bound})
    try:
        yield
    finally:
        for override in bound.values():
            override.active = False  # a task that outlives the block reads the shared value again
            override.value = None  # and keeps nothing of this request alive
        _OVERRIDES.reset(token)
        for instance, name, value in saved:
            if value is missing:
                with contextlib.suppress(AttributeError):
                    delattr(instance, name)
            else:
                setattr(instance, name, value)
