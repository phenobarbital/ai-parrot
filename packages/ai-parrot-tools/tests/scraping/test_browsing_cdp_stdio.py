"""Deterministic local MCP stdio tests with independently owned Chromium.

The fixture owns a synthetic aiohttp service, a Chromium process with a temporary profile and a
separate observer connection. Each MCP server is a real ``parrot mcp-local browsing`` subprocess.
``PARROT_TEST_CHROMIUM`` selects the browser binary; without any usable binary the scenarios skip,
which leaves the gate pending rather than passed.
"""

import asyncio
import contextlib
import json
import os
import shutil
import signal
import sys
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

import pytest
import yaml
from aiohttp import WSMsgType, web
from mcp import ClientSession, McpError, StdioServerParameters, stdio_client

_TIMEOUT = 30.0
_SECRET = "SYNTHETIC-SECRET-6821"
_PHASE_ONE = {
    "list_tabs",
    "select_tab",
    "get_browser_status",
    "list_console_messages",
    "get_console_message",
    "list_network_requests",
    "get_network_request",
    "clear_browser_logs",
    "reload_tab",
}
_ADVANCED = {
    "export_har",
    "get_response_json",
    "list_websocket_frames",
    "start_request_interception",
    "stop_request_interception",
}
_PAGE_HTML = """<!doctype html><html><head><title>Checkout</title></head><body>
<button id="act" onclick="document.body.dataset.acted = '1'">Act</button>
<button id="popup" onclick="window.open('/popup')">Popup</button>
</body></html>"""


def _chromium_executable() -> str | None:
    """Return a Chromium binary usable for an isolated headless run, if one is installed."""
    configured = os.environ.get("PARROT_TEST_CHROMIUM")
    if configured:
        return configured
    cache = Path.home() / ".cache" / "ms-playwright"
    # The headless shell needs no AF_UNIX process singleton, so it also starts under strict sandboxes.
    for pattern in (
        "chromium_headless_shell-*/chrome-linux*/headless_shell",
        "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell",
        "chromium-*/chrome-linux*/chrome",
    ):
        found = sorted(cache.glob(pattern))
        if found:
            return str(found[-1])
    return shutil.which("chromium") or shutil.which("google-chrome")


async def _until(predicate: Callable[[], Awaitable[Any]], timeout: float = 10.0) -> Any:
    """Poll an observable condition until it is truthy or the bounded deadline passes."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        value = await predicate()
        if value:
            return value
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("Condition not observed before the deadline")
        await asyncio.sleep(0.05)


def _application(hits: Counter, other: dict[str, str]) -> web.Application:
    """Build the synthetic service with per-path request counters."""

    async def page(request: web.Request) -> web.Response:
        return web.Response(text=_PAGE_HTML, content_type="text/html")

    async def reply(request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def data(request: web.Request) -> web.Response:
        return web.json_response({"name": "ok", "password": _SECRET, "note": f"token={_SECRET}"})

    async def status(request: web.Request) -> web.Response:
        code = int(request.match_info["code"])
        return web.Response(status=code, text="synthetic", headers={"Access-Control-Allow-Origin": "*"})

    async def redirect(request: web.Request) -> web.Response:
        raise web.HTTPFound("/api/ok")

    async def drop(request: web.Request) -> web.Response:
        request.transport.close()
        return web.Response()

    async def foreign(request: web.Request) -> web.Response:
        return web.json_response({"foreign": True}, headers={"Access-Control-Allow-Origin": "*"})

    async def echo(request: web.Request) -> web.WebSocketResponse:
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        async for message in socket:
            if message.type == WSMsgType.TEXT:
                await socket.send_str(f"echo {message.data}")
            elif message.type == WSMsgType.BINARY:
                await socket.send_bytes(message.data)
        return socket

    @web.middleware
    async def count(request: web.Request, handler: Callable) -> web.StreamResponse:
        hits[request.path] += 1
        return await handler(request)

    app = web.Application(middlewares=[count])
    for path, handler in (
        ("/app", page),
        ("/popup", page),
        ("/api/ok", reply),
        ("/api/other", reply),
        ("/api/data", data),
        ("/status/{code}", status),
        ("/redirect", redirect),
        ("/drop", drop),
        ("/foreign", foreign),
        ("/echo", echo),
    ):
        app.router.add_get(path, handler)
    return app


async def _serve(app: web.Application, cleanups: list[Callable[[], Awaitable[Any]]]) -> str:
    """Start one loopback listener on an ephemeral port and register its release."""
    runner = web.AppRunner(app, shutdown_timeout=0.5)
    cleanups.append(runner.cleanup)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    return f"http://127.0.0.1:{runner.addresses[0][1]}"


async def _reap(process: asyncio.subprocess.Process) -> None:
    """Terminate only the process group this fixture created."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    await asyncio.wait_for(process.wait(), _TIMEOUT)


