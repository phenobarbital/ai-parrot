# TASK-6116: Exported WebhookSubscriber posts invoke content as null

**Feature**: FEAT-971 — AfterInvokeEvent carries the turn's question and response
**Spec**: `sdd/specs/afterinvoke-event-response.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6114
**Assigned-to**: unassigned

---

## Context

Spec Module 6, G3, AC27 (Codex round 3, finding R3-4 — a data-exposure fix that must ship with the
feature). `parrot.core.events.lifecycle` re-exports navigator-eventbus's `WebhookSubscriber`, which by
default subscribes to every `LifecycleEvent` and POSTs `json.dumps(event.to_dict())`. Once TASK-6114
adds the content fields, that webhook would send full questions and answers out of the process. This
task replaces both re-exports with an ai-parrot subclass of the same name that nulls the content
fields of `AfterInvokeEvent` / `InvokeFailedEvent` before delegating to the parent.

---

## Scope

**Ladder**: R7 · reuses navigator-eventbus `WebhookSubscriber` (`webhook.py:38`, `_on_event` `:116`) · est. ~25 LOC

- Create `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py` with
  `class WebhookSubscriber(_EventbusWebhookSubscriber)` overriding only `_on_event`.
- Switch the two re-exports (`subscribers/__init__.py:21`, `lifecycle/__init__.py:56`) to it;
  `__all__` unchanged.
- Add `test_exported_webhook_redacts_invoke_content` to `test_webhook_subscriber.py`.

**NOT in scope**: changing navigator-eventbus; `LoggingSubscriber` (logs a summary, no `to_dict()`);
the existing tests of `test_webhook_subscriber.py` (they import the navigator-eventbus class directly
at `:19` — leave them).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py` | CREATE | redacting subclass |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/__init__.py` | MODIFY | re-export the subclass |
| `packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py` | MODIFY | re-export the subclass |
| `packages/ai-parrot/tests/unit/events/lifecycle/test_webhook_subscriber.py` | MODIFY | body redaction test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber  # verified: lifecycle/__init__.py:56, subscribers/__init__.py:21 (navigator-eventbus 0.4.1)
from navigator_eventbus.lifecycle.base import LifecycleEvent                     # verified: invoke.py:10
from parrot.core.events.lifecycle.events.invoke import INVOKE_CONTENT_EVENTS, INVOKE_CONTENT_FIELDS  # created by TASK-6114
from navigator_eventbus.lifecycle.registry import EventRegistry                  # verified: test_webhook_subscriber.py:18
from navigator_eventbus.lifecycle.trace import TraceContext                      # verified: test_webhook_subscriber.py:20
import dataclasses
```

### Existing Signatures to Use
```python
# navigator_eventbus/lifecycle/subscribers/webhook.py (navigator-eventbus 0.4.1)
class WebhookSubscriber:                                               # line 38
    def __init__(self, *, url: str, secret: Optional[str] = None,
                 event_classes: Optional[Sequence[type[LifecycleEvent]]] = None,
                 max_attempts: int = 3, timeout_seconds: float = 5.0,
                 forward_to_bus: bool = False) -> None:                # lines 52-61
        self._event_classes = tuple(event_classes) if event_classes else (LifecycleEvent,)   # line 70
    def register(self, registry) -> None:                              # line 80 — subscribes self._on_event
    async def aclose(self) -> None:                                    # line 93
    async def _on_event(self, event: LifecycleEvent) -> None:          # line 116
        body = json.dumps(event.to_dict()).encode()                    # line 124
        # HMAC X-Parrot-Signature over body, then _post_with_retry

# navigator_eventbus.lifecycle.base.LifecycleEvent — trace_context, event_id, timestamp,
#   source_type, source_name are all init=True dataclass fields → dataclasses.replace keeps them.

# test_webhook_subscriber.py
@pytest.fixture
async def stub_server(aiohttp_server): ...   # line 28; yields (server, received); received items carry "body", "signature"
class TestWebhookSubscriber:                 # line 82
```

### Does NOT Exist
- ~~`packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py`~~ — created here.
- ~~a serializer / redaction hook in navigator-eventbus's `WebhookSubscriber`~~ — `_on_event` always serializes `event.to_dict()`.
- ~~`InvokeFailedEvent.response`~~ — only `question` is nulled there (replace only the content fields the class declares).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/events/lifecycle/test_webhook_subscriber.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Override ONLY `_on_event`; constructor, signature header, retry, session handling stay the parent's.
- Body shape unchanged: content keys present with `null` (G3: "carries `question`/`response` as `null`").
- Use a relative import (`from ..events.invoke import ...`) to avoid an import cycle through the
  `parrot.core.events.lifecycle` package `__init__` (it imports `.events` before `.subscribers`).
