# TASK-5764: Resolve skills in ask, streaming and data-agent requests

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5762
**Assigned-to**: unassigned

## Context

Implements spec §3 M7, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Add duck-typed _skill_turn_for returning model question and routed context, with fail-open logging.
- Call once after tenant binding and before input guardrails in ask/ask_stream; keep canonical question unchanged.
- Wire PandasAgent.ask to use stripped model text and request-local cleanup even when prompt creation is never reached.
- Deliver routed context after the active-skill layer in the non-cacheable tail on all three entry points.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | The spec tail invariant requires memory_context delivery; existing stream user_context merging would put routing before priority 90. |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Prompt-finally clearing alone cannot cover errors before prompt creation; request bracketing enforces the one-turn invariant. |
| `packages/ai-parrot/tests/unit/test_skill_turn_wiring.py` | CREATE | Exercise real entry-point orchestration with stubbed IO and recording prompt/client seams, not source-text assertions. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
from typing import Tuple
from parrot.bots.base import BaseBot
from parrot.bots.data import PandasAgent
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.tenancy import current_active_skill, enter_active_skill_scope, exit_active_skill_scope
from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope
from pathlib import Path
import pytest
from parrot.skills.tenancy import current_active_skill
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/bots/base.py:1057 — BaseBot._on_pre_ask
async def _on_pre_ask(
    self,
    question: str,
    user_id: str | None = None,
    session_id: str | None = None,
    **kwargs,
) -> str:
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
# packages/ai-parrot/src/parrot/bots/data.py:1480 — PandasAgent.ask
async def ask(
    self,
    question: str,
    session_id: Optional[str] = None,
    user_id: Optional[str] = None,
    use_conversation_history: bool = True,
    memory: Optional[Any] = None,
    ctx: Optional[Any] = None,
    structured_output: Optional[Any] = None,
    output_mode: Any = None,
    format_kwargs: dict = None,
    return_structured: bool = True,
    use_tools: bool = True,
    **kwargs,
) -> AIMessage:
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
# packages/ai-parrot/src/parrot/bots/abstract.py:3321 — AbstractBot._run_input_pipeline
async def _run_input_pipeline(
    self,
    question: str,
    user_id: str,
    session_id: str,
    method: str,
    _trusted_source: bool = False,
) -> PipelineOutcome:
# packages/ai-parrot/src/parrot/skills/tenancy.py:139 — enter_active_skill_scope
def enter_active_skill_scope() -> ActiveSkillScope:
# packages/ai-parrot/src/parrot/skills/tenancy.py:149 — exit_active_skill_scope
def exit_active_skill_scope(token: ActiveSkillScope) -> None:
```

### Does NOT Exist

- _skill_turn_for is new; _resolve_skill_turn is supplied by TASK-5762 through getattr.
- ask_stream does not invoke _on_pre_ask; do not rely on that hook.
- PandasAgent.ask currently has neither a skill scope nor input guardrail pipeline; do not introduce a new guardrail pipeline here.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/data.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_skill_turn_wiring.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._on_pre_ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.create_system_prompt",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._run_input_pipeline",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#enter_active_skill_scope",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#exit_active_skill_scope"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Calls _resolve_skill_turn supplied by TASK-5762 and tests its real mixin wiring; owns bots/base.py and bots/data.py.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Add the duck-typed helper because bot core cannot import the skill mixin.
2. Wire individual entry points using method-specific anchors because generic question assignments also serve unrelated operations.
3. Use the actual non-cached tail API because stream/data user_context is an earlier prompt layer.
4. Bracket data skill state and test early failures because create_system_prompt cleanup is never reached on those paths.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    async def _on_pre_ask(` — occurrences: **1**; `packages/ai-parrot/src/parrot/bots/base.py` lines 1057.
- Anchor `                _tenant_token = _enter(tenant, ctx)` — occurrences: **2**; `packages/ai-parrot/src/parrot/bots/base.py` lines 1334, 2136.
- Anchor `                question=question,` — occurrences: **10**; `packages/ai-parrot/src/parrot/bots/base.py` lines 384, 745, 884, 1006, 1019, 1383, 1918, 1931, 2193, 2496.
- Anchor `            if episodic_context:` — occurrences: **1**; `packages/ai-parrot/src/parrot/bots/base.py` lines 1551.
- Anchor `            if memory_context:` — occurrences: **2**; `packages/ai-parrot/src/parrot/bots/base.py` lines 941, 2263.
- Apply only in the enclosing methods and surrounding contexts quoted below; do not globally replace repeated anchors.

