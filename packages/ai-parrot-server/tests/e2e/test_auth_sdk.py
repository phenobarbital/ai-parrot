"""FEAT-1069 M7 (TASK-6723): real built auth SDK and native SPA, driven in an owned browser.

Two deterministic required E2E nodes (plan scenarios ``auth-sdk-local-and-embedded`` and
``auth-sdk-native-login``):

- ``test_auth_sdk_local_and_embedded`` loads the copyable ``examples/standalone_auth.html`` from
  ``file://`` and inside an ``iframe`` and runs the built ``parrot-auth.js`` through C1
  (password + MFA), C2 generic device pairing approved on the admin Login page, simulated Microsoft
  Azure and AD FS pairings (a denial and a cancel), AgentTalk, policy denial and sign-out.
- ``test_auth_sdk_native_login`` drives the built admin SPA ``/login`` through C1 password + MFA,
  safe ``next`` redirects, native device pairing with an approval tab, userinfo, access policy and
  server-side logout.

The browser is a Chromium that this test launches itself (a private, per-scenario profile). Every
page request is routed: the public origin ``http://localhost:5000`` is forwarded to the in-process
contract fixture, which serves the real routes mounted by ``setup_auth_sdk`` and ``setup_admin_ui``
and the few contract endpoints the SDK and SPA call. Any other network request is aborted and
recorded, and the scenarios assert that none happened. No real identity provider, LLM or external
network is contacted.

Missing prerequisites (Playwright, a Chromium build, the SDK bundle or the SPA shell) raise a typed
:class:`~parrot.e2e.errors.E2EPrerequisiteError` (BLOCKED). The scenarios are opt-in: they only skip
when ``PARROT_TEST_E2E`` is not ``1``, and a skip is never reported as a pass.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import html
import os
import secrets
import time
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock
from urllib.parse import quote

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from parrot.e2e.errors import E2EPrerequisiteError
from parrot.server.ui import serving
from parrot.server.ui.serving import setup_admin_ui, setup_auth_sdk

_REPO_ROOT = Path(__file__).resolve().parents[4]
_EXAMPLE = _REPO_ROOT / "examples" / "standalone_auth.html"
_DIST = _REPO_ROOT / "packages" / "ai-parrot-server" / "src" / "parrot" / "server" / "ui" / "dist"
_BUNDLE = _DIST / "parrot-auth.js"
_SPA_INDEX = _DIST / "index.html"
_BUILD_HINT = "build the admin SPA and the SDK bundle in packages/ai-parrot-server/ui (vite build, then vite build --config vite.auth.config.ts)"

# Public origin the example and the SPA are configured with. A loopback origin, so the SDK accepts it
# without TLS. The browser never reaches it: routing forwards it to the contract fixture.
_PUBLIC_ORIGIN = "http://localhost:5000"
_CORS_ORIGINS = frozenset({"null", _PUBLIC_ORIGIN})
_NAVIGATION_TIMEOUT_MS = 20_000
_ACTION_TIMEOUT_MS = 15_000

_USER = "e2e-user"
_PASSWORD = "e2e-password"
_TOTP_CODE = "246810"
_APPROVER = "e2e-approver"
_APPROVER_PASSWORD = "e2e-approver-password"
_AGENT = "e2e-agent"
_RESTRICTED_AGENT = "restricted-agent"
_DEVICE_CLIENT_ID = "parrot-standalone-e2e"
_NATIVE_CLIENT_ID = "parrot-native-e2e"
_USER_CODE_ALPHABET = "BCDFGHJKLMNPQRSTVWXZ23456789"
_SDK_ENV = {
    "PARROT_AUTH_DEVICE_CLIENT_ID": _DEVICE_CLIENT_ID,
    "PARROT_AUTH_DEVICE_SCOPE": "read",
    "PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID": _NATIVE_CLIENT_ID,
    "PARROT_AUTH_NATIVE_DEVICE_SCOPE": "read",
    "PARROT_AUTH_LOGIN_BASE": "",
    "OAUTH_UPSTREAM_IDP_BACKENDS": "azure,adfs",
}
_HOST_PAGE = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Embedding host</title></head><body>'
    "<h1>Embedding host</h1>"
    '<iframe id="assistant" title="AI-Parrot assistant" src="/examples/standalone_auth.html"></iframe>'
    "<script>window.__parentMessages = [];"
    "window.addEventListener('message', function (event) {"
    "window.__parentMessages.push(typeof event.data === 'string' ? event.data : JSON.stringify(event.data));"
    "});</script></body></html>"
)

# The example ships with a placeholder agent name; the scenarios point it at the fixture's agent. Exactly one
# line is rewritten, and the scenarios fail if the shipped line changes, so the example itself is what runs.
_EXAMPLE_AGENT_LINE = 'agent: "your-agent-name"'
_FIXTURE_AGENT_LINE = 'agent: "e2e-agent"'


def _example_source() -> str:
    """Return the shipped example with only its agent placeholder pointed at the fixture agent.

    Returns:
        The example document text.

    Raises:
        AssertionError: When the shipped example no longer carries the placeholder line exactly once.
    """
    source = _EXAMPLE.read_text(encoding="utf-8")
    assert source.count(_EXAMPLE_AGENT_LINE) == 1, "examples/standalone_auth.html changed its agent placeholder"
    return source.replace(_EXAMPLE_AGENT_LINE, _FIXTURE_AGENT_LINE)


@contextlib.asynccontextmanager
async def _example_copy() -> AsyncIterator[Path]:
    """Write the example (agent pointed at the fixture) to a private temporary directory for ``file://``.

    Yields:
        The path of the copied example file.
    """
    with tempfile.TemporaryDirectory(prefix="auth-sdk-example-") as directory:
        target = Path(directory) / "standalone_auth.html"
        target.write_text(_example_source(), encoding="utf-8")
        yield target


# ---------------------------------------------------------------------------
# Prerequisites: typed BLOCKED, never a silent skip
# ---------------------------------------------------------------------------


def _require_build() -> None:
    """Raise BLOCKED unless the real SDK bundle and the SPA shell are built.

    Raises:
        E2EPrerequisiteError: When either build output is missing.
    """
    if not _BUNDLE.is_file():
        raise E2EPrerequisiteError(
            f"auth SDK bundle missing at {_BUNDLE}; {_BUILD_HINT}", reason_code="sdk_bundle_missing"
        )
    if not _SPA_INDEX.is_file():
        raise E2EPrerequisiteError(
            f"admin SPA shell missing at {_SPA_INDEX}; {_BUILD_HINT}", reason_code="spa_build_missing"
        )


def _require_playwright() -> Any:
    """Import Playwright's async API or raise BLOCKED.

    Returns:
        The imported ``playwright.async_api`` module.

    Raises:
        E2EPrerequisiteError: When Playwright is not installed.
    """
    try:
        import playwright.async_api as async_api
    except ImportError as exc:  # pragma: no cover - only on a broken environment
        raise E2EPrerequisiteError(f"'playwright' is not installed: {exc}", reason_code="playwright_missing") from exc
    return async_api


@contextlib.asynccontextmanager
async def _owned_browser(async_api: Any) -> AsyncIterator[Any]:
    """Launch one owned headless Chromium for a scenario and close it on exit.

    Args:
        async_api: The imported ``playwright.async_api`` module.

    Yields:
        The launched browser.

    Raises:
        E2EPrerequisiteError: When the Chromium build for this Playwright is not installed.
    """
    cache = Path.home() / ".cache" / "ms-playwright"
    if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ and cache.is_dir():
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(cache)
    async with async_api.async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--no-zygote", "--disable-gpu", "--disable-dev-shm-usage"],
            )
        except async_api.Error as exc:
            if "Executable doesn't exist" in str(exc):
                raise E2EPrerequisiteError(
                    "Playwright Chromium is not installed for this environment; the owned browser is blocked",
                    reason_code="browser_missing",
                ) from exc
            raise
        try:
            yield browser
        finally:
            await browser.close()


# ---------------------------------------------------------------------------
# Owned HTTP contract fixture
# ---------------------------------------------------------------------------


def _json(status: int, body: dict[str, Any]) -> web.Response:
    """Build a JSON response that is never cached.

    Args:
        status: HTTP status code.
        body: JSON-serializable payload.

    Returns:
        The response.
    """
    return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})


def _page(title: str, body: str) -> web.Response:
    """Build one fixed HTML page for the simulated approval pages.

    Args:
        title: Page title (escaped).
        body: Inner HTML assembled from escaped values only.

    Returns:
        The response.
    """
    document = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title></head><body>{body}</body></html>"
    )
    return web.Response(text=document, content_type="text/html", headers={"Cache-Control": "no-store"})


def _s256(verifier: str) -> str:
    """Return the RFC 7636 S256 challenge of a PKCE verifier.

    Args:
        verifier: The code verifier.

    Returns:
        The unpadded base64url SHA-256 digest.
    """
    digest = hashlib.sha256(verifier.encode("ascii", errors="replace")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


class _Device:
    """One device-authorization record: its codes, PKCE challenge and approval state."""

    def __init__(self, device_code: str, user_code: str, client_id: str, scope: str, challenge: str) -> None:
        """Store the pairing with a fixed 600 s lifetime.

        Args:
            device_code: Opaque code the SDK or SPA polls with.
            user_code: Short code shown to the user and compared on the approval page.
            client_id: Public client that started the pairing.
            scope: Requested scope.
            challenge: PKCE S256 challenge.
        """
        self.device_code = device_code
        self.user_code = user_code
        self.client_id = client_id
        self.scope = scope
        self.challenge = challenge
        self.expires_at = time.time() + 600
        self.status = "pending"
        self.consumed = False


class _AuthFixture:
    """Deterministic contract fixture: the real SDK/SPA routes plus fake identity and AgentTalk endpoints.

    The fixture records the path and query of every request (never bodies), so scenarios can assert that no
    issued token reaches a URL. It also records AgentTalk calls and the principal they used.
    """

    def __init__(self) -> None:
        """Create an empty fixture; :func:`_serving` starts it."""
        self.base_url = ""
        self.paths: list[str] = []
        self.issued: set[str] = set()
        self.tokens: dict[str, dict[str, Any]] = {}
        self.refresh_tokens: dict[str, dict[str, Any]] = {}
        self.challenges: dict[str, dict[str, Any]] = {}
        self.devices: dict[str, _Device] = {}
        self.devices_by_user_code: dict[str, _Device] = {}
        self.agent_calls: list[dict[str, Any]] = []
        self.logouts: list[str] = []
        self.userinfo_calls: list[str] = []
        self.blocked_urls: list[str] = []

    def app(self) -> web.Application:
        """Build the application: the real SDK and SPA routes plus the contract fixture routes.

        Returns:
            The configured aiohttp application.
        """
        app = web.Application(middlewares=[self._cors, self._record])
        # The navigator-auth capability surface the SDK config route reads: BasicAuth, upstream IdPs, device route.
        app["auth"] = SimpleNamespace(backends={"BasicAuth": object(), "AzureAuth": object(), "ADFSAuth": object()})
        app.router.add_post(
            "/oauth2/device_authorization", self._device_authorization, name="nav_oauth2_device_authorization"
        )
        setup_auth_sdk(app)
        setup_admin_ui(app)
        app.router.add_post("/api/v1/login", self._login)
        app.router.add_post("/auth/mfa/verify", self._mfa_verify)
        app.router.add_post("/auth/mfa/challenge", self._mfa_challenge)
        app.router.add_get("/api/v1/logout", self._logout)
        app.router.add_get("/oauth2/device", self._device_page)
        app.router.add_get("/oauth2/login", self._upstream_page)
        app.router.add_post("/oauth2/device/approve", self._approve)
        app.router.add_post("/oauth2/token", self._token)
        app.router.add_get("/oauth2/userinfo", self._userinfo)
        app.router.add_post("/oauth2/revoke", self._revoke)
        app.router.add_post("/api/v1/agents/chat/{agent}", self._agent_talk)
        app.router.add_get("/host/embed.html", self._host_page)
        app.router.add_get("/examples/standalone_auth.html", self._example)
        return app

    @web.middleware
    async def _record(
        self, request: web.Request, handler: Callable[..., Awaitable[web.StreamResponse]]
    ) -> web.StreamResponse:
        """Record the path and query of each request; bodies are never recorded."""
        self.paths.append(request.path_qs)
        return await handler(request)

    @web.middleware
    async def _cors(
        self, request: web.Request, handler: Callable[..., Awaitable[web.StreamResponse]]
    ) -> web.StreamResponse:
        """Allow only the example's file origin and the public origin, without cookies.

        Args:
            request: The incoming request.
            handler: The next handler.

        Returns:
            The response; CORS headers are added only for allow-listed origins.
        """
        origin = request.headers.get("Origin")
        allowed = origin in _CORS_ORIGINS
        response: web.StreamResponse
        if request.method == "OPTIONS" and allowed:
            response = web.Response(status=204)
        else:
            try:
                response = await handler(request)
            except web.HTTPException as exc:
                response = exc
        if allowed and origin is not None:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Methods"] = "GET, HEAD, POST, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, Accept"
            response.headers["Vary"] = "Origin"
        return response

    async def wait_for(self, predicate: Callable[[], bool], *, timeout: float = 15.0) -> None:
        """Poll a fixture-state predicate until it holds.

        Args:
            predicate: Condition over the fixture state.
            timeout: Seconds before giving up.

        Raises:
            AssertionError: When the condition does not hold in time.
        """
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() > deadline:
                raise AssertionError("fixture condition not reached in time")
            await asyncio.sleep(0.05)

    def count(self, path: str) -> int:
        """Number of received requests whose path and query equal ``path``."""
        return sum(1 for item in self.paths if item == path)

    def _mint(self, user: str, client_id: str, scope: str, expires_in: int = 3600) -> dict[str, Any]:
        """Issue an access and refresh token bound to one principal.

        Args:
            user: Subject of the grant.
            client_id: Client the grant was issued to.
            scope: Granted scope.
            expires_in: Lifetime in seconds.

        Returns:
            The token endpoint body.
        """
        access = f"at-{secrets.token_urlsafe(24)}"
        refresh = f"rt-{secrets.token_urlsafe(24)}"
        principal = {"sub": user, "client_id": client_id, "scope": scope, "revoked": False}
        self.tokens[access] = principal
        self.refresh_tokens[refresh] = principal
        self.issued.update({access, refresh})
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": expires_in,
            "refresh_token": refresh,
            "scope": scope,
        }

    def _principal(self, request: web.Request) -> dict[str, Any] | None:
        """Return the live principal of the request's bearer token, or ``None``."""
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        principal = self.tokens.get(header[len("Bearer ") :])
        return None if principal is None or principal["revoked"] else principal

    def _new_user_code(self) -> str:
        """Return an unused user code in the ``XXXX-XXXX`` format the SDK and SPA accept."""
        while True:
            code = "-".join("".join(secrets.choice(_USER_CODE_ALPHABET) for _ in range(4)) for _ in range(2))
            if code not in self.devices_by_user_code:
                return code

    def _pending_device(self, user_code: str) -> _Device | None:
        """Return the device for a user code while it is live and not yet consumed."""
        device = self.devices_by_user_code.get(user_code)
        if device is None or device.consumed or device.expires_at < time.time():
            return None
        return device

    # -- BasicAuth, MFA and logout -----------------------------------------

    async def _login(self, request: web.Request) -> web.Response:
        """BasicAuth: the test user gets an MFA challenge, the approver signs in directly."""
        if request.headers.get("X-Auth-Method") != "BasicAuth":
            return _json(400, {"code": "invalid_request"})
        body = await request.json()
        username = str(body.get("username", ""))
        password = str(body.get("password", ""))
        if username == _USER and password == _PASSWORD:
            challenge = secrets.token_urlsafe(18)
            self.challenges[challenge] = {"user": username, "attempts": 3, "expires_at": time.time() + 300}
            return _json(
                401,
                {
                    "mfa_required": True,
                    "challenge": challenge,
                    "expires_in": 300,
                    "providers": ["totp"],
                    "preferred": "totp",
                },
            )
        if username == _APPROVER and password == _APPROVER_PASSWORD:
            return _json(200, self._session(username))
        return _json(401, {"code": "invalid_credentials"})

    def _session(self, user: str) -> dict[str, Any]:
        """BasicAuth session reply: the access token under ``token`` plus its relative lifetime.

        Args:
            user: The signed-in account.

        Returns:
            The session body the SDK and SPA read.
        """
        minted = self._mint(user, "basicauth", "read")
        return {"token": minted["access_token"], "expires_in": minted["expires_in"], "username": user}

    async def _mfa_verify(self, request: web.Request) -> web.Response:
        """Check the one-time code of a live challenge; three wrong codes end the challenge."""
        body = await request.json()
        challenge_id = str(body.get("challenge", ""))
        challenge = self.challenges.get(challenge_id)
        if challenge is None or challenge["expires_at"] < time.time():
            return _json(401, {"code": "invalid_challenge"})
        if body.get("provider") != "totp":
            return _json(400, {"code": "invalid_request"})
        if body.get("code") == _TOTP_CODE:
            del self.challenges[challenge_id]
            return _json(200, self._session(challenge["user"]))
        challenge["attempts"] -= 1
        left = max(challenge["attempts"], 0)
        if left == 0:
            del self.challenges[challenge_id]
        return _json(401, {"code": "invalid_code", "attempts_remaining": left})

    async def _mfa_challenge(self, request: web.Request) -> web.Response:
        """Resend is accepted only for a live challenge."""
        body = await request.json()
        challenge = self.challenges.get(str(body.get("challenge", "")))
        if challenge is None or challenge["expires_at"] < time.time():
            return _json(401, {"code": "invalid_challenge"})
        return _json(200, {})

    async def _logout(self, request: web.Request) -> web.Response:
        """Revoke the bearer's access token: the server-side logout."""
        principal = self._principal(request)
        if principal is None:
            return _json(401, {"code": "unauthorized"})
        principal["revoked"] = True
        self.logouts.append(principal["sub"])
        return _json(200, {"ok": True})

    # -- AgentTalk ----------------------------------------------------------

    async def _agent_talk(self, request: web.Request) -> web.Response:
        """AgentTalk: a live bearer is required; the restricted agent is refused by policy."""
        agent = request.match_info["agent"]
        principal = self._principal(request)
        body = await request.json()
        query = body.get("query")
        self.agent_calls.append(
            {"agent": agent, "authorized": principal is not None, "client": principal and principal["client_id"]}
        )
        if principal is None:
            return _json(401, {"code": "unauthorized"})
        if not isinstance(query, str) or not query.strip():
            return _json(400, {"code": "invalid_request"})
        if agent == _RESTRICTED_AGENT:
            return _json(403, {"code": "agent_forbidden"})
        if agent != _AGENT:
            return _json(404, {"code": "agent_not_found"})
        if body.get("stream"):
            # Buffered on purpose: the test's request proxy delivers a response in one piece.
            return web.Response(body=f"echo:\n{query}\n".encode(), content_type="application/x-ndjson")
        return _json(200, {"output": f"echo:{query}", "agent": agent})

    # -- OAuth2 device grant and simulated upstream identity ----------------

    async def _device_authorization(self, request: web.Request) -> web.Response:
        """Start an RFC 8628 pairing for one of the two public device clients (S256 PKCE required)."""
        form = await request.post()
        client_id = str(form.get("client_id", ""))
        challenge = str(form.get("code_challenge", ""))
        if client_id not in {_DEVICE_CLIENT_ID, _NATIVE_CLIENT_ID}:
            return _json(400, {"error": "invalid_client"})
        if form.get("code_challenge_method") != "S256" or not challenge:
            return _json(400, {"error": "invalid_request"})
        user_code = self._new_user_code()
        device = _Device(secrets.token_urlsafe(24), user_code, client_id, str(form.get("scope", "read")), challenge)
        self.devices[device.device_code] = device
        self.devices_by_user_code[user_code] = device
        return _json(
            200,
            {
                "device_code": device.device_code,
                "user_code": user_code,
                "verification_uri": f"{_PUBLIC_ORIGIN}/login",
                "verification_uri_complete": f"{_PUBLIC_ORIGIN}/login?user_code={user_code}",
                "expires_in": 600,
                "interval": 1,
            },
        )

    async def _device_page(self, request: web.Request) -> web.Response:
        """Consent page the approval tab reaches after a local sign-in (generic device pairing)."""
        code = request.query.get("user_code", "")
        if self._pending_device(code) is None:
            return _page("Code not found", "<h1>Code not found</h1><p>This code is not waiting for approval.</p>")
        return _page(
            "Approve device sign-in",
            "<h1>Approve device sign-in</h1>"
            f'<p>Code: <span id="device-code">{html.escape(code)}</span></p>'
            '<form method="post" action="/oauth2/device/approve">'
            f'<input type="hidden" name="user_code" value="{html.escape(code)}">'
            '<button type="submit" name="decision" value="approve">Approve</button>'
            '<button type="submit" name="decision" value="deny">Deny</button></form>',
        )

    async def _upstream_page(self, request: web.Request) -> web.Response:
        """Simulated Microsoft Azure or AD FS identity page for a pairing (contract level, no real IdP)."""
        provider = request.query.get("provider", "")
        code = request.query.get("device_user_code", "")
        if provider not in {"azure", "adfs"} or self._pending_device(code) is None:
            return _page(
                "Sign-in unavailable", "<h1>Sign-in unavailable</h1><p>This code is not waiting for approval.</p>"
            )
        label = "Microsoft Azure" if provider == "azure" else "AD FS"
        return _page(
            f"Simulated {label} sign-in",
            f"<h1>Simulated {html.escape(label)} sign-in</h1>"
            f'<p>Code: <span id="device-code">{html.escape(code)}</span></p>'
            '<form method="post" action="/oauth2/device/approve">'
            f'<input type="hidden" name="user_code" value="{html.escape(code)}">'
            f'<input type="hidden" name="provider" value="{html.escape(provider)}">'
            '<button type="submit" name="decision" value="approve">Approve</button>'
            '<button type="submit" name="decision" value="deny">Deny</button></form>',
        )

    async def _approve(self, request: web.Request) -> web.Response:
        """Record the consent decision for one pending pairing."""
        form = await request.post()
        device = self._pending_device(str(form.get("user_code", "")))
        if device is None:
            return _page("Code not found", "<h1>Code not found</h1>")
        if form.get("decision") == "approve":
            device.status = "approved"
            return _page("Device approved", "<h1>Device approved</h1><p>You can return to your device.</p>")
        device.status = "denied"
        return _page("Device denied", "<h1>Device denied</h1><p>The sign-in was refused.</p>")

    async def _token(self, request: web.Request) -> web.Response:
        """Token endpoint: the device-code grant with PKCE, and refresh-token rotation."""
        form = await request.post()
        grant = form.get("grant_type")
        if grant == "urn:ietf:params:oauth:grant-type:device_code":
            device = self.devices.get(str(form.get("device_code", "")))
            if device is None or device.client_id != form.get("client_id") or device.consumed:
                return _json(400, {"error": "invalid_grant"})
            if _s256(str(form.get("code_verifier", ""))) != device.challenge:
                return _json(400, {"error": "invalid_grant"})
            if device.expires_at < time.time():
                return _json(400, {"error": "expired_token"})
            if device.status == "denied":
                return _json(400, {"error": "access_denied"})
            if device.status != "approved":
                return _json(400, {"error": "authorization_pending"})
            device.consumed = True
            return _json(200, self._mint(_USER, device.client_id, device.scope))
        if grant == "refresh_token":
            principal = self.refresh_tokens.pop(str(form.get("refresh_token", "")), None)
            if principal is None or principal["revoked"]:
                return _json(400, {"error": "invalid_grant"})
            return _json(200, self._mint(principal["sub"], principal["client_id"], principal["scope"]))
        return _json(400, {"error": "unsupported_grant_type"})

    async def _userinfo(self, request: web.Request) -> web.Response:
        """Userinfo for a live bearer: display claims only."""
        principal = self._principal(request)
        if principal is None:
            return _json(401, {"error": "invalid_token"})
        self.userinfo_calls.append(principal["sub"])
        return _json(200, {"sub": principal["sub"], "preferred_username": principal["sub"], "name": "E2E user"})

    async def _revoke(self, request: web.Request) -> web.Response:
        """RFC 7009 revocation: always 200, so it is no oracle for token validity."""
        form = await request.post()
        token = str(form.get("token", ""))
        for store in (self.tokens, self.refresh_tokens):
            principal = store.get(token)
            if principal is not None:
                principal["revoked"] = True
        return web.Response(status=200)

    # -- pages --------------------------------------------------------------

    async def _host_page(self, request: web.Request) -> web.Response:
        """Embedding host page: a same-origin iframe of the shipped example that records parent messages."""
        return web.Response(text=_HOST_PAGE, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def _example(self, request: web.Request) -> web.Response:
        """The copyable example for the iframe scenario (its agent placeholder is the only rewritten line)."""
        return web.Response(text=_example_source(), content_type="text/html", headers={"Cache-Control": "no-store"})


@contextlib.asynccontextmanager
async def _serving() -> AsyncIterator[_AuthFixture]:
    """Start the contract fixture on a loopback port with the SDK capability environment.

    Yields:
        The started fixture; its ``base_url`` is the loopback origin requests are forwarded to.
    """
    fixture = _AuthFixture()
    # navconfig checks its loaded .env mapping before the process environment.
    with mock.patch.dict(serving.config._mapping_, _SDK_ENV), mock.patch.dict(os.environ, _SDK_ENV):
        server = TestServer(fixture.app(), host="127.0.0.1", port=0)
        await server.start_server()
        try:
            fixture.base_url = f"http://127.0.0.1:{server.port}"
            yield fixture
        finally:
            await server.close()


async def _route_context(context: Any, fixture: _AuthFixture) -> None:
    """Forward the public origin to the fixture; abort and record every other non-local request.

    Args:
        context: The Playwright browser context.
        fixture: The started fixture.
    """

    async def _handler(route: Any) -> None:
        url = route.request.url
        if url == _PUBLIC_ORIGIN or url.startswith(_PUBLIC_ORIGIN + "/"):
            # The page keeps its public origin; the request is replayed against the fixture and fulfilled.
            upstream = await route.fetch(url=fixture.base_url + url[len(_PUBLIC_ORIGIN) :])
            await route.fulfill(response=upstream)
        elif url.startswith(("file:", "about:", "data:", "blob:")):
            await route.continue_()
        else:
            fixture.blocked_urls.append(url)
            await route.abort()

    await context.route("**/*", _handler)


def _track(page: Any) -> dict[str, list[str]]:
    """Collect uncaught page errors of a page.

    Args:
        page: The Playwright page.

    Returns:
        A dict whose ``errors`` list fills with uncaught exception messages.
    """
    seen: dict[str, list[str]] = {"errors": []}
    page.on("pageerror", lambda error: seen["errors"].append(str(error)))
    return seen


async def _settle(page: Any, milliseconds: int = 300) -> None:
    """Pause briefly so the SDK can render its next panel state after a fixture reply.

    Args:
        page: The page to pause on.
        milliseconds: Length of the pause.
    """
    await page.wait_for_timeout(milliseconds)


async def _sign_in_password(page: Any, fixture: _AuthFixture, *, logins: int) -> None:
    """Complete the standalone panel's password and MFA steps by keyboard (its shadow root is closed).

    Args:
        page: The page that hosts the panel.
        fixture: The contract fixture, used to wait for the BasicAuth reply.
        logins: Total number of BasicAuth requests the fixture must have received after this step.
    """
    await page.keyboard.press("Enter")  # the chooser focuses its first method: user name and password
    await _settle(page)
    await page.keyboard.type(_USER)
    await page.keyboard.press("Tab")
    await page.keyboard.type(_PASSWORD)
    await page.keyboard.press("Enter")
    await fixture.wait_for(lambda: fixture.count("/api/v1/login") >= logins)
    await _settle(page)
    await page.keyboard.type(_TOTP_CODE)
    await page.keyboard.press("Enter")


async def _choose_method(page: Any, index: int) -> None:
    """Pick a method in the standalone chooser, whose focus starts on its first (server-ordered) method.

    Args:
        page: The page that hosts the panel.
        index: Zero-based position of the method: basic, device, azure, adfs.
    """
    for _ in range(index):
        await page.keyboard.press("Tab")
    await page.keyboard.press("Enter")
    await _settle(page)


def _assert_no_token_leak(fixture: _AuthFixture, urls: list[str]) -> None:
    """Assert no issued token appears in a recorded request path or in a page URL.

    Args:
        fixture: The contract fixture with its recorded requests.
        urls: Page URLs involved in the scenario.
    """
    for token in fixture.issued:
        assert all(token not in path for path in fixture.paths), "an issued token reached a request URL"
        assert all(token not in url for url in urls), "an issued token reached a page URL"


# ---------------------------------------------------------------------------
# Scenario 1: standalone (file://) and embedded (iframe) SDK
# ---------------------------------------------------------------------------


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_auth_sdk_local_and_embedded() -> None:
    """Real built SDK in file:// and in an iframe: C1 MFA, C2 generic, Azure and ADFS pairing, AgentTalk and denial."""
    _require_build()
    async_api = _require_playwright()
    expect = async_api.expect

    async with _serving() as fixture, _owned_browser(async_api) as browser, _example_copy() as example:
        context = await browser.new_context()
        context.set_default_timeout(_ACTION_TIMEOUT_MS)
        await _route_context(context, fixture)
        try:
            # file:// page: C1 password and MFA, then AgentTalk.
            page = await context.new_page()
            errors = _track(page)
            await page.goto(example.as_uri(), wait_until="load", timeout=_NAVIGATION_TIMEOUT_MS)
            await page.bring_to_front()
            await page.fill("#question", "What is due?")
            await page.click("#send")
            await fixture.wait_for(lambda: fixture.count("/sdk/auth/v1/config.json") == 1)
            await _settle(page)
            await _sign_in_password(page, fixture, logins=1)
            await expect(page.locator("#result")).to_contain_text("echo:What is due?")
            assert fixture.agent_calls[-1]["authorized"] is True
            assert errors["errors"] == [], errors["errors"]

            # Policy denial while signed in: the restricted agent answers 403 and the SDK reports only the safe code.
            denied = await page.evaluate("""async () => {
                try { await window.ParrotAuth.agent("Forbidden?", {}, { agent: "restricted-agent" }); return "ok"; }
                catch (error) { return [error.code, error.status]; }
            }""")
            assert denied == ["agent_forbidden", 403], denied

            # AgentTalk as a stream through the SDK client: same bearer, same policy.
            streamed = await page.evaluate("""async () => {
                const auth = window.ParrotAuth;
                const base = (await auth.ready()).agent.api_base;
                const call = (agent) => auth.http.post("/api/v1/agents/chat/" + agent,
                    { query: "Stream it", stream: true },
                    { baseURL: base, adapter: "fetch", responseType: "stream" });
                const reader = (await call("e2e-agent")).data.getReader();
                const decoder = new TextDecoder();
                let text = "";
                for (let part = await reader.read(); !part.done; part = await reader.read()) {
                    text += decoder.decode(part.value, { stream: true });
                }
                const refused = await call("restricted-agent").then(() => 200, (error) => error.status);
                return [text, refused];
            }""")
            assert streamed == ["echo:\nStream it\n", 403], streamed
            assert fixture.agent_calls[-2]["authorized"] is True

            # Sign out revokes the session on the server.
            await page.click("#signout")
            await expect(page.locator("#status")).to_have_text("Signed out.")
            assert fixture.logouts == [_USER], fixture.logouts
            await page.reload(wait_until="load")
            # The sign-in button opens the same panel and reports "Signed in." once ready() resolves.
            await page.click("#signin")
            await _settle(page)
            await _sign_in_password(page, fixture, logins=2)
            await expect(page.locator("#status")).to_have_text("Signed in.", timeout=_ACTION_TIMEOUT_MS)
            await page.click("#signout")
            await expect(page.locator("#status")).to_have_text("Signed out.")
            # A fresh page is a fresh SDK instance: the next chooser starts with focus on its first method.
            await page.reload(wait_until="load")

            # C2 generic pairing: the approval happens on the admin Login page, which compares the code.
            await page.fill("#question", "Device question")
            await page.click("#send")
            await _settle(page)
            await _choose_method(page, 1)  # chooser order: basic, device, azure, adfs
            await fixture.wait_for(lambda: len(fixture.devices) == 1)
            device = next(iter(fixture.devices.values()))
            async with context.expect_page() as verification:
                await page.keyboard.press("Enter")  # focus is on the pairing's verification link
            approval = await verification.value
            await approval.wait_for_url(
                f"{_PUBLIC_ORIGIN}/login?user_code={device.user_code}", timeout=_NAVIGATION_TIMEOUT_MS
            )
            await expect(approval.get_by_test_id("approval-code")).to_have_text(device.user_code)  # code comparison
            await approval.fill("#username", _APPROVER)
            await approval.fill("#password", _APPROVER_PASSWORD)
            await approval.get_by_role("button", name="Sign In", exact=True).click()
            await approval.wait_for_url(
                f"{_PUBLIC_ORIGIN}/oauth2/device?user_code={device.user_code}", timeout=_NAVIGATION_TIMEOUT_MS
            )
            await approval.get_by_role("button", name="Approve").click()
            await expect(approval.get_by_text("Device approved")).to_be_visible()
            await expect(page.locator("#status")).to_have_text("Answer received.", timeout=_ACTION_TIMEOUT_MS)
            await expect(page.locator("#result")).to_contain_text("echo:Device question")
            assert fixture.agent_calls[-1]["client"] == _DEVICE_CLIENT_ID
            await approval.close()

            # Simulated Azure: the consent is denied, the SDK reports the stable code "unauthorized".
            await page.click("#signout")
            await page.reload(wait_until="load")
            await page.fill("#question", "Azure question")
            await page.click("#send")
            await _settle(page)
            await _choose_method(page, 2)  # azure
            await fixture.wait_for(lambda: len(fixture.devices) == 2)
            azure = list(fixture.devices.values())[-1]
            async with context.expect_page() as azure_tab:
                await page.keyboard.press("Enter")
            azure_page = await azure_tab.value
            await azure_page.wait_for_url(
                f"{_PUBLIC_ORIGIN}/oauth2/login?provider=azure&device_user_code={azure.user_code}",
                timeout=_NAVIGATION_TIMEOUT_MS,
            )
            await expect(azure_page.locator("#device-code")).to_have_text(azure.user_code)  # code comparison
            await azure_page.get_by_role("button", name="Deny").click()
            await expect(page.locator("#status")).to_contain_text("unauthorized", timeout=_ACTION_TIMEOUT_MS)
            assert azure.status == "denied"
            await azure_page.close()

            # Simulated ADFS: Escape cancels the pairing and the SDK reports "cancelled".
            await page.reload(wait_until="load")
            await page.fill("#question", "Cancel question")
            await page.click("#send")
            await _settle(page)
            await _choose_method(page, 3)  # adfs
            await fixture.wait_for(lambda: len(fixture.devices) == 3)
            await _settle(page)
            await page.keyboard.press("Escape")
            await expect(page.locator("#status")).to_contain_text("cancelled", timeout=_ACTION_TIMEOUT_MS)
            assert errors["errors"] == [], errors["errors"]
            _assert_no_token_leak(fixture, [page.url])
            assert fixture.blocked_urls == [], fixture.blocked_urls
            await page.close()

            # Iframe: the shipped file embedded in a host page signs in on its own, with no parent bridge.
            host = await context.new_page()
            host_errors = _track(host)
            await host.goto(f"{_PUBLIC_ORIGIN}/host/embed.html", wait_until="load", timeout=_NAVIGATION_TIMEOUT_MS)
            frame = host.frame_locator("#assistant")
            await frame.locator("#question").fill("Embedded question")
            await frame.locator("#send").click()
            await _settle(host)
            await host.bring_to_front()
            await _sign_in_password(host, fixture, logins=4)  # file, sign-in button, approval tab, and this one
            await expect(frame.locator("#result")).to_contain_text("echo:Embedded question", timeout=_ACTION_TIMEOUT_MS)
            # The embedding host received no message: no token crosses the frame boundary.
            assert await host.evaluate("window.__parentMessages") == []
            assert host_errors["errors"] == [], host_errors["errors"]
            _assert_no_token_leak(fixture, [host.url])
            assert fixture.blocked_urls == [], fixture.blocked_urls

            # Cookie-less CORS allow-list of the fixture: the file origin and the public origin are allowed, others are not.
            async with ClientSession() as client:
                for origin, allowed in (("null", True), (_PUBLIC_ORIGIN, True), ("http://evil.example", False)):
                    async with client.get(
                        f"{fixture.base_url}/sdk/auth/v1/config.json", headers={"Origin": origin}
                    ) as reply:
                        assert (reply.headers.get("Access-Control-Allow-Origin") == origin) is allowed, origin
        finally:
            await context.close()


# ---------------------------------------------------------------------------
# Scenario 2: native SPA login
# ---------------------------------------------------------------------------


async def _fresh_storage(page: Any) -> None:
    """Clear the SPA's browser-side session so the next sub-flow starts signed out.

    Args:
        page: A page on the public origin.
    """
    await page.evaluate("() => { window.localStorage.clear(); window.sessionStorage.clear(); }")


@pytest.mark.e2e
@pytest.mark.asyncio
async def test_auth_sdk_native_login() -> None:
    """Real native login against the fixture: MFA challenge, device approval, safe redirects, policy and logout."""
    _require_build()
    async_api = _require_playwright()
    expect = async_api.expect

    async with _serving() as fixture, _owned_browser(async_api) as browser:
        context = await browser.new_context()
        context.set_default_timeout(_ACTION_TIMEOUT_MS)
        await _route_context(context, fixture)
        try:
            page = await context.new_page()
            errors = _track(page)

            # C1 password and MFA on /login, then the in-app next path.
            await page.goto(f"{_PUBLIC_ORIGIN}/login?next=/account", wait_until="load", timeout=_NAVIGATION_TIMEOUT_MS)
            await expect(page.locator("#username")).to_be_visible()
            # The native device client is configured, so the page also offers device sign-in.
            await expect(page.get_by_test_id("device-signin")).to_be_visible()
            await page.fill("#username", _USER)
            await page.fill("#password", _PASSWORD)
            await page.get_by_role("button", name="Sign In", exact=True).click()
            await expect(page.locator("#mfa-code")).to_be_visible()
            await page.fill("#mfa-code", _TOTP_CODE)
            await page.get_by_role("button", name="Verify").click()
            await page.wait_for_url(f"{_PUBLIC_ORIGIN}/account", timeout=_NAVIGATION_TIMEOUT_MS)
            password_token = await page.evaluate("window.localStorage.getItem('ai_parrot_token')")
            assert password_token and password_token in fixture.issued
            assert await page.evaluate("window.localStorage.getItem('ai_parrot_session')")
            assert errors["errors"] == [], errors["errors"]

            # Safe redirects: an external or protocol-relative next never leaves the SPA.
            for unsafe in ("https://evil.example/steal", "//evil.example/steal"):
                await _fresh_storage(page)
                await page.goto(
                    f"{_PUBLIC_ORIGIN}/login?next={quote(unsafe, safe='')}",
                    wait_until="load",
                    timeout=_NAVIGATION_TIMEOUT_MS,
                )
                await page.fill("#username", _APPROVER)
                await page.fill("#password", _APPROVER_PASSWORD)
                await page.get_by_role("button", name="Sign In", exact=True).click()
                await page.wait_for_url(f"{_PUBLIC_ORIGIN}/agents", timeout=_NAVIGATION_TIMEOUT_MS)
                assert page.url == f"{_PUBLIC_ORIGIN}/agents", page.url
            assert not any("evil.example" in url for url in fixture.blocked_urls), fixture.blocked_urls

            # Native device pairing: the SPA's own device sign-in, approved in a second tab.
            await _fresh_storage(page)
            await page.goto(f"{_PUBLIC_ORIGIN}/login", wait_until="load", timeout=_NAVIGATION_TIMEOUT_MS)
            await page.get_by_role("button", name="Sign in with another device").click()
            code_node = page.get_by_test_id("device-user-code")
            await expect(code_node).to_be_visible()
            user_code = ((await code_node.text_content()) or "").strip()
            device = fixture.devices_by_user_code[user_code]
            approval = await context.new_page()
            await approval.goto(
                f"{_PUBLIC_ORIGIN}/login?user_code={user_code}", wait_until="load", timeout=_NAVIGATION_TIMEOUT_MS
            )
            await expect(approval.get_by_test_id("approval-code")).to_have_text(user_code)  # code comparison
            await approval.fill("#username", _APPROVER)
            await approval.fill("#password", _APPROVER_PASSWORD)
            await approval.get_by_role("button", name="Sign In", exact=True).click()
            await approval.wait_for_url(
                f"{_PUBLIC_ORIGIN}/oauth2/device?user_code={user_code}", timeout=_NAVIGATION_TIMEOUT_MS
            )
            await approval.get_by_role("button", name="Approve").click()
            await expect(approval.get_by_text("Device approved")).to_be_visible()
            await page.wait_for_url(f"{_PUBLIC_ORIGIN}/agents", timeout=_NAVIGATION_TIMEOUT_MS)
            assert device.status == "approved" and device.consumed
            await fixture.wait_for(lambda: len(fixture.userinfo_calls) >= 1)
            device_token = await page.evaluate("window.localStorage.getItem('ai_parrot_token')")
            assert device_token and device_token in fixture.issued
            await approval.close()

            # Access policy with the native grant: an authorized agent succeeds, the restricted agent is
            # refused, and a request without a bearer is refused.
            outcomes = await page.evaluate(
                """async (token) => {
                    const call = (agent, bearer) => fetch("/api/v1/agents/chat/" + agent, {
                        method: "POST",
                        headers: bearer ? { "Content-Type": "application/json", Authorization: "Bearer " + token }
                                        : { "Content-Type": "application/json" },
                        body: JSON.stringify({ query: "policy check" }),
                    }).then((r) => r.status);
                    return [await call("e2e-agent", true), await call("restricted-agent", true), await call("e2e-agent", false)];
                }""",
                device_token,
            )
            assert outcomes == [200, 403, 401], outcomes

            # Server-side logout revokes the grant: the same bearer no longer works.
            after_logout = await page.evaluate(
                """async (token) => {
                    const out = await fetch("/api/v1/logout", { headers: { Authorization: "Bearer " + token } });
                    const again = await fetch("/api/v1/agents/chat/e2e-agent", {
                        method: "POST",
                        headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
                        body: JSON.stringify({ query: "after logout" }),
                    });
                    return [out.status, again.status];
                }""",
                device_token,
            )
            assert after_logout == [200, 401], after_logout
            assert fixture.logouts == [_USER], fixture.logouts
            assert errors["errors"] == [], errors["errors"]
            _assert_no_token_leak(fixture, [page.url])
            assert fixture.blocked_urls == [], fixture.blocked_urls
        finally:
            await context.close()


@pytest.mark.e2e
@pytest.mark.asyncio
@pytest.mark.parametrize("host_agent_origin", ["https://agents.example.test", "https://default-agents.example.test"])
async def test_auth_sdk_navigator_htmlcontent_session(host_agent_origin: str) -> None:
    """Reuse the host's session when ready() precedes HtmlContent's trailing boot script.

    The agent host declared by the report is used even when the host replies with another one.
    """
    _require_build()
    parent_origin = "https://navigator.example.test"
    api_origin = "https://api.example.test"
    agent_origin = "https://agents.example.test"
    child = f"""
        <script src="{api_origin}/sdk/auth/v1/parrot-auth.js"
                data-parent-origin="{parent_origin}" data-api-base="{api_origin}" data-agent-api-base="{agent_origin}"></script>
        <script>
          window.sessionEvents = 0;
          window.addEventListener("parrot-auth:signed-in", () => window.sessionEvents++);
          window.result = ParrotAuth.ready().then(async grant => [
            grant.source, await ParrotAuth.query("visits"), await ParrotAuth.agent("Explain visits")
          ]);
        </script>
        <script>window.__TROC_AUTH_BOOT__ = Object.freeze({{v: 1, nonce: "test-instance"}});</script>
    """
    host = f"""
        <script>
          window.addEventListener("message", event => {{
            const frame = document.querySelector("iframe");
            const msg = event.data;
            if (event.source !== frame.contentWindow || msg.type !== "navigator:auth:token:request"
                || msg.v !== 1 || msg.nonce !== "test-instance") return;
            frame.contentWindow.postMessage({{
              type: "navigator:auth:token", v: 1, nonce: msg.nonce, token_type: "Bearer",
              token: "fixture-session", expires_at: null, api_base: "{api_origin}",
              agent: {{name: "analyst", api_base: "{host_agent_origin}"}}
            }}, "*");
          }});
        </script>
        <iframe sandbox="allow-scripts allow-forms allow-modals allow-popups allow-downloads"
                srcdoc="{html.escape(child, quote=True)}"></iframe>
    """
    unexpected = []
    grants = []

    async def route_request(route: Any) -> None:
        request = route.request
        if request.url == parent_origin + "/":
            await route.fulfill(content_type="text/html", body=host)
        elif request.url == api_origin + "/sdk/auth/v1/parrot-auth.js":
            await route.fulfill(content_type="application/javascript", path=str(_BUNDLE))
        elif request.url in {
            api_origin + "/api/v2/services/queries/visits",
            agent_origin + "/api/v1/agents/chat/analyst",
        }:
            if request.method in {"GET", "POST"}:
                grants.append((request.method, await request.header_value("authorization")))
            await route.fulfill(
                json={"output": "12 visits"} if request.method == "POST" else {"visits": 12},
                headers={
                    "Access-Control-Allow-Origin": "null",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type",
                },
            )
        else:
            unexpected.append(request.url)
            await route.abort()

    async with _owned_browser(_require_playwright()) as browser:
        page = await browser.new_page()
        await page.route("**/*", route_request)
        await page.goto(parent_origin)
        frame = page.frames[1]
        assert await frame.evaluate("window.result") == ["parent", {"visits": 12}, {"output": "12 visits"}]
        assert await frame.get_by_role("dialog").count() == 0
        assert await frame.evaluate("window.sessionEvents") == 1
        assert grants == [("GET", "Bearer fixture-session"), ("POST", "Bearer fixture-session")]
        assert unexpected == []
