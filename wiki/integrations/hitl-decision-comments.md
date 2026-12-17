---
title: "HITL decision comments (FEAT-996)"
summary: "Ask approvers for a reason with their decision; enforce it, journal it and deliver it to agents, callbacks and cards."
---

# HITL decision comments (FEAT-996)

## Purpose

The HITL decision-comments feature adds a typed comment field next to the decision value in approval and single-choice interactions. This allows operators to ask for a rationale with the decision, enforce it, and deliver it to agents, callbacks, and resolved cards.

This feature addresses the problem described in GitHub issue #2320, where consumers had to use workarounds like monkey-patching `channel._renderer` and `channel.on_turn` to add a reason field to approval cards. The new feature provides a clean, supported way to request and handle decision comments.

## Public API

- [`comment_requirement`](ref:parrot.human.models) — the requirement of one decision
- [`HitlCommentRequired`](ref:parrot.human.models) — strict refusal
- [`ResponseComment`](ref:parrot.human.events) — one vote's comment in `HitlTierEvent.comments`
- [`HumanInteractionManager.attach_comment`](ref:parrot.human.manager) — late comment (amendment)

## Configuration & Parameters

### HumanInteraction fields

| Field | Type | Default | Description |
|---|---|---|---|
| `comment_mode` | `CommentMode` | `"none"` | Ask for a comment with the decision. APPROVAL only; ignored for every other interaction type. |
| `comment_enforcement` | `CommentEnforcement` | `"soft"` | `soft`: accept a missing required comment and mark it; `strict`: refuse it (`HitlCommentRequired`). |
| `notify_comment` | `bool` | `True` | Include the deciding comment in the originator notice. |

### ChoiceOption fields

| Field | Type | Default | Description |
|---|---|---|---|
| `comment` | `OptionCommentMode` | `"none"` | Per-option comment requirement for SINGLE_CHOICE. |

### HumanApprovalTool constructor arguments

| Argument | Type | Default | Description |
|---|---|---|---|
| `comment_mode` | `CommentMode` | `"none"` | Wired into each interaction created by the tool. |
| `comment_enforcement` | `CommentEnforcement` | `"soft"` | Enforcement mode for the tool. |
| `notify_comment` | `bool` | `True` | Whether to include the comment in the originator notice. |

### HumanTool LLM arguments

| Argument | Type | Default | Description |
|---|---|---|---|
| `comment_mode` | `str` | `"none"` | Override the interaction's comment mode. |
| `options` | `List[Dict[str, Any]]` | `[]` | Each option can include a `comment` field. |

## Usage Examples

### Approval tool with required_on_reject

```python
from parrot.human import HumanApprovalTool

tool = HumanApprovalTool(
    name="refund_approval",
    description="Ask a reviewer to approve or reject a refund request.",
    args_schema=RefundArgs,
    question_template="Approve refund of ${amount} for {reason}?",
    comment_mode="required_on_reject",
    comment_enforcement="strict",
)
```

### on_event callback reading comment/comments

```python
from parrot.human import HitlTierEvent

async def on_decision(event: HitlTierEvent) -> None:
    if event.comment:
        print(f"Decision by {event.respondent}: {event.value} with comment: {event.comment}")
    for vote in event.comments:
        print(f"Vote by {vote.respondent}: {vote.value}, comment: {vote.comment}")
```

## Channels

### Teams

- `optional` / `required`: `Input.Text id="comment"` above the buttons (`isRequired` only for required).
- `required_on_reject`: Approve stays a direct submit and may carry an optional `comment`; Reject becomes an `Action.ShowCard` whose sub-card holds `Input.Text id="reject_comment"` (`isRequired`) and a "Confirm reject" submit.
- SINGLE_CHOICE with any commented option: `Input.Text id="comment"` whose label names the options that require it.
- The comment is read with precedence `reject_comment` → `comment`.

### Web

The `hitl:question` payload advertises `comment_mode`, `comment_enforcement`, `comment_max_length` and per-option `comment`. `HITLResponseBody.comment` is passed through, and `HitlCommentRequired` maps to 422.

### Telegram

- `soft`: the tap records the decision as today. If the requirement is not `none`, the bot then sends a reason prompt with an inline *Skip* button, and the reply goes to `attach_comment`.
- `strict` + `required`: the tap holds the decision, and decision plus reason are submitted together when the reply arrives.
- Expiry: A pending comment prompt expires after `comment_reply_ttl` seconds (default 900 s). An expired strict hold submits nothing, and the decision button can be tapped again.
- `/cancel` dismisses a pending reason prompt, even when no tracked interaction remains.
- A terminal resolution (timeout, another respondent, cancellation) releases a strict hold.
- Skip only clears the prompt it belongs to (bound to its own nonce).
- When a free-text prompt is also open in the chat, only a reply that quotes the reason prompt counts as the reason.
- A failed strict submit (audit unavailable or not recorded) keeps the hold; the human sends the reason again.

### CLI

A `Prompt.ask` for the comment after the decision when the requirement is not `none`. In strict mode it re-prompts until non-empty.

## Migration from the `billing_reason` wrapper

The old workaround involved monkey-patching `channel._renderer` to add an `Input.Text` (`id="billing_reason"`) and wrapping `channel.on_turn` to parse the submit payload. This depended on private details and broke when the internal payload shape changed.

To migrate:

1. Remove the renderer and on_turn wrappers.
2. Set `comment_mode="required_on_reject"` on the interaction or tool.
3. Read the comment from `HitlTierEvent.comment` or the journal's `details.comment`.

## Gotchas

- **Telegram in-memory state**: Telegram's "record now, add the reason afterwards" flow holds the decision in memory. If the process restarts before the reason is submitted, the held decision is lost and the interaction falls to its timeout. Additionally, an unanswered prompt or hold expires after `comment_reply_ttl`.
- **Old Teams clients**: Teams clients that do not support the new card schema will not render the comment inputs. The interaction will behave as if `comment_mode="none"`.
- **Escalate ignores comments**: The Escalate action never carries a comment, even when the interaction requires one. The escalation note is deferred.
- **get_result() omits amendments**: The `InteractionResult` returned by `get_result()` does not include late comments attached via `attach_comment`. Read the journal for the full history.
- **500/1000 limits**: Comments are truncated to 1000 characters for storage, and displayed with a 500-character cut in resolved cards.

## Related

- [Teams HITL channel](hitl-teams-channel.md) — card rendering
- [HITL audit](hitl-audit.md) — evidence keys and topics