@asynccontextmanager
async def _local_browser(tmp_path: Path) -> AsyncIterator[dict[str, Any]]:
    """Own the synthetic service, Chromium and observer and unwind partial startup."""
    from playwright.async_api import async_playwright

    executable = _chromium_executable()
    if executable is None:
        pytest.skip("No Chromium binary is installed (set PARROT_TEST_CHROMIUM); the gate stays pending")

    cleanups: list[Callable[[], Awaitable[Any]]] = []
    try:
        hits: Counter = Counter()
        base = await _serve(_application(hits, {}), cleanups)
        other = await _serve(_application(hits, {}), cleanups)

        profile = tmp_path / "chromium-profile"
        profile.mkdir()
        cleanups.append(lambda: asyncio.to_thread(shutil.rmtree, profile, True))
        process = await asyncio.create_subprocess_exec(
            executable,
            "--headless=new",
            "--no-sandbox",
            "--no-first-run",
            "--disable-gpu",
            "--remote-debugging-port=0",
            "--blink-settings=preferredColorScheme=0",
            f"--user-data-dir={profile}",
            "about:blank",
            env={**os.environ, "HOME": str(profile)},
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        cleanups.append(lambda: _reap(process))
        port_file = profile / "DevToolsActivePort"

        async def debugging_port() -> str | None:
            if process.returncode is not None:
                raise AssertionError(f"Chromium exited during startup with code {process.returncode}")
            lines = port_file.read_text().splitlines() if port_file.exists() else []
            return lines[0] if len(lines) == 2 else None

        endpoint = f"http://127.0.0.1:{await _until(debugging_port, _TIMEOUT)}"

        playwright = await asyncio.wait_for(async_playwright().start(), _TIMEOUT)
        cleanups.append(playwright.stop)
        observer = await asyncio.wait_for(playwright.chromium.connect_over_cdp(endpoint, no_defaults=True), _TIMEOUT)
        cleanups.append(observer.close)
        context = observer.contexts[0]
        page_a = context.pages[0] if context.pages else await context.new_page()
        await page_a.goto(f"{base}/app")
        page_b = await context.new_page()
        await page_b.goto(f"{base}/app")

        yield {
            "base": base,
            "other": other,
            "endpoint": endpoint,
            "profile": profile,
            "process": process,
            "context": context,
            "a": page_a,
            "b": page_b,
            "hits": hits,
        }
    finally:
        for cleanup in reversed(cleanups):
            # Each release is isolated so one failure never strands the other owned resources.
            with contextlib.suppress(Exception):
                await asyncio.wait_for(cleanup(), _TIMEOUT)


def _write_config(directory: Path, browser: dict[str, Any], **settings: Any) -> Path:
    """Write one isolated toolkit configuration for an attach-mode server."""
    directory.mkdir()
    kwargs = {
        "driver_type": "playwright",
        "browser": "chrome",
        "connection_mode": "attach",
        "cdp_endpoint_url": browser["endpoint"],
        "catalog_dir": str(directory / "catalog"),
        "plans_dir": str(directory / "plans"),
        "allowed_origins": [browser["base"]],
        **settings,
    }
    section = {"class": "parrot_tools.browsing.toolkit.WebBrowsingToolkit", "kwargs": kwargs}
    config = directory / "toolkits.yaml"
    config.write_text(yaml.safe_dump({"toolkits": {"browsing": section}}), encoding="utf-8")
    return config


def _server_environment(home: Path) -> dict[str, str]:
    """Run the server from this checkout's sources, without the operator's HOME or CLI login."""
    import parrot
    import parrot_tools

    sources = [str(Path(module.__file__).parents[1]) for module in (parrot, parrot_tools)]
    inherited = [entry for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep) if entry]
    return {
        **os.environ,
        "HOME": str(home),
        "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")]),
        "PYTHONPATH": os.pathsep.join(dict.fromkeys([*sources, *inherited])),
    }


