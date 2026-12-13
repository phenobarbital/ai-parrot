# TASK-5761: Resolve request triggers and share middleware detection

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5760
**Assigned-to**: unassigned

## Context

Implements spec §3 M4, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Extract pure trigger detection with the current exact listing/whitespace/unknown-trigger semantics.
- Add SkillTurn and SkillTurnResolver; preserve integration-preset active skills and route only non-listing turns.
- Make middleware reuse detection and no-op if a request already has an active skill.
- Keep legacy bot._active_skill assignment and isolate ContextVar state in middleware tests.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/resolver.py` | CREATE | Keep trigger matching pure and active state request-local; routing consumes the already-resolved question. |
| `packages/ai-parrot/src/parrot/skills/middleware.py` | MODIFY | The no-op prevents a second slash in the stripped text from activating another skill. |
| `packages/ai-parrot/tests/skills/test_turn_resolver.py` | CREATE | Add per-test scope restoration and recording routers rather than sharing active state across tests. |
| `packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py` | MODIFY | The middleware now deliberately honors pre-existing state, so tests must explicitly own their active-skill scope. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
from __future__ import annotations
import logging
from dataclasses import dataclass
from collections.abc import Iterator
from typing import Any, Callable, Dict, Optional
from pydantic import BaseModel
from parrot.skills.models import SkillDefinition
from parrot.skills.routing import RoutedSkill, SkillRouter, render_routed_skills  # TASK-5760
from typing import Any, Callable, Optional
from .models import SkillDefinition
from .routing import RoutedSkill, SkillRouter, render_routed_skills
from .tenancy import current_active_skill, set_active_skill
from .resolver import detect_trigger
from .tenancy import current_active_skill
from pathlib import Path
import pytest
from parrot.skills.resolver import SkillTurnResolver, detect_trigger
from parrot.skills.tenancy import current_active_skill, set_active_skill
from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope, set_active_skill
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/skills/middleware.py:21 — create_skill_trigger_middleware
def create_skill_trigger_middleware(
    registry: SkillFileRegistry,
    bot: "AbstractBot",
    priority: int = -10,
    *,
    view_provider: Optional[Callable[[], Any]] = None,
) -> PromptMiddleware:
# packages/ai-parrot/src/parrot/skills/tenancy.py:115 — current_active_skill
def current_active_skill() -> Optional[SkillDefinition]:
# packages/ai-parrot/src/parrot/skills/tenancy.py:125 — set_active_skill
def set_active_skill(skill: Optional[SkillDefinition]) -> None:
# packages/ai-parrot/src/parrot/skills/tenancy.py:139 — enter_active_skill_scope
def enter_active_skill_scope() -> ActiveSkillScope:
# packages/ai-parrot/src/parrot/skills/tenancy.py:149 — exit_active_skill_scope
def exit_active_skill_scope(token: ActiveSkillScope) -> None:
# packages/ai-parrot/src/parrot/skills/tenancy.py:279 — SkillView.get
def get(self, trigger: str) -> Optional[SkillDefinition]:
# packages/ai-parrot/src/parrot/skills/tenancy.py:287 — SkillView.list_skills
def list_skills(self) -> List[SkillDefinition]:
```

### Does NOT Exist

- resolver.py and detect_trigger are new; routing symbols are supplied by TASK-5760.
- There is no session-sticky skill activation or alternate trigger-key parser.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/skills/resolver.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/skills/middleware.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/skills/test_turn_resolver.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/middleware.py#create_skill_trigger_middleware",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#current_active_skill",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#set_active_skill",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#enter_active_skill_scope",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#exit_active_skill_scope",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#SkillView.get",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#SkillView.list_skills"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Imports SkillRouter, RoutedSkill and render_routed_skills from TASK-5760 (skills/routing.py).

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Port detection without changing matching rules because transports already depend on the listing behavior.
2. Compose resolver and router because exclusion must use the single chosen active skill.
3. Delegate middleware detection and add isolated tests because the ordinary bot now resolves before its pipeline.

### `packages/ai-parrot/src/parrot/skills/resolver.py` (CREATE)

