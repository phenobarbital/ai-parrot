# TASK-6969: Plan and apply safe projection changes

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6967, TASK-6961, TASK-6962, TASK-6968
**Assigned-to**: unassigned

## Context

§3 M7 · Generation and ownership. Separate validation from mutation. Preserve the public tuple while retaining snapshots privately for the installer.

TASK-6967 supplies adr_status_resolver and the shared lint inputs. TASK-6961 supplies render_conventions and ConventionsTooLarge. TASK-6962 supplies validated SddConfig.conventions_extra_targets. TASK-6968 supplies schema-one generated and packs mappings.

## Scope

**Ladder**: R7 · reuses `_sha256` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:281`; `_under` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:350`; `load_receipt` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:289`. Does NOT Exist a generated file state (query: `sed -n '143p;150,189p' packages/ai-parrot/src/parrot/sdd/installer.py`) · est. ~280 LOC

- Plan and apply validated conventions projections.
- Public conventions API.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/conventions/generate.py` | CREATE | Plan and apply validated conventions projections |
| `packages/ai-parrot/src/parrot/sdd/conventions/__init__.py` | CREATE | Public conventions API |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict
from parrot.memory.standing import StandingStore, render_index
from parrot.memory.standing.lint import lint_store
from parrot.sdd.config import SddConfigError, load_sdd_config
from .detect import StackProfile, detect_stack, tracked_files
from .packs import USER_PACKS_DIR, RulePack, load_packs, select_packs
from .render import ConventionsTooLarge, render_conventions
from .detect import StackProfile, detect_stack
from .packs import PackDetect, RulePack, load_packs, select_packs
from .render import render_conventions
from .generate import GeneratedOutcome, generate_conventions
from parrot.memory.standing.cli import adr_status_resolver
from parrot.sdd.installer import _sha256, _under, load_manifest, _assets_root
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/installer.py:281` · `_sha256` · `def _sha256(data: bytes) -> str:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:350` · `_under` · `def _under(path: Path, base: Path) -> bool:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:216` · `load_manifest` · `def load_manifest() -> list[dict[str, Any]]:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:211` · `_assets_root` · `def _assets_root() -> Traversable:`
- `packages/ai-parrot/src/parrot/sdd/config.py:361` · `load_sdd_config` · `def load_sdd_config(root: Path | None = None) -> SddConfig:`
- `packages/ai-parrot/src/parrot/sdd/config.py:22` · `SddConfigError` · `class SddConfigError(ValueError):`

### Does NOT Exist

- No plan snapshot or generated FileState exists. The public tuple omits mutation evidence, so keep that evidence in the private plan. Never save the receipt here.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/conventions/generate.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/conventions/__init__.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_sha256",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_under",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#load_manifest",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_assets_root",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#load_sdd_config",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#SddConfigError"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Define private _plan_conventions and _apply_conventions in generate.py. Carry rendered bytes, selected packs, outcomes, warnings, expected hashes or absence, index and seed bytes in one private plan. Keep public wrappers as specified so standalone and installer calls share decisions.
2. Compare raw and resolved extras against each other, all manifest targets including unselected seeds, both rule paths, Git metadata and standing paths. Reject aliases with SddConfigError naming the entry. Never follow symlinked or escaping destinations.
3. Lint every file with all available pack ids, tracked census and ADR statuses before rendering. Report code, path or id and message. Only drift is repairable. Warn outside Git. Separate invalid or oversized results from a valid empty render so neither triggers retirement, index refresh, pre-fill or ownership changes.
4. Recheck paths and expected bytes immediately before every change. Preserve edits and old hashes on races and failures. Update pack metadata only for fully current selected copies. Refresh a remaining empty index to header-only. Derive each pre-fill from packaged seed bytes and guard its independent hash.
5. Exercise the standalone planner in temporary repositories with user_packs=None and inspect all six outcomes before installer integration. Use warning: <target> — <note> for failures.
6. Use projection.outcomes and projection.warnings in both installer consumers. Import installer accessors and adr_status_resolver locally to avoid eager loading.

### `packages/ai-parrot/src/parrot/sdd/conventions/generate.py` (CREATE)

```python
"""Plan and apply validated conventions projections."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from parrot.memory.standing import StandingStore, render_index
from parrot.memory.standing.lint import lint_store
from parrot.sdd.config import SddConfigError, load_sdd_config
from .detect import StackProfile, detect_stack, tracked_files
from .packs import USER_PACKS_DIR, RulePack, load_packs, select_packs
from .render import ConventionsTooLarge, render_conventions
RULE_FILENAME: str = "codebase-conventions.md"

class GeneratedOutcome(BaseModel):
    """One validated projection action."""
    model_config = ConfigDict(extra="forbid")
    target: str
    action: Literal["generate", "skip-generated", "skip-empty", "skip-too-large",
                    "retire-generated", "refresh-index"]
    note: str = ""

# FILL IN: keep expected bytes, destinations, seed and index data on the private plan.
class _ProjectionPlan(BaseModel):
    """Validated snapshot for preview and application."""
    model_config = ConfigDict(extra="forbid")
    outcomes: list[GeneratedOutcome]
    warnings: list[str]
    rendered: str
    packs: list[RulePack]

def conventions_targets(root: Path, hosts: Sequence[str]) -> list[str]:
    """`.agent/rules/codebase-conventions.md`; `.claude/rules/codebase-conventions.md` when
    "claude" is in `hosts`, then validated `load_sdd_config(root).conventions_extra_targets`.
    Raise SddConfigError before writes for reserved or duplicate destinations."""

def plan_conventions(root: Path, hosts: Sequence[str], receipt: dict[str, Any], *,
                     regenerate: bool = False, user_packs: Path | None = USER_PACKS_DIR,
                     ) -> tuple[str, list[RulePack], list[GeneratedOutcome], list[str]]:
    """Detect, select, render and classify every target without writing. Returns the rendered
    text, the selected packs, one outcome per rule target, any refresh-index step and
    the warnings. Raise ValueError on blocking lint findings before classifying targets.

    For a valid non-empty render a target is `generate` when it is missing, when its sha256 equals
    `receipt["generated"][target]`, or when `regenerate` is true; otherwise `skip-generated`
    with a note saying whether it was edited or hand-written. For an empty render, a
    missing target is `skip-empty`, an unchanged owned target is `retire-generated`,
    and an edited or unrecorded target is `skip-generated` with a warning even under
    regeneration. `ConventionsTooLarge` gives `skip-too-large` and no projection writes.
    A symlink or outside-root target is always skipped unless already rejected as a
    collision. Apply the same path safety checks to the index and pre-fill."""

def generate_conventions(root: Path, hosts: Sequence[str], receipt: dict[str, Any], *,
                         regenerate: bool = False, user_packs: Path | None = USER_PACKS_DIR,
                         ) -> list[str]:
    """Plan and apply for standalone calls. The installer uses the same private apply
    helper on its existing plan. Record sha256 under `receipt["generated"][target]` only
    after writing the target. For `retire-generated`, remove only the unchanged owned rule
    file and forget its hash after successful removal. Clear a stale hash for an already
    missing `skip-empty` target. Never remove notes, the index, seeds or unselected targets.
    Preserve hashes on edits and failed writes. Refresh the index as planned. Always derive
    the pre-fill from the packaged seed and track its hash separately in `generated`.
    Update `receipt["packs"]` ({name: {"version": int, "origin": "package" | "user"}})
    only after the selected rules are current, clearing it on successful retirement.
    The caller saves the receipt. Return one line per outcome and warning. Report per-target
    failures as `warning: <target> — <note>` without claiming success."""

def prefill_seed(seed_text: str, profile: StackProfile) -> str:
    """Return the seed with one detected line added under "Package manager and environment"
    and "Format, lint and test commands". Returns `seed_text` unchanged when the profile has
    nothing for a heading. Applied only while the file on disk equals the packaged seed or the
    hash recorded for the previous pre-fill."""

def _plan_conventions(root: Path, hosts: Sequence[str], receipt: dict[str, Any], *,
                      regenerate: bool = False, user_packs: Path | None = USER_PACKS_DIR) -> _ProjectionPlan:
    """Capture validated bytes and expectations for every destination."""

def _apply_conventions(root: Path, projection: _ProjectionPlan, receipt: dict[str, Any]) -> list[str]:
    """Apply the validated snapshot once, updating only successful entries."""
```

**Why** — Separate validation from mutation. Preserve the public tuple while retaining snapshots privately for the installer.

### `packages/ai-parrot/src/parrot/sdd/conventions/__init__.py` (CREATE)

```python
"""Public conventions API."""

from .detect import StackProfile, detect_stack
from .packs import PackDetect, RulePack, load_packs, select_packs
from .render import render_conventions
from .generate import GeneratedOutcome, generate_conventions


__all__ = [
    "RulePack", "PackDetect", "StackProfile", "detect_stack", "load_packs",
    "select_packs", "render_conventions", "generate_conventions", "GeneratedOutcome",
]
```

**Why** — Expose §2 only. Lazy installer and ADR imports in generate.py keep discovery free of installer cycles.

### FILL IN checklist

- [ ] `generate.py` — Plan and apply validated conventions projections. Follow M7 and the criteria below.

## Acceptance Criteria

Covers: AC13, AC14, AC15, AC16, AC17, AC18, AC31, AC36, AC37, AC38

- [ ] Standalone plan and apply satisfy all six outcome branches and only mutate validated safe targets. Errors, race warnings and dry planning leave affected bytes and hashes unchanged.
- [ ] Index drift, last-rule retirement, seed ownership, pack provenance and user overrides obey the §3 M7 table. Public exports match §2.
- [ ] All extra destinations are checked against the entire manifest and every reserved destination both lexically and after resolution.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_reinstall_is_idempotent -q`
- `pytest packages/ai-parrot/tests/sdd/test_installer.py::test_seeds_written_once_never_overwritten_or_removed -q`

## Test Specification

In an isolated Git fixture, compare plan_conventions output to standalone generate_conventions with user_packs=None. Inspect bytes, hashes, seed and index on fresh, edited, empty, oversized and invalid inputs. Verify no file changes during planning and no refresh on an ownership race. Retain the existing seed and reinstall checks.

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6969
- Feature: memory-design-standing
- Implementation SHA: e0f4c52d49b715cfc88e041df1f77d5da3af8ec5
- Closed at (UTC): 2026-12-31T20:33:05+00:00
- Fix commits: e0f4c52d49b715cfc88e041df1f77d5da3af8ec5

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 288s · Tokens: n/a |