@asynccontextmanager
async def _client(config: Path) -> AsyncIterator[ClientSession]:
    """Initialize a fixture-only client and check discovery."""
    server = StdioServerParameters(
        command="parrot",
        args=["mcp-local", "browsing", "--config", str(config)],
        env=_server_environment(config.parent),
    )
    with (config.parent / "server.log").open("a", encoding="utf-8") as log:
        async with stdio_client(server, errlog=log) as streams, ClientSession(*streams) as client:
            await asyncio.wait_for(client.initialize(), _TIMEOUT * 2)
            listed = await asyncio.wait_for(client.list_tools(), _TIMEOUT)
            client.tools = {tool.name: tool for tool in listed.tools}
            client.replies = []
            assert _PHASE_ONE <= set(client.tools)
            assert not {"scrape", "crawl", "plan_create"} & set(client.tools)
            yield client


async def _call(client: ClientSession, tool: str, /, **arguments: Any) -> tuple[bool, str]:
    """Run one bounded ``tools/call`` and record the raw reply."""
    result = await asyncio.wait_for(client.call_tool(tool, arguments), _TIMEOUT)
    texts = [item.text for item in result.content if item.type == "text"]
    client.replies.extend(texts)
    # The first item is the reply; any later one is framework metadata, kept only for the secret scan.
    return bool(result.isError), texts[0] if texts else ""


async def _envelope(client: ClientSession, tool: str, /, **arguments: Any) -> dict[str, Any]:
    """Return the JSON reply of a call the framework accepted."""
    failed, text = await _call(client, tool, **arguments)
    assert not failed, f"{tool}: {text}"
    return json.loads(text)


async def _ok(client: ClientSession, tool: str, /, **arguments: Any) -> Any:
    """Return the result of a successful inspection envelope."""
    reply = await _envelope(client, tool, **arguments)
    assert reply["status"] == "ok", f"{tool}: {reply}"
    return reply["result"]


async def _code(client: ClientSession, tool: str, /, **arguments: Any) -> str:
    """Return the stable error code of a refused inspection call."""
    reply = await _envelope(client, tool, **arguments)
    assert reply["status"] == "error", f"{tool}: {reply}"
    return reply["error"]["code"]


async def _refused(client: ClientSession, tool: str, /, **arguments: Any) -> str:
    """Return the text of a call the MCP framework itself rejected."""
    failed, text = await _call(client, tool, **arguments)
    assert failed, f"{tool} was not refused: {text}"
    return text


async def _tab_of(client: ClientSession, page: Any) -> str:
    """Identify one of two identical pages by marking its title from the observer."""
    await page.evaluate("document.title = 'Marked'")
    try:
        tabs = (await _ok(client, "list_tabs", title="Marked"))["tabs"]
        assert len(tabs) == 1
        return tabs[0]["tab_id"]
    finally:
        await page.evaluate("document.title = 'Checkout'")


