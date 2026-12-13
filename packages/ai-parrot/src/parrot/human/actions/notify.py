"""Escalation action that sends a one-way notification.

Dispatches by ``tier.action_metadata["kind"]`` to the appropriate backend.
Supports legacy ``action_metadata["channel"]`` key for backwards compatibility.

FEAT-194 — TASK-1276
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Union

from pydantic import BaseModel, Field

from .base import EscalationAction
from .backends import (
    ActionBackendError,
    EmailBackend,
    NotifyBackend,
    WebhookBackend,
)


def _env_provider() -> str:
    """Return ``HITL_NOTIFY_PROVIDER`` from navconfig, defaulting to email."""
    from navconfig import config

    return str(config.get("HITL_NOTIFY_PROVIDER", fallback="email"))


def _env_from() -> Optional[str]:
    """Return the default sender from ``HITL_SMTP_FROM``."""
    from navconfig import config

    return config.get("HITL_SMTP_FROM", fallback="parrot-hitl@parrot.local")


def _env_provider_options() -> Dict[str, Any]:
    """Return SMTP provider options from the ``HITL_SMTP_*`` environment variables."""
    from navconfig import config

    return {
        "hostname": config.get("HITL_SMTP_HOST", fallback="localhost"),
        "port": int(config.get("HITL_SMTP_PORT", fallback=25)),
        "username": config.get("HITL_SMTP_USERNAME", fallback=None),
        "password": config.get("HITL_SMTP_PASSWORD", fallback=None),
        "use_tls": config.getboolean("HITL_SMTP_STARTTLS", fallback=False),
        "use_ssl": config.getboolean("HITL_SMTP_SSL", fallback=False),
    }


class NotifyConfig(BaseModel):
    """Ready-to-use configuration for the async-notify backend.

    Defaults are read from the environment through ``navconfig.config`` when the instance is
    created (navconfig is imported inside the default factories, never at module import):
    ``HITL_NOTIFY_PROVIDER`` (``"email"``), ``HITL_SMTP_FROM`` (``"parrot-hitl@parrot.local"``),
    and ``provider_options`` = ``hostname`` ``HITL_SMTP_HOST`` (``"localhost"``), ``port``
    ``HITL_SMTP_PORT`` (``25``), ``username`` ``HITL_SMTP_USERNAME``, ``password``
    ``HITL_SMTP_PASSWORD``, ``use_tls`` ``HITL_SMTP_STARTTLS`` (``False``), ``use_ssl``
    ``HITL_SMTP_SSL`` (``False``). ``repr`` hides ``provider_options``. Explicit arguments win.
    """

    default_provider: str = Field(default_factory=_env_provider)
    default_from: Optional[str] = Field(default_factory=_env_from)
    provider_options: Dict[str, Any] = Field(default_factory=_env_provider_options, repr=False)

    def backend_kwargs(self) -> Dict[str, Any]:
        """Return the keyword arguments accepted by ``NotifyBackend``."""
        return {
            "default_provider": self.default_provider,
            "default_from": self.default_from,
            "provider_options": dict(self.provider_options),
        }


class NotifyAction(EscalationAction):
    """Dispatches one-way escalation notifications to a backend.

    The backend is selected by ``tier.action_metadata["kind"]`` (or the legacy
    ``"channel"`` key).  Supported kinds:

    - ``"notify"`` → :class:`~parrot.human.actions.backends.NotifyBackend`
      (async-notify; the delivery channel is the ``provider`` attribute —
      email / ses / sms / telegram / teams). **Recommended.**
    - ``"email"`` → :class:`~parrot.human.actions.backends.EmailBackend`
      (async-notify email provider; kept for backwards compatibility).
    - ``"webhook"`` → :class:`~parrot.human.actions.backends.WebhookBackend`

    When a backend fails it raises :class:`ActionBackendError`, which is
    re-raised so the manager can advance to the next tier.

    Args:
        email_cfg: Keyword arguments forwarded to :class:`EmailBackend.__init__`
            (SMTP-flavoured options for the legacy ``"email"`` kind).
        webhook_cfg: Keyword arguments forwarded to :class:`WebhookBackend.__init__`.
        notify_cfg: A dict or :class:`NotifyConfig` whose keyword arguments are forwarded to
            :class:`NotifyBackend.__init__` (``default_provider``, ``default_from``,
            ``provider_options``) for the ``"notify"`` kind.
    """

    def __init__(
        self,
        *,
        email_cfg: Optional[Dict[str, Any]] = None,
        webhook_cfg: Optional[Dict[str, Any]] = None,
        notify_cfg: Optional[Union[Dict[str, Any], NotifyConfig]] = None,
    ) -> None:
        self._email_cfg: Dict[str, Any] = email_cfg or {}
        self._webhook_cfg: Dict[str, Any] = webhook_cfg or {}
        if isinstance(notify_cfg, NotifyConfig):
            notify_cfg = notify_cfg.backend_kwargs()
        self._notify_cfg: Dict[str, Any] = notify_cfg or {}
        self._cache: Dict[str, Any] = {}
        self.logger = logging.getLogger("parrot.human.actions.notify")

    def _get_backend(self, kind: str):
        """Return a cached backend instance for the given *kind*.

        Args:
            kind: One of ``"notify"``, ``"email"``, ``"webhook"``.

        Returns:
            The cached backend instance.

        Raises:
            ActionBackendError: When *kind* is unknown.
        """
        if kind in self._cache:
            return self._cache[kind]
        if kind == "notify":
            self._cache[kind] = NotifyBackend(**self._notify_cfg)
        elif kind == "email":
            self._cache[kind] = EmailBackend(**self._email_cfg)
        elif kind == "webhook":
            self._cache[kind] = WebhookBackend(**self._webhook_cfg)
        else:
            raise ActionBackendError(f"NotifyAction: unknown kind {kind!r}")
        return self._cache[kind]

    async def execute(self, interaction, tier) -> Dict[str, Any]:
        """Dispatch to the appropriate notification backend.

        Reads ``tier.action_metadata["kind"]`` (or legacy ``"channel"``).
        On backend failure, re-raises :class:`ActionBackendError` so the
        manager's ``_escalate_to_next_tier`` can advance the chain.

        Args:
            interaction: The human interaction being escalated.
            tier: The escalation tier providing ``action_metadata``.

        Returns:
            Backend result dict on success.

        Raises:
            ActionBackendError: When the backend fails, so the manager
                can advance to the next tier.
        """
        meta = tier.action_metadata
        # Support both the new "kind" key and the legacy "channel" key
        kind: str = meta.get("kind") or meta.get("channel") or "email"

        backend = self._get_backend(kind)
        try:
            return await backend.execute(interaction, tier)
        except ActionBackendError as exc:
            self.logger.error(
                "NotifyAction backend failed (kind=%s): %s",
                kind,
                exc,
            )
            raise  # re-raise so manager._escalate_to_next_tier can advance the chain
