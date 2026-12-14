# TASK-6414: Expose the shared scoped lint policy through the SDD CLI

**Feature**: FEAT-1025 - SDD autofix confined to the delivery diff
**Spec**: `sdd/specs/sdd-lint-diff-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6413
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Consumes TASK-6413's safe run_lint_pass and private invocation deadline mechanism (transitively TASK-6412 LintReport.skipped); creates lint_scope.py and test_lint_scope_contract.py for downstream hook/instruction tasks.

## Context

Implements spec §3 M2 and its corresponding §4 regressions. Create one argparse main(argv: list[str] | None = None) -> int with check/apply verbs, --worktree, required --base, repeatable literal --path, apply-only --commit-message and optional --deadline-s. No widening flag, Git fetch or branch switch.
The specification is authoritative for byte preservation, ownership, report semantics
and the implementation file allowlist.

## Scope

**Ladder**: R7 · reuses `cli.py:247,365` and M1; search N2 in spec §6 · est. ~90 LOC

- Create one argparse main(argv: list[str] | None = None) -> int with check/apply verbs, --worktree, required --base, repeatable literal --path, apply-only --commit-message and optional --deadline-s. No widening flag, Git fetch or branch switch.
- Resolve the supplied base to a commit and merge-base once, with NUL-delimited changed-Python-file discovery when paths are omitted. Reject absolute/traversal/unsafe paths; an explicit unchanged path grants no ownership.
- Load the engine's roster policy through the verified MCP config resolver/loader, not a second YAML parser or by constructing an engine. Derive and validate RosterConfig using SddCoderToolkit.__init__'s mapping. Preserve worktree fallback so standalone lint uses the same shared roster as MCP.
- Use LintConfig defaults only when the sdd-coder roster is absent. Existing malformed/invalid roster is invalid_config with no writes. Preserve autofix, formatter, error_select and autofix_unfixable; force format_scope='changed-lines' and report the exact engine-only file-scope note once.
- Call the existing safe lint pass with TASK-6413's invocation-local deadline transport. check and roster autofix=False must never recover journals or write source/index/commits. Serialize one LintReport JSON document and apply the exact spec exit precedence 1 > 2 > 0.
- Register both verbs lazily in VERBS and add a real lint_scope SCENARIOS entry before downstream assets document the command. Test helper execution from installed wheels without provider credentials.

**NOT in scope**: Provider/engine instantiation, new roster files or parsers, new public config/API beyond main, modifications to loader/engine modules, host assets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py` | CREATE | Packaged check/apply adapter |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Lazy lint verb registration |
| `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` | CREATE | CLI policy, state and exit-code contract tests |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | Foreign-repository lint_scope scenario |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import argparse
import asyncio
import json
from pathlib import Path
import click
import pytest
from parrot.mcp.local_cli import _resolve_root_and_config
from parrot.mcp.toolkit_config import load_toolkits_config
from parrot.flows.dev_loop.sdd_coder.lint import run_lint_pass
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport, RosterConfig
from parrot.flows.dev_loop.procs import run_bounded
from parrot.sdd.cli import VERBS
```

Standard-library imports need no dependency additions. Existing project symbols were
reread during decomposition; dependency-created symbols are explicitly identified below.
Any new private helper import must be verified after its owning dependency lands.

### Existing Signatures to Use

cli.py:247 VERBS maps noun→verb→(packaged module, argv-prefix tuple, help), and _mount at :365 dispatches main. The exact loader is load_toolkits_config(root: Path, config_path: Path | None = None) -> MCPToolkitsConfig at mcp/toolkit_config.py:125; config.toolkits['sdd-coder'].kwargs carries roster/lint. Missing default config returns an empty mapping; malformed YAML/config raises ValueError. Resolve its path with _resolve_root_and_config(cwd: Path, config_path: Path | None, pinned: str | None) -> tuple[Path, Path | None] at mcp/local_cli.py:209, including its _linked_worktree_config fallback. For --worktree, pass the explicit resolved checkout and no unrelated project pin. SddCoderToolkit.__init__ at toolkit.py:120–151 uses RosterConfig(seats=roster, lint=lint or {}, feedback=feedback or {}, suspension_policy=suspension_policy or {}); RosterConfig at models.py:336 has required nonempty seats and .lint. toolkit_server.py:298–343 loads that same config and passes section.kwargs to the toolkit. Reuse loader and model validation, never instantiate the toolkit/engine just to read lint policy. Preserve invalid_config on validation errors. The private deadline transport is dependency-created: verify TASK-6413's final name/signature before importing it. test_wheel_only_foreign_repo.py:386 Scenario holds prepare/placeholders/expect_exit/tools; :424 SCENARIOS maps helper names; :734 exercises documented installed invocations.

Exact existing symbol IDs:

- `sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintReport`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RosterConfig`
- `sym:packages/ai-parrot/src/parrot/mcp/local_cli.py#_resolve_root_and_config`
- `sym:packages/ai-parrot/src/parrot/mcp/toolkit_config.py#load_toolkits_config`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.__init__`
- `sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#Scenario`
- `sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#SCENARIOS`

