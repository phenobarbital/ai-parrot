"""Authenticated admission of QuerySource definitions to an agent catalog."""

from __future__ import annotations

import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Annotated, Any, Iterator, Literal
from urllib.parse import quote

from aiohttp import web
from navigator.views import BaseView
from navigator_auth.decorators import is_authenticated, user_session
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from parrot.auth.permission import to_eval_context
from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.models import CatalogEntry, CatalogGrant, Confidentiality
from parrot.datacatalog.store import CatalogVersionConflict
from parrot.handlers.caller_context import permission_context_for
from parrot.handlers.scope import get_scope_resolver
from parrot.tools.dataset_manager.config import CATALOG_NAME_PATTERN, QuerySlugDatasource

logger = logging.getLogger(__name__)

_SLUG_PATTERN = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}"
_source_evaluator: ContextVar[Any | None] = ContextVar("agent_catalog_source_evaluator", default=None)


class _SourceSelector(BaseModel):
    """One explicit QuerySource namespace selection."""

    model_config = ConfigDict(extra="forbid", strict=True)

    slug: Annotated[str, Field(pattern=f"^{_SLUG_PATTERN}$")]
    namespace: Literal["public", "tenant"]


class _PatchRequest(BaseModel):
    """Strict SDK-shaped catalog attachment request."""

    model_config = ConfigDict(extra="forbid", strict=True)

    query_slugs: Annotated[
        list[Annotated[str, Field(pattern=f"^{_SLUG_PATTERN}$")] | _SourceSelector],
        Field(min_length=1, max_length=64),
    ]


@contextmanager
def bind_source_evaluator(evaluator: Any) -> Iterator[None]:
    """Bind the strict PBAC evaluator used by source checks in this async context."""

    token: Token[Any | None] = _source_evaluator.set(evaluator)
    try:
        yield
    finally:
        _source_evaluator.reset(token)


def _resource_component(value: str) -> str:
    """Encode one policy-resource component without changing safe identifiers."""

    return quote(value, safe="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-")


def _policy_allowed(caller: CallerScope, resource_type: str, resource_name: str, action: str) -> bool:
    """Return an explicit PBAC allow, raising when the required evaluator context is unavailable."""

    evaluator = _source_evaluator.get()
    if evaluator is None or caller.permission_context is None:
        raise RuntimeError("Catalog authorization is unavailable")

    from navigator_auth.abac.policies.environment import Environment

    result = evaluator.check_access(
        ctx=to_eval_context(caller.permission_context),
        resource_type=resource_type,
        resource_name=resource_name,
        action=action,
        env=Environment(),
    )
    # The evaluator reports an engine failure as a denial; it is an outage, not a policy decision.
    if str(result.reason or "").startswith("Evaluation engine error"):
        raise RuntimeError("Catalog authorization is unavailable")
    # A default-allow decision names no policy and never grants a catalog action.
    return result.allowed is True and bool(result.matched_policy)


async def source_allowed(
    caller: CallerScope,
    origin: str,
    slug: str,
    *,
    agent_id: str,
    attach: bool,
) -> bool:
    """Check current source access and optional attachment, raising on evaluator failure.

    The caller must be narrowed to exactly one active member tenant. Policy denials return
    ``False``; a missing context, missing evaluator, or evaluator exception propagates so the
    HTTP boundary can report ``catalog_unavailable`` rather than silently treating it as denial.
    """

    tenants = caller.effective_tenants()
    if len(tenants) != 1:
        raise RuntimeError("Catalog destination tenant is unavailable")
    (tenant,) = tenants
    source_name = f"query_slug:{_resource_component(origin)}:{_resource_component(slug)}"
    if not _policy_allowed(caller, "source", source_name, "source:read"):
        return False
    if not attach:
        return True
    attachment_name = f"{source_name}:to:{_resource_component(tenant)}:{_resource_component(agent_id)}"
    return _policy_allowed(caller, "source", attachment_name, "source:catalog:attach")


def _error(code: str, status: int) -> web.Response:
    """Return the specification's opaque JSON error envelope."""

    return web.json_response({"error": code}, status=status)


def _pbac_evaluator(app: web.Application) -> Any | None:
    """Return the configured evaluator without accepting a fail-open fallback."""

    pdp = app.get("abac")
    if pdp is None:
        return None
    return getattr(pdp, "_evaluator", None) or getattr(pdp, "evaluator", None)


def _agent_catalog(agent: Any) -> DataCatalog | None:
    """Return the configured catalog from the agent's process-owned DatasetManager."""

    manager = getattr(agent, "__dict__", {}).get("_agent_dataset_manager")
    configured = getattr(manager, "data_catalog", None)
    if isinstance(configured, DataCatalog):
        return configured
    if isinstance(configured, (CatalogGrant, dict)):
        return DataCatalog.from_config(configured)
    return None


