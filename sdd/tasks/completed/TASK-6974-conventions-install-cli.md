# TASK-6974: Wire regeneration and verify installer behavior

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6972, TASK-6973, TASK-6971
**Assigned-to**: unassigned

## Context

§3 M7 · Generation and ownership. A dedicated switch preserves the unrelated --keep-edits and --force behavior.

TASK-6972 supplies install_sdd_integration(regenerate_conventions=). TASK-6973 supplies updated project_conventions_gaps. TASK-6971 supplies plan_install preview.

## Scope

**Ladder**: R7 · reuses `_sha256` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:281`; `_under` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:350`; `load_receipt` — verified: `packages/ai-parrot/src/parrot/sdd/installer.py:289`. Does NOT Exist a generated file state (query: `sed -n '143p;150,189p' packages/ai-parrot/src/parrot/sdd/installer.py`) · est. ~280 LOC

- Add the install-only regeneration switch.
- Regression cases for plan install lists generated steps.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Add the install-only regeneration switch |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | Regression cases for plan install lists generated steps |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from click.testing import CliRunner
from parrot.sdd.cli import install
from parrot.sdd.installer import load_receipt, plan_install
import click
import pytest
from pathlib import Path
from parrot.flows.conventions import load_project_conventions
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/cli.py:120` · `install` · `def install( path_: Path | None, hosts: tuple[str, ...], keep_edits: bool, force: bool, portable: bool | None, base_branch: str | None, push_base: bool, hotfix_base: str | None, no_dangerous_guard: bool, no_sdd_coder: bool, no_agy_permissions: bool, fix_deny_rules: bool | None, dry_run: bool, ) -> None:`
- `packages/ai-parrot/tests/sdd/test_installer.py:35` · `empty_repo` · `def empty_repo(tmp_path: Path) -> Path:`
- `packages/ai-parrot/tests/sdd/test_installer.py:269` · `_tree_digest` · `def _tree_digest(root: Path) -> dict[str, str]:`
- `packages/ai-parrot/tests/sdd/test_installer.py:1159` · `test_install_prints_project_conventions_note` · `def test_install_prints_project_conventions_note(empty_repo: Path) -> None:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1846` · `install_sdd_integration` · `def install_sdd_integration( root: Path, hosts: Sequence[str] = ("claude",), *, keep_edits: bool = False, dry_run: bool = False, portable: bool | None = None, base_branch: str | None = None, push_base: bool = False, hotfix_base: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, ) -> list[str]:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1139` · `plan_install` · `def plan_install( root: Path, hosts: Sequence[str], *, keep_edits: bool = False, hook: str = GUARD_HOOK_LINE, base_branch: str | None = None, dangerous_guard: bool = True, sdd_coder: bool = True, agy_permissions: bool = True, ) -> list[PlannedAction]:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1730` · `project_conventions_gaps` · `def project_conventions_gaps(root: Path) -> tuple[str, str] | None:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:289` · `load_receipt` · `def load_receipt(root: Path) -> dict[str, Any]:`
- `packages/ai-parrot/src/parrot/sdd/installer.py:1410` · `_apply_asset` · `def _apply_asset( root: Path, entry: dict[str, Any], action: PlannedAction, receipt: dict[str, Any], hook: str = GUARD_HOOK_LINE ) -> str:`
- `packages/ai-parrot/src/parrot/flows/conventions.py:61` · `load_project_conventions` · `def load_project_conventions( cwd: str | os.PathLike[str] | None = None, *, names: Sequence[str] = CODER_RULE_NAMES, ) -> str:`

### Does NOT Exist

- There is no regeneration option today. The hidden --force flag is unrelated.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_installer.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/cli.py#install",
    "sym:packages/ai-parrot/tests/sdd/test_installer.py#empty_repo",
    "sym:packages/ai-parrot/tests/sdd/test_installer.py#_tree_digest",
    "sym:packages/ai-parrot/tests/sdd/test_installer.py#test_install_prints_project_conventions_note",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#install_sdd_integration",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#plan_install",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#project_conventions_gaps",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#load_receipt",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_apply_asset",
    "sym:packages/ai-parrot/src/parrot/flows/conventions.py#load_project_conventions"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Wire only install. Check the real Click boundary for exit status, target warnings and preview output to cover options a direct function call misses. Use a temporary primary Git checkout for Click because the installer rejects linked worktrees.
2. Test fresh Python and Svelte projects, selected hosts, edited and foreign rules, empty renders, version or origin drift, seed ownership and byte-for-byte reinstall. Retain the existing four empty-repo gap expectations.
3. Run the failure matrix in dry-run, normal and regeneration modes. Include unselected manifests, edited seeds, resolved parent aliases, invalid YAML, both caps, near-duplicate rules, unknown overrides, missing and proposed ADRs. Assert every prior byte survives and no projection reaches _apply_asset.
4. Exercise warning-only globs, index-only repair and last-rule retirement. Check the loader returns the neutral block after retirement and an unchanged reinstall does nothing.

### `packages/ai-parrot/src/parrot/sdd/cli.py` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/cli.py:79` · occurrences: 2 (verified with `grep -Fc` for ``@_keep_edits_option``).
  Use this unique context inside the named target.

    @_keep_edits_option
    @click.option("--force", is_flag=True, hidden=True, help="Deprecated no-op: overwriting is now the default.")
    @click.option(

```python
@click.option("--regenerate-conventions", is_flag=True, help="Replace safe edited rules with a valid non-empty render.")
# Add to install after keep_edits
    regenerate_conventions: bool,
# Pass through to install_sdd_integration after keep_edits
                regenerate_conventions=regenerate_conventions,
# FILL IN: Wire only install. Check the real Click boundary for exit status, target warnings and preview output to cover options a direct function call misses. Use a temporary primary Git checkout for Click because the installer rejects linked worktrees.
```

**Why** — A dedicated switch preserves the unrelated --keep-edits and --force behavior.

### `packages/ai-parrot/tests/sdd/test_installer.py` (MODIFY)

- `packages/ai-parrot/tests/sdd/test_installer.py:1159` · occurrences: 1 (verified with `grep -Fc` for ``def test_install_prints_project_conventions_note(empty_repo: Path) -> None:``).

```python
from click.testing import CliRunner
from parrot.sdd.cli import install
from parrot.sdd.installer import load_receipt, plan_install
# FILL IN: track real manifests in empty_repo. Isolate pack discovery before imports, snapshot _tree_digest and spy on _apply_asset.

def test_plan_install_lists_generated_steps(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Plan install lists generated steps."""
    # FILL IN: `--dry-run` shows `generate` / `skip-generated`


def test_gap_reports_stack_drift(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Gap reports stack drift."""
    # FILL IN: new pack detected after an install → third cause


def test_install_generates_conventions_in_python_repo(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install generates conventions in python repo."""
    # FILL IN: `parrot sdd install` in a fresh Python repository writes the rule file with the `python` pack


def test_install_generates_for_svelte_only_repo(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install generates for svelte only repo."""
    # FILL IN: only the Svelte pack; no Python section


def test_install_is_idempotent(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install is idempotent."""
    # FILL IN: two installs give byte-identical files and receipt


def test_install_claude_host_writes_identical_twin(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install claude host writes identical twin."""
    # FILL IN: `.claude/rules/` equals `.agent/rules/`


def test_install_rejects_target_collisions_before_writes(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install rejects target collisions before writes."""
    # FILL IN: edited `sdd/CONVENTIONS.md`, `sdd/WORKFLOW.md`, an unselected host asset and resolved aliases fail before writes in dry-run, normal and forced regeneration. No generated action reaches `_apply_asset`


def test_install_lints_before_writing(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install lints before writing."""
    # FILL IN: invalid YAML, both caps, near-duplicate, unknown override or missing/unaccepted ADR fail with diagnostics and byte-identical assets, rules, index, seed and receipt. Repeat with dry-run and regeneration


def test_install_repairs_only_index_drift(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install repairs only index drift."""
    # FILL IN: missing or stale index and stale-glob warning permit valid generation. Dry-run only previews repair. CLI lint reports drift until repaired


def test_install_retires_last_rule(empty_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Install retires last rule."""
    # FILL IN: retire or delete the only note without a selected pack. Preview, apply, verify neutral prompt, header-only index and removed hashes, then reinstall idempotently
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `cli.py` — Add the install-only regeneration switch. Follow M7 and the criteria below.
- [ ] `test_installer.py` — Regression cases for plan install lists generated steps. Follow M7 and the criteria below.

## Acceptance Criteria

Covers: AC14, AC15, AC16, AC17, AC18, AC19, AC31, AC34, AC36, AC37, AC38

- [ ] Click passes the switch through and reports failures with a nonzero exit. The isolated host, stack, ownership, seed, collision, repair and retirement matrix passes for normal, forced and preview modes.
- [ ] The existing empty-repository gap and packaged-asset policy tests remain green.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py -q`

## Test Specification

- `test_gap_reports_stack_drift` — new pack detected after an install → third cause
- `test_plan_install_lists_generated_steps` — `--dry-run` shows `generate` / `skip-generated`
- `test_install_generates_conventions_in_python_repo` — `parrot sdd install` in a fresh Python repository writes the rule file with the `python` pack
- `test_install_generates_for_svelte_only_repo` — only the Svelte pack; no Python section
- `test_install_is_idempotent` — two installs give byte-identical files and receipt
- `test_install_claude_host_writes_identical_twin` — `.claude/rules/` equals `.agent/rules/`
- `test_install_rejects_target_collisions_before_writes` — edited `sdd/CONVENTIONS.md`, `sdd/WORKFLOW.md`, an unselected host asset and resolved aliases fail before writes in dry-run, normal and forced regeneration. No generated action reaches `_apply_asset`
- `test_install_lints_before_writing` — invalid YAML, both caps, near-duplicate, unknown override or missing/unaccepted ADR fail with diagnostics and byte-identical assets, rules, index, seed and receipt. Repeat with dry-run and regeneration
- `test_install_repairs_only_index_drift` — missing or stale index and stale-glob warning permit valid generation. Dry-run only previews repair. CLI lint reports drift until repaired
- `test_install_retires_last_rule` — retire or delete the only note without a selected pack. Preview, apply, verify neutral prompt, header-only index and removed hashes, then reinstall idempotently

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6974
- Feature: memory-design-standing
- Implementation SHA: 9680be4ea26158c2cd860a018f95f7c2a48bac05
- Closed at (UTC): 2026-12-31T21:11:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 (gpt-6.1-terra stopped on stale contract signatures) · Duration: 536s · Tokens: n/a |
