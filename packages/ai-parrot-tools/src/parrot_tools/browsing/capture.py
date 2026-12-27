"""Bounded evidence for an explicitly selected Page."""

from __future__ import annotations

import asyncio
import re
import secrets
import weakref
from collections import OrderedDict
from datetime import datetime, timezone
from time import monotonic
from typing import Any, Callable
from urllib.parse import urlsplit, urlunsplit

from parrot.security.redaction import CREDENTIAL_NAME_PATTERN, OutputScrubber

from .models import (
    CapturePage,
    ConsoleEntry,
    FrameEntry,
    InspectionConfig,
    NetworkEntry,
    http_origin,
)

_MAX_EVIDENCE_BYTES = 4 * 1024 * 1024
_MAX_PAGE_BYTES = 128 * 1024
_MAX_STRING = 4096
_MAX_STACK = 16 * 1024
_MAX_FRAMES = 500
_MAX_CURSORS = 1024
_ENTRY_TTL_SECONDS = 15 * 60
_EXPIRY_INTERVAL_SECONDS = 60

_HEADER_LINE_RE = re.compile(r"(?im)^(?:authorization|proxy-authorization|cookie|set-cookie|x-api-key)\s*:.*$")
_SENSITIVE_NAME_RE = re.compile(CREDENTIAL_NAME_PATTERN, re.IGNORECASE)
#: Key names that only look like credentials; removed before testing a JSON key.
_HARMLESS_NAME_RE = re.compile(
    r"(?i)(?:max|input|output|total|prompt|completion)[_-]?tokens|token[_-]?(?:count|type)|secretar[a-z]*"
)
#: The lookbehind and lookahead let each name be tried only once: page text must not cause backtracking.
_SENSITIVE_ASSIGNMENT_RE = re.compile(
    rf"(?i)(?<![\w-])(?=[\w-]*?{CREDENTIAL_NAME_PATTERN})([\w-]+)[\"']?\s*[:=]\s*"
    r"""(?:"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?|[^\s,;&"']+)"""
)
#: Query and fragment of a relative URL; absolute URLs are handled by ``_EMBEDDED_URL_RE``.
_RELATIVE_QUERY_RE = re.compile(r"(?<![\w:/.~%-])((?:\.{1,2})?/[\w.~%/-]*)[?#][^\s\"'<>]+")
#: The same for a bare relative name such as ``callback?code=...``.
_BARE_QUERY_RE = re.compile(r"(?<![\w:/.~%-])([\w.~%-]+)\?(?=[\w-]+=)[^\s\"'<>]+")
_BEARER_VALUE_RE = re.compile(r"(?i)\b(?:bearer|basic)\s+[^\s\"']+")
_LONG_TOKEN_RE = re.compile(r"\S{513,}")
_EMBEDDED_URL_RE = re.compile(r"(?:https?|wss?)://[^\s<>'\"\\]+", re.IGNORECASE)
_MIME_RE = re.compile(r"^[a-z0-9!#$&^_.+-]+/[a-z0-9!#$&^_.+-]+$")

EvidenceEntry = ConsoleEntry | NetworkEntry | FrameEntry
_SCRUBBER = OutputScrubber(tool_name="browser_capture")


def _scrub_chunks(text: str) -> str:
    """Apply OutputScrubber to bounded lexical chunks without splitting tokens."""
    chunks: list[str] = []
    current = ""
    for token in re.findall(r"\s+|\S+", text):
        if current and len(current) + len(token) > 1024:
            scrubbed = _SCRUBBER.scrub(current)
            chunks.append(scrubbed if isinstance(scrubbed, str) else "")
            current = ""
        current += token
    if current:
        scrubbed = _SCRUBBER.scrub(current)
        chunks.append(scrubbed if isinstance(scrubbed, str) else "")
    return "".join(chunks)


def sanitize_url(value: Any) -> str:
    """Remove credentials, query and fragment before scrubbing and truncation."""
    raw = str(value or "")[:_MAX_STACK]
    try:
        parsed = urlsplit(raw)
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        port = parsed.port
        netloc = f"{host}:{port}" if port is not None else host
        raw = urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))
    except ValueError:
        raw = raw.split("?", 1)[0].split("#", 1)[0]
        raw = re.sub(r"(?<=//)[^/@\s]+@", "", raw)
    return _scrub_chunks(raw[:_MAX_STRING])[:_MAX_STRING]