async def _console(client: ClientSession, capture_id: str, marker: str) -> list[dict[str, Any]]:
    """Wait until a marker reaches the capture, then return every retained console record."""

    async def seen() -> list[dict[str, Any]] | None:
        items = (await _ok(client, "list_console_messages", capture_id=capture_id, limit=100))["items"]
        return items if any(marker in item["message"] for item in items) else None

    return await _until(seen)


async def _requests(client: ClientSession, capture_id: str, suffix: str, state: str) -> dict[str, Any]:
    """Wait until one request with this URL suffix reaches the given state."""

    async def seen() -> dict[str, Any] | None:
        items = (await _ok(client, "list_network_requests", capture_id=capture_id, limit=100))["items"]
        return next((item for item in items if item["url"].endswith(suffix) and item["state"] == state), None)

    return await _until(seen)


async def _fetch(page: Any, url: str) -> int | str:
    """Fetch from the page and return the status, or ``failed`` on a transport error."""
    return await page.evaluate(
        "async url => { try { const r = await fetch(url, {cache: 'no-store'}); await r.text(); return r.status; }"
        " catch (error) { return 'failed'; } }",
        url,
    )


async def _preferences(page: Any) -> dict[str, Any]:
    """Read the media preferences, focus and size the attachment must not change."""
    return await page.evaluate(
        "() => ({dark: matchMedia('(prefers-color-scheme: dark)').matches,"
        " motion: matchMedia('(prefers-reduced-motion: reduce)').matches,"
        " focus: document.hasFocus(), visibility: document.visibilityState,"
        " width: innerWidth, height: innerHeight, title: document.title, url: location.href})"
    )


async def _settled_preferences(*pages: Any, quiet: float = 3.0) -> list[dict[str, Any]]:
    """Read preferences once they stop changing; installed headless Chrome drops page focus shortly after load."""
    loop = asyncio.get_running_loop()
    values, since = [], loop.time()

    async def held() -> list[dict[str, Any]] | None:
        nonlocal values, since
        current = [await _preferences(page) for page in pages]
        if current != values:
            values, since = current, loop.time()
        return values if loop.time() - since >= quiet else None

    return await _until(held, quiet + _TIMEOUT)


async def _assert_after_action(a: Any, b: Any, before: list[dict[str, Any]]) -> None:
    """Nothing changes after a confirmed click on B, except that B may regain the focus Chrome had dropped."""
    after_a, after_b = await _preferences(a), await _preferences(b)
    assert after_a == before[0]
    assert after_b == {**before[1], "focus": before[1]["focus"] or after_b["focus"]}