```python
# MODIFY anchor:     async def _on_pre_ask(
# occurrences: 1; verified at packages/ai-parrot/src/parrot/bots/base.py:1057
# ADD next to _on_pre_ask, within BaseBot:
async def _skill_turn_for(self, question: str) -> Tuple[str, str]:
    """Return model-facing text and routing tail, failing open without a resolver."""
    resolver = getattr(self, "_resolve_skill_turn", None)
    if resolver is None:
        return question, ""
    try:
        turn = await resolver(question)
        return turn.question, turn.routed_context
    except Exception as exc:
        self.logger.debug("Skill resolution failed: %s", exc)
        return question, ""

# FILL IN: in BOTH ask and ask_stream, after the complete tenant-binding block:
# _enter = getattr(self, "_enter_skill_tenant", None)
# if _enter is not None:
#     _tenant_token = _enter(tenant, ctx)
# then call once (outside the if):
_skill_question, _routed_skill_context = await self._skill_turn_for(question)

# FILL IN: change only question= in the two _run_input_pipeline calls.
# Unique contexts (other question=question anchors MUST stay unchanged):
# _input_outcome = await self._run_input_pipeline(
#     question=question, user_id=user_id, session_id=session_id,
#     method="ask", _trusted_source=_trusted_source,
# )
# and the equivalent method="ask_stream" call.
# FILL IN: ask appends routing after the episodic memory_context merge.
# ask_stream currently folds ordinary memory into user_context; preserve that
# behavior but pass routing separately as create_system_prompt(memory_context=...).
# Do NOT fold the routing block into user_context (priority 40, before the skill).
# Never reassign canonical question or change invoke()/events/memory/retrieval.
```

**Why**: The spec tail invariant requires memory_context delivery; existing stream user_context merging would put routing before priority 90.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `            if episodic_context:` — occurrences: **1**; `packages/ai-parrot/src/parrot/bots/data.py` lines 1653.
- Anchor `                    "prompt": question,` — occurrences: **1**; `packages/ai-parrot/src/parrot/bots/data.py` lines 1715.
- Anchor `            a2ui_component = kwargs.pop("a2ui_component", None)` — occurrences: **1**; `packages/ai-parrot/src/parrot/bots/data.py` lines 1549.
- Anchor `            reset_memory_scope(_memory_scope_token)` — occurrences: **1**; `packages/ai-parrot/src/parrot/bots/data.py` lines 2460.

```python
# MODIFY anchor:             if episodic_context:
# occurrences: 1; verified at packages/ai-parrot/src/parrot/bots/data.py:1653
from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope

# FILL IN: bracket PandasAgent.ask's existing try/finally in an active-skill
# scope; preserve prior integration state and existing memory cleanup.
# Bind/restore the skill tenant using the existing duck-typed mixin hooks
# when available, before resolving; preserve the data-agent call signature.
# Start of its try, before a2ui_component is extracted:
_skill_question, _routed_skill_context = await self._skill_turn_for(question)
# Replace only the LLM payload's "prompt": question with _skill_question.
# Keep canonical question for memory/events and existing ordinary episodic context.
# FILL IN: pass routing via create_system_prompt(memory_context=...), not
# user_context, so it remains after the active layer and non-cacheable.
# Extend the existing finally around reset_memory_scope to restore skill scope
# and tenant binding even when an exception occurs before prompt creation.
```

**Why**: Prompt-finally clearing alone cannot cover errors before prompt creation; request bracketing enforces the one-turn invariant.

### `packages/ai-parrot/tests/unit/test_skill_turn_wiring.py` (CREATE)

```python
"""FEAT-910 focused regression tests."""
from pathlib import Path
import pytest
from parrot.bots.base import BaseBot
from parrot.bots.data import PandasAgent
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.tenancy import current_active_skill


@pytest.mark.asyncio
async def test_skill_turn_for_without_mixin(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_skill_turn_for_fails_open(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_request_paths_resolve_once_and_keep_canonical_question(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_data_agent_cleans_skill_after_early_failure(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError
```

**Why**: Exercise real entry-point orchestration with stubbed IO and recording prompt/client seams, not source-text assertions.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/bots/base.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/bots/data.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/unit/test_skill_turn_wiring.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] Plain bots and ordinary resolver exceptions return original text plus empty context; cancellation propagates.
- [ ] Exactly one resolution occurs per ask/ask_stream/data ask, after tenant selection and before applicable input pipeline.
- [ ] Canonical question remains unchanged for memory/events/retrieval; only model-facing input loses the trigger.
- [ ] Routing is after the active body and non-cacheable in all paths; no duplicate routing content in user_context.
- [ ] Guardrail block, early failure and normal completion restore request-local skill state; data-agent tenant selection remains isolated.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_skill_turn_wiring.py -q`

## Test Specification

- Helper no mixin and resolver raises: untouched fallback and debug logging.
- All three entry points: recording resolver/input pipeline/client show one call and transformed model input with original canonical storage.
- Streaming/data prompt capture: routing block is in the tail, after active body, and non-cacheable.
- Data early exception and base guardrail rejection: no leaked newly activated skill; preserve preset integration scope.


### Request-path clarification from verified code

The spec's high-level placement and one-message lifetime requirements govern the wiring.
Its stream/data skeleton suggests merging routing into `user_context`; verified code
renders that before the active layer. Instead pass routing through `memory_context`,
which AbstractBot appends as a non-cacheable segment after built layers. Keep existing
ordinary memory/episodic placement intact. Likewise, add data request scope cleanup:
the prompt's finally cannot clean up an exception that precedes the prompt call.


## Agent Instructions

1. Use `$sdd-start TASK-5764`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note


- Task: TASK-5764
- Feature: skill-token-limit-and-trigger-caching
- Implementation SHA: 3c36dad62f22394230e0322d5764ff111c6f9fee
- Closed at (UTC): 2026-11-30T22:32:52+00:00
- Fix commits: 3c36dad62f22394230e0322d5764ff111c6f9fee

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:23d70889cdd89d82c7ee7a44 (tenant bound outside try; fixed in 3c36dad62f) |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 589s · Tokens: n/a |
