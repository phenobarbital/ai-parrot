"""Per-instance row state for the repository's asyncdb ``Model`` subclasses.

datamodel declares ``__values__`` (the original value of every field) on the *class*, and
``__setattr__`` fills it with ``setdefault``, so it remembers the first row ever built. asyncdb
takes the primary key of ``update()``/``delete()`` from it, which then addresses another row.
"""

from typing import Any, TypeVar

_ModelT = TypeVar("_ModelT", bound=type)


def _new_row(cls: type, *args: Any, **kwargs: Any) -> Any:
    """Allocate an instance that owns its ``__values__`` before ``__init__`` assigns fields."""
    instance = object.__new__(cls)
    object.__setattr__(instance, "__values__", {})
    return instance


def _copy_row(self: Any) -> Any:
    """Shallow-copy a row, giving the copy its own original-value map."""
    clone = type(self).__new__(type(self))
    clone.__dict__.update(self.__dict__)
    object.__setattr__(clone, "__values__", dict(self.__values__))
    return clone


def isolate_row_state(model_cls: _ModelT) -> _ModelT:
    """Give every instance of ``model_cls`` and its subclasses its own original-value map.

    ``__new__`` is used rather than ``__init__`` because the dataclass machinery generates a new
    ``__init__`` for each subclass, which would drop an ``__init__`` wrapper; ``__new__`` is
    inherited. Constructor arguments, ``Meta``, hydration and post-init hooks are untouched.

    Args:
        model_cls: An asyncdb ``Model`` subclass owned by this repository.

    Returns:
        The same class.
    """
    model_cls.__new__ = staticmethod(_new_row)
    model_cls.__copy__ = _copy_row
    return model_cls
