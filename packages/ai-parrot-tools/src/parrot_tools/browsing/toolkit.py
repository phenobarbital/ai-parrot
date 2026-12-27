"""
WebBrowsingToolkit — catalogued, deterministic web navigation for agents.

Extends :class:`~parrot_tools.scraping.toolkit.WebScrapingToolkit` with a
per-site **action catalog**: named scripts ("guiones") written in the same
BrowserAction DSL, stored on disk (one folder per site, one JSON file per
action). An agent resolves a natural-language request ("inicia sesión en
Hooba") to a catalogued site + action and replays it deterministically —
optionally composing several actions (login -> dashboard -> CRM -> ...)
into one sequence over a single persistent browser session.

Key traits:

- **Driver fixed at construction**: Selenium or Playwright is chosen when
  the toolkit is instantiated and never switched on the fly.
- **Persistent session**: one browser/driver instance serves every
  ``run_*`` call until :meth:`close_browser` (or ``stop()``) is called,
  so a register-customer-then-invoice flow shares its login.
- **Chrome profile access**: pass ``user_data_dir`` (and optionally
  ``profile_directory`` / ``browser_channel``) to run against a real
  Google Chrome user profile — session cookies, saved logins, keyring.
- **Bounded loops only**: every ``loop`` step is capped by
  ``max_loop_iterations`` at save time (strict) and clamped again at run
  time (defense in depth).
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from urllib.parse import unquote, urljoin, urlsplit

from parrot.tools.abstract import ToolResult
from parrot_tools.scraping.drivers.abstract import AbstractDriver
from parrot_tools.scraping.executor import _CaptureViolation, execute_plan_steps
from parrot_tools.scraping.models import ScrapingResult, ScrapingStep
from parrot_tools.scraping.toolkit import WebScrapingToolkit

from .capture import CaptureJournal
from .catalog import ActionCatalog
from .composer import ResolvedAction, expand_sequence
from .diagnostics import _export_har, _install_rule, _metrics, _remove_rule, _response_json
from .models import (
    ActionParam,
    ActionRunSummary,
    ComposedRef,
    InspectionConfig,
    SequenceRunResult,
    SiteAction,
    SiteInfo,
    TabInfo,
    WebTaskRequest,
)
from .templating import (
    collect_placeholders,
    collect_value_placeholders,
    find_literal_credentials,
    render_steps,
    validate_loop_bounds,
)

logger = logging.getLogger(__name__)

#: Default per-loop iteration cap for catalogued scripts.
DEFAULT_MAX_LOOP_ITERATIONS = 50

#: Tools that exist only when the toolkit is attached to an external Chrome.
_INSPECTION_TOOLS = (
    "list_tabs",
    "select_tab",
    "get_browser_status",
    "list_console_messages",
    "get_console_message",
    "list_network_requests",
    "get_network_request",
    "clear_browser_logs",
    "reload_tab",
    "export_har",
    "get_response_json",
    "list_websocket_frames",
    "start_request_interception",
    "stop_request_interception",
    "get_page_metrics",
)
#: Tools whose ``{status, ...}`` envelope must reach the caller as JSON.
_ENVELOPE_TOOLS = frozenset(_INSPECTION_TOOLS) | frozenset(
    {"close_browser", "run_site_action", "run_site_sequence", "execute_web_task"}
)
#: Launch-only constructor arguments that are rejected in attach mode.
_ATTACH_FORBIDDEN_KWARGS = ("browser_binary", "custom_user_agent", "mobile", "mobile_device", "record_video")
#: Stable wire error codes and their fixed, browser-data-free messages.
_ERROR_MESSAGES = {
    "invalid_argument": "An argument is invalid.",
    "unsupported_mode": "This operation is not available in the current connection mode.",
    "cdp_unavailable": "The browser debugging endpoint is unavailable.",
    "cdp_timeout": "The browser did not respond in time.",
    "invalid_config": "The inspection configuration is invalid.",
    "disconnected": "The browser is disconnected. List tabs to reconnect.",
    "unknown_tab": "The tab ID is unknown. List tabs again.",
    "stale_tab": "The tab ID is no longer valid. List tabs again.",
    "tab_closed": "The selected tab was closed. Select another tab.",
    "no_tab_selected": "No tab is selected.",
    "stale_capture": "The capture ID is no longer current.",
    "capture_disabled": "Capture of this stream is disabled.",
    "invalid_cursor": "The cursor is invalid for this query.",
    "entry_unavailable": "The entry is not available.",
    "origin_denied": "The tab origin is not permitted.",
    "capability_disabled": "This diagnostic capability is disabled.",
    "body_unavailable": "The response body is not available.",
    "route_busy": "A request interception rule is already active.",
    "cleanup_failed": "Browser resources could not be released.",
}
_RETRYABLE_ERRORS = frozenset({"cdp_unavailable", "cdp_timeout", "disconnected"})
#: Catalog actions that reach past the pinned tab (profile cookies, downloads).
_ATTACH_INCOMPATIBLE_ACTIONS = frozenset({"get_cookies", "set_cookies", "wait_for_download"})
#: Operator-only settings that no plan or tool input may carry.
_CONNECTION_KEYS = frozenset({"connection_mode", "cdp_endpoint_url"})
_CONSOLE_LEVELS = frozenset({"debug", "info", "log", "warning", "error"})
_MAX_FILTER_LENGTH = 256
_CLEANUP_TIMEOUT_SECONDS = 5


@dataclass(eq=False)
class _Selection:
    """The single explicitly selected tab and the capture that belongs to it."""

    driver: Any
    tab_id: str
    page: Any
    capture_id: str
    journal: CaptureJournal
    invalid: Optional[str] = None
    listeners: List[tuple] = field(default_factory=list)

    def detach(self) -> None:
        """Dispose the evidence and remove exactly the lifecycle listeners installed here."""
        self.journal.dispose()
        listeners, self.listeners = self.listeners, []
        for event, callback in listeners:
            CaptureJournal._remove_listener(self.page, event, callback)


class WebBrowsingToolkit(WebScrapingToolkit):
    """Toolkit for catalogued, deterministic site automation.

    Every public async method is auto-exposed as an agent tool by
    ``AbstractToolkit``. On top of the inherited scraping tools
    (``scrape``, ``crawl``, ``plan_*``), this toolkit adds catalog
    management (``register_site``, ``save_site_action``, ...) and
    deterministic execution (``run_site_action``, ``run_site_sequence``).

    Args:
        catalog_dir: Root directory of the action catalog (one folder per
            site, one JSON file per action).
        user_data_dir: Path to a Google Chrome user-data directory. When
            set, the browser launches against that profile, giving the
            agent access to its session cookies, saved logins and
            passwords. Use a dedicated profile copy for automation when
            possible — Chrome locks a profile directory that is already
            open.
        profile_directory: Chrome profile folder inside *user_data_dir*
            (e.g. ``"Default"``, ``"Profile 1"``).
        browser_channel: Playwright browser channel (e.g. ``"chrome"``,
            ``"msedge"``) so a real installed Chrome — not bundled
            Chromium — opens the profile. Ignored by Selenium.
        max_loop_iterations: Hard cap applied to every ``loop`` step of a
            catalogued script.
        credential_resolver: Optional async resolver forwarded to
            ``authenticate`` steps using ``credential_provider`` (broker
            based credentials — never literal passwords in scripts).
        human_channel: Optional ``HumanChannel`` for ``await_human``
            steps (e.g. MFA challenges mid-script).
        session_based: Reuse a single browser session across every run
            (default ``True`` here, unlike the scraping parent). Note:
            catalogued runs (``run_site_action`` / ``run_site_sequence``)
            ALWAYS use session mode regardless of this flag — the
            persistent session is the point of the toolkit — so this
            only influences the inherited ``scrape``/``crawl`` behaviour
            before the first catalogued run.
        headless: Run headless. Defaults to ``False`` — catalogued flows
            typically operate real, logged-in user sessions.
        confirm_runs: Mark ``run_site_action`` / ``run_site_sequence``
            with ``requires_confirmation`` routing metadata (HITL
            confirmation where the surface supports it). Default
            ``True``: these tools act on a real, possibly authenticated
            browser session (form submissions, account changes), which
            is a larger blast radius than any catalog edit. Set to
            ``False`` only for trusted, fully-automated pipelines.
        **kwargs: Everything ``WebScrapingToolkit`` accepts
            (``driver_type``, ``browser``, ``plans_dir``, ``llm_client``,
            timeouts, ...). The driver backend is fixed at construction.
    """

    confirming_tools: frozenset = frozenset(
        {
            "delete_site_action",
            "run_site_action",
            "run_site_sequence",
            "execute_web_task",
        }
    )

    def __init__(
        self,
        catalog_dir: Union[str, Path] = "browsing_catalog",
        user_data_dir: Optional[Union[str, Path]] = None,
        profile_directory: Optional[str] = None,
        browser_channel: Optional[str] = None,
        max_loop_iterations: int = DEFAULT_MAX_LOOP_ITERATIONS,
        credential_resolver: Optional[Any] = None,
        human_channel: Optional[Any] = None,
        session_based: bool = True,
        headless: bool = False,
        confirm_runs: bool = True,
        **kwargs: Any,
    ) -> None:
        connection_mode = kwargs.get("connection_mode", "launch")
        attaching = connection_mode == "attach"
        operator_fields = set(InspectionConfig.model_fields) - {"connection_mode", "cdp_endpoint_url"}
        operator_settings = {name: kwargs.pop(name) for name in list(kwargs) if name in operator_fields}
        try:
            inspection = InspectionConfig(
                connection_mode=connection_mode,
                cdp_endpoint_url=kwargs.get("cdp_endpoint_url") if attaching else None,
                **operator_settings,
            )
        except ValueError:
            raise ValueError("invalid_config") from None
        if attaching and (
            not session_based
            or not confirm_runs
            or any(value is not None for value in (user_data_dir, profile_directory, browser_channel))
            or any(kwargs.get(name) for name in _ATTACH_FORBIDDEN_KWARGS)
        ):
            raise ValueError("invalid_config")
        super().__init__(
            session_based=session_based, headless=headless, **kwargs
        )
        self._inspection = inspection
        self._attached = attaching
        if attaching:
            # Both sets are instance-local and must be final before tool generation.
            self.confirming_tools = self.confirming_tools.union(
                {
                    "reload_tab",
                    "clear_browser_logs",
                    "export_har",
                    "get_response_json",
                    "start_request_interception",
                    "stop_request_interception",
                }
            )
            self.exclude_tools = (*self.exclude_tools, "scrape", "crawl", "plan_create")
            disabled_diagnostics = (
                *(("export_har",) if not inspection.capture_network else ()),
                *(("get_response_json",) if not inspection.allow_json_bodies else ()),
                *(("list_websocket_frames",) if not inspection.capture_websockets else ()),
                *(
                    ("start_request_interception", "stop_request_interception")
                    if not inspection.allow_interception
                    else ()
                ),
            )
            self.exclude_tools = (*self.exclude_tools, *disabled_diagnostics)
        else:
            self.exclude_tools = (*self.exclude_tools, *_INSPECTION_TOOLS)
        self._selection: Optional[_Selection] = None
        self._session_id: Optional[str] = None
        self._default_context: Any = None
        self._had_session = False
        self._generation = 0
        self._cleanup_tasks: set = set()
        self._config = self._config.merge(
            {
                "user_data_dir": str(user_data_dir) if user_data_dir else None,
                "profile_directory": profile_directory,
                "browser_channel": browser_channel,
            }
        )
        self._catalog = ActionCatalog(catalog_dir)
        self._max_loop_iterations = max(1, int(max_loop_iterations))
        self._credential_resolver = credential_resolver
        self._human_channel = human_channel
        if not confirm_runs:
            # Instance-level shadow: keep only the destructive catalog
            # edit under confirmation for trusted automated pipelines.
            self.confirming_tools = frozenset({"delete_site_action"})
        #: Serializes catalogued runs — the persistent browser session is
        #: a single page/tab; concurrent sequences would interleave their
        #: navigations and fills.
        self._run_lock = asyncio.Lock()
        self.logger = logging.getLogger(__name__)

    # ── Lifecycle ─────────────────────────────────────────────────────

    async def start(self) -> None:
        """Start the session driver, except in attach mode where only ``list_tabs`` connects."""
        if not self._attached:
            await super().start()

    async def _ensure_session_driver(self) -> AbstractDriver:
        """Return the persistent browser driver, starting it lazily.

        The toolkit always runs catalogued actions in session mode: one
        driver serves every ``run_*`` call so authentication survives
        across actions.
        """
        if self._attached:
            raise RuntimeError("unsupported_mode")
        self._session_based = True
        if self._session_driver is None:
            await self.start()
        return self._session_driver

    async def close_browser(self) -> Dict[str, Any]:
        """Close the persistent browser session.

        In attach mode this only disconnects: the externally owned Chrome
        keeps running. The next ``run_site_action`` / ``run_site_sequence``
        call (launch mode) starts a fresh browser (fresh session, unless a
        Chrome profile keeps cookies on disk).

        Returns:
            Dict with ``closed`` and ``recording_path`` (str or None).
            The recording is finalized on close when ``record_video=True``.
        """
        async with self._run_lock:
            driver = self._session_driver
            was_open = driver is not None
            try:
                await self._stop_unlocked()
            except Exception:
                if not self._attached:
                    raise
                return self._error_envelope(RuntimeError("cleanup_failed"), mutation=True)
        recording_path = None if self._attached else getattr(driver, "recording_path", None)
        return {"closed": was_open, "recording_path": recording_path}

    async def stop(self) -> None:
        """Release listeners and evidence, then the session driver."""
        async with self._run_lock:
            await self._stop_unlocked()

    async def _stop_unlocked(self) -> None:
        """Dispose capture before releasing the session while the caller owns _run_lock."""
        try:
            try:
                if self._selection is not None:
                    await self._remove_selection_rule(self._selection)
            finally:
                self._drop_selection()
        finally:
            await self._release_session()

    async def _release_session(self) -> None:
        """Forget the session identity and stop the driver through the parent."""
        self._generation += 1
        self._session_id = None
        self._default_context = None
        try:
            await WebScrapingToolkit.stop(self)
        finally:
            if self._attached:
                self._session_driver = None

    # ── External tab inspection ───────────────────────────────────────

    async def list_tabs(self, url: Optional[str] = None, title: Optional[str] = None) -> dict[str, Any]:
        """Connect on demand and list allowed tabs with literal filters and sanitized metadata.

        Args:
            url: Case-insensitive literal substring of the sanitized URL.
            title: Case-insensitive literal substring of the sanitized title.
        """

        async def operation() -> dict[str, Any]:
            for value in (url, title):
                if value is not None and (not isinstance(value, str) or len(value) > _MAX_FILTER_LENGTH):
                    raise ValueError("invalid_argument")
            async with self._run_lock:
                driver = await self._connect()
                generation = self._generation
                tabs = await self._collect_tabs(driver, url, title)
                if generation != self._generation or not self._is_connected(driver):
                    raise RuntimeError("disconnected")
                return {"session_id": self._session_id, "tabs": tabs}

        return await self._inspect(operation)

    async def select_tab(self, tab_id: str) -> dict[str, Any]:
        """Validate the live ID, bind its Page and begin an isolated capture without focus changes.

        Args:
            tab_id: Opaque ID returned by ``list_tabs``.
        """

        async def operation() -> dict[str, Any]:
            if not isinstance(tab_id, str) or not tab_id or len(tab_id) > 4096:
                raise ValueError("invalid_argument")
            async with self._run_lock:
                driver = self._session_driver
                if driver is None or not self._is_connected(driver):
                    raise RuntimeError("disconnected") if self._had_session else ValueError("unknown_tab")
                raw_id = self._driver_tab_id(tab_id)
                target = next((item for item in driver.enumerate_tabs() if item[0] == raw_id), None)
                if target is None:
                    # bind_tab reports whether the identity is closed, stale or unknown.
                    driver.bind_tab(raw_id)
                    raise ValueError("unknown_tab")
                _, _, page = target
                if not self._context_eligible(driver, page):
                    raise ValueError("unknown_tab")
                current = self._selection
                if current is not None and current.page is page:
                    if current.invalid is None:
                        self._revalidate(current)
                        return self._selection_result(current)
                if not self._origin_allowed(page.url):
                    raise RuntimeError("origin_denied")
                if current is not None:
                    await self._remove_selection_rule(current)
                self._drop_selection()
                return self._selection_result(self._install_selection(driver, tab_id, raw_id))

        return await self._inspect(operation, mutation=True)

    async def get_browser_status(self) -> dict[str, Any]:
        """Report current state, compatibility and loss counters without connecting."""

        async def operation() -> dict[str, Any]:
            selection = self._selection
            state = None
            if selection is not None:
                try:
                    self._revalidate(selection)
                except RuntimeError as exc:
                    state = str(exc)
            live = selection if selection is not None and state is None else None
            counts = {"console": 0, "network": 0, "frames": 0}
            dropped = dict(counts)
            if live is not None:
                live.journal._prune()
                counts = {name: len(live.journal._streams[name]) for name in counts}
                dropped = {name: live.journal._dropped[name] for name in dropped}
            driver = self._session_driver
            connected = driver is not None and self._is_connected(driver)
            active_rule = self._active_rule(live)
            return {
                "mode": self._inspection.connection_mode,
                "connected": connected,
                "session_id": self._session_id if connected else None,
                "tab_id": live.tab_id if live else None,
                "capture_id": live.capture_id if live else None,
                "started_at": self._started_at(live) if live else None,
                "selection_error": state,
                "capabilities": {
                    "console": self._inspection.capture_console,
                    "network": self._inspection.capture_network,
                    "json_bodies": self._inspection.allow_json_bodies,
                    "websockets": self._inspection.capture_websockets,
                    "interception": self._inspection.allow_interception,
                },
                "counts": counts,
                "dropped": dropped,
                "active_rule": active_rule,
                "playwright_version": self._playwright_version(),
            }

        return await self._inspect(operation)

    async def list_console_messages(
        self,
        capture_id: str,
        levels: Optional[List[str]] = None,
        text: Optional[str] = None,
        since: Optional[str] = None,
        cursor: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Validate capture and UTC time, then return filtered sanitized console records.

        Args:
            capture_id: Current capture ID returned by ``select_tab``.
            levels: Any of debug, info, log, warning, error.
            text: Case-insensitive literal substring of the message.
            since: RFC 3339 timestamp with offset.
            cursor: ``next_cursor`` of a previous call with the same filters.
            limit: 1 to 100.
        """

        async def operation() -> dict[str, Any]:
            journal = self._require_capture(capture_id, "console").journal
            if levels is not None and (
                not isinstance(levels, list)
                or not all(isinstance(item, str) and item.lower() in _CONSOLE_LEVELS for item in levels)
            ):
                raise ValueError("invalid_argument")
            filters = {"levels": levels, "text": text, "since": since}
            return self._read(journal, "console", filters, cursor, limit)

        return await self._inspect(operation)

    async def get_console_message(self, capture_id: str, message_id: str) -> dict[str, Any]:
        """Return bounded message detail and stack when supplied by Chrome.

        Args:
            capture_id: Current capture ID.
            message_id: ``id`` of a listed console record.
        """

        async def operation() -> dict[str, Any]:
            journal = self._require_capture(capture_id, "console").journal
            return journal.detail("console", message_id).model_dump(mode="json")

        return await self._inspect(operation)

    async def list_network_requests(
        self,
        capture_id: str,
        resource_types: Optional[List[str]] = None,
        url: Optional[str] = None,
        status_min: Optional[int] = None,
        status_max: Optional[int] = None,
        failed_only: bool = False,
        since: Optional[str] = None,
        cursor: Optional[str] = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Validate inclusive 100–599 range and filters. failed_only selects transport failures.

        Args:
            capture_id: Current capture ID returned by ``select_tab``.
            resource_types: Chrome resource types such as xhr or fetch.
            url: Case-insensitive literal substring of the sanitized URL.
            status_min: Lowest HTTP status, inclusive.
            status_max: Highest HTTP status, inclusive.
            failed_only: Only requests that failed in transport.
            since: RFC 3339 timestamp with offset.
            cursor: ``next_cursor`` of a previous call with the same filters.
            limit: 1 to 100.
        """

        async def operation() -> dict[str, Any]:
            journal = self._require_capture(capture_id, "network").journal
            filters = {
                "resource_types": resource_types,
                "url": url,
                "status_min": status_min,
                "status_max": status_max,
                "failed_only": failed_only,
                "since": since,
            }
            return self._read(journal, "network", filters, cursor, limit)

        return await self._inspect(operation)

    async def get_network_request(self, capture_id: str, request_id: str) -> dict[str, Any]:
        """Return one sanitized hop with timing and redirect links, excluding bodies.

        Args:
            capture_id: Current capture ID.
            request_id: ``request_id`` of a listed request.
        """

        async def operation() -> dict[str, Any]:
            journal = self._require_capture(capture_id, "network").journal
            return journal.detail("network", request_id).model_dump(mode="json")

        return await self._inspect(operation)

    async def export_har(self, capture_id: str) -> dict[str, Any]:
        """Return a confirmed bounded sanitized HAR snapshot in memory with omission counts.

        Args:
            capture_id: Current capture ID returned by ``select_tab``.
        """

        async def operation() -> dict[str, Any]:
            if not self._inspection.capture_network:
                raise RuntimeError("capture_disabled")
            selection = self._require_capture(capture_id)
            return _export_har(selection.journal)

        return await self._inspect(operation)

    async def get_response_json(self, capture_id: str, request_id: str) -> dict[str, Any]:
        """Read one authorized retained JSON response after confirmation or fail without replay.

        Args:
            capture_id: Current capture ID returned by ``select_tab``.
            request_id: Retained request ID returned by ``list_network_requests``.
        """

        async def operation() -> Any:
            if not self._inspection.allow_json_bodies:
                raise RuntimeError("capability_disabled")
            if not isinstance(request_id, str) or not request_id:
                raise ValueError("invalid_argument")
            async with self._run_lock:
                selection = self._require_capture(capture_id)
                return await _response_json(selection.journal, request_id, selection.page)

        return await self._inspect(operation)

    async def list_websocket_frames(
        self,
        capture_id: str,
        socket_id: str | None = None,
        direction: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Return scoped sanitized frame records for sent or received traffic.

        Args:
            capture_id: Current capture ID returned by ``select_tab``.
            socket_id: Optional exact opaque socket ID.
            direction: Optional ``sent`` or ``received`` direction.
            cursor: ``next_cursor`` of a previous call with the same filters.
            limit: 1 to 100.
        """

        async def operation() -> dict[str, Any]:
            if not self._inspection.capture_websockets:
                raise RuntimeError("capability_disabled")
            selection = self._require_capture(capture_id)
            return self._read(
                selection.journal,
                "frames",
                {"socket_id": socket_id, "direction": direction},
                cursor,
                limit,
            )

        return await self._inspect(operation)

    async def start_request_interception(self, capture_id: str, path: str, ttl_seconds: int = 30) -> dict[str, Any]:
        """Install one confirmed expiring abort rule after scope and origin validation.

        Args:
            capture_id: Current capture ID returned by ``select_tab``.
            path: Exact absolute same-origin path without query or fragment.
            ttl_seconds: Rule lifetime from 1 through 60 seconds.
        """

        async def operation() -> dict[str, Any]:
            if not self._inspection.allow_interception:
                raise RuntimeError("capability_disabled")
            validated_path = self._validate_interception_path(path)
            if not isinstance(ttl_seconds, int) or isinstance(ttl_seconds, bool) or not 1 <= ttl_seconds <= 60:
                raise ValueError("invalid_argument")
            async with self._run_lock:
                selection = self._require_capture(capture_id)
                page_url = urlsplit(selection.page.url)
                origin = self._origin_of(selection.page.url)
                if (
                    origin is None
                    or origin not in self._inspection.allowed_origins
                    or page_url.username is not None
                    or page_url.password is not None
                ):
                    raise RuntimeError("origin_denied")
                return await _install_rule(selection.page, selection.journal, validated_path, ttl_seconds)

        return await self._inspect(operation, mutation=True)

    async def stop_request_interception(self, capture_id: str, rule_id: str) -> dict[str, Any]:
        """Remove only the matching confirmed rule, idempotently within its capture.

        Args:
            capture_id: Capture ID that owns the rule.
            rule_id: Opaque rule ID returned by ``start_request_interception``.
        """

        async def operation() -> dict[str, Any]:
            if not self._inspection.allow_interception:
                raise RuntimeError("capability_disabled")
            if not isinstance(rule_id, str) or not rule_id or len(rule_id) > 4096:
                raise ValueError("invalid_argument")
            async with self._run_lock:
                selection = self._require_capture(capture_id)
                state = getattr(selection.journal, "_request_rule", None)
                previous = getattr(selection.journal, "_last_request_rule", None)
                result = state.result() if state is not None and state.rule_id == rule_id else previous
                await _remove_rule(selection.page, selection.journal, rule_id)
                return {**result, "stopped": True}

        return await self._inspect(operation, mutation=True)

    async def get_page_metrics(self, capture_id: str) -> dict[str, Any]:
        """Read allowlisted performance counters and always detach the temporary CDP session.

        Args:
            capture_id: Current capture ID returned by ``select_tab``.
        """

        async def operation() -> dict[str, Any]:
            async with self._run_lock:
                selection = self._require_capture(capture_id)
                generation = selection.journal._generation
                result = await _metrics(selection.page)
                if self._selection is not selection or selection.journal._generation != generation:
                    raise RuntimeError("stale_capture")
                self._revalidate(selection)
                return result

        return await self._inspect(operation)

    async def clear_browser_logs(self, capture_id: str) -> dict[str, Any]:
        """After confirmation rotate capture on the same tab, leaving Chrome logs intact.

        Args:
            capture_id: Current capture ID; it stops being valid.
        """

        async def operation() -> dict[str, Any]:
            async with self._run_lock:
                selection = self._require_capture(capture_id)
                await self._remove_selection_rule(selection)
                self._drop_selection()
                raw_id = self._driver_tab_id(selection.tab_id)
                return self._selection_result(self._install_selection(selection.driver, selection.tab_id, raw_id))

        return await self._inspect(operation, mutation=True)

    async def reload_tab(self, capture_id: str) -> dict[str, Any]:
        """Reload the verified selected tab once after confirmation, keeping listeners.

        Args:
            capture_id: Current capture ID; it stays valid.
        """

        async def operation() -> dict[str, Any]:
            async with self._run_lock:
                selection = self._require_capture(capture_id)
                try:
                    await asyncio.wait_for(selection.driver.reload(), self._config.default_timeout)
                except Exception as exc:
                    self._revalidate(selection)
                    if isinstance(exc, TimeoutError) or type(exc).__name__ == "TimeoutError":
                        raise RuntimeError("cdp_timeout") from None
                    raise RuntimeError("cdp_unavailable") from None
                self._revalidate(selection)
                return {**self._selection_result(selection), "reloaded": True}

        return await self._inspect(operation, mutation=True)

    # ── Inspection helpers ────────────────────────────────────────────

    async def _inspect(self, operation: Callable[[], Awaitable[Any]], *, mutation: bool = False) -> dict[str, Any]:
        """Run one inspection operation and convert its outcome to the wire envelope."""
        try:
            if not self._attached:
                raise RuntimeError("unsupported_mode")
            return {"status": "ok", "result": await operation()}
        except Exception as exc:  # noqa: BLE001 -- raw browser errors never leave the toolkit
            return self._error_envelope(exc, mutation=mutation)

    def _error_envelope(self, exc: Exception, *, mutation: bool = False) -> dict[str, Any]:
        """Map an exception to a stable code without exposing its raw text."""
        code = str(exc).split(":", 1)[0]
        if code not in _ERROR_MESSAGES:
            code = "cdp_timeout" if isinstance(exc, TimeoutError) else "cdp_unavailable"
            self.logger.warning("Browser inspection failed (%s): %s", code, type(exc).__name__)
        return {
            "status": "error",
            "error": {
                "code": code,
                "message": _ERROR_MESSAGES[code],
                "retryable": not mutation and code in _RETRYABLE_ERRORS,
            },
        }

    async def _post_execute(self, tool_name: str, result: Any, /, **kwargs: Any) -> Any:
        """Keep the ``{status, ...}`` envelope as JSON instead of a ToolResult status."""
        if (
            self._attached
            and tool_name in _ENVELOPE_TOOLS
            and isinstance(result, dict)
            and result.get("status") in {"ok", "error"}
        ):
            return ToolResult(success=result["status"] == "ok", status="success", result=result)
        return await super()._post_execute(tool_name, result, **kwargs)

    @staticmethod
    def _is_connected(driver: Any) -> bool:
        """Return whether the driver's browser transport is still up."""
        browser = getattr(driver, "_browser", None)
        return browser is not None and bool(browser.is_connected())

    async def _connect(self) -> Any:
        """Attach, or reattach after a disconnect, while the caller owns _run_lock."""
        driver = self._session_driver
        if driver is not None and not self._is_connected(driver):
            self._on_disconnected(driver, schedule=False)
            try:
                await self._release_session()
            except Exception:  # noqa: BLE001 -- a dead transport must not block reconnection
                self.logger.warning("Unable to release the disconnected session")
            driver = None
        if driver is None:
            await WebScrapingToolkit.start(self)
            driver = self._session_driver
            browser = driver._browser
            browser.on("disconnected", lambda *_: self._on_disconnected(driver))
            self._default_context = browser.contexts[0] if browser.contexts else None
            self._session_id = f"session-{secrets.token_urlsafe(9)}"
            self._had_session = True
        return driver

    def _on_disconnected(self, driver: Any, *, schedule: bool = True) -> None:
        """Fence the capture at once and schedule bounded release of the dead session."""
        if driver is not self._session_driver:
            return
        self._generation += 1
        selection = self._selection
        if selection is not None:
            self._schedule_rule_cleanup(selection)
            selection.invalid = "disconnected"
            selection.detach()
        if schedule:
            task = asyncio.get_running_loop().create_task(self._release_disconnected(driver))
            self._cleanup_tasks.add(task)
            task.add_done_callback(self._cleanup_tasks.discard)

    async def _release_disconnected(self, driver: Any) -> None:
        """Release a disconnected driver unless it was already replaced or stopped."""
        async with self._run_lock:
            if self._session_driver is not driver:
                return
            try:
                await asyncio.wait_for(self._release_session(), _CLEANUP_TIMEOUT_SECONDS)
            except Exception:  # noqa: BLE001 -- background cleanup has no caller to inform
                self.logger.warning("Unable to release the disconnected session")

    @staticmethod
    def _origin_of(url: str) -> Optional[str]:
        """Return the HTTP(S) scheme, host and non-default port of *url*, or None."""
        try:
            parsed = urlsplit(url)
            host, port = parsed.hostname, parsed.port
        except ValueError:
            return None
        if parsed.scheme not in {"http", "https"} or not host:
            return None
        origin = f"{parsed.scheme}://[{host}]" if ":" in host else f"{parsed.scheme}://{host}"
        if port is not None and port != {"http": 80, "https": 443}[parsed.scheme]:
            origin = f"{origin}:{port}"
        return origin

    def _origin_allowed(self, url: str) -> bool:
        """Require HTTP(S) and, when configured, an exact scheme, host and effective port."""
        origin = self._origin_of(url)
        if origin is None:
            return False
        return not self._inspection.allowed_origins or origin in self._inspection.allowed_origins

    def _destination_allowed(self, url: Any, base_url: str, site_origin: str) -> bool:
        """Return whether a navigate target stays on the approved site.

        Backslashes, control characters, surrounding blanks and userinfo are
        refused because browsers and ``urllib`` may read them differently.
        """
        if not isinstance(url, str) or url != url.strip() or "\\" in url or not url.isprintable():
            return False
        try:
            target = urljoin(base_url, url)
            if urlsplit(target).username is not None:
                return False
        except ValueError:
            return False
        return self._origin_of(target) == site_origin

    def _context_eligible(self, driver: Any, page: Any) -> bool:
        """Limit access to the default context unless the operator included the others."""
        if self._inspection.include_other_contexts:
            return True
        context = self._default_context
        return context is not None and any(candidate is page for candidate in context.pages)

    def _wire_id(self, raw_id: str) -> str:
        """Scope a driver identity to this session so a reconnect issues fresh IDs."""
        return f"{self._session_id}.{raw_id}"

    def _driver_tab_id(self, tab_id: str) -> str:
        """Return the driver identity of a wire ID issued by the current session."""
        session_id, separator, raw_id = tab_id.partition(".")
        if not separator or session_id != self._session_id:
            raise ValueError("unknown_tab")
        return raw_id

    async def _collect_tabs(self, driver: Any, url: Optional[str], title: Optional[str]) -> List[Dict[str, Any]]:
        """Build sanitized records for eligible pages, rechecking each one after its title lookup."""
        selection = self._selection
        sanitizer = CaptureJournal(self._inspection, "listing", "listing")
        sanitizer.dispose()  # Only its text and URL scrubbing is used.
        tabs: List[Dict[str, Any]] = []
        for raw_id, context_id, page in driver.enumerate_tabs():
            address = page.url
            if not self._context_eligible(driver, page) or not self._origin_allowed(address):
                continue
            try:
                raw_title = await asyncio.wait_for(page.title(), self._config.default_timeout)
            except Exception:  # noqa: BLE001 -- a page closing or navigating is simply not listed
                continue
            if page.is_closed() or page.url != address:
                continue
            info = TabInfo(
                tab_id=self._wire_id(raw_id),
                context_id=self._wire_id(context_id),
                title=sanitizer._sanitize_text(raw_title, 4096)[0],
                url=sanitizer._sanitize_url(address),
                selected=selection is not None and selection.invalid is None and selection.page is page,
            )
            if url is not None and url.lower() not in info.url.lower():
                continue
            if title is not None and title.lower() not in info.title.lower():
                continue
            tabs.append(info.model_dump(mode="json"))
        return tabs

    def _install_selection(self, driver: Any, tab_id: str, raw_id: str) -> _Selection:
        """Bind the page and install all listeners, leaving no partial selection on failure."""
        selection: Optional[_Selection] = None
        try:
            page = driver.bind_tab(raw_id)
            capture_id = f"capture-{secrets.token_urlsafe(12)}"
            journal = CaptureJournal(self._inspection, tab_id, capture_id)
            selection = _Selection(driver=driver, tab_id=tab_id, page=page, capture_id=capture_id, journal=journal)
            journal.subscribe(page)

            def on_close(*_: Any) -> None:
                """Fence the capture as soon as the tab closes."""
                self._fence(selection, "tab_closed")

            def on_navigated(frame: Any) -> None:
                """Fence the capture as soon as the top-level origin stops being permitted."""
                if frame is page.main_frame:
                    self._schedule_rule_cleanup(selection)
                    if not self._origin_allowed(page.url):
                        self._fence(selection, "origin_denied")

            for event, callback in (("close", on_close), ("framenavigated", on_navigated)):
                page.on(event, callback)
                selection.listeners.append((event, callback))
        except Exception:
            if selection is not None:
                selection.detach()
            driver._page = driver._context = None
            raise
        self._selection = selection
        return selection

    def _fence(self, selection: _Selection, reason: str) -> None:
        """Invalidate one capture immediately; callbacks never wait for _run_lock."""
        if selection.invalid is None:
            self._schedule_rule_cleanup(selection)
            selection.invalid = reason
            selection.detach()

    def _drop_selection(self) -> None:
        """Discard the current capture and unbind its page."""
        selection, self._selection = self._selection, None
        if selection is None:
            return
        try:
            selection.detach()
        finally:
            selection.driver._page = selection.driver._context = None

    def _revalidate(self, selection: _Selection) -> None:
        """Check liveness, transport and top-level origin, fencing the capture on failure."""
        if selection.invalid is None:
            if not self._is_connected(selection.driver):
                self._fence(selection, "disconnected")
            elif selection.page.is_closed():
                self._fence(selection, "tab_closed")
            elif not self._origin_allowed(selection.page.url):
                self._fence(selection, "origin_denied")
        if selection.invalid is not None:
            raise RuntimeError(selection.invalid)

    @staticmethod
    def _active_rule(selection: Optional[_Selection]) -> Optional[Dict[str, Any]]:
        """Return the effective active rule without exposing its callback or matcher."""
        if selection is None:
            return None
        state = getattr(selection.journal, "_request_rule", None)
        if state is None or not state.active or asyncio.get_running_loop().time() >= state.deadline:
            return None
        return state.result()

    async def _remove_selection_rule(self, selection: _Selection) -> None:
        """Bound safe removal of the exact route owned by one selection."""
        state = getattr(selection.journal, "_request_rule", None)
        if state is None:
            return
        try:
            await asyncio.wait_for(
                _remove_rule(selection.page, selection.journal, state.rule_id),
                timeout=_CLEANUP_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            state.active = False
            raise RuntimeError("cleanup_failed") from exc

    def _schedule_rule_cleanup(self, selection: _Selection) -> None:
        """Disable a route synchronously, then remove it without acquiring _run_lock."""
        state = getattr(selection.journal, "_request_rule", None)
        if state is None:
            return
        state.active = False
        if state.cleanup_task is not None and not state.cleanup_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(_remove_rule(selection.page, selection.journal, state.rule_id))
        state.cleanup_task = task
        self._cleanup_tasks.add(task)
        task.add_done_callback(self._finish_rule_cleanup)

    def _finish_rule_cleanup(self, task: asyncio.Task[None]) -> None:
        """Retrieve background failures and forget the completed cleanup task."""
        self._cleanup_tasks.discard(task)
        if task.cancelled():
            return
        if task.exception() is not None:
            self.logger.warning("Unable to remove a scoped request interception rule")

    @staticmethod
    def _validate_interception_path(path: str) -> str:
        """Accept one literal absolute path and reject browser/server normalization traps."""
        if (
            not isinstance(path, str)
            or not path
            or len(path) > 4096
            or path != path.strip()
            or not path.startswith("/")
            or path.startswith("//")
            or "\\" in path
            or not path.isprintable()
            or any(marker in path for marker in ("*", "?", "{", "}", "[", "]"))
        ):
            raise ValueError("invalid_argument")
        parsed = urlsplit(path)
        if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or parsed.path != path:
            raise ValueError("invalid_argument")
        for raw_segment in parsed.path.split("/"):
            segment = raw_segment
            for _ in range(8):
                decoded = unquote(segment)
                if decoded == segment:
                    break
                segment = decoded
            else:
                raise ValueError("invalid_argument")
            if segment in {".", ".."} or "/" in segment or "\\" in segment or not segment.isprintable():
                raise ValueError("invalid_argument")
        return path

    def _require_capture(self, capture_id: str, stream: Optional[str] = None) -> _Selection:
        """Return the live selection that owns *capture_id*."""
        if not isinstance(capture_id, str) or not capture_id:
            raise ValueError("invalid_argument")
        selection = self._selection
        if selection is None:
            raise RuntimeError("no_tab_selected")
        if selection.capture_id != capture_id:
            raise RuntimeError("stale_capture")
        self._revalidate(selection)
        if stream is not None and not getattr(self._inspection, f"capture_{stream}"):
            raise RuntimeError("capture_disabled")
        return selection

    @staticmethod
    def _read(
        journal: CaptureJournal, stream: str, filters: Dict[str, Any], cursor: Optional[str], limit: int
    ) -> Dict[str, Any]:
        """Read one serialized journal page."""
        if cursor is not None and not isinstance(cursor, str):
            raise ValueError("invalid_cursor")
        return journal.read(stream, filters, cursor, limit).model_dump(mode="json")

    @staticmethod
    def _started_at(selection: _Selection) -> str:
        """Serialize the capture start as UTC RFC 3339."""
        return selection.journal._started_at.isoformat().replace("+00:00", "Z")

    def _selection_result(self, selection: _Selection) -> Dict[str, Any]:
        """Build the wire identity of the current selection."""
        return {
            "session_id": self._session_id,
            "tab_id": selection.tab_id,
            "capture_id": selection.capture_id,
            "started_at": self._started_at(selection),
        }

    @staticmethod
    def _playwright_version() -> Optional[str]:
        """Return the installed Playwright version without starting it."""
        try:
            from playwright._repo_version import version
        except ImportError:
            return None
        return version

    # ── Catalog: sites ────────────────────────────────────────────────

    async def register_site(
        self,
        base_url: str,
        name: Optional[str] = None,
        title: str = "",
        description: str = "",
        aliases: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Register (or update) a site in the browsing catalog.

        Args:
            base_url: Root URL of the site (e.g. ``https://hooba.es``).
            name: Optional explicit slug; derived from the domain when
                omitted.
            title: Human-friendly site name ("Hooba").
            description: What the site is, to aid natural-language
                matching.
            aliases: Alternative names users may employ ("hooba").

        Returns:
            The stored site metadata as a dict.
        """
        info = SiteInfo(
            site=name or "",
            base_url=base_url,
            title=title,
            description=description,
            aliases=aliases or [],
        )
        stored = await self._catalog.register_site(info)
        return stored.model_dump(mode="json")

    async def list_sites(self) -> List[Dict[str, Any]]:
        """List every site registered in the browsing catalog.

        Returns:
            One dict per site: slug, base URL, title, description and
            aliases — enough for the agent to resolve user references.
        """
        return [
            info.model_dump(mode="json")
            for info in await self._catalog.list_sites()
        ]

    # ── Catalog: actions ──────────────────────────────────────────────

    async def list_site_actions(self, site: str) -> List[Dict[str, Any]]:
        """List the catalogued actions available for a site.

        Use this to match a natural-language request against the site's
        capabilities: each entry carries the action's name, kind
        (``navigation`` / ``operation`` / ``composite``), description,
        declared parameters and prerequisites.

        Args:
            site: Site reference — slug, alias, domain or title
                (e.g. ``"hooba"``).

        Returns:
            Compact summaries of every catalogued action.
        """
        actions = await self._catalog.list_actions(site)
        return [action.summary() for action in actions]

    async def get_site_action(self, site: str, action: str) -> Dict[str, Any]:
        """Fetch a catalogued action's full script.

        Args:
            site: Site reference (slug, alias, domain or title).
            action: Action name.

        Returns:
            The complete stored script, DSL steps included.
        """
        stored = await self._catalog.get_action(site, action)
        return stored.model_dump(mode="json")

    async def save_site_action(
        self,
        site: str,
        name: str,
        description: str,
        steps: Optional[List[Dict[str, Any]]] = None,
        kind: str = "operation",
        params: Optional[Dict[str, Dict[str, Any]]] = None,
        compose: Optional[List[Dict[str, Any]]] = None,
        requires: Optional[List[str]] = None,
        title: str = "",
        tags: Optional[List[str]] = None,
        version: str = "1.0",
        source: str = "llm",
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """Validate and store an action script in the site's catalog.

        The script is checked before anything is written: steps must be
        valid BrowserAction DSL, every ``{{placeholder}}`` must be a
        declared parameter, and every loop must be bounded by
        ``max_loop_iterations``.

        Args:
            site: Site reference (must already be registered).
            name: Action name (slugified; unique within the site).
            description: Natural-language description — what the action
                does and when to use it.
            steps: BrowserAction DSL steps (required unless
                ``kind='composite'``).
            kind: ``navigation``, ``operation`` or ``composite``.
            params: Declared parameters:
                ``{name: {description, required, default, example}}``.
            compose: For composites — ordered references
                ``[{action, params}]`` to sibling actions.
            requires: Prerequisite action names (e.g. ``["login"]``).
            title: Human-friendly action title.
            tags: Categorization tags.
            version: Script version string.
            source: Origin marker (``user``, ``llm``, ``recorded``).
            overwrite: Replace an existing action of the same name.

        Returns:
            Dict with ``saved``, the storage ``path`` and the action
            summary.
        """
        action = SiteAction(
            name=name,
            title=title,
            description=description,
            kind=kind,  # type: ignore[arg-type]
            params={
                key: ActionParam(**spec) for key, spec in (params or {}).items()
            },
            steps=steps or [],
            compose=[ComposedRef(**ref) for ref in (compose or [])],
            requires=requires or [],
            tags=tags or [],
            version=version,
            source=source,
        )

        if action.steps:
            undeclared = collect_placeholders(action.steps) - set(action.params)
            if undeclared:
                raise ValueError(
                    "Steps use undeclared placeholder(s): "
                    f"{', '.join(sorted(undeclared))}. Declare them in "
                    "'params' so callers know what to provide."
                )
            credential_leaks = find_literal_credentials(action.steps)
            if credential_leaks:
                raise ValueError(
                    "Refusing to save a script with literal credentials:\n"
                    + "\n".join(credential_leaks)
                )
            action.steps = validate_loop_bounds(
                action.steps, self._max_loop_iterations, strict=True
            )
        if action.compose:
            bound_placeholders = set()
            for ref in action.compose:
                bound_placeholders |= collect_value_placeholders(ref.params)
            undeclared = bound_placeholders - set(action.params)
            if undeclared:
                raise ValueError(
                    "Composite bindings use undeclared placeholder(s): "
                    f"{', '.join(sorted(undeclared))}. Declare them in "
                    "'params' so callers know what to provide."
                )

        path = await self._catalog.save_action(site, action, overwrite=overwrite)
        return {
            "saved": True,
            "path": str(path),
            "action": action.summary(),
        }

    async def delete_site_action(self, site: str, action: str) -> Dict[str, Any]:
        """Delete a catalogued action from a site.

        Args:
            site: Site reference.
            action: Action name.

        Returns:
            Dict with ``deleted`` indicating whether the file existed.
        """
        deleted = await self._catalog.delete_action(site, action)
        return {"deleted": deleted, "site": site, "action": action}

    # ── Execution ─────────────────────────────────────────────────────

    async def run_site_action(
        self,
        site: str,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        include_requires: bool = True,
        stop_on_error: bool = True,
        capture_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Deterministically execute one catalogued action on a site.

        Prerequisites (``requires``, e.g. ``login``) are injected
        automatically and composite actions are expanded, so a single
        call can drive a full flow. Everything runs on the toolkit's
        persistent browser session.

        Args:
            site: Site reference — slug, alias, domain or title
                (e.g. ``"hooba"``).
            action: Action name from the site's catalog.
            params: Values for the action's declared parameters.
            include_requires: Auto-run prerequisite actions first.
            stop_on_error: Abort the remaining sequence when an action
                fails.
            capture_id: Current capture ID from ``select_tab``. Mandatory
                when attached to an external Chrome, ignored otherwise.

        Returns:
            A :class:`SequenceRunResult` as a dict: per-action outcomes
            plus merged extracted data. When attached, a rejected run is a
            ``{"status": "error", "error": {...}}`` envelope.
        """
        try:
            sequence = await expand_sequence(
                self._catalog,
                site,
                [{"action": action, "params": params or {}}],
                include_requires=include_requires,
            )
        except Exception:
            if not self._attached:
                raise
            return self._error_envelope(ValueError("invalid_argument"), mutation=True)
        return await self._run_resolved_sequence(
            site, [action], sequence, stop_on_error=stop_on_error, capture_id=capture_id
        )

    async def run_site_sequence(
        self,
        site: str,
        plan: List[Union[str, Dict[str, Any]]],
        params: Optional[Dict[str, Any]] = None,
        include_requires: bool = True,
        stop_on_error: bool = True,
        capture_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute an ordered plan of catalogued actions on one session.

        Use this to fulfil multi-step requests ("login, luego ir al
        Dashboard, luego crear el draft de factura"): build the plan from
        the site's catalog and run it — prerequisites are deduplicated
        across the whole plan, so ``login`` runs at most once.

        Args:
            site: Site reference (slug, alias, domain or title).
            plan: Ordered entries — an action name, or
                ``{"action": name, "params": {...}}``.
            params: Shared parameter values applied to every entry
                (entry-level params win).
            include_requires: Auto-run prerequisite actions.
            stop_on_error: Abort remaining actions when one fails.
            capture_id: Current capture ID from ``select_tab``. Mandatory
                when attached to an external Chrome, ignored otherwise.

        Returns:
            A :class:`SequenceRunResult` as a dict. When attached, a rejected
            run is a ``{"status": "error", "error": {...}}`` envelope.
        """
        try:
            requested = [
                entry if isinstance(entry, str) else str(entry.get("action"))
                for entry in plan
            ]
            sequence = await expand_sequence(
                self._catalog,
                site,
                plan,
                shared_params=params,
                include_requires=include_requires,
            )
        except Exception:
            if not self._attached:
                raise
            return self._error_envelope(ValueError("invalid_argument"), mutation=True)
        return await self._run_resolved_sequence(
            site, requested, sequence, stop_on_error=stop_on_error, capture_id=capture_id
        )

    async def execute_web_task(
        self,
        request: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Execute one structured browsing request against the catalog.

        This is the single deterministic entry point for agentic flows:
        the LLM turns natural language ("register a customer at hooba")
        into a structured request and the toolkit resolves the site's
        catalog, loads the named script(s) and replays them with the
        provided data — no improvised navigation.

        Request shape (:class:`~parrot_tools.browsing.models.WebTaskRequest`)::

            {"site": "hooba",
             "action": "register-customer",
             "data": {"name": "ACME", "vat": "B123..."}}

        or, for a multi-step flow::

            {"site": "hooba",
             "plan": [{"action": "goto-crm"},
                      {"action": "register-customer", "data": {...}}],
             "data": {...shared values...}}

        When attached to an external Chrome the request must also carry the
        current ``capture_id`` returned by ``select_tab``.

        Every failure returns a structured, repairable error instead of
        raising: an unknown site lists the known sites, an unknown action
        lists the site's catalog, and missing parameters include each
        requested action's declared parameter spec — so the calling LLM
        can correct its request deterministically.

        Args:
            request: The structured request (validated against
                ``WebTaskRequest``).

        Returns:
            ``{"status": "ok", "result": {...SequenceRunResult...}}`` on
            success; ``{"status": "error", "error": {"code", "message",
            ...hints}}`` otherwise.
        """
        from pydantic import ValidationError

        def _error(code: str, message: str, **hints: Any) -> Dict[str, Any]:
            return {"status": "error", "error": {"code": code, "message": message, **hints}}

        try:
            req = WebTaskRequest.model_validate(request)
        except ValidationError as exc:
            return _error("invalid_request", str(exc))

        try:
            site_info = await self._catalog.resolve_site(req.site)
        except KeyError as exc:
            sites = await self._catalog.list_sites()
            return _error(
                "unknown_site",
                str(exc.args[0] if exc.args else exc),
                known_sites=[
                    {"site": s.site, "title": s.title, "aliases": s.aliases}
                    for s in sites
                ],
            )
        except ValueError as exc:
            return _error("ambiguous_site", str(exc))

        if req.action:
            requested = [req.action]
            plan: List[Union[str, Dict[str, Any]]] = [
                {"action": req.action, "params": req.data}
            ]
            shared: Optional[Dict[str, Any]] = None
        else:
            requested = [entry.action for entry in req.plan or []]
            plan = [
                {"action": entry.action, "params": entry.data}
                for entry in req.plan or []
            ]
            shared = req.data or None

        try:
            sequence = await expand_sequence(
                self._catalog,
                site_info.site,
                plan,
                shared_params=shared,
                include_requires=req.include_requires,
            )
        except KeyError as exc:
            actions = await self._catalog.list_actions(site_info.site)
            return _error(
                "unknown_action",
                str(exc.args[0] if exc.args else exc),
                available_actions=[a.summary() for a in actions],
            )
        except ValueError as exc:
            message = str(exc)
            code = (
                "missing_params"
                if "Missing required parameter" in message
                else "invalid_plan"
            )
            hints: Dict[str, Any] = {}
            if code == "missing_params":
                expected: Dict[str, Any] = {}
                for name in requested:
                    try:
                        summary = (
                            await self._catalog.get_action(site_info.site, name)
                        ).summary()
                        expected[summary["name"]] = summary["params"]
                    except KeyError:
                        continue
                hints["expected_params"] = expected
                hints["provided_data"] = sorted(req.data)
            return _error(code, message, **hints)

        result = await self._run_resolved_sequence(
            site_info.site, requested, sequence, stop_on_error=req.stop_on_error, capture_id=req.capture_id
        )
        if self._attached and result.get("status") == "error":
            return result
        return {"status": "ok", "result": result}

    # ── Internal execution helpers ────────────────────────────────────

    async def _run_resolved_sequence(
        self,
        site: str,
        requested: List[str],
        sequence: List[ResolvedAction],
        *,
        stop_on_error: bool,
        capture_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute an expanded sequence against the session driver.

        The whole sequence runs under ``self._run_lock``: the persistent
        browser session drives a single page, so concurrent sequences
        must not interleave their navigations.

        When attached, the sequence is pinned to the capture named by
        *capture_id* and every failure is returned as an error envelope.
        """
        if self._attached:
            return await self._run_pinned_sequence(
                site, requested, sequence, stop_on_error=stop_on_error, capture_id=capture_id
            )
        site_info = await self._catalog.resolve_site(site)
        async with self._run_lock:
            driver = await self._ensure_session_driver()
            return await self._execute_sequence(driver, site_info, requested, sequence, stop_on_error=stop_on_error)

    async def _run_pinned_sequence(
        self,
        site: str,
        requested: List[str],
        sequence: List[ResolvedAction],
        *,
        stop_on_error: bool,
        capture_id: Optional[str],
    ) -> Dict[str, Any]:
        """Run a sequence on the selected external tab only, failing closed.

        The capture, site and steps are all checked under ``_run_lock`` before
        any effect. A private driver guard then rechecks the target on every
        dispatch and before extraction, and is removed on every exit path.
        """
        try:
            try:
                site_info = await self._catalog.resolve_site(site)
            except (KeyError, ValueError):
                raise ValueError("invalid_argument") from None
            async with self._run_lock:
                selection = self._require_capture(capture_id)
                driver = selection.driver
                site_origin = self._origin_of(site_info.base_url)
                if (
                    not self._inspection.allowed_origins
                    or site_origin not in self._inspection.allowed_origins
                    or self._origin_of(selection.page.url) != site_origin
                ):
                    raise RuntimeError("origin_denied")
                if driver is not self._session_driver or driver._page is not selection.page:
                    raise RuntimeError("stale_tab")
                self._preflight_sequence(sequence, site_info.base_url, site_origin)
                driver._capture_guard = self._capture_guard_for(selection, site_info.base_url, site_origin)
                try:
                    return await self._execute_sequence(
                        driver, site_info, requested, sequence, stop_on_error=stop_on_error
                    )
                finally:
                    driver._capture_guard = None
        except Exception as exc:  # noqa: BLE001 -- raw browser errors never leave the toolkit
            return self._error_envelope(exc, mutation=True)

    def _preflight_sequence(self, sequence: List[ResolvedAction], base_url: str, site_origin: str) -> None:
        """Reject steps an attached run must not perform, nested ones included, before any effect."""
        for resolved in sequence:
            if _CONNECTION_KEYS & set(resolved.params):
                raise ValueError("invalid_argument")
            try:
                steps = render_steps(resolved.action.steps, resolved.params)
                steps = validate_loop_bounds(steps, self._max_loop_iterations, strict=False)
                for step in steps:
                    ScrapingStep.from_dict(step)
            except Exception:  # noqa: BLE001 -- a broken script is rejected before earlier actions run
                raise ValueError("invalid_argument") from None
            pending: List[Any] = list(steps)
            while pending:
                node = pending.pop()
                if isinstance(node, list):
                    pending.extend(node)
                    continue
                if not isinstance(node, dict):
                    continue
                if _CONNECTION_KEYS & set(node):
                    raise ValueError("invalid_argument")
                kind = node.get("action")
                if isinstance(kind, str):
                    if kind in _ATTACH_INCOMPATIBLE_ACTIONS:
                        raise RuntimeError("unsupported_mode")
                    if kind == "navigate" and not self._destination_allowed(node.get("url"), base_url, site_origin):
                        raise RuntimeError("origin_denied")
                pending.extend(node.values())

    def _capture_guard_for(
        self, selection: _Selection, base_url: str, site_origin: str
    ) -> Callable[[Optional[ScrapingStep]], None]:
        """Build the synchronous driver guard that pins one sequence to *selection*."""
        generation = self._generation

        def guard(step: Optional[ScrapingStep]) -> None:
            """Check the pinned target before a step, or before extraction when *step* is None."""
            driver = selection.driver
            action = None if step is None else step.action
            kind = None if action is None else action.get_action_type()
            reason = selection.invalid
            if reason is None:
                if selection is not self._selection or generation != self._generation:
                    reason = "stale_capture"
                elif not self._is_connected(driver):
                    reason = "disconnected"
                elif selection.page.is_closed():
                    reason = "tab_closed"
                elif driver._page is not selection.page:
                    reason = "stale_tab"
                elif self._origin_of(selection.page.url) != site_origin:
                    reason = "origin_denied"
                elif kind in _ATTACH_INCOMPATIBLE_ACTIONS:
                    reason = "unsupported_mode"
                elif kind == "navigate" and not self._destination_allowed(action.url, base_url, site_origin):
                    reason = "origin_denied"
            if reason is not None:
                self._fence(selection, reason)
                raise _CaptureViolation(reason)

        return guard

    async def _execute_sequence(
        self,
        driver: AbstractDriver,
        site_info: SiteInfo,
        requested: List[str],
        sequence: List[ResolvedAction],
        *,
        stop_on_error: bool,
    ) -> Dict[str, Any]:
        """Run each action in order and merge the outcomes; the caller owns ``_run_lock``."""
        executed: List[ActionRunSummary] = []
        merged: Dict[str, Any] = {}
        writers: Dict[str, str] = {}
        stopped_early = False

        for resolved in sequence:
            summary = await self._run_one(driver, site_info, resolved)
            executed.append(summary)
            for key, value in summary.extracted_data.items():
                # Later actions win the bare key; a displaced earlier
                # value stays reachable under "{earlier_action}.{key}".
                if key in merged and merged[key] != value:
                    merged[f"{writers[key]}.{key}"] = merged[key]
                merged[key] = value
                writers[key] = summary.action
            if not summary.success and stop_on_error:
                stopped_early = len(executed) < len(sequence)
                break

        result = SequenceRunResult(
            success=all(item.success for item in executed) and not stopped_early,
            site=site_info.site,
            requested=requested,
            executed=executed,
            extracted_data=merged,
            stopped_early=stopped_early,
        )
        return result.model_dump(mode="json")

    async def _run_one(
        self,
        driver: AbstractDriver,
        site_info: SiteInfo,
        resolved: ResolvedAction,
    ) -> ActionRunSummary:
        """Render, bound and execute one resolved action's steps."""
        action = resolved.action
        started = time.monotonic()
        try:
            steps = render_steps(action.steps, resolved.params)
            steps = validate_loop_bounds(
                steps, self._max_loop_iterations, strict=False
            )
            result: ScrapingResult = await execute_plan_steps(
                driver,
                steps=steps,
                config=self._config,
                base_url=site_info.base_url,
                credential_resolver=self._credential_resolver,
                channel=self._human_channel,
            )
            step_errors = (result.metadata or {}).get("step_errors") or []
            error: Optional[str] = result.error_message
            if not error and step_errors:
                first = step_errors[0]
                error = (
                    f"step {first.get('step_index')} "
                    f"({first.get('action')}): {first.get('error')}"
                )
            if self._attached and error:
                # Raw browser errors may carry page data.
                failed = ", ".join(str(item.get("step_index")) for item in step_errors)
                error = f"Step(s) {failed} failed." if failed else "The action failed in the attached browser."
            return ActionRunSummary(
                action=action.name,
                kind=action.kind,
                success=bool(result.success) and not step_errors,
                error=error,
                extracted_data=result.extracted_data or {},
                elapsed_ms=int((time.monotonic() - started) * 1000),
                injected=resolved.injected,
            )
        except _CaptureViolation:
            raise
        except Exception as exc:  # noqa: BLE001
            detail = type(exc).__name__ if self._attached else str(exc)
            self.logger.error(
                "Action %s/%s failed: %s", site_info.site, action.name, detail
            )
            return ActionRunSummary(
                action=action.name,
                kind=action.kind,
                success=False,
                error=detail,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                injected=resolved.injected,
            )
