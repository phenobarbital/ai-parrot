"""Optional cross-origin allowlist for the AgentTalk chat views.

Navigator registers every view with a ``"*"`` CORS rule that allows credentials. ``aiohttp_cors`` falls
back to that rule for any origin a view does not list, and it resolves actual (non-preflight) responses
without consulting the view. Restricting AgentTalk therefore takes two steps: replace the preflight
configuration, and refuse actual requests from unlisted origins before they run.
"""
from typing import Any, Mapping, Optional
from urllib.parse import urlsplit

from aiohttp import web
from aiohttp_cors import ResourceOptions
from navconfig import config

SETTING = "AGENTTALK_CORS_ORIGINS"


def allowed_origins() -> Optional[frozenset[str]]:
    """Return the configured AgentTalk origins.

    Returns:
        ``None`` when the setting is unset or blank (Navigator's default applies), an empty set when it
        is ``none`` (no cross-origin access), otherwise the comma-separated origins without trailing
        slashes. ``*`` is ignored, so it can never re-open the rule.
    """
    raw = str(config.get(SETTING, fallback="") or "").strip()
    if not raw:
        return None
    origins = (item.strip().rstrip("/") for item in raw.split(","))
    return frozenset(item for item in origins if item and item != "*" and item.lower() != "none")


def origin_allowed(request: web.Request) -> bool:
    """Say whether ``request`` may run under :data:`SETTING`.

    Requests without an ``Origin`` header (non-browser clients) and same-origin requests always pass.
    """
    origins = allowed_origins()
    origin = request.headers.get("Origin")
    if origins is None or origin is None:
        return True
    # Sec-Fetch-Site is set by the browser and survives a proxy that rewrites Host.
    if request.headers.get("Sec-Fetch-Site") == "same-origin" or urlsplit(origin).netloc == request.host:
        return True
    return origin in origins


class AgentTalkCorsMixin:
    """Apply :data:`SETTING` to a Navigator view. List it before ``BaseView`` in the bases."""

    @classmethod
    def get_request_config(cls, request: web.Request, request_method: str) -> Mapping[str, ResourceOptions]:
        """Resolve the CORS table ``aiohttp_cors`` uses for both preflight and actual requests."""
        resolved = super().get_request_config(request, request_method)
        origins = allowed_origins()
        if origins is None:
            return resolved
        options = ResourceOptions(allow_credentials=True, expose_headers="*", allow_headers="*", allow_methods="*")
        return dict.fromkeys(origins, options)

    async def _iter(self) -> Any:
        """Refuse an unlisted cross-origin request before the view method runs."""
        if self.request.method != "OPTIONS" and not origin_allowed(self.request):
            raise web.HTTPForbidden(text="This origin is not allowed to call AgentTalk.")
        return await super()._iter()
