"""Opt-in Roost peer hosting for core bots (FEAT-1009)."""

from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from parrot.roost.carriers.base import Carrier
from parrot.roost.carriers.inprocess import InProcessCarrier
from parrot.roost.endpoint import RoostEndpoint
from parrot.roost.hosting import build_bot_endpoint
from parrot.roost.performatives import CarrierKind

_module_logger = logging.getLogger(__name__)
_PROCESS_CARRIER: Optional[InProcessCarrier] = None


def _process_carrier() -> InProcessCarrier:
    """The in-process carrier shared by every bot of this process (created on first use)."""
    global _PROCESS_CARRIER
    if _PROCESS_CARRIER is None:
        _PROCESS_CARRIER = InProcessCarrier()
    return _PROCESS_CARRIER


class RoostPeerMixin:
    """Place before the bot class in the MRO. Opt-in peer consultation over Roost.

    Usage::

        class MyAgent(RoostPeerMixin, SomeAgentBase):
            enable_roost = True

    On ``configure()`` the mixin builds a :class:`RoostEndpoint` from the bot's
    registry Roost advert, starts it and publishes it as ``self.roost_endpoint``
    (the attribute ``AgentTool`` reads). On ``shutdown()`` the endpoint is stopped
    and cleared before the bot itself shuts down. Without a registry advert the
    mixin logs one INFO line and leaves ``roost_endpoint`` as ``None``.
    """

    enable_roost: bool = True
    roost_wake_timeout: float = 60.0
    roost_endpoint: Optional[RoostEndpoint] = None

    def roost_carriers(self) -> Mapping[CarrierKind, Carrier]:
        """Carriers for this agent's endpoint. Default: the process-wide in-process carrier."""
        return {CarrierKind.IN_PROCESS: _process_carrier()}

    async def configure(self, app: Any = None) -> None:
        """Configure the bot, then build, start and publish its Roost endpoint. Idempotent."""
        await super().configure(app)  # type: ignore[misc]
        if not self.enable_roost or self.roost_endpoint is not None:
            return
        from parrot.registry import agent_registry  # noqa: PLC0415 — avoid a bots <-> registry import cycle

        endpoint = build_bot_endpoint(
            self,  # type: ignore[arg-type]
            registry=agent_registry,
            carriers=self.roost_carriers(),
            wake_timeout=self.roost_wake_timeout,
        )
        if endpoint is None:
            getattr(self, "logger", _module_logger).info(
                "No Roost advert for %s; peer hosting disabled", getattr(self, "name", "?")
            )
            return
        await endpoint.start()
        self.roost_endpoint = endpoint

    async def shutdown(self, **kwargs: Any) -> None:
        """Stop and clear the Roost endpoint, then shut the bot down."""
        endpoint, self.roost_endpoint = self.roost_endpoint, None
        if endpoint is not None:
            try:
                await endpoint.stop()
            except Exception as exc:  # noqa: BLE001 — shutdown must continue
                getattr(self, "logger", _module_logger).warning("Roost endpoint stop failed: %s", type(exc).__name__)
        await super().shutdown(**kwargs)  # type: ignore[misc]