- FEAT-973 does not touch these files.

---

## Implementation Blueprint

### Steps (in order)
1. Create the subclass module — *why*: spec M6 Interface Skeleton.
2. Switch both re-exports to it — *why*: `parrot.core.events.lifecycle.WebhookSubscriber` is the exported API.
3. Add the HTTP-body test — *why*: AC27.

### `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/webhook.py` (CREATE)
```python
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
```
**Why this shape**: spec M6 — `dataclasses.replace` keeps `event_id`/`timestamp`/`trace_context`
(all `init=True`), so the payload identity is unchanged; `InvokeFailedEvent` has no `response`.

### `packages/ai-parrot/src/parrot/core/events/lifecycle/subscribers/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber' subscribers/__init__.py)
# REPLACE line 21:
from .webhook import WebhookSubscriber  # FEAT-971: redacts invoke content
```
Update the module docstring bullet for `WebhookSubscriber` (lines 16-17) to point at
`parrot.core.events.lifecycle.subscribers.webhook.WebhookSubscriber`.

### `packages/ai-parrot/src/parrot/core/events/lifecycle/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from navigator_eventbus.lifecycle.subscribers.webhook import WebhookSubscriber' lifecycle/__init__.py)
# REPLACE line 56:
from parrot.core.events.lifecycle.subscribers.webhook import WebhookSubscriber  # FEAT-971: redacts invoke content
```
`__all__` (line 105) keeps `"WebhookSubscriber"`.

### `packages/ai-parrot/tests/unit/events/lifecycle/test_webhook_subscriber.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class TestWebhookSubscriber:' test_webhook_subscriber.py)
# APPEND at end of file (module-level test, after class TestWebhookSubscriber which starts at line 82)
@pytest.mark.asyncio
async def test_exported_webhook_redacts_invoke_content(stub_server: tuple) -> None:
    """FEAT-971 AC27: the exported subscriber posts invoke content as null, keeps turn_id and identity."""
    from parrot.core.events.lifecycle import WebhookSubscriber as Exported
    from parrot.core.events.lifecycle.subscribers import WebhookSubscriber as FromSubscribers
    from parrot.core.events.lifecycle.events import BeforeInvokeEvent, InvokeFailedEvent

    assert Exported is FromSubscribers
    server, received = stub_server
    # FILL IN: sub = Exported(url=str(server.make_url("/hook")), secret="s"); reg = EventRegistry(forward_to_global=False);
    #          reg.add_provider(sub); emit AfterInvokeEvent(question="q", response="r", turn_id="t"),
    #          InvokeFailedEvent(question="q", turn_id="t"), BeforeInvokeEvent(question="q"); await sub.aclose().
    #          Assert: After/Failed bodies have question None (and response None for After), turn_id "t",
    #          event_id equal to the emitted event's; X-Parrot-Signature == sha256 HMAC of the received body;
    #          the BeforeInvokeEvent body still has question "q".
```

### FILL IN checklist
- [ ] test body — bounded by AC27.

---

## Acceptance Criteria

- [ ] AC27 — exported `WebhookSubscriber` POSTs After/InvokeFailed with `question`/`response` `null`, `turn_id` intact; other events unchanged.
- [ ] `parrot.core.events.lifecycle.WebhookSubscriber is parrot.core.events.lifecycle.subscribers.WebhookSubscriber`.
- [ ] Existing `test_webhook_subscriber.py` tests still pass.
- [ ] `ruff check` clean on the four files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/events/lifecycle/test_webhook_subscriber.py -q`

---

## Test Specification

See the blueprint block for `test_webhook_subscriber.py`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug afterinvoke-event-response --feature-id FEAT-971`).
2. Read the spec. 3. TASK-6114 must be `done`. 4. Verify the Codebase Contract.
5. Mark `"in-progress"` in `sdd/tasks/index/afterinvoke-event-response.json`.
6. Implement from the blueprint. 7. Run the Validation Commands. 8. Commit only the listed files.
9. `parrot sdd task close TASK-6116 afterinvoke-event-response verified`. 10. Fill the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-04
**Notes**: Redacting subclass + re-exports; AC27 test.

**Deviations from spec**: none
