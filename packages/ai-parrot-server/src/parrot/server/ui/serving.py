"""Embedded web UI serving.

Mounts the compiled single-page application (Svelte 5 + Vite) when the
``dist/`` build output is present in the installed package: end-user pages
(``/login``, ``/agents``, ``/agents/<name>/chat``, ``/account``) at the site root and the
administration pages under ``/admin``, with hashed assets at
``/ui/assets/``. Gracefully degrades (registers nothing, logs a single
warning) when the UI was not built — e.g. an install-from-git without
running the Node build pipeline.

Library-owned: :func:`setup_admin_ui` is called from
``BotManager.setup()`` (see ``parrot.manager.manager``), following the
same ``setup_*_routes(app)`` pattern as
``parrot.handlers.credentials.setup_credentials_routes``.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import TypeVar
from urllib.parse import urlsplit

from aiohttp import web
from navconfig import config
from navconfig.logging import logging

from .catalog import AdminCatalogHandler
from .status import AdminStatusHandler

try:
    from navigator_auth.conf import AUTH_EXCLUDE_LIST_KEY
except ImportError:  # pragma: no cover - navigator_auth is a core dependency
    AUTH_EXCLUDE_LIST_KEY = None

logger = logging.getLogger(__name__)

#: URL prefix the administration pages are served under.
DEFAULT_PREFIX = "/admin"

#: Top-level SPA sections served at the site root (besides the admin
#: prefix). MUST match ``config.appSections`` in ``ui/src/lib/config.ts``.
SPA_SECTIONS: tuple[str, ...] = ("/login", "/agents", "/account")

#: URL prefix of the hashed Vite assets — MUST match ``build.assetsDir``
#: (``ui/assets``, under ``base: '/'``) in ``ui/vite.config.ts``.
ASSETS_PREFIX = "/ui/assets/"

# Only warn once per process, even if setup_admin_ui() is called more than
# once (e.g. tests instantiating multiple BotManagers).
_warned_missing_dist = False


def _dist_dir() -> Path:
    """Resolve the compiled Admin UI ``dist/`` directory.

    Package-relative resolution (mirrors the Telegram static-mount
    precedent in the repo-root ``app.py``): the built assets live next to
    this module inside the installed wheel. Kept as a standalone function
    (not inlined) so tests can monkeypatch it.

    Returns:
        Path to ``parrot/server/ui/dist`` (may not exist).
    """
    return Path(__file__).parent / "dist"


def _register_auth_exclusion(app: web.Application, pattern: str) -> None:
    """Best-effort registration of ``pattern`` in navigator-auth's exclude list.

    Safe when navigator-auth's ``AuthHandler`` was never installed on
    ``app`` (no ``AUTH_EXCLUDE_LIST_KEY`` entry) — degrades to a debug log
    instead of raising, matching the precedent in
    ``parrot.handlers.web_hitl``.

    Deliberately NOT called eagerly from :func:`setup_admin_ui` — see the
    ``on_startup`` registration below for why.

    Args:
        app: The aiohttp application.
        pattern: fnmatch-style URL pattern to exclude from auth enforcement.
    """
    if AUTH_EXCLUDE_LIST_KEY is None:
        logger.debug(
            "navigator_auth not available: skipping exclude-list " "registration for %s",
            pattern,
        )
        return
    exclude_list = app.get(AUTH_EXCLUDE_LIST_KEY)
    if exclude_list is None:
        logger.debug(
            "AuthHandler not installed on this app (no %s key): skipping " "exclude-list registration for %s",
            AUTH_EXCLUDE_LIST_KEY,
            pattern,
        )
        return
    if pattern not in exclude_list:
        exclude_list.append(pattern)


async def _register_auth_exclusions_on_startup(app: web.Application, patterns: list[str]) -> None:
    """``on_startup`` callback: register the SPA exclude-list ``patterns``.

    Both real entrypoints (``app.py``/``appauto.py``) call
    ``BotManager.setup(app)`` — which calls :func:`setup_admin_ui` — BEFORE
    ``AuthHandler().setup(app)`` runs. ``AuthHandler.setup()`` itself
    unconditionally OVERWRITES ``app[AUTH_EXCLUDE_LIST_KEY]`` with a fresh
    list (``navigator_auth/auth.py``: ``self.app[AUTH_EXCLUDE_LIST_KEY] =
    list(exclude_list)``), so registering the pattern eagerly — at
    ``setup_admin_ui()`` call time — is either a no-op (key not set yet) or
    would be silently discarded by that later overwrite either way. Every
    ``on_startup`` callback runs only once ``web.Application`` actually
    starts serving (after ALL synchronous ``.setup()`` calls in
    ``__init__``/``configure`` have completed), so by the time this fires
    ``AuthHandler.setup()`` is guaranteed to have already run and
    ``app[AUTH_EXCLUDE_LIST_KEY]`` already holds AuthHandler's real list —
    appending to it here mutates that same list object in place, which the
    ABAC middleware reads live on every request.
    """
    for pattern in patterns:
        _register_auth_exclusion(app, pattern)


def _spa_paths(prefix: str, *, mount_root: bool) -> list[str]:
    """Every SPA shell route as ``(exact, children)`` pairs, flattened.

    Args:
        prefix: The administration prefix (e.g. ``/admin``).
        mount_root: Whether the bare site root ``/`` also serves the shell.

    Returns:
        Route paths in registration order, e.g. ``["/", "/login",
        "/login/{tail:.*}", ...]``.
    """
    paths: list[str] = ["/"] if mount_root else []
    for section in (*SPA_SECTIONS, prefix):
        paths.extend([section, f"{section}/{{tail:.*}}"])
    return paths


def _auth_exclusion_patterns(prefix: str, *, mount_root: bool) -> list[str]:
    """fnmatch patterns that make the SPA shell reachable pre-login.

    Segment-boundary anchored (``/agents`` + ``/agents/*``) — ``fnmatch``
    has no notion of ``/`` as special, so a bare ``/agents*`` would also
    exclude an unrelated ``/agentsfoo`` route from auth. ``/`` is an exact
    pattern (fnmatch without wildcards), never ``/*``.
    """
    patterns: list[str] = ["/"] if mount_root else []
    for section in (*SPA_SECTIONS, prefix):
        patterns.extend([section, f"{section}/*"])
    patterns.append(f"{ASSETS_PREFIX}*")
    return patterns


def _root_is_taken(app: web.Application) -> bool:
    """True when some other handler already answers ``GET /``."""
    for resource in app.router.resources():
        if resource.canonical != "/":
            continue
        for route in resource:
            if route.method in ("GET", "*"):
                return True
    return False


#: Long-cache/immutable header for hashed Vite assets — the filename hash
#: guarantees a new build gets a new URL, so browsers can cache "forever".
_ASSETS_CACHE_CONTROL = "public, max-age=31536000, immutable"


def _index_response(index_html: Path) -> web.FileResponse:
    """Build the SPA index response with no-cache headers.

    Args:
        index_html: Path to the built ``index.html``.

    Returns:
        A :class:`web.FileResponse` serving ``index_html`` with
        ``Cache-Control: no-cache`` so browsers always revalidate the
        SPA shell (the shell references hashed, long-cached assets).
    """
    response = web.FileResponse(index_html)
    response.headers["Cache-Control"] = "no-cache"
    return response


def _make_root_middleware(index_html: Path):
    """Build a middleware serving the SPA shell for exactly ``GET|HEAD /``.

    Used only when another handler (navigator's default "home" page)
    already owns ``GET /``. Every other request passes straight through.

    Args:
        index_html: Path to the built ``index.html``.

    Returns:
        An aiohttp ``@web.middleware`` coroutine.
    """

    @web.middleware
    async def _root_ui_middleware(request: web.Request, handler):
        if request.path == "/" and request.method in ("GET", "HEAD"):
            return _index_response(index_html)
        return await handler(request)

    return _root_ui_middleware


def _make_assets_cache_header(assets_prefix: str):
    """Build an ``on_response_prepare`` hook that long-caches hashed assets.

    ``router.add_static()`` (aiohttp's ``FileResponse``/``StaticResource``
    machinery) never sets ``Cache-Control`` itself, so the header is
    injected via the ``on_response_prepare`` signal — the standard aiohttp
    hook for tagging responses by path without wrapping the whole app in a
    middleware.

    Args:
        assets_prefix: Path prefix (e.g. ``/ui/assets/``) whose
            responses should get the long-cache/immutable header.

    Returns:
        An ``async def(request, response)`` coroutine suitable for
        ``app.on_response_prepare.append(...)``.
    """

    async def _on_prepare(request: web.Request, response: web.StreamResponse) -> None:
        if request.path.startswith(assets_prefix):
            response.headers["Cache-Control"] = _ASSETS_CACHE_CONTROL

    return _on_prepare


def setup_agenttalk_sdk(app: web.Application) -> bool:
    """Register the exact public SDK asset if packaged; report whether mounted."""
    asset = _dist_dir() / "agenttalk.js"
    route = "/sdk/agenttalk/v1/agenttalk.js"
    if not asset.is_file():
        logger.info("AgentTalk SDK asset not found at %s; skipping mount", asset)
        return False

    async def serve_sdk(request: web.Request) -> web.FileResponse:
        """Serve the versioned classic JavaScript bundle."""
        response = web.FileResponse(asset)
        response.content_type = "application/javascript"
        response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.router.add_get(route, serve_sdk)
    app.on_startup.append(lambda app: _register_auth_exclusions_on_startup(app, [route]))
    return True


def setup_admin_ui(
    app: web.Application,
    *,
    prefix: str = DEFAULT_PREFIX,
    mount_root: bool | None = None,
) -> bool:
    """Mount the embedded web UI if the compiled ``dist/`` is present.

    Registers:
      - A static mount for hashed assets at :data:`ASSETS_PREFIX`
        (``/ui/assets/``) with a long-cache/immutable ``Cache-Control``
        header injected via ``on_response_prepare``.
      - ``index.html`` (SPA history-mode router fallback, ``no-cache``) for
        the end-user sections (:data:`SPA_SECTIONS`: ``/login``,
        ``/agents``, ``/account``), the administration ``prefix`` (``/admin``), each as
        the exact path plus its ``/{tail}`` children, and — when
        ``mount_root`` is true and nothing else already serves it — the
        bare site root ``/``. Every mount is anchored on a path *segment*
        boundary and there is deliberately NO root catch-all, so ``/api/*``,
        ``/static/*``, ``/a2a`` and any lookalike route (``/administer``)
        are never shadowed.
      - The matching navigator-auth exclude-list patterns, so the HTML
        shell is reachable pre-login (auth enforcement lives entirely in
        the JSON API, not in the SPA shell routes). Registered via an
        ``on_startup`` callback rather than eagerly — see
        :func:`_register_auth_exclusions_on_startup` for why (both real
        entrypoints call this function before ``AuthHandler().setup(app)``
        has run).

    Args:
        app: The aiohttp :class:`web.Application` to mount routes on.
        prefix: URL prefix the administration pages are served under.
            Defaults to ``/admin``.
        mount_root: Also serve the SPA at ``/`` (redirected client-side to
            the agent list or login). ``None`` (default) reads the
            ``PARROT_UI_AT_ROOT`` setting (default ``true``). When ``GET /`` is already registered
            on ``app`` (navigator's default home page), it is served by a
            middleware scoped to exactly ``/`` instead.

    Returns:
        ``True`` when the SPA routes were registered, ``False`` when
        ``dist/`` is absent (a single WARNING is logged; the SPA mount is
        skipped but the JSON API below is registered either way — it is
        UI-agnostic).
    """
    global _warned_missing_dist

    if not config.getboolean("ENABLE_UI_ADMIN", fallback=True):
        logger.info("Admin UI disabled (ENABLE_UI_ADMIN=false).")
        return False

    # JSON API: registers unconditionally, independent of dist/ — the
    # status endpoint is UI-agnostic and useful even on an install-from-git
    # that never ran the Node build.
    app.router.add_view("/api/v1/admin/status", AdminStatusHandler)
    app.router.add_view("/api/v1/admin/catalog", AdminCatalogHandler)

    dist = _dist_dir()
    index_html = dist / "index.html"
    if not index_html.exists():
        if not _warned_missing_dist:
            logger.warning(
                "Web UI dist/ not found at %s: the compiled UI was not "
                "built (install-from-git without the Node build step, or "
                "a UI-less wheel). Run `make build-server-ui` to build it. "
                "Registering no UI routes; the JSON API is unaffected.",
                dist,
            )
            _warned_missing_dist = True
        return False

    router = app.router
    if mount_root is None:
        mount_root = config.getboolean("PARROT_UI_AT_ROOT", fallback=True)

    # Hashed static assets (Vite emits them into dist/ui/assets/ and
    # references them as /ui/assets/*). Cache-Control is injected via
    # on_response_prepare since add_static()/FileResponse never set it.
    assets_dir = dist / "ui" / "assets"
    if assets_dir.is_dir():
        router.add_static(
            ASSETS_PREFIX,
            path=assets_dir,
            name="admin_ui_assets",
            show_index=False,
            follow_symlinks=False,
        )
        app.on_response_prepare.append(_make_assets_cache_header(ASSETS_PREFIX))

    async def _spa_fallback(request: web.Request) -> web.StreamResponse:
        return _index_response(index_html)

    root_taken = mount_root and _root_is_taken(app)
    for path in _spa_paths(prefix, mount_root=mount_root and not root_taken):
        router.add_get(path, _spa_fallback, name="parrot_ui_login" if path == "/login" else None)
    if root_taken:
        # navigator's AppHandler.CreateApp() always registers its own
        # placeholder ``GET /`` ("home"); aiohttp has no public API to
        # replace a route, so the bare root is answered by a middleware
        # that only ever intercepts exactly ``GET|HEAD /``.
        app.middlewares.append(_make_root_middleware(index_html))

    patterns = _auth_exclusion_patterns(prefix, mount_root=mount_root)
    # Deferred to on_startup — see _register_auth_exclusions_on_startup's
    # docstring for why eager registration here would race AuthHandler.setup().
    app.on_startup.append(lambda app: _register_auth_exclusions_on_startup(app, patterns))

    return True


# ---------------------------------------------------------------------------
# Standalone HTML authentication SDK: exact public asset and config routes
# (FEAT-1069, module M4). Independent of the SPA switch and of index.html.
# ---------------------------------------------------------------------------

#: Exact public URL of the classic auth SDK bundle (GET/HEAD only).
AUTH_SDK_ASSET_PATH = "/sdk/auth/v1/parrot-auth.js"

#: Exact public URL of the non-secret SDK capability document (GET/HEAD only).
AUTH_SDK_CONFIG_PATH = "/sdk/auth/v1/config.json"

#: File name of the SDK bundle inside :func:`_dist_dir`.
_AUTH_SDK_BUNDLE_NAME = "parrot-auth.js"

_AUTH_SDK_JS_CONTENT_TYPE = "text/javascript; charset=utf-8"

#: Revalidate the bundle on every use (no immutable caching: the path is not hashed).
_AUTH_SDK_ASSET_CACHE_CONTROL = "no-cache"

#: The capability document reflects live configuration and must never be cached.
_AUTH_SDK_CONFIG_CACHE_CONTROL = "no-store"

#: navigator-auth registers ``POST /oauth2/device_authorization`` under this name.
_NAV_DEVICE_AUTHORIZATION_ROUTE = "nav_oauth2_device_authorization"

#: navigator-auth ``AuthHandler`` app key (its default ``app_name``).
_NAV_AUTH_APP_KEY = "auth"

#: navigator-auth backend class key for BasicAuth (``AuthHandler.backends``).
_NAV_BASIC_BACKEND = "BasicAuth"

#: Upstream IdP service name (``OAUTH_UPSTREAM_IDP_BACKENDS``) -> backend class key.
_NAV_UPSTREAM_BACKENDS: dict[str, str] = {"azure": "AzureAuth", "adfs": "ADFSAuth"}

_AUTH_SDK_DEFAULT_SCOPE = "default read"
_AUTH_SDK_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_CLIENT_ID_RE = re.compile(r"[A-Za-z0-9._~:\-]{1,200}")
_SCOPE_TOKEN_RE = re.compile(r"[A-Za-z0-9_:.\-]{1,128}")

_insecure_request_warned = False

_T = TypeVar("_T")


def _probe(label: str, check: Callable[[], _T], default: _T) -> _T:
    """Run one capability check, failing closed to ``default`` on any error.

    Args:
        label: Human-readable name of the check, used only in the log.
        check: Zero-argument callable evaluating the capability.
        default: Value returned when ``check`` raises.

    Returns:
        The result of ``check`` or ``default``.
    """
    try:
        return check()
    except Exception as exc:  # noqa: BLE001 - fail closed on any backend error
        logger.warning("Auth SDK config: %s check failed (%s); capability disabled.", label, type(exc).__name__)
        return default


def _auth_backends(app: web.Application) -> Mapping[str, object]:
    """Return the navigator-auth backend map registered on ``app``.

    Args:
        app: The aiohttp application.

    Returns:
        ``AuthHandler.backends`` keyed by backend class name, or an empty
        mapping when no AuthHandler is installed.
    """
    backends = getattr(app.get(_NAV_AUTH_APP_KEY), "backends", None)
    return backends if isinstance(backends, Mapping) else {}


def _device_route_registered(app: web.Application) -> bool:
    """True when navigator-auth's device authorization route is registered."""
    return _NAV_DEVICE_AUTHORIZATION_ROUTE in app.router.named_resources()


def _upstream_idp_names() -> frozenset[str]:
    """Upstream IdP names enabled through ``OAUTH_UPSTREAM_IDP_BACKENDS``, read per request."""
    raw = config.get("OAUTH_UPSTREAM_IDP_BACKENDS", fallback="") or ""
    return frozenset(s.strip() for s in raw.split(",") if s.strip())


def _upstream_enabled(app: web.Application, provider: str) -> bool:
    """True when ``provider`` is both configured upstream and an installed backend."""
    return provider in _upstream_idp_names() and _NAV_UPSTREAM_BACKENDS[provider] in _auth_backends(app)


def _request_is_secure(request: web.Request) -> bool:
    """True for HTTPS requests and for loopback development hosts."""
    if request.url.scheme == "https":
        return True
    return (request.url.host or "").lower() in _AUTH_SDK_LOOPBACK_HOSTS


def _normalize_login_base(raw: str) -> str | None:
    """Validate ``PARROT_AUTH_LOGIN_BASE`` and return its canonical origin.

    Args:
        raw: Configured value; blank means "unset".

    Returns:
        ``scheme://host[:port]`` or ``None`` when unset.

    Raises:
        ValueError: When the value is not an absolute origin, is plain HTTP
            outside loopback, or carries credentials, path, query or fragment.
    """
    value = raw.strip()
    if not value:
        return None
    parts = urlsplit(value)
    host = parts.hostname
    if parts.scheme not in ("https", "http") or not host:
        raise ValueError("PARROT_AUTH_LOGIN_BASE must be an absolute http(s) origin")
    if parts.scheme == "http" and host not in _AUTH_SDK_LOOPBACK_HOSTS:
        raise ValueError("PARROT_AUTH_LOGIN_BASE may use http only on loopback hosts")
    if parts.username is not None or parts.password is not None:
        raise ValueError("PARROT_AUTH_LOGIN_BASE must not contain credentials")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ValueError("PARROT_AUTH_LOGIN_BASE must be an origin without path, query or fragment")
    parts.port  # noqa: B018 - raises ValueError for an invalid port
    return f"{parts.scheme}://{parts.netloc}"


def _auth_sdk_login_base(request: web.Request) -> tuple[str | None, bool]:
    """Resolve the verification base and whether it is a secure base.

    Returns:
        ``(loginBase, secure)``. ``loginBase`` is ``None`` when unset (the SDK
        then uses the config endpoint's own origin). An unset base is secure
        only when the request itself is HTTPS or loopback; an invalid
        configured base is reported as insecure so C2 fails closed.
    """
    raw = (config.get("PARROT_AUTH_LOGIN_BASE", fallback="") or "").strip()
    if not raw:
        secure = _request_is_secure(request)
        if not secure:
            _warn_insecure_request(request)
        return None, secure
    try:
        return _normalize_login_base(raw), True
    except ValueError as exc:
        logger.warning("Ignoring PARROT_AUTH_LOGIN_BASE: %s; standalone device sign-in disabled.", exc)
        return None, False


def _warn_insecure_request(request: web.Request) -> None:
    """Say once why device sign-in is missing, typically behind a TLS-terminating proxy."""
    global _insecure_request_warned  # noqa: PLW0603 - one warning per process
    if _insecure_request_warned:
        return
    _insecure_request_warned = True
    logger.warning(
        "Auth SDK config: request for %s is not HTTPS, so device sign-in is disabled. "
        "Behind a TLS-terminating proxy set PARROT_AUTH_LOGIN_BASE.",
        request.url.host,
    )


def _normalize_client_id(raw: str) -> str | None:
    """Return a trimmed public client ID, or ``None`` when blank or invalid."""
    value = (raw or "").strip()
    if not value:
        return None
    if not _CLIENT_ID_RE.fullmatch(value):
        logger.warning("Auth SDK config: device client ID has an invalid format; ignored.")
        return None
    return value


def _normalize_scope(raw: str) -> str | None:
    """Return a space-separated, de-duplicated scope string, or ``None`` when invalid."""
    tokens = (raw or "").split()
    if not tokens or not all(_SCOPE_TOKEN_RE.fullmatch(token) for token in tokens):
        logger.warning("Auth SDK config: device scope is empty or malformed; device profile disabled.")
        return None
    if "offline_access" in tokens:
        logger.warning("Auth SDK config: offline_access is not allowed for a public device profile.")
        return None
    return " ".join(dict.fromkeys(tokens))


def _standalone_device_profile(app: web.Application, secure_base: bool) -> dict[str, str] | None:
    """Public standalone device profile, or ``None`` when C2 is unavailable."""
    client_id = _normalize_client_id(config.get("PARROT_AUTH_DEVICE_CLIENT_ID", fallback=""))
    if client_id is None or not secure_base or not _device_route_registered(app):
        return None
    scope = _normalize_scope(config.get("PARROT_AUTH_DEVICE_SCOPE", fallback="") or _AUTH_SDK_DEFAULT_SCOPE)
    if scope is None:
        return None
    return {"clientId": client_id, "scope": scope}


def _native_device_profile(app: web.Application, secure_base: bool) -> dict[str, str] | None:
    """Public native device profile, or ``None`` when native C2 is unavailable."""
    client_id = _normalize_client_id(config.get("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", fallback=""))
    if client_id is None or not secure_base or not _device_route_registered(app):
        return None
    scope = _normalize_scope(config.get("PARROT_AUTH_NATIVE_DEVICE_SCOPE", fallback="") or _AUTH_SDK_DEFAULT_SCOPE)
    if scope is None:
        return None
    return {"clientId": client_id, "scope": scope}


def _auth_sdk_methods(
    app: web.Application,
    standalone: dict[str, str] | None,
    native: dict[str, str] | None,
) -> list[str]:
    """Effective methods, limited to what the server can actually serve.

    Args:
        app: The aiohttp application holding navigator-auth's backends.
        standalone: Public standalone device profile, or ``None``.
        native: Public native device profile, or ``None``.

    Returns:
        ``basic`` when installed, ``device`` only for the standalone profile, and
        each enabled upstream provider when either device profile is available.
    """
    methods: list[str] = []
    if _probe("BasicAuth", lambda: _NAV_BASIC_BACKEND in _auth_backends(app), False):
        methods.append("basic")
    if standalone is None and native is None:
        return methods
    if standalone is not None:
        methods.append("device")
    for provider in _NAV_UPSTREAM_BACKENDS:
        if _probe(provider, lambda p=provider: _upstream_enabled(app, p), False):
            methods.append(provider)
    return methods


def _auth_sdk_config_payload(request: web.Request) -> dict[str, object]:
    """Build the allow-listed, non-secret SDK capability document.

    Args:
        request: The config request; its app supplies backend capabilities.

    Returns:
        A dict with ``methods``, ``loginBase``, ``hasLocalLogin``, ``standaloneDevice``
        and ``nativeDevice``.
    """
    app = request.app
    login_base, secure_base = _auth_sdk_login_base(request)
    standalone = _probe(
        "standalone device",
        lambda: _standalone_device_profile(app, secure_base),
        None,
    )
    native = _probe("native device", lambda: _native_device_profile(app, secure_base), None)
    return {
        "methods": _auth_sdk_methods(app, standalone, native),
        "loginBase": login_base,
        "hasLocalLogin": "parrot_ui_login" in app.router.named_resources(),
        "standaloneDevice": standalone,
        "nativeDevice": native,
    }


async def _auth_sdk_config(request: web.Request) -> web.Response:
    """Publish allow-listed non-secret method/client config and check configured backends/routes.

    Args:
        request: ``GET``/``HEAD`` request for :data:`AUTH_SDK_CONFIG_PATH`.

    Returns:
        JSON response with ``Cache-Control: no-store``. Requests carry no
        cookies or bearer tokens; none are read or echoed.
    """
    return web.json_response(
        _auth_sdk_config_payload(request),
        headers={"Cache-Control": _AUTH_SDK_CONFIG_CACHE_CONTROL},
    )


def _make_auth_sdk_asset_handler(bundle: Path) -> Callable[[web.Request], Awaitable[web.StreamResponse]]:
    """Build a handler serving the fixed SDK ``bundle`` file.

    Args:
        bundle: Absolute path to ``parrot-auth.js``; fixed at setup time, never
            derived from the request.

    Returns:
        An aiohttp handler coroutine for :data:`AUTH_SDK_ASSET_PATH`.
    """

    async def _auth_sdk_asset(request: web.Request) -> web.StreamResponse:
        if not bundle.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(
            bundle,
            headers={
                "Content-Type": _AUTH_SDK_JS_CONTENT_TYPE,
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": _AUTH_SDK_ASSET_CACHE_CONTROL,
            },
        )

    return _auth_sdk_asset


def setup_auth_sdk(app: web.Application) -> bool:
    """Register exact GET/HEAD SDK and public-config routes if packaged; no catch-all.

    Independent of ``ENABLE_UI_ADMIN`` and of ``index.html``: only the fixed
    bundle file must exist in :func:`_dist_dir`. The two exact paths are
    registered for auth enforcement exclusion on startup, and no wildcard or
    directory-level exclusion is added.

    Args:
        app: The aiohttp :class:`web.Application` to mount routes on.

    Returns:
        ``True`` when the routes were registered, ``False`` when the bundle is
        not packaged (nothing is registered).
    """
    bundle = _dist_dir() / _AUTH_SDK_BUNDLE_NAME
    if not bundle.is_file():
        logger.debug("Auth SDK bundle not packaged at %s; public SDK routes skipped.", bundle)
        return False

    app.router.add_get(AUTH_SDK_ASSET_PATH, _make_auth_sdk_asset_handler(bundle))
    app.router.add_get(AUTH_SDK_CONFIG_PATH, _auth_sdk_config)

    patterns = [AUTH_SDK_ASSET_PATH, AUTH_SDK_CONFIG_PATH]
    # Deferred to on_startup for the same reason as setup_admin_ui's patterns.
    app.on_startup.append(lambda app: _register_auth_exclusions_on_startup(app, patterns))
    return True
