---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations]
tags: [hitl, teams, audit, concurrency]
docs:
  policy: required
  pages:
    - wiki/integrations/hitl-teams-channel.md
    - wiki/integrations/hitl-audit.md
ledger_issues:
  - issue:3af0209322eb
  - issue:532cc007f0b5
  - issue:56cfff70ca28
  - issue:0aba9bf0d977
  - issue:401b9eb21d8f
  - issue:97eef7bde99f
claim_actor: agent:sdd-fix:77dee2bc
---

# Feature Specification: HITL manager and channel fixes

**Feature ID**: FEAT-995
**Date**: 2026-12-09
**Author**: Codex
**Status**: approved
**Target version**: next dev release

## 1. Motivation & Business Requirements

### Problem Statement
Fix the six issues selected by planner version 2 for `fixgroup:6eeaa86b45bf`.
Resolved cards can misrepresent timeouts and collective decisions, stale asynchronous writes can
overwrite terminal cards, withdrawal text is partly fixed, and audit/retry cleanup has five gaps.

### Goals
- G1: Truthful, consistent card state and attribution across proactive and clicked-card paths.
- G2: Ordered best-effort card effects without delaying or failing interaction results.
- G3: Durable cancellation/correlation and retryable audit failures without losing evidence.
- G4: Bounded in-memory delivery state and accurate operational documentation.

### Non-Goals
No consensus algorithm change, provider SDK changes, new dependencies, shared-environment mutation,
or changes to other claimed ledger issues. The group context also names 8dc354671350 and
63f094c4d236; they are owned elsewhere and are not this feature's scope.
Deferred: distributed card-write coordination across separate channel instances — this fix addresses
the observed independent tasks within a manager/channel instance; transport exactly-once UI effects
are not promised.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:1817d8ea1ffa86b0f1cfcff4d781b4ccba26d36903da7df2ce4261eb69848949 evaluation_digest=sha256:7b052cfb257f573ff2cdeaa5de82b4a2a0834b40af0e25a448e3fb338669936b rules_version=1 status=pass -->

## 2. Architectural Design

### Overview
The user explicitly accepted both recommendations on 2026-12-09: omit decision metadata on
Expired/Escalated/Vote recorded cards, and omit individual attribution for collective decisions.
CANCELLED is also not a decision. FIRST_RESPONSE retains its accepted respondent.
Implement FEAT-993 AC5 for timeouts: `timed_out=True` presents EXPIRED even when DEFAULT produces
a COMPLETED business result. Preserve that default result and value.

Before terminal commit, the manager adds an internal `action_metadata["_prompt"]` object:
`{"state": "<PromptState.value>", "respondent": "<name or id> or null", "decided_at": "<ISO UTC> or null"}`.
Preserve every other action_metadata key. Only the terminal winner schedules effects.
For FIRST_RESPONSE use the first accepted response's name/id and timestamp; for collective decisions
use null respondent and terminal event time. Non-decision states have null metadata.
Teams validates the stored InteractionResult and uses this canonical context for clicked terminal
cards. Missing/legacy snapshots never authorize invented individual attribution.

Weakly held per-interaction asyncio locks serialize manager update passes and Teams writes.
Hold a strong local reference while acquiring/waiting and across transport awaits; recheck obsolete
nonterminal state inside the lock. Teams clicked, proactive, and cancellation operations share one
lock, while _replace_card itself does not recursively acquire it. A terminal result replaces earlier
states; different interactions stay independent and idle locks are collectible.

Cancellation reuses the existing terminal transition instead of fabricating an unaudited result.
Legacy child requests inherit ingress correlation. Channel audit failures produce retry feedback
without success acknowledgements or consuming retry state, and still propagate the original failure.
The audit subscriber uses a private Redis backend subclass overriding the verified decode seam with
ack=False; valid delivery behavior is inherited unchanged.

### Integration Points
| Existing component | Use |
| --- | --- |
| HumanInteractionManager._persist_result / HitlEventJournal.commit_terminal | Atomically persist canonical display context with the result. |
| HumanChannel.update_interaction | Preserve optional hook; Telegram uses it only for terminal memory cleanup. |
| TeamsCardRenderer.DEFAULT_TEXTS | Add reason_withdrawn and reply_retry using existing overrides. |
| RedisStreamsBackend._decode_or_ack | Audit-only override preserving undecodable entries pending. |