### Does NOT Exist

- lint_scope.py, lint verbs and test_lint_scope_contract.py do not exist at planning time.
- There is no load_roster convenience function in the engine; use the verified MCP loader chain above.
- No CLI --format-scope flag or independent YAML parser is authorized.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_lint_scope_contract.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#VERBS",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py#run_lint_pass",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintConfig",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#LintReport",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py#RosterConfig",
    "sym:packages/ai-parrot/src/parrot/mcp/local_cli.py#_resolve_root_and_config",
    "sym:packages/ai-parrot/src/parrot/mcp/toolkit_config.py#load_toolkits_config",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.__init__",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#Scenario",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#SCENARIOS"
  ]
}
```

## Implementation Notes

Use the shared main-checkout venv and prefix worktree tests with
`PYTHONPATH=packages/ai-parrot/src`. Do not run `uv sync` in the worktree.
Use Black for Python formatting only within authorized edits; never use a whole-file
autofix as a validation shortcut. Keep logs under `artifacts/logs/FEAT-1025/`.
No new dependency, public API, package or undeclared file is authorized.
Blueprint gaps are planning instructions; delivered source must contain no placeholders.


## Implementation Blueprint

### Steps (in order)

1. Create the argparse adapter with lazy policy imports — command registration/help must stay light.
2. Resolve explicit checkout/base/paths and load validated roster policy through the existing loader — CLI and engine policy must agree even in a linked worktree.
3. Dispatch the shared pass and map reports to exact exit codes — style skips are not equivalent to failures and correctness errors take precedence.
4. Mount verbs and seed the wheel scenario before documenting invocations — installed command discovery rejects missing scenarios.
5. Add CLI tests for the entire reason table, read-only state, roster behavior and literal filenames — assert bytes/index/HEAD, not only exit codes.

### `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py` (CREATE)

Whole-file starting point; file does not exist at task generation.

```python
"""Shared diff-scoped SDD lint command; delegates all writes to the engine pass."""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import click


def main(argv: list[str] | None = None) -> int:
    """Parse check/apply, emit LintReport JSON, and return the specified 0/1/2."""
    parser = argparse.ArgumentParser(prog="parrot sdd lint")
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb in ("check", "apply"):
        sub = verbs.add_parser(verb)
        sub.add_argument("--worktree", required=True)
        sub.add_argument("--base", required=True)
        sub.add_argument("--path", action="append", default=[])
        sub.add_argument("--deadline-s", type=float)
        if verb == "apply":
            sub.add_argument("--commit-message", default="style: apply diff-scoped SDD lint")
    args = parser.parse_args(argv)
    # Lazy imports: help/mounting must not load provider SDKs.
    from parrot.mcp.local_cli import _resolve_root_and_config
    from parrot.mcp.toolkit_config import load_toolkits_config
    from parrot.flows.dev_loop.sdd_coder.lint import run_lint_pass
    from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport, RosterConfig
    from parrot.flows.dev_loop.procs import run_bounded

    # FILL IN: checked Git base/path resolution and loader/model validation; AC10.
    # FILL IN: finite valid deadline, invocation-local transport from TASK-6413.
    # FILL IN: check/autofix=False disables all mutations, including recovery.
    # FILL IN: click.echo(report.model_dump_json()); exact exit table from §2.
    # No exception, source bytes or environment secrets may leak into report text.


if __name__ == "__main__":
    raise SystemExit(main())
```

**Why**: Packaged check/apply adapter implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/src/parrot/sdd/cli.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/sdd/cli.py:247`.

```text
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]] = {
```

```python
# Add one noun to the existing VERBS mapping; no eager module import.
    "lint": {
        "check": ("lint_scope", ("check",), "Report diff-scoped lint without writes."),
        "apply": ("lint_scope", ("apply",), "Apply and commit only verified owned lint edits."),
    },
```

