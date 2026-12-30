"""Playwright-based browser automation driver.

Implements :class:`AbstractDriver` using Playwright's async API, providing
full browser automation with Playwright-exclusive features such as request
interception, HAR recording, tracing, PDF export, and session persistence.
"""

import asyncio
import base64
import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence

import aiohttp

from .abstract import AbstractDriver
from .playwright_config import PlaywrightConfig

# Obscura mode: `document.readyState` values that satisfy each lifecycle state.
_READY_STATES: Dict[str, FrozenSet[str]] = {
    "domcontentloaded": frozenset({"interactive", "complete"}),
    "load": frozenset({"complete"}),
}
_READY_STATE_POLL_INTERVAL = 0.1
_CDP_DISCOVERY_MAX_BYTES = 64 * 1024
_MINIMUM_ATTACH_PLAYWRIGHT_VERSION = (1, 60, 0)

# Obscura mode: main-world equivalents of `page.content()` / `locator.inner_text()`.
_PAGE_SOURCE_JS = """() => {
    const dt = document.doctype;
    const head = dt ? `<!DOCTYPE ${dt.name}>` : "";
    return head + (document.documentElement ? document.documentElement.outerHTML : "");
}"""
_INNER_TEXT_JS = """(sel) => {
    let el;
    if (sel.startsWith("xpath=")) {
        el = document.evaluate(sel.slice(6), document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null)
            .singleNodeValue;
    } else {
        el = document.querySelector(sel);
    }
    return el ? el.innerText : null;
}"""


def _is_timeout_error(exc: BaseException) -> bool:
    """Match Playwright's ``TimeoutError`` by name (playwright is imported lazily)."""
    return isinstance(exc, TimeoutError) or type(exc).__name__ == "TimeoutError"


def _playwright_supports_no_defaults() -> bool:
    """Return whether the installed Playwright client supports ``no_defaults``."""
    try:
        from playwright._repo_version import version as playwright_version

        version = tuple(int(part) for part in playwright_version.split(".")[:3])
    except (ImportError, ValueError):
        return False
    return version >= _MINIMUM_ATTACH_PLAYWRIGHT_VERSION


def _leave_dialog_to_user(dialog: Any) -> None:
    """Do nothing, so the dialog stays open for the person using the attached browser."""


