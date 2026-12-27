"""Private, capture-scoped browser diagnostics."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

from .capture import CaptureJournal
from .models import NetworkEntry

_MAX_HAR_BYTES = 512 * 1024
_MAX_JSON_BYTES = 64 * 1024
_MAX_JSON_DEPTH = 16


def _export_har(journal: CaptureJournal) -> dict[str, Any]:
    """Build a bounded inline HAR from sanitized completed hops."""
    hops = journal._finished_hops()
    entries: list[NetworkEntry] = []
    total = len(hops)
    loss = journal._dropped["network"]
    for hop in reversed(hops):
        candidate = [_har_entry(item) for item in sorted((*entries, hop), key=lambda item: item.seq)]
        envelope = _har_envelope(candidate, omitted=total, loss=loss, truncated=True)
        if _json_size(envelope) <= _MAX_HAR_BYTES:
            entries.append(hop)

    serialized = [_har_entry(item) for item in sorted(entries, key=lambda item: item.seq)]
    omitted = total - len(serialized)
    result = _har_envelope(serialized, omitted=omitted, loss=loss, truncated=omitted > 0)
    if _json_size(result) > _MAX_HAR_BYTES:
        raise RuntimeError("cdp_unavailable")
    return result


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
    return journal._scrubber.scrub(value, tool_name="get_response_json")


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


def _har_envelope(
    entries: list[dict[str, Any]], *, omitted: int, loss: int, truncated: bool
) -> dict[str, Any]:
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