def _server_processes(config: Path) -> list[int]:
    """Return live processes that were launched with this fixture's configuration."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        with contextlib.suppress(OSError):
            if str(config).encode() in (entry / "cmdline").read_bytes():
                found.append(int(entry.name))
    return found


def _assert_no_secret(client: ClientSession, config: Path) -> None:
    """Keep the synthetic secret out of every reply and server log line."""
    assert not [reply for reply in client.replies if _SECRET in reply]
    assert _SECRET not in (config.parent / "server.log").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cdp_tab_isolation(tmp_path: Path) -> None:
    """Assert discovery, selection and event isolation with real same-URL pages."""
    async with _local_browser(tmp_path) as browser:
        a, b, base = browser["a"], browser["b"], browser["base"]
        before = await _settled_preferences(a, b)
        assert before[0]["dark"] is True
        config = _write_config(tmp_path / "client", browser)
        async with _client(config) as client:
            tabs = (await _ok(client, "list_tabs"))["tabs"]
            assert [(tab["url"], tab["title"]) for tab in tabs] == [(f"{base}/app", "Checkout")] * 2
            assert len({tab["tab_id"] for tab in tabs}) == 2
            tab_b = await _tab_of(client, b)
            selection = await _ok(client, "select_tab", tab_id=tab_b)
            capture_id = selection["capture_id"]
            assert [await _preferences(a), await _preferences(b)] == before

            for page, name in ((a, "a"), (b, "b")):
                await page.evaluate("name => console.error('marker-' + name)", name)
                await page.evaluate(
                    "name => setTimeout(() => { throw new Error('exception-' + name); }, 0)",
                    name,
                )
                assert await _fetch(page, f"/status/500?tab={name}&token={_SECRET}") == 500
                url, expected = ("/drop", "failed") if name == "b" else ("/api/other", 200)
                assert await _fetch(page, url) == expected
                await page.evaluate(
                    "name => { const c = new AbortController(); fetch('/api/ok?' + name, {signal: c.signal})"
                    ".catch(() => {}); c.abort(); }",
                    name,
                )

            items = await _console(client, capture_id, "exception-b")
            messages = " ".join(item["message"] for item in items)
            assert "marker-b" in messages
            assert "marker-a" not in messages and "exception-a" not in messages
            error = next(item for item in items if item["source"] == "pageerror")
            detail = await _ok(client, "get_console_message", capture_id=capture_id, message_id=error["id"])
            assert "exception-b" in detail["stack"]

            failed = await _requests(client, capture_id, "/status/500", "finished")
            assert failed["status"] == 500
            dropped = await _requests(client, capture_id, "/drop", "failed")
            assert dropped["failure"]
            assert (await _requests(client, capture_id, "/api/ok", "failed"))["failure"]
            listed = (await _ok(client, "list_network_requests", capture_id=capture_id, limit=100))["items"]
            assert not [item for item in listed if item["url"].endswith("/api/other")]
            assert len([item for item in listed if item["url"].endswith("/status/500")]) == 1
            transport = await _ok(client, "list_network_requests", capture_id=capture_id, failed_only=True)
            assert dropped["request_id"] in {item["request_id"] for item in transport["items"]}

            await _ok_catalog(client, base)
            await _refused(client, "run_site_action", site="fixture", action="press", capture_id=capture_id)
            assert await b.evaluate("document.body.dataset.acted || ''") == ""
            run = await _envelope(
                client, "run_site_action", site="fixture", action="press", capture_id=capture_id, confirm=True
            )
            assert run["success"] is True, run
            assert await b.evaluate("document.body.dataset.acted") == "1"
            assert await a.evaluate("document.body.dataset.acted || ''") == ""
            await _assert_after_action(a, b, before)
            _assert_no_secret(client, config)
        await _assert_after_action(a, b, before)


async def _ok_catalog(client: ClientSession, base: str) -> None:
    """Catalog one click action for the fixture site through the public tools."""
    await _envelope(client, "register_site", base_url=base, name="fixture")
    saved = await _envelope(
        client,
        "save_site_action",
        site="fixture",
        name="press",
        description="Press the fixture button",
        steps=[{"action": "click", "selector": "#act"}],
    )
    assert saved["saved"] is True


async def _exit_code_on_eof(config: Path) -> int:
    """Close a live server's stdin and return its own exit code, with no client-side kill."""
    process = await asyncio.create_subprocess_exec(
        str(Path(sys.executable).parent / "parrot"),
        "mcp-local",
        "browsing",
        "--config",
        str(config),
        env=_server_environment(config.parent),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        initialize = {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "eof-probe", "version": "1"},
        }
        for number, method, params in (
            (1, "initialize", initialize),
            (2, "tools/call", {"name": "list_tabs", "arguments": {}}),
        ):
            message = {"jsonrpc": "2.0", "id": number, "method": method, "params": params}
            process.stdin.write(json.dumps(message).encode() + b"\n")
            await process.stdin.drain()
            reply = json.loads(await asyncio.wait_for(process.stdout.readline(), _TIMEOUT * 2))
            assert reply["id"] == number and "result" in reply, reply
        process.stdin.close()
        return await asyncio.wait_for(process.wait(), _TIMEOUT)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()


