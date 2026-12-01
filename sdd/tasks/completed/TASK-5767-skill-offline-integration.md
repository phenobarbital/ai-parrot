# TASK-5767: Exercise real skill requests with offline provider stubs

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5764, TASK-5763, TASK-5766
**Assigned-to**: unassigned

## Context

Implements spec §3 M9 — offline integration, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Extend the existing probe suite with real BasicAgent ask/ask_stream execution and captured client prompts.
- Use deterministic injected embeddings, local temp trees and stub LLM clients; no provider credentials or model downloads.
- Cover trigger lifetime, no-pipeline behavior, canonical memory, routing budgets, tenant isolation and cache eligibility.
- Preserve the factory checks and use file-local fixtures so no shared conftest changes are needed.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/integration/test_skill_on_demand.py` | MODIFY | A real agent path catches dead hooks and missing middleware that MagicMock-only tests cannot detect. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
import numpy as np
import pytest
from pathlib import Path
from parrot.models.responses import AIMessage
from parrot.models.basic import CompletionUsage
from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/bots/base.py:1247 — BaseBot.ask
async def ask(
    self,
    question: str,
    session_id: Optional[str] = None,
    user_id: Optional[str] = None,
    search_type: str = "similarity",
    search_kwargs: dict = None,
    metric_type: Optional[str] = None,
    use_vector_context: bool = True,
    use_conversation_history: bool = True,
    return_sources: bool = True,
    memory: Optional[Callable] = None,
    ensemble_config: dict = None,
    ctx: Optional[RequestContext] = None,
    permission_context: Optional[Any] = None,
    a2ui_surface_state: Optional[Any] = None,
    structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None,
    system_prompt: Optional[str] = None,
    output_mode: OutputMode = OutputMode.DEFAULT,
    format_kwargs: dict = None,
    use_tools: bool = True,
    trace_context=None,
    tenant: Optional[str] = None,
    **kwargs,
) -> AIMessage:
# packages/ai-parrot/src/parrot/bots/base.py:2082 — BaseBot.ask_stream
async def ask_stream(
    self,
    question: str,
    session_id: Optional[str] = None,
    user_id: Optional[str] = None,
    search_type: str = "similarity",
    search_kwargs: dict = None,
    metric_type: Optional[str] = None,
    use_vector_context: bool = True,
    use_conversation_history: bool = True,
    return_sources: bool = True,
    memory: Optional[Callable] = None,
    ensemble_config: dict = None,
    ctx: Optional[RequestContext] = None,
    permission_context: Optional[Any] = None,
    structured_output: Optional[Union[Type[BaseModel], StructuredOutputConfig]] = None,
    output_mode: OutputMode = OutputMode.DEFAULT,
    system_prompt: Optional[str] = None,
    use_tools: bool = True,
    trace_context=None,
    tenant: Optional[str] = None,
    **kwargs,
) -> AsyncIterator[Union[str, AIMessage]]:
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
# packages/ai-parrot/src/parrot/skills/tenancy.py:139 — enter_active_skill_scope
def enter_active_skill_scope() -> ActiveSkillScope:
# packages/ai-parrot/src/parrot/skills/tenancy.py:149 — exit_active_skill_scope
def exit_active_skill_scope(token: ActiveSkillScope) -> None:
# packages/ai-parrot/src/parrot/models/responses.py:94 — AIMessage
class AIMessage(BaseModel):
# packages/ai-parrot/src/parrot/models/basic.py:48 — CompletionUsage
class CompletionUsage(BaseModel):
```

### Does NOT Exist

- The probe module and _load_probe_module helper are created by TASK-5766; re-read them after that dependency lands.
- There is no shared probe fixture in conftest; keep these fixtures in the declared test file.
- No direct provider SDK calls, provider keys or downloaded sentence-transformer models are needed offline.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/integration/test_skill_on_demand.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.create_system_prompt",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#enter_active_skill_scope",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#exit_active_skill_scope",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#AIMessage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#CompletionUsage"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Consumes request-path wiring from TASK-5764, active-layer eligibility from TASK-5763 and probe agent/initial test file from TASK-5766; serializes the shared test_skill_on_demand.py writer.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Reuse the tracked probe because hand-assembled prompt tests cannot prove the public agent path.
2. Stub only external IO/model seams because replacing resolution would mask the feature behavior.
3. Capture canonical and model-facing values separately because trigger removal must not rewrite conversation history.
4. Exercise tenant and consecutive-request isolation because request-local state leaks are consequential.

### `packages/ai-parrot/tests/integration/test_skill_on_demand.py` (MODIFY)

This file is created by TASK-5766. Its anchor is dependency-produced, not present at planning HEAD.
Expected occurrence count: 1 for the named function. Re-read and run `grep -F -c` after that dependency lands;
refresh the blueprint before editing if its planned anchor differs.

```python
import numpy as np
from parrot.models.responses import AIMessage
from parrot.models.basic import CompletionUsage
from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope

# AFTER _load_probe_module() created by TASK-5766 (expected single definition).
# FILL IN: define deterministic recording embedder and a file-local async probe
# fixture using _load_probe_module().build_probe_agent(tmp_path, ...).
# Stub external resources before configure/_configure_skill_registry; retain
# real agent request orchestration, real mixin, parser, resolver and prompt builder.
# Stub client ask/ask_stream records final system/user inputs and returns valid
# AIMessage/stream objects using verified response types.
# FILL IN: implement every named integration case in this task's test matrix.
# Bracket active scopes, restore monkeypatches and await agent/resource cleanup.
# Test defaults independently: one opts out, one enables routing with stub model.
# Capture emitted prompts/memory; do not rebuild the skill layer by hand.
```

**Why**: A real agent path catches dead hooks and missing middleware that MagicMock-only tests cannot detect.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/integration/test_skill_on_demand.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] All twelve offline integration behaviors in spec section 4 are exercised through the configured real probe.
- [ ] No prompt pipeline is required; streaming works; a next request is clean and a mid-sentence trigger does nothing.
- [ ] Stored canonical question retains /resumen while the model sees stripped text.
- [ ] Routing off makes zero per-request embedding calls; routing on includes full related bodies only within budget and correct tenant view.
- [ ] Cache flag marks the last system layer, with any routed content following as non-cacheable tail.
- [ ] Suite runs without network, provider credentials or writes outside temporary agent roots.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/integration/test_skill_on_demand.py -q`

## Test Specification

- test_plain_question_has_index_only; test_trigger_without_pipeline; test_next_request_clean; test_mid_sentence_trigger_ignored.
- test_ask_stream_honours_trigger; test_load_report_lists_over_limit_skill; test_agent_limit_override.
- test_routing_off_by_default; test_routing_injects_full_body; test_routing_respects_tenant_view.
- test_trigger_cacheable_segment; test_canonical_question_untouched.
- Include double-trigger, preset integration skill and use_tools=False variants where applicable.



## Agent Instructions

1. Use `$sdd-start TASK-5767`; implementation belongs in the feature worktree, never on dev.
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

- Implementation merge: 0ad4683752. Fix commits: none.
- Validation: merge tier (wave 5), 62 passed.
- Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 3 (two on gpt-5.6-terra failed task validation) · Duration: 1059s total · Tokens: n/a
