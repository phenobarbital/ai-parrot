# TASK-5762: Wire agent limits, load reports and tenant-aware routing

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5759, TASK-5761
**Assigned-to**: unassigned

## Context

Implements spec §3 M5, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Add opt-in attributes, effective cap resolution, current-view load reports, lazy resolver and routing index lifecycle.
- Pass one agent cap to all global/tenant/temporary registries, explicit loaders and learned-skill parsing.
- Configure the shared embedding model, rebuild indexes after configuration/reload/hot-add, and disable routing with one warning on embedding failures.
- Export the new model, router and resolver public interfaces; keep existing middleware registration and request-local tenancy.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | Rebuild from composed views to preserve tenant shadowing/global_only rules and avoid cross-tenant routing. |
| `packages/ai-parrot/src/parrot/skills/__init__.py` | MODIFY | Public imports must expose the same types used by the configured mixin without moving canonical packages. |
| `packages/ai-parrot/tests/skills/test_load_report.py` | MODIFY | Agent reports must compose the collectors rather than snapshot stale global state. |
| `packages/ai-parrot/tests/skills/test_routing.py` | MODIFY | Exercise real view selection and lifecycle refresh independently from the LLM request path. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
from typing import Any, Optional
from parrot.skills.models import SkillLoadReport, SkillLoadReject, SkillTokenLimitError  # TASK-5758
from parrot.skills.parsers import resolve_skill_max_tokens  # TASK-5758
from parrot.skills.resolver import SkillTurn, SkillTurnResolver, detect_trigger  # TASK-5761
from parrot.skills.routing import SkillRouter, SkillRoutingIndex, RoutedSkill  # TASK-5760
from .models import SkillLoadReport
from .parsers import resolve_skill_max_tokens
from .resolver import SkillTurn, SkillTurnResolver
from .routing import SkillRouter, SkillRoutingIndex
from .models import SkillLoadReport, SkillLoadReject, SkillTokenLimitError
from .resolver import SkillTurn, SkillTurnResolver, detect_trigger
from .routing import SkillRouter, SkillRoutingIndex, RoutedSkill
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/skills/mixin.py:165 — SkillRegistryMixin.current_skill_view
def current_skill_view(self, tenant: Optional[str] = None) -> Optional[SkillView]:
# packages/ai-parrot/src/parrot/skills/mixin.py:135 — SkillRegistryMixin._resolve_tenant
def _resolve_tenant(self, explicit: Optional[str] = None, ctx: Optional["RequestContext"] = None) -> Optional[str]:
# packages/ai-parrot/src/parrot/skills/mixin.py:313 — SkillRegistryMixin._configure_skill_registry
async def _configure_skill_registry(self) -> None:
# packages/ai-parrot/src/parrot/skills/mixin.py:384 — SkillRegistryMixin._configure_skill_file_registry
async def _configure_skill_file_registry(self) -> None:
# packages/ai-parrot/src/parrot/skills/mixin.py:277 — SkillRegistryMixin._after_tenant_reload
async def _after_tenant_reload(self, reports: Dict[str, TenantTreeReport]) -> None:
# packages/ai-parrot/src/parrot/skills/mixin.py:377 — SkillRegistryMixin._current_store_registry
def _current_store_registry(self, tenant: Optional[str] = None) -> Optional[SkillRegistry]:
# packages/ai-parrot/src/parrot/skills/mixin.py:590 — SkillRegistryMixin.save_learned_skill
async def save_learned_skill(
    self,
    name: str,
    content: str,
    description: str,
    triggers: List[str],
    category: str = "general",
) -> Optional[SkillDefinition]:
# packages/ai-parrot/src/parrot/skills/tenancy.py:167 — SkillView
class SkillView:
```

### Does NOT Exist

- All five new attributes and new report/resolver/index helpers are absent before this task.
- The new parser/report/router APIs are dependency-produced, not verified existing symbols.
- No caller of get_skill_context or SkillRegistryHooks.pre_ask_hook is added.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/skills/mixin.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/skills/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/skills/test_load_report.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/skills/test_routing.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin.current_skill_view",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_tenant",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_registry",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_file_registry",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._after_tenant_reload",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._current_store_registry",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin.save_learned_skill",
    "sym:packages/ai-parrot/src/parrot/skills/tenancy.py#SkillView"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Needs registry max_tokens/rejects/record_rejects from TASK-5759 and SkillTurnResolver from TASK-5761; transitive dependencies supply models/router. Extends test_load_report.py after TASK-5759 and test_routing.py after TASK-5760.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Thread the cap and report collectors first because every later view/index depends on the admitted skill set.
2. Build replacement indexes after view recomposition because raw registries do not encode tenant precedence.
3. Construct request-time providers because a single cached resolver serves multiple tenants.
4. Refresh after reload/hot-add and test failures because a stale index can expose removed or rejected content.

### `packages/ai-parrot/src/parrot/skills/mixin.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    skill_registry_inject_context: bool = True` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 79.
- Anchor `            reg = SkillFileRegistry(skills_dir=skills_dir, learned_dir=skills_dir / ".learned-disabled")` — occurrences: **2**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 225, 261.
- Anchor `        await self._skill_registry.configure()` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 337.
- Anchor `            self._skill_file_registry = SkillFileRegistry(` — occurrences: **2**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 415, 456.
- Anchor `            loader = SkillsDirectoryLoader(` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 464.
- Anchor `    def _recompose_skill_views(self) -> None:` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 582.
- Anchor `            skill = parse_skill_file(file_path)` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 652.
- Anchor `    async def get_skill_context(` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 693.
- Apply only in the enclosing methods and surrounding contexts quoted below; do not globally replace repeated anchors.

```python
# MODIFY anchor:     skill_registry_inject_context: bool = True
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/mixin.py:79
from .models import SkillLoadReport
from .parsers import resolve_skill_max_tokens
from .resolver import SkillTurn, SkillTurnResolver
from .routing import SkillRouter, SkillRoutingIndex

# IN SkillRegistryMixin:
skill_max_tokens: Optional[int] = None
skill_trigger_cacheable: bool = False
skill_registry_inject_context: bool = False
skill_routing_threshold: float = 0.45
skill_embedding_model: Optional[Any] = None

def _effective_skill_max_tokens(self) -> int:
    """Resolve the agent override and deployment default."""
    return resolve_skill_max_tokens(self.skill_max_tokens)

def skill_load_report(self, tenant: Optional[str] = None) -> SkillLoadReport:
    """Report current-view names, global rejects and selected-tenant rejects."""
    # FILL IN: same tenant resolution as current_skill_view; defensive lists.
    raise NotImplementedError

async def _rebuild_skill_routing_indexes(self) -> None:
    """Rebuild each composed view atomically, or disable routing on failure."""
    # FILL IN: no-op while opt-out; use global registry embed_text; build from
    # view.list_skills(), never the raw tenant tree; clear stale indexes on error.
    # Use __dict__.get for hosts that skipped mixin __init__; one warning.
    raise NotImplementedError

async def _resolve_skill_turn(self, question: str) -> SkillTurn:
    """Lazily resolve through request-time view and store providers."""
    # FILL IN: lazy resolver with current_skill_view; opt-in router only with
    # a usable model/index. Threshold/count/token budget from class attributes.
    # index_provider resolves the current view each call; registry_provider is
    # self._current_store_registry. Invalidate cached wiring on lifecycle rebuild.
    raise NotImplementedError

# FILL IN: disambiguate both tenant registry anchors using their enclosing
# methods _load_tenant_skill_trees and reload_tenant_skills; both receive the cap.
# Distinct surrounding context for the two global constructors:
# self._skill_file_registry = SkillFileRegistry(
#     skills_dir=skills_dir,
#     learned_dir=learned_dir,
# and:
# self._skill_file_registry = SkillFileRegistry(
#     skills_dir=_tmp,
#     learned_dir=_tmp / "learned",
# FILL IN: loader receives same cap; learned parser receives max_tokens.
# configure(embedding_model=self.skill_embedding_model) runs before index build.
# Await index rebuild at END of file-registry configure, _after_tenant_reload,
# and successful save_learned_skill after recomposition. Keep pipeline block.
# Hot-add parse rejection must update report with one structured warning.
```

**Why**: Rebuild from composed views to preserve tenant shadowing/global_only rules and avoid cross-tenant routing.

### `packages/ai-parrot/src/parrot/skills/__init__.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    SkillRegistryHooks,` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/__init__.py` lines 77.

```python
# MODIFY anchor:     SkillRegistryHooks,
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/__init__.py:77
# AFTER the existing mixin import group, add the new public imports:
from .models import SkillLoadReport, SkillLoadReject, SkillTokenLimitError
from .resolver import SkillTurn, SkillTurnResolver, detect_trigger
from .routing import SkillRouter, SkillRoutingIndex, RoutedSkill
# FILL IN: append these nine exact names to __all__; preserve old exports.
```

**Why**: Public imports must expose the same types used by the configured mixin without moving canonical packages.

### `packages/ai-parrot/tests/skills/test_load_report.py` (MODIFY)

This file is created by TASK-5759. Its anchor is dependency-produced, not present at planning HEAD.
Expected occurrence count: 1 for the named function. Re-read and run `grep -F -c` after that dependency lands;
refresh the blueprint before editing if its planned anchor differs.

```python
# AFTER the tests created by TASK-5759; dependency-produced anchor:
# async def test_registry_and_loader_expose_rejects(tmp_path: Path) -> None:
# FILL IN: add mixin report tests with per-agent overrides, tenant selection,
# unknown-tenant fallback, learned hot-add and tenant reload. Use real temporary
# registries/views; stub only embedding and external services. Assert one warning
# for rejected learned bodies and no duplicated loader warnings.
```

**Why**: Agent reports must compose the collectors rather than snapshot stale global state.

### `packages/ai-parrot/tests/skills/test_routing.py` (MODIFY)

This file is created by TASK-5760. Its anchor is dependency-produced, not present at planning HEAD.
Expected occurrence count: 1 for the named function. Re-read and run `grep -F -c` after that dependency lands;
refresh the blueprint before editing if its planned anchor differs.

```python
# AFTER tests created by TASK-5760; dependency-produced anchor:
# async def test_router_fails_open(tmp_path: Path) -> None:
# FILL IN: add mixin lifecycle cases: opt-out makes zero embedding calls;
# tenant A/B and unknown-tenant fallback; global_only shadow restrictions;
# reload removal and learned hot-add replace the correct view index; embedding
# failure clears stale routing with one warning while explicit triggers work.
# Include a host bypassing mixin __init__ and verify public package exports.
```

**Why**: Exercise real view selection and lifecycle refresh independently from the LLM request path.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/skills/mixin.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/skills/__init__.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/skills/test_load_report.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/skills/test_routing.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] All five registry/loader construction sites and learned parsing share the effective agent cap.
- [ ] Reports reflect the selected view and latest rejects after configure, hot-add and tenant reload.
- [ ] Routing defaults off; no request embedding occurs while disabled; failure preserves explicit triggers and emits one warning.
- [ ] Tenant index/store callbacks resolve per request; unknown tenants fall back globally; no stale or cross-tenant bodies are injected.
- [ ] New public exports import correctly; hosts bypassing mixin __init__ remain supported.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_load_report.py packages/ai-parrot/tests/skills/test_routing.py -q`

## Test Specification

- Report lifecycle matrix: global/tenant/unknown, explicit cap vs config, invalid learned body and successful hot-add.
- Routing lifecycle matrix: no-op opt-out, failed model, valid rebuild, tenant removal, composed shadowing and missing initialization.
- Import regression: package exports resolve to dependency-defined types without circular imports.



## Agent Instructions

1. Use `$sdd-start TASK-5762`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note


- Task: TASK-5762
- Feature: skill-token-limit-and-trigger-caching
- Implementation SHA: aad344f58637de74d772667db552ed41f7a727f8
- Closed at (UTC): 2026-11-30T22:18:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deferred | issue:38d1ac2221be (minor) |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 618s · Tokens: n/a |
