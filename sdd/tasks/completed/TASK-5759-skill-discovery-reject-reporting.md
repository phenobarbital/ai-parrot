# TASK-5759: Collect discovery and registration rejection reports

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5758
**Assigned-to**: unassigned

## Context

Implements spec §3 M2, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Thread the effective limit and optional reject collector through discovery without changing its list return type.
- Expose a copy of SkillFileRegistry.rejects and its resolved max_tokens; record discovery and name/trigger collisions.
- Have SkillsDirectoryLoader collect per-discovery rejects and transfer them via record_rejects during load_into.
- Reset snapshot state on reload so loaded names and reject records describe the latest tree, not accumulated scans.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/parsers.py` | MODIFY | One collector preserves existing discovery callers while making dropped skills inspectable. |
| `packages/ai-parrot/src/parrot/skills/file_registry.py` | MODIFY | Transfer records without logging them again; collision reports must reflect existing registration semantics. |
| `packages/ai-parrot/src/parrot/skills/loader.py` | MODIFY | Explicit path discovery must apply the same cap and report semantics as the agent-owned skill tree. |
| `packages/ai-parrot/tests/skills/test_load_report.py` | CREATE | Use temporary skill trees and captured logs, including repeated load and collisions. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
import logging
from logging import Logger
from pathlib import Path
from typing import Iterable, List, Optional
from parrot.skills.models import SkillLoadReject, SkillTokenLimitError  # produced by TASK-5758
from parrot.skills.parsers import resolve_skill_max_tokens  # produced by TASK-5758
from typing import Optional
from .models import SkillLoadReject, SkillTokenLimitError
from typing import Iterable
from .models import SkillLoadReject
from .parsers import resolve_skill_max_tokens
import pytest
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.loader import SkillsDirectoryLoader
from parrot.skills.parsers import discover_skills_in_dir
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/skills/file_registry.py:17 — SkillFileRegistry
class SkillFileRegistry:
# packages/ai-parrot/src/parrot/skills/file_registry.py:41 — SkillFileRegistry.load
async def load(self) -> None:
# packages/ai-parrot/src/parrot/skills/file_registry.py:86 — SkillFileRegistry._register
def _register(self, skill: SkillDefinition) -> None:
# packages/ai-parrot/src/parrot/skills/loader.py:62 — SkillsDirectoryLoader.discover
async def discover(self) -> List[SkillDefinition]:
# packages/ai-parrot/src/parrot/skills/loader.py:80 — SkillsDirectoryLoader.load_into
async def load_into(self, registry: SkillFileRegistry) -> int:
# packages/ai-parrot/src/parrot/skills/parsers.py:185 — discover_skills_in_dir
def discover_skills_in_dir(
    directory: Path,
    logger: logging.Logger = _LOGGER,
    exclude_names: Iterable[str] = (),
) -> List[SkillDefinition]:
```

### Does NOT Exist

- Registry rejects/max_tokens/record_rejects and loader rejection tracking are new.
- The parser keyword and report/error models come from TASK-5758, not current HEAD.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/skills/parsers.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/skills/file_registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/skills/loader.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/skills/test_load_report.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry.load",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry._register",
    "sym:packages/ai-parrot/src/parrot/skills/loader.py#SkillsDirectoryLoader.discover",
    "sym:packages/ai-parrot/src/parrot/skills/loader.py#SkillsDirectoryLoader.load_into",
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#discover_skills_in_dir"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Needs SkillLoadReject, SkillTokenLimitError and parser max_tokens from TASK-5758; serializes the shared parsers.py writer.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Extend discovery after TASK-5758 because its typed error is the reliable size-error discriminator.
2. Wire registry and loader collectors because both discovery entry points must contribute to agent reports.
3. Exercise collision/reload cases because aggregate state must remain trustworthy after changes.

### `packages/ai-parrot/src/parrot/skills/parsers.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `def discover_skills_in_dir(` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/parsers.py` lines 185.
- Anchor `            logger.warning("Failed to parse skill at %s: %s", entry, exc)` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/parsers.py` lines 229.

```python
# MODIFY anchor: def discover_skills_in_dir(
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/parsers.py:185
from typing import Optional
from .models import SkillLoadReject, SkillTokenLimitError

def discover_skills_in_dir(
    directory: Path, logger: logging.Logger = _LOGGER,
    exclude_names: Iterable[str] = (), *, max_tokens: Optional[int] = None,
    rejects: Optional[List[SkillLoadReject]] = None,
) -> List[SkillDefinition]:
    """Discover skills, warning once and optionally recording every rejected entry."""
    # FILL IN: resolve limit before scanning; pass it to both parser forms.
    # Keep sorted discovery/exclusions. Catch per-entry exceptions only.
    # Typed limit errors provide name/count/limit; others use reason="invalid".
    # Append to the caller's list even when initially empty (is not None).
    # Log exactly: "Skill rejected: %s: %s (%s)", name or path, reason, detail.
    raise NotImplementedError