def _admission_catalog(catalog: DataCatalog) -> DataCatalog:
    """Copy a catalog while dropping only its name allowlist for identity-bound admission."""

    grant = catalog.grant
    if grant is not None and grant.names is not None:
        grant = grant.model_copy(update={"names": None})
    return DataCatalog(
        catalog.store,
        grant=grant,
        clearance=catalog.clearance,
        ttl=catalog.ttl,
        authenticated_clearance=catalog.authenticated_clearance,
    )


async def _load_source(slug: str, origin: str, tenant: str) -> tuple[Any | None, bool]:
    """Load one namespace and distinguish an absent definition from infrastructure failure."""

    try:
        from parrot.datacatalog.models import TRUSTED_INTERNAL
        from parrot_tools.querysource import _qs
        from parrot_tools.querysource.catalog import SlugCatalog, TenantGuard
        from parrot_tools.querysource.errors import SlugNotFoundError

        source_catalog = SlugCatalog(_qs.default_dsn(), TenantGuard(None), data_catalog=TRUSTED_INTERNAL)
        try:
            return await source_catalog.get(slug, tenant=tenant if origin == "tenant" else None), False
        except SlugNotFoundError:
            return None, False
        finally:
            await source_catalog.close()
    except Exception:
        logger.warning("Agent catalog definition lookup failed", exc_info=True)
        return None, True


def _private_entry(record: Any, origin: str, tenant: str, category: str) -> CatalogEntry:
    """Build the minimal validated descriptor for one uncatalogued owned definition."""

    return CatalogEntry(
        name=record.slug,
        tenant=tenant,
        category=category,
        confidentiality=Confidentiality.INTERNAL,
        description=record.description,
        payload=QuerySlugDatasource(
            kind="query_slug",
            name=record.slug,
            slug=record.slug,
        ),
        source_tenant=tenant if origin == "tenant" else None,
    )


