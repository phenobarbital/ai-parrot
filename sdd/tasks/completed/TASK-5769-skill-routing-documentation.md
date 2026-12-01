# TASK-5769: Documentation — skills, routing/caching and infographic recipes

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5758, TASK-5759, TASK-5760, TASK-5761, TASK-5762, TASK-5763, TASK-5764, TASK-5765, TASK-5766, TASK-5767, TASK-5768
**Assigned-to**: unassigned

## Context

Implements spec §3 M10, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Update the three pages declared by docs.policy=required using the techwiki template structure.
- Document parser cap/precedence/reject reports, trigger lifetime, opt-in routing and provider cache behavior.
- Include measured threshold evidence, offline/live commands, actual prompt ordering and its known cache-prefix limitation.
- Link the API modules and ensure the deferred prompt-layer ordering ledger issue exists with discovered-from spec:FEAT-910.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/skills/skills.md` | MODIFY | The existing overview currently states both an obsolete limit and the wrong enforcement layer. |
| `wiki/skills/skill-routing-and-caching.md` | CREATE | Use the required techwiki template and measured evidence; remove every planning comment before completion. |
| `wiki/outputs/infographic-recipes.md` | MODIFY | Recipe guidance must agree with the new parser behavior without rewriting unrelated infographic documentation. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
# Prose-only task; no implementation imports.
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/skills/parsers.py:69 — parse_skill_file
def parse_skill_file(file_path: Path) -> SkillDefinition:
# packages/ai-parrot/src/parrot/skills/parsers.py:185 — discover_skills_in_dir
def discover_skills_in_dir(
    directory: Path,
    logger: logging.Logger = _LOGGER,
    exclude_names: Iterable[str] = (),
) -> List[SkillDefinition]:
# packages/ai-parrot/src/parrot/skills/mixin.py:47 — SkillRegistryMixin
class SkillRegistryMixin:
# packages/ai-parrot/src/parrot/bots/prompts/layers.py:23 — LayerPriority
class LayerPriority(IntEnum):
```

### Does NOT Exist

- The new routing/caching page does not exist before this task.
- Measured threshold scores come from TASK-5768; never invent benchmark numbers.
- No generated API HTML or wiki index rewrite is required by this spec.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/skills/skills.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/skills/skill-routing-and-caching.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/outputs/infographic-recipes.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#parse_skill_file",
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#discover_skills_in_dir",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/layers.py#LayerPriority"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Documents limit/report types from TASK-5758, registry reports from TASK-5759, routing API from TASK-5760, resolver from TASK-5761, mixin configuration from TASK-5762, cache flag from TASK-5763, request behavior from TASK-5764, Anthropic layout from TASK-5765, probe from TASK-5766, offline suite from TASK-5767 and measured calibration from TASK-5768.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Read implemented interfaces and calibration first because the final threshold cannot be known at planning time.
2. Update existing pages and create the new page from sdd/templates/techwiki-page.md because all three are declared required.
3. Run API regressions and the explicit documentation check because the runner registry does not recognize techwiki as a test runner.
4. Check/open the deferred ordering issue with spec attribution because the spec explicitly requires tracking that limitation.

### `wiki/skills/skills.md` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor ``global_only`, `suggestions`. The body must fit `SkillDefinition.MAX_TOKENS`` — occurrences: **1**; `wiki/skills/skills.md` lines 70.

```python
# MODIFY anchor: `global_only`, `suggestions`. The body must fit `SkillDefinition.MAX_TOKENS`
# occurrences: 1; verified at wiki/skills/skills.md:70
# REPLACE the obsolete 1000-token/Pydantic-validator paragraph and refresh API signatures.
# FILL IN: describe the default 1500 parser cap, deployment SKILL_MAX_TOKENS,
# agent skill_max_tokens override, identical cap for tenant trees, and rejection
# warning/report inspection. Preserve required triggers and unrelated skill APIs.
# Add no-pipeline trigger behavior, one-message lifetime and link to the new page.
# Keep title/summary and existing Purpose/Public API/Usage/Gotchas content.
```

**Why**: The existing overview currently states both an obsolete limit and the wrong enforcement layer.

### `wiki/skills/skill-routing-and-caching.md` (CREATE)

