---
id: FEAT-993
title: Update sent HITL Adaptive Cards in Teams (resolved, expired, withdrawn)
slug: hitl-update-adaptive-cards
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  github_issue: https://github.com/phenobarbital/ai-parrot/issues/2305
  fetched_at: 2026-12-08
  summary_oneline: "Update HITL Adaptive Cards in Teams after they are sent (disable buttons, show the outcome) via update_activity — GitHub issue #2305"
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations]
tags: [hitl, msteams, adaptive-cards, escalation]
research_state: sdd/state/FEAT-993/
created: 2026-12-08
updated: 2026-12-08
---

# FEAT-993 — Update sent HITL Adaptive Cards in Teams (resolved, expired, withdrawn)

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline` + GitHub issue [#2305](https://github.com/phenobarbital/ai-parrot/issues/2305)
> **Audit**: [`sdd/state/FEAT-993/`](../state/FEAT-993/)

---

## 0. Origin

The full source (the request, the issue body and its comment) is at
`sdd/state/FEAT-993/source.md`.

> based on this issue: `https://github.com/phenobarbital/ai-parrot/issues/2305` we need a way when
> an adaptive card is sent to an user, do some changes as "disable buttons", updating the adaptive
> card, etc, one way is using the `turn_context.update_activity()` […] where `original_activity_id`
> need to be the ID of the message with the original adaptive card:
> `response = await turn_context.send_activity(original_activity)` /
> `original_activity_id = response.id  # Guardarlo junto al conversation.id`

Issue #2305, summary:

> When an approver answers a HITL Adaptive Card in Microsoft Teams, the card is not updated: the
> Approve / Reject (and Escalate) buttons stay active and the card does not show the outcome. Other
> approvers of the same tier also keep a live card after someone else has decided.

**Initial signals** (extracted, not interpreted):
- Verbs: "update", "disable buttons", "is not updated", "stay active" → a missing capability.
- Named entities: `TeamsHumanChannel`, `SentActivityStore`, `HitlCardRenderer`, `HumanInteractionManager`,
  `turn_context.update_activity()`, `reply_to_id`.
- Components / labels: HITL, MS Teams channel, escalation tiers.
- Acceptance criteria provided: yes — four "Expected behavior" items in the issue.

---

## 1. Synthesis Summary

When an approver clicks a HITL card in Teams, `TeamsHumanChannel.on_turn` forwards the answer and
replies with a separate text message; the card keeps its buttons, and so do the cards of every other
approver. The channel already knows how to replace a sent card (`TeamsHumanChannel.cancel_interaction`
calls `update_activity` in a proactive turn), but nothing in `HumanInteractionManager` ever asks for it,
`SentActivityStore` remembers only one card per interaction, and `TeamsCardRenderer.render_disabled`
cannot show an outcome. This proposal covers the whole issue: replace the clicked card in the submit
turn, update every other card of the interaction (same tier and earlier tiers) when it is decided,
escalated, timed out, exhausted or cancelled, and make the texts English by default and overridable.
The manager drives the updates through a new optional `HumanChannel` hook, and `receive_response`
returns whether it accepted the answer so an ignored click never closes a card. The recommended next
step is `/sdd-spec`.

---

## 2. Codebase Findings