### Data Models and Public Interfaces
No new public model or signature. InteractionResult.action_metadata already accepts JSON-compatible
data. Add only its private _prompt object, private lock maps, the private audit backend, and the
existing optional Telegram update_interaction override. Authenticate identities through existing
channel checks; never trust submitted card metadata.

## 3. Module Breakdown

#### Necessity Ladder
| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
| --- | --- | --- | --- | --- | --- |
| M1: Canonical terminal prompt context and ordered manager updates | R7 | `packages/ai-parrot/src/parrot/human/manager.py:412`; existing lifecycle/renderer/transport machinery; missing behavior listed in §6 | G1/G2, AC1 | Private state/branches at existing sites | 65 |
| M2: Consistent Teams card metadata, ordering and withdrawal text | R7 | `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404`; existing lifecycle/renderer/transport machinery; missing behavior listed in §6 | G1/G2, AC2 | Private state/branches at existing sites | 100 |
| M3: Durable caller cancellation and legacy escalation correlation | R7 | `packages/ai-parrot/src/parrot/human/manager.py:412`; existing lifecycle/renderer/transport machinery; missing behavior listed in §6 | G3/G4, AC3 | Private state/branches at existing sites | 35 |
| M4: Retryable audit failure feedback and delivery-state cleanup | R7 | `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404`; existing lifecycle/renderer/transport machinery; missing behavior listed in §6 | G3/G4, AC4 | Private state/branches at existing sites | 65 |
| M5: Keep undecodable audit entries pending for recovery | R7 | `packages/ai-parrot/src/parrot/human/audit.py:54`; existing lifecycle/renderer/transport machinery; missing behavior listed in §6 | G3/G4, AC5 | Private state/branches at existing sites | 25 |
| M6: Documentation — HITL card decisions and audit recovery | R6 | Existing wiki pages | G3/G4, AC6 | Documentation edits | 0 |
Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 5 · deferred 1 · estimated 290 non-test LOC.

#### Delegation-eligible modules
All six use the normal sdd-worker path. None carries a mechanical targeted-writer packet:
concurrency and failure-path tests require implementation judgment within the explicit contracts.

### Module 1: Canonical terminal prompt context and ordered manager updates
- **Files**: `packages/ai-parrot/src/parrot/human/manager.py`, `packages/ai-parrot/tests/test_human_manager.py`.
- **Responsibility**: Make timeout presentation EXPIRED before mapping COMPLETED defaults; preserve result status and consolidated_value. Before commit_terminal, populate result.action_metadata['_prompt'] with state, respondent and decided_at (ISO UTC or null), preserving all other action metadata. Use FIRST_RESPONSE only for individual attribution; collective modes have respondent=null. Use the first accepted response's name/id and timestamp for FIRST_RESPONSE; collective decision time is the terminal event's occurred_at. Non-decision states have null attribution/time. Schedule the immutable snapshot only after winning the terminal claim. Serialize _update_prompts per interaction with weakly held asyncio locks; hold the local lock through all channel awaits and skip obsolete nonterminal passes when a terminal result already exists. Keep result delivery detached and best-effort.
- **Depends on**: none.
- **Interface Skeleton**:
```python
# verified: packages/ai-parrot/src/parrot/human/manager.py:412, :448, :461
async def _persist_result(self, result: InteractionResult, *, interaction: HumanInteraction, events: list[HitlLifecycleEvent]) -> bool:
    """Commit canonical prompt metadata atomically; schedule effects only for the winner."""
@staticmethod
def _prompt_state_for(interaction: HumanInteraction, result: InteractionResult) -> PromptState:
    """Show expiry for timed-out defaults without altering the returned business result."""
async def _update_prompts(self, interaction_id: str, state: PromptState, *, tier_level: Optional[int] = None, respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> None:
    """Serialize best-effort delivery updates; stale nonterminal passes cannot win."""
```

