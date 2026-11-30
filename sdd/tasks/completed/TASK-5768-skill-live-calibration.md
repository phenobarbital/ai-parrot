# TASK-5768: Add live provider checks and calibrate the routing threshold

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5764, TASK-5763, TASK-5765, TASK-5766
**Assigned-to**: unassigned

## Context

Implements spec §3 M9 — live checks and calibration, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Create provider-key-gated live tests for on-demand skill loading and repeated Anthropic trigger caching.
- Measure a fixed labelled set of related/unrelated probe questions with the registry embedding model.
- Persist model identity, question labels, raw cosine scores and selected threshold in a tracked example JSON file.
- Update only the provisional mixin threshold based on evidence; add offline regression checks for the measured calibration artifact.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/integration/test_skill_on_demand_live.py` | CREATE | Per-test credential checks let each provider run independently; missing credentials skip without import-time IO. |
| `examples/skills/routing_calibration.json` | CREATE | This is a measurement scaffold only: replace every null with actual model identity/scores/threshold before completion. Do not invent evidence. |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | The open question explicitly belongs to M9; declaring this file prevents an undeclared late default change. |
| `packages/ai-parrot/tests/skills/test_routing.py` | MODIFY | Offline regression locks the documented default to real recorded calibration rather than a provisional guess. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
from __future__ import annotations
import importlib.util
import json
import math
import os
from pathlib import Path
import pytest
from parrot.skills.mixin import SkillRegistryMixin
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/skills/mixin.py:47 — SkillRegistryMixin
class SkillRegistryMixin:
# packages/ai-parrot/src/parrot/skills/store.py:202 — SkillRegistry.configure
async def configure(
    self,
    extraction_llm: Any | None = None,
    embedding_model: Any | None = None,
) -> None:
# packages/ai-parrot/src/parrot/models/basic.py:48 — CompletionUsage
class CompletionUsage(BaseModel):
# packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py:90 — AnthropicClient
class AnthropicClient(AbstractClient):
```

### Does NOT Exist

Verified usage fields: `packages/ai-parrot/src/parrot/models/basic.py:97` defines
`CompletionUsage.cache_read_tokens`; `:100` defines `cache_creation_tokens`.
The Anthropic client uses `CompletionUsage.from_claude` to normalize provider usage.
Read `response.usage.cache_read_tokens` for the live assertion rather than assuming
the raw provider field exists on the normalized response model.

