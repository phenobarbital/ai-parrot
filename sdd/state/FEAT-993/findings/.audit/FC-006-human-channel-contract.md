---
id: FC-006
query_id: Q015
type: read
intent: "Abstract HumanChannel contract: methods a channel must/may implement, response-callback signature and return type"
executed_at: 2026-12-08T17:08:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-006 — HumanChannel contract: no resolve/update hook, ResponseCallback returns None

## Summary

`HumanChannel` (core, `parrot/human/channels/base.py`) has abstract `send_interaction(interaction, recipient) -> bool`, `send_notification(recipient, message) -> Optional[bool]`, `cancel_interaction(interaction_id, recipient) -> bool`, `register_response_handler(callback)`, and non-abstract `start`, `stop`, `is_recipient_identity`, `register_cancel_handler`. There is no method to tell a channel that an interaction was resolved (with outcome/respondent). `ResponseCallback = Callable[[HumanResponse], Awaitable[None]]`: the manager's acceptance verdict is not part of the contract.

## Citations

- path: `packages/ai-parrot/src/parrot/human/channels/base.py`
  lines: 41-44
  symbol: `ResponseCallback`
  excerpt: |
    CancelCallback = Callable[[str, str], Awaitable[bool]]

    # Signature of the response callback registered by HumanInteractionManager.
    ResponseCallback = Callable[["HumanResponse"], Awaitable[None]]

- path: `packages/ai-parrot/src/parrot/human/channels/base.py`
  lines: 47-47
  symbol: `HumanChannel`
  excerpt: |
    class HumanChannel(ABC):

- path: `packages/ai-parrot/src/parrot/human/channels/base.py`
  lines: 114-119
  symbol: `HumanChannel.send_interaction`
  excerpt: |
    @abstractmethod
    async def send_interaction(
        self,
        interaction: HumanInteraction,
        recipient: str,
    ) -> bool:

- path: `packages/ai-parrot/src/parrot/human/channels/base.py`
  lines: 150-165
  symbol: `HumanChannel.cancel_interaction`
  excerpt: |
    async def cancel_interaction(
        self,
        interaction_id: str,
        recipient: str,
    ) -> bool:
        """Cancel/withdraw a pending interaction from the channel.

        Returns:
            ``True`` when the channel had state for ``interaction_id``
            (an outgoing message, a pending prompt, a tracked token)
            and successfully removed/marked it. ...

- path: `packages/ai-parrot/src/parrot/human/channels/base.py`
  lines: 169-179
  symbol: `HumanChannel.register_response_handler`
  excerpt: |
    @abstractmethod
    async def register_response_handler(
        self,
        callback: ResponseCallback,
    ) -> None:
        """Register a callback invoked when a human responds.

        The callback is :meth:`HumanInteractionManager.receive_response`.
        It takes a :class:`HumanResponse` and returns ``None``.

- path: `packages/ai-parrot/src/parrot/human/channels/base.py`
  lines: 181-184
  symbol: `HumanChannel.register_cancel_handler`
  excerpt: |
    async def register_cancel_handler(
        self,
        callback: CancelCallback,
    ) -> None:

## Notes

- Adding a new ABSTRACT method would break every implementer listed in FC-005; a non-abstract default (no-op, like `register_cancel_handler`) is the existing pattern for optional hooks.
- `render_reject_button` ClassVar at line 79; `channel_type` at line 74.
