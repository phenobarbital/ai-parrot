# TASK-6981: Block standing mutations before file tools run

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6979, TASK-6966
**Assigned-to**: unassigned

## Context

§3 M11 · Protect `sdd/standing/`. Checking both names prevents an outward symlink from hiding a protected source.

TASK-6979 supplies the completed sdd/standing/INDEX.md projection that the guard makes unwritable. TASK-6966 supplies earlier llm.py prompt change, serialized before patch validation.

## Scope

**Ladder**: R7 · reuses `refuse_protected_write` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:27`, `_dirty_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4786`. Does NOT Exist `STANDING_PREFIX` (query: `rg STANDING_PREFIX packages/ai-parrot/src/parrot/flows/dev_loop`) · est. ~45 LOC

- Protect the standing directory and aliases.
- Preflight complete patch path sets.
- Regression cases for standing file tools refuse mutation.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py` | MODIFY | Protect the standing directory and aliases |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py` | MODIFY | Preflight complete patch path sets |
| `packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py` | MODIFY | Regression cases for standing file tools refuse mutation |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from pathlib import Path
import pytest
from parrot.flows.dev_loop.protected_paths import refuse_protected_write
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:27` · `refuse_protected_write` · `def refuse_protected_write(cwd: Path, path: Path) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22` · `is_protected_agent_config` · `def is_protected_agent_config(path: str) -> bool:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py:2254` · `LLMCodeDispatcher._validate_patch_paths` · `def _validate_patch_paths(self, cwd: str, patch: str) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py:2273` · `LLMCodeDispatcher._resolve_repo_path` · `def _resolve_repo_path(self, cwd: str, path: str) -> str:`
- `packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py:487` · `test_patch_path_traversal_rejected` · `def test_patch_path_traversal_rejected(monkeypatch, tmp_path):`

### Does NOT Exist

- No STANDING_PREFIX or complete rename validation exists. Do not import the engine into protected_paths.py.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py#refuse_protected_write",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py#is_protected_agent_config",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._validate_patch_paths",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._resolve_repo_path",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py#test_patch_path_traversal_rejected"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Add the shared prefix only once the migrated store exists. Retain protected agent checks and compare both the directory and descendants with segment boundaries so similarly named ordinary files remain writable.
2. Preserve raw and resolved Git paths. Validate quoted names, rename/copy headers and both diff sides before git apply. Reject ambiguous encodings or missing path evidence before any mutation.
3. Exercise existing write_file and edit_file guards plus a multi-file patch with an ordinary first file. Check original bytes, symlink directions, direct paths, both move endpoints and ordinary-file success.

### `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:27` · occurrences: 1 (verified with `grep -Fc` for ``def refuse_protected_write(cwd: Path, path: Path) -> None:``).

```python
STANDING_PREFIX: str = "sdd/standing/"

def refuse_protected_write(cwd: Path, path: Path) -> None:
    """Raise ValueError before mutation for standing paths or protected agent config.
    Check both the repository-relative path and its resolved destination, including
    aliases and the directory itself. Retain the current checks for agent config."""
    # FILL IN: check lexical and resolved paths before any early return.
```

**Why** — Checking both names prevents an outward symlink from hiding a protected source.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py:2254` · occurrences: 1 (verified with `grep -Fc` for ``    def _validate_patch_paths(self, cwd: str, patch: str) -> None:``).

```python
    def _validate_patch_paths(self, cwd: str, patch: str) -> None:
        """Validate all Git patch endpoints before any write."""
        # FILL IN: collect and decode headers, rename and copy endpoints. Reject ambiguity.
        # For each endpoint other than a valid /dev/null sentinel
        refuse_protected_write(Path(cwd), Path(self._resolve_repo_path(cwd, path)))
```

**Why** — A rejected patch must leave all files untouched, including earlier ordinary entries.

### `packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py` (MODIFY)

- `packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py:487` · occurrences: 1 (verified with `grep -Fc` for ``def test_patch_path_traversal_rejected(monkeypatch, tmp_path):``).

```python
def test_standing_file_tools_refuse_mutation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Standing file tools refuse mutation."""
    # FILL IN: write, edit and multi-file patch fail before mutation for direct, aliased and renamed standing paths. An ordinary file remains writable
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `protected_paths.py` — Protect the standing directory and aliases. Follow M11 and the criteria below.
- [ ] `llm.py` — Preflight complete patch path sets. Follow M11 and the criteria below.
- [ ] `test_llm_code_dispatcher.py` — Regression cases for standing file tools refuse mutation. Follow M11 and the criteria below.

## Acceptance Criteria

Covers: AC39

- [ ] Write, edit and patch attempts reject the standing root, descendants, aliases and both move endpoints before mutation. Ordinary paths still work.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py -q`

## Test Specification

- `test_standing_file_tools_refuse_mutation` — write, edit and multi-file patch fail before mutation for direct, aliased and renamed standing paths. An ordinary file remains writable

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6981
- Feature: memory-design-standing
- Implementation SHA: c71b58b1c8110e125db991fea6b809832348a5f2
- Closed at (UTC): 2027-01-01T01:46:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | test_apply_patch_recovers_a_wrong_hunk_line_count, test_run_command_cwd_replaces_the_cd_prefix, test_path_guard_can_be_turned_off, test_run_command_success_never_carries_a_glob_hint (packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py) :: command=pytest packages/ai-parrot/tests/flows/dev_loop/test_llm_code_dispatcher.py -q :: prerequisite=bubblewrap user namespaces |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 306s · Tokens: 110751 (subagent total) |