### Module 2: Consistent Teams card metadata, ordering and withdrawal text
- **Files**: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`, `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`, `packages/ai-parrot-integrations/tests/test_hitl_cards.py`, `packages/ai-parrot-integrations/tests/test_teams_channel.py`, `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py`.
- **Responsibility**: Show decided_by/decided_at only for APPROVED, REJECTED and COMPLETED. For a terminal clicked card, read and validate the persisted InteractionResult and its _prompt snapshot from TASK-6260; use this server-owned attribution instead of the clicker's identity. An old result without the snapshot or an unavailable result must not invent a decider: omit individual attribution; preserve the supplied terminal verdict and timestamp only when trustworthy. Use one weakly held asyncio lock per interaction across proactive, clicked and cancellation writes, rechecking nonterminal obsolescence inside that lock. Never let a nonterminal write overwrite a terminal card. Add DEFAULT_TEXTS['reason_withdrawn']='withdrawn'; resolve it through renderer.text, and catch rendering failures in cancel_interaction, returning False without deleting the sent record. Preserve authenticated identity and best-effort transport semantics.
- **Depends on**: TASK-6260.
- **Interface Skeleton**:
```python
# verified: packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py:201; packages/ai-parrot-integrations/src/parrot/human/channels/teams.py:404, :697, :738
def render_resolved(self, interaction_id: str, state: PromptState, *, question: Optional[str] = None, respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> Dict[str, Any]:
    """Render metadata only for actual decision states, always without actions."""
async def cancel_interaction(self, interaction_id: str, recipient: str) -> bool:
    """Use configurable withdrawal text; retain retryable records on render failure."""
async def update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str], state: PromptState, respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> bool:
    """Serialize proactive and clicked writes with server-owned terminal context."""
```

### Module 3: Durable caller cancellation and legacy escalation correlation
- **Files**: `packages/ai-parrot/src/parrot/human/manager.py`, `packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py`.
- **Responsibility**: Journal caller cancellation through the existing terminal transition/cancel_pending path instead of returning an unpersisted CANCELLED value. Cover cancellation during dispatch and while waiting. Shield the local future from caller cancellation as needed so cancel_pending resolves the existing waiter without accidental rehydration; preserve the API's returned CANCELLED result on a winning cancellation and return the canonical winner on a race. Do not mask journal failure. Copy the parent's correlation_id, source_message_id, source_message_received_at and session_id into the legacy non-policy escalation child; keep its new interaction_id and fresh delivery provenance.
- **Depends on**: TASK-6260.
- **Interface Skeleton**:
```python
# verified: packages/ai-parrot/src/parrot/human/manager.py:1354, :2056, :3097
async def request_human_input(self, interaction: HumanInteraction, channel: str = "telegram") -> InteractionResult:
    """Commit caller cancellation before reporting it; propagate journal failure."""
async def _escalate(self, interaction: HumanInteraction, channel: str) -> None:
    """Give legacy escalation children their parent's ingress correlation."""
```

### Module 4: Retryable audit failure feedback and delivery-state cleanup
- **Files**: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`, `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`, `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py`, `packages/ai-parrot/tests/human/test_hitl_audit_channels.py`.
- **Responsibility**: Catch HitlAuditUnavailable at Teams/Telegram response entry points, issue explicit retry feedback, and preserve the exception/retry contract: do not send success acknowledgements, mutate cards, consume tokens or clear pending state before durable receipt succeeds. Teams text is configurable as reply_retry='Response not recorded. Please try again.'. Telegram uses the channel's existing messaging path; retry notification failures cannot mask the original journal failure. Preserve response_id and delivery_id on retry. Prune Telegram _delivery_ids on terminal update, cancellation and close without deleting durable provenance; add an optional update_interaction override matching HumanChannel's existing signature for terminal cleanup only, returning False because Telegram card replacement is unchanged. For a superseded delivery, never prune a newer delivery mapping. Teams has no _delivery_ids mapping; do not invent one.
- **Depends on**: TASK-6261.
- **Interface Skeleton**:
```python
# verified: packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py:1022; update hook declared by HumanChannel
async def _receive_response(self, response: HumanResponse) -> bool:
    """Report retryable audit failure without consuming input or masking the failure."""
# New override of the existing optional HumanChannel contract:
async def update_interaction(self, interaction_id: str, recipient: str, *, delivery_id: Optional[str], state: PromptState, respondent: Optional[str] = None, decided_at: Optional[datetime] = None) -> bool:
    """Prune matching terminal in-memory deliveries; return False without card edits."""
```

