"""FEAT-971 — the exported WebhookSubscriber never POSTs invoke conversation content.

navigator-eventbus's ``WebhookSubscriber`` serialises every event with ``to_dict()``. Since FEAT-971,
``AfterInvokeEvent`` / ``InvokeFailedEvent`` carry the turn's question and response for in-process
subscribers only; this subclass nulls those fields before the parent posts the event.
"""
from __future__ import annotations

import dataclasses

from navigator_eventbus.lifecycle.base import LifecycleEvent
from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber as _EventbusWebhookSubscriber

from ..events.invoke import INVOKE_CONTENT_EVENTS, INVOKE_CONTENT_FIELDS

__all__ = ["WebhookSubscriber"]


class WebhookSubscriber(_EventbusWebhookSubscriber):
    """``navigator_eventbus`` webhook that never POSTs invoke conversation content (FEAT-971)."""

    async def _on_event(self, event: LifecycleEvent) -> None:
        """POST ``event``; an ``INVOKE_CONTENT_EVENTS`` instance is first copied with the
        ``INVOKE_CONTENT_FIELDS`` it declares set to None, then delegated to the parent."""
        if isinstance(event, INVOKE_CONTENT_EVENTS):
            declared = {f.name for f in dataclasses.fields(event)}
            event = dataclasses.replace(event, **{name: None for name in INVOKE_CONTENT_FIELDS if name in declared})
        await super()._on_event(event)
