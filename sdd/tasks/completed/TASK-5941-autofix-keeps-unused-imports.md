# TASK-5941: Engine lint autofix keeps unused imports (F401)

**Feature**: FEAT-946 — Engine lint autofix keeps unused imports (F401)
**Spec**: `sdd/specs/sdd-coder-lint-fixes.spec.md`
**Discovered-from**: `issue:681bedd01be1`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Ledger issue `issue:681bedd01be1` (major, bug): the sdd-coder engine's per-task lint pass runs
`ruff check --fix` on every task branch at the merge boundary, before the task-tier validation
gate. Ruff's F401 fix is safe in an ordinary module, so the autofix deletes intentional
re-exports. In FEAT-917 TASK-5779 it removed `RESERVED_TENANT_NAMES` from
`parrot/skills/tenancy.py`. Tests that passed before the autofix failed after it, and the engine
reported `validation_failed` on 3 attempts across 2 models, even though the coders' work was
correct.

This task implements spec §3 Module 1 (the only module). The engine passes the roster's
`LintConfig.autofix_unfixable` (default `["F401"]`) to ruff as `--unfixable`. The import stays in
the file and is still reported as a finding.

---

## Scope

**Ladder**: R6 · reuses ruff's own `--unfixable` option (`packages/ai-parrot/pyproject.toml:887` `ruff>=0.4`) and the `LintConfig` list-field pattern (`models.py:211` `error_select`) · est. 6 LOC

- Add `autofix_unfixable: List[str] = Field(default_factory=lambda: ["F401"])` to `LintConfig`,
  with its `Attributes:` docstring entry.
- In `run_lint_pass`, pass one `--unfixable <code>` pair per configured code to the autofix
  `ruff check --fix` call. An empty list adds no flag.
- Add one sentence to the `lint.py` module docstring: rules in `LintConfig.autofix_unfixable` are
  never auto-fixed, only reported.
- Update `test_merge_autofixes_formats_and_commits` to the new behaviour, and add the four tests
  in spec §4.

**NOT in scope**:
- `/sdd-done` Step 4.5 (`.claude/commands/sdd-done.md` and its twins). It is filed as its own
  ledger issue.
- Re-validating the pre-autofix tree or reverting autofixes (spec §1 Non-Goals).
- Any change to the formatter step, `format_scope`, `error_select`, the findings pass, the commit
  message, or `engine.py`.
- New `LintReport` fields.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `LintConfig.autofix_unfixable` field + docstring entry |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` | MODIFY | `--unfixable` pairs on the autofix call; module docstring sentence |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` | MODIFY | update one test, add four |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
# test_lint.py already imports everything the tests need:
from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine  # verified: test_lint.py:11
from parrot.flows.dev_loop.sdd_coder.lint import detect_formatter, parse_unified_hunks, resolve_bin, run_lint_pass  # verified: test_lint.py:12
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, RosterConfig, RosterSeat  # verified: test_lint.py:13
# models.py already imports what the field needs:
from typing import Any, Dict, List, Literal, Optional, Tuple  # verified: models.py:10
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator  # verified: models.py:13
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py
async def _run(argv: List[str], cwd: str) -> Tuple[int, str, str]  # line 35
async def _ruff_findings(ruff: str, cwd: str, files: List[str], select: Optional[List[str]]) -> Tuple[List[str], str]  # line 93 — unchanged; renders "path:row: CODE message"
async def run_lint_pass(cwd: str, changed: List[str], *, config: LintConfig, commit_message: str, diff_base: Optional[str] = None) -> LintReport  # line 215
#   if config.autofix:                                                              # line 244
#       await _run([ruff, "check", "--fix", "--exit-zero", "--quiet", *py_files], cwd)  # line 245

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py
class LintConfig(BaseModel):  # line 191; docstring Attributes block lines 194-206
    autofix: bool = True  # line 209
    formatter: LintFormatter = "auto"  # line 210
    error_select: List[str] = Field(default_factory=lambda: ["E9", "F63", "F7", "F82"])  # line 211
    format_scope: Literal["changed-lines", "file"] = "changed-lines"  # line 212
class LintReport(BaseModel):  # line 215 — formatter, fixed_files, commit, errors, residual_count, residual, tool_error

# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py
pytestmark = pytest.mark.skipif(resolve_bin("ruff") is None, reason="ruff not installed")  # line 15
async def _git(*args: str, cwd: Path) -> tuple[int, str, str]  # line 18
async def _write_and_commit(repo: Path, filename: str, content: str, message: str) -> None  # line 26
_RUFF_CFG = '[lint]\nselect = ["F401", "E9", "F63", "F7", "F82"]\n[format]\nquote-style = "double"\n'  # line 35
async def test_merge_autofixes_formats_and_commits(git_sandbox_feature, noop_probe)  # line 52
#   line 61: writes "import os\nx = {'a':1}\n" to pkg/t1.py
#   line 69: assert result.lint.errors == [] and result.lint.residual_count == 0
#   line 70: assert (worktree / "pkg/t1.py").read_text() == 'x = {"a": 1}\n'
async def _repo_with_unclean_base(tmp_path: Path, config_name: str, config_text: str) -> tuple[Path, str]  # line 220 — repo-init pattern to copy
```

### Does NOT Exist
- ~~`LintConfig.autofix_unfixable`~~ — this task adds it (`git grep -n unfixable -- packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/` → no hit).
- ~~`LintConfig.unfixable`~~ / ~~`LintConfig.fixable`~~ — not fields; the name is `autofix_unfixable`.
- ~~`LintReport.kept_imports`~~ / ~~`LintReport.unfixed`~~ — no new report fields; the kept import shows up in `residual` (or `errors`).
- ~~`ruff check --unfixable` replacing the repo's `lint.unfixable`~~ — ruff adds the CLI codes to the repo setting (checked on ruff 0.17.4).
- ~~a helper fixture that builds a bare git repo~~ in `conftest.py` — the tests build it inline, like `_repo_with_unclean_base`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py#test_merge_autofixes_formats_and_commits"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
```python
# models.py — the field mirrors error_select (line 211): plain List[str] with a default_factory.
error_select: List[str] = Field(default_factory=lambda: ["E9", "F63", "F7", "F82"])
```

### Key Constraints
- One `--unfixable` flag per code, never a comma-joined value, so the argv is the same on every
  ruff version.
- `LintConfig(autofix_unfixable=[])` must produce exactly today's argv.
- Do not touch `_ruff_findings` or the findings pass. It runs `--no-fix`, which is how the kept
  F401 gets reported (AC2).
- `black` (line length 120) and `ruff check` must be clean on the three files.
- Run tests with `PYTHONPATH=<worktree>/packages/ai-parrot/src`. The shared venv is
  editable-installed against the main checkout.

### References in Codebase
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py:220` (`_repo_with_unclean_base`) — throwaway repo pattern
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py:257` (`test_file_added_by_the_task_is_formatted_whole`) — direct `run_lint_pass` call with `diff_base`

---

## Implementation Blueprint

### Steps (in order)
1. Add the `autofix_unfixable` field and its docstring entry to `LintConfig` — *why*: the rule
   set is roster policy next to `error_select` (spec G3).
2. Build the `--unfixable` pairs in `run_lint_pass` and splice them into the autofix argv — *why*:
   this is the one call that deleted the re-export (spec G1).
3. Add the module docstring sentence — *why*: the docstring says the pass runs `ruff check --fix`,
   and readers need to know some rules are excluded.
4. Update `test_merge_autofixes_formats_and_commits`, then add the four new tests — *why*: the old
   test encoded F401 removal, and the new ones prove AC1–AC4.
5. Run the validation command, `ruff check` and `black --check` on the three files.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    format_scope: Literal\["changed-lines", "file"\] = "changed-lines"' models.py)
# AFTER — insert below `    format_scope: Literal["changed-lines", "file"] = "changed-lines"` (verified: models.py:212)
    autofix_unfixable: List[str] = Field(default_factory=lambda: ["F401"])
```
```python
# occurrences: 1 (verified: grep -c 'task added are always formatted whole (FEAT-702).' models.py)
# AFTER — insert below `            task added are always formatted whole (FEAT-702).` (verified: models.py:206)
        autofix_unfixable: Ruff rule codes the autofix passes as ``--unfixable``; ruff adds them to
            the repository's own ``lint.unfixable`` and never fixes them, but they are still reported
            as findings. ``F401`` by default: in an ordinary module ruff's safe fix deletes
            intentional re-exports (issue:681bedd01be1). ``[]`` restores the old behaviour.
```
**Why**: the docstring entry goes last in the `Attributes:` block, after `format_scope`, so its
order matches the field order.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'await _run(\[ruff, "check", "--fix", "--exit-zero", "--quiet", \*py_files\], cwd)' lint.py)
# REPLACE `        await _run([ruff, "check", "--fix", "--exit-zero", "--quiet", *py_files], cwd)` (verified: lint.py:245) WITH
        # Never-autofixed rules (F401 by default: its fix deletes intentional re-exports) stay reported below.
        unfixable = [arg for code in config.autofix_unfixable for arg in ("--unfixable", code)]
        await _run([ruff, "check", "--fix", "--exit-zero", "--quiet", *unfixable, *py_files], cwd)