### Module 5: Keep undecodable audit entries pending for recovery
- **Files**: `packages/ai-parrot/src/parrot/human/audit.py`, `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py`.
- **Responsibility**: Add a private _HitlAuditRedisBackend(RedisStreamsBackend) in audit.py, scoped to the audit subscriber. Override _decode_or_ack with the installed backend signature and delegate with ack=False regardless of the incoming flag. Use this subclass in PostgresHitlAuditSubscriber.start, retaining unlimited deliveries and no retention. Malformed or unsupported-schema envelopes remain pending and never get dedup-marked; valid events retain commit-before-ACK semantics. Do not modify the installed dependency or shared environments.
- **Depends on**: none.
- **Interface Skeleton**:
```python
# New private subclass in packages/ai-parrot/src/parrot/human/audit.py; verified dependency seam:
# navigator_eventbus/backends/redis_streams.py:808 in the installed environment.
class _HitlAuditRedisBackend(RedisStreamsBackend):
    """Retain malformed audit stream entries for recovery without acknowledging them."""
    async def _decode_or_ack(self, stream: str, msg_id: Any, fields: dict[str, Any], *, context: str, ack: bool = True) -> EventEnvelope | None:
        """Delegate decoding with ack=False; preserve valid-envelope handling."""
```

### Module 6: Documentation — HITL card decisions and audit recovery
- **Files**: `wiki/integrations/hitl-teams-channel.md`, `wiki/integrations/hitl-audit.md`.
- **Responsibility**: Update existing Teams and HITL audit wiki pages to describe the implemented behaviors and accepted user choices. Document timeout defaults, non-decision metadata, collective attribution, retry and withdrawal text keys, best-effort serialized card updates, cancellation/child correlation, Telegram in-memory cleanup, and retained malformed audit entries requiring operator recovery. Keep existing public API references and deployment examples accurate.
- **Depends on**: TASK-6260, TASK-6261, TASK-6262, TASK-6263, TASK-6264.
- **Interface Skeleton**:
No public interfaces. Modify the two existing wiki pages from the techwiki-page conventions.


## 4. Test Specification

### Unit and Integration Tests
| Module | Required behavior |
| --- | --- |
| M1 | TimeoutAction.DEFAULT with true/false/arbitrary defaults displays EXPIRED while the agent still gets the original COMPLETED default result. FIRST_RESPONSE retains the accepted person's name/id; ALL_REQUIRED, MAJORITY and QUORUM omit individual attribution, including a QUORUM whose last voter opposes the winning value. The committed _prompt snapshot is identical to manager channel-update arguments, preserves other action_metadata, and is absent from losing effects. A controlled delayed ESCALATED pass cannot finish after a terminal pass; different interactions remain independent; channel errors cannot fail the result; lock entries do not grow after idle completion. |
| M2 | Expired, Cancelled, Escalated and Recorded cards omit both decision lines even if a caller supplies metadata; decision states preserve allowed metadata. Clicked and proactive cards use identical canonical context for FIRST_RESPONSE and collective outcomes; tests exercise QUORUM with an opposing last clicker. Deterministic blocked-transport races cover clicked RECORDED and lifecycle ESCALATED updates versus terminal updates, ensuring the terminal display wins. Withdrawal reason is overridable; malformed disabled template returns False and retains sent records; no actions remain on successfully resolved cards. |
| M3 | Cancelling the blocking request produces exactly one durable terminal cancellation before reporting CANCELLED and leaves no pending timeout/waiter. A concurrent decision wins consistently; audit failure propagates rather than reporting unaudited success; dispatch cancellation is covered. A legacy escalation child shares the parent's correlation and ingress fields but has a distinct interaction_id and no reused delivery_id. |
| M4 | Teams and every Telegram response path provide retry feedback for HitlAuditUnavailable while propagating the journal failure and preserving tokens/cards/pending state. A successful retry uses the same durable submission identity and only then acknowledges and consumes input state. Telegram terminal cleanup, cancellation and close remove applicable in-memory delivery entries; stale attempts cannot remove newer ones; escalation/recorded states retain entries. |
| M5 | Malformed and unsupported-schema envelopes cause no XACK, callback invocation or dedup write, and remain reclaimable. A valid envelope still reaches the subscriber and is acknowledged only after successful persistence; SQL callback failures remain pending. start still passes retention=None and max_deliveries=None and preserves ownership of the supplied Redis client; tests pin the private dependency seam. |
Use existing AsyncMock-based fixtures, the in-memory recording HITL journal, and asyncio.Event
barriers. Assert final card contents, no premature ACK/dedup, retained retry state, and durable
terminal evidence rather than internal call counts alone. Keep existing service-backed audit tests;
new transport regressions must also run in isolation without PostgreSQL.