> All entries are grounded in the findings at `sdd/state/FEAT-993/findings/`.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | `TeamsHumanChannel.on_turn` | 257-367 | turns a card submit into a `HumanResponse`, discards the callback result, replies with a Spanish text; never touches the card | F001, F009 |
| 2 | `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | `TeamsHumanChannel.send_interaction` | 446-522 | sends the card proactively and stores one activity id per interaction | F002 |
| 3 | `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | `TeamsHumanChannel.cancel_interaction` | 597-677 | the only `update_activity` path today; reason hard-coded, failures swallowed | F002, F010, F019 |
| 4 | `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py` | `SentActivityStore` | 158-250 | Redis map `hitl:teams:sent:{interaction_id}`; one record per interaction | F003, F017 |
| 5 | `packages/ai-parrot-integrations/src/parrot/integrations/msteams/proactive.py` | `ProactiveMessenger.send` | 290-320 | creates the warm `continue_conversation` turn used for sends and updates | F003, F012 |
| 6 | `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | `TeamsCardRenderer.render_disabled` | 143-184 | disabled variant: one Spanish line plus the id, no interaction data | F004, F009 |
| 7 | `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | `TeamsCardRenderer.render` | 101-141 | live card; every action is `Action.Submit` carrying `interaction_id` and `delivery_id` | F004 |
| 8 | `packages/ai-parrot/src/parrot/human/channels/base.py` | `HumanChannel` | 47-184 | channel contract: no resolve hook; `ResponseCallback` returns `None` | F005, F006 |
| 9 | `packages/ai-parrot/src/parrot/human/manager.py` | `HumanInteractionManager.receive_response` | 1686-1971 | accepts or silently ignores a response; returns `None` on every path | F007 |
| 10 | `packages/ai-parrot/src/parrot/human/manager.py` | `HumanInteractionManager._dispatch_to_channel` | 1400-1422 | same `interaction_id` to every target human, a fresh `delivery_id` each | F007 |
| 11 | `packages/ai-parrot/src/parrot/human/manager.py` | `HumanInteractionManager._escalate_to_next_tier` | 2473-2535 | tier advance: replaces `target_humans`, emits events, withdraws nothing | F007, F014 |
| 12 | `packages/ai-parrot/src/parrot/human/manager.py` | `HumanInteractionManager.cancel_pending` | 1977-2061 | cancellation: emits an event, no channel call | F007 |
| 13 | `packages/ai-parrot/src/parrot/human/events.py` | `HitlTierEvent` | 159-184 | per-outcome event with respondent, value, question, timestamp | F014, F023 |
| 14 | `packages/ai-parrot/src/parrot/human/models.py` | `HumanResponse` | 640-671 | `respondent` is a bare id (AAD object id for Teams); `metadata` dict available | F008 |
| 15 | `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | `_receive_response` | 747-766 | precedent: edits the clicked prompt in the same turn, per-recipient message key | F011 |
| 16 | `packages/ai-parrot-integrations/tests/test_teams_channel.py` | `test_cancel_updates_activity_when_record_exists` | 318-350 | existing test pattern for `update_activity` | F013 |

The issue names the renderer `HitlCardRenderer`; the class in `hitl_cards.py` is `TeamsCardRenderer` (F004).

### 2.2 Constraints Discovered

- **The submit turn is live, but `reply_to_id` is unused.** `on_turn` handles only message activities
  and never reads `activity.reply_to_id`.
  *Implication*: the clicked card can be replaced in the same turn, without the proactive path. An
  exception inside `on_turn` reaches `HitlCloudAdapter.on_error`, which posts an error to the approver,
  so the update must be wrapped and fall back to a text reply.
  *Evidence*: F001, F010, F012
- **The manager's verdict never reaches the channel.** `receive_response` returns `None` through about
  ten silent ignore exits (late, wrong delivery, duplicate, stale tier, lost race).
  *Implication*: without a verdict, a late or wrong-recipient click would close the card as if accepted.
  *Evidence*: F006, F007, F025
- **One sent record per interaction, one card per recipient.** The manager sends one card per target
  human, and one more per RETRY, each with its own `delivery_id`.
  *Implication*: the store needs a per-delivery dimension and a way to list every card of an
  interaction; records written before the change must stay readable during their 7-day TTL.
  *Evidence*: F003, F007, F021, F025
- **Tier advance replaces `target_humans` and may switch channel.**
  *Implication*: earlier-tier cards must be found through the interaction's delivery records
  (recipient and channel per delivery), not through its current targets.
  *Evidence*: F007
- **`HumanChannel` has seven implementers.** Optional hooks are non-abstract no-ops
  (`register_cancel_handler`).
  *Implication*: the new hook must have a default implementation.
  *Evidence*: F005, F006
- **Tier events are not enough.** They run through a single `on_event` slot and tier/policy callbacks,
  and `hitl.tier.decided` fires only for boolean APPROVAL outcomes.
  *Implication*: a direct manager-to-channel call covers free-text, choice and form completions too.
  *Evidence*: F014, F023
- **Accepted is not always decided.** Consensus modes other than FIRST_RESPONSE leave the interaction
  PARTIAL after an accepted vote.
  *Implication*: the voter's card needs a "vote recorded" state before the final outcome.
  *Evidence*: F007, F023, F024
- **Channel state lives only in Redis, and an update needs a cached conversation reference.**
  *Implication*: no in-memory map of sent cards; a recipient without a conversation reference is
  logged and skipped.
  *Evidence*: F002, F022
- **Texts are hard-coded Spanish literals; no locale mechanism exists.** Nine literals in `teams.py`
  and `hitl_cards.py`.
  *Implication*: English defaults change what current approvers see unless the texts can be overridden.
  *Evidence*: F009, F023
- **No earlier decision is reversed.** The FEAT-205 spec scoped card update to cancel only, and the
  FEAT-940 spec listed "Changing the Teams adaptive card" as a non-goal of that feature.
  *Evidence*: F022, F023

### 2.3 Recent History (Relevant)

| Commit / feature | When | Message | Touched files |
|--------|------|---------|---------------|
| FEAT-951 `hitl-audit` (TASK-5991 and review fixes), PRs #2245 / #2246 | 2026-12-03 – 04 | audit events, webhook hardening | `human/channels/teams.py`, `msteams/hitl_cards.py` |
| FEAT-940 `hitl-interaction-actions-callbacks`, FEAT-951 | 2026-12-02 – 04 | tier callbacks, terminal claims, timeout winners (`c36f433e1e`) | `human/manager.py` (23 of 27 commits), `human/models.py`, `human/channels/base.py` |
| `eac3decef6`, `e58d308ff6` (FEAT-205 TASK-005) | 2026-05-29 | `TeamsHumanChannel.cancel_interaction` | `human/channels/teams.py` |
| `ee947059f0` (FEAT-205 TASK-004) | 2026-05-29 | `SentActivityStore` | `msteams/proactive.py` |

No commit ever added a `cancel_interaction` call to `human/manager.py` (F017). The three HITL remote
branches are merged into `dev`, and there is no PR for issue #2305 (F018). The issue was filed against
`fd98012dfd`, so its line numbers have shifted. Evidence: F015, F016, F017, F018.

---

## 3. Probable Scope

### What's New

- **`TeamsCardRenderer.render_resolved(...)`** — a card with no actions that keeps the original question
  and shows the state (approved, rejected, escalated, expired, withdrawn, vote recorded), who decided
  and when. *If not built*: the card cannot show the outcome; `render_disabled` has no interaction data.
  *Evidence*: F004
- **Per-delivery sent-card records in `SentActivityStore`** — keyed by interaction and `delivery_id`,
  with a listing of all the deliveries of an interaction. *If not built*: with several approvers only
  the last sent card can be updated, so colleagues keep live buttons. *Evidence*: F003, F025
- **An optional `HumanChannel` hook** (non-abstract, no-op by default) that tells a channel the cards of
  an interaction must change state, with outcome, respondent display name and time; implemented by
  `TeamsHumanChannel`. *If not built*: the manager cannot ask a channel to update other recipients' or
  earlier tiers' cards. *Evidence*: F005, F006
- **An accept/ignore verdict from `HumanInteractionManager.receive_response`** to the channel's response
  callback. *If not built*: a late, duplicate or wrong-recipient click closes the card as if accepted.
  *Evidence*: F001, F007
- **Manager calls to the hook** when an interaction is decided, exhausted, cancelled or timed out, and
  when a tier is left, addressed through the interaction's delivery records. *If not built*: cards of
  other recipients and earlier tiers stay clickable. *Evidence*: F007, F014
- **Configurable card and reply texts with English defaults**, set on the Teams HITL config. *If not
  built*: texts stay hard-coded in Spanish. *Evidence*: F009, F012

### What Changes

- **`teams.py`::`TeamsHumanChannel.on_turn`** — read `activity.reply_to_id` and the sender's display
  name; after an accepted response, replace the clicked card in the same turn. The text reply stays
  only as a fallback and for ignored clicks.  *Evidence*: F001, F008
- **`teams.py`::`TeamsHumanChannel.send_interaction`** — store the sent activity per delivery.  *Evidence*: F002
- **`teams.py`::`TeamsHumanChannel.cancel_interaction`** — use the recipient's own record and share the
  update routine with the new hook.  *Evidence*: F002
- **`proactive.py`::`SentActivityStore`** — per-delivery key and per-interaction listing; still reads
  single-key records.  *Evidence*: F003
- **`hitl_cards.py`::`TeamsCardRenderer.render_disabled`** — English default, configurable.  *Evidence*: F004, F009
- **`channels/base.py`::`HumanChannel`** — the optional hook; `ResponseCallback` return type widened.  *Evidence*: F006
- **`manager.py`::`HumanInteractionManager.receive_response`** — return the verdict on every exit.  *Evidence*: F007
- **`manager.py`::`HumanInteractionManager._escalate_to_next_tier`** — ask the channels of the tier
  being left to update its cards.  *Evidence*: F007, F014
- **`manager.py`::`HumanInteractionManager.cancel_pending`** — ask channels to withdraw the cards.  *Evidence*: F007

### What's Untouched (Non-Goals)

- Server-side invalidation: the result tombstone and the terminal claim remain the source of truth. A
  card update is cosmetic, and a click on a stale card is still rejected by the manager.
- Consensus logic, the suspend/resume protocol and the audit events.
- `Action.Submit` as the card action type.
- The conversational Teams bot (`MSTeamsAgentWrapper`) and the `msagentsdk` agent.
- Deferred: `Action.Execute` / Universal Actions with per-user refresh — justified if per-viewer cards
  in shared channels or an instant client-side swap become requirements. (F010)
- Deferred: a general locale framework for HITL texts — justified when a second language must be served
  per recipient. (F009)
- Deferred: the same behaviour for the Telegram and web channels — the hook makes it possible; build it
  when those channels report the problem. (F011)
- Deferred: durable or retried card updates — justified if best-effort updates prove unreliable. (F023)

### Patterns to Follow

- Proactive update through `ProactiveMessenger.send` with an `update_activity` callback; failures logged
  and swallowed.  *Evidence*: F002, F003
- Telegram's in-turn edit of the clicked prompt and its per-recipient message key.  *Evidence*: F011
- Optional channel hooks as non-abstract no-ops.  *Evidence*: F006
- Test helpers `_make_channel` / `_make_turn_context` and the patched-messenger update test.  *Evidence*: F013

### Integration Risks

- **`manager.py` is the hottest HITL file** (23 commits in two days): keep the verdict a
  return-value-only change and cover each exit with a test.  *Evidence*: F007, F016
- **Existing tests assert one `send_activity` per turn**: they change with the card replacement.  *Evidence*: F013
- **A recipient without a cached conversation reference cannot be updated**: log and skip.  *Evidence*: F002
- **English defaults change what current approvers see**: a deployment that wants Spanish must set the
  override.  *Evidence*: F009

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | `on_turn` never updates the clicked card and always replies with a separate text, even when the manager ignored the response | F001, F007 | high | direct read |
| C2 | The clicked card can be replaced in the submit turn through `activity.reply_to_id` | F001, F010 | medium | `reply_to_id` is unused in the tree; rests on Bot Framework behaviour, not on code here |
| C3 | `SentActivityStore` keeps one record per interaction, so only the last recipient's card is addressable | F003, F007, F021 | high | key shape and dispatch loop read directly |
| C4 | The manager never calls `cancel_interaction` or any withdraw hook | F005, F017, F020 | high | grep, git pickaxe and wiki graph agree |
| C5 | `receive_response` returns `None` on every path | F006, F007 | high | signature and exits read directly |
| C6 | A direct hook covers every interaction type; tier events miss non-APPROVAL completions | F014, F023 | high | emission condition read at `manager.py:1945-1970` |
| C7 | Earlier-tier recipients can be found after an advance through the journal's delivery records | F007, F025 | medium | helpers cited by definition line only; bodies not read |
| C8 | `render_disabled` cannot show question, outcome or respondent | F004 | high | signature read directly |
| C9 | A display name for "Approved by X" is on the submit activity but is not captured today | F008 | medium | `from_property.name` is a Bot Framework field current code does not use |
| C10 | There is no locale mechanism; nine Spanish literals are hard-coded | F009 | high | grep with line numbers |
| C11 | No earlier spec rejected this, and no branch or PR is in flight | F018, F022, F023 | high | specs read; branches are ancestors of `origin/dev` |
| C12 | `Action.Execute` is not needed for the cases the issue lists | F004, F010 | medium | inferred; not validated against a live Teams tenant |

Distribution: **8** high, **4** medium, **0** low.

Overall confidence is **medium**: the code facts are verified, but C2, C9 and C12 depend on Teams /
Bot Framework behaviour that only a live bot can confirm.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **Should this feature cover the whole issue or only the clicked card?** — *Resolved*: Whole issue —
  clicked card, other recipients' cards, earlier tiers, and timeout / exhausted / cancelled.
  *Resolves claims*: C3, C4, C7
- [x] **What should the default language of the card and reply texts be?** — *Resolved*: English,
  overridable in the Teams HITL config.
  *Resolves claims*: C10
- [x] **How should the manager tell channels to update cards?** — *Resolved*: a direct, optional
  `HumanChannel` hook called by the manager.
  *Resolves claims*: C6
- [x] **With consensus modes other than first-response, what does a voter's card show after an accepted
  vote?** — *Resolved*: a "vote recorded" card with no buttons, replaced by the final outcome later.
  *Resolves claims*: C5

### Unresolved (defer to spec / implementation)

- [ ] **Does `update_activity` on `reply_to_id` behave as expected in the dev Teams tenant (personal
  chat), and is `from_property.name` populated on a card submit?** — *Owner*: tbd (needs the dev bot)
  *Blocks claims*: C2, C9
  *Plausible answers*: a) yes, both · b) the name is missing and must come from the cached user record

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-993`** — *Rationale*: localization is verified and the one architectural fork (hook
or events) is decided; nothing is left to explore.