```
```python
# occurrences: 1 (verified: grep -c 'What remains is reported, never blocking' lint.py)
# REPLACE the module docstring lines 3-5 so the first paragraph reads:
Formatting and auto-fixable lint are mechanical, so the engine runs them at the merge
boundary instead of spending coder-LLM turns on them: ``ruff check --fix`` plus the repo's
declared formatter over the task's changed ``.py`` files, committed on the attempt branch.
Rules in ``LintConfig.autofix_unfixable`` (F401 by default) are never auto-fixed, only reported.
What remains is reported, never blocking — correctness findings (``LintConfig.error_select``)
go to the orchestrator to fix, style residue is left for the single full pass in ``/sdd-done``.
```
**Why**: the flags come before the file operands, like the existing options. An empty list
splices nothing.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -n, lines 69 and 70)
# REPLACE line 69 and line 70 of test_merge_autofixes_formats_and_commits WITH
    assert result.lint.errors == [] and result.lint.residual_count == 1
    assert any(r.startswith("pkg/t1.py:1:") and "F401" in r for r in result.lint.residual)
    assert (worktree / "pkg/t1.py").read_text() == 'import os\nx = {"a": 1}\n'
```
```python
# APPEND at the end of the file (after test_file_added_by_the_task_is_formatted_whole)

# --- FEAT-946: the autofix never applies F401 (intentional re-exports survive) -------------


async def _repo_with_python_file(tmp_path: Path, ruff_cfg: str, content: str) -> Path:
    """A throwaway repo whose HEAD commits ``ruff.toml`` and ``t.py`` with ``content``."""
    repo = tmp_path / "repo"
    repo.mkdir()
    assert (await _git("init", "-q", "-b", "main", cwd=repo))[0] == 0
    await _git("config", "user.email", "test@example.com", cwd=repo)
    await _git("config", "user.name", "Test", cwd=repo)
    await _write_and_commit(repo, "ruff.toml", ruff_cfg, "ruff config")
    await _write_and_commit(repo, "t.py", content, "add t.py")
    return repo


def test_lint_config_autofix_unfixable_default():
    assert LintConfig().autofix_unfixable == ["F401"]


async def test_autofix_keeps_unused_import_and_reports_it(tmp_path):
    repo = await _repo_with_python_file(tmp_path, _RUFF_CFG, "from os import path\nx = {'a':1}\n")
    report = await run_lint_pass(str(repo), ["t.py"], config=LintConfig(), commit_message="style")
    # FILL IN: assert t.py == 'from os import path\nx = {"a": 1}\n', report.commit is set,
    #          report.tool_error == "", and an "t.py:1:" F401 entry is in report.residual — bounded by AC1, AC2


async def test_autofix_unfixable_empty_restores_removal(tmp_path):
    # FILL IN: same repo and content, LintConfig(autofix_unfixable=[]) → "from os import path" is gone
    #          and no F401 entry remains in report.residual — bounded by AC3


async def test_autofix_unfixable_keeps_repo_unfixable(tmp_path):
    cfg = '[lint]\nselect = ["F401", "F541"]\nunfixable = ["F541"]\n'
    # FILL IN: t.py = 'from os import path\ny = f"a"\n'; default LintConfig() → the file is unchanged
    #          (both the import and the f prefix stay) — bounded by AC4
```
**Why**: `diff_base` is left out, so the formatter runs on the whole file. The file is only two
lines, and the assertions stay independent of `format_scope`. `cfg` in the last test has no
`[format]` table, so `detect_formatter` returns `"none"` and the formatter cannot touch the file.

