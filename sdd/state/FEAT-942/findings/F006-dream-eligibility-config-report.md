---
id: F006
query_id: Q025
type: read
intent: "Existing deterministic eligibility rules before the dream LLM call (is there already a gate?)."
executed_at: 2026-12-03T02:06:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-007]
---

# F006 — A per-episode deterministic gate already exists (`is_eligible`); no per-cluster gate, no receipts

## Summary

Source claim PARTLY TRUE: the dream cycle "no tiene un contrato de cuándo NO llamar" is overstated. There is
a pure, deterministic per-episode filter (`is_eligible`, four rules: not consolidated/forgotten, category
not excluded, unverified conversation turns excluded, importance ≥ threshold or a lesson present) and a
per-cycle group cap. What is missing is what the proposal targets: per-CLUSTER admission (size, sessions,
novelty), per-tenant/day LLM budget, deterministic clustering, and persisted per-stage receipts —
`DreamCycleReport` is returned and logged but never persisted, and carries only aggregate counters with no
stage/reason. `DreamConfig` is the natural home for gate thresholds; `DreamState` (JSON sidecar per tenant)
holds the watermark `last_run`.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/dream/eligibility.py`
  lines: 18-46
  symbol: `is_eligible`
  excerpt: |
    if "consolidated_into" in metadata or metadata.get("forgotten"):
        return False
    if category in config.excluded_categories:
        return False
    if (category == EpisodeCategory.QUERY_RESOLUTION.value
        and _value(episode.outcome) == EpisodeOutcome.PARTIAL.value
        and not config.include_unverified_turns):
        return False
    return episode.importance >= config.importance_threshold or bool(episode.lesson_learned)

- path: `packages/ai-parrot/src/parrot/memory/dream/models.py`
  lines: 64-102
  symbol: `DreamConfig`
  excerpt: |
    importance_threshold: int = 5
    similarity_threshold: float = 0.75
    max_groups_per_cycle: int = 20
    org_promotion_cycles: int = 3
    distill_model: str = "gemini-3.5-flash-lite"
    excluded_categories: list[str] = Field(default_factory=lambda: ["user_preference"])
    include_unverified_turns: bool = False
    heuristic_distill: bool = True

- path: `packages/ai-parrot/src/parrot/memory/dream/models.py`
  lines: 35-61
  symbol: `DreamState`
  excerpt: |
    last_run: datetime | None = None     # Watermark — created_at of the newest consolidated episode
    next_due: datetime | None = None
    running: bool = False
    reinforcement_counts: dict[str, int] = Field(default_factory=dict)
    promoted_pages: list[str] = Field(default_factory=list)

- path: `packages/ai-parrot/src/parrot/memory/dream/models.py`
  lines: 123-154
  symbol: `DreamCycleReport`
  excerpt: |
    episodes_collected: int = 0
    groups_formed: int = 0
    groups_distilled: int = 0
    groups_skipped: int = 0
    aborted: bool = False
    abort_reason: str | None = None
    groups_rejected_privacy: int = 0

- path: `packages/ai-parrot/src/parrot/memory/dream/models.py`
  lines: 157-204
  symbol: `save_state`
  excerpt: |
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(state.model_dump_json(indent=2), encoding="utf-8")
    os.replace(tmp, path)

- path: `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py`
  lines: 79-292
  symbol: `test_unverified_turn_and_preference_not_consolidated`
  excerpt: |
    async def test_privacy_flag_skips_group(
    async def test_watermark_holds_for_rejected_groups(
    async def test_unverified_turn_and_preference_not_consolidated(
    async def test_lessonless_groups_do_not_fill_the_cycle_cap(
    async def test_disabled_heuristic_consolidates_nothing_without_client(

## Notes

`excluded_categories` defaults to `["user_preference"]`: the existing guard that personal preferences never
reach the tenant brain — a `GateReceipt` store has no existing table; the dream plane persists state as JSON
files, the user plane as SQLite (decide where receipts live).