```python
"""One request-local decision for explicit triggers and optional routing."""
from __future__ import annotations
import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional
from pydantic import BaseModel
from .models import SkillDefinition
from .routing import RoutedSkill, SkillRouter, render_routed_skills
from .tenancy import current_active_skill, set_active_skill

@dataclass(frozen=True)
class TriggerMatch:
    """Detected skill plus the question sent to the model."""
    skill: Optional[SkillDefinition]
    question: str

def detect_trigger(query: str, view: Any) -> TriggerMatch:
    """Detect only a leading slash; preserve reserved listing behavior."""
    # FILL IN: port middleware semantics exactly, including empty input,
    # missing view, trigger-only, unknown trigger and empty listing.
    raise NotImplementedError

class SkillTurn(BaseModel):
    """Resolved model-facing question and separately rendered routing tail."""
    question: str
    triggered: str | None
    routed: list[RoutedSkill]
    routed_context: str

class SkillTurnResolver:
    """Preserve preset skills, detect once and optionally route remaining text."""
    def __init__(self, *, view_provider: Callable[[], Any],
                 router: Optional[SkillRouter] = None,
                 logger: Optional[logging.Logger] = None) -> None:
        self._view_provider = view_provider
        self._router = router
        self.logger = logger or logging.getLogger(__name__)

    async def resolve(self, question: str) -> SkillTurn:
        """Resolve one turn without mutating its canonical input."""
        # FILL IN: preset active skill wins; otherwise detect via the current view.
        # Set active on a hit. Skip routing reserved /skills and /help turns.
        # Route stripped text with exclude={active.name} when an active skill exists.
        # None view => unchanged question; render [] as an empty context string.
        raise NotImplementedError
```

**Why**: Keep trigger matching pure and active state request-local; routing consumes the already-resolved question.

### `packages/ai-parrot/src/parrot/skills/middleware.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    async def transform(query: str, context: Dict[str, Any]) -> str:` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/middleware.py` lines 55.

```python
# MODIFY anchor:     async def transform(query: str, context: Dict[str, Any]) -> str:
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/middleware.py:55
from .resolver import detect_trigger
from .tenancy import current_active_skill

# REPLACE the factory-local transform; keep _reg() and factory signature:
async def transform(query: str, context: Dict[str, Any]) -> str:
    """Apply one trigger unless the resolver/integration already chose a skill."""
    if current_active_skill() is not None:
        return query
    match = detect_trigger(query, _reg())
    if match.skill is not None:
        set_active_skill(match.skill)
        bot._active_skill = match.skill
    return match.question
```

**Why**: The no-op prevents a second slash in the stripped text from activating another skill.

### `packages/ai-parrot/tests/skills/test_turn_resolver.py` (CREATE)

```python
"""FEAT-910 focused regression tests."""
from pathlib import Path
import pytest
from parrot.skills.resolver import SkillTurnResolver, detect_trigger
from parrot.skills.tenancy import current_active_skill, set_active_skill


def test_detect_trigger_matches_middleware(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_resolver_sets_active_skill_and_strips(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_resolver_respects_preset_active_skill(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError
```

**Why**: Add per-test scope restoration and recording routers rather than sharing active state across tests.

### `packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `class TestSkillTriggerMiddleware:` — occurrences: **1**; `packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py` lines 48.

```python
# MODIFY anchor: class TestSkillTriggerMiddleware:
# occurrences: 1; verified at packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py:48
from collections.abc import Iterator
from parrot.skills.tenancy import enter_active_skill_scope, exit_active_skill_scope, set_active_skill

@pytest.fixture(autouse=True)
def isolated_active_skill() -> Iterator[None]:
    """Reset each test's active state and restore its caller's scope."""
    token = enter_active_skill_scope()
    set_active_skill(None)
    try:
        yield
    finally:
        exit_active_skill_scope(token)
# FILL IN: add test_middleware_noop_when_skill_active using
# '/resumen /factura x'; activate resumen first, apply the middleware to
# remaining text and assert factura is not activated. Preserve listing tests.
```

**Why**: The middleware now deliberately honors pre-existing state, so tests must explicitly own their active-skill scope.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/skills/resolver.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/skills/middleware.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/skills/test_turn_resolver.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] Trigger-only, leading whitespace, mid-sentence slash, unknown slash, /skills and /help retain the existing middleware semantics.
- [ ] The resolver sets one active skill and strips only model-facing text; the triggered name is excluded from routing.
- [ ] Preset integration skills are preserved without re-detection; reserved listings do not call the router.
- [ ] A missing view returns an untouched question; repeated middleware application cannot activate a second skill.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_turn_resolver.py packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py -q`

## Test Specification

- test_detect_trigger_matches_middleware: table of all reserved, whitespace, empty and unknown cases.
- test_resolver_sets_active_skill_and_strips: inspect active ContextVar and router arguments/rendering.
- test_resolver_respects_preset_active_skill: preserve integration state even when query names another trigger.
- test_middleware_noop_when_skill_active: one trigger in a double-trigger query, including legacy bot attribute.



## Agent Instructions

1. Use `$sdd-start TASK-5761`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note


- Task: TASK-5761
- Feature: skill-token-limit-and-trigger-caching
- Implementation SHA: 2f4022ce361d2dfea4402e737d18352b5b7a80da
- Closed at (UTC): 2026-11-30T22:05:31+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deferred | issue:fc9f5f908842 (low) |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 521s · Tokens: n/a |
