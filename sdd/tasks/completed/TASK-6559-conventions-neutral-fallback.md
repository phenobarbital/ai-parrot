# TASK-6559: Neutral conventions block for repositories without .agent/rules

**Feature**: FEAT-1042 — repositories without their own rules stop receiving ai-parrot's conventions
**Spec**: `sdd/specs/flows-conventions-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:0be45daf142f` (ledger, severity major) — "Downstream repos get ai-parrot's own codebase conventions"

---

## Context

When `<cwd>/.agent/rules/codebase-conventions.md` is missing, `load_project_conventions(cwd)`
returns the package copy, which is ai-parrot's own rule file. That text ends up in
`AGENTS.md`/`GEMINI.md` and in every external `sdd-coder` prompt of any other repository. This
task implements spec Module 1 (§2 "Loader").

---

## Scope

**Ladder**: R7 · reuses the `load_project_conventions` loop (conventions.py:54) and `logging` · est. 12 LOC

- Add `_logger` and `_NEUTRAL_RULE`, with the exact text of spec §2.
- In the missing-file branch: when `cwd` is not `None`, use
  `_NEUTRAL_RULE.format(path=f"{RULES_DIRNAME}/{name}.md")` and log one WARNING. When `cwd` is
  `None`, keep `_package_rule(name)`.
- Update the docstring as in the spec skeleton.
- Correct the `_PACKAGE_CONVENTION_KEY` comment in `checkpoint.py` (comment only).
- Replace `test_conventions_fall_back_to_package_copy` with the three M1 tests of spec §4.

**NOT in scope**: installer/doctor (TASK-6560); the wiki (TASK-6561); what `checkpoint.py` hashes;
the `design_research` prompt (`issue:3e32351156d7`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/conventions.py` | MODIFY | Neutral branch, constant, logger, docstring |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py` | MODIFY | Correct the `_PACKAGE_CONVENTION_KEY` comment |
| `packages/ai-parrot/tests/flows/test_conventions.py` | MODIFY | Replace the fallback test with the 3 M1 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import logging  # stdlib — the module must stay stdlib-only
from parrot.flows.conventions import CODER_RULE_NAMES, load_project_conventions  # tests — verified: test_conventions.py:12
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/conventions.py
CODER_RULE_NAMES: tuple[str, ...] = ("codebase-conventions",)  # line 16
RULES_DIRNAME: str = ".agent/rules"  # line 17
_SEPARATOR: str = "\n\n---\n\n"  # line 21
def _package_rule(name: str) -> str:  # line 49
def load_project_conventions(cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES) -> str:  # line 54
    # body lines 69-81: `text = None`; repo copy when cwd given and file exists (74-77);
    # `if text is None:` (78) → `text = _package_rule(name)` (79); heading + strip (80); join (81)

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py:104-111 — comment above
# `_PACKAGE_CONVENTION_KEY = "package:parrot.flows/_rules_data/codebase-conventions.md"`
```

### Does NOT Exist
- ~~A `fallback=` parameter on `load_project_conventions`~~: do not add one; the signature stays.
- ~~A neutral rule constant~~: this task adds `_NEUTRAL_RULE`.
- ~~`parrot.flows.dev_loop` imports in `conventions.py`~~: forbidden.
  `test_conventions_module_is_import_light` (test_conventions.py:58) guards it.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/conventions.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/test_conventions.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#load_project_conventions"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- With the rule file present, the output must be byte-identical to today's (AC2). With
  `cwd=None` it stays the package copy.
- Keep the heading `## Project rule: <name>` and `_SEPARATOR`, so the AGENTS.md block keeps its
  shape.
- Log exactly one WARNING per missing rule per call (AC3).

---

## Implementation Blueprint

### Steps (in order)
1. Add `import logging` and the two module constants. *Why*: spec §2 fixes the text, and
   `logging` keeps the module stdlib-only.
2. Change the missing-file branch. *Why*: G1 says never ai-parrot's rules when a repository is
   given.
3. Update the docstring. *Why*: the contract changed.
4. Correct the checkpoint comment. *Why*: it now describes behaviour that no longer exists.
5. Replace the old fallback test with the three M1 tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/conventions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'import os' conventions.py)
# BEFORE — insert above `import os` (verified: conventions.py:10)
import logging
# occurrences: 1 (verified: grep -cF '_SEPARATOR: str = "\n\n---\n\n"' conventions.py)
# AFTER — insert below `_SEPARATOR: str = "\n\n---\n\n"` (verified: conventions.py:21)
_NEUTRAL_RULE: str = (
    "This repository has no `{path}`. Follow the team conventions in `sdd/CONVENTIONS.md` and the "
    "repository's own agent instructions (`CLAUDE.md`, `AGENTS.md`), and match the code around the "
    "lines you change."
)
_logger = logging.getLogger(__name__)

