"""Sanitizers for client-supplied bot call arguments."""

import logging
import math
import re
from typing import Any, Dict, Mapping, MutableMapping, Optional

from aiohttp import web

from .scope import get_scope_resolver

logger = logging.getLogger(__name__)

# Client arguments that redirect a bot to another provider, model or client configuration.
LLM_OVERRIDE_KEYS = ("llm", "model", "llm_config")

_MAX_K = 100
_MAX_FETCH_K = 500
_ENSEMBLE_SIZES = ("similarity_limit", "mmr_limit", "final_limit")
_ENSEMBLE_NUMBERS = ("similarity_weight", "mmr_weight", "dedup_threshold")
_FILTER_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Some vector-store backends interpolate filter values into a quoted query literal.
_UNSAFE_VALUE_CHARS = frozenset("'\"\\")


def is_mcp_server_mutation(method_name: str) -> bool:
    """Keep MCP configuration behind its dedicated routes, even for provider-specific helpers."""
    return method_name in {"setup_mcp_servers", "add_mcp_server_url"} or (
        method_name.startswith(("add_", "remove_", "reconfigure_"))
        and method_name.endswith(("_mcp_server", "_mcp_servers"))
    )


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


def _bad_request(name: str) -> web.HTTPBadRequest:
    """Build the HTTP 400 raised for an unusable client search argument."""
    return web.HTTPBadRequest(reason=f"Invalid {name}.")


def _number(value: Any, name: str) -> float:
    """Return a finite number, accepting numeric strings (form posts); else raise HTTP 400."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise _bad_request(name)
    try:
        number = float(value)
    except (ValueError, OverflowError) as exc:
        raise _bad_request(name) from exc
    if not math.isfinite(number):
        raise _bad_request(name)
    return number


def _size(value: Any, name: str, maximum: int = _MAX_K) -> int:
    """Return a positive result count capped at ``maximum``; else raise HTTP 400."""
    number = _number(value, name)
    if number < 1 or not number.is_integer():
        raise _bad_request(name)
    return int(min(number, maximum))


def sanitize_search_kwargs(value: Any) -> Optional[Dict[str, Any]]:
    """Reduce client ``search_kwargs`` to the entries that cannot redirect or inject a search.

    ``search_kwargs`` is splatted into the vector store, which also accepts table,
    schema and column names. Only ``k``, ``fetch_k``, ``lambda_mult`` and
    ``metadata_filters`` survive; everything else is dropped and logged. A filter
    that cannot be forwarded safely is rejected, because dropping it would widen the
    search beyond what the caller asked for.

    Args:
        value: The raw ``search_kwargs`` from a client payload.

    Returns:
        The safe subset, or ``None`` when nothing usable was supplied.

    Raises:
        web.HTTPBadRequest: For an unsafe filter or a malformed size.
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _bad_request("search_kwargs")
    result: Dict[str, Any] = {}
    if value.get("k") is not None:
        result["k"] = _size(value["k"], "search_kwargs.k")
    if value.get("fetch_k") is not None:
        result["fetch_k"] = _size(value["fetch_k"], "search_kwargs.fetch_k", _MAX_FETCH_K)
    if value.get("lambda_mult") is not None:
        result["lambda_mult"] = _number(value["lambda_mult"], "search_kwargs.lambda_mult")
    filters = value.get("metadata_filters")
    if filters is not None:
        if not isinstance(filters, dict) or not all(_is_safe_filter(key, item) for key, item in filters.items()):
            raise _bad_request("search_kwargs.metadata_filters")
        if filters:
            result["metadata_filters"] = filters
    dropped = sorted(str(key) for key in value if key not in ("k", "fetch_k", "lambda_mult", "metadata_filters"))
    if dropped:
        logger.warning("Ignoring unsupported client search_kwargs entries: %s", dropped)
    return result or None


def _sanitize_ensemble_config(value: Any) -> Dict[str, Any]:
    """Type-check and bound a client ``ensemble_config``."""
    if not isinstance(value, dict):
        raise _bad_request("ensemble_config")
    result = dict(value)
    for key in _ENSEMBLE_SIZES:
        if key in result:
            result[key] = _size(result[key], f"ensemble_config.{key}")
    for key in _ENSEMBLE_NUMBERS:
        if key in result:
            result[key] = _number(result[key], f"ensemble_config.{key}")
    return result


def sanitize_search_params(data: MutableMapping[str, Any]) -> None:
    """Validate every client-supplied vector-search argument of a bot call, in place.

    Covers ``search_kwargs``, ``limit``, ``score_threshold`` and ``ensemble_config``;
    some stores interpolate the numeric ones into query text. ``None`` values are
    removed so the bot's own defaults apply.

    Raises:
        web.HTTPBadRequest: When a value is unsafe or malformed.
    """
    cleaners = {
        "search_kwargs": sanitize_search_kwargs,
        "limit": lambda value: _size(value, "limit"),
        "score_threshold": lambda value: _number(value, "score_threshold"),
        "ensemble_config": _sanitize_ensemble_config,
    }
    for key, clean in cleaners.items():
        if key not in data:
            continue
        value = None if data[key] is None else clean(data[key])
        if value is None:
            del data[key]
        else:
            data[key] = value


def has_llm_override(data: Mapping[str, Any]) -> bool:
    """Tell whether a client payload asks for another provider, model or client configuration."""
    return any(data.get(key) is not None for key in LLM_OVERRIDE_KEYS)


async def llm_override_allowed(request: web.Request, bot: Any) -> bool:
    """Tell whether this request may choose the provider or model a bot answers with.

    The override is allowed when the bot opts in (``allow_custom_llm`` is exactly ``True``)
    or when the caller is a superuser. A scope resolver that fails never grants it.

    Args:
        request: The current HTTP request.
        bot: The bot the request is addressed to.

    Returns:
        ``True`` when a client-supplied ``llm``/``model``/``llm_config`` may be honoured.

    Raises:
        web.HTTPException: When the scope resolver itself answers with an HTTP error.
    """
    if getattr(bot, "allow_custom_llm", False) is True:
        return True
    try:
        scope = await get_scope_resolver(request.app).resolve(request)
    except web.HTTPException:
        raise
    except Exception:  # noqa: BLE001 - fail closed on any resolver failure
        logger.debug("Scope resolution failed; LLM override not granted", exc_info=True)
        return False
    return getattr(scope, "is_superuser", False) is True


def drop_llm_override(data: MutableMapping[str, Any], bot_name: Any) -> None:
    """Remove every LLM override argument from ``data`` in place, logging the ones that were set.

    The warning names the dropped keys and the bot, never the client-supplied values.
    """
    dropped = [key for key in LLM_OVERRIDE_KEYS if data.pop(key, None) is not None]
    if dropped:
        logger.warning("Ignoring client-supplied %s for bot %s", ", ".join(dropped), bot_name)


async def restrict_llm_override(request: web.Request, bot: Any, data: MutableMapping[str, Any]) -> None:
    """Drop a client LLM override from ``data`` unless the bot opts in or the caller is a superuser.

    A payload without any override argument is left untouched and costs no scope resolution.

    Raises:
        web.HTTPException: When the scope resolver itself answers with an HTTP error.
    """
    if has_llm_override(data) and not await llm_override_allowed(request, bot):
        drop_llm_override(data, getattr(bot, "name", None))
