# TASK-5765: Merge Anthropic cache blocks and mark the trailing four

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implements spec §3 M8, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Merge adjacent cacheable segments into runs while retaining non-cacheable segments individually.
- Split the final cacheable segment into its own block when its run has multiple segments.
- Mark only the last four eligible blocks; preserve exact joined text/order and emit one debug message on overflow.
- Replace obsolete first-four/unmerged expectations without deleting equivalent regression coverage.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | Merging saves marker capacity while reserving a boundary for the triggered body; no provider base changes are needed. |
| `packages/ai-parrot/tests/test_prompt_caching_claude.py` | MODIFY | Alternating runs test the four-marker limit after merging; a contiguous sequence no longer exercises overflow. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
from parrot.bots.prompts.segments import CacheableSegment
from parrot.clients.anthropic import AnthropicClient
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:397 — AnthropicClient._segments_to_anthropic_blocks
def _segments_to_anthropic_blocks(self, segments: list) -> list:
# packages/ai-parrot/src/parrot/bots/prompts/segments.py:19 — CacheableSegment
class CacheableSegment:
```

### Does NOT Exist

- CacheableSegment has only text/cacheable/ttl_hint; no merge or boundary flag.
- No Gemini client change or reusable CachedContent cache is part of this task.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/test_prompt_caching_claude.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient._segments_to_anthropic_blocks",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/segments.py#CacheableSegment"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Independent: owns Anthropic client translator and test_prompt_caching_claude.py; depends only on existing CacheableSegment.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Build ordered merged blocks before assigning markers because eligibility count changes during merging.
2. Separate the last eligible segment because the active-skill body needs its own cache boundary.
3. Rewrite obsolete regression expectations and test alternating runs because consecutive segments now merge.

### `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    def _segments_to_anthropic_blocks(self, segments: list) -> list:` — occurrences: **1**; `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` lines 397.

```python
# MODIFY anchor:     def _segments_to_anthropic_blocks(self, segments: list) -> list:
# occurrences: 1; verified at packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:397
# REPLACE the method body; keep its public signature:
def _segments_to_anthropic_blocks(self, segments: list) -> list:
    """Merge eligible runs and mark the last four cacheable system blocks."""
    # FILL IN: find last cacheable segment index; construct ordered blocks
    # with internal eligibility flags. Join each run using "\n\n".
    # Split the final eligible segment from a multi-segment final run.
    # Mark the final four eligible blocks with {"type": "ephemeral"}.
    # Remove internal flags before returning provider payloads. If more than
    # four blocks were eligible, emit one debug line, not one per dropped marker.
    # Empty input -> []; keep empty texts, non-cacheable boundaries and order.
    raise NotImplementedError
```

**Why**: Merging saves marker capacity while reserving a boundary for the triggered body; no provider base changes are needed.

### `packages/ai-parrot/tests/test_prompt_caching_claude.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    def test_max_4_cache_control_blocks(self):` — occurrences: **1**; `packages/ai-parrot/tests/test_prompt_caching_claude.py` lines 45.
- Anchor `    def test_max_4_cache_control_exactly_4(self):` — occurrences: **1**; `packages/ai-parrot/tests/test_prompt_caching_claude.py` lines 54.

```python
# MODIFY anchor:     def test_max_4_cache_control_blocks(self):
# occurrences: 1; verified at packages/ai-parrot/tests/test_prompt_caching_claude.py:45
# IN TestAnthropicCacheTranslator, update both old contiguous-run expectations.
# FILL IN: six adjacent eligible segments -> merged prefix plus standalone last
# segment, not six blocks. Use alternating eligible/noneligible segments when
# asserting exactly four markers. Add these explicit regression methods:
def test_blocks_merge_adjacent_cacheable(self) -> None:
    """Runs merge while the final eligible segment remains distinct."""
    # FILL IN: assert block boundaries and joined-text equality.
    raise NotImplementedError

def test_markers_on_last_four_blocks(self) -> None:
    """Overflow favors trailing eligible blocks and logs once."""
    # FILL IN: >4 separated runs, last-four indices and one debug message.
    raise NotImplementedError

def test_skill_agent_layout_gets_marker_on_skill_body(self) -> None:
    """Measured skill-agent layout retains a marker on the triggered body."""
    # FILL IN: reproduce spec priority layout plus non-cacheable routing tail.
    raise NotImplementedError
```

**Why**: Alternating runs test the four-marker limit after merging; a contiguous sequence no longer exercises overflow.

### FILL IN checklist

- [ ] `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/test_prompt_caching_claude.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] Joining emitted texts with two newlines equals joining original segment texts exactly.
- [ ] Non-cacheable boundaries stay ordered and unmarked; final eligible segment is separate.
- [ ] At most four markers, specifically on the final four eligible merged blocks; one overflow debug message.
- [ ] The measured skill-agent layout marks the active skill body and leaves routing tail unmarked.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/test_prompt_caching_claude.py -q`

## Test Specification

- Adjacent runs, separated runs, all dynamic, empty input, empty texts and singleton final runs.
- Overflow positions and one debug message; exact joined-text equality across every arrangement.
- Actual measured layer sequence with triggered skill and optional routing tail.



## Agent Instructions

1. Use `$sdd-start TASK-5765`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note


- Task: TASK-5765
- Feature: skill-token-limit-and-trigger-caching
- Implementation SHA: 1bbef7cfef53d891a49583b09917b9991615fc79
- Closed at (UTC): 2026-11-30T21:50:39+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 414s · Tokens: 221594 total |
| validation | merge tier: 106 passed |
