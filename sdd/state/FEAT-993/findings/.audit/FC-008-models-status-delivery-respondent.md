---
id: FC-008
query_id: Q018
type: grep
intent: "Models: interaction status/outcome enums, multi-recipient targets, EscalationTier, HumanResponse respondent fields"
executed_at: 2026-12-08T17:08:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-008 — Models: InteractionStatus values, per-delivery id on interaction and response, respondent is a bare id

## Summary

`InteractionStatus` has pending / delivered / partial / completed / timeout / escalated / cancelled. `HumanInteraction` carries `delivery_id` (set per recipient on the dispatched snapshot), `question`, `context`, `target_humans: List[str]`, `consensus_mode` (default FIRST_RESPONSE), `current_tier_level`, `channel`. `HumanResponse` (`extra="forbid"`) has `respondent: str` (for Teams the AAD object id), `delivery_id`, `value`, `timestamp`, `metadata` — no display name. `EscalationTier.target_humans` is a list, so multi-approver tiers are first-class.

## Citations

- path: `packages/ai-parrot/src/parrot/human/models.py`
  lines: 74-83
  symbol: `InteractionStatus`
  excerpt: |
    class InteractionStatus(str, Enum):
        """Lifecycle status of a human interaction."""

        PENDING = "pending"
        DELIVERED = "delivered"
        PARTIAL = "partial"
        COMPLETED = "completed"
        TIMEOUT = "timeout"
        ESCALATED = "escalated"
        CANCELLED = "cancelled"

- path: `packages/ai-parrot/src/parrot/human/models.py`
  lines: 521-554
  symbol: `HumanInteraction`
  excerpt: |
    class HumanInteraction(BaseModel):
        ...
        delivery_id: str | None = None
        ...
        question: str
        context: Optional[str] = None
        ...
        target_humans: List[str] = Field(default_factory=list)
        consensus_mode: ConsensusMode = ConsensusMode.FIRST_RESPONSE
        ...
        current_tier_level: int = Field(default=0, ge=0)

- path: `packages/ai-parrot/src/parrot/human/models.py`
  lines: 640-671
  symbol: `HumanResponse`
  excerpt: |
    class HumanResponse(BaseModel):
        ...
        model_config = ConfigDict(extra="forbid")

        interaction_id: str
        response_id: str | None = None
        delivery_id: str | None = None
        respondent: str
        response_type: InteractionType
        ...
        metadata: Dict[str, Any] = Field(default_factory=dict)

- path: `packages/ai-parrot/src/parrot/human/models.py`
  lines: 692-701
  symbol: `InteractionResult`
  excerpt: |
    class InteractionResult(BaseModel):
        """Consolidated result of an interaction after consensus evaluation."""

        interaction_id: str
        status: InteractionStatus
        responses: List[HumanResponse] = Field(default_factory=list)
        consolidated_value: Any = None

- path: `packages/ai-parrot/src/parrot/human/models.py`
  lines: 292-304
  symbol: `EscalationTier`
  excerpt: |
    class EscalationTier(BaseModel):
        ...
        target_humans: List[str] = Field(default_factory=list)

## Notes

- "Approved by X" needs a display name: in `on_turn` it is available as `activity.from_property.name` (Bot Framework `ChannelAccount`; NOT read by current code — only `aad_object_id`, `email`, `id` are, see `teams.py:276-285, 314-319`). For other recipients' cards the name must travel with the resolve call or be put in `HumanResponse.metadata`.
- There is no RESOLVED/APPROVED/REJECTED status: the approve/reject outcome lives in `InteractionResult.consolidated_value` (bool for APPROVAL) and in `HitlTierEvent.kind` (FC-014).
