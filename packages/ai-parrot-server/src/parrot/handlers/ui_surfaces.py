"""SurfaceNegotiationService + UISurfacesHandler — REST lane for the
ui_surfaces plane (FEAT-492, Module 3).

``SurfaceNegotiationService`` is the SHARED JSON/HTML negotiation service:
both this handler's ``GET`` and ``A2UIHandler``'s mirror route (TASK-2703)
delegate to the same instance/logic so negotiation behavior cannot drift.

``UISurfacesHandler`` (``navigator.views.BaseView`` + ``@is_authenticated()``/
``@user_session()``, the ``AgentTalk``/``DashboardHandler`` idiom) dispatches
on ``match_info``/path suffix inside ``get``/``post``/``delete`` — one
handler class for the whole REST lane (``InfographicTalk`` precedent).

Route registration itself is TASK-2703's job — this module only defines the
service + handler classes.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from aiohttp import web
from navigator.views import BaseView
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_auth.decorators import is_authenticated, user_session
from navigator_session import get_session
from parrot.auth.exceptions import AuthorizationRequired
from parrot.auth.permission import PermissionContext, build_principal_context
from parrot.handlers.navigator_access import ToolGate, authorize_protected_action
from parrot.tools.manager import protected_dispatch, protected_turn_denied
from parrot.handlers.infographic_recipes import get_recipe_runner
from parrot.handlers.models.ui_surfaces import (
    PgUISurfaceStore,
    SurfaceVisibility,
    UISurfaceKind,
    UISurfaceRecord,
)
from parrot.handlers.ui_surfaces_scope import (
    SurfaceScope,
    get_scope_resolver,
    scope_grants,
)
from parrot.outputs.a2ui.models import CreateSurface
from parrot.outputs.a2ui.catalog.base import CatalogValidationError
from parrot.outputs.a2ui.linked import has_data_sources
from parrot.outputs.a2ui.linked.service import LinkedGuardRequired, LinkedSurfaceService, SnapshotError
from parrot.storage.artifacts import ArtifactStore
from pydantic import BaseModel, Field, ValidationError

if TYPE_CHECKING:
    from parrot.tools.infographic_recipes.runner import RecipeRunner

__all__ = [
    "MintShareRequest",
    "PublishSurfaceRequest",
    "RefreshSurfaceRequest",
    "SourceDataRequest",
    "SurfaceNegotiationService",
    "UISurfacesHandler",
    "resolve_surface_access",
]

logger = logging.getLogger("Parrot.UISurfaces")


# ---------------------------------------------------------------------------
# Wire models (spec §2 Data Models)
# ---------------------------------------------------------------------------


class PublishSurfaceRequest(BaseModel):
    """Body of ``POST /api/v1/ui/surfaces`` (frontend pin/save).

    Note: adds ``session_id`` beyond the spec's Data Models block — copying
    from ``ArtifactStore`` needs the full ``(user_id, agent_id, session_id,
    artifact_id)`` composite key (``storage/artifacts.py``); ``user_id``
    comes from the authenticated session, but ``session_id`` has no other
    source. Optional and additive — inline-envelope publishes never need it.
    """

    kind: UISurfaceKind
    title: str
    envelope: dict[str, Any] | None = None
    source_artifact_id: str | None = None
    agent_id: str | None = None
    session_id: str | None = None
    recipe_name: str | None = None
    recipe_owner: str | None = None
    recipe_params: dict[str, Any] = Field(default_factory=dict)
    visibility: SurfaceVisibility = SurfaceVisibility.private
    allowed_groups: list[str] = Field(default_factory=list)
    # NOTE: deliberately NO `tenant` field (spec §2/§6) — the server always
    # sets it from the resolved `SurfaceScope`; pydantic ignores an unknown
    # `tenant` key in the body (default `extra="ignore"`), so a client
    # sending one has no effect.


class RefreshSurfaceRequest(BaseModel):
    """Body of ``POST /api/v1/ui/surfaces/{id}/refresh``."""

    params: dict[str, Any] = Field(default_factory=dict)


class SourceDataRequest(BaseModel):
    """Body of ``POST /api/v1/ui/surfaces/{id}/sources/{key}/data`` — placeholder overrides only (FEAT-636 S2).

    Conditions are NEVER accepted from the client: the server rebuilds them from the persisted descriptor, so
    ``locked`` filters, tenant routing and ``querylimit`` cannot be tampered with.
    """

    params: dict[str, Any] = Field(default_factory=dict)


class MintShareRequest(BaseModel):
    """Body of ``POST /api/v1/ui/surfaces/{id}/share``."""

    expires_at: datetime | None = None
    ttl: bool = False


class PatchVisibilityRequest(BaseModel):
    """Body of ``PATCH /api/v1/ui/surfaces/{id}`` (owner-only)."""

    visibility: SurfaceVisibility
    allowed_groups: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_user_id(request: web.Request) -> str | None:
    """Extract the authenticated user's id from the request/session.

    Mirrors ``handlers/infographic_recipes.py``/``handlers/artifacts.py``'s
    identically-named private helper.
    """
    user = getattr(request, "user", None)
    if user:
        uid = getattr(user, "user_id", None) or getattr(user, "id", None)
        if uid:
            return str(uid)
    try:
        session = await get_session(request)
    except Exception:  # noqa: BLE001
        return None
    if session:
        userinfo = session.get(AUTH_SESSION_OBJECT, {})
        if isinstance(userinfo, dict):
            user_id = userinfo.get("user_id")
            if user_id:
                return str(user_id)
        user_id = session.get("user_id")
        if user_id:
            return str(user_id)
    return None


def _surface_metadata(record: UISurfaceRecord) -> dict[str, Any]:
    """Common JSON metadata block shared by the negotiated GET and list endpoint."""
    return {
        "surface_id": record.surface_id,
        "kind": record.kind.value,
        "title": record.title,
        "refreshable": record.refreshable,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "catalog_id": record.catalog_id,
        "agent_id": record.agent_id,
        "tenant": record.tenant,
        "visibility": record.visibility.value,
        "allowed_groups": record.allowed_groups,
        "recipe_name": record.recipe_name,
        "recipe_params": record.recipe_params,
    }


def owns_surface(record: UISurfaceRecord, user_id: str | None, scope: SurfaceScope | None) -> bool:
    """Return whether the caller owns the surface within the tenant it was saved in."""
    if record.user_id != user_id:
        return False
    return scope is None or record.tenant is None or record.tenant == scope.tenant


async def resolve_surface_access(
    store: PgUISurfaceStore,
    surface_id: str,
    user_id: str | None,
    token: str | None,
    *,
    scope: SurfaceScope | None = None,
    authorize: Callable[[UISurfaceRecord], Awaitable[None]] | None = None,
) -> tuple[UISurfaceRecord | None, tuple[str, int] | None]:
    """Resolve owner-or-scope-or-share access to a surface.

    SHARED between ``UISurfacesHandler`` (this module) and
    ``A2UIHandler``'s mirror route (``handlers/a2ui.py``, TASK-2703/2935) —
    code review follow-up: this rule set was originally duplicated between
    the two handlers (each building its own ``web.Response``); promoted to a
    module-level, framework-response-agnostic function so it cannot drift
    between the two routes. Returns ``(record, None)`` on success, or
    ``(None, (message, status))`` on failure — the caller builds the actual
    ``web.Response`` with its own response helper.

    Access order (FEAT-535): owner -> scope (tenant/group/superuser) ->
    share token -> 404. The scope check runs BEFORE the token check
    because it never needs the caller to have anything out-of-band, but a
    share token still grants access to a surface from a FOREIGN tenant —
    minting/handing out a token is explicit, out-of-band consent that the
    tenant/group rule must not block (spec §2).

    Unknown/foreign-without-token-or-scope id -> 404 (no existence oracle).
    Revoked/expired/missing token (when one WAS supplied) -> 410.
    """
    record = await store.get(surface_id)
    if record is None:
        return None, ("Surface not found", 404)
    needs_share = not owns_surface(record, user_id, scope) and not (scope is not None and scope_grants(record, scope))
    if needs_share:
        if not token:
            return None, ("Surface not found", 404)
        share = await store.resolve_share(token)
        if share is None or share.surface_id != surface_id:
            return None, ("Share link invalid or expired", 410)

    # Policy runs after visibility validation and before any persistent share claim.
    if authorize is not None:
        await authorize(record)
    if needs_share and token and user_id:
        await store.claim_share(token, user_id)
    return record, None


# ---------------------------------------------------------------------------
# SurfaceNegotiationService
# ---------------------------------------------------------------------------


class SurfaceNegotiationService:
    """Shared JSON/HTML negotiation over a stored surface (used by BOTH handlers).

    ``UISurfacesHandler.get()`` and ``A2UIHandler``'s mirror route
    (TASK-2703) both delegate to the SAME logic here so negotiation behavior
    cannot drift between the two routes (spec §2 resolved decision).
    """

    def negotiate(self, request: web.Request) -> str:
        """Resolve the desired content type for the response.

        Priority: ``?format=`` query param (wins) > ``Accept`` header >
        default ``application/json`` (unlike ``InfographicTalk``, whose
        default is HTML — this lane defaults to JSON, spec §2).

        Args:
            request: The incoming aiohttp request.

        Returns:
            ``"application/json"`` or ``"text/html"``.
        """
        fmt = (request.query.get("format") or "").lower()
        if fmt == "html":
            return "text/html"
        if fmt == "json":
            return "application/json"
        accept_header = request.headers.get("Accept", "")
        if "text/html" in accept_header:
            return "text/html"
        return "application/json"

    async def respond(self, record: UISurfaceRecord, accept: str) -> web.Response:
        """Build the negotiated response for a resolved surface record.

        Args:
            record: The persisted surface to serve.
            accept: ``"application/json"`` or ``"text/html"`` (from
                :meth:`negotiate`).

        Returns:
            A JSON envelope+metadata response, or an on-the-fly rendered
            interactive HTML response (501 with an install hint when
            ai-parrot-visualizations is not installed).
        """
        if accept == "text/html":
            return await self._respond_html(record)
        return self._respond_json(record)

    def _respond_json(self, record: UISurfaceRecord) -> web.Response:
        return web.json_response(
            {
                "status": "success",
                "envelope": record.envelope,
                "metadata": _surface_metadata(record),
            }
        )

    async def _respond_html(self, record: UISurfaceRecord) -> web.Response:
        try:
            from parrot.outputs.a2ui_renderers.interactive_html import (
                InteractiveHTMLRenderer,
            )
        except ImportError:
            return web.json_response(
                {
                    "status": "error",
                    "message": (
                        "HTML rendering requires ai-parrot-visualizations. "
                        "Install with: pip install ai-parrot-visualizations"
                    ),
                },
                status=501,
            )
        try:
            envelope = CreateSurface.model_validate(record.envelope)
            renderer = InteractiveHTMLRenderer()
            artifact = await renderer.render(envelope)
        except Exception as exc:  # any render failure is a client-visible 422
            logger.exception("UISurfaces HTML render failed for surface %s", record.surface_id)
            return web.json_response(
                {
                    "status": "error",
                    "message": f"Stored surface could not be rendered: {exc}",
                    "surface_id": record.surface_id,
                },
                status=422,
            )
        return web.Response(body=artifact.content, content_type="text/html")


# ---------------------------------------------------------------------------
# UISurfacesHandler
# ---------------------------------------------------------------------------


@is_authenticated()
@user_session()
class UISurfacesHandler(BaseView):
    """REST lane for the ui_surfaces plane (spec §3 Module 3).

    Dispatches on ``match_info``/path suffix inside ``get``/``post``/
    ``delete`` — one handler class, ``InfographicTalk``/``RecipeHandler``
    idiom — rather than a route per sub-path.
    """

    _logger_name: str = "Parrot.UISurfaces"

    def post_init(self, *args, **kwargs) -> None:
        self.logger = logging.getLogger(self._logger_name)

    # ── Wiring (app-context, InfographicRecipes precedent) ──────────────

    @property
    def store(self) -> PgUISurfaceStore:
        store = self.request.app.get("ui_surfaces_store")
        if store is None:
            store = PgUISurfaceStore()
            self.request.app["ui_surfaces_store"] = store
        return store

    @property
    def negotiation(self) -> SurfaceNegotiationService:
        service = self.request.app.get("ui_surfaces_negotiation")
        if service is None:
            service = SurfaceNegotiationService()
            self.request.app["ui_surfaces_negotiation"] = service
        return service

    def _linked_service(self) -> LinkedSurfaceService:
        """Return the app's cached linked-surface service.

        A missing guard is intentionally deferred to the service, which only
        rejects linked envelopes and leaves baked envelopes unchanged.
        """
        service = self.request.app.get("linked_surface_service")
        if service is None:
            service = LinkedSurfaceService(guard=self.request.app.get("dataplane_guard"))
            self.request.app["linked_surface_service"] = service
        return service

    def _recipe_runner(self) -> RecipeRunner | None:
        """Reuse the process-wide RecipeRunner wired by ``register_recipe_routes()``."""
        return self.request.app.get("recipe_runner") or get_recipe_runner()

    def _artifact_store(self) -> ArtifactStore | None:
        return self.request.app.get("artifact_store")

    async def _user_id(self) -> str | None:
        return await _get_user_id(self.request)

    async def _scope(self) -> SurfaceScope:
        """Resolve the caller's :class:`SurfaceScope` for this request.

        Resolved ONCE per request via the host's installed
        ``app["ui_surfaces_scope_resolver"]`` (or the default session
        resolver) — never re-resolved per store call.
        """
        return await get_scope_resolver(self.request.app).resolve(self.request)

    def _error(self, message: str, *, status: int = 400) -> web.Response:
        """Build a JSON error response directly via ``json_response``.

        ``BaseView.error()`` only recognizes a fixed status whitelist
        (400/401/403/404/406/412/428 — ``navigator/views/base.py``) and
        silently falls back to ``HTTPBadRequest`` (400) for anything else
        (the same landmine documented in ``handlers/comm_center.py``'s
        ``_map_error``) — this handler needs 409/410/422/500/501/502/503 too,
        so every error response is built directly instead, matching
        ``RecipeHandler._error_response``'s approach in the sibling
        ``infographic_recipes.py`` handler.
        """
        return self.json_response({"status": "error", "message": message}, status=status)

    # ── Public HTTP verbs ────────────────────────────────────────────────

    async def get(self) -> web.Response:
        """``GET /api/v1/ui/surfaces[/{surface_id}]``."""
        surface_id = self.request.match_info.get("surface_id")
        user_id = await self._user_id()
        scope = await self._scope()
        if surface_id:
            return await self._get_one(surface_id, user_id, scope)
        return await self._get_list(user_id, scope)

    async def post(self) -> web.Response:
        """Dispatch ``POST`` by path suffix: ``/sources/{key}/data``, ``/refresh``, ``/share``, or pin/save."""
        path = self.request.path
        if path.endswith("/data"):
            return await self._source_data()
        if path.endswith("/refresh"):
            return await self._refresh()
        if path.endswith("/share"):
            return await self._mint_share()
        return await self._pin_save()

    async def patch(self) -> web.Response:
        """``PATCH /api/v1/ui/surfaces/{surface_id}`` — owner-only visibility change.

        Rides the existing ``/{surface_id}`` view (``manager.py`` untouched,
        spec §2/§6) — aiohttp's ``View`` dispatches any HTTP verb to a
        same-named coroutine.
        """
        return await self._patch_visibility()

    async def delete(self) -> web.Response:
        """Dispatch ``DELETE``: revoke a share token, or delete a surface."""
        surface_id = self.request.match_info.get("surface_id")
        token = self.request.match_info.get("token")
        if token:
            return await self._revoke_share(surface_id, token)
        return await self._delete_surface(surface_id)

    # ── GET ──────────────────────────────────────────────────────────────

    async def _resolve_surface_for_access(
        self,
        surface_id: str,
        user_id: str | None,
        token: str | None,
        scope: SurfaceScope | None = None,
        *,
        authorize: Callable[[UISurfaceRecord], Awaitable[None]] | None = None,
    ) -> tuple[UISurfaceRecord | None, web.Response | None]:
        """Resolve owner-or-scope-or-share access to a surface.

        Thin wrapper building this handler's OWN ``web.Response`` from the
        SHARED :func:`resolve_surface_access` rule set (module-level —
        also used by ``A2UIHandler``'s mirror route, TASK-2703/2935 — so the
        rule set cannot drift between the two routes).

        Returns:
            ``(record, None)`` on success, or ``(None, error_response)``.
        """
        record, error = await resolve_surface_access(
            self.store, surface_id, user_id, token, scope=scope, authorize=authorize
        )
        if error is None:
            return record, None
        message, status = error
        # self._error() always builds the response directly via
        # json_response — never BaseView.error() and its status whitelist
        # landmine (see _error's own docstring) — so any status works here,
        # including 410 (NOT in that whitelist).
        return None, self._error(message, status=status)

    async def _get_one(self, surface_id: str, user_id: str | None, scope: SurfaceScope) -> web.Response:
        qs = self.query_parameters(self.request)
        token = qs.get("share")

        async def authorize_read(surface: UISurfaceRecord) -> None:
            """Check the stored agent for a signed-in reader before claiming a share."""
            if user_id:
                await self._surface_gate(surface.agent_id, user_id)

        record, err = await self._resolve_surface_for_access(
            surface_id, user_id, token, scope, authorize=authorize_read
        )
        if err is not None:
            return err
        accept = self.negotiation.negotiate(self.request)
        return await self.negotiation.respond(record, accept)

    async def _get_list(self, user_id: str | None, scope: SurfaceScope) -> web.Response:
        if not user_id:
            return self._error("User ID not found in session", status=401)
        qs = self.query_parameters(self.request)
        kind_str = qs.get("kind")
        kind: UISurfaceKind | None = None
        if kind_str:
            try:
                kind = UISurfaceKind(kind_str)
            except ValueError:
                return self._error(f"Unknown kind: {kind_str!r}", status=400)

        visible = await self.store.list_visible(scope, kind=kind)
        visible = [r for r in visible if owns_surface(r, user_id, scope) or scope_grants(r, scope)]
        shared = await self.store.list_shared_with(user_id)
        if kind is not None:
            shared = [r for r in shared if r.kind == kind]

        items = self._tag_and_merge(user_id, visible, shared)
        return self.json_response({"status": "success", "count": len(items), "surfaces": items})

    def _tag_and_merge(
        self, user_id: str | None, visible: list[UISurfaceRecord], shared: list[UISurfaceRecord]
    ) -> list[dict[str, Any]]:
        """Dedupe ``visible`` (owner ∪ tenant ∪ group ∪ superuser) with
        ``shared`` (token-claimed) by ``surface_id``, tagging ``access``.

        A surface both token-shared and tenant/group-visible is reported
        ONCE, tagged by the ``visible`` pass — "visible wins over shared,
        owner wins over both" (spec §7 Known Risk).
        """
        tagged: dict[str, dict[str, Any]] = {}
        for record in visible:
            access = "owner" if record.user_id == user_id else "tenant"
            tagged[record.surface_id] = {**_surface_metadata(record), "access": access}
        for record in shared:
            if record.surface_id in tagged:
                continue
            tagged[record.surface_id] = {**_surface_metadata(record), "access": "shared"}
        return list(tagged.values())

    # ── POST: pin/save ──────────────────────────────────────────────────

    async def _surface_gate(self, agent_id: str | None, user_id: str | None) -> ToolGate:
        """Authorize the caller independently of any share or recipe owner's data permissions."""
        context = await authorize_protected_action(
            self.request, action="agent:chat", resource_name=agent_id or "infographic_service"
        )
        if context.user_id != user_id:
            raise web.HTTPForbidden(reason="Access denied")
        return ToolGate(self.request, context)

    async def _pin_save(self) -> web.Response:
        user_id = await self._user_id()
        if not user_id:
            return self._error("User ID not found in session", status=401)
        scope = await self._scope()
        try:
            body = await self.request.json()
        except Exception:  # noqa: BLE001
            return self._error("Invalid JSON body", status=400)
        if not isinstance(body, dict):
            return self._error("Request body must be a JSON object", status=400)

        try:
            req = PublishSurfaceRequest.model_validate(body)
        except ValidationError as exc:
            return self.json_response(
                {"status": "error", "message": "Invalid request", "errors": exc.errors()},
                status=400,
            )

        if req.visibility is not SurfaceVisibility.private and scope.tenant is None:
            return self._error("visibility requires a tenant scope", status=422)

        has_inline = req.envelope is not None
        has_artifact = req.source_artifact_id is not None
        if has_inline == has_artifact:
            return self._error("Exactly one of envelope or source_artifact_id is required", status=400)

        gate = await self._surface_gate(req.agent_id, user_id)
        with protected_dispatch(gate.context, gate):
            return await self._save_authorized_surface(req, scope, gate.context)

    async def _save_authorized_surface(
        self, req: PublishSurfaceRequest, scope: SurfaceScope, owner_pctx: PermissionContext
    ) -> web.Response:
        """Validate and persist a surface with the caller's server-resolved permissions."""
        user_id = owner_pctx.user_id
        if req.envelope is not None:
            envelope_dict = req.envelope
        else:
            artifact_store = self._artifact_store()
            if artifact_store is None:
                # 503 is NOT in BaseView.error()'s status whitelist — build
                # the response directly (same reasoning as the 410 above).
                return self.json_response(
                    {"status": "error", "message": "Artifact store not available"},
                    status=503,
                )
            if not req.agent_id or not req.session_id:
                return self._error(
                    "agent_id and session_id are required to copy from an artifact",
                    status=400,
                )
            artifact = await artifact_store.get_artifact(
                user_id=user_id,
                agent_id=req.agent_id,
                session_id=req.session_id,
                artifact_id=req.source_artifact_id,
            )
            if artifact is None or artifact.definition is None:
                return self._error(f"Artifact {req.source_artifact_id} not found", status=404)
            envelope_dict = artifact.definition

        try:
            envelope = CreateSurface.model_validate(envelope_dict)
        except ValidationError as exc:
            return self.json_response(
                {"status": "error", "message": "Invalid envelope", "errors": exc.errors()},
                status=400,
            )

        envelope_dump = envelope.model_dump(by_alias=True, mode="json")
        if has_data_sources(envelope):
            service = self._linked_service()
            try:
                await service.validate_for_persistence(
                    envelope, owner_pctx=owner_pctx, recipe_backed=req.recipe_name is not None
                )
                envelope_dump = await service.ensure_snapshot(envelope_dump, owner_pctx=owner_pctx)
            except LinkedGuardRequired:
                return self.json_response(
                    {"status": "error", "message": "Linked surfaces require a configured data-plane guard"},
                    status=403,
                )
            except AuthorizationRequired:
                return self.json_response({"status": "error", "message": "Data source not permitted"}, status=403)
            except CatalogValidationError as exc:
                return self.json_response(
                    {"status": "error", "message": "Invalid linked envelope", "errors": exc.issues}, status=422
                )
            except SnapshotError as exc:
                return self.json_response(
                    {"status": "error", "message": "Data source unavailable", "code": exc.code}, status=exc.status
                )

        if protected_turn_denied():
            raise web.HTTPForbidden(reason="Access denied")
        now = datetime.now(UTC)
        record = UISurfaceRecord(
            surface_id=str(uuid.uuid4()),
            kind=req.kind,
            title=req.title,
            envelope=envelope_dump,
            catalog_id=envelope.catalog_id,
            agent_id=req.agent_id or "",
            user_id=user_id,
            session_id=req.session_id,
            recipe_name=req.recipe_name,
            recipe_owner=req.recipe_owner,
            recipe_params=req.recipe_params,
            tenant=scope.tenant,  # server-set, NEVER from the body (spec §2/§6)
            visibility=req.visibility,
            allowed_groups=req.allowed_groups,
            created_at=now,
            updated_at=now,
        )
        surface_id = await self.store.save(record)
        return self.json_response({"status": "success", "surface_id": surface_id}, status=201)

    # ── POST: refresh ────────────────────────────────────────────────────

    async def _refresh(self) -> web.Response:
        surface_id = self.request.match_info.get("surface_id")
        if not surface_id:
            return self._error("surface_id is required", status=400)

        user_id = await self._user_id()
        scope = await self._scope()
        qs = self.query_parameters(self.request)
        token = qs.get("share")
        gate: ToolGate | None = None

        async def authorize_refresh(surface: UISurfaceRecord) -> None:
            """Check the stored agent before claiming a share or running a refresh."""
            nonlocal gate
            gate = await self._surface_gate(surface.agent_id, user_id)

        record, err = await self._resolve_surface_for_access(
            surface_id, user_id, token, scope, authorize=authorize_refresh
        )
        if err is not None:
            return err
        if gate is None:
            raise web.HTTPForbidden(reason="Access denied")

        if not record.refreshable:
            return self.json_response(
                {
                    "status": "error",
                    "message": "Surface has no recipe_ref and cannot be refreshed",
                    "refreshable": False,
                },
                status=409,
            )

        try:
            body = await self.request.json()
        except Exception:  # noqa: BLE001
            body = {}
        req = RefreshSurfaceRequest.model_validate(body if isinstance(body, dict) else {})
        # Share-bearer refresh runs with the OWNER's PermissionContext —
        # never the bearer's identity (spec Known Risk).
        owner_pctx = (
            gate.context
            if owns_surface(record, user_id, scope)
            else build_principal_context(record.user_id, channel="ui_surfaces", tenant_id=record.tenant)
        )
        with protected_dispatch(gate.context, gate):
            return await self._refresh_authorized(surface_id, record, req, owner_pctx)

    async def _refresh_authorized(
        self, surface_id: str, record: UISurfaceRecord, req: RefreshSurfaceRequest, owner_pctx: PermissionContext
    ) -> web.Response:
        """Run refresh under caller dispatch policy and the surface owner's data permissions."""
        if record.recipe_name is None:
            return await self._refresh_linked(surface_id, record, req, owner_pctx)

        # Param precedence: request > stored recipe_params > recipe defaults
        # (recipe defaults are applied inside RecipeRunner._resolve_params_or_raise).
        merged_params = {**record.recipe_params, **req.params}

        runner = self._recipe_runner()
        if runner is None:
            # 500 is NOT in BaseView.error()'s status whitelist — build the
            # response directly (same reasoning as the 410/503 above).
            return self.json_response(
                {"status": "error", "message": "recipe_runner is not configured"},
                status=500,
            )

        from parrot.tools.infographic_recipes.runner import (
            RecipeRunException,
        )  # noqa: PLC0415 — lazy on purpose (FEAT-668)

        try:
            artifact = await runner.run(
                record.recipe_name,
                params=merged_params,
                pctx=owner_pctx,
                recipe_owner=record.recipe_owner,
                include_envelope=True,
            )
        except RecipeRunException as exc:
            status = 502 if exc.error.stage == "data" else 422
            return self.json_response({"status": "error", **exc.error.model_dump()}, status=status)
        except Exception as exc:
            self.logger.exception("UISurfaces refresh failed")
            return self.json_response({"status": "error", "message": str(exc)}, status=500)

        if protected_turn_denied():
            raise web.HTTPForbidden(reason="Access denied")
        envelope_dump = artifact.metadata.get("source_envelope")
        if envelope_dump is None:
            return self.json_response({"status": "error", "message": "Refresh did not produce an envelope"}, status=500)

        await self.store.update_envelope(surface_id, envelope_dump, merged_params)
        updated = await self.store.get(surface_id)
        accept = self.negotiation.negotiate(self.request)
        return await self.negotiation.respond(updated, accept)

    async def _refresh_linked(
        self,
        surface_id: str,
        record: UISurfaceRecord,
        req: RefreshSurfaceRequest,
        owner_pctx: Any,
    ) -> web.Response:
        """Refresh descriptors under their source tenants and persist conditionally."""
        service = self._linked_service()
        try:
            outcome = await service.refresh(record.envelope, params=req.params, owner_pctx=owner_pctx)
        except LinkedGuardRequired:
            return self.json_response(
                {"status": "error", "message": "Linked surfaces require a data-plane guard"}, status=403
            )
        except AuthorizationRequired:
            return self.json_response({"status": "error", "message": "Data source not permitted"}, status=403)

        if outcome.error_status is not None:
            return self.json_response(
                {"status": "error", "message": "Data source unavailable", "code": outcome.error_code},
                status=outcome.error_status,
            )

        if protected_turn_denied():
            raise web.HTTPForbidden(reason="Access denied")
        ok = await self.store.update_envelope(
            surface_id,
            outcome.envelope,
            record.recipe_params,
            expected_updated_at=record.updated_at,
        )
        if not ok:
            newer = await self.store.get(surface_id)
            metadata = newer.envelope.get("metadata") if newer is not None else None
            extensions = metadata.get("extensions") if isinstance(metadata, dict) else None
            sources = extensions.get("parrot_data_sources") if isinstance(extensions, dict) else None
            stamps = [source.get("snapshot_at") for source in sources.values() if source.get("snapshot_at")]
            return self.json_response(
                {"status": "error", "error": "stale refresh", "snapshot_at": max(stamps) if stamps else None},
                status=409,
            )

        updated = await self.store.get(surface_id)
        accept = self.negotiation.negotiate(self.request)
        response = await self.negotiation.respond(updated, accept)
        if outcome.warnings:
            response.headers["X-Parrot-Refresh-Warnings"] = json.dumps(outcome.warnings)
        return response

    async def _source_data(self) -> web.Response:
        """``POST /api/v1/ui/surfaces/{surface_id}/sources/{key}/data`` — guarded one-source fetch (FEAT-636).

        Returns ``{"status", "key", "rows", "truncated", "snapshot_at", "warnings"}``; never persists.
        Identity: any authenticated caller → their own pctx; an ANONYMOUS share-token viewer → the owner's pctx.
        """
        surface_id = self.request.match_info.get("surface_id")
        key = self.request.match_info.get("key")
        if not surface_id or not key:
            return self._error("surface_id and key are required", status=400)
        user_id = await self._user_id()
        scope = await self._scope()
        token = self.query_parameters(self.request).get("share")
        gate: ToolGate | None = None

        async def authorize_data(surface: UISurfaceRecord) -> None:
            """Check the stored agent for a signed-in caller before claiming a share."""
            nonlocal gate
            if user_id:
                gate = await self._surface_gate(surface.agent_id, user_id)

        record, err = await self._resolve_surface_for_access(
            surface_id, user_id, token, scope, authorize=authorize_data
        )
        if err is not None:
            return err
        if record.recipe_name is not None or not has_data_sources(record.envelope):
            return self._error("Surface has no linked data sources", status=404)
        try:
            body = await self.request.json()
        except Exception:  # noqa: BLE001
            body = {}
        try:
            req = SourceDataRequest.model_validate(body if isinstance(body, dict) else {})
        except ValidationError as exc:
            return self._error(f"Invalid request: {exc.errors()[0]['msg']}", status=400)

        # Owner pctx ONLY for an anonymous share viewer (FEAT-636 AC8 / §3 M5:
        # "share-token access (no session user)"). An authenticated caller
        # always runs under their OWN pctx, however access was granted, so a
        # share token can never lend them the owner's PBAC (issue:ca055067b827).
        if gate is not None:
            pctx = gate.context
        else:
            pctx = build_principal_context(record.user_id, channel="ui_surfaces", tenant_id=record.tenant)
        try:
            outcome = await self._linked_service().fetch_source(record.envelope, key, params=req.params, pctx=pctx)
        except LinkedGuardRequired:
            return self.json_response(
                {"status": "error", "message": "Linked surfaces require a data-plane guard"}, status=403
            )
        except AuthorizationRequired:
            return self.json_response({"status": "error", "message": "Data source not permitted"}, status=403)

        if outcome.error_status is not None:
            return self.json_response(
                {"status": "error", "message": "Data source unavailable", "code": outcome.error_code},
                status=outcome.error_status,
            )
        return self.json_response(
            {
                "status": "success",
                "key": key,
                "rows": outcome.rows,
                "truncated": outcome.truncated,
                "snapshot_at": outcome.snapshot_at.isoformat() if outcome.snapshot_at else None,
                "warnings": outcome.warnings,
            }
        )

    # ── PATCH: visibility ────────────────────────────────────────────────

    async def _patch_visibility(self) -> web.Response:
        """Owner-only visibility/``allowed_groups`` change (spec §2/§3).

        Ownership is checked the same way ``_mint_share``/``_revoke_share``
        already do in this file — a single ``store.get()`` compared in
        Python — so the tenant-rule check below never runs (and never
        leaks whether a surface exists) for anyone but the confirmed owner.
        ``store.update_visibility`` ALSO enforces ownership in SQL
        (``WHERE surface_id = $1 AND user_id = $2``, spec §7); the ``404``
        after it is a defensive fallback (e.g. deleted between the two
        calls), never the primary gate.
        """
        surface_id = self.request.match_info.get("surface_id")
        if not surface_id:
            return self._error("surface_id is required", status=400)
        user_id = await self._user_id()
        if not user_id:
            return self._error("User ID not found in session", status=401)

        try:
            body = await self.request.json()
        except Exception:  # noqa: BLE001
            return self._error("Invalid JSON body", status=400)
        if not isinstance(body, dict):
            return self._error("Request body must be a JSON object", status=400)
        try:
            req = PatchVisibilityRequest.model_validate(body)
        except ValidationError as exc:
            return self.json_response(
                {"status": "error", "message": "Invalid request", "errors": exc.errors()},
                status=400,
            )

        record = await self.store.get(surface_id)
        if record is None or not owns_surface(record, user_id, await self._scope()):
            return self._error("Surface not found", status=404)

        if req.visibility is not SurfaceVisibility.private and record.tenant is None:
            return self._error("visibility requires a tenant on the surface", status=422)

        ok = await self.store.update_visibility(surface_id, user_id, req.visibility, req.allowed_groups)
        if not ok:
            return self._error("Surface not found", status=404)

        updated = await self.store.get(surface_id)
        return self.json_response({"status": "success", "metadata": _surface_metadata(updated)})

    # ── POST: share mint ─────────────────────────────────────────────────

    async def _mint_share(self) -> web.Response:
        surface_id = self.request.match_info.get("surface_id")
        if not surface_id:
            return self._error("surface_id is required", status=400)
        user_id = await self._user_id()
        record = await self.store.get(surface_id)
        if record is None or not owns_surface(record, user_id, await self._scope()):
            return self._error("Surface not found", status=404)

        try:
            body = await self.request.json()
        except Exception:  # noqa: BLE001
            body = {}
        try:
            req = MintShareRequest.model_validate(body if isinstance(body, dict) else {})
        except ValidationError as exc:
            return self.json_response(
                {"status": "error", "message": "Invalid request", "errors": exc.errors()},
                status=400,
            )

        share = await self.store.mint_share(surface_id, expires_at=req.expires_at, use_default_ttl=req.ttl)
        return self.json_response(
            {
                "status": "success",
                "token": share.token,
                "expires_at": share.expires_at.isoformat() if share.expires_at else None,
                "permissions": share.permissions,
            },
            status=201,
        )

    # ── DELETE ───────────────────────────────────────────────────────────

    async def _delete_surface(self, surface_id: str | None) -> web.Response:
        if not surface_id:
            return self._error("surface_id is required", status=400)
        user_id = await self._user_id()
        deleted = await self.store.delete(surface_id, user_id or "")
        if not deleted:
            return self._error("Surface not found", status=404)
        return self.json_response({"status": "success"})

    async def _revoke_share(self, surface_id: str | None, token: str) -> web.Response:
        if not surface_id:
            return self._error("surface_id is required", status=400)
        user_id = await self._user_id()
        record = await self.store.get(surface_id)
        if record is None or not owns_surface(record, user_id, await self._scope()):
            return self._error("Surface not found", status=404)
        revoked = await self.store.revoke_share(token, surface_id)
        if not revoked:
            return self._error("Share token not found", status=404)
        return self.json_response({"status": "success"})