@pytest.mark.asyncio
async def test_cdp_client_lifecycle(tmp_path: Path) -> None:
    """Assert EOF and explicit detach preserve browser ownership and release callbacks."""
    async with _local_browser(tmp_path) as browser:
        a, b, context = browser["a"], browser["b"], browser["context"]
        before = await _preferences(a)
        first_config = _write_config(tmp_path / "first", browser, allow_interception=True)
        second_config = _write_config(tmp_path / "second", browser)
        async with _client(first_config) as first:
            tab_b = await _tab_of(first, b)
            selection = await _ok(first, "select_tab", tab_id=tab_b)
            capture_id = selection["capture_id"]
            assert await _ok(first, "select_tab", tab_id=tab_b) == selection
            await b.evaluate("console.log('before-reload')")
            await _console(first, capture_id, "before-reload")

            await _refused(first, "reload_tab", capture_id=capture_id)
            reloaded = await _ok(first, "reload_tab", capture_id=capture_id, confirm=True)
            assert reloaded["capture_id"] == capture_id
            await b.wait_for_load_state("load")
            await b.evaluate("console.log('after-reload')")
            items = await _console(first, capture_id, "after-reload")
            assert {"before-reload", "after-reload"} <= {item["message"] for item in items}

            async with context.expect_page() as opened:
                await b.click("#popup")
            popup = await opened.value
            await popup.wait_for_load_state("load")
            await popup.evaluate("console.log('from-popup')")
            await b.evaluate("console.log('after-popup')")
            items = await _console(first, capture_id, "after-popup")
            assert "from-popup" not in {item["message"] for item in items}
            assert (await _ok(first, "get_browser_status"))["tab_id"] == tab_b
            await popup.close()

            page = await _ok(first, "list_console_messages", capture_id=capture_id, limit=1)
            async with _client(second_config) as second:
                other_tab = await _tab_of(second, b)
                other = await _ok(second, "select_tab", tab_id=other_tab)
                assert other["session_id"] != selection["session_id"]
                assert other_tab != tab_b and other["capture_id"] != capture_id
                assert await _code(second, "select_tab", tab_id=tab_b) == "unknown_tab"
                assert await _code(second, "list_console_messages", capture_id=capture_id) == "stale_capture"
                foreign = await _code(
                    second,
                    "list_console_messages",
                    capture_id=other["capture_id"],
                    cursor=page["next_cursor"],
                    limit=1,
                )
                assert foreign == "invalid_cursor"

            await _refused(first, "clear_browser_logs", capture_id=capture_id)
            cleared = await _ok(first, "clear_browser_logs", capture_id=capture_id, confirm=True)
            assert cleared["tab_id"] == tab_b and cleared["capture_id"] != capture_id
            assert await _code(first, "list_console_messages", capture_id=capture_id) == "stale_capture"
            assert (await _ok(first, "list_console_messages", capture_id=cleared["capture_id"]))["items"] == []

            closed = await _envelope(first, "close_browser")
            assert closed == {"closed": True, "recording_path": None}
            status = await _ok(first, "get_browser_status")
            assert status["connected"] is False and status["capture_id"] is None
            assert browser["process"].returncode is None
            assert [p for p in context.pages if not p.is_closed()] == [a, b]
            assert await _code(first, "select_tab", tab_id=tab_b) == "disconnected"

            fresh_tab = await _tab_of(first, b)
            assert fresh_tab != tab_b
            assert await _code(first, "select_tab", tab_id=tab_b) == "unknown_tab"
            again = await _ok(first, "select_tab", tab_id=fresh_tab)
            assert again["session_id"] != selection["session_id"]

            third = await context.new_page()
            await third.goto(f"{browser['base']}/app")
            third_tab = await _tab_of(first, third)
            closing = await _ok(first, "select_tab", tab_id=third_tab)
            await third.close()

            async def closed_tab() -> bool:
                reply = await _envelope(first, "list_console_messages", capture_id=closing["capture_id"])
                return reply.get("error", {}).get("code") == "tab_closed"

            await _until(closed_tab)
            assert await _code(first, "select_tab", tab_id=third_tab) == "tab_closed"

            # Leave a live capture and rule behind so that EOF alone has to release them.
            last = await _ok(first, "select_tab", tab_id=await _tab_of(first, b))
            await _ok(
                first,
                "start_request_interception",
                capture_id=last["capture_id"],
                path="/api/ok",
                ttl_seconds=60,
                confirm=True,
            )
            assert await _fetch(b, "/api/ok") == "failed"
            assert _server_processes(first_config)

        async def exited() -> bool:
            return not _server_processes(first_config) and not _server_processes(second_config)

        await _until(exited)
        assert browser["process"].returncode is None
        assert [p for p in context.pages if not p.is_closed()] == [a, b]
        assert await _fetch(b, "/api/ok") == 200
        assert await _preferences(a) == before

        assert await _exit_code_on_eof(second_config) == 0
        assert browser["process"].returncode is None
        assert [p for p in context.pages if not p.is_closed()] == [a, b]


