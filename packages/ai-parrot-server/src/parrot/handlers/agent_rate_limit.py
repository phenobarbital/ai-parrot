"""Shared, opt-in Redis admission for AgentTalk HTTP and chat WebSocket."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import uuid
from typing import Any

from aiohttp import web
from navigator_auth import conf as auth_conf
from navigator_session import get_session
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from parrot.auth.session_identity import resolve_user_id
from parrot.handlers.scope import get_scope_resolver, has_installed_resolver

logger = logging.getLogger(__name__)

_LIMITER_APP_KEY = "agent_talk_rate_limiter"
_PINNED_PRINCIPAL_KEY = "_agent_talk_rate_limit_principal"
_VALIDATED_TOKEN_KEY = "_agent_talk_validated_token"
_RATE_LIMIT_KEY_PREFIX = "parrot:agent-talk:ratelimit:v1:"
_RATE_LIMIT_LUA = """
local now = redis.call('TIME')
local now_ms = now[1] * 1000 + math.floor(now[2] / 1000)
local window_ms = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local member = ARGV[3]
local cutoff = now_ms - window_ms

redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', cutoff)
if redis.call('ZSCORE', KEYS[1], member) then
    return {1, 0}
end
if redis.call('ZCARD', KEYS[1]) < limit then
    redis.call('ZADD', KEYS[1], now_ms, member)
    redis.call('PEXPIRE', KEYS[1], window_ms)
    return {1, 0}
end

local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
local retry_after = math.max(1, math.ceil((tonumber(oldest[2]) + window_ms - now_ms) / 1000))
return {0, retry_after}
"""


def _environment_config() -> "AgentTalkRateLimitConfig":
    """Build the immutable configuration from the process environment."""
    return AgentTalkRateLimitConfig(
        enabled=os.environ.get("PARROT_AGENT_TALK_RATE_LIMIT_ENABLED", "false"),
        requests=os.environ.get("PARROT_AGENT_TALK_RATE_LIMIT_REQUESTS", "60"),
        window_seconds=os.environ.get("PARROT_AGENT_TALK_RATE_LIMIT_WINDOW_SECONDS", "60"),
    )


def _normalized_identifier(value: Any) -> str:
    """Return a nonempty scalar identity without accepting booleans or containers."""
    if isinstance(value, bool) or isinstance(value, (dict, list, tuple, set)) or value is None:
        raise ValueError("identity must be a nonempty scalar")
    if isinstance(value, (str, int, uuid.UUID)):
        normalized = str(value)
        if normalized:
            return normalized
    raise ValueError("identity must be a nonempty scalar")


def _request_value(request: Any, key: str) -> Any:
    """Read an aiohttp request mapping value without assuming a test-double shape."""
    try:
        return request.get(key)
    except (AttributeError, TypeError):
        return None


def _error_response(
    exception_type: type[web.HTTPException],
    *,
    error: str,
    message: str,
    retry_after: int | None = None,
) -> web.HTTPException:
    """Create a fixed, non-sensitive JSON error with optional retry metadata."""
    body: dict[str, Any] = {"error": error, "message": message}
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        body["retry_after"] = retry_after
        headers["Retry-After"] = str(retry_after)
    return exception_type(
        text=json.dumps(body, separators=(",", ":")),
        content_type="application/json",
        headers=headers,
    )


def _identity_required() -> web.HTTPUnauthorized:
    """Return the canonical missing-or-invalid identity response."""
    return _error_response(
        web.HTTPUnauthorized,
        error="rate_limit_identity_required",
        message="AgentTalk rate limit identity is required.",
    )


def _unavailable() -> web.HTTPServiceUnavailable:
    """Return the canonical unavailable-enforcement response."""
    return _error_response(
        web.HTTPServiceUnavailable,
        error="rate_limit_unavailable",
        message="AgentTalk rate limit is unavailable.",
        retry_after=1,
    )


def _token_context(request: web.Request) -> tuple[str | None, Any | None]:
    """Read the IdP-validated ``(tenant, payload)`` context retained by WebSocket auth."""
    context = _request_value(request, _VALIDATED_TOKEN_KEY)
    if context is None:
        return None, None
    if isinstance(context, tuple) and len(context) == 2:
        tenant, payload = context
    elif isinstance(context, dict) and "payload" in context:
        tenant, payload = context.get("tenant"), context.get("payload")
    else:
        raise _identity_required()
    if tenant is not None and not isinstance(tenant, str):
        raise _identity_required()
    if payload is not None and not isinstance(payload, dict):
        raise _identity_required()
    return tenant, payload


def _claimed_user_value(payload: dict[str, Any]) -> Any:
    """Return the raw claim that ``resolve_user_id(None, payload)`` would stringify."""
    userid_attr = getattr(auth_conf, "AUTH_USERID_ATTRIBUTE", "user_id")
    raw = payload.get(userid_attr) or payload.get("user_id")
    if raw in (None, ""):
        nested = payload.get(getattr(auth_conf, "AUTH_SESSION_OBJECT", "session"))
        if isinstance(nested, dict):
            raw = nested.get(userid_attr) or nested.get("user_id")
    return raw


def _configured_claim_user_id(payload: dict[str, Any] | None) -> str | None:
    """Return the validated token's configured ID claim, ``None`` when absent; reject malformed claims."""
    if payload is None:
        return None
    # ``_claimed_user_value`` mirrors the canonical truthiness fallback, which would read ``False``/``[]``/``{}``
    # as an absent claim. Validate every present candidate first so a malformed claim always rejects.
    userid_attr = getattr(auth_conf, "AUTH_USERID_ATTRIBUTE", "user_id")
    nested = payload.get(getattr(auth_conf, "AUTH_SESSION_OBJECT", "session"))
    for source in (payload, nested) if isinstance(nested, dict) else (payload,):
        for key in (userid_attr, "user_id"):
            candidate = source.get(key)
            if candidate is None or (isinstance(candidate, str) and not candidate):
                continue
            try:
                _normalized_identifier(candidate)
            except ValueError as exc:
                raise _identity_required() from exc
    raw = _claimed_user_value(payload)
    if raw is None or (isinstance(raw, str) and not raw):
        return None
    try:
        # Reject containers and booleans before the canonical helper stringifies them.
        _normalized_identifier(raw)
        return _normalized_identifier(resolve_user_id(None, payload))
    except ValueError as exc:
        raise _identity_required() from exc