class PlaywrightDriver(AbstractDriver):
    """Playwright-based browser automation driver.

    Implements the full ``AbstractDriver`` interface using Playwright's async
    API, plus Playwright-exclusive capabilities (HAR, tracing, PDF,
    interception, session persistence).

    The ``playwright`` package is imported lazily inside :meth:`start` so the
    module can be loaded even when Playwright is not installed.

    Args:
        config: Browser and context configuration.  Defaults to
            ``PlaywrightConfig()`` (headless Chromium).
    """

    def __init__(self, config: Optional[PlaywrightConfig] = None) -> None:
        self.config = config or PlaywrightConfig()
        self.logger = logging.getLogger(__name__)
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._responses: List[Dict[str, Any]] = []
        # Whether `self._context` was created by this driver (`new_context()`
        # / `launch_persistent_context()`) as opposed to reused from an
        # existing CDP-connected browser's default context. `quit()` only
        # closes contexts it owns — closing a *reused* Obscura context
        # would tear down state a supervised process's other clients may
        # still depend on.
        self._owns_context: bool = False
        self._external_attached: bool = False
        self._attach_deadline: float | None = None
        self._tab_sequence = 0
        self._context_sequence = 0
        self._tab_records: Dict[str, tuple[Any, Any, str]] = {}
        self._context_records: Dict[str, Any] = {}
        self._invalid_tab_ids: Dict[str, str] = {}
        self.recording_path: Optional[str] = None

    # ── Lifecycle ────────────────────────────────────────────────

    async def start(self) -> None:
        """Launch browser and create a default context + page.

        When ``config.engine == "obscura"``, no browser is launched.
        Instead, Playwright connects to a supervised Obscura CDP endpoint
        via ``chromium.connect_over_cdp()`` (Obscura speaks CDP) and reuses
        its default context/page if one already exists, falling back to
        creating a new context/page otherwise. Process ownership of the
        Obscura endpoint stays with
        ``parrot.mcp.obscura.ObscuraProcessManager`` — this driver never
        starts or stops that process.

        Otherwise (``config.engine == "playwright"``, the default),
        behavior is unchanged: when ``config.user_data_dir`` is set, a
        *persistent context* is launched over that profile directory
        instead of a fresh browser + incognito context, so the page sees
        the profile's cookies, saved sessions and credential store
        (``config.channel="chrome"`` opens a real installed Google Chrome
        for real Chrome profiles; ``config.executable_path`` points at a
        binary outside the channel's hardcoded install location).
        """
        self.recording_path = None
        self._invalidate_tab_identities("stale_tab")
        if self.config.connection_mode == "attach":
            await self._start_external_attach()
            return

        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        browser_launcher = getattr(self._playwright, self.config.browser_type)

        if self.config.engine == "obscura":
            await self._start_obscura_cdp(browser_launcher)
            self.logger.info(
                "PlaywrightDriver connected to Obscura over CDP: endpoint=%s",
                self._cdp_endpoint(),
            )
            return

        launch_kwargs: Dict[str, Any] = {
            "headless": self.config.headless,
            "slow_mo": self.config.slow_mo,
        }
        if self.config.proxy:
            launch_kwargs["proxy"] = self.config.proxy
        if self.config.channel:
            launch_kwargs["channel"] = self.config.channel
        if self.config.executable_path:
            launch_kwargs["executable_path"] = self.config.executable_path

        if self.config.user_data_dir:
            context_kwargs = self._build_context_kwargs()
            # storage_state is not supported by persistent contexts —
            # the profile directory itself IS the storage state.
            context_kwargs.pop("storage_state", None)
            self._browser = None
            self._context = await browser_launcher.launch_persistent_context(
                self.config.user_data_dir,
                **launch_kwargs,
                **context_kwargs,
            )
            self._owns_context = True
            self._context.set_default_timeout(self.config.timeout * 1000)
            # Persistent contexts open with an initial page.
            pages = self._context.pages
            self._page = pages[0] if pages else await self._context.new_page()
        else:
            self._browser = await browser_launcher.launch(**launch_kwargs)

            context_kwargs = self._build_context_kwargs()
            self._context = await self._browser.new_context(**context_kwargs)
            self._owns_context = True
            self._context.set_default_timeout(self.config.timeout * 1000)

            self._page = await self._context.new_page()
        self.logger.info(
            "PlaywrightDriver started: browser=%s headless=%s persistent=%s",
            self.config.browser_type,
            self.config.headless,
            bool(self.config.user_data_dir),
        )

    async def _start_external_attach(self) -> None:
        """Attach to a validated externally owned Chrome without selecting a page."""
        from playwright.async_api import async_playwright

        self._external_attached = True
        self._attach_deadline = asyncio.get_running_loop().time() + self.config.timeout
        try:
            if not _playwright_supports_no_defaults():
                raise RuntimeError("unsupported_mode: requires Playwright >= 1.60.0")

            self._playwright = await asyncio.wait_for(async_playwright().start(), self._remaining_attach_seconds())
            browser_launcher = self._playwright.chromium
            websocket = await self._validated_websocket(self.config.cdp_endpoint_url or "")
            remaining_seconds = self._remaining_attach_seconds()
            remaining_ms = max(1, int(remaining_seconds * 1000))
            self._browser = await asyncio.wait_for(
                browser_launcher.connect_over_cdp(websocket, no_defaults=True, timeout=remaining_ms),
                remaining_seconds,
            )
            self._browser.on("disconnected", self._on_browser_disconnected)
            # Without a listener Playwright answers dialogs itself, in every tab of the user's Chrome.
            for context in self._browser.contexts:
                context.on("dialog", _leave_dialog_to_user)
        except asyncio.CancelledError:
            await self._release_failed_attach()
            raise
        except TimeoutError as exc:
            await self._release_failed_attach()
            raise TimeoutError("cdp_timeout") from exc
        except ValueError:
            await self._release_failed_attach()
            raise
        except RuntimeError as exc:
            await self._release_failed_attach()
            if str(exc).startswith("unsupported_mode"):
                raise
            raise RuntimeError("cdp_unavailable") from None
        except Exception as exc:
            await self._release_failed_attach()
            if _is_timeout_error(exc):
                raise TimeoutError("cdp_timeout") from None
            raise RuntimeError("cdp_unavailable") from None
        finally:
            self._attach_deadline = None

    def _remaining_attach_seconds(self) -> float:
        """Return the remaining shared startup budget for external attachment."""
        if self._attach_deadline is None:
            return float(self.config.timeout)
        remaining = self._attach_deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError("cdp_timeout")
        return remaining

    async def _validated_websocket(self, endpoint: str) -> str:
        """Resolve only a bounded, matching browser debugger on literal loopback."""
        try:
            parsed_endpoint = aiohttp.client.URL(endpoint)
            endpoint_port = parsed_endpoint.explicit_port
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid_config") from exc
        if (
            parsed_endpoint.scheme != "http"
            or parsed_endpoint.host not in {"127.0.0.1", "::1"}
            or endpoint_port is None
            or not 1 <= endpoint_port <= 65535
            or parsed_endpoint.user is not None
            or parsed_endpoint.password is not None
            or parsed_endpoint.path not in {"", "/"}
            or parsed_endpoint.query_string
            or parsed_endpoint.fragment
        ):
            raise ValueError("invalid_config")

        discovery_url = str(parsed_endpoint.with_path("/json/version"))
        try:
            timeout = aiohttp.ClientTimeout(total=self._remaining_attach_seconds())
            async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as session:
                async with session.get(discovery_url, allow_redirects=False) as response:
                    if response.status != 200 or (
                        response.content_length is not None and response.content_length > _CDP_DISCOVERY_MAX_BYTES
                    ):
                        raise RuntimeError("cdp_unavailable")
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(8192):
                        body.extend(chunk)
                        if len(body) > _CDP_DISCOVERY_MAX_BYTES:
                            raise RuntimeError("cdp_unavailable")
        except asyncio.TimeoutError:
            raise
        except aiohttp.ClientError as exc:
            raise RuntimeError("cdp_unavailable") from exc

        try:
            payload = json.loads(body)
            websocket = aiohttp.client.URL(payload["webSocketDebuggerUrl"])
            websocket_port = websocket.explicit_port
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RuntimeError("cdp_unavailable") from exc
        if (
            websocket.scheme != "ws"
            or websocket.host != parsed_endpoint.host
            or websocket_port != endpoint_port
            or websocket.user is not None
            or websocket.password is not None
            or not websocket.path.startswith("/devtools/browser/")
            or websocket.path == "/devtools/browser/"
            or websocket.query_string
            or websocket.fragment
        ):
            raise RuntimeError("cdp_unavailable")
        return str(websocket)

    async def _release_failed_attach(self) -> None:
        """Release local client resources without masking an attachment failure."""
        try:
            await self.quit()
        except Exception:
            self.logger.debug("Unable to release failed external attachment")

    async def quit(self) -> None:
        """Close browser and release resources.

        Only Playwright-owned resources are closed here. ``self._context``
        is closed only when this driver created it
        (``self._owns_context``) — a *reused* Obscura default context
        (``config.engine == "obscura"`` connecting to an endpoint that
        already had one) is left open, since closing it would tear down
        state a supervised process's other clients may still depend on.
        In ``config.engine == "obscura"`` (CDP) mode, ``Browser.close()``
        disconnects Playwright's client — per Playwright's own CDP
        semantics it does **not** terminate the remote browser process,
        so the externally supervised Obscura process is left running for
        ``parrot.mcp.obscura.ObscuraProcessManager`` to manage.
        """
        context = self._context
        browser = self._browser
        playwright = self._playwright
        external = self._external_attached
        self._invalidate_tab_identities("stale_tab")
        try:
            if context and self._owns_context and not external:
                await context.close()
                if self.config.record_video_dir and self._page is not None:
                    video = getattr(self._page, "video", None)
                    if video is not None:
                        try:
                            self.recording_path = str(await video.path())
                        except Exception:
                            # A recorder failure must not prevent browser/transport cleanup.
                            self.logger.warning("Unable to retrieve session recording", exc_info=True)
        finally:
            self._context = None
            self._owns_context = False
            self._page = None
            try:
                if browser:
                    await browser.close()
            finally:
                self._browser = None
                try:
                    if playwright:
                        await playwright.stop()
                finally:
                    self._playwright = None
                    self._external_attached = False
        self.logger.info("PlaywrightDriver closed.")

    # ── External tab identity ────────────────────────────────

    def enumerate_tabs(self) -> list[tuple[str, str, Any]]:
        """Return internal (tab ID, context ID, Page) triples for live pages without focusing them."""
        contexts = self._live_browser_contexts()
        live_pages: list[tuple[Any, Any]] = []
        for context in contexts:
            for page in list(context.pages):
                if not self._page_is_closed(page):
                    live_pages.append((context, page))

        for tab_id, (context, page, _) in list(self._tab_records.items()):
            if not any(live_context is context and live_page is page for live_context, live_page in live_pages):
                reason = "tab_closed" if self._page_is_closed(page) else "stale_tab"
                self._remember_invalid_tab(tab_id, reason)
                del self._tab_records[tab_id]

        for context_id, context in list(self._context_records.items()):
            if not any(live_context is context for live_context in contexts):
                del self._context_records[context_id]

        tabs: list[tuple[str, str, Any]] = []
        for context, page in live_pages:
            context_id = self._context_id_for(context)
            tab_id = self._tab_id_for(context, page, context_id)
            tabs.append((tab_id, context_id, page))
        return tabs

    @property
    def browser(self) -> Any:
        """Connected browser handle, or None."""
        return self._browser

    @property
    def bound_page(self) -> Any:
        """Page that driver actions currently target, or None."""
        return self._page

    def unbind_tab(self) -> None:
        """Stop targeting any tab without closing it."""
        self._page = self._context = None

    def bind_tab(self, tab_id: str) -> Any:
        """Bind the matching live Page and context, rejecting unknown, stale or closed targets."""
        self.enumerate_tabs()
        record = self._tab_records.get(tab_id)
        if record is None:
            reason = self._invalid_tab_ids.get(tab_id)
            if reason is not None:
                raise RuntimeError(reason)
            raise ValueError("unknown_tab")

        context, page, _ = record
        if self._page_is_closed(page):
            del self._tab_records[tab_id]
            self._remember_invalid_tab(tab_id, "tab_closed")
            raise RuntimeError("tab_closed")

        self._context, self._page = context, page
        self._owns_context = False
        return page

    def _live_browser_contexts(self) -> list[Any]:
        """Return a snapshot of connected contexts or invalidate the current identity session."""
        browser = self._browser
        connected = browser is not None
        if connected:
            is_connected = getattr(browser, "is_connected", None)
            connected = not callable(is_connected) or bool(is_connected())
        if not connected:
            self._invalidate_tab_identities("disconnected")
            raise RuntimeError("disconnected")
        return list(browser.contexts)

    @staticmethod
    def _page_is_closed(page: Any) -> bool:
        """Return whether Playwright reports that a page is closed."""
        is_closed = getattr(page, "is_closed", None)
        return bool(is_closed()) if callable(is_closed) else False

    def _context_id_for(self, context: Any) -> str:
        """Return the stable opaque ID for one live BrowserContext identity."""
        for context_id, known_context in self._context_records.items():
            if known_context is context:
                return context_id
        self._context_sequence += 1
        context_id = f"context-{self._context_sequence}"
        self._context_records[context_id] = context
        return context_id

    def _tab_id_for(self, context: Any, page: Any, context_id: str) -> str:
        """Return the stable opaque ID for one live Page identity."""
        for tab_id, (known_context, known_page, _) in self._tab_records.items():
            if known_context is context and known_page is page:
                return tab_id
        self._tab_sequence += 1
        tab_id = f"tab-{self._tab_sequence}"
        self._tab_records[tab_id] = (context, page, context_id)
        return tab_id

    def _remember_invalid_tab(self, tab_id: str, reason: str) -> None:
        """Retain a bounded tombstone so bind can distinguish expired identities."""
        self._invalid_tab_ids[tab_id] = reason
        while len(self._invalid_tab_ids) > 1024:
            self._invalid_tab_ids.pop(next(iter(self._invalid_tab_ids)))

    def _invalidate_tab_identities(self, reason: str) -> None:
        """Invalidate every current tab ID without allowing it to be reused."""
        for tab_id in self._tab_records:
            self._remember_invalid_tab(tab_id, reason)
        self._tab_records.clear()
        self._context_records.clear()

    def _on_browser_disconnected(self, *_: Any) -> None:
        """Fence selected resources immediately when the browser transport disconnects."""
        self._invalidate_tab_identities("disconnected")
        self._context = None
        self._page = None

    # ── Navigation ───────────────────────────────────────────────

    async def navigate(self, url: str, timeout: int = 30) -> None:
        """Navigate to *url*."""
        await self._page.goto(url, timeout=timeout * 1000)

    async def go_back(self) -> None:
        """Navigate back."""
        await self._page.go_back()

    async def go_forward(self) -> None:
        """Navigate forward."""
        await self._page.go_forward()

    async def reload(self) -> None:
        """Reload the current page."""
        await self._page.reload()

    # ── DOM Interaction ──────────────────────────────────────────

    async def click(self, selector: str, timeout: int = 10) -> None:
        """Click element matching *selector*."""
        sel = self._resolve_selector(selector)
        await self._page.locator(sel).click(timeout=timeout * 1000)

    async def fill(self, selector: str, value: str, timeout: int = 10) -> None:
        """Fill input matching *selector* with *value*."""
        sel = self._resolve_selector(selector)
        await self._page.locator(sel).fill(value, timeout=timeout * 1000)

    async def select_option(
        self,
        selector: str,
        value: str,
        *,
        by: str = "value",
        timeout: int = 10,
    ) -> None:
        """Select an option in a ``<select>`` element.

        Args:
            selector: CSS selector for the select element.
            value: Value, visible text, or index string to select.
            by: Selection mode — ``"value"``, ``"text"`` (Playwright
                ``label``), or ``"index"``.
            timeout: Maximum wait time in seconds.
        """
        sel = self._resolve_selector(selector)
        locator = self._page.locator(sel)
        if by == "value":
            await locator.select_option(value=value, timeout=timeout * 1000)
        elif by == "text":
            await locator.select_option(label=value, timeout=timeout * 1000)
        elif by == "index":
            await locator.select_option(index=int(value), timeout=timeout * 1000)
        else:
            raise ValueError(f"Unsupported select 'by' mode: {by!r}")

    async def hover(self, selector: str, timeout: int = 10) -> None:
        """Hover over element matching *selector*."""
        sel = self._resolve_selector(selector)
        await self._page.locator(sel).hover(timeout=timeout * 1000)

    async def press_key(self, key: str) -> None:
        """Press a keyboard key."""
        await self._page.keyboard.press(key)

    # ── Content Extraction ───────────────────────────────────────

    async def get_page_source(self) -> str:
        """Return the full HTML of the current page.

        In Obscura mode, falls back to a main-world ``evaluate`` read when
        ``page.content()`` fails — Obscura breaks Playwright's utility world
        after a renderer-initiated navigation (e.g. a form submit).
        """
        if not self._is_obscura:
            return await self._page.content()
        try:
            return await self._page.content()
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            self.logger.debug("page.content() failed on Obscura (%s); reading via evaluate", exc)
            return await self._page.evaluate(_PAGE_SOURCE_JS)

    async def get_text(self, selector: str, timeout: int = 10) -> str:
        """Return the inner text of the first matching element.

        In Obscura mode, falls back to a main-world ``evaluate`` read when the
        locator fails with a non-timeout error (see :meth:`get_page_source`).
        """
        sel = self._resolve_selector(selector)
        if not self._is_obscura:
            return await self._page.locator(sel).inner_text(timeout=timeout * 1000)
        try:
            return await self._page.locator(sel).inner_text(timeout=timeout * 1000)
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            self.logger.debug("locator.inner_text() failed on Obscura (%s); reading via evaluate", exc)
            text = await self._page.evaluate(_INNER_TEXT_JS, sel)
            if text is None:
                raise LookupError(f"No element matches selector {selector!r}") from exc
            return text

    async def get_attribute(self, selector: str, attribute: str, timeout: int = 10) -> Optional[str]:
        """Return the value of *attribute* on the matching element."""
        sel = self._resolve_selector(selector)
        return await self._page.locator(sel).get_attribute(attribute, timeout=timeout * 1000)

    async def get_all_texts(self, selector: str, timeout: int = 10) -> List[str]:
        """Return inner text of every matching element."""
        sel = self._resolve_selector(selector)
        locator = self._page.locator(sel)
        await locator.first.wait_for(timeout=timeout * 1000)
        elements = await locator.all()
        return [await el.inner_text() for el in elements]

    async def screenshot(self, path: str, full_page: bool = False) -> bytes:
        """Take a screenshot and save to *path*.

        In Obscura mode, falls back to a raw CDP ``Page.captureScreenshot``
        when Playwright's screenshot fails with a non-timeout error (see
        :meth:`get_page_source`).
        """
        if not self._is_obscura:
            return await self._page.screenshot(path=path, full_page=full_page)
        try:
            return await self._page.screenshot(path=path, full_page=full_page)
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            self.logger.debug("page.screenshot() failed on Obscura (%s); capturing via CDP", exc)
            data = await self._cdp_screenshot(full_page)
            await asyncio.to_thread(Path(path).write_bytes, data)
            return data

    async def type_text(
        self,
        text: str,
        selector: Optional[str] = None,
        delay_ms: int = 0,
        clear_first: bool = False,
        timeout: int = 10,
    ) -> None:
        """Type keystrokes into a selected or currently focused element."""
        if selector is None:
            await self._page.keyboard.type(text, delay=delay_ms)
            return

        locator = self._page.locator(self._resolve_selector(selector))
        if clear_first:
            await locator.fill("")
        await locator.press_sequentially(text, delay=delay_ms, timeout=timeout * 1000)

    async def screenshot_element(self, selector: str, path: str, timeout: int = 10) -> bytes:
        """Capture a PNG of a selected element and save it to *path*."""
        locator = self._page.locator(self._resolve_selector(selector))
        return await locator.screenshot(path=path, timeout=timeout * 1000)

    # ── Waiting ──────────────────────────────────────────────────

    async def wait_for_selector(self, selector: str, timeout: int = 10, state: str = "visible") -> None:
        """Wait for *selector* to reach *state*."""
        sel = self._resolve_selector(selector)
        await self._page.wait_for_selector(sel, timeout=timeout * 1000, state=state)

    async def wait_for_navigation(self, timeout: int = 30) -> None:
        """Wait for a navigation event to complete."""
        await self.wait_for_load_state("domcontentloaded", timeout=timeout)

    async def wait_for_load_state(self, state: str = "load", timeout: int = 30) -> None:
        """Wait until the page reaches the given load *state*.

        In Obscura mode, ``"load"`` and ``"domcontentloaded"`` are resolved by
        polling ``document.readyState``: Obscura does not emit those lifecycle
        events after a renderer-initiated navigation, so Playwright's own wait
        would always time out.
        """
        if self._is_obscura and state in _READY_STATES:
            await self._poll_ready_state(state, timeout)
            return
        await self._page.wait_for_load_state(state, timeout=timeout * 1000)

    # ── Media / Scripts ──────────────────────────────────────────

    async def execute_script(self, script: str, *args: Any) -> Any:
        """Execute JavaScript with arguments in the page context."""
        return await self._page.evaluate(script, *args)

    async def evaluate(self, expression: str) -> Any:
        """Evaluate a JavaScript expression and return the result."""
        return await self._page.evaluate(expression)

    async def get_cookies(self, urls: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
        """Return the browser context's cookies (HttpOnly included).

        Args:
            urls: Restrict to cookies that would be sent to these URLs; ``None`` = all.

        Returns:
            Cookie dicts as returned by Playwright's ``BrowserContext.cookies()``.

        Raises:
            RuntimeError: The driver has not been started yet (``self._context`` is ``None``).
        """
        if self._context is None:
            raise RuntimeError("PlaywrightDriver.get_cookies() called before start()")
        return list(await self._context.cookies(list(urls) if urls else None))

    # ── Property ─────────────────────────────────────────────────

    @property
    def current_url(self) -> str:
        """The URL of the current page."""
        return self._page.url

    # ── Extended Capabilities (Playwright-exclusive) ─────────────

    async def intercept_requests(self, handler: Callable) -> None:
        """Register a request interception handler on all routes.

        Args:
            handler: Async callable receiving ``(route, request)``.
        """
        await self._page.route("**/*", handler)

    async def intercept_by_resource_type(self, resource_types: List[str], action: str = "abort") -> None:
        """Block or modify requests by resource type.

        Args:
            resource_types: Resource types to intercept (e.g.
                ``["image", "stylesheet", "font"]``).
            action: Action to take — ``"abort"`` (default) blocks the
                request.
        """

        async def _handler(route: Any, request: Any) -> None:
            if request.resource_type in resource_types:
                await route.abort()
            else:
                await route.continue_()

        await self._page.route("**/*", _handler)

    async def mock_route(self, url_pattern: str, handler: Callable) -> None:
        """Mock network requests matching *url_pattern*.

        Args:
            url_pattern: Glob pattern to match request URLs.
            handler: Async callable to handle matched requests.
        """
        await self._page.route(url_pattern, handler)

    async def record_har(self, path: str) -> None:
        """Log a note about HAR recording.

        HAR recording in Playwright is configured at context creation time
        via :attr:`PlaywrightConfig.record_har_path`.  This method exists
        for interface completeness.
        """
        self.logger.info(
            "HAR recording should be configured via PlaywrightConfig."
            "record_har_path before calling start(). Path requested: %s",
            path,
        )

    async def save_pdf(self, path: str) -> bytes:
        """Export the current page as a PDF (Chromium only).

        Args:
            path: File path for the PDF output.

        Returns:
            Raw PDF bytes.

        Raises:
            ValueError: If the browser type is not ``"chromium"``.
        """
        if self.config.browser_type != "chromium":
            raise ValueError(
                "PDF export requires browser_type='chromium'. " f"Current browser_type is '{self.config.browser_type}'."
            )
        return await self._page.pdf(path=path)

    async def start_tracing(
        self,
        name: str = "trace",
        screenshots: bool = True,
        snapshots: bool = True,
    ) -> None:
        """Start Playwright tracing.

        Trace files can be viewed with:
        ``npx playwright show-trace trace.zip``
        """
        await self._context.tracing.start(name=name, screenshots=screenshots, snapshots=snapshots)

    async def stop_tracing(self, path: str) -> None:
        """Stop tracing and save the trace archive to *path*."""
        await self._context.tracing.stop(path=path)

    async def save_storage_state(self, path: str) -> None:
        """Persist cookies and localStorage to a JSON file.

        The saved state can be reused by setting
        ``PlaywrightConfig(storage_state=path)`` on a subsequent run.

        Args:
            path: File path for the state JSON.
        """
        await self._context.storage_state(path=path)

    async def new_page(self) -> Any:
        """Open a new tab within the same browser context.

        The new page becomes the active page.

        Returns:
            The new Playwright ``Page`` object.
        """
        self._page = await self._context.new_page()
        return self._page

    async def get_network_responses(self) -> List[Dict[str, Any]]:
        """Return captured network responses.

        Returns:
            List of dicts with ``url``, ``status``, and ``body`` keys.
        """
        return list(self._responses)

    # ── Internal Helpers ─────────────────────────────────────────

    @property
    def _is_obscura(self) -> bool:
        """Whether this driver is connected to an Obscura endpoint over CDP."""
        return self.config.engine == "obscura"

    async def _poll_ready_state(self, state: str, timeout: int) -> None:
        """Poll ``document.readyState`` until it satisfies *state*.

        Evaluate errors are tolerated while a navigation swaps the document.

        Args:
            state: ``"load"`` or ``"domcontentloaded"``.
            timeout: Maximum wait time in seconds.

        Raises:
            TimeoutError: The page did not reach *state* within *timeout*.
        """
        accepted = _READY_STATES[state]
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        last: Optional[str] = None
        while True:
            try:
                last = await self._page.evaluate("document.readyState")
            except Exception as exc:  # document being replaced mid-navigation
                last = f"<error: {exc}>"
            if last in accepted:
                return
            if loop.time() >= deadline:
                raise TimeoutError(
                    f"Timeout {timeout}s waiting for load state {state!r} on Obscura "
                    f"(last document.readyState: {last!r})"
                )
            await asyncio.sleep(_READY_STATE_POLL_INTERVAL)

    async def _cdp_screenshot(self, full_page: bool) -> bytes:
        """Capture a PNG through a raw CDP session, bypassing Playwright's injected scripts.

        Args:
            full_page: Capture beyond the viewport.

        Returns:
            The PNG bytes.
        """
        session = await self._context.new_cdp_session(self._page)
        try:
            result = await session.send(
                "Page.captureScreenshot",
                {"format": "png", "captureBeyondViewport": full_page},
            )
        finally:
            try:
                await session.detach()
            except Exception as exc:  # detaching must never mask a successful capture
                self.logger.debug("CDP session detach failed: %s", exc)
        return base64.b64decode(result["data"])

    def _cdp_endpoint(self) -> str:
        """Resolve the Obscura CDP endpoint URL from the config.

        Returns:
            ``config.cdp_endpoint_url`` if set, otherwise
            ``http://127.0.0.1:{config.obscura_port}``.
        """
        return self.config.cdp_endpoint_url or (f"http://127.0.0.1:{self.config.obscura_port}")

    async def _start_obscura_cdp(self, browser_launcher: Any) -> None:
        """Connect to a supervised Obscura endpoint over CDP.

        Reuses the endpoint's default context/page when one already
        exists (the common case for a supervised Obscura process),
        falling back to creating a new context/page so every
        ``AbstractDriver`` method sees a valid ``self._page``. Only a
        newly-created context is recorded as owned
        (``self._owns_context``) — ``quit()`` must never close a reused
        context, which may belong to other clients of the supervised
        process.

        Args:
            browser_launcher: The Chromium ``BrowserType`` from the
                started Playwright instance.
        """
        endpoint = self._cdp_endpoint()
        self._browser = await browser_launcher.connect_over_cdp(endpoint)

        if self._browser.contexts:
            self._context = self._browser.contexts[0]
            self._owns_context = False
        else:
            context_kwargs = self._build_context_kwargs()
            context_kwargs.pop("storage_state", None)
            self._context = await self._browser.new_context(**context_kwargs)
            self._owns_context = True
        self._context.set_default_timeout(self.config.timeout * 1000)

        if self._context.pages:
            self._page = self._context.pages[0]
        else:
            self._page = await self._context.new_page()

    def _resolve_selector(self, selector: str) -> str:
        """Auto-detect and prefix XPath selectors for Playwright.

        Selectors starting with ``/`` or ``./`` are treated as XPath and
        prefixed with ``xpath=``.  All others are used as CSS selectors.

        Args:
            selector: Raw selector string.

        Returns:
            Playwright-compatible selector string.
        """
        if selector.startswith(("/", "./")):
            return f"xpath={selector}"
        return selector

    def _build_context_kwargs(self) -> Dict[str, Any]:
        """Build keyword arguments for ``browser.new_context()``."""
        kwargs: Dict[str, Any] = {}
        if self.config.viewport:
            kwargs["viewport"] = self.config.viewport
        if self.config.locale:
            kwargs["locale"] = self.config.locale
        if self.config.timezone:
            kwargs["timezone_id"] = self.config.timezone
        if self.config.geolocation:
            kwargs["geolocation"] = self.config.geolocation
        if self.config.permissions:
            kwargs["permissions"] = self.config.permissions
        if self.config.ignore_https_errors:
            kwargs["ignore_https_errors"] = True
        if self.config.extra_http_headers:
            kwargs["extra_http_headers"] = self.config.extra_http_headers
        if self.config.http_credentials:
            kwargs["http_credentials"] = self.config.http_credentials
        if self.config.record_video_dir:
            kwargs["record_video_dir"] = self.config.record_video_dir
        if self.config.record_har_path:
            kwargs["record_har_path"] = self.config.record_har_path
        if self.config.storage_state:
            kwargs["storage_state"] = self.config.storage_state
        if self.config.proxy:
            kwargs["proxy"] = self.config.proxy
        return kwargs