- No calibration artifact or measured separating default exists yet; 0.45 is provisional.
- Gemini with tools does not expose a reusable explicit CachedContent resource for this assertion.
- CompletionUsage.cache_read_tokens exists; do not invent cache usage field names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/integration/test_skill_on_demand_live.py",
      "action": "CREATE"
    },
    {
      "path": "examples/skills/routing_calibration.json",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/skills/mixin.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/skills/test_routing.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin",
    "sym:packages/ai-parrot/src/parrot/skills/store.py#SkillRegistry.configure",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#CompletionUsage",
    "sym:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py#AnthropicClient"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Uses request paths from TASK-5764, cache opt-in from TASK-5763, Anthropic marker allocation from TASK-5765 and probe fixtures from TASK-5766. Through TASK-5766, follows TASK-5762 for the shared mixin.py/test_routing.py writers.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Add explicit per-provider gates because missing one key should not disable the other provider tests.
2. Run the labelled set through the actual configured embedding model because stub vectors cannot justify a production default.
3. Persist measurements and set the threshold because documentation must describe observed behavior.
4. Run offline regression plus provider checks separately because paid live calls are excluded from the feature test contract.

### `packages/ai-parrot/tests/integration/test_skill_on_demand_live.py` (CREATE)

```python
"""Opt-in provider checks for the real probe agent; excluded from offline contract."""
from __future__ import annotations
import importlib.util
import os
from pathlib import Path
import pytest

pytestmark = pytest.mark.live

@pytest.mark.asyncio
async def test_related_question_loads_skill(tmp_path: Path) -> None:
    """Gemini requests load_skill and returns the selected skill marker."""
    if not os.environ.get("GOOGLE_API_KEY"):
        pytest.skip("GOOGLE_API_KEY is required")
    # FILL IN: load probe by path; configure with routing off to verify the
    # tool-driven path; assert load_skill arguments and the correct marker.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_unrelated_question_loads_nothing(tmp_path: Path) -> None:
    """An unrelated Gemini request does not load or emit probe skills."""
    if not os.environ.get("GOOGLE_API_KEY"):
        pytest.skip("GOOGLE_API_KEY is required")
    # FILL IN: same real probe, unrelated prompt; no load_skill/no marker.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_anthropic_repeat_trigger_reads_cache(tmp_path: Path) -> None:
    """A repeated cache-eligible trigger produces a positive cache read."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is required")
    # FILL IN: use existing Anthropic client through the agent, stable eligible
    # prefix above selected model minimum and identical trigger within cache TTL.
    # Disable variable history/context; assert second usage.cache_read_tokens > 0.
    # Keep fixture body under cap; expand stable identity if needed for minimum.
    raise NotImplementedError
```

**Why**: Per-test credential checks let each provider run independently; missing credentials skip without import-time IO.

### `examples/skills/routing_calibration.json` (CREATE)

```json
{
  "schema_version": 1,
  "model": null,
  "threshold": null,
  "pairs": [
    {"question": "Resume este documento en sus ideas principales", "skill": "resumen", "related": true, "cosine": null},
    {"question": "Necesito una síntesis breve de este informe", "skill": "resumen", "related": true, "cosine": null},
    {"question": "Revisa los impuestos y el total de esta factura", "skill": "factura", "related": true, "cosine": null},
    {"question": "Comprueba los importes de esta factura", "skill": "factura", "related": true, "cosine": null},
    {"question": "Qué tiempo hará mañana", "skill": "resumen", "related": false, "cosine": null},
    {"question": "Explícame cómo cultivar tomates", "skill": "factura", "related": false, "cosine": null}
  ]
}
```

**Why**: This is a measurement scaffold only: replace every null with actual model identity/scores/threshold before completion. Do not invent evidence.

### `packages/ai-parrot/src/parrot/skills/mixin.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `class SkillRegistryMixin:` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/mixin.py` lines 47.

```python
# MODIFY anchor: class SkillRegistryMixin:
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/mixin.py:47
# IN SkillRegistryMixin, after TASK-5762 adds skill_routing_threshold = 0.45:
# FILL IN: change only this numeric default to the measured separating value.
# The existing class anchor is verified; recount the dependency-produced
# threshold declaration before editing (expected one occurrence).
# Keep all lifecycle code from TASK-5762 intact and cite the JSON calibration evidence.
```

**Why**: The open question explicitly belongs to M9; declaring this file prevents an undeclared late default change.

### `packages/ai-parrot/tests/skills/test_routing.py` (MODIFY)

This file is created by TASK-5760. Its anchor is dependency-produced, not present at planning HEAD.
Expected occurrence count: 1 for the named function. Re-read and run `grep -F -c` after that dependency lands;
refresh the blueprint before editing if its planned anchor differs.

```python
import json
import math
from pathlib import Path
from parrot.skills.mixin import SkillRegistryMixin

def test_probe_threshold_matches_measured_calibration() -> None:
    """Committed measured scores separate labels at the configured default."""
    # FILL IN: read examples/skills/routing_calibration.json relative to repo;
    # assert model identity, finite cosine values, both labels, threshold equals
    # SkillRegistryMixin.skill_routing_threshold, related >= threshold and
    # unrelated < threshold. This test never loads weights or calls a provider.
    raise NotImplementedError
```

**Why**: Offline regression locks the documented default to real recorded calibration rather than a provisional guess.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/integration/test_skill_on_demand_live.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `examples/skills/routing_calibration.json` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/skills/mixin.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/skills/test_routing.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] Live tests use the shared tracked probe and each skips clearly when its own provider key is absent.
- [ ] Gemini related case records load_skill and expected marker; unrelated case has neither.
- [ ] Anthropic second identical triggered request reports cache_read_tokens > 0 with stable sufficiently long prefix.
- [ ] Tracked calibration contains actual model identity, labelled pairs and finite raw scores; no nulls or fabricated measurements remain.
- [ ] Chosen threshold separates the measured set and equals the mixin default; inability to separate is reported, not hidden.
- [ ] Offline validation never downloads weights or calls providers; live commands stay outside the cached offline feature contract.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_routing.py -q`

## Test Specification

- test_related_question_loads_skill; test_unrelated_question_loads_nothing; test_anthropic_repeat_trigger_reads_cache.
- test_probe_threshold_matches_measured_calibration: finite recorded scores and default threshold/labels agree.
- Calibration uses the exact SkillRoutingIndex description serialization; measure both intended skills and negative pairs.


### Explicit provider and calibration checks

Run `pytest packages/ai-parrot/tests/integration/test_skill_on_demand_live.py -m live -q`
when implementing this task. Missing keys must produce per-test skips; report those as
skips, never as provider passes. Both-key execution is required evidence for the spec's
live acceptance criterion. Keep this command outside the automatic offline runner
contract exactly as spec section 4 requires.

Measure the labelled set using the registry's configured embedding model and the exact
file-index text serialization. Persist model/version and raw scores in the declared JSON;
select a threshold in the observed separation interval. If weights are unavailable or
the labels do not separate, record the limitation and leave calibration incomplete;
do not manufacture values or silently declare 0.45 validated. Store run logs under
`artifacts/logs/`; keep the small JSON evidence tracked for the documentation task.


## Agent Instructions

1. Use `$sdd-start TASK-5768`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note


- Task: TASK-5768
- Feature: skill-token-limit-and-trigger-caching
- Implementation SHA: d24f337394d031f0163b97bcc61048090b4e0e5f
- Closed at (UTC): 2026-11-30T22:56:37+00:00
- Fix commits: d24f337394d031f0163b97bcc61048090b4e0e5f

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| calibration | threshold 0.44 separates labelled pairs only; full matrix does not separate (issue:3dfdde90e107) |
| feedback | coder-feedback:850014c5128b83cb35824ddc |
| live_suite | NOT run: no provider keys or network in the sandbox |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 773s · Tokens: n/a |
