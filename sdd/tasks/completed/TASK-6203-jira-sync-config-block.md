# TASK-6203: `jira` block in `sdd/config.json` (`JiraSyncSettings`)

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2. The sync needs a Jira project, issue types, done statuses and a label prefix. `SddConfig`
rejects unknown keys (`extra="forbid"`), so the `jira` block is a schema change. This repository commits
`"jira": {"project": "NAV"}` and keeps every default (spec §8 Q1, Q2).

---

## Scope

**Ladder**: R7 · reuses `SddConfig` + the `ProcedureSettings` sub-model pattern (`sdd/config.py:25`, `:48`) · est. 30 LOC

- Add `JiraSyncSettings` and the optional `SddConfig.jira` field.
- Add `"jira": {"project": "NAV"}` to this repository's `sdd/config.json`.
- Add tests to `packages/ai-parrot/tests/sdd/test_config.py`.

**NOT in scope**: reading the block (TASK-6205…6208), credentials (they stay in `JIRA_*` env/navconfig),
cross-validation with `issue_tracker` / `jira_host`, `write_default_config`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | `JiraSyncSettings`, `SddConfig.jira` |
| `sdd/config.json` | MODIFY | add the `jira` block |
| `packages/ai-parrot/tests/sdd/test_config.py` | MODIFY | four tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator
#   already imported — verified: packages/ai-parrot/src/parrot/sdd/config.py:13
# test file — verified: packages/ai-parrot/tests/sdd/test_config.py:5-13, :15-29
import json
from pathlib import Path
import pytest
from pydantic import ValidationError
from parrot.sdd.config import SddConfig, SddConfigError, default_sdd_config, load_sdd_config
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/config.py
import json / import os / import shlex / import subprocess        # lines 5-8 — there is NO `import re`
class ProcedureSettings(BaseModel):                                # line 25
    model_config = ConfigDict(extra="forbid")                      # the sub-model pattern to copy
    @field_validator("skill_directories")
    @classmethod
    def _relative_skill_directories(cls, values: list[str]) -> list[str]: ...
class SddConfig(BaseModel):                                        # line 48
    model_config = ConfigDict(extra="forbid")
    issue_tracker: Literal["jira", "none"] = "none"                # line 58
    jira_host: str | None = None                                   # line 59
    procedure: ProcedureSettings | None = None                     # line 68
    fix_max_workers: int = Field(default=3, ge=1)                  # line 70 (last field)
def default_sdd_config() -> SddConfig:                             # line 123
def load_sdd_config(root: Path | None = None) -> SddConfig:        # line 305; reads <root>/sdd/config.json,
                                                                   #   raises SddConfigError on invalid content

# sdd/config.json line 6:   "jira_host": "trocglobal.atlassian.net",

# packages/ai-parrot/tests/sdd/test_config.py
#   import block `from parrot.sdd.config import (` at lines 15-29; `    LEGACY_WORKTREE_ROOT,` at line 18
def test_ledger_destination_follows_base_branch_unless_set() -> None:   # line 215
def _git_repo(tmp_path: Path) -> Path:                                  # line 224
```

### Does NOT Exist
- ~~`SddConfig.jira`~~, ~~`JiraSyncSettings`~~ — created here.
- ~~`SddConfig.jira_project`~~, ~~`SddConfig.jira_sync`~~ — the field is named `jira`.
- ~~an `epic_fields` / `epic_name_field` setting~~ — not needed (spec §8 Q2); do not add it.
- ~~secrets in the block~~ — no token, user or URL field.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/config.py", "action": "MODIFY"},
    {"path": "sdd/config.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_config.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#SddConfig",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#ProcedureSettings",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#load_sdd_config"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Field names and defaults are fixed by spec §2 and §3 Module 2. Do not rename or add fields.
- `sdd/config.json` must stay valid JSON; add one line, do not reformat the file.
- New tests go **above** `def _git_repo` (never at the end of the file).

---

## Implementation Blueprint

### Steps (in order)
1. Add `import re` and the `JiraSyncSettings` model — *why*: the label-prefix validator needs a regex and the model must exist before `SddConfig` references it.
2. Add the `jira` field to `SddConfig` — *why*: `extra="forbid"` rejects the block otherwise.
3. Add the block to `sdd/config.json` — *why*: spec §8 Q1 fixes this repository's values.
4. Add the tests and run them — *why*: the repository's own config must still load.

### `packages/ai-parrot/src/parrot/sdd/config.py` (MODIFY)
```python
# 1) occurrences: 1 (verified: grep -cx 'import shlex' config.py)
# BEFORE — insert above `import shlex` (verified: config.py:7)
import re