def _sanitize_embedded_url(match: re.Match[str]) -> str:
    """Sanitize one URL embedded in arbitrary untrusted text."""
    value = match.group(0)
    suffix = value[len(value.rstrip(".,);]")) :]
    return f"{sanitize_url(value.rstrip('.,);]'))}{suffix}"


def sanitize_text(value: Any, limit: int) -> tuple[str, bool]:
    """Strip structural secrets, scrub recursively, and bound one text field."""
    if value is None:
        return "", False
    text = str(value)
    truncated = len(text) > limit
    text = text[:limit]
    text = _HEADER_LINE_RE.sub("[REDACTED HEADER]", text)
    text = _BEARER_VALUE_RE.sub("Bearer [REDACTED]", text)
    text = _SENSITIVE_ASSIGNMENT_RE.sub(lambda match: f"{match.group(1)}=[REDACTED]", text)
    text = _EMBEDDED_URL_RE.sub(_sanitize_embedded_url, text)
    text = _RELATIVE_QUERY_RE.sub(r"\1", text)
    text = _BARE_QUERY_RE.sub(r"\1", text)
    oversized_token = _LONG_TOKEN_RE.search(text) is not None
    text = _LONG_TOKEN_RE.sub("[REDACTED OVERSIZE TOKEN]", text)
    scrubbed = _scrub_chunks(text)
    return scrubbed[:limit], truncated or oversized_token or len(scrubbed) > limit


def sanitize_json(value: Any, limit: int) -> Any:
    """Apply key redaction and the text sanitizer to every node of parsed JSON."""
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            name = sanitize_text(key, limit)[0]
            unique, number = name, 1
            while unique in result:
                number += 1
                unique = f"{name}#{number}"
            secret = _SENSITIVE_NAME_RE.search(_HARMLESS_NAME_RE.sub("", str(key)))
            result[unique] = "[REDACTED]" if secret else sanitize_json(item, limit)
        return result
    if isinstance(value, list):
        return [sanitize_json(item, limit) for item in value]
    return sanitize_text(value, limit)[0] if isinstance(value, str) else value


def _sanitize_optional_url(value: Any) -> str | None:
    """Sanitize a URL while preserving absence."""
    if value in {None, ""}:
        return None
    return sanitize_url(value)