# occurrences: 1 (verified: grep -c '            text = _package_rule(name)' conventions.py)
# REPLACE `            text = _package_rule(name)` (verified: conventions.py:79) inside `if text is None:` with:
            if cwd is None:
                text = _package_rule(name)
            else:
                path = f"{RULES_DIRNAME}/{name}.md"
                _logger.warning("%s missing in %s; using the neutral conventions block", path, cwd)
                text = _NEUTRAL_RULE.format(path=path)
# FILL IN: rewrite the docstring (conventions.py:59-68) with the spec §3 Module 1 skeleton text — bounded by AC1/AC2
```
**Why this shape**: the neutral text keeps the heading and the separator, so callers and
parity tests see the same structure. `_package_rule` stays the `cwd=None` answer (G3).

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/checkpoint.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '#: package (`parrot/flows/_rules_data/`): the fallback' checkpoint.py)
# REPLACE the comment lines checkpoint.py:104-110 (keep `_PACKAGE_CONVENTION_KEY = ...` at :111 untouched) with:
#: `convention_hashes` key of the copy shipped INSIDE the installed ai-parrot
#: package (`parrot/flows/_rules_data/`). `load_project_conventions` returns it
#: only when called without a working directory; a worktree without
#: `.agent/rules/` gets a neutral block instead (FEAT-1042). Always bound, as an
#: extra binding on the conventions in force. Not a path: `_read_convention_bytes`
#: resolves it through `importlib.resources`, never against the worktree.
```
**Why**: a comment-only fix; the hashing does not change (spec Non-Goals).

### `packages/ai-parrot/tests/flows/test_conventions.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_conventions_fall_back_to_package_copy(tmp_path):' test_conventions.py)
# REPLACE the whole test at test_conventions.py:31-36 with:
def test_conventions_without_repo_rule_use_neutral_block(tmp_path):
    """A repository without .agent/rules gets the neutral block, never ai-parrot's rules."""
    out = load_project_conventions(tmp_path)
    assert "## Project rule: codebase-conventions" in out
    # FILL IN: assert the neutral text (`.agent/rules/codebase-conventions.md`, `sdd/CONVENTIONS.md`) is present
    #   and "AI-Parrot" / "uv workspace" are absent — bounded by AC1


def test_conventions_without_cwd_use_package_copy():
    """No working directory: still the package copy."""
    assert "AI-Parrot codebase conventions" in load_project_conventions(None)


def test_conventions_missing_rule_logs_warning(tmp_path, rules_worktree, caplog):
    """One WARNING for a missing rule; none when the rule exists."""
    # FILL IN: caplog.at_level(logging.WARNING, logger="parrot.flows.conventions"); call with tmp_path → 1 record
    #   naming `.agent/rules/codebase-conventions.md`; clear; call with rules_worktree → 0 records — bounded by AC3
```
**Why**: the old test asserted the bug (the same package text for `None` and a repository
without rules). The `rules_worktree` fixture already exists (test_conventions.py:18).
`import logging` goes in the test file's imports.

### FILL IN checklist
- [ ] `conventions.py::load_project_conventions` docstring; bounded by the spec skeleton
- [ ] `test_conventions.py` neutral-text asserts; bounded by AC1
- [ ] `test_conventions.py` warning test body; bounded by AC3

---

## Acceptance Criteria

- [ ] Spec AC1, AC2 and AC3 hold.
- [ ] `test_coding_agents.py` and `test_rules_parity.py` still pass unchanged.
- [ ] `ruff check` is clean on the three files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/test_conventions.py -q`
- `pytest packages/ai-parrot/tests/test_coding_agents.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_rules_parity.py -q`

---

## Test Specification

See spec §4 Unit Tests, M1 rows, and the blueprint above.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug flows-conventions-fixes --feature-id FEAT-1042`).
2. Re-run each blueprint `grep -c`; on a count of 0, stop and report drift.
3. Set `in-progress` in `sdd/tasks/index/flows-conventions-fixes.json`; commit only that file.
4. Implement, complete every FILL IN, run the Validation Commands and `ruff check`.
5. Commit only this task's three files; close with `parrot sdd task close TASK-6559 flows-conventions-fixes verified`.

---

## Completion Note


- Task: TASK-6559
- Feature: flows-conventions-fixes
- Implementation SHA: fdae00fd051a405c77ae2d2f9d402932724cd8c5
- Closed at (UTC): 2026-12-17T14:45:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: opus · Backend: native · Model: opus · Attempts: 1 · Duration: ~1m · Tokens: n/a (attempt captured on missing ruff, adopted via recovery review, merged after ruff installed) |
