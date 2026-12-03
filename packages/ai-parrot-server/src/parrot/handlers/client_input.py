"""Sanitizers for client-supplied bot call arguments."""

import logging
import re
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_MAX_K = 100
_FILTER_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Some vector-store backends interpolate filter values into a quoted query literal.
_UNSAFE_VALUE_CHARS = frozenset("'\"\\")


def _is_safe_scalar(value: Any) -> bool:
    """Return True for a filter value that cannot terminate a quoted literal."""
    if isinstance(value, str):
        return not _UNSAFE_VALUE_CHARS.intersection(value)
    return isinstance(value, (bool, int, float))


def _is_safe_filter(key: Any, value: Any) -> bool:
    """Return True when a metadata filter entry is safe to forward to a store."""
    if not isinstance(key, str) or not _FILTER_KEY.fullmatch(key):
        return False
    if isinstance(value, list):
        return all(_is_safe_scalar(item) for item in value)
    return _is_safe_scalar(value)


def sanitize_search_kwargs(value: Any) -> Optional[Dict[str, Any]]:
    """Reduce client ``search_kwargs`` to the entries that cannot redirect or inject a search.

    ``search_kwargs`` is splatted into the vector store, which also accepts table,
    schema and column names. Only ``k`` and ``metadata_filters`` survive; everything
    else is dropped and logged.

    Args:
        value: The raw ``search_kwargs`` from a client payload.

    Returns:
        The safe subset, or ``None`` when nothing usable was supplied.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        logger.warning("Ignoring non-object client search_kwargs")
        return None
    result: Dict[str, Any] = {}
    dropped = [str(key) for key in value if key not in ("k", "metadata_filters")]
    k = value.get("k")
    if type(k) is int and k > 0:
        result["k"] = min(k, _MAX_K)
    elif "k" in value:
        dropped.append("k")
    filters = value.get("metadata_filters")
    if isinstance(filters, dict):
        safe = {key: item for key, item in filters.items() if _is_safe_filter(key, item)}
        dropped.extend(f"metadata_filters.{key}" for key in filters if key not in safe)
        if safe:
            result["metadata_filters"] = safe
    elif filters is not None:
        dropped.append("metadata_filters")
    if dropped:
        logger.warning("Ignoring unsafe client search_kwargs entries: %s", sorted(dropped))
    return result or None
