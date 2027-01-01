# TASK-6983: Reject protected task packets, staging and rename delivery

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6982, TASK-6981
**Assigned-to**: unassigned

## Context

§3 M11 · Protect `sdd/standing/`. Check both names before approved-file membership to block aliasing.

TASK-6982 supplies is_protected_sdd_path and PROTECTED_SDD_PREFIXES. TASK-6981 supplies STANDING_PREFIX for packet and staging checks.

## Scope

**Ladder**: R7 · reuses `refuse_protected_write` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:27`, `_dirty_paths` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4786`. Does NOT Exist `STANDING_PREFIX` (query: `rg STANDING_PREFIX packages/ai-parrot/src/parrot/flows/dev_loop`) · est. ~45 LOC

- Validate lexical and resolved packet paths.
- Regression cases for standing task packet refused.
- Refuse dirty and committed protected paths.
- Exercise both native and tool delivery paths.
- Extend protected-state coverage.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py` | MODIFY | Validate lexical and resolved packet paths |
| `packages/ai-parrot/tests/sdd/test_acceptance_actions.py` | MODIFY | Regression cases for standing task packet refused |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | Refuse dirty and committed protected paths |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` | MODIFY | Exercise both native and tool delivery paths |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` | MODIFY | Extend protected-state coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from parrot.flows.dev_loop.protected_paths import STANDING_PREFIX
from pathlib import Path
import pytest
from parrot.flows.dev_loop.sdd_coder.fidelity import check_fidelity, is_protected_sdd_path
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py:301` · `_check_packet` · `def _check_packet( root: Path, index: dict[str, object], packet: TaskPacket, action: _Action, spec_tokens: set[str] ) -> None:`
- `packages/ai-parrot/tests/sdd/test_acceptance_actions.py:150` · `_Feature.request` · `def request(self, payload: dict[str, object], *, packets: bool = True, **packet: object) -> dict[str, object]:`
- `packages/ai-parrot/tests/sdd/test_acceptance_actions.py:208` · `test_assignment_replay` · `def test_assignment_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4786` · `SddCoderEngine._dirty_paths` · `def _dirty_paths(porcelain_z: str) -> List[str]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4897` · `SddCoderEngine._commit_declared_changes` · `async def _commit_declared_changes( self, task: PlannedTask, expected: List[str], *, branch: str, path: str, feature: str ) -> Optional[TaskResult]:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5285` · `SddCoderEngine._consolidate_inner` · `async def _consolidate_inner( self, ctx: _FeatureCtx, manager: SubWorktreeManager, task: PlannedTask, *, branch: str, path: str, lock_timeout_s: Optional[float] = None, execution_id: Optional[str] = None, ) -> TaskResult:`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:298` · `test_engine_refuses_moved_agent_configuration` · `async def test_engine_refuses_moved_agent_configuration(git_sandbox_feature, noop_probe):`
- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py:47` · `test_fidelity_allows_declared_sdd_docs_never_protected_state` · `def test_fidelity_allows_declared_sdd_docs_never_protected_state():`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:234` · `check_fidelity` · `def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:28` · `is_protected_sdd_path` · `def is_protected_sdd_path(path: str) -> bool:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22` · `is_protected_agent_config` · `def is_protected_agent_config(path: str) -> bool:`

### Does NOT Exist

- The old moved_away filter only considered protected agent configuration. A declared destination does not prove a safe source.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_acceptance_actions.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py#_check_packet",
    "sym:packages/ai-parrot/tests/sdd/test_acceptance_actions.py#_Feature.request",
    "sym:packages/ai-parrot/tests/sdd/test_acceptance_actions.py#test_assignment_replay",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._dirty_paths",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._commit_declared_changes",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#SddCoderEngine._consolidate_inner",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py#test_engine_refuses_moved_agent_configuration",
    "sym:packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py#test_fidelity_allows_declared_sdd_docs_never_protected_state",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#check_fidelity",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#is_protected_sdd_path",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py#is_protected_agent_config"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Check both packet candidates and the standing directory itself. Use _Feature to prove an approved path cannot bypass protection.
2. Reuse _dirty_paths for both endpoints and reject dirty standing changes before staging anything. Keep existing agent and SDD protections. Fail closed on failed status or diff probes.
3. Compare both sides of committed moves, including paths hidden by rename detection. Exercise mixed changes, quoted names and a declared destination with undeclared protected source so the engine cannot deliver a renamed note.
4. At feature validation check the cached §4 suites and cross-check all public names, files and dependencies against the approved contract. This is the final delivery check for AC33 and AC35.

### `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py` (MODIFY)

- `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_actions.py:327` · occurrences: 1 (verified with `grep -Fc` for ``            if is_protected_agent_config(candidate) or candidate.startswith((".git/", "sdd/tasks/", "sdd/ledger/")):``).

```python
from parrot.flows.dev_loop.protected_paths import STANDING_PREFIX
# Inside the existing candidate loop
            if (is_protected_agent_config(candidate)
                or candidate.startswith((".git/", "sdd/tasks/", "sdd/ledger/", STANDING_PREFIX))
                or candidate == STANDING_PREFIX.rstrip("/")):
                raise _invalid("A task packet declares a protected path.")