@pytest.mark.asyncio
async def test_cdp_diagnostics(tmp_path: Path) -> None:
    """Prove advanced capabilities and denials against synthetic local data."""
    async with _local_browser(tmp_path) as browser:
        a, b, base, other, hits = (browser[key] for key in ("a", "b", "base", "other", "hits"))
        disabled = _write_config(tmp_path / "disabled", browser)
        async with _client(disabled) as client:
            # HAR export is gated by network capture, which the basic profile keeps on.
            assert _ADVANCED & set(client.tools) == {"export_har"}
            capture_id = (await _ok(client, "select_tab", tab_id=await _tab_of(client, b)))["capture_id"]
            for tool, arguments in (
                ("get_response_json", {"request_id": "r"}),
                ("start_request_interception", {"path": "/api/ok"}),
            ):
                with pytest.raises(McpError, match="Tool not found"):
                    await _call(client, tool, capture_id=capture_id, confirm=True, **arguments)
            assert await _fetch(b, "/api/ok") == 200

        config = _write_config(
            tmp_path / "enabled",
            browser,
            allow_json_bodies=True,
            capture_websockets=True,
            allow_interception=True,
        )
        async with _client(config) as client:
            assert _ADVANCED | {"get_page_metrics"} <= set(client.tools)
            for name in _ADVANCED - {"list_websocket_frames"}:
                assert "confirm" in client.tools[name].inputSchema["required"], name
            capture_id = (await _ok(client, "select_tab", tab_id=await _tab_of(client, b)))["capture_id"]

            assert await _fetch(b, f"/api/data?token={_SECRET}") == 200
            assert await _fetch(b, "/redirect") == 200
            for code in (401, 404, 500):
                assert await _fetch(b, f"/status/{code}") == code
                assert (await _requests(client, capture_id, f"/status/{code}", "finished"))["status"] == code
            assert await _fetch(b, f"{other}/foreign") == 200

            data = await _requests(client, capture_id, "/api/data", "finished")
            await _refused(client, "get_response_json", capture_id=capture_id, request_id=data["request_id"])
            body = await _ok(
                client, "get_response_json", capture_id=capture_id, request_id=data["request_id"], confirm=True
            )
            assert body["name"] == "ok"
            text = await _requests(client, capture_id, "/status/404", "finished")
            denied = {"capture_id": capture_id, "confirm": True}
            assert await _code(client, "get_response_json", request_id=text["request_id"], **denied) == (
                "body_unavailable"
            )
            foreign = await _requests(client, capture_id, "/foreign", "finished")
            assert await _code(client, "get_response_json", request_id=foreign["request_id"], **denied) == (
                "origin_denied"
            )
            assert hits["/api/data"] == 1 and hits["/foreign"] == 1

            hop = await _requests(client, capture_id, "/redirect", "finished")
            assert hop["status"] == 302 and hop["redirected_to"]

            await _refused(client, "export_har", capture_id=capture_id)
            har = await _ok(client, "export_har", capture_id=capture_id, confirm=True)
            assert har["log"]["version"] == "1.2"
            urls = [entry["request"]["url"] for entry in har["log"]["entries"]]
            assert f"{base}/api/data" in urls
            assert not [url for url in urls if "?" in url]
            assert _SECRET not in json.dumps(har)

            echoed = await b.evaluate(
                "message => new Promise(resolve => { const s = new WebSocket('ws://' + location.host + '/echo');"
                " s.onopen = () => s.send(message); s.onmessage = e => { s.close(); resolve(e.data); }; })",
                f"hello password={_SECRET}",
            )
            assert echoed == f"echo hello password={_SECRET}"

            async def both_directions() -> list[dict[str, Any]] | None:
                items = (await _ok(client, "list_websocket_frames", capture_id=capture_id))["items"]
                return items if {item["direction"] for item in items} == {"sent", "received"} else None

            frames = await _until(both_directions)
            assert all("hello" in frame["preview"] for frame in frames)

            metrics = await _ok(client, "get_page_metrics", capture_id=capture_id)
            assert metrics["metrics"]["JSHeapUsedSize"]["unit"] == "bytes"
            assert metrics["metrics"]["Nodes"]["value"] > 0
            assert isinstance(metrics["missing"], list)

            rule_arguments = {"capture_id": capture_id, "path": "/api/ok", "ttl_seconds": 60}
            await _refused(client, "start_request_interception", **rule_arguments)
            await _refused(client, "start_request_interception", confirm=False, **rule_arguments)
            assert await _fetch(b, "/api/ok") == 200
            rule = await _ok(client, "start_request_interception", confirm=True, **rule_arguments)
            assert await _code(client, "start_request_interception", confirm=True, **rule_arguments) == "route_busy"
            served = hits["/api/ok"]
            assert await _fetch(b, "/api/ok") == "failed"
            assert hits["/api/ok"] == served
            assert await _fetch(b, "/api/other") == 200
            assert await _fetch(a, "/api/ok") == 200
            assert (await _ok(client, "get_browser_status"))["active_rule"]["hits"] == 1
            stopped = await _ok(
                client, "stop_request_interception", capture_id=capture_id, rule_id=rule["rule_id"], confirm=True
            )
            assert stopped["stopped"] is True and stopped["hits"] == 1
            assert await _fetch(b, "/api/ok") == 200

            await _ok(
                client,
                "start_request_interception",
                capture_id=capture_id,
                path="/api/ok",
                ttl_seconds=2,
                confirm=True,
            )
            assert await _fetch(b, "/api/ok") == "failed"

            async def restored() -> bool:
                return await _fetch(b, "/api/ok") == 200

            await _until(restored)
            assert (await _ok(client, "get_browser_status"))["active_rule"] is None
            _assert_no_secret(client, config)


@pytest.mark.asyncio
async def test_cdp_dialogs_stay_with_user(tmp_path: Path) -> None:
    """Attaching must not answer a dialog the person at the browser has not answered yet."""
    async with _local_browser(tmp_path) as browser:
        b = browser["b"]
        opened: list[Any] = []
        # The observer stands for the user; its own listener keeps it from auto-answering.
        browser["context"].on("dialog", lambda dialog: opened.append(dialog))
        async with _client(_write_config(tmp_path / "client", browser)) as client:
            await _ok(client, "select_tab", tab_id=await _tab_of(client, b))
            await b.evaluate("setTimeout(() => { window.answer = confirm('Delete?'); }, 0)")

            async def shown() -> Any:
                return opened

            await _until(shown)
            await asyncio.sleep(1.0)
            await opened[0].accept()
            assert await b.evaluate("window.answer") is True