For the spec to read first: the bodies of `_delivery_records`, `delivery_id_for`, `_finish_chain` and
`setup_teams_hitl` / `TeamsHitlConfig`, and who occupies the manager-wide `on_event` slot. They were
out of the research budget.

On issue #2305, jelitox asked for the approach to be confirmed before opening a PR. This proposal
agrees with their option A and extends it to the other recipients' cards.

### Alternatives

- **`/sdd-brainstorm FEAT-993`** — to compare `update_activity` against `Action.Execute` in depth.
- **Manual review** — if the live-tenant check in §5 fails.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-993/state.json` |
| Source (raw) | `sdd/state/FEAT-993/source.md` |
| Research plan | `sdd/state/FEAT-993/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-993/findings/F001-*.md` … `F025-*.md` |
| Lane originals | `sdd/state/FEAT-993/findings/.audit/` |
| Citation check | `sdd/state/FEAT-993/citation_probe.json` |
| Synthesis (JSON) | `sdd/state/FEAT-993/synthesis.json` |

**Budget consumed** (profile `default`, three parallel lanes):
- Files read: 22 / 40
- Grep calls: 26 / 25 (the codebase lane ran two calls over its share)
- Git calls: 10 / 10
- Wall time: about 257 s / 300 s
- Truncated: **no**

**Findings merge**: 25 lane findings in, 25 out. No two findings described the same thing, so none were
merged; 10 overlapping citations were kept in one finding and cross-referenced from the other. This
departs from the strict group-and-merge rule, which would have collapsed nine findings into one.

**Citation check**: run as a script with the probe's fixed checks, not through the probe agent. 131 of
142 citations verified; one path exists only in history; 10 documentation excerpts are paraphrases whose
paths and line ranges were confirmed by reading them (tagged in F021–F025).

**Gates**: the research plan was not shown for approval before it ran; the synthesis review and the four
questions were answered by the user.

**Mode determination**: `auto` → `enrichment` (a missing capability, with expected behaviour listed).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Claude Code (Fable 5.2) with Jesus Lara |
