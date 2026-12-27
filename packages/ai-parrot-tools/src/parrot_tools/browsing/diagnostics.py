"""Private, capture-scoped browser diagnostics."""

from __future__ import annotations

import asyncio
import json
import math
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from .capture import CaptureJournal
from .models import NetworkEntry

_MAX_HAR_BYTES = 512 * 1024
_MAX_JSON_BYTES = 64 * 1024
_MAX_JSON_DEPTH = 16
_METRIC_UNITS = {
    "JSHeapUsedSize": "bytes",
    "Nodes": "count",
    "Documents": "count",
    "TaskDuration": "seconds",
    "ScriptDuration": "seconds",
}


@dataclass
class _RouteRule:
    """Retain the exact matcher and callback owned by one capture."""

    rule_id: str
    path: str
    matcher: str
    handler: Any
    generation: int
    deadline: float
    expires_at: str
    hits: int = 0
    active: bool = True
    removal_error: bool = False
    expiry_task: asyncio.Task[None] | None = None
    cleanup_task: asyncio.Task[None] | None = None

    def result(self) -> dict[str, Any]:
        """Return the bounded public state of this rule."""
        return {
            "rule_id": self.rule_id,
            "path": self.path,
            "hits": self.hits,
            "expires_at": self.expires_at,
        }


def _export_har(journal: CaptureJournal) -> dict[str, Any]:
    """Build a bounded inline HAR from sanitized completed hops."""
    hops = journal._finished_hops()
    entries: list[NetworkEntry] = []
    total = len(hops)
    loss = journal._dropped["network"]
    # Size each entry once: re-serializing the whole list per hop is quadratic and stalls the loop.
    used = _json_size(_har_envelope([], omitted=total, loss=loss, truncated=True))
    for hop in reversed(hops):
        cost = _json_size(_har_entry(hop)) + (2 if entries else 0)
        if used + cost <= _MAX_HAR_BYTES:
            entries.append(hop)
            used += cost

    serialized = [_har_entry(item) for item in sorted(entries, key=lambda item: item.seq)]
    omitted = total - len(serialized)
    result = _har_envelope(serialized, omitted=omitted, loss=loss, truncated=omitted > 0)
    if _json_size(result) > _MAX_HAR_BYTES:
        raise RuntimeError("cdp_unavailable")
    return result


async def _metrics(page: Any) -> dict[str, Any]:
    """Read fixed counters and release the temporary Page CDP session."""
    session = await page.context.new_cdp_session(page)
    try:
        try:
            await session.send("Performance.enable")
            response = await session.send("Performance.getMetrics")
        finally:
            await session.send("Performance.disable")
    finally:
        await session.detach()

    available: dict[str, dict[str, Any]] = {}
    raw_metrics = response.get("metrics", []) if isinstance(response, dict) else []
    values = {
        item.get("name"): item.get("value")
        for item in raw_metrics
        if isinstance(item, dict) and item.get("name") in _METRIC_UNITS
    }
    for name, unit in _METRIC_UNITS.items():
        value = values.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            available[name] = {"value": value, "unit": unit}
    return {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "metrics": available,
        "missing": [name for name in _METRIC_UNITS if name not in available],
    }