def _subject_user_id(payload: dict[str, Any] | None) -> str | None:
    """Return the validated token's ``sub``: the last-resort fallback when no other identity exists."""
    if payload is None:
        return None
    try:
        return _normalized_identifier(payload.get("sub"))
    except ValueError as exc:
        raise _identity_required() from exc


class AgentTalkRateLimitConfig(BaseModel):
    """Immutable validated opt-in quota."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    requests: int = Field(default=60, ge=1, le=10000)
    window_seconds: int = Field(default=60, ge=1, le=86400)

    @field_validator("requests", "window_seconds", mode="before")
    @classmethod
    def validate_decimal_integer(cls, value: Any) -> int:
        """Accept only ordinary decimal integer values, never booleans or fractions."""
        if isinstance(value, bool):
            raise ValueError("must be a decimal integer")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdecimal():
            return int(value)
        raise ValueError("must be a decimal integer")


class AgentTalkPrincipal(BaseModel):
    """Trusted immutable user and optional tenant; reject malformed identity."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: str
    tenant: str | None

    @field_validator("user_id", mode="before")
    @classmethod
    def validate_user_id(cls, value: Any) -> str:
        """Normalize supported scalar identities and reject empty or structured values."""
        return _normalized_identifier(value)

    @field_validator("tenant", mode="before")
    @classmethod
    def validate_tenant(cls, value: Any) -> str | None:
        """Require a string tenant or the distinct tenantless ``None`` value."""
        if value is None or isinstance(value, str):
            return value
        raise ValueError("tenant must be a string or None")


