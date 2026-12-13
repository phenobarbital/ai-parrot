# TASK-5763: Make the trailing active-skill layer cacheable by opt-in

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implements spec §3 M6, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Add keyword-only cacheable=False to the active-skill layer factory.
- Pass the agent skill_trigger_cacheable attribute when installing the permanent layer.
- Keep priority 90, REQUEST phase, condition, active-skill clearing and the default disabled behavior.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/prompt.py` | MODIFY | Cache eligibility changes independently of phase and ordering. |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | Duck-typed opt-in keeps ordinary bots compatible without importing the mixin. |
| `packages/ai-parrot/tests/unit/test_skill_active_request_local.py` | MODIFY | Test both the factory and the actual AbstractBot wiring, preserving existing concurrency/cleanup regressions. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
from parrot.bots.base import BaseBot
from parrot.bots.prompts import PromptLayer, RenderPhase
from parrot.skills.prompt import build_active_skill_layer
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/skills/prompt.py:153 — build_active_skill_layer
def build_active_skill_layer(priority: int = 90) -> PromptLayer:
# packages/ai-parrot/src/parrot/bots/abstract.py:4468 — AbstractBot.create_system_prompt
async def create_system_prompt(
    self,
    user_context: str = "",
    vector_context: str = "",
    kb_context: str = "",
    pageindex_context: str = "",
    metadata: Optional[Dict[str, Any]] = None,
    memory_context: Optional[str] = None,
    **kwargs,
) -> "Union[str, List]":
# packages/ai-parrot/src/parrot/bots/prompts/segments.py:19 — CacheableSegment
class CacheableSegment:
```

### Does NOT Exist

- The cacheable keyword is new.
- CacheableSegment has no boundary/merge flag; do not add one.
- No provider client-base changes or layer reordering belong here.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/skills/prompt.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/abstract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_skill_active_request_local.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/prompt.py#build_active_skill_layer",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.create_system_prompt",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/segments.py#CacheableSegment"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Independent: modifies prompt.py, AbstractBot prompt construction and its existing request-local prompt tests.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Add the factory keyword because eligibility must be explicit without moving the layer.
2. Pass the attribute at the permanent-layer installation point because factory changes alone do not enable caching.
3. Extend real prompt-builder tests because ordering and request cleanup are part of the compatibility contract.

### `packages/ai-parrot/src/parrot/skills/prompt.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `def build_active_skill_layer(priority: int = 90) -> PromptLayer:` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/prompt.py` lines 153.

```python
# MODIFY anchor: def build_active_skill_layer(priority: int = 90) -> PromptLayer:
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/prompt.py:153
# REPLACE only the active-skill factory signature, docstring and flag:
def build_active_skill_layer(priority: int = 90, *, cacheable: bool = False) -> PromptLayer:
    """Build the trailing conditional skill-body layer with explicit cache eligibility."""
    return PromptLayer(
        name="skill_active", priority=priority, template="$active_skill_body",
        phase=RenderPhase.REQUEST,
        condition=lambda ctx: bool(ctx.get("active_skill_body")),
        cacheable=cacheable,
    )
```

**Why**: Cache eligibility changes independently of phase and ordering.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `                self._prompt_builder.add(build_active_skill_layer())` — occurrences: **1**; `packages/ai-parrot/src/parrot/bots/abstract.py` lines 4501.

```python
# MODIFY anchor:                 self._prompt_builder.add(build_active_skill_layer())
# occurrences: 1; verified at packages/ai-parrot/src/parrot/bots/abstract.py:4501
# REPLACE the existing add call inside create_system_prompt:
self._prompt_builder.add(
    build_active_skill_layer(cacheable=bool(getattr(self, "skill_trigger_cacheable", False)))
)
# FILL IN: retain surrounding missing-layer guard, condition and finally cleanup.
```

**Why**: Duck-typed opt-in keeps ordinary bots compatible without importing the mixin.

### `packages/ai-parrot/tests/unit/test_skill_active_request_local.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `def make_prompt_bot() -> BaseBot:` — occurrences: **1**; `packages/ai-parrot/tests/unit/test_skill_active_request_local.py` lines 38.

```python
# MODIFY anchor: def make_prompt_bot() -> BaseBot:
# occurrences: 1; verified at packages/ai-parrot/tests/unit/test_skill_active_request_local.py:38
from parrot.skills.prompt import build_active_skill_layer

def test_layer_cacheable_flag() -> None:
    """Eligibility is opt-in without changing position or request phase."""
    default = build_active_skill_layer()
    enabled = build_active_skill_layer(cacheable=True)
    assert default.cacheable is False
    assert enabled.cacheable is True
    assert enabled.priority == 90
    assert enabled.phase is RenderPhase.REQUEST
# FILL IN: extend make_prompt_bot-based tests for true/false/absent agent
# attribute, no active body, prompt_caching on/off and permanent-layer reuse.
# Check the final skill segment is cacheable only in the opt-in configuration.
```

**Why**: Test both the factory and the actual AbstractBot wiring, preserving existing concurrency/cleanup regressions.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/skills/prompt.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/bots/abstract.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/unit/test_skill_active_request_local.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] Default is not cacheable; True produces cacheable segments when prompt caching is enabled.
- [ ] Layer remains priority 90, REQUEST and conditional; absent active skill renders no body.
- [ ] Plain bot without skill_trigger_cacheable works; existing request-local clearing and permanent layer behavior survive.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_skill_active_request_local.py -q`

## Test Specification

- test_layer_cacheable_flag: defaults and explicit flag with unchanged priority and phase.
- Prompt construction: both flags, missing attribute, empty active skill, repeated requests and caching-disabled string result.



## Agent Instructions

1. Use `$sdd-start TASK-5763`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note

Closed with `scripts/sdd/close_task.sh`, not `task finalize`: the finalizer only accepts the task at HEAD.

- Implementation merge: c466b2e07e. Fix commits: none.
- Validation: merge tier (wave 1) exit 0.
- Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 214s · Tokens: n/a
