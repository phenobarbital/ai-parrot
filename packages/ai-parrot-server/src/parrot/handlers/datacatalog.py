"""Administrative and caller-visible REST catalog endpoints."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from aiohttp import web
from navigator.views import BaseView
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_auth.decorators import is_authenticated, user_session
from navigator_session import get_session
from pydantic import ValidationError

from parrot.auth.permission import PermissionContext, UserSession
from parrot.datacatalog.caller import CallerScope, PbacClearanceResolver
from parrot.datacatalog.catalog import DataCatalog, set_default_clearance_resolver
from parrot.datacatalog.confine import check_model_conditions
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality
from parrot.datacatalog.pg import PgCatalogStore
from parrot.datacatalog.refresh import refresh_metadata
from parrot.datacatalog.store import CatalogStore, CatalogVersionConflict
from parrot.handlers.scope import RequestScope, get_scope_resolver

_COLLECTION_TYPES = (list, tuple, set, frozenset)
# What an entry reads. A tenant administrator may keep these, but not choose them freely.
_SOURCE_FIELDS = ("tenant", "payload", "connection_env", "tenant_key", "source_tenant")


def _extract_string_collection(raw: Any) -> frozenset[str]:
    """Return non-empty strings from a list/tuple/set/frozenset; ignore any other type."""
    if not isinstance(raw, _COLLECTION_TYPES):
        return frozenset()
    return frozenset(item for item in raw if isinstance(item, str) and item)


def _format_validation_errors(exc: ValidationError) -> list[dict[str, Any]]:
    """Return sanitized field locations and messages without echoing client input."""
    return [
        {
            "loc": list(err.get("loc", ())),
            "msg": str(err.get("msg", "Invalid value")),
            "type": str(err.get("type", "value_error")),
        }
        for err in exc.errors(include_url=False, include_input=False)
    ]


@is_authenticated()
@user_session()
async def register_catalog_clearance(app: Any) -> None:
    """On startup, make every agent-side data catalog use the server's PBAC clearance policy."""
    pdp = app.get("abac")
    evaluator = getattr(pdp, "_evaluator", None) or getattr(pdp, "evaluator", None)
    if evaluator is not None:
        set_default_clearance_resolver(PbacClearanceResolver(evaluator))