### Validation Contract
tests:
- packages/ai-parrot/tests/test_human_manager.py
- packages/ai-parrot-integrations/tests/test_hitl_cards.py
- packages/ai-parrot-integrations/tests/test_teams_channel.py
- packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py
- packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py
- packages/ai-parrot/tests/human/test_hitl_audit_channels.py
- packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py
markers: none

## 5. Acceptance Criteria
- [ ] **AC1** — TimeoutAction.DEFAULT with true/false/arbitrary defaults displays EXPIRED while the agent still gets the original COMPLETED default result. FIRST_RESPONSE retains the accepted person's name/id; ALL_REQUIRED, MAJORITY and QUORUM omit individual attribution, including a QUORUM whose last voter opposes the winning value. The committed _prompt snapshot is identical to manager channel-update arguments, preserves other action_metadata, and is absent from losing effects. A controlled delayed ESCALATED pass cannot finish after a terminal pass; different interactions remain independent; channel errors cannot fail the result; lock entries do not grow after idle completion.
- [ ] **AC2** — Expired, Cancelled, Escalated and Recorded cards omit both decision lines even if a caller supplies metadata; decision states preserve allowed metadata. Clicked and proactive cards use identical canonical context for FIRST_RESPONSE and collective outcomes; tests exercise QUORUM with an opposing last clicker. Deterministic blocked-transport races cover clicked RECORDED and lifecycle ESCALATED updates versus terminal updates, ensuring the terminal display wins. Withdrawal reason is overridable; malformed disabled template returns False and retains sent records; no actions remain on successfully resolved cards.
- [ ] **AC3** — Cancelling the blocking request produces exactly one durable terminal cancellation before reporting CANCELLED and leaves no pending timeout/waiter. A concurrent decision wins consistently; audit failure propagates rather than reporting unaudited success; dispatch cancellation is covered. A legacy escalation child shares the parent's correlation and ingress fields but has a distinct interaction_id and no reused delivery_id.
- [ ] **AC4** — Teams and every Telegram response path provide retry feedback for HitlAuditUnavailable while propagating the journal failure and preserving tokens/cards/pending state. A successful retry uses the same durable submission identity and only then acknowledges and consumes input state. Telegram terminal cleanup, cancellation and close remove applicable in-memory delivery entries; stale attempts cannot remove newer ones; escalation/recorded states retain entries.
- [ ] **AC5** — Malformed and unsupported-schema envelopes cause no XACK, callback invocation or dedup write, and remain reclaimable. A valid envelope still reaches the subscriber and is acknowledged only after successful persistence; SQL callback failures remain pending. start still passes retention=None and max_deliveries=None and preserves ownership of the supplied Redis client; tests pin the private dependency seam.
- [ ] **AC6** — Both pages accurately document the final implemented behavior and new text keys. The pages explain that default result delivery is unchanged, collective decisions have no individual decider, and malformed audit entries remain pending. The documentation validator passes without introducing unimplemented public APIs.
- [ ] The worker validates the complete feature contract plus changed-file lint/format checks.
- [ ] No source changes outside declared paths or dependencies outside §7.
- [ ] Issue 97eef7bde99f is resolved only after M3, M4 and M5 all pass: its five subitems are indivisible closure evidence.
- [ ] Code review verifies both proactive and clicked-card outcomes, cancellation/terminal races, and retry safety.

## 6. Codebase Contract

### Verified Imports
```python
import asyncio
from weakref import WeakValueDictionary
from datetime import datetime, timezone
from typing import Any, Optional
from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import RedisStreamsBackend
from parrot.human.models import ConsensusMode, HumanInteraction, HumanResponse, InteractionResult, InteractionStatus, InteractionType, PromptState
from parrot.human.journal import HitlAuditUnavailable, HitlTransitionConflict
from parrot.human.manager import HumanInteractionManager
from parrot.integrations.msteams.hitl_cards import TeamsCardRenderer
```
Model definitions: models.py:544, :662, :714; errors: journal.py:18 and :22; manager imports: manager.py:3–42;
audit transport imports: audit.py:10–12; renderer: hitl_cards.py:112; all paths are under the source roots
listed below. asyncio/weakref/datetime/typing are stdlib. Existing tests already import pytest and
unittest.mock. The installed transport seam is verified at
`.venv/lib/python3.12/site-packages/navigator_eventbus/backends/redis_streams.py:808`
with `ack: bool=True`; _handle_message invokes it before any dedup or ACK at :775.
No installed files may be edited.

