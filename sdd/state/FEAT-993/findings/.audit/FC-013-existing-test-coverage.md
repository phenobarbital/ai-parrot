---
id: FC-013
query_id: Q023
type: grep
intent: "Existing test coverage for cancel/update/duplicate-click in the Teams channel and card tests"
executed_at: 2026-12-08T17:14:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-013 — Tests cover demux, late-reply ack, cancel and the disabled card; none cover a card update after a response

## Summary

`test_teams_channel.py` has unit tests for `on_turn` (response built, respondent from activity, late reply after tombstone, non-HITL ignored) and two for `cancel_interaction` (no record → False; record + convref → `update_activity` called through a patched `_messenger.send`). `test_hitl_cards.py` has one `render_disabled` test. `test_teams_hitl_integration.py` repeats the escalate-button and late-reply cases. No test asserts on `turn_ctx.update_activity` inside `on_turn`, on multi-recipient sent records, or on a resolved-card variant. Response callbacks in these tests are `async def _callback(response) -> None`.

## Citations

- path: `packages/ai-parrot-integrations/tests/test_teams_channel.py`
  lines: 189-198
  symbol: `test_inbound_demux_builds_human_response`
  excerpt: |
    @pytest.mark.asyncio
    async def test_inbound_demux_builds_human_response() -> None:
        """activity.value.hitl=True → correct HumanResponse built and callback called."""
        channel = _make_channel()
        received: list[HumanResponse] = []

        async def _callback(response: HumanResponse) -> None:
            received.append(response)

- path: `packages/ai-parrot-integrations/tests/test_teams_channel.py`
  lines: 247-282
  symbol: `test_late_reply_after_expiry_acks_not_crashes`
  excerpt: |
    async def test_late_reply_after_expiry_acks_not_crashes() -> None:
        """Late reply after tombstone → sends in-thread ack, no callback invoked."""
        ...
        # No response dispatched; in-thread ack sent.
        assert received == []
        turn_ctx.send_activity.assert_called_once()

- path: `packages/ai-parrot-integrations/tests/test_teams_channel.py`
  lines: 309-315
  symbol: `test_cancel_updates_activity_idempotent`
  excerpt: |
    async def test_cancel_updates_activity_idempotent() -> None:
        """cancel_interaction returns False when no sent record exists (idempotent)."""
        channel = _make_channel()
        # No sent record in the store.
        result = await channel.cancel_interaction("nonexistent-id", "user@contoso.com")
        assert result is False

- path: `packages/ai-parrot-integrations/tests/test_teams_channel.py`
  lines: 318-350
  symbol: `test_cancel_updates_activity_when_record_exists`
  excerpt: |
    await channel._sent_store.set("cancel-test-id", ref, "activity-to-cancel", "user@contoso.com")
    await channel._convref_store.set("user@contoso.com", ref)
    ...
    with patch.object(channel._messenger, "send", side_effect=_fake_send):
        result = await channel.cancel_interaction("cancel-test-id", "user@contoso.com")

    assert result is True
    assert update_called

- path: `packages/ai-parrot-integrations/tests/test_hitl_cards.py`
  lines: 233-245
  symbol: `test_disabled_card_variant`
  excerpt: |
    def test_disabled_card_variant(renderer: TeamsCardRenderer) -> None:
        """render_disabled builds a card with no actions and an expiry message."""
        interaction_id = "expired-interaction-id"
        card = renderer.render_disabled(interaction_id, reason="timeout")

        assert card["type"] == "AdaptiveCard"
        assert card.get("actions") == []

- path: `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py`
  lines: 259-292
  symbol: `test_late_reply_after_expiry_acks`
  excerpt: |
    async def test_late_reply_after_expiry_acks() -> None:
        """Late reply after tombstone → in-thread ack sent, callback NOT invoked."""
        ...
        assert invoked == []
        turn_ctx.send_activity.assert_called_once()

## Notes

- Other relevant tests (grep hits, not read): `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py:220` `test_escalate_button_routes_to_response_callback`; `packages/ai-parrot-integrations/tests/test_hitl_cards.py:180/202/216` escalate-action tests.
- The late-reply tests use payloads WITHOUT `delivery_id`, i.e. the `tombstone and delivery_id is None` branch (`teams.py:328`); the "tardía" branch (tombstone + delivery_id, callback invoked) has no test in these files.
- Tests that assert `turn_ctx.send_activity.assert_called_once()` will need review if the "Respuesta registrada." text message is replaced by a card update.
- Helpers `_make_channel`, `_make_redis`, `_make_turn_context` exist in `test_teams_channel.py` (above line 186) and are reusable for new tests.