### FILL IN checklist
- [ ] `test_autofix_keeps_unused_import_and_reports_it` assertions — bounded by AC1, AC2
- [ ] `test_autofix_unfixable_empty_restores_removal` body — bounded by AC3
- [ ] `test_autofix_unfixable_keeps_repo_unfixable` body — bounded by AC4

---

## Acceptance Criteria

- [ ] AC1: with the default `LintConfig`, an import its module does not use survives `run_lint_pass` and `engine.merge`.
- [ ] AC2: that import is reported as an F401 finding in `LintReport.residual`; formatting and other safe fixes still apply; the pass never raises or blocks.
- [ ] AC3: `LintConfig(autofix_unfixable=[])` removes the import as before.
- [ ] AC4: the repository's own `lint.unfixable` rules stay unfixed.
- [ ] AC5: `ruff check` and `black --check` report nothing on the three files; the validation command passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py -q`

---

## Test Specification

See the `test_lint.py` blueprint block above and spec §4. The new tests are module-level `async def`
functions (the module already runs under pytest-asyncio auto mode), skipped with the module when
ruff is missing.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-lint-fixes --feature-id FEAT-946`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/sdd-coder-lint-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands
8. **Commit the code** — stage only the three files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5941 sdd-coder-lint-fixes verified`
   from inside the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: Claude Opus 5.5 (`/sdd-fix fixgroup:c6a10f0964df`, `agent:sdd-fix:1910d5a2`)
**Date**: 2026-12-03
**Notes**: `LintConfig.autofix_unfixable` (default `["F401"]`) is passed to the engine autofix as one
`--unfixable <code>` pair per code (`lint.py`), documented in the `LintConfig` and module docstrings.
`test_merge_autofixes_formats_and_commits` now expects the import to be kept and reported (residual_count 1).
Four new tests cover the default, the kept-and-reported import, `[]` restoring removal, and the repo's own
`unfixable` staying in force. Validation: `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py`
15 passed (with `PYTHONPATH=packages/ai-parrot/src`); `test_engine_validation_gate.py` 19 passed; ruff and
black (120) clean on the three files. Mutation check: dropping `*unfixable` from the argv makes
`test_merge_autofixes_formats_and_commits`, `test_autofix_keeps_unused_import_and_reports_it` and
`test_autofix_unfixable_keeps_repo_unfixable` fail; restoring it makes them pass.

**Review (independent Claude code-review subagent, neutral brief; no codex run)** — verdict "approved with notes":
- CONFIRM: the autofix return code was discarded, so an unknown code in `autofix_unfixable` (ruff exit 2, no fix
  applied at all) looked like a clean run. Fixed in `f609a97c86`: a non-0/1 exit is recorded in
  `LintReport.tool_error` (never blocking); `test_autofix_unknown_unfixable_code_is_reported` covers it (mutation-checked).
  The suggested "retry without `--unfixable`" was REJECTED: it would apply the F401 fix this feature exists to prevent.
- REJECT (already tracked): `/sdd-done` Step 4.5 copies still run `ruff check --fix` without `--unfixable F401` — spec §1
  Non-Goal, filed as `issue:e7e18355e74a`.
- REJECT (out of scope): ruff's F811 fix still removes a *duplicate* import; it is a different rule and a rare re-export form.
- REJECT (by design): `LintReport.residual` is capped at 50 entries; `residual_count` keeps the total.
- Test gap answered by probe, not by a test: with a repo `fixable = ["ALL"]` and top-level `unsafe-fixes = true`,
  `--unfixable F401` still keeps the import in both a module and a package `__init__.py` (ruff 0.17.4; the control run
  without the flag removes it).
Final validation: `test_lint.py` 16 passed; ruff and black clean.

**Deviations from spec**: the expected file text in the two "import kept" tests is
`'<import>\n\nx = {"a": 1}\n'`, not `'<import>\nx = {"a": 1}\n'` as the spec §4 / blueprint wrote:
`ruff format` inserts the blank line after an import block, which only shows now that the import survives.
One redundant residual assertion from the blueprint was dropped in favour of the explicit `t.py:1:` F401 check.
