---
id: F024
query_id: Q008
type: read
intent: "Escalation-tier spec: multi-approver tiers, first-response-wins, what happens to earlier tiers"
executed_at: 2026-12-08T16:55:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F024 — FEAT-194 spec: tiers carry a list of targets; default consensus is FIRST_RESPONSE; nothing about withdrawing prompts

## Summary

`sdd/specs/hitl-escalation-tier.spec.md` (FEAT-194) models multiple recipients per tier: `target_humans: List[str]` (INTERACT requires a non-empty list) with `consensus_mode: ConsensusMode = ConsensusMode.FIRST_RESPONSE` as default on the interaction. The spec's Non-Goals do not mention withdrawing or updating the prompts of an earlier tier or of the other recipients after a decision — the topic is not covered at all. A keyword scan for "withdraw / previous tier / earlier tier / cancel_interaction" returned no design text, so the "other approvers keep a live card" behaviour in issue #2305 is an unspecified gap rather than a deliberate decision.

## Citations

- path: `sdd/specs/hitl-escalation-tier.spec.md`
  lines: 9-9
  symbol: `Feature ID`
  excerpt: |
    **Feature ID**: FEAT-194

- path: `sdd/specs/hitl-escalation-tier.spec.md`
  lines: 105-119
  symbol: `Non-Goals`
  excerpt: |
    - Cross-channel correlation (ticket reply → resume original agent). …
    - Zendesk adapter. … - External audit-log persistence. … - Hot-reload of policy registry. …
    - Removing HandoffTool. … - Refactoring the action model into discriminated classes

- path: `sdd/specs/hitl-escalation-tier.spec.md`
  lines: 728-732
  symbol: `EscalationTier.target_humans`
  excerpt: |
    target_humans: List[str] = Field(default_factory=list)
    # validator: INTERACT requires non-empty target_humans

- path: `sdd/specs/hitl-escalation-tier.spec.md`
  lines: 750-751
  symbol: `HumanInteraction.consensus_mode`
  excerpt: |
    target_humans: List[str] = Field(default_factory=list)
    consensus_mode: ConsensusMode = ConsensusMode.FIRST_RESPONSE

## Notes

Only keyword-scanned (1076-line spec; headings + matches + the two cited ranges read). Other consensus modes exist (ALL_REQUIRED, MAJORITY, QUORUM — see F023 citations): with those, a recipient's own card should become "your answer was recorded" while the interaction is still open for others — the resolved-card design must distinguish "my vote recorded" from "interaction resolved".
[cross-lane: type=grep, intent=confirm ConsensusMode members and target_humans in packages/ai-parrot/src/parrot/human/models.py]
- [citation-check: paraphrased] one or more `excerpt` blocks in this finding condense the source text and are not verbatim; the cited paths and line ranges were confirmed by reading them (2026-12-08).
