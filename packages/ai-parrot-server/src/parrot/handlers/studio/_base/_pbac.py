"""PBAC (fail-closed) mixin of :class:`StudioBaseView` — ``astudio:<area>`` resource checks."""

from __future__ import annotations

# PBAC (Policy-Based Access Control): without it no Studio mutation is allowed (FEAT-1089).
try:
    from navigator_auth.abac.policies.resources import ResourceType as _ResourceType

    _PBAC_AVAILABLE = True
except ImportError:
    _ResourceType = None
    _PBAC_AVAILABLE = False

# Canonical PBAC EvalContext builder (FEAT-446) — single source of truth.
from parrot.auth.eval_context import build_eval_context as _core_build_eval_context


class _StudioPbacMixin:
    """Fail-closed PBAC checks under the ``astudio:<area>`` resource namespace."""

    def _get_pbac_evaluator(self):
        """Return the PDP evaluator from ``app['abac']``, or ``None``.

        Returns:
            ``PolicyEvaluator`` instance when PBAC is configured, ``None``
            otherwise.
        """
        if not _PBAC_AVAILABLE:
            return None
        pdp = self.request.app.get("abac")
        return getattr(pdp, "_evaluator", None) if pdp is not None else None

    async def _build_eval_context(self):
        """Build the navigator-auth ``EvalContext`` for the current request.

        Returns:
            ``EvalContext`` instance, or ``None`` if unavailable
            (callers must treat ``None`` as unavailable).
        """
        if not _PBAC_AVAILABLE:
            return None
        return await _core_build_eval_context(self.request)

    async def _pbac_allowed(self, resource: str, action: str) -> bool | None:
        """PBAC check for a Studio resource id.

        Args:
            resource: Studio area, e.g. ``"agents"`` — namespaced
                internally to ``astudio:<resource>`` (spec §2: PBAC ids
                are ``astudio:<area>``, e.g. ``astudio:agents``,
                ``astudio:skills``, ``astudio:keys``).
            action: The action string, e.g. ``"astudio:agents:create"``.

        Returns:
            ``True`` only on an explicit allow, ``False`` on a deny, and
            ``None`` when no decision can be made (no PDP, no evaluation
            context, evaluator error or malformed answer).
        """
        resource_name = f"astudio:{resource}"
        try:
            evaluator = self._get_pbac_evaluator()
            ctx = None if evaluator is None else await self._build_eval_context()
            if ctx is None:
                self.logger.warning("Studio PBAC: no decision point for resource=%s", resource_name)
                return None
            allowed = evaluator.check_access(ctx, _ResourceType.URI, resource_name, action).allowed
        except Exception as exc:  # noqa: BLE001 - a failed evaluation never grants access
            self.logger.warning(
                "Studio PBAC: evaluator error for resource=%s action=%s: %s",
                resource_name,
                action,
                type(exc).__name__,
            )
            return None
        return allowed if isinstance(allowed, bool) else None

    async def _pbac_gate(self, resource: str, action: str):
        """Enforce a PBAC check before a mutating Studio verb.

        Every mutating verb opens with::

            if (denied := await self._pbac_gate("agents", "astudio:agents:create")) is not None:
                return denied

        Args:
            resource: Studio area (``"agents"``, ``"skills"``, ...) —
                namespaced to ``astudio:<resource>`` downstream.
            action: The action string, e.g. ``"astudio:agents:create"``.

        Returns:
            ``None`` on an explicit allow; otherwise a 403 (denied) or 503
            (no decision possible) JSON response.
        """
        allowed = await self._pbac_allowed(resource, action)
        if allowed:
            return None
        from ..models import StudioError  # local import — keeps _base dependency-light

        if allowed is None:
            error = StudioError(message="Authorization is temporarily unavailable.", code="pbac_unavailable")
            return self.json_response(error.model_dump(), status=503)
        return self.json_response(
            StudioError(message=f"Access denied by policy for '{action}'.", code="pbac_denied").model_dump(),
            status=403,
        )