class DataCatalogHandler(BaseView):
    """CRUD and refresh with scope checks on both existing and proposed namespaces."""

    def post_init(self, *args: Any, **kwargs: Any) -> None:
        """Initialize the handler audit logger."""
        self.logger = logging.getLogger(__name__)

    @property
    def store(self) -> CatalogStore:
        """Return ``app['data_catalog_store']`` or a lazily created ``PgCatalogStore``."""
        store = self.request.app.get("data_catalog_store")
        if store is None:
            store = PgCatalogStore()
            self.request.app["data_catalog_store"] = store
        return store

    async def _scope(self) -> RequestScope:
        """Resolve the caller scope once per request."""
        return await get_scope_resolver(self.request.app).resolve(self.request)

    def _error(self, message: str, *, status: int = 400) -> web.Response:
        """Build a JSON error response directly without BaseView status whitelisting."""
        return self.json_response({"status": "error", "message": message}, status=status)

    def _is_refresh_path(self) -> bool:
        """Return True when the request targets ``/api/v1/datacatalog/{entry_id}/refresh``."""
        return self.request.path.rstrip("/").endswith("/refresh")

    def _is_admin(self, scope: RequestScope) -> bool:
        """Return True when the caller may administer catalog entries."""
        return bool(scope.may_administer or scope.is_superuser)

    def _pbac_evaluator(self) -> Any | None:
        """Return the shared PBAC evaluator from ``app['abac']`` when available."""
        pdp = self.request.app.get("abac")
        if pdp is None:
            return None
        evaluator = getattr(pdp, "_evaluator", None)
        if evaluator is None:
            evaluator = getattr(pdp, "evaluator", None)
        return evaluator

    def _clearance_resolver(self) -> PbacClearanceResolver | None:
        """Build a per-request PBAC clearance resolver when the shared evaluator is installed."""
        evaluator = self._pbac_evaluator()
        if evaluator is None:
            return None
        return PbacClearanceResolver(evaluator)

    async def _permission_context(self, scope: RequestScope) -> PermissionContext | None:
        """Build a ``PermissionContext`` from server-resolved request/session claims."""
        if not scope.user_id:
            return None

        roles: set[str] = set()
        user = getattr(self.request, "user", None)
        if user is not None:
            roles.update(_extract_string_collection(getattr(user, "roles", None)))

        try:
            session = await get_session(self.request)
        except Exception:  # noqa: BLE001 - fail closed without leaking session backend errors
            session = None

        if session is not None:
            try:
                roles.update(_extract_string_collection(session.get("roles")))
                userinfo = session.get(AUTH_SESSION_OBJECT)
                if isinstance(userinfo, dict):
                    roles.update(_extract_string_collection(userinfo.get("roles")))
            except Exception:  # noqa: BLE001
                pass

        tenant_id = scope.tenant or (next(iter(sorted(scope.tenants))) if scope.tenants else scope.user_id)
        metadata: dict[str, Any] = {
            "groups": sorted(scope.groups),
            "programs": sorted(scope.tenants),
        }
        return PermissionContext(
            session=UserSession(
                user_id=scope.user_id,
                tenant_id=tenant_id,
                roles=frozenset(roles),
                metadata=metadata,
            ),
            channel="http",
        )

    async def _caller_scope(self, scope: RequestScope) -> CallerScope:
        """Adapt ``RequestScope`` and server-resolved claims into ``CallerScope``."""
        pctx = await self._permission_context(scope)
        return CallerScope.from_request_scope(scope, pctx=pctx)

    async def _effective_clearance(
        self,
        catalog: DataCatalog,
        clearance_resolver: PbacClearanceResolver | None,
        caller: CallerScope,
    ) -> Confidentiality:
        """Resolve the caller's clearance fail-closed for admin inactive visibility."""
        if caller.anonymous:
            return Confidentiality.PUBLIC
        if clearance_resolver is None:
            return catalog.authenticated_clearance
        try:
            return Confidentiality(await clearance_resolver.clearance(caller))
        except Exception as exc:  # noqa: BLE001 - fail closed on any resolver failure
            self.logger.warning("Catalog clearance defaulted to PUBLIC: resolver failed: %s", exc)
            return Confidentiality.PUBLIC

    def _authorize_namespace(self, tenant: str | None, scope: RequestScope) -> web.Response | None:
        """Enforce administered-tenant and global-superuser write rules; return 403 or ``None``."""
        if tenant is None:
            if not scope.is_superuser:
                return self._error("Global catalog entries require a superuser", status=403)
            return None
        if scope.is_superuser:
            return None
        # ``may_administer`` covers ``scope.tenant`` only, not every membership.
        if tenant != scope.tenant:
            return self._error("Tenant is outside the caller's authorized scope", status=403)
        return None

    def _authorize_source(
        self, entry: CatalogEntry, scope: RequestScope, existing: CatalogEntry | None = None
    ) -> web.Response | None:
        """Limit the data a non-superuser can point an entry at; return 403 or ``None``.

        A tenant administrator may publish only a query slug owned by their own tenant, with no
        connection override. Anything else (connections, SQL, tables, files) needs a superuser,
        although descriptive fields of an existing entry stay editable.
        """
        if scope.is_superuser:
            return None
        if existing is not None and all(
            getattr(entry, name) == getattr(existing, name) for name in _SOURCE_FIELDS
        ):
            return None
        allowed = (
            entry.payload.kind == "query_slug"
            and entry.source_tenant == entry.tenant
            and entry.connection_env is None
        )
        if allowed:
            try:
                check_model_conditions(entry.payload.permanent_filter or {}, ())
            except PermissionError:
                allowed = False
        if allowed:
            return None
        return self._error(
            "Only a superuser may publish this data source; tenant administrators may publish "
            "query slugs of their own tenant",
            status=403,
        )

    async def _write_gate(self) -> RequestScope | web.Response:
        """Run the ordered 401/403 authentication and administrator gates."""
        scope = await self._scope()
        if not scope.user_id:
            return self._error("Authentication required", status=401)
        if not self._is_admin(scope):
            return self._error("Administrator privileges are required", status=403)
        return scope

    async def _parse_json_object(self) -> dict[str, Any] | web.Response:
        """Decode a JSON object request body without echoing raw client input."""
        try:
            raw = await self.request.json()
        except Exception:  # noqa: BLE001 - any body decoding failure is a client error
            return self._error("Invalid JSON body", status=422)
        if not isinstance(raw, dict):
            return self._error("Request body must be a JSON object", status=422)
        return raw

    def _validate_entry(self, raw: dict[str, Any]) -> CatalogEntry | web.Response:
        """Validate a catalog entry payload with sanitized error reporting."""
        try:
            return CatalogEntry.model_validate(raw)
        except ValidationError as exc:
            return self.json_response(
                {
                    "status": "error",
                    "message": "Invalid catalog entry",
                    "errors": _format_validation_errors(exc),
                },
                status=422,
            )

    def _audit(self, action: str, *, scope: RequestScope, entry: CatalogEntry) -> None:
        """Record a sanitized INFO audit entry with identity and record identifiers only."""
        self.logger.info(
            "Catalog entry %s: user_id=%s entry_id=%s tenant=%s name=%s",
            action,
            scope.user_id,
            entry.entry_id,
            entry.tenant,
            entry.name,
        )

    def _admin_can_see_inactive(
        self,
        entry: CatalogEntry,
        *,
        scope: RequestScope,
        effective_tenants: frozenset[str],
        clearance: Confidentiality,
    ) -> bool:
        """Check whether an administrator may see a specific inactive row."""
        if entry.is_active or entry.confidentiality > clearance:
            return False
        if entry.tenant is None:
            return scope.is_superuser
        return entry.tenant in effective_tenants

    async def get(self) -> web.Response:
        """List or return one visible entry; hidden entry ids are 404."""
        if self._is_refresh_path():
            return self._error("Method not allowed", status=405)

        scope = await self._scope()
        if not scope.user_id:
            return self._error("Authentication required", status=401)

        caller = await self._caller_scope(scope)
        clearance_resolver = self._clearance_resolver()
        entry_id = self.request.match_info.get("entry_id")

        if entry_id:
            catalog = DataCatalog(self.store, clearance=clearance_resolver)
            view = await catalog.resolve(caller)
            for resolved in view.entries:
                if resolved.entry.entry_id == entry_id:
                    return self.json_response(resolved.entry.model_dump(mode="json"), status=200)

            if self._is_admin(scope):
                existing = await self.store.get(entry_id)
                if existing is not None:
                    clearance = await self._effective_clearance(catalog, clearance_resolver, caller)
                    if self._admin_can_see_inactive(
                        existing,
                        scope=scope,
                        effective_tenants=caller.effective_tenants(),
                        clearance=clearance,
                    ):
                        return self.json_response(existing.model_dump(mode="json"), status=200)

            return self._error("Catalog entry not found", status=404)

        query = self.request.query
        category = query.get("category") or None
        data_type = query.get("data_type") or None
        product = query.get("product") or None
        query_tenant = query.get("tenant") or None

        base_tenants = caller.effective_tenants()
        if query_tenant is not None and query_tenant not in base_tenants:
            return self.json_response([], status=200)

        grant: CatalogGrant | None = None
        if any(value is not None for value in (category, data_type, product, query_tenant)):
            grant = CatalogGrant(
                categories=[category] if category is not None else None,
                data_types=[data_type] if data_type is not None else None,
                products=[product] if product is not None else None,
                tenant=query_tenant,
            )

        catalog = DataCatalog(self.store, grant=grant, clearance=clearance_resolver)
        view = await catalog.resolve(caller)

        entries: list[CatalogEntry] = []
        seen_ids: set[str | None] = set()
        for resolved in view.entries:
            if resolved.entry.entry_id in seen_ids:
                continue
            seen_ids.add(resolved.entry.entry_id)
            entries.append(resolved.entry)

        if self._is_admin(scope):
            effective_tenants = caller.effective_tenants(query_tenant)
            clearance = await self._effective_clearance(catalog, clearance_resolver, caller)
            all_rows = await self.store.list(
                tenants=effective_tenants,
                grant=grant,
                include_inactive=True,
            )
            for row in all_rows:
                if row.entry_id in seen_ids:
                    continue
                if grant is not None and not grant.matches(row):
                    continue
                if self._admin_can_see_inactive(
                    row,
                    scope=scope,
                    effective_tenants=effective_tenants,
                    clearance=clearance,
                ):
                    seen_ids.add(row.entry_id)
                    entries.append(row)

        return self.json_response([entry.model_dump(mode="json") for entry in entries], status=200)

    async def _handle_refresh(self) -> web.Response:
        """Refresh metadata for an authorized entry via CAS save without partial writes."""
        gate = await self._write_gate()
        if isinstance(gate, web.Response):
            return gate
        scope = gate

        entry_id = self.request.match_info.get("entry_id")
        if not entry_id:
            return self._error("entry_id is required", status=400)

        existing = await self.store.get(entry_id)
        if existing is None:
            return self._error("Catalog entry not found", status=404)

        denied = self._authorize_namespace(existing.tenant, scope)
        if denied is not None:
            return denied

        body_tenant: str | None = None
        read_fn = getattr(self.request, "read", None)
        if callable(read_fn):
            raw_body = await read_fn()
            if raw_body and raw_body.strip():
                try:
                    parsed = json.loads(raw_body.decode("utf-8"))
                except Exception:  # noqa: BLE001 - any body decoding failure is a client error
                    return self._error("Invalid JSON body", status=422)
                if not isinstance(parsed, dict):
                    return self._error("Request body must be a JSON object", status=422)
                raw_tenant = parsed.get("tenant")
                if raw_tenant is not None and not isinstance(raw_tenant, str):
                    return self._error("tenant must be a string", status=422)
                body_tenant = raw_tenant or None

        query_tenant = self.request.query.get("tenant") or None
        requested_tenant = body_tenant if body_tenant is not None else query_tenant

        if existing.tenant is not None:
            if requested_tenant is not None and requested_tenant != existing.tenant:
                return self._error("Refresh tenant does not match the catalog entry tenant", status=422)
            refresh_tenant: str | None = existing.tenant
        else:
            refresh_tenant = requested_tenant if requested_tenant is not None else scope.tenant

        try:
            metadata = await refresh_metadata(existing, tenant=refresh_tenant)
        except ValueError as exc:
            return self._error(str(exc) or "Catalog metadata refresh failed", status=422)

        refreshed_at = datetime.now(timezone.utc)
        candidate = existing.model_copy(
            deep=True,
            update={"metadata": metadata, "refreshed_at": refreshed_at},
        )
        try:
            saved = await self.store.save(candidate, expected_version=existing.version)
        except CatalogVersionConflict as exc:
            return self._error(str(exc), status=409)
        except ValueError as exc:
            return self._error(str(exc), status=404)

        self._audit("refreshed", scope=scope, entry=saved)
        return self.json_response(saved.model_dump(mode="json"), status=200)

    async def post(self) -> web.Response:
        """Create a validated entry or refresh the path entry without partial writes."""
        if self._is_refresh_path():
            return await self._handle_refresh()

        if self.request.match_info.get("entry_id"):
            return self._error("Method not allowed", status=405)

        gate = await self._write_gate()
        if isinstance(gate, web.Response):
            return gate
        scope = gate

        raw = await self._parse_json_object()
        if isinstance(raw, web.Response):
            return raw

        raw_tenant = raw.get("tenant")
        if raw_tenant is None or isinstance(raw_tenant, str):
            denied = self._authorize_namespace(raw_tenant, scope)
            if denied is not None:
                return denied

        if raw.get("entry_id") is not None:
            return self._error("entry_id must not be provided when creating an entry", status=422)

        if raw_tenant == "":
            return self._error("tenant must be a non-empty string or null", status=422)

        validated = self._validate_entry(raw)
        if isinstance(validated, web.Response):
            return validated

        denied = self._authorize_namespace(validated.tenant, scope) or self._authorize_source(validated, scope)
        if denied is not None:
            return denied

        candidate = validated.model_copy(
            deep=True,
            update={"entry_id": None, "owner": validated.owner or scope.user_id},
        )
        try:
            saved = await self.store.save(candidate)
        except CatalogVersionConflict as exc:
            return self._error(str(exc), status=409)
        except ValueError as exc:
            return self._error(str(exc) or "Catalog entry already exists", status=409)

        self._audit("created", scope=scope, entry=saved)
        return self.json_response(saved.model_dump(mode="json"), status=201)

    async def put(self) -> web.Response:
        """Validate and conditionally replace an entry the caller may administer."""
        if self._is_refresh_path():
            return self._error("Method not allowed", status=405)

        entry_id = self.request.match_info.get("entry_id")
        if not entry_id:
            return self._error("Method not allowed", status=405)

        gate = await self._write_gate()
        if isinstance(gate, web.Response):
            return gate
        scope = gate

        existing = await self.store.get(entry_id)
        if existing is None:
            return self._error("Catalog entry not found", status=404)

        denied_existing = self._authorize_namespace(existing.tenant, scope)
        if denied_existing is not None:
            return denied_existing

        raw = await self._parse_json_object()
        if isinstance(raw, web.Response):
            return raw

        raw_tenant = raw.get("tenant")
        if raw_tenant is None or isinstance(raw_tenant, str):
            denied_body = self._authorize_namespace(raw_tenant, scope)
            if denied_body is not None:
                return denied_body

        if raw.get("entry_id") not in (None, entry_id):
            return self._error("Body entry_id must match the path entry_id", status=422)

        if raw_tenant == "":
            return self._error("tenant must be a non-empty string or null", status=422)

        validated = self._validate_entry(raw)
        if isinstance(validated, web.Response):
            return validated

        denied_validated = self._authorize_namespace(validated.tenant, scope) or self._authorize_source(
            validated, scope, existing
        )
        if denied_validated is not None:
            return denied_validated

        expected_version = validated.version if "version" in raw else existing.version
        updates: dict[str, Any] = {
            "entry_id": entry_id,
            "owner": (
                validated.owner
                if ("owner" in raw and validated.owner is not None)
                else (existing.owner or scope.user_id)
            ),
        }
        if "metadata" not in raw:
            updates["metadata"] = existing.metadata
        if "refreshed_at" not in raw:
            updates["refreshed_at"] = existing.refreshed_at

        candidate = validated.model_copy(deep=True, update=updates)
        try:
            saved = await self.store.save(candidate, expected_version=expected_version)
        except CatalogVersionConflict as exc:
            return self._error(str(exc), status=409)
        except ValueError as exc:
            return self._error(str(exc) or "Catalog entry conflict", status=409)

        self._audit("updated", scope=scope, entry=saved)
        return self.json_response(saved.model_dump(mode="json"), status=200)

    async def delete(self) -> web.Response:
        """Delete an authorized existing row and return 204."""
        if self._is_refresh_path():
            return self._error("Method not allowed", status=405)

        entry_id = self.request.match_info.get("entry_id")
        if not entry_id:
            return self._error("Method not allowed", status=405)

        gate = await self._write_gate()
        if isinstance(gate, web.Response):
            return gate
        scope = gate

        existing = await self.store.get(entry_id)
        if existing is None:
            return self._error("Catalog entry not found", status=404)

        denied = self._authorize_namespace(existing.tenant, scope)
        if denied is not None:
            return denied

        deleted = await self.store.delete(entry_id)
        if not deleted:
            return self._error("Catalog entry not found", status=404)

        self._audit("deleted", scope=scope, entry=existing)
        return web.Response(status=204)