### Existing Class Signatures
The module skeletons retain existing signatures except for the declared optional Telegram override.
HumanInteraction has correlation_id, source_message_id, source_message_received_at, session_id and
delivery_id at models.py:549–553. InteractionResult has timed_out and action_metadata at :721–724.
Manager cancellation reuses cancel_pending(interaction_id: str, reason: str="user_cancelled")->bool
(manager.py:2056) and get_result(interaction_id: str)->Optional[InteractionResult] (:1664).
Telegram receipt entry is _receive_response(response: HumanResponse)->bool (:1022).

### Does NOT Exist
Verified searches over the declared modules found no _prompt_locks in manager.py, no _card_update_locks
in teams.py, no _prompt snapshot in terminal results, and no _HitlAuditRedisBackend in audit.py.
Teams has no _delivery_ids mapping; only Telegram has it. Telegram currently has no update_interaction
override. Search: `rg -n '_prompt_locks|_card_update_locks|_HitlAuditRedisBackend|_prompt\x22' <declared source files>`.
M1–M5 extend these existing sites; they do not justify a new public abstraction or dependency.

### Edit Sites
Verified against `d57b7868a460cc0ef1570cc3694c13aefd4680f7`. All anchors have exactly one occurrence.
| File | Action | Verbatim anchor line | Verified at | Occurrences |
| --- | --- | --- | --- | --- |
| `packages/ai-parrot/src/parrot/human/manager.py` | MODIFY | `async def _persist_result(` | 412 | 1 |
| `packages/ai-parrot/tests/test_human_manager.py` | MODIFY | `def test_cancel_and_timeout_states() -> None:` | 1741 | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py` | MODIFY | `async def _update_clicked_card(` | 404 | 1 |
| `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py` | MODIFY | `def render_resolved(` | 201 | 1 |
| `packages/ai-parrot-integrations/tests/test_hitl_cards.py` | MODIFY | `def test_render_resolved_shows_question_respondent_time(` | 281 | 1 |
| `packages/ai-parrot-integrations/tests/test_teams_channel.py` | MODIFY | `async def test_on_turn_replaces_clicked_card() -> None:` | 462 | 1 |
| `packages/ai-parrot-integrations/tests/test_teams_hitl_integration.py` | MODIFY | `class _FakeConfig:` | 42 | 1 |
| `packages/ai-parrot/tests/human/test_hitl_audit_review_fixes.py` | MODIFY | `async def test_timeout_after_partial_vote_resolves_waiter(hitl_manager) -> None:` | 61 | 1 |
| `packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py` | MODIFY | `async def _receive_response(self, response: HumanResponse) -> bool:` | 1022 | 1 |
| `packages/ai-parrot/tests/human/test_hitl_audit_channels.py` | MODIFY | `class TestTeamsProvenance:` | 124 | 1 |
| `packages/ai-parrot/src/parrot/human/audit.py` | MODIFY | `class PostgresHitlAuditSubscriber:` | 54 | 1 |
| `packages/ai-parrot/tests/human/test_hitl_audit_subscriber.py` | MODIFY | `class TestAuditSubscriber:` | 74 | 1 |
| `wiki/integrations/hitl-teams-channel.md` | MODIFY | `## Cancel / Update` | 359 | 1 |
| `wiki/integrations/hitl-audit.md` | MODIFY | `## Public API` | 43 | 1 |

## 7. Implementation Notes & Constraints
### External Dependencies
None added. navigator-eventbus already appears in packages/ai-parrot/pyproject.toml:201;
pytest and pytest-asyncio are in root pyproject.toml:64–65. Existing asyncpg integration tests remain.
Use black (120 columns), ruff and the shared venv with worktree PYTHONPATH. Never uv sync or install
dependencies into the shared environment.

### Risks and Known Shortcuts
- The audit transport seam is private and version-sensitive: pin it with a regression test and
  document retained malformed entries. Do not copy the backend loop or patch the dependency.
- Locking is per instance; document that limit and preserve failures as best-effort.
- A legacy or missing terminal snapshot omits individual attribution; it never guesses a voter.
- Keep original audit exceptions observable even if retry-feedback delivery fails.
- Avoid silent missing-fixture skips as evidence: report unavailable service tests separately.
- Only implement this session's six claimed issues; other in-flight HITL work is outside scope.

## Worktree Strategy
One feature worktree: `feat-FEAT-995-human-manager-fixes`, base `origin/dev`.
sdd-fix's explicit worktree isolation overrides subordinate commands' main-checkout authoring examples.
M2 consumes M1's snapshot; M3 follows M1 because both modify manager.py; M4 follows M2 because both
modify teams.py/hitl_cards.py. M5 is independent. M6 documents all five modules and follows them.
All tasks are parallel=true; none mutates an external shared resource or dependency manifest.
Do not reset or discard other sessions' changes; refresh anchors after dependencies land.

## Consequences

<!-- decision-audit: input_digest=sha256:1817d8ea1ffa86b0f1cfcff4d781b4ccba26d36903da7df2ce4261eb69848949 evaluation_digest=sha256:7b052cfb257f573ff2cdeaa5de82b4a2a0834b40af0e25a448e3fb338669936b rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, integrations, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: audit, concurrency, hitl, teams
- Targets resolved: 5/5
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "integrations",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 5,
    "targets_total": 5,
    "unmapped_tags": [
      "audit",
      "concurrency",
      "hitl",
      "teams"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:7b052cfb257f573ff2cdeaa5de82b4a2a0834b40af0e25a448e3fb338669936b",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:1817d8ea1ffa86b0f1cfcff4d781b4ccba26d36903da7df2ce4261eb69848949",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:652ee0788dee1f146828915dcd781ac17632ead6861fb4d29249cef9191f35e5",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions
- [x] Non-decision card metadata — user: use the recommendation to omit Decided by/at.
- [x] Collective decisions — user: use the recommendation to omit individual attribution.
- [x] Timeout defaults — implement the reported bug and FEAT-993 AC5 using timed_out;
  preserve COMPLETED/default agent behavior.
No unresolved implementation-blocking questions.

## 9. Design Research Cross-Check
Optional independent design research skipped: this is direct ledger intake with verified issue bodies,
source anchors and explicit user choices; no accepted brainstorm/proposal or intake artifact is present.
This does not waive the worker's required adversarial code review.

## 10. Documentation
Exactly one documentation task updates wiki/integrations/hitl-teams-channel.md and wiki/integrations/hitl-audit.md,
using sdd/templates/techwiki-page.md conventions. Validate with
`parrot sdd techwiki check --spec sdd/specs/human-manager-fixes.spec.md --root .`.

## Decisions
The accepted user choices supersede FEAT-993's unconditional display of supplied decision metadata
and last-voter attribution. They change presentation only, preserving consensus and durable identity.

```yaml
schema_version: 1
document_id: human-manager-fixes
entries:
  - id: truthful-prompt-metadata
    statement: Only decision states display decision metadata; collective outcomes omit individual attribution and timeout defaults display expiry without changing the agent result.
    relation: constrains
    about: [integrations]
    targets:
      - file:packages/ai-parrot/src/parrot/human/manager.py
      - file:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py
      - file:packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py
    contradicts: []
    supersedes: []
    rationale: User accepted both display recommendations; FEAT-993 AC5 requires expiry for timeout.
    rejected_alternatives: [attribute collective results to the last voter, describe non-decisions as decisions]
  - id: preserve-retryable-audit-evidence
    statement: Caller cancellation must be journaled, channel audit failures must retain retry state, and undecodable audit entries must remain pending without acknowledgement.
    relation: requires
    about: [integrations]
    targets:
      - file:packages/ai-parrot/src/parrot/human/manager.py
      - file:packages/ai-parrot/src/parrot/human/audit.py
      - file:packages/ai-parrot-integrations/src/parrot/human/channels/telegram.py
      - file:packages/ai-parrot-integrations/src/parrot/human/channels/teams.py
    contradicts: []
    supersedes: []
    rationale: Preserve durable evidence before reporting success and keep failed submissions recoverable.
    rejected_alternatives: [success acknowledgement before persistence, silently discard undecodable audit envelopes]
```
