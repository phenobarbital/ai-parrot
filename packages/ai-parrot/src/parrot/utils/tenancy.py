"""Neutral per-request tenant resolution shared by skills and glossary (FEAT-917)."""

from __future__ import annotations

from contextvars import Token
from typing import Any, Optional

from parrot.observability.context import current_tenant
from parrot.utils.paths import validate_path_segment

#: Directory names under an agent root that can never be tenant ids.
RESERVED_TENANT_NAMES: frozenset[str] = frozenset(
    {
        "skills",
        "learned",
        "tenants",
        "prompts",
        "queries",
        "kb",
        "documents",
        "flows",
        "routes",
        "_drafts",
        "_shared",
        "experts",  # FEAT-778: AGENTS_DIR/experts bundles
        "knowledge",  # FEAT-778: AGENTS_DIR/knowledge Tier-2 shared knowledge
        "governance",  # FEAT-778: AGENTS_DIR/governance rules chain
        "glossary",  # FEAT-917: AGENTS_DIR/{agent}/glossary
        "_glossary",  # FEAT-917: AGENTS_DIR/_glossary shared glossary
    }
)


def validate_tenant_id(value: str) -> str:
    """Return ``value`` when it is a safe, non-reserved tenant id.

    Raises:
        ValueError: If ``value`` is not a safe single path segment or is reserved.
    """
    validate_path_segment(value, name="tenant id")
    if value.lower() in RESERVED_TENANT_NAMES:
        raise ValueError(f"Reserved tenant id: {value!r}")
    return value


def current_request_tenant() -> Optional[str]:
    """Return the tenant bound to the current asyncio task, if any."""
    return current_tenant.get()


def bind_request_tenant(tenant: Optional[str]) -> Token:
    """Bind ``tenant`` for the current task and return its reset token."""
    return current_tenant.set(tenant)


def reset_request_tenant(token: Token) -> None:
    """Undo a prior :func:`bind_request_tenant` call."""
    current_tenant.reset(token)


def select_request_tenant(
    explicit: Optional[str] = None,
    ctx: Optional[Any] = None,
    default: Optional[str] = None,
) -> Optional[str]:
    """Return the first non-None of explicit, ``ctx.kwargs["tenant"]``, the bound tenant, ``default``.

    No validation is applied; callers that act on the value use :func:`resolve_request_tenant`.
    """
    ctx_kwargs = getattr(ctx, "kwargs", None) if ctx is not None else None
    ctx_tenant = ctx_kwargs.get("tenant") if isinstance(ctx_kwargs, dict) else None
    candidates = (explicit, ctx_tenant, current_request_tenant(), default)
    return next((candidate for candidate in candidates if candidate is not None), None)


def resolve_request_tenant(
    explicit: Optional[str] = None,
    ctx: Optional[Any] = None,
    default: Optional[str] = None,
) -> Optional[str]:
    """Select the tenant like :func:`select_request_tenant` and validate it.

    Returns:
        The validated tenant id, or ``None`` when every candidate is ``None``.

    Raises:
        ValueError: When the chosen candidate is not a valid tenant id.
    """
    chosen = select_request_tenant(explicit, ctx, default)
    return None if chosen is None else validate_tenant_id(chosen)
