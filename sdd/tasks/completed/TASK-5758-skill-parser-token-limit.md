# TASK-5758: Configurable skill body limit and report models

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implements spec §3 M1, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Add deployment default 1500 and resolve explicit agent value before deployment configuration before class fallback.
- Move size enforcement from SkillDefinition validation to both file/composite parser paths; preserve every existing metadata field.
- Define SkillTokenLimitError, SkillLoadReject and SkillLoadReport with the exact spec fields and readable Studio-compatible error text.
- Replace the existing model-size rejection regression; test parser boundaries, configuration and lazy encoder behavior.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/conf.py` | MODIFY | Keep deployment configuration alongside agent directory configuration; do not make the parser import it eagerly. |
| `packages/ai-parrot/src/parrot/skills/models.py` | MODIFY | The model cannot know an agent limit; the parser owns rejection and exposes structured evidence. |
| `packages/ai-parrot/src/parrot/skills/parsers.py` | MODIFY | Keep parser configuration lazy so importing skills cannot initialize application configuration or fetch tokenizer data. |
| `packages/ai-parrot/tests/skills/test_token_limit.py` | CREATE | Measure exact 1500/1501 boundaries with the real local encoder; inject token counts only for focused config cases. |
| `packages/ai-parrot/tests/unit/test_skill_definition.py` | MODIFY | Replace the obsolete model-validation expectation without weakening required-field checks. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
from pathlib import Path
from typing import ClassVar, Literal, Optional
from pydantic import BaseModel
from parrot.conf import SKILL_MAX_TOKENS  # NEW here; lazy import inside resolver only
from typing import Literal
from typing import Optional
from .models import SkillTokenLimitError
import pytest
from parrot.skills.models import SkillDefinition, SkillTokenLimitError
from parrot.skills.parsers import parse_skill_file, parse_skill_directory, resolve_skill_max_tokens
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/skills/models.py:68 — SkillDefinition
class SkillDefinition(BaseModel):
# packages/ai-parrot/src/parrot/skills/parsers.py:55 — _count_tokens
def _count_tokens(text: str) -> int:
# packages/ai-parrot/src/parrot/skills/parsers.py:69 — parse_skill_file
def parse_skill_file(file_path: Path) -> SkillDefinition:
# packages/ai-parrot/src/parrot/skills/parsers.py:155 — parse_skill_directory
def parse_skill_directory(skill_dir: Path) -> SkillDefinition:
```

### Does NOT Exist

- SKILL_MAX_TOKENS and resolve_skill_max_tokens are new in this task.
- SkillLoadReject, SkillLoadReport and SkillTokenLimitError do not exist yet.
- No singular trigger frontmatter key or per-skill limit override exists.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/conf.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/skills/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/skills/parsers.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/skills/test_token_limit.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_skill_definition.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/models.py#SkillDefinition",
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#_count_tokens",
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#parse_skill_file",
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#parse_skill_directory"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Independent: defines parser limits and report models; no files overlap other root tasks.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Add config and typed models first because parser consumers need a stable exception/report shape.
2. Move enforcement into the parser because only parsing receives an effective per-agent limit.
3. Update old expectations and run focused regressions because removing the validator changes public construction semantics.

### `packages/ai-parrot/src/parrot/conf.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `AGENTS_DIR = config.get("AGENTS_DIR", fallback=BASE_DIR.joinpath("agents"))` — occurrences: **1**; `packages/ai-parrot/src/parrot/conf.py` lines 190.

```python
# MODIFY anchor: AGENTS_DIR = config.get("AGENTS_DIR", fallback=BASE_DIR.joinpath("agents"))
# occurrences: 1; verified at packages/ai-parrot/src/parrot/conf.py:190
# AFTER the complete AGENTS_DIR initialization block:
SKILL_MAX_TOKENS: int = config.getint("SKILL_MAX_TOKENS", fallback=1500)
```

**Why**: Keep deployment configuration alongside agent directory configuration; do not make the parser import it eagerly.

### `packages/ai-parrot/src/parrot/skills/models.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    MAX_TOKENS: ClassVar[int] = 1000` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/models.py` lines 102.
- Anchor `    def validate_token_count(cls, v: int) -> int:` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/models.py` lines 106.

```python
# MODIFY anchor:     MAX_TOKENS: ClassVar[int] = 1000
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/models.py:102
from typing import Literal

# IN SkillDefinition: replace MAX_TOKENS; remove its token_count validator.
MAX_TOKENS: ClassVar[int] = 1500

class SkillTokenLimitError(ValueError):
    """A parsed skill body exceeds the effective limit."""
    def __init__(self, name: str, token_count: int, max_tokens: int) -> None:
        self.name = name
        self.token_count = token_count
        self.max_tokens = max_tokens
        super().__init__(f"Skill body exceeds {max_tokens} token limit ({token_count} tokens)")

class SkillLoadReject(BaseModel):
    """One rejected file with an inspectable reason."""
    path: Path
    name: str | None = None
    reason: Literal["token_limit", "invalid"]
    detail: str
    token_count: int | None = None
    max_tokens: int | None = None