class CaptureJournal:
    """Retain bounded, scrubbed evidence from one explicitly selected page."""

    def __init__(self, config: InspectionConfig, tab_id: str, capture_id: str) -> None:
        """Bind validated limits and immutable scope before collecting evidence."""
        if not tab_id or not capture_id:
            raise ValueError("invalid_argument")
        self._config = config
        self._tab_id = tab_id
        self._capture_id = capture_id
        self._started_at = datetime.now(timezone.utc)
        self._streams: dict[str, OrderedDict[str, EvidenceEntry]] = {
            "console": OrderedDict(),
            "network": OrderedDict(),
            "frames": OrderedDict(),
        }
        self._stored_at: dict[str, dict[str, float]] = {name: {} for name in self._streams}
        self._sizes: dict[str, dict[str, int]] = {name: {} for name in self._streams}
        self._dropped = dict.fromkeys(self._streams, 0)
        self._floors = dict.fromkeys(self._streams, 0)
        self._total_bytes = 0
        self._sequence = 0
        self._navigation = 0
        self._generation = 0
        self._disposed = False
        self._page: Any | None = None
        #: Interception rule owned by this capture, and the public state of the last removed one.
        self.request_rule: Any | None = None
        self.last_request_rule: dict[str, Any] | None = None
        self._handlers: list[tuple[str, Callable[..., None]]] = []
        self._socket_handlers: list[tuple[Any, str, Callable[..., None]]] = []
        self._request_refs: OrderedDict[int, tuple[weakref.ReferenceType[Any], str]] = OrderedDict()
        self._request_started: dict[str, float] = {}
        self._response_refs: OrderedDict[str, weakref.ReferenceType[Any]] = OrderedDict()
        self._cursors: OrderedDict[str, tuple[str, str, tuple[tuple[str, Any], ...], int]] = OrderedDict()
        self._expiry_handle: asyncio.TimerHandle | None = None
        self._schedule_expiry()

    @property
    def config(self) -> InspectionConfig:
        """Operator policy bound to this capture."""
        return self._config

    @property
    def page(self) -> Any | None:
        """Selected page, or None before subscription and after disposal."""
        return self._page

    @property
    def generation(self) -> int:
        """Fence value that changes on every subscription and disposal."""
        return self._generation

    @property
    def disposed(self) -> bool:
        """Whether the evidence has been discarded."""
        return self._disposed

    @property
    def started_at(self) -> datetime:
        """Start of this capture in UTC."""
        return self._started_at

    def stats(self) -> tuple[dict[str, int], dict[str, int]]:
        """Return retained and dropped entry counts per stream after pruning."""
        self._prune()
        return {name: len(records) for name, records in self._streams.items()}, dict(self._dropped)

    def subscribe(self, page: Any) -> None:
        """Register selected-page listeners once and unwind partial setup on error."""
        if self._disposed or self._page is not None:
            raise RuntimeError("invalid_capture")
        self._schedule_expiry()
        self._page = page
        self._generation += 1
        generation = self._generation
        registrations = (
            ("console", "console", self._record_console),
            ("pageerror", "console", self._record_pageerror),
            ("request", "network", self._record_request),
            ("response", "network", self._record_response),
            ("requestfinished", "network", self._record_request_finished),
            ("requestfailed", "network", self._record_request_failed),
        )
        if self._config.capture_websockets:
            registrations = (*registrations, ("websocket", "frames", self._record_websocket))
        try:
            for event, stream, handler in registrations:
                callback = self._make_callback(generation, stream, handler)
                page.on(event, callback)
                self._handlers.append((event, callback))
        except Exception:
            self._generation += 1
            self._detach_page_handlers(page)
            self._page = None
            self.dispose()
            raise

    def read(self, stream: str, filters: dict[str, Any], cursor: str | None, limit: int) -> CapturePage:
        """Validate stream and cursor, paginate sanitized updates and signal data loss."""
        self._ensure_live()
        if stream not in self._streams:
            raise ValueError("invalid_argument")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ValueError("invalid_argument")
        normalized = self._normalize_filters(stream, filters)
        last_scanned = 0
        if cursor is not None:
            state = self._cursors.get(cursor)
            if state is None or state[:3] != (self._capture_id, stream, normalized):
                raise ValueError("invalid_cursor")
            last_scanned = state[3]

        self._prune()
        gap = cursor is not None and last_scanned < self._floors[stream]
        if gap:
            last_scanned = self._floors[stream]
        items: list[EvidenceEntry] = []
        has_more = False
        for entry in sorted(self._streams[stream].values(), key=lambda item: item.seq):
            if entry.seq <= last_scanned:
                continue
            if not self._matches(stream, entry, normalized):
                last_scanned = entry.seq
                continue
            if len(items) >= limit or self._page_would_overflow(items, entry):
                has_more = True
                break
            items.append(entry.model_copy(deep=True))
            last_scanned = entry.seq

        next_cursor = self._new_cursor(stream, normalized, last_scanned)
        return CapturePage(
            capture_id=self._capture_id,
            tab_id=self._tab_id,
            started_at=self._started_at,
            items=items,
            next_cursor=next_cursor,
            has_more=has_more,
            dropped=self._dropped[stream],
            gap=gap,
        )

    def detail(self, stream: str, entry_id: str) -> ConsoleEntry | NetworkEntry:
        """Return one retained record or report entry_unavailable without leaking foreign IDs."""
        self._ensure_live()
        if stream not in {"console", "network"} or not isinstance(entry_id, str):
            raise ValueError("entry_unavailable")
        self._prune()
        entry = self._streams[stream].get(entry_id)
        if not isinstance(entry, (ConsoleEntry, NetworkEntry)):
            raise ValueError("entry_unavailable")
        return entry.model_copy(deep=True)

    def dispose(self) -> None:
        """Invalidate callbacks, detach handlers, cancel expiry and discard retained data."""
        if self._disposed:
            return
        self._disposed = True
        self._generation += 1
        if self._expiry_handle is not None:
            self._expiry_handle.cancel()
            self._expiry_handle = None
        page = self._page
        self._page = None
        if page is not None:
            self._detach_page_handlers(page)
        for emitter, event, callback in self._socket_handlers:
            self.remove_listener(emitter, event, callback)
        self._socket_handlers.clear()
        for records in self._streams.values():
            records.clear()
        for values in self._stored_at.values():
            values.clear()
        for values in self._sizes.values():
            values.clear()
        self._request_refs.clear()
        self._request_started.clear()
        self._response_refs.clear()
        self._cursors.clear()
        self._total_bytes = 0

    def _ensure_live(self) -> None:
        """Reject reads after the capture has been invalidated."""
        if self._disposed:
            raise RuntimeError("stale_capture")

    def _schedule_expiry(self) -> None:
        """Schedule bounded background pruning when an event loop is available."""
        if self._disposed or self._expiry_handle is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._expiry_handle = loop.call_later(_EXPIRY_INTERVAL_SECONDS, self._expiry_tick)

    def _expiry_tick(self) -> None:
        """Prune expired entries and arrange the next expiry pass."""
        self._expiry_handle = None
        if self._disposed:
            return
        self._prune()
        self._schedule_expiry()

    def _make_callback(self, generation: int, stream: str, handler: Callable[..., None]) -> Callable[..., None]:
        """Create a generation-fenced callback that cannot leak event failures."""

        def callback(*args: Any) -> None:
            """Ignore stale events and contain malformed browser payloads."""
            if self._disposed or generation != self._generation:
                return
            try:
                handler(*args)
            except Exception:
                self._dropped[stream] += 1

        return callback

    def _detach_page_handlers(self, page: Any) -> None:
        """Remove every listener successfully installed on the selected page."""
        handlers, self._handlers = self._handlers, []
        for event, callback in handlers:
            self.remove_listener(page, event, callback)

    @staticmethod
    def remove_listener(emitter: Any, event: str, callback: Callable[..., None]) -> None:
        """Remove one exact callback without disturbing foreign listeners."""
        try:
            remover = getattr(emitter, "remove_listener", None) or getattr(emitter, "off", None)
            if remover is not None:
                remover(event, callback)
        except Exception:
            pass

    def _record_console(self, message: Any) -> None:
        """Retain console text and location without evaluating argument handles."""
        if not self._config.capture_console:
            return
        raw_level = str(getattr(message, "type", "log")).lower()
        level = {"warn": "warning", "warning": "warning"}.get(raw_level, raw_level)
        if level not in {"debug", "info", "log", "warning", "error"}:
            level = "log"
        location = getattr(message, "location", None)
        location = location if isinstance(location, dict) else {}
        if self._is_third_party(location.get("url")):
            return
        text, truncated = sanitize_text(getattr(message, "text", ""), _MAX_STRING)
        url = _sanitize_optional_url(location.get("url"))
        entry = ConsoleEntry(
            id=self._opaque_id("console"),
            seq=self._next_sequence(),
            timestamp=datetime.now(timezone.utc),
            navigation=self._navigation,
            source="console",
            level=level,
            message=text,
            url=url,
            line=self._nonnegative_int(location.get("lineNumber")),
            column=self._nonnegative_int(location.get("columnNumber")),
            truncated=truncated,
        )
        self._store("console", entry.id, entry)

    def _is_third_party(self, url: Any) -> bool:
        """Tell whether a console source belongs to a third-party iframe of the selected page.

        A console location is the script URL, so a CDN script of the page itself must be kept:
        only origins of child frames outside the permitted ones are omitted. The permitted origins
        are the operator allowlist or, when it is empty, the selected page's own. An iframe script
        served from yet another origin is not recognised.
        """
        origin = http_origin(url)
        if origin is None:
            return False
        permitted = self._config.allowed_origins or [http_origin(getattr(self._page, "url", ""))]
        if origin in permitted:
            return False
        main_frame = getattr(self._page, "main_frame", None)
        return any(
            frame is not main_frame and http_origin(getattr(frame, "url", "")) == origin
            for frame in getattr(self._page, "frames", ())
        )

    def _record_pageerror(self, error: Any) -> None:
        """Retain a scrubbed uncaught exception without logging the raw object."""
        if not self._config.capture_console:
            return
        source = _EMBEDDED_URL_RE.search(str(getattr(error, "stack", None) or "")[:_MAX_STACK])
        if source is not None and self._is_third_party(source.group(0)):
            return
        raw_message = getattr(error, "message", None)
        message, truncated = sanitize_text(raw_message if raw_message is not None else str(error), _MAX_STRING)
        stack, stack_truncated = sanitize_text(getattr(error, "stack", None), _MAX_STACK)
        entry = ConsoleEntry(
            id=self._opaque_id("console"),
            seq=self._next_sequence(),
            timestamp=datetime.now(timezone.utc),
            navigation=self._navigation,
            source="pageerror",
            level="error",
            message=message,
            stack=stack or None,
            truncated=truncated or stack_truncated,
        )
        self._store("console", entry.id, entry)

    def _record_request(self, request: Any) -> None:
        """Create one pending HTTP hop and link a known redirect predecessor."""
        if not self._config.capture_network:
            return
        redirected_from = getattr(request, "redirected_from", None)
        predecessor_id = self._request_id(redirected_from) if redirected_from is not None else None
        if predecessor_id is None and self._is_main_navigation(request):
            self._navigation += 1
        request_id = self._opaque_id("request")
        if not self._remember_request(request, request_id):
            self._dropped["network"] += 1
            return
        self._request_started[request_id] = monotonic()
        entry = NetworkEntry(
            request_id=request_id,
            seq=self._next_sequence(),
            timestamp=datetime.now(timezone.utc),
            navigation=self._navigation,
            method=sanitize_text(getattr(request, "method", ""), _MAX_STRING)[0],
            url=sanitize_url(getattr(request, "url", "")),
            resource_type=sanitize_text(getattr(request, "resource_type", "other"), _MAX_STRING)[0].lower(),
            state="pending",
            redirected_from=predecessor_id,
            intercepted=False,
        )
        if not self._store("network", request_id, entry):
            self._forget_request(request_id)
            return
        if predecessor_id is not None:
            predecessor = self._streams["network"].get(predecessor_id)
            if isinstance(predecessor, NetworkEntry):
                linked = predecessor.model_copy(
                    update={"seq": self._next_sequence(), "redirected_to": request_id}, deep=True
                )
                self._store("network", predecessor_id, linked)

    def _record_response(self, response: Any) -> None:
        """Update a known request with bounded response metadata only."""
        request = getattr(response, "request", None)
        request_id = self._request_id(request)
        current = self._streams["network"].get(request_id or "")
        if request_id is None or not isinstance(current, NetworkEntry):
            return
        headers = getattr(response, "headers", None)
        headers = headers if isinstance(headers, dict) else {}
        mime = self._normalize_mime(headers.get("content-type"))
        size = self._content_length(headers.get("content-length"))
        status = self._status(getattr(response, "status", None))
        updated = current.model_copy(
            update={
                "seq": self._next_sequence(),
                "state": "headers",
                "status": status,
                "mime": mime,
                "size_bytes": size,
            },
            deep=True,
        )
        if self._store("network", request_id, updated):
            self._remember_response(request_id, response)

    def _record_request_finished(self, request: Any) -> None:
        """Mark a known hop finished, including completed HTTP errors."""
        self._finish_request(request, "finished", None)

    def _record_request_failed(self, request: Any) -> None:
        """Mark a known hop failed before or after response headers."""
        failure, _ = sanitize_text(getattr(request, "failure", None), _MAX_STRING)
        self._finish_request(request, "failed", failure or "request_failed")

    def _record_websocket(self, websocket: Any) -> None:
        """Attach bounded frame listeners to one socket opened during this capture."""
        if not self._config.capture_websockets:
            return
        active_sockets = {id(emitter) for emitter, _, _ in self._socket_handlers}
        if id(websocket) in active_sockets or len(active_sockets) >= _MAX_FRAMES:
            self._dropped["frames"] += 1
            return
        socket_id = self._opaque_id("socket")
        url = sanitize_url(getattr(websocket, "url", ""))
        preview_allowed = self._websocket_preview_allowed(getattr(websocket, "url", ""))
        generation = self._generation

        def record_sent(payload: Any) -> None:
            """Record one outgoing frame under the socket's immutable scope."""
            self._record_frame(socket_id, url, "sent", payload, preview_allowed)

        def record_received(payload: Any) -> None:
            """Record one incoming frame under the socket's immutable scope."""
            self._record_frame(socket_id, url, "received", payload, preview_allowed)

        def detach_socket(*_: Any) -> None:
            """Release all listeners owned by a closed socket."""
            self._detach_socket_handlers(websocket)

        installed: list[tuple[Any, str, Callable[..., None]]] = []
        try:
            for event, handler in (
                ("framesent", record_sent),
                ("framereceived", record_received),
                ("close", detach_socket),
            ):
                callback = self._make_callback(generation, "frames", handler)
                websocket.on(event, callback)
                installed.append((websocket, event, callback))
            self._socket_handlers.extend(installed)
        except Exception:
            for emitter, event, callback in installed:
                self.remove_listener(emitter, event, callback)
            self._dropped["frames"] += 1

    def _record_frame(
        self,
        socket_id: str,
        url: str,
        direction: str,
        payload: Any,
        preview_allowed: bool,
    ) -> None:
        """Retain metadata and only an explicitly authorized sanitized text preview."""
        if isinstance(payload, str):
            kind = "text"
            size_bytes = len(payload.encode("utf-8"))
            preview, truncated = sanitize_text(payload, 512)
            if not preview_allowed:
                preview = None
                truncated = True
        elif isinstance(payload, bytes):
            kind = "binary"
            size_bytes = len(payload)
            preview = None
            truncated = False
        else:
            raise ValueError("invalid_frame")
        entry = FrameEntry(
            id=self._opaque_id("frame"),
            seq=self._next_sequence(),
            timestamp=datetime.now(timezone.utc),
            navigation=self._navigation,
            socket_id=socket_id,
            url=url,
            direction=direction,
            kind=kind,
            size_bytes=size_bytes,
            preview=preview,
            truncated=truncated,
        )
        self._store("frames", entry.id, entry)

    def _websocket_preview_allowed(self, url: Any) -> bool:
        """Require an explicit HTTP(S) origin match before retaining socket text."""
        # A socket shares the origin of its HTTP(S) counterpart; any other scheme has none.
        scheme, separator, rest = str(url).partition("://")
        mapped = {"ws": "http", "wss": "https"}.get(scheme.lower())
        if not separator or mapped is None:
            return False
        return http_origin(f"{mapped}://{rest}") in self._config.allowed_origins

    def _detach_socket_handlers(self, websocket: Any) -> None:
        """Remove only listeners installed on one socket and release its handle."""
        retained: list[tuple[Any, str, Callable[..., None]]] = []
        for emitter, event, callback in self._socket_handlers:
            if emitter is websocket:
                self.remove_listener(emitter, event, callback)
            else:
                retained.append((emitter, event, callback))
        self._socket_handlers = retained

    def _finish_request(self, request: Any, state: str, failure: str | None) -> None:
        """Write a terminal version for a correlated request."""
        request_id = self._request_id(request)
        current = self._streams["network"].get(request_id or "")
        if request_id is None or not isinstance(current, NetworkEntry):
            return
        started = self._request_started.get(request_id)
        duration = max(0.0, (monotonic() - started) * 1000) if started is not None else None
        updated = current.model_copy(
            update={
                "seq": self._next_sequence(),
                "state": state,
                "duration_ms": duration,
                "failure": failure,
            },
            deep=True,
        )
        self._store("network", request_id, updated)

    def _remember_request(self, request: Any, request_id: str) -> bool:
        """Correlate a request by identity without retaining the remote handle strongly."""
        key = id(request)
        try:
            reference = weakref.ref(request, lambda _: self._request_refs.pop(key, None))
        except TypeError:
            return False
        self._request_refs[key] = (reference, request_id)
        self._request_refs.move_to_end(key)
        maximum = max(8, self._config.max_network_requests * 2)
        while len(self._request_refs) > maximum:
            _, (_, evicted_id) = self._request_refs.popitem(last=False)
            self._request_started.pop(evicted_id, None)
            self._response_refs.pop(evicted_id, None)
        return True

    def _remember_response(self, request_id: str, response: Any) -> None:
        """Keep a bounded weak response reference for authorized later diagnostics."""
        try:
            self._response_refs[request_id] = weakref.ref(response)
        except TypeError:
            return
        self._response_refs.move_to_end(request_id)
        while len(self._response_refs) > self._config.max_network_requests:
            self._response_refs.popitem(last=False)

    def _request_id(self, request: Any) -> str | None:
        """Resolve a request identity only when the weak reference still matches."""
        if request is None:
            return None
        state = self._request_refs.get(id(request))
        if state is None or state[0]() is not request:
            return None
        return state[1]

    def _forget_request(self, request_id: str) -> None:
        """Discard correlation and diagnostic references for one retained hop."""
        for key, (_, correlated_id) in list(self._request_refs.items()):
            if correlated_id == request_id:
                self._request_refs.pop(key, None)
        self._request_started.pop(request_id, None)
        self._response_refs.pop(request_id, None)

    def mark_intercepted(self, request: Any) -> None:
        """Flag a retained hop that the toolkit's own abort rule stopped."""
        request_id = self._request_id(request)
        current = self._streams["network"].get(request_id or "")
        if request_id is not None and isinstance(current, NetworkEntry):
            self._store("network", request_id, current.model_copy(update={"intercepted": True}))

    def finished_hops(self) -> list[NetworkEntry]:
        """Snapshot retained completed HTTP responses in sequence order."""
        self._ensure_live()
        self._prune()
        return sorted(
            (
                entry.model_copy(deep=True)
                for entry in self._streams["network"].values()
                if isinstance(entry, NetworkEntry) and entry.state == "finished" and entry.status is not None
            ),
            key=lambda entry: entry.seq,
        )

    def unfinished_count(self) -> int:
        """Count retained hops that have no completed response to export."""
        self._ensure_live()
        self._prune()
        return sum(
            1
            for entry in self._streams["network"].values()
            if isinstance(entry, NetworkEntry) and not (entry.state == "finished" and entry.status is not None)
        )

    def response_ref(self, request_id: str) -> Any:
        """Resolve a still-live weak response reference in this capture."""
        self._ensure_live()
        self._prune()
        entry = self._streams["network"].get(request_id)
        reference = self._response_refs.get(request_id)
        response = reference() if reference is not None else None
        if not isinstance(entry, NetworkEntry) or entry.state != "finished" or response is None:
            raise ValueError("body_unavailable")
        return response

    def _store(self, stream: str, entry_id: str, entry: EvidenceEntry) -> bool:
        """Store the latest version and enforce count, byte and age budgets."""
        records = self._streams[stream]
        if entry_id in records:
            self._total_bytes -= self._sizes[stream].pop(entry_id)
            records.pop(entry_id)
            self._stored_at[stream].pop(entry_id, None)
        size = len(entry.model_dump_json().encode("utf-8"))
        if size > _MAX_EVIDENCE_BYTES:
            self._dropped[stream] += 1
            self._floors[stream] = max(self._floors[stream], entry.seq)
            return False
        records[entry_id] = entry
        self._sizes[stream][entry_id] = size
        self._stored_at[stream][entry_id] = monotonic()
        self._total_bytes += size
        maximum = {
            "console": self._config.max_console_messages,
            "network": self._config.max_network_requests,
            "frames": _MAX_FRAMES,
        }[stream]
        while len(records) > maximum:
            self._drop(stream, next(iter(records)))
        while self._total_bytes > _MAX_EVIDENCE_BYTES:
            oldest = self._oldest_entry()
            if oldest is None:
                break
            self._drop(*oldest)
        return entry_id in records

    def _drop(self, stream: str, entry_id: str) -> None:
        """Evict one record and expose the resulting loss boundary."""
        entry = self._streams[stream].pop(entry_id, None)
        if entry is None:
            return
        self._total_bytes -= self._sizes[stream].pop(entry_id, 0)
        self._stored_at[stream].pop(entry_id, None)
        self._dropped[stream] += 1
        self._floors[stream] = max(self._floors[stream], entry.seq)
        if stream == "network":
            self._forget_request(entry_id)

    def _oldest_entry(self) -> tuple[str, str] | None:
        """Find the globally oldest latest-version record by sequence."""
        candidates: list[tuple[int, str, str]] = []
        for stream, records in self._streams.items():
            for entry_id, entry in records.items():
                candidates.append((entry.seq, stream, entry_id))
        if not candidates:
            return None
        _, stream, entry_id = min(candidates)
        return stream, entry_id

    def _prune(self) -> None:
        """Expire old evidence and dead correlation references."""
        cutoff = monotonic() - _ENTRY_TTL_SECONDS
        for stream, timestamps in self._stored_at.items():
            for entry_id, stored_at in list(timestamps.items()):
                if stored_at <= cutoff:
                    self._drop(stream, entry_id)
        for key, (reference, request_id) in list(self._request_refs.items()):
            if reference() is None or request_id not in self._streams["network"]:
                self._request_refs.pop(key, None)
        for request_id, reference in list(self._response_refs.items()):
            if reference() is None or request_id not in self._streams["network"]:
                self._response_refs.pop(request_id, None)

    def _normalize_filters(self, stream: str, filters: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
        """Validate and canonicalize filters for cursor binding."""
        if not isinstance(filters, dict):
            raise ValueError("invalid_argument")
        allowed = {
            "console": {"levels", "text", "since"},
            "network": {"resource_types", "url", "status_min", "status_max", "failed_only", "since"},
            "frames": {"socket_id", "direction", "since"},
        }[stream]
        if set(filters) - allowed:
            raise ValueError("invalid_argument")
        normalized: dict[str, Any] = {}
        for key, value in filters.items():
            if value is None:
                continue
            if key in {"levels", "resource_types"}:
                if not isinstance(value, list) or len(value) > 100 or not all(isinstance(item, str) for item in value):
                    raise ValueError("invalid_argument")
                normalized[key] = tuple(sorted({self._filter_text(item) for item in value}))
            elif key in {"text", "url", "socket_id", "direction"}:
                normalized[key] = self._filter_text(value)
                if key == "direction" and normalized[key] not in {"sent", "received"}:
                    raise ValueError("invalid_argument")
            elif key == "since":
                normalized[key] = self._parse_since(value).isoformat()
            elif key in {"status_min", "status_max"}:
                if not isinstance(value, int) or isinstance(value, bool) or not 100 <= value <= 599:
                    raise ValueError("invalid_argument")
                normalized[key] = value
            elif key == "failed_only":
                if not isinstance(value, bool):
                    raise ValueError("invalid_argument")
                normalized[key] = value
        if normalized.get("status_min", 100) > normalized.get("status_max", 599):
            raise ValueError("invalid_argument")
        return tuple(sorted(normalized.items()))

    def _matches(self, stream: str, entry: EvidenceEntry, filters: tuple[tuple[str, Any], ...]) -> bool:
        """Apply normalized literal filters to one retained entry."""
        values = dict(filters)
        since = values.get("since")
        if since is not None and entry.timestamp < datetime.fromisoformat(since):
            return False
        if stream == "console" and isinstance(entry, ConsoleEntry):
            if "levels" in values and entry.level not in values["levels"]:
                return False
            return "text" not in values or values["text"] in entry.message.lower()
        if stream == "network" and isinstance(entry, NetworkEntry):
            if "resource_types" in values and entry.resource_type.lower() not in values["resource_types"]:
                return False
            if "url" in values and values["url"] not in entry.url.lower():
                return False
            if values.get("failed_only") and entry.state != "failed":
                return False
            if "status_min" in values and (entry.status is None or entry.status < values["status_min"]):
                return False
            if "status_max" in values and (entry.status is None or entry.status > values["status_max"]):
                return False
            return True
        if stream == "frames" and isinstance(entry, FrameEntry):
            if "socket_id" in values and entry.socket_id.lower() != values["socket_id"]:
                return False
            return "direction" not in values or entry.direction == values["direction"]
        return False

    def _new_cursor(self, stream: str, filters: tuple[tuple[str, Any], ...], last_scanned: int) -> str:
        """Create an opaque, bounded cursor scoped to this capture and query."""
        token = secrets.token_urlsafe(24)
        self._cursors[token] = (self._capture_id, stream, filters, last_scanned)
        while len(self._cursors) > _MAX_CURSORS:
            self._cursors.popitem(last=False)
        return token

    @staticmethod
    def _parse_since(value: Any) -> datetime:
        """Parse one timezone-aware RFC 3339 filter timestamp."""
        if not isinstance(value, str) or len(value) > 256:
            raise ValueError("invalid_argument")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("invalid_argument") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("invalid_argument")
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _filter_text(value: Any) -> str:
        """Normalize one bounded literal filter string."""
        if not isinstance(value, str) or len(value) > 256:
            raise ValueError("invalid_argument")
        return value.lower()

    @staticmethod
    def _page_would_overflow(items: list[EvidenceEntry], entry: EvidenceEntry) -> bool:
        """Reserve enough room to keep the serialized list response under 128 KiB."""
        used = sum(len(item.model_dump_json().encode("utf-8")) for item in items)
        incoming = len(entry.model_dump_json().encode("utf-8"))
        return used + incoming + 4096 > _MAX_PAGE_BYTES

    @staticmethod
    def _normalize_mime(value: Any) -> str | None:
        """Allow only a normalized media type, never raw header text."""
        if not isinstance(value, str) or len(value) > 256:
            return None
        mime = value.split(";", 1)[0].strip().lower()
        return mime if _MIME_RE.fullmatch(mime) else None

    @staticmethod
    def _content_length(value: Any) -> int | None:
        """Parse a nonnegative decimal content length without retaining its header."""
        if not isinstance(value, str) or len(value) > 20 or not value.isdecimal():
            return None
        return int(value)

    @staticmethod
    def _status(value: Any) -> int | None:
        """Accept only valid HTTP status integers."""
        return value if isinstance(value, int) and not isinstance(value, bool) and 100 <= value <= 599 else None

    @staticmethod
    def _nonnegative_int(value: Any) -> int | None:
        """Accept only nonnegative integer location values."""
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    def _is_main_navigation(self, request: Any) -> bool:
        """Identify a top-level navigation without following private Playwright attributes."""
        predicate = getattr(request, "is_navigation_request", None)
        if not callable(predicate) or not predicate():
            return False
        frame = getattr(request, "frame", None)
        main_frame = getattr(self._page, "main_frame", frame)
        return frame is main_frame

    def _next_sequence(self) -> int:
        """Return the next capture-wide monotonically increasing sequence."""
        self._sequence += 1
        return self._sequence

    @staticmethod
    def _opaque_id(prefix: str) -> str:
        """Generate a nonsemantic record identifier."""
        return f"{prefix}-{secrets.token_urlsafe(12)}"
