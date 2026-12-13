---
id: F010
query_id: Q037
type: read
intent: "FSRS ranking: which record types enter ranking (guard that schemas/intentions never do)."
executed_at: 2026-12-03T02:11:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_ids: [FC-012]
---

# F010 — FSRS dynamics already excludes user knowledge by type; the guard is structural

## Summary

Source claim CONFIRMED ("FSRS (no usuario)"). `rank_candidates` only applies retrievability to candidates
for which `_is_experiential` holds (episodic and brain); "user knowledge and skills are never ranked by
dynamics". `MemoryRef.kind` is restricted by regex to `episode|brain`, so a schema or intention cannot even
be expressed as a reviewable ref. In the assembler, the `user_knowledge` section sorts by `relevance`, never
by `ranking_score`. New candidate types for schemas/intentions stay out of FSRS as long as they are not
added to `_EXPERIENTIAL_TYPES` — the proposed "Unchanged (guard)" test is a one-assert test on that set.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/dynamics/ranking.py`
  lines: 16-25
  symbol: `_is_experiential`
  excerpt: |
    """Return whether dynamics may rank this candidate.
    Returns:
        ``True`` for episodic and brain candidates; user knowledge and skills are never ranked by dynamics.
    """
    return candidate.candidate_type in _EXPERIENTIAL_TYPES

- path: `packages/ai-parrot/src/parrot/memory/dynamics/ranking.py`
  lines: 73-126
  symbol: `rank_candidates`
  excerpt: |
    def rank_candidates(

- path: `packages/ai-parrot/src/parrot/memory/dynamics/models.py`
  lines: 196-212
  symbol: `MemoryRef`
  excerpt: |
    kind: str = Field(pattern="^(episode|brain)$")
    if self.kind == "episode" and self.content_version != "v1":

- path: `packages/ai-parrot/src/parrot/memory/unified/context.py`
  lines: 172-184
  symbol: `ContextAssembler.assemble_candidates`
  excerpt: |
    -(candidate.relevance
      if section == "user_knowledge" or candidate.ranking_score is None
      else candidate.ranking_score),

- path: `packages/ai-parrot/src/parrot/memory/unified/manager.py`
  lines: 260-266
  symbol: `UnifiedMemoryManager.commit_memory_exposure`
  excerpt: |
    Only versioned episodic references can be reviewed by this feature. User facts,
    skills, and the phase-one text-only brain service remain contextual data without
    dynamics attribution.

## Notes

`_EXPERIENTIAL_TYPES` definition line was not read (above line 16 of `ranking.py`); `MemoryRef` line range
is approximate (class starts near line 196).