# 2) occurrences: 1 (verified: grep -c 'class SddConfig(BaseModel):' config.py)
# BEFORE — insert above `class SddConfig(BaseModel):` (verified: config.py:48), two blank lines around
class JiraSyncSettings(BaseModel):
    """Ledger -> Jira sync settings (``sdd/config.json`` key ``jira`` — FEAT-986). No secrets here."""

    model_config = ConfigDict(extra="forbid")

    #: Jira project key that receives the Epics and Tasks.
    project: str
    epic_issue_type: str = "Epic"
    task_issue_type: str = "Task"
    #: ``"parent"``, or an Epic Link custom field id such as ``"customfield_10014"``.
    parent_field: str = "parent"
    #: Statuses tried in order to finish a Task.
    done_statuses: list[str] = Field(default_factory=lambda: ["Done"])
    #: Statuses for a superseded issue; ``None`` means ``done_statuses``.
    superseded_statuses: list[str] | None = None
    unassigned_epic_title: str = "Ledger — unassigned"
    #: Prefix of the dedupe labels (Jira labels take no spaces).
    label_prefix: str = "ledger"

    @field_validator("project")
    @classmethod
    def _project_key(cls, value: str) -> str:
        """Require a non-blank project key; upper-case it."""
        # FILL IN: strip; ValueError("project must not be blank") when empty; return upper-cased. Bounded by AC12.

    @field_validator("done_statuses", "superseded_statuses")
    @classmethod
    def _status_list(cls, values: list[str] | None) -> list[str] | None:
        """Require at least one non-blank status when the list is given."""
        # FILL IN: None passes through; empty list or any blank entry -> ValueError; return stripped entries.

    @field_validator("label_prefix")
    @classmethod
    def _label_prefix(cls, value: str) -> str:
        """Require ``[A-Za-z0-9_-]+``."""
        # FILL IN: re.fullmatch(r"[A-Za-z0-9_-]+", value) or ValueError naming the value.

# 3) occurrences: 1 (verified: grep -c '    fix_max_workers: int = Field(default=3, ge=1)' config.py)
# AFTER — insert below `    fix_max_workers: int = Field(default=3, ge=1)` (verified: config.py:70)
    #: FEAT-986 — ledger -> Jira sync settings; ``None`` means the sync is not configured.
    jira: JiraSyncSettings | None = None
```
**Why this shape**: mirrors `ProcedureSettings` (own `extra="forbid"`), so a typo inside the block fails loudly.

### `sdd/config.json` (MODIFY)
```json
// occurrences: 1 (verified: grep -c '"jira_host": "trocglobal.atlassian.net",' sdd/config.json)
// AFTER — insert below `  "jira_host": "trocglobal.atlassian.net",` (verified: sdd/config.json:6)
  "jira": {"project": "NAV"},
```
**Why**: every other setting keeps its default (`parent`, `Done` for closed and superseded). The `//` lines are
instructions, not file content.

### `packages/ai-parrot/tests/sdd/test_config.py` (MODIFY)
```python
# 1) occurrences: 1 (verified: grep -c '    LEGACY_WORKTREE_ROOT,' test_config.py)
# BEFORE — insert above `    LEGACY_WORKTREE_ROOT,` (verified: test_config.py:18), inside the parrot.sdd.config import block
    JiraSyncSettings,

# 2) occurrences: 1 (verified: grep -c 'def _git_repo(tmp_path: Path) -> Path:' test_config.py)
# BEFORE — insert above `def _git_repo(tmp_path: Path) -> Path:` (verified: test_config.py:224), two blank lines around
def test_jira_block_defaults() -> None:
    """FEAT-986: only ``project`` is required; every other setting has a default."""
    settings = JiraSyncSettings(project="nav")
    assert settings.project == "NAV"
    assert settings.done_statuses == ["Done"] and settings.superseded_statuses is None
    assert (settings.epic_issue_type, settings.task_issue_type, settings.parent_field) == ("Epic", "Task", "parent")
    assert settings.label_prefix == "ledger"


def test_jira_block_rejects_unknown_key() -> None: ...   # FILL IN: SddConfig.model_validate({"jira": {"project": "NAV", "x": 1}}) raises ValidationError
def test_jira_block_validators() -> None: ...            # FILL IN: blank project, done_statuses=[], label_prefix="a b" each raise ValidationError
def test_config_without_jira_block() -> None: ...        # FILL IN: SddConfig().jira is None; load_sdd_config(Path(__file__).resolve().parents[4]).jira.project == "NAV"
```
**Why**: `parents[4]` is the repository root of the tree under test (`packages/ai-parrot/tests/sdd/test_config.py`),
so the test reads the worktree's own `sdd/config.json`, not the main checkout's.

### FILL IN checklist
- [ ] `config.py::JiraSyncSettings._project_key`, `_status_list`, `_label_prefix` — bounded by AC12
- [ ] `test_config.py` — three test bodies; bounded by spec §4 rows for M2

---

## Acceptance Criteria

- [ ] `SddConfig` accepts the `jira` block and rejects unknown keys inside it (AC12)
- [ ] A config without the block loads with `jira is None` (AC12)
- [ ] `sdd/config.json` carries `"jira": {"project": "NAV"}` and loads (AC12)
- [ ] `ruff check` clean on the two Python files
- [ ] All validation commands pass

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_config.py -q`

---

## Test Specification

The scaffold is the test block in the blueprint above (four tests, three to fill in).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug wikitoolkit-ledger-sync-jira --feature-id FEAT-986`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix them with `PYTHONPATH=packages/ai-parrot/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6203 wikitoolkit-ledger-sync-jira verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6203
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 80e70ec9c542d6667a9628ce39d5436dd65d3ed3
- Closed at (UTC): 2026-12-08T01:46:09+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 245.1s · Tokens: n/a |
