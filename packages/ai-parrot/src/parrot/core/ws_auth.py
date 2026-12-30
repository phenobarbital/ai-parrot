"""
WebSocket / token authentication infrastructure.

Shared, dependency-light auth primitives for any AI-Parrot service that needs
to authenticate connections — typically WebSocket transports that validate a
JWT from the ``Sec-WebSocket-Protocol`` subprotocol or a first ``auth`` message
(browsers cannot set an ``Authorization`` header on a WebSocket).

This module lives in ``parrot.core`` precisely so it carries **no hard
dependencies** on any concrete service (voice bots, form designer, etc.). It
imports only the standard library, ``navconfig.logging`` and — lazily, inside
``validate()`` — ``jwt`` / ``navigator_auth``. ``aiohttp`` is imported for typing
only. Consumers:

- ``parrot.voice.handler`` (VoiceChatHandler) — re-exports for backward compat.
- ``parrot_formdesigner`` audio-form WebSocket handler.
- any future WS service requiring authentication.
"""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    TYPE_CHECKING,
)
from navconfig.logging import logging

if TYPE_CHECKING:
    from aiohttp import web

__all__ = ["AuthenticatedUser", "TokenValidator", "validate_navigator_token"]

logger = logging.getLogger(__name__)

#: Claims only a delegated (OAuth), machine or impersonation credential carries.
_FOREIGN_CLAIMS = ("aud", "client_id", "act")

#: Claims that can name the user a first-party token belongs to.
_SUBJECT_CLAIMS = ("user_id", "sub", "username", "email")


async def validate_navigator_token(request: web.Request, token: str) -> tuple[str | None, dict[str, Any]] | None:
    """Validate a user's own Navigator token with the application's active IdP.

    The IdP checks signature, issuer and expiry; the authentication handler
    checks revocation and that the user is still enabled. No delegated resource
    is defined for the surfaces using this helper, so OAuth, machine and
    impersonation credentials are refused (which also leaves no OAuth
    credential generation to compare). Nothing is retried with a local secret.

    Args:
        request: The request whose application holds the navigator-auth handler.
        token: The raw token.

    Returns:
        The IdP's ``(tenant, payload)`` pair, or ``None`` when the token is not
        admitted or cannot be checked. The tenant is the unsigned prefix and
        must never be used to select a tenant.
    """
    if not token:
        return None
    try:
        auth = request.app.get("auth")
        idp = getattr(auth, "_idp", None)
        if idp is None:
            logger.warning("navigator-auth IdP is not available; refusing the token.")
            return None
        tenant, payload = idp.decode_token(code=token)
        if not payload or any(claim in payload for claim in _FOREIGN_CLAIMS):
            return None
        if all(payload.get(claim) in (None, "") for claim in _SUBJECT_CLAIMS):
            return None
        if await auth._token_is_revoked(payload):
            return None
        # Device tokens have no ``jti``: their revocation lives in the user database.
        if payload.get("device_id") and not payload.get("jti"):
            if await auth._device_token_revoked(request, payload):
                return None
        # Without a user database navigator-auth has nothing to judge the user against.
        if request.app.get("authdb") is not None and not await auth._user_enabled(request, payload):
            return None
    except Exception as exc:  # noqa: BLE001 - an unavailable or failing check never admits
        logger.warning("Navigator token validation failed: %s", type(exc).__name__)
        return None
    return tenant, payload


def _user_from_claims(claims: Dict[str, Any]) -> AuthenticatedUser:
    """Build an :class:`AuthenticatedUser` from validated claims."""
    return AuthenticatedUser(
        user_id=str(claims.get("user_id", claims.get("sub", ""))),
        username=claims.get("username", claims.get("preferred_username", "user")),
        email=claims.get("email", ""),
        roles=claims.get("roles", []),
        permissions=claims.get("permissions", []),
        raw_payload=claims,
    )


@dataclass
class AuthenticatedUser:
    """Represents an authenticated user from a JWT token."""
    user_id: str
    username: str
    email: str = ""
    roles: List[str] = field(default_factory=list)
    permissions: List[str] = field(default_factory=list)
    raw_payload: Dict[str, Any] = field(default_factory=dict)


class TokenValidator:
    """
    JWT Token validator.

    Exactly one backend decides each token, and its rejection is final:

    - a custom validator function, when one is given;
    - the application's Navigator IdP, when navigator-auth is installed
      (``validate`` then requires the current ``request``);
    - ``secret_key``, only when navigator-auth is not installed.
    """

    def __init__(
        self,
        *,
        secret_key: Optional[str] = None,
        algorithm: str = "HS256",
        validator_func: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
        allow_anonymous: bool = False,
    ):
        """
        Initialize token validator.

        Args:
            secret_key: JWT secret key (if not using navigator_auth)
            algorithm: JWT algorithm (default HS256)
            validator_func: Custom async validator function
            allow_anonymous: Allow connections without authentication
        """
        self.secret_key = secret_key
        self.algorithm = algorithm
        self.validator_func = validator_func
        self.allow_anonymous = allow_anonymous
        self.logger = logging.getLogger(f"{__name__}.TokenValidator")

    async def validate(self, token: str, *, request: web.Request | None = None) -> Optional[AuthenticatedUser]:
        """
        Validate JWT token and return user info.

        Args:
            token: JWT bearer token
            request: Request of the current connection; required to validate
                with the Navigator IdP.

        Returns:
            AuthenticatedUser if valid, None otherwise
        """
        if not token:
            return None

        if self.validator_func:
            try:
                if asyncio.iscoroutinefunction(self.validator_func):
                    result = await self.validator_func(token)
                else:
                    result = self.validator_func(token)
                return _user_from_claims(result) if result else None
            except Exception as e:
                self.logger.warning("Custom validator error: %s", e)
                return None

        if request is not None:
            decoded = await validate_navigator_token(request, token)
            return _user_from_claims(decoded[1]) if decoded else None

        try:
            import navigator_auth  # noqa: F401 - presence selects the Navigator profile
        except ImportError:
            pass
        else:
            self.logger.warning("Navigator token validation needs the request context; refusing the token.")
            return None

        if not self.secret_key:
            self.logger.warning("No auth backend available; refusing the token.")
            return None
        try:
            import jwt

            payload = jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
            return _user_from_claims(payload)
        except Exception as e:
            self.logger.warning("JWT decode error: %s", type(e).__name__)
            return None