@is_authenticated()
@user_session()
class AgentCatalogHandler(BaseView):
    """Authenticated agent-scoped catalog mutation."""

    async def patch(self) -> web.Response:
        """Admit the batch and audit its outcome, on success and on failure."""

        audit: dict[str, Any] = {"actor": "", "tenant": "", "count": 0, "added": 0, "existing": 0}
        response = await self._admit(audit)
        outcome = "committed" if response.status == 200 else json.loads(response.text)["error"]
        logger.info(
            "Agent catalog attach outcome=%s status=%d actor=%s tenant=%s agent=%r count=%d added=%d existing=%d "
            "request_id=%r",
            outcome,
            response.status,
            audit["actor"],
            audit["tenant"],
            self.request.match_info.get("agent_id", "")[:128],
            audit["count"],
            audit["added"],
            audit["existing"],
            self.request.headers.get("X-Request-ID", "")[:128],
        )
        return response

    async def _admit(self, audit: dict[str, Any]) -> web.Response:
        """Authorize, resolve, atomically attach and report ordered source identities.

        Returns status 200 after a committed or idempotent write; 400/415 for invalid
        requests, 401/403 for destination authorization failures, 404 for opaque source
        denial, 409 for catalog conflicts, and 503 when authorization or storage is unavailable.
        """

        if self.request.content_type != "application/json":
            return _error("unsupported_media_type", 415)
        try:
            body = _PatchRequest.model_validate(await self.request.json(loads=json.loads))
        except (json.JSONDecodeError, UnicodeDecodeError, ValidationError, TypeError, ValueError):
            return _error("invalid_request", 400)
        audit["count"] = len(body.query_slugs)

        try:
            scope = await get_scope_resolver(self.request.app).resolve(self.request)
            if not scope.user_id:
                return _error("authentication_required", 401)
            audit["actor"] = str(scope.user_id)
            context = await permission_context_for(self.request, scope)
            caller = CallerScope.from_request_scope(scope, pctx=context)
        except Exception:
            logger.warning("Agent catalog caller resolution failed", exc_info=True)
            return _error("catalog_unavailable", 503)

        requested_agent = self.request.match_info.get("agent_id", "")
        if not requested_agent:
            return _error("invalid_request", 400)
        evaluator = _pbac_evaluator(self.request.app)
        if evaluator is None:
            return _error("catalog_unavailable", 503)

        with bind_source_evaluator(evaluator):
            try:
                if not _policy_allowed(caller, "agent", _resource_component(requested_agent), "agent:catalog:write"):
                    return _error("forbidden", 403)
            except Exception:
                logger.warning("Agent catalog destination authorization failed", exc_info=True)
                return _error("catalog_unavailable", 503)

            manager = self.request.app.get("bot_manager")
            try:
                agent = await manager.get_bot(requested_agent) if manager is not None else None
            except Exception:
                logger.warning("Agent catalog target resolution failed", exc_info=True)
                return _error("catalog_unavailable", 503)
            catalog = _agent_catalog(agent) if agent is not None else None
            if catalog is None:
                return _error("catalog_not_configured", 409)

            canonical_agent = requested_agent
            grant_tenant = catalog.grant.tenant if catalog.grant is not None else None
            effective_tenants = caller.effective_tenants(grant_tenant)
            if len(effective_tenants) != 1 or (
                grant_tenant is not None and caller.active_tenant not in (None, grant_tenant)
            ):
                return _error("forbidden", 403)
            (tenant,) = effective_tenants
            audit["tenant"] = tenant
            destination_caller = CallerScope(
                user_id=caller.user_id,
                tenants=caller.tenants,
                active_tenant=tenant,
                groups=caller.groups,
                roles=caller.roles,
                is_superuser=caller.is_superuser,
                permission_context=caller.permission_context,
            )

            try:
                view = await _admission_catalog(catalog).resolve(destination_caller)
                catalogued_sources, _ = await catalog._load_slug_keys()
                clearance = await catalog._caller_clearance(destination_caller)
            except Exception:
                logger.warning("Agent catalog metadata resolution failed", exc_info=True)
                return _error("catalog_unavailable", 503)

            entries: list[CatalogEntry] = []
            identities: set[tuple[str, str]] = set()
            for requested in body.query_slugs:
                slug = requested if isinstance(requested, str) else requested.slug
                origins = (requested.namespace,) if isinstance(requested, _SourceSelector) else ("tenant", "public")
                resolved: list[tuple[str, Any, CatalogEntry | None]] = []
                for origin in origins:
                    record, failed = await _load_source(slug, origin, tenant)
                    if failed:
                        return _error("catalog_unavailable", 503)
                    if record is None:
                        continue
                    # Policy resources name the canonical store; "public" is reserved for the public origin.
                    if origin == "tenant" and tenant == "public":
                        continue
                    try:
                        allowed = await source_allowed(
                            destination_caller,
                            tenant if origin == "tenant" else "public",
                            slug,
                            agent_id=canonical_agent,
                            attach=True,
                        )
                    except Exception:
                        logger.warning("Agent catalog source authorization failed", exc_info=True)
                        return _error("catalog_unavailable", 503)
                    if not allowed:
                        continue

                    source_tenant = tenant if origin == "tenant" else None
                    matches = view.slug(slug, source_tenant=source_tenant)
                    shared = None
                    if matches:
                        # Same program guard as SlugCatalog; a hidden entry never becomes private.
                        eligible = [item.entry for item in matches if item.entry.tenant in (None, record.program_slug)]
                        if len(eligible) > 1:
                            return _error("ambiguous_entry", 409)
                        if not eligible:
                            continue
                        shared = eligible[0]
                        filtered = (shared.tenant is None and shared.tenant_key is not None) or view.shared_slug_keys(
                            slug, source_tenant
                        )
                        if filtered:
                            from parrot.datacatalog.confine import applies_filters

                            if not (record.is_multiquery or applies_filters(record)):
                                continue
                    elif (source_tenant, slug) in catalogued_sources or record.program_slug != tenant:
                        continue
                    resolved.append((origin, record, shared))

                if not resolved:
                    return _error("source_unavailable", 404)
                if len(resolved) > 1:
                    return _error("ambiguous_namespace", 409)
                origin, record, shared = resolved[0]
                identity = (origin, record.slug)
                if identity in identities:
                    continue
                identities.add(identity)
                if shared is not None:
                    entries.append(shared.model_copy(deep=True))
                    continue

                default_category = catalog.grant.default_category if catalog.grant is not None else None
                if not default_category:
                    return _error("category_required", 409)
                if re.fullmatch(CATALOG_NAME_PATTERN, record.slug) is None:
                    return _error("invalid_dataset_name", 409)
                try:
                    private = _private_entry(record, origin, tenant, default_category)
                except (TypeError, ValueError, ValidationError):
                    return _error("invalid_dataset_name", 409)
                # The association supplies the name; every other grant predicate and clearance apply.
                grant = catalog.grant.model_copy(update={"names": None})
                if not grant.matches(private) or private.confidentiality > clearance:
                    return _error("source_unavailable", 404)
                entries.append(private)

            attach = getattr(catalog.store, "attach_query_slugs", None)
            if attach is None:
                return _error("catalog_unavailable", 503)
            try:
                added, already_present = await attach(tenant, canonical_agent, str(caller.user_id), entries)
            except CatalogVersionConflict:
                return _error("dataset_name_conflict", 409)
            except ValueError:
                return _error("dataset_name_conflict", 409)
            except Exception:
                logger.warning("Agent catalog storage failed", exc_info=True)
                return _error("catalog_unavailable", 503)

            catalog.invalidate()
            audit["added"], audit["existing"] = len(added), len(already_present)
            return web.json_response({"added": added, "already_present": already_present})