class SkillLoadReport(BaseModel):
    """Agent/view discovery result at the effective body limit."""
    max_tokens: int
    loaded: list[str]
    rejected: list[SkillLoadReject]
# FILL IN: remove field_validator import only if no remaining use exists.
```

**Why**: The model cannot know an agent limit; the parser owns rejection and exposes structured evidence.

### `packages/ai-parrot/src/parrot/skills/parsers.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `def parse_skill_file(file_path: Path) -> SkillDefinition:` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/parsers.py` lines 69.
- Anchor `def parse_skill_directory(skill_dir: Path) -> SkillDefinition:` — occurrences: **1**; `packages/ai-parrot/src/parrot/skills/parsers.py` lines 155.

```python
# MODIFY anchor: def parse_skill_file(file_path: Path) -> SkillDefinition:
# occurrences: 1; verified at packages/ai-parrot/src/parrot/skills/parsers.py:69
from typing import Optional
from .models import SkillTokenLimitError

def resolve_skill_max_tokens(explicit: Optional[int] = None) -> int:
    """Resolve explicit, deployment or class default; require a positive integer."""
    # FILL IN: lazy parrot.conf import; catch ImportError only; reject bool/non-int/<=0.
    raise NotImplementedError

def parse_skill_file(file_path: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition:
    """Parse a skill, rejecting bodies above the effective limit."""
    # FILL IN: preserve existing parsing; resolve before IO; count once and raise
    # SkillTokenLimitError(name, token_count, limit) only when count > limit.
    raise NotImplementedError

def parse_skill_directory(skill_dir: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition:
    """Parse SKILL.md with the same limit and retain assets_dir."""
    # FILL IN: forward max_tokens to parse_skill_file; keep existing path checks.
    raise NotImplementedError
```

**Why**: Keep parser configuration lazy so importing skills cannot initialize application configuration or fetch tokenizer data.

### `packages/ai-parrot/tests/skills/test_token_limit.py` (CREATE)

```python
"""FEAT-910 focused regression tests."""
from pathlib import Path
import pytest
from parrot.skills.models import SkillDefinition, SkillTokenLimitError
from parrot.skills.parsers import parse_skill_file, parse_skill_directory, resolve_skill_max_tokens


def test_default_limit_is_1500(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError


def test_limit_from_conf_and_explicit(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError


def test_model_no_longer_validates_tokens(tmp_path: Path) -> None:
    """Verify the behavior specified in this task's test matrix."""
    # FILL IN: fixtures, operation and assertions from the named test matrix row.
    raise NotImplementedError
```

**Why**: Measure exact 1500/1501 boundaries with the real local encoder; inject token counts only for focused config cases.

### `packages/ai-parrot/tests/unit/test_skill_definition.py` (MODIFY)

Verified with `grep -F -c` (line numbers refreshed at task generation):

- Anchor `    def test_token_limit_exceeded(self):` — occurrences: **1**; `packages/ai-parrot/tests/unit/test_skill_definition.py` lines 45.

```python
# MODIFY anchor:     def test_token_limit_exceeded(self):
# occurrences: 1; verified at packages/ai-parrot/tests/unit/test_skill_definition.py:45
# REPLACE TestSkillDefinition.test_token_limit_exceeded with:
def test_model_no_longer_validates_tokens(self) -> None:
    """Direct model construction is independent of parser limits."""
    skill = SkillDefinition(
        name="big", description="Large direct model", triggers=["/big"],
        template_body="body", token_count=5000, file_path=Path("big.md"),
    )
    assert skill.token_count == 5000
# FILL IN: keep other model/parser regressions and use canonical parrot.skills imports.
```

**Why**: Replace the obsolete model-validation expectation without weakening required-field checks.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/conf.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/skills/models.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/src/parrot/skills/parsers.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/skills/test_token_limit.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/unit/test_skill_definition.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] Default 1500 parses, 1501 raises the typed error with measured count and limit; 1400/1600 examples agree.
- [ ] Explicit > deployment > default precedence works; non-positive and non-integer values fail clearly.
- [ ] Direct SkillDefinition(token_count=5000) succeeds; composite assets and metadata remain intact.
- [ ] Error text remains "Skill body exceeds {max_tokens} token limit ({token_count} tokens)".
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_token_limit.py packages/ai-parrot/tests/unit/test_skill_definition.py packages/ai-parrot/tests/skills/test_parser_lazy_encoding.py -q`

## Test Specification

- test_default_limit_is_1500: exact boundary, larger rejection and informative attributes/message.
- test_limit_from_conf_and_explicit: lazy fallback on ImportError, no swallowing invalid configured values, explicit override.
- test_model_no_longer_validates_tokens: model accepts large counts; composite parser still enforces the limit.
- Regression: retain owner, suggestions, procedure, global_only and lazy-tokenizer behavior.



## Agent Instructions

1. Use `$sdd-start TASK-5758`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note


- Task: TASK-5758
- Feature: skill-token-limit-and-trigger-caching
- Implementation SHA: e9fbaf4bfe86134301da637f539cba5cc937e0b7
- Closed at (UTC): 2026-11-30T21:52:49+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 313s · Tokens: n/a |