**Why**: Lazy lint verb registration implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` (CREATE)

Whole-file starting point; file does not exist at task generation.

```python
"""Contract tests for the shared diff-scoped SDD lint CLI."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


def test_lint_cli_check_is_read_only(tmp_path: Path) -> None:
    """Check preserves source bytes, index and HEAD, including an old journal."""
    # FILL IN: temporary committed repository + actual helper invocation; AC9, AC10.


def test_lint_cli_roster_policy(tmp_path: Path) -> None:
    """Engine and CLI share validated roster settings, with CLI line scope fixed."""
    # FILL IN: defaults, disabled autofix, unfixable, file override, malformed
    # roster and linked-worktree shared config cases; AC10.


def test_lint_cli_reason_exit_matrix(tmp_path: Path) -> None:
    """Every reason follows policy/failure classes and errors take precedence."""
    # FILL IN: parameterize all reason codes, tool_error, mixed correctness/error;
    # invalid arguments return 2 without JSON; spec §2 exit table, AC15.


def test_lint_cli_literal_paths_and_base(tmp_path: Path) -> None:
    """Spaces and literal pathspec characters cannot escape delivery ownership."""
    # FILL IN: base resolution, unchanged/deletion/unsafe paths and exact-path
    # commits; run two passes and assert the second creates no extra commit.
```

**Why**: CLI policy, state and exit-code contract tests implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:424`.

```text
SCENARIOS: dict[str, Scenario] = {
```

```python
# INSIDE SCENARIOS; keep the existing Scenario dataclass and install fixtures.
    "lint_scope": Scenario(
        prepare=_seed_worktree,
        expect_exit=_ANY_CLEAN,
    ),
# FILL IN: precise placeholders/prose declarations required by the actual
# check/apply examples. Assert valid report JSON on non-argument failures.
# Exercise the packaged helper; do not mock away imports or allow tracebacks.
```

**Why**: Foreign-repository lint_scope scenario implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### FILL IN checklist

- [ ] Complete base/path discovery, existing-loader roster mapping and single-pass invocation.
- [ ] Pin and use the dependency's private deadline transport after rereading it; no public signature change.
- [ ] Implement/report all policy and failure cases with stable exit precedence.
- [ ] Complete real CLI fixtures and wheel scenario placeholders before M3 documents commands.

## Acceptance Criteria

- [ ] Both verbs are lazily registered and helper help/import-light tests pass; no provider SDK is loaded by CLI mounting (AC10).
- [ ] Every CLI policy field comes from validated roster settings; shared-worktree fallback is preserved; file scope is ignored with the exact specified note (AC10).
- [ ] check, autofix=False, bad base/paths/config and elapsed pre-write deadline cannot mutate source/index/HEAD (AC5/AC9/AC15).
- [ ] All reason codes, correctness errors plus failure, style residuals, tool_error and argument errors map to the specified exit/report behavior (AC15).
- [ ] Foreign-repo scenario covers installed lint_scope invocations without traceback; apply commits only its changes (AC10/AC12).

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_lint_scope_contract.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli.py packages/ai-parrot/tests/sdd/test_sdd_cli_import_light.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation -q`

## Test Specification

1. Both verbs are lazily registered and helper help/import-light tests pass; no provider SDK is loaded by CLI mounting (AC10).
2. Every CLI policy field comes from validated roster settings; shared-worktree fallback is preserved; file scope is ignored with the exact specified note (AC10).
3. check, autofix=False, bad base/paths/config and elapsed pre-write deadline cannot mutate source/index/HEAD (AC5/AC9/AC15).
4. All reason codes, correctness errors plus failure, style residuals, tool_error and argument errors map to the specified exit/report behavior (AC15).
5. Foreign-repo scenario covers installed lint_scope invocations without traceback; apply commits only its changes (AC10/AC12).

Use temporary repositories and controlled tool output for failures; real installed
tools only for the integration cases that require them. Never use provider credentials.
Preserve existing regression coverage and assert observable outputs/state, not implementation details.

## Agent Instructions

1. Work in the FEAT-1025 feature worktree based on `dev`; provision it through
   `parrot sdd worktree ensure` under the sdd-start workflow.
2. Read the spec and confirm dependencies are done in
   `sdd/tasks/index/sdd-lint-diff-scope.json`.
3. Reverify this contract and every dependency-created anchor before editing.
   Update stale contract evidence first; stop on a spec/convention conflict.
4. Implement only the declared files and complete every bounded blueprint gap.
5. Run the Validation Commands and applicable source/asset checks; save evidence.
6. Commit only task-owned implementation files, preserving unrelated staging.
7. Finalize using `parrot sdd task finalize` with real `TaskCompletionEvidence`
   and the exact implementation HEAD. Let it own the Completion Note and move;
   inspect and commit only its returned SDD staged paths. Do not manually move
   this file, fabricate evidence or fall back to legacy close scripts.

## Completion Note


- Task: TASK-6414
- Feature: sdd-lint-diff-scope
- Implementation SHA: c3a6eccc6e25c278881dbe423a85e0d6bb82210e
- Closed at (UTC): 2026-12-14T19:13:11+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 241.7s · Tokens: 5374308 in / 11095 out |