```

**Why**: One collector preserves existing discovery callers while making dropped skills inspectable.

### `packages/ai-parrot/src/parrot/skills/file_registry.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `        learned_dir: Optional[Path] = None,` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/file_registry.py` lines 32.
- Anchor `        return discover_skills_in_dir(` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/file_registry.py` lines 80.
- Anchor `    def _register(self, skill: SkillDefinition) -> None:` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/file_registry.py` lines 86.

```python
# MODIFY anchor:         learned_dir: Optional[Path] = None,
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/file_registry.py:32
from typing import Iterable
from .models import SkillLoadReject
from .parsers import resolve_skill_max_tokens

# IN SkillFileRegistry; preserve existing initialization and public methods:
def __init__(self, skills_dir: Path, learned_dir: Optional[Path] = None,
             *, max_tokens: Optional[int] = None) -> None:
    """Initialize a registry with one resolved body limit."""
    # FILL IN: existing state + self._max_tokens + self._rejects list.
    raise NotImplementedError

@property
def max_tokens(self) -> int:
    """Return the effective parser limit."""
    return self._max_tokens

@property
def rejects(self) -> List[SkillLoadReject]:
    """Return a defensive list copy of current rejects."""
    return list(self._rejects)

def record_rejects(self, rejects: Iterable[SkillLoadReject]) -> None:
    """Append records already logged by an external discovery operation."""
    self._rejects.extend(rejects)
# FILL IN: clear load snapshot before rescanning; _scan_dir forwards limit/list.
# Record invalid collisions with path/name/detail and one warning per rejected
# entry; preserve current name and trigger winner rules (no silent policy change).
```

**Why**: Transfer records without logging them again; collision reports must reflect existing registration semantics.

### `packages/ai-parrot/src/parrot/skills/loader.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    def __init__(` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/loader.py` lines 54.
- Anchor `            skills.extend(discover_skills_in_dir(base, logger=self._logger))` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/loader.py` lines 77.

```python
# MODIFY anchor:     def __init__(
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/loader.py:54
from .models import SkillLoadReject
from .parsers import resolve_skill_max_tokens

# IN SkillsDirectoryLoader:
def __init__(self, paths: List[Path], logger: Optional[Logger] = None,
             *, max_tokens: Optional[int] = None) -> None:
    """Initialize discovery paths, logger and one effective body limit."""
    # FILL IN: preserve path normalization; initialize limit and reject list.
    raise NotImplementedError
# FILL IN: discover resets its reject list, passes limit and collector to
# discover_skills_in_dir, then load_into calls registry.record_rejects once.
# Keep record transfer separate from warning production and registry.add.
```

**Why**: Explicit path discovery must apply the same cap and report semantics as the agent-owned skill tree.

### `packages/ai-parrot/tests/skills/test_load_report.py` (CREATE)

```python
"""FEAT-910 focused regression tests."""
from pathlib import Path
import pytest
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.loader import SkillsDirectoryLoader
from parrot.skills.parsers import discover_skills_in_dir


def test_discover_collects_rejects(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError


@pytest.mark.asyncio
async def test_registry_and_loader_expose_rejects(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError
```

**Why**: Use temporary skill trees and captured logs, including repeated load and collisions.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/skills/parsers.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/skills/file_registry.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/skills/loader.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/skills/test_load_report.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] Every parser rejection has one warning; size errors include measured count and limit.
- [ ] Valid skills remain loadable despite malformed neighbors; missing triggers is invalid, not token_limit.
- [ ] Name and trigger collisions are recorded as invalid; current winner/partial-trigger behavior is preserved.
- [ ] External list mutation cannot mutate registry rejects; repeat discovery/load does not duplicate prior records.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_load_report.py -q`

## Test Specification

- test_discover_collects_rejects: valid, oversized, malformed and composite inputs; exactly one warning for each rejected entry.
- test_registry_and_loader_expose_rejects: transferred records, defensive copy, collision evidence, explicit limits and repeated-load refresh.



## Agent Instructions

1. Use `$sdd-start TASK-5759`; implementation belongs in the feature worktree, never on dev.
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

- Implementation merge: ed9d4264ea. Fix commits: none.
- Validation: merge tier (wave 2), 75 passed.
- Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 346s · Tokens: n/a