```markdown
---
title: Skill routing and trigger caching
summary: Per-turn skill resolution, budgeted routing and opt-in trigger caching.
---

# Skill routing and trigger caching

## Purpose

<!-- FILL IN: resolver flow, canonical/model text split and one-message lifetime. -->

## Public API

- [Resolver API](ref:parrot.skills.resolver)
- [Routing API](ref:parrot.skills.routing)

## Configuration & Parameters

<!-- FILL IN: limit precedence, report, routing opt-in, measured threshold,
count/token budget, embedding injection, trigger-cache switch and prompt_caching. -->

## Usage Examples

<!-- FILL IN: complete configured probe example rooted in a caller directory;
offline pytest command, per-provider live prerequisites and live pytest command. -->

## Calibration Evidence

<!-- FILL IN: copy actual model, labelled pairs/scores and threshold from the
tracked routing_calibration.json produced by TASK-5768; explain its small-sample scope. -->

## Gotchas

<!-- FILL IN: cosine ranking, file precedence, usefulness ties, no truncation,
trigger exclusion, tenant views, fail-open behavior, concurrency exception,
Anthropic merged last-four blocks/cache minimum/TTL/write surcharge, Gemini
implicit caching with tools, measured layer ordering and its deferred limitation. -->

## Related

- [Skills system](skills.md)
- [Per-tenant skills](per-tenant-skills.md)
<!-- FILL IN: link the deferred prompt-layer ordering issue. -->
```

**Why**: Use the required techwiki template and measured evidence; remove every planning comment before completion.

### `wiki/outputs/infographic-recipes.md` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor ``parrot.skills.loader.SkillsDirectoryLoader`. `SkillDefinition.MAX_TOKENS`` — occurrences: **1**; `wiki/outputs/infographic-recipes.md` lines 605.

```python
# MODIFY anchor: `parrot.skills.loader.SkillsDirectoryLoader`. `SkillDefinition.MAX_TOKENS`
# occurrences: 1; verified at wiki/outputs/infographic-recipes.md:605
# REPLACE the "Skill discovery and the 1000-token cap" subsection wording.
# FILL IN: say 1500 by default, configurable per deployment/agent, enforced by
# parser; over-limit bodies produce structured rejects and a warning.
# Preserve the assets pattern and link to skill_load_report documentation.
# Remove the obsolete Pydantic/fixed-1000/silently-skipped claims in this subsection.
```

**Why**: Recipe guidance must agree with the new parser behavior without rewriting unrelated infographic documentation.

### FILL IN checklist

- [ ] `wiki/skills/skills.md` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `wiki/skills/skill-routing-and-caching.md` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `wiki/outputs/infographic-recipes.md` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] All declared pages have valid title metadata and match the implemented public API/defaults.
- [ ] Examples include isolated probe setup, offline/live test commands and exact provider-key requirements.
- [ ] Measured threshold and raw labelled scores agree with tracked calibration; both opt-in switches default off.
- [ ] Cache caveats describe last-four merged blocks, active layer at 90 and dynamic-prefix limitations without claiming guaranteed cache hits.
- [ ] Run parrot sdd techwiki check against the spec and root; verify no missing/empty/untitled declared pages.
- [ ] A prompt-layer ordering issue is recorded with discovered-from spec:FEAT-910; reuse an existing matching issue instead of filing a duplicate.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_skill_definition.py packages/ai-parrot/tests/unit/test_skill_active_request_local.py -q`

## Test Specification

- Use the focused model and request-local prompt tests to check the documented cap/cache behavior; this task adds no implementation tests. Router/resolver behavior is covered by the cached feature contract and the completed dependencies.
- Run the mandatory techwiki CLI check and inspect its decision output, since it is advisory for missing content.
- Check examples/defaults against source and the actual calibration JSON; verify relative page links.


### Mandatory documentation check

Run `parrot sdd techwiki check --spec sdd/specs/skill-token-limit-and-trigger-caching.spec.md --root .` and inspect the
result for missing/empty/untitled pages. The command is mandatory alongside the
registered pytest validation above; it is not placed inside `Validation Commands`
because the current runner registry has no techwiki adapter. No runner configuration
or repository-wide test command is changed by this task.

### Deferred issue evidence

Query the work ledger for the prompt-layer ordering limitation first. Reuse an existing
matching issue. If absent, open a minor tech-debt issue attributed to `spec:FEAT-910`
and `sym:packages/ai-parrot/src/parrot/bots/prompts/layers.py#LayerPriority`, as explicitly
required by spec section 7. Check `wikitoolkit ledger open --help` for current CLI fields.
Record the resulting issue ID/link in the page and task completion evidence.


## Agent Instructions

1. Use `$sdd-start TASK-5769`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note


- Task: TASK-5769
- Feature: skill-token-limit-and-trigger-caching
- Implementation SHA: 653187292803035ea024b6f6595e55793a8ae190
- Closed at (UTC): 2026-11-30T23:07:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| docs_check | techwiki check: ok |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 547s · Tokens: n/a |
