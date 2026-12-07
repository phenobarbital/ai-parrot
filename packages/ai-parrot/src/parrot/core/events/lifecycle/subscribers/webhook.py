"""FEAT-971 — the exported WebhookSubscriber never sends invoke conversation content.

navigator-eventbus's ``WebhookSubscriber`` serialises every event with ``to_dict()``. Since FEAT-971,
``AfterInvokeEvent`` / ``InvokeFailedEvent`` carry the turn's question and response for in-process
subscribers only; this subclass nulls those fields before the parent posts the event, and — when the
subscriber was built with ``forward_to_bus=True`` — before the registry forwards it to the EventBus.
"""
from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any, Optional

from navigator_eventbus.lifecycle.base import LifecycleEvent
from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber as _EventbusWebhookSubscriber

from ..events.invoke import INVOKE_CONTENT_EVENTS, INVOKE_CONTENT_FIELDS

if TYPE_CHECKING:
    from navigator_eventbus.lifecycle.registry import EventRegistry

__all__ = ["WebhookSubscriber"]


def _redact_invoke_content(event: LifecycleEvent) -> LifecycleEvent:
    """Return ``event``, or for an ``INVOKE_CONTENT_EVENTS`` instance a copy whose declared
    ``INVOKE_CONTENT_FIELDS`` are set to None."""
    if not isinstance(event, INVOKE_CONTENT_EVENTS):
        return event
    declared = {f.name for f in dataclasses.fields(event)}
    return dataclasses.replace(event, **{name: None for name in INVOKE_CONTENT_FIELDS if name in declared})


class WebhookSubscriber(_EventbusWebhookSubscriber):
    """``navigator_eventbus`` webhook that never sends invoke conversation content (FEAT-971)."""

    def register(self, registry: "EventRegistry") -> None:
        """Subscribe like the parent, plus a bus serializer that redacts invoke content.

        ``EventRegistry.emit`` serialises the ORIGINAL event for ``forward_to_bus`` subscriptions, so
        redacting only in ``_on_event`` would still publish the question/response on the bus. The
        per-subscription serializer redacts first and then defers to the registry-level serializer
        (read at call time, so a later ``attach_bus(serializer=...)`` still applies), else ``to_dict``.
        """

        def _bus_serializer(event: LifecycleEvent) -> Optional[dict[str, Any]]:
            redacted = _redact_invoke_content(event)
            base = getattr(registry, "_bus_serializer", None)
            return base(redacted) if base is not None else redacted.to_dict()

        for ec in self._event_classes:
            registry.subscribe(
                ec,
                self._on_event,
                forward_to_bus=self._forward_to_bus,
                bus_serializer=_bus_serializer,
            )

    async def _on_event(self, event: LifecycleEvent) -> None:
        """POST ``event`` with its invoke conversation content nulled (see ``_redact_invoke_content``)."""
        await super()._on_event(_redact_invoke_content(event))
