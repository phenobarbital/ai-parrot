# TASK-6411: Add explicit stdin to bounded subprocess execution

**Feature**: FEAT-1025 - SDD autofix confined to the delivery diff
**Spec**: `sdd/specs/sdd-lint-diff-scope.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Independent procs.py and test_procs.py writes; existing subprocess lifecycle only, with no shared environment mutation.

## Context

Implements spec §3 M1 and its corresponding §4 regressions. Add optional input_text to run_bounded exactly as spec §3 M1 declares; preserve DEVNULL when omitted, including an explicit empty-string payload as PIPE input.
The specification is authoritative for byte preservation, ownership, report semantics
and the implementation file allowlist.

## Scope

**Ladder**: R7 · reuses `lint.py:150,216`, `models.py:191,220`, `procs.py:92`; search N1 in spec §6 · est. ~320 LOC (whole M1; this task owns only its slice)

- Add optional input_text to run_bounded exactly as spec §3 M1 declares; preserve DEVNULL when omitted, including an explicit empty-string payload as PIPE input.
- Encode once as UTF-8 and communicate under the same timeout/cancellation boundary so a blocked stdin writer cannot outlive the child process group.
- Retain return-code, environment and decoding behavior. Update documentation and test explicit Unicode/CRLF input, EOF, pending-pipe timeout and cancellation.

**NOT in scope**: Lint policy, report models, CLI and all runtime configuration.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/procs.py` | MODIFY | Explicit private stdin pipe |
| `packages/ai-parrot/tests/flows/dev_loop/test_procs.py` | MODIFY | Input and lifecycle regression coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import asyncio
import sys
from pathlib import Path
from typing import Mapping, Optional, Sequence, Tuple
import pytest
from parrot.flows.dev_loop.procs import run_bounded, TIMEOUT_RC, SPAWN_FAILED_RC
```

Standard-library imports need no dependency additions. Existing project symbols were
reread during decomposition; dependency-created symbols are explicitly identified below.
Any new private helper import must be verified after its owning dependency lands.

### Existing Signatures to Use

`run_bounded` at procs.py:92 currently takes argv, cwd=None, timeout_s=DEFAULT_SUBPROCESS_TIMEOUT_S and env=None, returning Tuple[int, str, str]. `_kill_tree` at :65 terminates the owned POSIX process group and propagates cancellation. test_procs.py:80 verifies DEVNULL and :90 covers cancellation. asyncio/sys/pathlib/typing are stdlib; pytest and pytest-asyncio are already declared in the core pyproject.

Exact existing symbol IDs:

- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py#run_bounded`
- `sym:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py#_kill_tree`

### Does NOT Exist

- run_bounded has no input_text/input payload parameter at planning time; this task adds only input_text.
- No new subprocess runner or dependency is authorized.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/procs.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_procs.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py#run_bounded",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/procs.py#_kill_tree"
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

1. Extend the existing signature and docstring — keeping one runner preserves process ownership and headless behavior.
2. Select PIPE only for input_text is not None, and pass UTF-8 bytes to communicate inside wait_for — bounding communication also bounds pipe backpressure.
3. Extend the existing tests using temporary children — distinguish empty input from the default and verify timeout/cancellation actually reap children.

### `packages/ai-parrot/src/parrot/flows/dev_loop/procs.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/src/parrot/flows/dev_loop/procs.py:92`.

```text
async def run_bounded(
```

```python
async def run_bounded(
    argv: Sequence[str], *, cwd: Optional[str] = None,
    timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
    env: Optional[Mapping[str, str]] = None,
    input_text: Optional[str] = None,
) -> Tuple[int, str, str]:
    """Run a bounded child with explicit UTF-8 stdin, or DEVNULL when omitted."""
    # FILL IN: preserve existing spawn/kill/return logic; AC9.
    # In create_subprocess_exec:
    # stdin = PIPE if input_text is not None else DEVNULL
    # In the existing wait_for boundary:
    # proc.communicate(None if input_text is None else input_text.encode("utf-8"))
```

**Why**: Explicit private stdin pipe implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### `packages/ai-parrot/tests/flows/dev_loop/test_procs.py` (MODIFY)

Anchor verified on 2026-12-14 with `grep -Fnx`: 1 occurrence; `packages/ai-parrot/tests/flows/dev_loop/test_procs.py:80`.

```text
async def test_run_bounded_child_cannot_read_our_stdin() -> None:
```

```python
# KEEP test_run_bounded_child_cannot_read_our_stdin unchanged.
@pytest.mark.asyncio
async def test_run_bounded_explicit_stdin() -> None:
    """Explicit Unicode and CRLF bytes reach the child without normalization."""
    payload = "á = 1\r\n"
    rc, out, err = await run_bounded(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
        input_text=payload, timeout_s=10,
    )
    assert (rc, out, err) == (0, payload, "")

# FILL IN: explicit empty string and a payload larger than pipe capacity.
# FILL IN: timeout/cancellation while that child refuses stdin; verify child
# and grandchild lifetime with existing PID-file patterns, bounded by AC9.
```

**Why**: Input and lifecycle regression coverage implements this task's bounded responsibility; retain unrelated content and the spec's safety guarantees.

### FILL IN checklist

- [ ] Complete stdin plumbing in the existing spawn/communicate implementation.
- [ ] Add empty, large-input, timeout and cancellation test bodies; do not weaken existing lifecycle assertions.

## Acceptance Criteria

- [ ] Explicit stdin round-trips UTF-8, CRLF and empty input; omitted input remains DEVNULL (AC9).
- [ ] A child blocked on a pending pipe and its descendants do not survive timeout/cancellation; existing rc 124/127 and cancellation behavior remain.
- [ ] Existing subprocess tests pass without changing environment configuration.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_procs.py -q`

## Test Specification

1. Explicit stdin round-trips UTF-8, CRLF and empty input; omitted input remains DEVNULL (AC9).
2. A child blocked on a pending pipe and its descendants do not survive timeout/cancellation; existing rc 124/127 and cancellation behavior remain.
3. Existing subprocess tests pass without changing environment configuration.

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


- Task: TASK-6411
- Feature: sdd-lint-diff-scope
- Implementation SHA: 7d0ea9ab850b09a9a77ff4d7e05a340ff06ec592
- Closed at (UTC): 2026-12-14T18:34:39+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 160.9s · Tokens: 780317 in / 7412 out |