class AgentTalkRateLimitDecision(BaseModel):
    """Allowed means retry_after=0; denied means retry_after>=1."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    allowed: bool
    retry_after: int

    @field_validator("allowed", mode="before")
    @classmethod
    def validate_allowed(cls, value: Any) -> bool:
        """Reject coercion of malformed backend flags."""
        if not isinstance(value, bool):
            raise ValueError("allowed must be a boolean")
        return value

    @field_validator("retry_after", mode="before")
    @classmethod
    def validate_retry_after(cls, value: Any) -> int:
        """Reject booleans, fractions and string backend replies."""
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("retry_after must be an integer")
        return value

    @model_validator(mode="after")
    def validate_invariants(self) -> "AgentTalkRateLimitDecision":
        """Ensure Redis decisions have the documented allowed/denied shape."""
        if self.allowed and self.retry_after != 0:
            raise ValueError("allowed decisions must have retry_after=0")
        if not self.allowed and self.retry_after < 1:
            raise ValueError("denied decisions must have retry_after>=1")
        return self


class AgentTalkRateLimiter:
    """Borrow an async Redis client; never own or close it."""

    def __init__(self, redis: Any, config: AgentTalkRateLimitConfig) -> None:
        """Retain validated policy and the borrowed client."""
        self._redis = redis
        self._config = config
        self.logger = logging.getLogger(__name__)

    async def acquire(self, principal: AgentTalkPrincipal) -> AgentTalkRateLimitDecision:
        """Perform one bounded atomic admission; propagate errors and cancellation."""
        identity = json.dumps([principal.tenant, principal.user_id], ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        key = f"{_RATE_LIMIT_KEY_PREFIX}{hashlib.sha256(identity).hexdigest()}"
        member = str(uuid.uuid4())
        reply = await asyncio.wait_for(
            self._redis.eval(
                _RATE_LIMIT_LUA,
                1,
                key,
                self._config.window_seconds * 1000,
                self._config.requests,
                member,
            ),
            timeout=1,
        )
        if not isinstance(reply, (list, tuple)) or len(reply) != 2:
            raise ValueError("malformed rate-limit backend reply")
        allowed, retry_after = reply
        if isinstance(allowed, bool) or not isinstance(allowed, int) or allowed not in (0, 1):
            raise ValueError("malformed rate-limit backend reply")
        return AgentTalkRateLimitDecision(allowed=bool(allowed), retry_after=retry_after)


def install_agent_talk_rate_limit(app: web.Application) -> None:
    """Idempotently validate env and install; enabled without Redis fails setup."""
    if _LIMITER_APP_KEY in app:
        return
    config = _environment_config()
    if not config.enabled:
        app[_LIMITER_APP_KEY] = None
        return
    redis = app.get("redis")
    if redis is None:
        raise RuntimeError("AgentTalk rate limiting requires app['redis'] when enabled")
    app[_LIMITER_APP_KEY] = AgentTalkRateLimiter(redis, config)


async def resolve_agent_talk_principal(request: web.Request) -> AgentTalkPrincipal:
    """Resolve trusted scope/JWT; reject missing/conflicting identity and scope outages."""
    pinned = _request_value(request, _PINNED_PRINCIPAL_KEY)
    if pinned is not None:
        if isinstance(pinned, AgentTalkPrincipal):
            return pinned
        raise _identity_required()

    app = request.app
    token_tenant, token_payload = _token_context(request)

    if has_installed_resolver(app):
        try:
            scope = await get_scope_resolver(app).resolve(request)
        except web.HTTPException:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - custom authorization failures must fail closed
            logger.error("AgentTalk rate limit custom scope resolution failed (%s)", type(exc).__name__)
            raise _unavailable() from exc
        try:
            principal = AgentTalkPrincipal(user_id=scope.user_id, tenant=scope.tenant)
        except (AttributeError, ValueError) as exc:
            raise _identity_required() from exc
    else:
        try:
            if token_payload is None:
                session = await get_session(request)
            else:
                session = await get_session(request, token_payload, new=False)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - distinguish a failed session load from an absent one
            logger.error("AgentTalk rate limit session load failed (%s)", type(exc).__name__)
            raise _unavailable() from exc
        try:
            scope = await get_scope_resolver(app).resolve(request)
        except web.HTTPException:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - default resolver should not fail open for quota identity
            logger.error("AgentTalk rate limit default scope resolution failed (%s)", type(exc).__name__)
            raise _unavailable() from exc

        session_user_id = resolve_user_id(request, session)
        if session_user_id is not None:
            try:
                session_user_id = _normalized_identifier(session_user_id)
            except ValueError as exc:
                raise _identity_required() from exc
        # Token claims are resolved only here: a custom resolver above is authoritative and never consults them.
        claim_user_id = _configured_claim_user_id(token_payload)
        # Only the configured ID claim can conflict; ``sub`` is a fallback, never a comparison operand.
        if session_user_id and claim_user_id and session_user_id != claim_user_id:
            raise _identity_required()
        if scope.user_id and claim_user_id and str(scope.user_id) != claim_user_id:
            raise _identity_required()
        user_id = scope.user_id or session_user_id or claim_user_id
        if not user_id:
            user_id = _subject_user_id(token_payload)
        tenant = scope.tenant
        if tenant is not None and not isinstance(tenant, str):
            raise _identity_required()
        # ``token_tenant`` is the unsigned ``<tenant>:`` prefix of the token, i.e. client input: it may
        # only cause a rejection, never select a quota.
        if tenant and token_tenant and tenant != token_tenant:
            raise _identity_required()
        try:
            principal = AgentTalkPrincipal(user_id=user_id, tenant=tenant)
        except (AttributeError, ValueError) as exc:
            raise _identity_required() from exc

    request[_PINNED_PRINCIPAL_KEY] = principal
    return principal


async def enforce_agent_talk_rate_limit(request: web.Request) -> None:
    """No-op when disabled/admitted; raise safe 429/503/401 or preserve scope denials."""
    if _LIMITER_APP_KEY not in request.app:
        # A missing installation is not a bypass: only an explicitly disabled environment passes.
        try:
            config = _environment_config()
        except ValueError as exc:
            raise _unavailable() from exc
        if not config.enabled:
            return
        logger.error("AgentTalk rate limiting is enabled but the limiter was never installed")
        raise _unavailable()
    limiter = request.app[_LIMITER_APP_KEY]
    if limiter is None:
        return
    if not isinstance(limiter, AgentTalkRateLimiter):
        raise _unavailable()
    principal = await resolve_agent_talk_principal(request)
    try:
        decision = await limiter.acquire(principal)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - callers must never receive Redis details
        logger.error("AgentTalk rate limit quota backend admission failed (%s)", type(exc).__name__)
        raise _unavailable() from exc
    if decision.allowed:
        return
    raise _error_response(
        web.HTTPTooManyRequests,
        error="rate_limit_exceeded",
        message="AgentTalk rate limit exceeded.",
        retry_after=decision.retry_after,
    )