async def _install_rule(page: Any, journal: CaptureJournal, path: str, ttl_seconds: int) -> dict[str, Any]:
    """Own exactly one keyed abort callback in the selected capture."""
    if getattr(journal, "_request_rule", None) is not None:
        raise RuntimeError("route_busy")
    origin = _origin(getattr(page, "url", ""))
    if origin is None:
        raise RuntimeError("origin_denied")

    loop = asyncio.get_running_loop()
    deadline = loop.time() + ttl_seconds
    rule_id = f"rule-{secrets.token_urlsafe(12)}"
    matcher = f"{origin}{path}"
    generation = journal._generation
    state: _RouteRule

    async def handler(route: Any, request: Any) -> None:
        """Abort only a live exact request and release every other route."""
        expired = loop.time() >= state.deadline
        stale = (
            not state.active
            or expired
            or journal._disposed
            or journal._generation != state.generation
            or journal._page is not page
        )
        if stale:
            state.active = False
            await _release_route(route)
            try:
                await _remove_rule(page, journal, state.rule_id)
            except Exception:
                pass
            return

        method = getattr(request, "method", None)
        resource_type = getattr(request, "resource_type", None)
        exact = (
            getattr(request, "url", None) == state.matcher
            and isinstance(method, str)
            and method.upper() == "GET"
            and isinstance(resource_type, str)
            and resource_type.lower() in {"fetch", "xhr"}
        )
        if not exact:
            await _release_route(route)
            return
        try:
            journal._mark_intercepted(request)
            await route.abort()
        except asyncio.CancelledError:
            state.active = False
            await _release_route(route)
            try:
                await _remove_rule(page, journal, state.rule_id)
            finally:
                raise
        except Exception:
            state.active = False
            await _release_route(route)
            try:
                await _remove_rule(page, journal, state.rule_id)
            except Exception:
                pass
            return
        state.hits += 1

    state = _RouteRule(
        rule_id=rule_id,
        path=path,
        matcher=matcher,
        handler=handler,
        generation=generation,
        deadline=deadline,
        expires_at=(datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).isoformat().replace("+00:00", "Z"),
    )
    journal._request_rule = state
    try:
        await page.route(matcher, handler)
    except BaseException as exc:
        state.active = False
        try:
            await page.unroute(matcher, handler)
        except Exception:
            state.removal_error = True
            if isinstance(exc, Exception):
                raise RuntimeError("cleanup_failed") from exc
        else:
            journal._request_rule = None
        raise

    async def expire() -> None:
        """Remove the keyed callback when its bounded lifetime ends."""
        try:
            await asyncio.sleep(max(0.0, deadline - loop.time()))
            await _remove_rule(page, journal, rule_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            return

    state.expiry_task = loop.create_task(expire())
    return state.result()


async def _remove_rule(page: Any, journal: CaptureJournal, rule_id: str) -> None:
    """Disable and unroute only the owned callback."""
    state = getattr(journal, "_request_rule", None)
    if state is None:
        previous = getattr(journal, "_last_request_rule", None)
        if isinstance(previous, dict) and previous.get("rule_id") == rule_id:
            return
        raise ValueError("invalid_argument")
    if not isinstance(state, _RouteRule) or state.rule_id != rule_id:
        raise ValueError("invalid_argument")

    state.active = False
    current = asyncio.current_task()
    pending = state.cleanup_task
    if pending is not None and pending is not current:
        await asyncio.shield(pending)
        if state.removal_error:
            raise RuntimeError("cleanup_failed")
        return
    state.cleanup_task = current
    expiry = state.expiry_task
    if expiry is not None and expiry is not current:
        expiry.cancel()
    try:
        await page.unroute(state.matcher, state.handler)
    except asyncio.CancelledError:
        state.cleanup_task = None
        raise
    except Exception as exc:
        state.removal_error = True
        state.cleanup_task = None
        raise RuntimeError("cleanup_failed") from exc

    state.removal_error = False
    result = state.result()
    journal._last_request_rule = result
    if getattr(journal, "_request_rule", None) is state:
        journal._request_rule = None


async def _release_route(route: Any) -> None:
    """Try every safe route completion so malformed handlers cannot pause traffic."""
    for method_name in ("fallback", "continue_", "abort"):
        method = getattr(route, method_name, None)
        if method is None:
            continue
        try:
            await method()
            return
        except asyncio.CancelledError:
            continue
        except Exception:
            continue


async def _response_json(journal: CaptureJournal, request_id: str, page: Any) -> Any:
    """Read an eligible response once and return only scrubbed parsed JSON."""
    config = journal._config
    if not config.allow_json_bodies or not config.allowed_origins:
        raise RuntimeError("capability_disabled")
    generation = journal._generation
    page_origin = _origin(getattr(page, "url", ""))
    if journal._page is not page or page_origin not in config.allowed_origins:
        raise RuntimeError("origin_denied")

    hop = _finished_hop(journal, request_id)
    if _origin(hop.url) != page_origin:
        raise RuntimeError("origin_denied")
    if not _is_json_mime(hop.mime) or hop.size_bytes is None or hop.size_bytes > _MAX_JSON_BYTES:
        raise ValueError("body_unavailable")
    response = journal._response_ref(request_id)
    if not _identity_encoded(response):
        raise ValueError("body_unavailable")

    try:
        body = await response.body()
    except Exception as exc:
        raise ValueError("body_unavailable") from exc
    if (
        generation != journal._generation
        or journal._page is not page
        or _origin(getattr(page, "url", "")) != page_origin
        or journal._response_ref(request_id) is not response
        or not _identity_encoded(response)
        or not isinstance(body, bytes)
        or len(body) > _MAX_JSON_BYTES
    ):
        raise ValueError("body_unavailable")
    try:
        value = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("body_unavailable") from exc
    if _json_depth(value) > _MAX_JSON_DEPTH:
        raise ValueError("body_unavailable")
    return journal._sanitize_json(value, _MAX_JSON_BYTES)


def _har_entry(hop: NetworkEntry) -> dict[str, Any]:
    """Serialize one sanitized completed hop as a body-free HAR entry."""
    duration = hop.duration_ms if hop.duration_ms is not None else -1
    size = hop.size_bytes if hop.size_bytes is not None else -1
    return {
        "startedDateTime": hop.timestamp.isoformat().replace("+00:00", "Z"),
        "time": duration,
        "request": {
            "method": hop.method,
            "url": hop.url,
            "httpVersion": "",
            "cookies": [],
            "headers": [],
            "queryString": [],
            "headersSize": -1,
            "bodySize": -1,
        },
        "response": {
            "status": hop.status,
            "statusText": "",
            "httpVersion": "",
            "cookies": [],
            "headers": [],
            "content": {"size": size, "mimeType": hop.mime or ""},
            "redirectURL": "",
            "headersSize": -1,
            "bodySize": size,
        },
        "cache": {},
        "timings": {"send": -1, "wait": duration, "receive": -1},
    }


def _har_envelope(entries: list[dict[str, Any]], *, omitted: int, loss: int, truncated: bool) -> dict[str, Any]:
    """Wrap HAR entries with bounded out-of-band completeness metadata."""
    return {
        "log": {
            "version": "1.2",
            "creator": {"name": "ai-parrot", "version": "1.0"},
            "entries": entries,
        },
        "omitted": omitted,
        "loss": loss,
        "truncated": truncated,
    }


def _json_size(value: Any) -> int:
    """Return a conservative UTF-8 JSON size for one wire value."""
    return len(json.dumps(value, ensure_ascii=True).encode("utf-8"))


def _finished_hop(journal: CaptureJournal, request_id: str) -> NetworkEntry:
    """Find one retained finished hop without exposing foreign identifiers."""
    if not isinstance(request_id, str) or not request_id:
        raise ValueError("body_unavailable")
    for hop in journal._finished_hops():
        if hop.request_id == request_id:
            return hop
    raise ValueError("body_unavailable")


def _origin(url: Any) -> str | None:
    """Normalize an HTTP(S) URL to its exact effective origin."""
    try:
        parsed = urlsplit(str(url))
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not host:
        return None
    serialized_host = f"[{host.lower()}]" if ":" in host else host.lower()
    origin = f"{parsed.scheme}://{serialized_host}"
    if port is not None and port != {"http": 80, "https": 443}[parsed.scheme]:
        origin = f"{origin}:{port}"
    return origin


def _is_json_mime(mime: str | None) -> bool:
    """Accept JSON and structured-syntax JSON media types only."""
    return mime == "application/json" or bool(mime and mime.endswith("+json"))


def _identity_encoded(response: Any) -> bool:
    """Require an absent or explicit identity content encoding without I/O."""
    headers = getattr(response, "headers", None)
    if not isinstance(headers, dict):
        return False
    normalized = {str(key).lower(): value for key, value in headers.items()}
    encoding = normalized.get("content-encoding", "")
    return isinstance(encoding, str) and encoding.strip().lower() in {"", "identity"}


def _json_depth(value: Any, depth: int = 0) -> int:
    """Return maximum container depth, stopping immediately past the policy cap."""
    if depth > _MAX_JSON_DEPTH:
        return depth
    if isinstance(value, dict):
        return max((_json_depth(item, depth + 1) for item in value.values()), default=depth)
    if isinstance(value, list):
        return max((_json_depth(item, depth + 1) for item in value), default=depth)
    return depth