# FILL IN: Check both packet candidates and the standing directory itself. Use _Feature to prove an approved path cannot bypass protection.
```

**Why** — Check both names before approved-file membership to block aliasing.

### `packages/ai-parrot/tests/sdd/test_acceptance_actions.py` (MODIFY)

- `packages/ai-parrot/tests/sdd/test_acceptance_actions.py:208` · occurrences: 1 (verified with `grep -Fc` for ``def test_assignment_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:``).

```python
# FILL IN: use _Feature.request with declared standing and symlink targets, verifying refusal before durable changes.

def test_standing_task_packet_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Standing task packet refused."""
    # FILL IN: reject lexical and resolved protected paths even when declared
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` (MODIFY)

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4786` · occurrences: 1 (verified with `grep -Fc` for ``    def _dirty_paths(porcelain_z: str) -> List[str]:``).
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:4944` · occurrences: 2 (verified with `grep -Fc` for ``        dirty = self._dirty_paths(status)``).
  Use this unique context inside the named target.

            dirty = self._dirty_paths(status)
            declared = {p for p in expected if not is_protected_sdd_path(p) and not is_protected_agent_config(p)}
            # Declared-but-ignored deliverables: a pathspec-limited `ls-files` names exactly
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:5370` · occurrences: 1 (verified with `grep -Fc` for ``        moved_away = [p for p in sides.splitlines() if is_protected_agent_config(p) and p not in changed]``).

```python
# _commit_declared_changes immediately after _dirty_paths(status)
# FILL IN: fail before staging for either standing endpoint, even if declared.
# _consolidate_inner: use NUL output for both changed and sides.
rc, sides, err = await _git("diff", "--name-only", "-z", "--no-renames", f"{diff_base}..{branch}", cwd=ctx.worktree)
# FILL IN: return a failed TaskResult on nonzero rc for either diff before inspecting output.
moved_away = [
    p for p in sides.split("\0") if p and p not in changed
    and (is_protected_agent_config(p) or is_protected_sdd_path(p))
]
report = check_fidelity(expected, changed + moved_away)
```

**Why** — A normal rename diff can omit the deleted source. NUL separation preserves quoted and multiline names.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` (MODIFY)

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py:298` · occurrences: 1 (verified with `grep -Fc` for ``async def test_engine_refuses_moved_agent_configuration(git_sandbox_feature, noop_probe):``).

```python
async def test_standing_protected_through_delivery(git_sandbox_feature: tuple, noop_probe: object) -> None:
    """Refuse standing edits and moves before staging or merge."""
    # FILL IN: repeat the moved-agent sandbox setup with both endpoints, a declared destination,
    # an uncommitted mixed change and a failed diff. Check the index and feature tree stay unchanged.
```

**Why** — A native checkout can bypass file tools, so use real commits and inspect both trees.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` (MODIFY)

- `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py:47` · occurrences: 1 (verified with `grep -Fc` for ``def test_fidelity_allows_declared_sdd_docs_never_protected_state():``).

```python
# In test_fidelity_allows_declared_sdd_docs_never_protected_state
    for target in ("sdd/standing", "sdd/standing/notes/x.md", "sdd/standing/INDEX.md"):
        assert not check_fidelity([target], [target]).ok
    # FILL IN: retain ordinary declared siblings and existing task and ledger assertions.
```

**Why** — Keep the regression alongside the prior declaration exceptions.

### FILL IN checklist

- [ ] `acceptance_actions.py` — Validate lexical and resolved packet paths. Follow M11 and the criteria below.
- [ ] `test_acceptance_actions.py` — Regression cases for standing task packet refused. Follow M11 and the criteria below.
- [ ] `engine.py` — Refuse dirty and committed protected paths. Follow M11 and the criteria below.
- [ ] `test_engine_plan_merge.py` — Exercise both native and tool delivery paths. Follow M11 and the criteria below.
- [ ] `test_fidelity.py` — Extend protected-state coverage. Follow M11 and the criteria below.

## Acceptance Criteria

Covers: AC27, AC39, AC33, AC35

- [ ] Packets, dirty staging and committed diffs reject both sides of protected changes even with a declared destination. Failed probes prevent delivery.
- [ ] The regression tests cover ordinary declared siblings and preserve the original branch and index on refusal.
- [ ] At feature verification, confirm the full cached test contract and check scope against §3, §6 and §7.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_acceptance_actions.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py -q`

## Test Specification

- `test_standing_task_packet_refused` — reject lexical and resolved protected paths even when declared
- `test_standing_protected_through_delivery` — declared standing edits never stage. Committed renames into or out of standing fail consolidation, including a declared destination and an undeclared source

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6983
- Feature: memory-design-standing
- Implementation SHA: afe5c94e46f4a65a4e7ded150ba05341a787f792
- Closed at (UTC): 2027-01-01T02:16:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 353s · Tokens: 138170 (subagent total) |
